#!/usr/bin/env python3
"""Browse or batch-seed the 112-item daily SFX prompt catalog.

Defaults to --dry-run (NO Volcengine API calls). Pass --execute to actually call Volcengine Seed-Audio 1.5.
"""
import argparse, json, os, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from studio.core import Studio

CATALOG_PATH = ROOT / 'data' / 'sfx_prompt_catalog.json'


def load_catalog():
 data = json.loads(CATALOG_PATH.read_text(encoding='utf-8'))
 return data.get('items') or [], data.get('categories') or []


def main():
 parser = argparse.ArgumentParser(description='Daily SFX Prompt Catalog runner (dry-run by default).')
 parser.add_argument('--data-dir', default=os.getenv('STUDIO_DATA_DIR', '/var/lib/toy_story_content_studio'))
 parser.add_argument('--category', action='append', help='Filter by category id (can repeat)')
 parser.add_argument('--tag', action='append', help='Filter by exact tag (can repeat)')
 parser.add_argument('--limit', type=int, default=0, help='Max number of items to generate when --execute is set')
 parser.add_argument('--execute', action='store_true', help='Actually call Volcengine Seed-Audio 1.5 (default is dry-run)')
 args = parser.parse_args()

 items, categories = load_catalog()
 if args.category:
  wanted_cats = set(args.category)
  items = [x for x in items if x['category'] in wanted_cats]
 if args.tag:
  wanted_tags = set(args.tag)
  items = [x for x in items if x['tag'] in wanted_tags]

 if not args.execute:
  print(f'[DRY-RUN] Loaded {len(items)} prompt(s) from {CATALOG_PATH} (NO Volcengine calls made).')
  for cat in categories:
   matched = [x for x in items if x['category'] == cat['category']]
   if matched:
    print(f"  - {cat['label']} ({cat['category']}): {len(matched)} items")
  print('Pass --execute (optionally with --category / --tag / --limit) when ready to synthesize via Volcengine 1.5.')
  return

 studio = Studio(Path(args.data_dir))
 existing = {it['tag'] for it in studio.sfx_library.list()['items']}
 created, skipped, failed = [], [], []
 count = 0
 for entry in items:
  tag = entry['tag']
  title = entry['title']
  prompt = entry['prompt']
  if tag in existing:
   skipped.append(tag)
   continue
  if args.limit and count >= args.limit:
   break
  count += 1
  try:
   draft = studio.sfx_library.generate_draft(prompt)
   saved = studio.sfx_library.save_draft(draft['draft_id'], title, tag, prompt, doll_ids=None)
   created.append({'tag': tag, 'title': title, 'duration_ms': saved['item']['duration_ms']})
   print(f'[OK] {tag} ({title}) {saved["item"]["duration_ms"]}ms', flush=True)
  except Exception as exc:
   failed.append({'tag': tag, 'error': str(exc)})
   print(f'[FAIL] {tag}: {exc}', file=sys.stderr, flush=True)
 print(f'SUMMARY created={len(created)} skipped={len(skipped)} failed={len(failed)}')


if __name__ == '__main__':
 main()
