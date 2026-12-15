#!/usr/bin/env python3
"""Batch-generate the 42 Core SFX (10 paired scene intro/outro + 32 high-freq SFX) via Volcengine Seed-Audio 1.5."""
import argparse, json, os, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from studio.core import Studio

PKG_PATH = ROOT / 'data' / 'sfx_scene_packages.json'


def main():
 parser = argparse.ArgumentParser(description='Seed 42 core SFX (10 scene intro/outro + 32 high-freq) via Volcengine 1.5.')
 parser.add_argument('--data-dir', default=os.getenv('STUDIO_DATA_DIR', '/var/lib/toy_story_content_studio'))
 parser.add_argument('--dry-run', action='store_true')
 args = parser.parse_args()

 pkg = json.loads(PKG_PATH.read_text(encoding='utf-8'))
 batch = []
 for it in pkg.get('new_scene_intro_outro_prompts') or []:
  batch.append({
   'tag': it['tag'],
   'title': it['title'],
   'prompt': it['prompt'],
   'role': it['role'],
   'tier': 'core',
  })
 for it in pkg.get('core_high_freq_prompts') or []:
  batch.append({
   'tag': it['tag'],
   'title': it['title'],
   'prompt': it['prompt'],
   'role': it.get('role', 'foley'),
   'tier': 'core',
  })

 if args.dry_run:
  print(f'[DRY-RUN] Ready to seed {len(batch)} core SFX items.')
  return

 studio = Studio(Path(args.data_dir))
 # Backfill tier='core' & role on known existing core items
 existing_core_tags = pkg.get('core_existing_tags') or []
 with studio.connect() as c:
  for t in existing_core_tags:
   c.execute("UPDATE sfx_library SET tier='core' WHERE tag=?", (t,))
  c.execute("UPDATE sfx_library SET role='intro', tier='core' WHERE tag='脱口秀开场'")
  c.execute("UPDATE sfx_library SET role='outro', tier='core' WHERE tag='谢幕退场'")
  for reaction_t in ('爆笑', 'studio_laugh', 'awkward_crickets', 'ba_dum_tss', 'fail_trombone', 'roast_burn', 'drumroll_reveal'):
   c.execute("UPDATE sfx_library SET role='reaction', tier='core' WHERE tag=?", (reaction_t,))

 existing = {it['tag'] for it in studio.sfx_library.list()['items']}
 created, skipped, failed = [], [], []
 total = len(batch)
 for idx, entry in enumerate(batch, 1):
  tag = entry['tag']
  title = entry['title']
  if tag in existing:
   # Ensure role & tier are synced even if already created
   with studio.connect() as c:
    c.execute("UPDATE sfx_library SET role=?, tier=?, status='approved' WHERE tag=?", (entry['role'], entry['tier'], tag))
   skipped.append(tag)
   print(f'[{idx}/{total} SKIP] {tag} ({title}) already exists', flush=True)
   continue
  try:
   draft = studio.sfx_library.generate_draft(entry['prompt'])
   saved = studio.sfx_library.save_draft(
    draft['draft_id'], title, tag, entry['prompt'],
    doll_ids=None, role=entry['role'], tier=entry['tier'],
   )
   created.append({'tag': tag, 'title': title, 'role': entry['role'], 'duration_ms': saved['item']['duration_ms']})
   print(f'[{idx}/{total} OK] {tag} ({title}) role={entry["role"]} {saved["item"]["duration_ms"]}ms', flush=True)
  except Exception as exc:
   failed.append({'tag': tag, 'error': str(exc)})
   print(f'[{idx}/{total} FAIL] {tag}: {exc}', file=sys.stderr, flush=True)

 print(f'SUMMARY created={len(created)} skipped={len(skipped)} failed={len(failed)}', flush=True)
 if failed:
  print('FAILED ITEMS:', json.dumps(failed, ensure_ascii=False), file=sys.stderr, flush=True)
  sys.exit(1)


if __name__ == '__main__':
 main()
