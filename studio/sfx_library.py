"""Sound effects (SFX) library powered by Volcengine Seed-Audio 1.5 and LLM prompt design."""
import hashlib, json, re, secrets, shutil, subprocess, tempfile, time
from pathlib import Path
from .core import Problem, ROOT, available_models, provider_config, qwen

TAG_RE = re.compile(r'^[A-Za-z0-9_\-\u4e00-\u9fff]{1,40}$')


def probe_mp3(path):
 try:
  checked = subprocess.run(
   ['ffprobe', '-v', 'error', '-show_entries', 'format=duration:stream=codec_name', '-of', 'json', str(path)],
   capture_output=True, timeout=10, check=True,
  )
  probe = json.loads(checked.stdout)
  duration = float(probe['format']['duration'])
  if not 0.15 <= duration <= 120 or not probe.get('streams'):
   raise ValueError()
  return round(duration * 1000)
 except Exception:
  raise Problem('音频解码校验失败，请重试', 502) from None


def normalize_sfx_audio(path: Path, target_lufs: float = -16.0):
 """Normalize an SFX MP3 in-place to target_lufs with peak safety so previews and mixes are balanced."""
 from .sfx_mixer import compute_norm_gain_db, measure_loudness
 measured_i, measured_tp = measure_loudness(path)
 gain_db = compute_norm_gain_db(measured_i, measured_tp, target_lufs=target_lufs, max_tp=-1.5)
 if abs(gain_db) < 0.8 and (measured_tp is None or measured_tp <= -1.0):
  return
 with tempfile.NamedTemporaryFile(dir=path.parent, suffix='.mp3', delete=False) as tf:
  tmp = Path(tf.name)
 try:
  subprocess.run(
   ['ffmpeg', '-v', 'error', '-y', '-i', str(path),
    '-af', f'volume={gain_db:.2f}dB,alimiter=limit=0.95',
    '-ar', '24000', '-ac', '1', '-c:a', 'libmp3lame', '-b:a', '96k', str(tmp)],
   capture_output=True, timeout=60, check=True,
  )
  tmp.replace(path)
 finally:
  tmp.unlink(missing_ok=True)


def normalize_sfx_tag(raw):
 tag = str(raw or '').strip()
 if not TAG_RE.fullmatch(tag):
  raise Problem('标签仅支持 1～40 位中英文、数字、下划线或连字符，且不能含空格')
 return tag


SFX_ROLES = ('intro', 'outro', 'reaction', 'foley')
SFX_TIERS = ('core', 'extended')


def normalize_sfx_role(raw, default='foley'):
 val = str(raw or default).strip().lower()
 if val not in SFX_ROLES:
  raise Problem('无效的音效角色，仅支持 intro / outro / reaction / foley')
 return val


def normalize_sfx_tier(raw, default='extended'):
 val = str(raw or default).strip().lower()
 if val not in SFX_TIERS:
  raise Problem('无效的音效层级，仅支持 core / extended')
 return val


class SfxLibrary:
 def __init__(self, studio):
  self.studio = studio
  self.directory = studio.data_dir / 'sfx-library'
  self.draft_dir = self.directory / 'drafts'
  self.directory.mkdir(parents=True, exist_ok=True)
  self.draft_dir.mkdir(parents=True, exist_ok=True)
  with studio.connect() as c:
   c.execute('''CREATE TABLE IF NOT EXISTS sfx_library(
    id TEXT PRIMARY KEY,
    tag TEXT UNIQUE NOT NULL,
    title TEXT NOT NULL,
    prompt TEXT NOT NULL,
    duration_ms INTEGER NOT NULL,
    bytes INTEGER NOT NULL,
    sha256 TEXT NOT NULL,
    created REAL NOT NULL,
    doll_ids TEXT,
    status TEXT NOT NULL DEFAULT 'approved',
    role TEXT NOT NULL DEFAULT 'foley',
    tier TEXT NOT NULL DEFAULT 'extended'
   )''')
   cols = {r['name'] for r in c.execute('PRAGMA table_info(sfx_library)').fetchall()}
   if 'doll_ids' not in cols:
    c.execute('ALTER TABLE sfx_library ADD COLUMN doll_ids TEXT')
   if 'status' not in cols:
    c.execute("ALTER TABLE sfx_library ADD COLUMN status TEXT NOT NULL DEFAULT 'approved'")
   if 'role' not in cols:
    c.execute("ALTER TABLE sfx_library ADD COLUMN role TEXT NOT NULL DEFAULT 'foley'")
   if 'tier' not in cols:
    c.execute("ALTER TABLE sfx_library ADD COLUMN tier TEXT NOT NULL DEFAULT 'extended'")
   # Idempotently classify known existing talk-show intro/outro items
   c.execute("UPDATE sfx_library SET role='intro', tier='core' WHERE tag='脱口秀开场' AND role='foley'")
   c.execute("UPDATE sfx_library SET role='outro', tier='core' WHERE tag='谢幕退场' AND role='foley'")
  self._seed_builtins()

 def _seed_builtins(self):
  seed_dir = ROOT / 'data/audio/sfx'
  manifest_path = seed_dir / 'manifest.json'
  if not manifest_path.is_file():
   return
  try:
   entries = json.loads(manifest_path.read_text(encoding='utf-8'))
  except Exception:
   return
  if not isinstance(entries, list) or not entries:
   return
  with self.studio.connect() as c:
   existing_tags = {r['tag'] for r in c.execute('SELECT tag FROM sfx_library').fetchall()}
   existing_ids = {r['id'] for r in c.execute('SELECT id FROM sfx_library').fetchall()}
   for item in entries:
    if not isinstance(item, dict):
     continue
    sfx_id = str(item.get('id') or '').strip()
    tag = str(item.get('tag') or '').strip()
    if not sfx_id or not tag:
     continue
    src = seed_dir / f'{sfx_id}.mp3'
    if not src.is_file():
     continue
    dest = self.directory / f'{sfx_id}.mp3'
    if not dest.is_file():
     shutil.copyfile(src, dest)
    if sfx_id in existing_ids or tag in existing_tags:
     continue
    raw = dest.read_bytes()
    c.execute(
     'INSERT OR IGNORE INTO sfx_library(id,tag,title,prompt,duration_ms,bytes,sha256,created,doll_ids,status,role,tier) '
     'VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
     (
      sfx_id,
      tag,
      str(item.get('title') or tag),
      str(item.get('prompt') or ''),
      int(item.get('duration_ms') or 0),
      int(item.get('bytes') or len(raw)),
      str(item.get('sha256') or hashlib.sha256(raw).hexdigest()),
      float(item.get('created') or time.time()),
      item.get('doll_ids'),
      str(item.get('status') or 'approved'),
      str(item.get('role') or 'foley'),
      str(item.get('tier') or 'extended'),
     ),
    )
    existing_ids.add(sfx_id)
    existing_tags.add(tag)

 def dolls(self):
  return [
   {
    'doll_id': r['doll_id'],
    'name': r['name'],
    'short_name': r['short_name'],
    'icon': r.get('icon', ''),
   }
   for r in self.studio.roles
  ]

 def _all_doll_ids(self):
  return [r['doll_id'] for r in self.studio.roles]

 def normalize_doll_ids(self, raw_dolls, *, default_all=True):
  from .dolls import canonical_doll_id
  all_ids = self._all_doll_ids()
  if raw_dolls is None:
   if default_all:
    return list(all_ids)
   raise Problem('请至少选择一个适配玩偶')
  if isinstance(raw_dolls, str):
   items = [canonical_doll_id(x) for x in raw_dolls.split(',') if x.strip()]
  elif isinstance(raw_dolls, (list, tuple, set)):
   items = [canonical_doll_id(x) for x in raw_dolls if str(x or '').strip()]
  else:
   raise Problem('适配玩偶参数无效')
  valid = set(all_ids)
  for item in items:
   if item not in valid:
    raise Problem('包含未知的玩偶类型')
  selected = set(items)
  ordered = [d for d in all_ids if d in selected]
  if not ordered:
   raise Problem('请至少选择一个适配玩偶')
  return ordered

 def _parse_doll_ids(self, value):
  from .dolls import canonical_doll_id
  all_ids = self._all_doll_ids()
  if not value:
   return list(all_ids)
  try:
   parsed = json.loads(value)
  except (TypeError, ValueError):
   return list(all_ids)
  if not isinstance(parsed, list):
   return list(all_ids)
  selected = {canonical_doll_id(x) for x in parsed if str(x or '').strip()}
  ordered = [d for d in all_ids if d in selected]
  return ordered or list(all_ids)

 def _row_to_dict(self, row):
  keys = row.keys()
  return {
   'id': row['id'],
   'tag': row['tag'],
   'title': row['title'],
   'prompt': row['prompt'],
   'duration_ms': row['duration_ms'],
   'bytes': row['bytes'],
   'sha256': row['sha256'],
   'created': row['created'],
   'doll_ids': self._parse_doll_ids(row['doll_ids'] if 'doll_ids' in keys else None),
   'status': (row['status'] if 'status' in keys and row['status'] else 'approved'),
   'role': (row['role'] if 'role' in keys and row['role'] in SFX_ROLES else 'foley'),
   'tier': (row['tier'] if 'tier' in keys and row['tier'] in SFX_TIERS else 'extended'),
   'audio_url': f"sfx-library-media/{row['id']}.mp3",
  }

 def list(self, doll_ids=None, *, only_approved=False, tier=None, role=None, exclude_roles=None):
  from .dolls import canonical_doll_id
  with self.studio.connect() as c:
   rows = c.execute(
    "SELECT * FROM sfx_library ORDER BY CASE WHEN status='pending' THEN 0 ELSE 1 END, CASE WHEN tier='core' THEN 0 ELSE 1 END, created DESC, id DESC"
   ).fetchall()
  items = [self._row_to_dict(r) for r in rows]
  if only_approved:
   items = [it for it in items if it['status'] == 'approved']
  if tier:
   items = [it for it in items if it['tier'] == tier]
  if role:
   items = [it for it in items if it['role'] == role]
  if exclude_roles:
   excluded = set(exclude_roles)
   items = [it for it in items if it['role'] not in excluded]
  if doll_ids:
   required = {canonical_doll_id(d) for d in doll_ids if str(d or '').strip()}
   if required:
    items = [it for it in items if required.intersection(it['doll_ids'])]
  return {'items': items, 'dolls': self.dolls(), 'scene_packages': self.scene_packages()}

 def role_map(self):
  with self.studio.connect() as c:
   rows = c.execute('SELECT tag, role FROM sfx_library').fetchall()
  return {r['tag']: (r['role'] if r['role'] in SFX_ROLES else 'foley') for r in rows}

 def _raw_scene_packages(self):
  p = ROOT / 'data' / 'sfx_scene_packages.json'
  if not p.is_file():
   return []
  return json.loads(p.read_text(encoding='utf-8')).get('scene_packages') or []

 def valid_scene_package_ids(self):
  return {sp['id'] for sp in self._raw_scene_packages() if sp.get('id')}

 def scene_packages(self):
  tmap = self.tag_map()
  out = []
  for sp in self._raw_scene_packages():
   intro_tag = sp.get('intro_tag') or ''
   outro_tag = sp.get('outro_tag') or ''
   intro_ready = intro_tag in tmap
   outro_ready = outro_tag in tmap
   out.append({
    'id': sp['id'],
    'name': sp['name'],
    'description': sp.get('description', ''),
    'intro_tag': intro_tag,
    'outro_tag': outro_tag,
    'intro_ready': intro_ready,
    'outro_ready': outro_ready,
    'ready': intro_ready and outro_ready,
    'recommended_tags': sp.get('recommended_tags') or [],
   })
  return out

 def resolve_scene_sfx(self, scene_package):
  if not scene_package:
   return None, None
  tmap = self.tag_map()
  for sp in self._raw_scene_packages():
   if sp.get('id') == scene_package:
    intro = sp.get('intro_tag') if sp.get('intro_tag') in tmap else None
    outro = sp.get('outro_tag') if sp.get('outro_tag') in tmap else None
    return intro, outro
  return None, None

 def prompt_catalog(self):
  catalog_path = ROOT / 'data' / 'sfx_prompt_catalog.json'
  if not catalog_path.is_file():
   return {'version': '1.5.0', 'total_count': 0, 'categories': [], 'items': []}
  raw = json.loads(catalog_path.read_text(encoding='utf-8'))
  with self.studio.connect() as c:
   existing_tags = {r['tag'] for r in c.execute('SELECT tag FROM sfx_library').fetchall()}
  items = [
   {**it, 'already_in_library': it.get('tag') in existing_tags}
   for it in (raw.get('items') or [])
  ]
  return {
   'version': raw.get('version', '1.5.0'),
   'total_count': len(items),
   'categories': raw.get('categories') or [],
   'items': items,
  }

 def tag_map(self, *, only_approved=False):
  with self.studio.connect() as c:
   if only_approved:
    rows = c.execute("SELECT id, tag FROM sfx_library WHERE status='approved'").fetchall()
   else:
    rows = c.execute('SELECT id, tag FROM sfx_library').fetchall()
  result = {}
  for row in rows:
   p = self.directory / f"{row['id']}.mp3"
   if p.is_file():
    result[row['tag']] = p
  return result

 def media_path(self, filename):
  name = str(filename or '').strip()
  if re.fullmatch(r'sfx_[a-f0-9]{24}\.mp3', name):
   p = self.directory / name
   if p.is_file():
    return p
  if re.fullmatch(r'sfxd_[a-f0-9]{24}\.mp3', name):
   p = self.draft_dir / name
   if p.is_file():
    return p
  raise Problem('音效文件不存在', 404)

 def _resolve_audio_path(self, target_id, is_draft):
  tid = str(target_id or '').strip()
  if is_draft:
   if not re.fullmatch(r'sfxd_[a-f0-9]{24}', tid):
    raise Problem('无效草稿音效 ID')
   p = self.draft_dir / f'{tid}.mp3'
  else:
   if not re.fullmatch(r'sfx_[a-f0-9]{24}', tid):
    raise Problem('无效音效 ID')
   p = self.directory / f'{tid}.mp3'
  if not p.is_file():
   raise Problem('音效文件不存在或已过期', 404)
  return p

 def generate_prompt(self, description, model=None):
  desc = str(description or '').strip()
  if not 2 <= len(desc) <= 1000:
   raise Problem('请填写 2～1000 字的音效自然语言描述')
  chosen = model or provider_config()['model']
  if chosen not in {m['id'] for m in available_models()}:
   raise Problem('请选择可用的对白/文本模型')
  system_prompt = (ROOT / 'prompts/sfx_prompt.md').read_text()
  messages = [
   {'role': 'system', 'content': system_prompt},
   {'role': 'user', 'content': desc},
  ]
  if self.studio.provider and self.studio.provider is not qwen:
   result, _ = self.studio.provider(messages)
  else:
   result, _ = qwen(messages, model=chosen, temperature=0.65)
  if not isinstance(result, dict) or not str(result.get('prompt') or '').strip():
   raise Problem('大模型未能生成有效的音效 Prompt，请重试', 502)
  raw_tag = str(result.get('tag') or 'sfx_custom').strip()
  clean_tag = re.sub(r'[^A-Za-z0-9_\-\u4e00-\u9fff]+', '_', raw_tag).strip('_') or 'sfx_custom'
  title = str(result.get('title') or desc[:20]).strip()[:60]
  return {
   'title': title,
   'tag': clean_tag[:40],
   'duration_s': result.get('duration_s'),
   'prompt': str(result['prompt']).strip(),
  }

 def generate_draft(self, prompt):
  text = str(prompt or '').strip()
  if not 4 <= len(text) <= 4000:
   raise Problem('音效 Prompt 长度须为 4～4000 字符')
  from .volc import generate_sfx
  audio_bytes, meta = generate_sfx(text)
  draft_id = 'sfxd_' + secrets.token_hex(12)
  out_path = self.draft_dir / f'{draft_id}.mp3'
  out_path.write_bytes(audio_bytes)
  try:
   probe_mp3(out_path)
   normalize_sfx_audio(out_path)
   duration_ms = probe_mp3(out_path)
  except Problem:
   out_path.unlink(missing_ok=True)
   raise
  return {
   'draft_id': draft_id,
   'audio_url': f'sfx-library-media/{draft_id}.mp3?t={int(time.time() * 1000)}',
   'duration_ms': duration_ms,
   'prompt': text,
   'provider': meta,
  }

 def upload_draft(self, raw_bytes, filename=''):
  if not isinstance(raw_bytes, (bytes, bytearray)) or not 128 <= len(raw_bytes) <= 32 * 1024 * 1024:
   raise Problem('音效大小须在 128 B～32 MB 之间')
  draft_id = 'sfxd_' + secrets.token_hex(12)
  out_path = self.draft_dir / f'{draft_id}.mp3'
  with tempfile.NamedTemporaryFile(dir=self.draft_dir, suffix='.src', delete=False) as tf:
   tf.write(raw_bytes)
   src_path = Path(tf.name)
  try:
   subprocess.run(
    ['ffmpeg', '-v', 'error', '-y', '-i', str(src_path), '-vn',
     '-ar', '24000', '-ac', '1', '-c:a', 'libmp3lame', '-b:a', '96k', str(out_path)],
    capture_output=True, timeout=60, check=True,
   )
   probe_mp3(out_path)
   normalize_sfx_audio(out_path)
   duration_ms = probe_mp3(out_path)
  except Problem:
   out_path.unlink(missing_ok=True)
   raise
  except Exception:
   out_path.unlink(missing_ok=True)
   raise Problem('上传的音频格式不支持或无法解码，请使用 MP3 / WAV / M4A / OGG', 400) from None
  finally:
   src_path.unlink(missing_ok=True)
  stem = Path(str(filename or '')).stem.strip()[:60]
  return {
   'draft_id': draft_id,
   'audio_url': f'sfx-library-media/{draft_id}.mp3?t={int(time.time() * 1000)}',
   'duration_ms': duration_ms,
   'title': stem,
   'prompt': '',
  }

 def waveform(self, target_id, is_draft=False):
  from .ws_bridge import extract_peaks
  path = self._resolve_audio_path(target_id, is_draft)
  duration_ms = probe_mp3(path)
  peaks = extract_peaks(path)
  return {'id': target_id, 'duration_ms': duration_ms, 'peaks': peaks}

 def trim(self, target_id, *, is_draft=False, start_s=0.0, end_s=None, gain_db=0.0, fade_in_s=0.0, fade_out_s=0.0):
  src = self._resolve_audio_path(target_id, is_draft)
  total_ms = probe_mp3(src)
  total_s = total_ms / 1000.0
  start = max(0.0, float(start_s or 0.0))
  end = total_s if end_s is None else min(total_s, float(end_s))
  if end - start < 0.15:
   raise Problem('裁剪后时长不能少于 0.15 秒')
  gain = max(-24.0, min(18.0, float(gain_db or 0.0)))
  fade_in = max(0.0, min(5.0, float(fade_in_s or 0.0)))
  fade_out = max(0.0, min(5.0, float(fade_out_s or 0.0)))
  dur = end - start
  filters = [f'atrim=start={start:.3f}:end={end:.3f}', 'asetpts=PTS-STARTPTS']
  if abs(gain) >= 0.1:
   filters.append(f'volume={gain:.2f}dB')
  if fade_in > 0.01:
   filters.append(f'afade=t=in:st=0:d={min(fade_in, dur * 0.5):.3f}')
  if fade_out > 0.01:
   d = min(fade_out, dur * 0.5)
   filters.append(f'afade=t=out:st={max(0.0, dur - d):.3f}:d={d:.3f}')
  with tempfile.NamedTemporaryFile(dir=self.draft_dir, suffix='.mp3', delete=False) as tf:
   tmp = Path(tf.name)
  try:
   subprocess.run(
    ['ffmpeg', '-v', 'error', '-y', '-i', str(src), '-af', ','.join(filters),
     '-ar', '24000', '-ac', '1', '-c:a', 'libmp3lame', '-b:a', '96k', str(tmp)],
    capture_output=True, timeout=60, check=True,
   )
   new_ms = probe_mp3(tmp)
   raw = tmp.read_bytes()
   if is_draft:
    tmp.replace(src)
    return {
     'draft_id': target_id,
     'audio_url': f'sfx-library-media/{target_id}.mp3?t={int(time.time() * 1000)}',
     'duration_ms': new_ms,
    }
   sha = hashlib.sha256(raw).hexdigest()
   with self.studio.connect() as c:
    c.execute('BEGIN IMMEDIATE')
    row = c.execute('SELECT * FROM sfx_library WHERE id=?', (target_id,)).fetchone()
    if not row:
     raise Problem('音效不存在', 404)
    tmp.replace(src)
    c.execute('UPDATE sfx_library SET duration_ms=?, bytes=?, sha256=? WHERE id=?',
              (new_ms, len(raw), sha, target_id))
    updated = c.execute('SELECT * FROM sfx_library WHERE id=?', (target_id,)).fetchone()
   return {'item': self._row_to_dict(updated)}
  except Problem:
   tmp.unlink(missing_ok=True)
   raise
  except Exception:
   tmp.unlink(missing_ok=True)
   raise Problem('音轨裁剪失败', 500) from None

 def save_draft(self, draft_id, title, tag, prompt='', doll_ids=None, *, role='foley', tier='extended'):
  src = self._resolve_audio_path(draft_id, True)
  clean_title = str(title or '').strip()
  if not 1 <= len(clean_title) <= 60:
   raise Problem('音效名称须为 1～60 个字符')
  clean_tag = normalize_sfx_tag(tag)
  clean_role = normalize_sfx_role(role, default='foley')
  clean_tier = normalize_sfx_tier(tier, default='extended')
  selected_dolls = self.normalize_doll_ids(doll_ids, default_all=True)
  raw = src.read_bytes()
  duration_ms = probe_mp3(src)
  sha = hashlib.sha256(raw).hexdigest()
  sfx_id = 'sfx_' + secrets.token_hex(12)
  dest = self.directory / f'{sfx_id}.mp3'
  now = time.time()
  with self.studio.connect() as c:
   c.execute('BEGIN IMMEDIATE')
   if c.execute('SELECT 1 FROM sfx_library WHERE tag=?', (clean_tag,)).fetchone():
    raise Problem(f'标签「{clean_tag}」已存在，请换一个唯一标签', 409)
   src.replace(dest)
   c.execute('INSERT INTO sfx_library(id,tag,title,prompt,duration_ms,bytes,sha256,created,doll_ids,status,role,tier) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
             (sfx_id, clean_tag, clean_title, str(prompt or '').strip(), duration_ms, len(raw), sha, now, json.dumps(selected_dolls, ensure_ascii=False), 'approved', clean_role, clean_tier))
   row = c.execute('SELECT * FROM sfx_library WHERE id=?', (sfx_id,)).fetchone()
  return {'item': self._row_to_dict(row)}

 def create_pending_from_llm(self, tag, title, prompt, doll_ids=None, *, role='foley', tier='extended'):
  clean_tag = normalize_sfx_tag(tag)
  clean_title = str(title or clean_tag).strip()[:60] or clean_tag
  clean_prompt = str(prompt or '').strip()
  clean_role = normalize_sfx_role(role, default='foley')
  clean_tier = normalize_sfx_tier(tier, default='extended')
  if not 4 <= len(clean_prompt) <= 4000:
   raise Problem('自动生成音效的 Prompt 长度无效')
  with self.studio.connect() as c:
   existing = c.execute('SELECT * FROM sfx_library WHERE tag=?', (clean_tag,)).fetchone()
   if existing:
    return {'item': self._row_to_dict(existing), 'created': False}
  draft = self.generate_draft(clean_prompt)
  src = self._resolve_audio_path(draft['draft_id'], True)
  selected_dolls = self.normalize_doll_ids(doll_ids, default_all=True)
  raw = src.read_bytes()
  duration_ms = probe_mp3(src)
  sha = hashlib.sha256(raw).hexdigest()
  sfx_id = 'sfx_' + secrets.token_hex(12)
  dest = self.directory / f'{sfx_id}.mp3'
  now = time.time()
  with self.studio.connect() as c:
   c.execute('BEGIN IMMEDIATE')
   existing = c.execute('SELECT * FROM sfx_library WHERE tag=?', (clean_tag,)).fetchone()
   if existing:
    src.unlink(missing_ok=True)
    return {'item': self._row_to_dict(existing), 'created': False}
   src.replace(dest)
   c.execute('INSERT INTO sfx_library(id,tag,title,prompt,duration_ms,bytes,sha256,created,doll_ids,status,role,tier) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
             (sfx_id, clean_tag, clean_title, clean_prompt, duration_ms, len(raw), sha, now, json.dumps(selected_dolls, ensure_ascii=False), 'pending', clean_role, clean_tier))
   row = c.execute('SELECT * FROM sfx_library WHERE id=?', (sfx_id,)).fetchone()
  return {'item': self._row_to_dict(row), 'created': True}

 def approve(self, sfx_id):
  with self.studio.connect() as c:
   c.execute('BEGIN IMMEDIATE')
   row = c.execute('SELECT * FROM sfx_library WHERE id=?', (sfx_id,)).fetchone()
   if not row:
    raise Problem('音效不存在', 404)
   c.execute("UPDATE sfx_library SET status='approved' WHERE id=?", (sfx_id,))
   updated = c.execute('SELECT * FROM sfx_library WHERE id=?', (sfx_id,)).fetchone()
  return {'item': self._row_to_dict(updated)}

 def update(self, sfx_id, title, tag, doll_ids=None):
  clean_title = str(title or '').strip()
  if not 1 <= len(clean_title) <= 60:
   raise Problem('音效名称须为 1～60 个字符')
  clean_tag = normalize_sfx_tag(tag)
  selected_dolls = self.normalize_doll_ids(doll_ids, default_all=False) if doll_ids is not None else None
  with self.studio.connect() as c:
   c.execute('BEGIN IMMEDIATE')
   row = c.execute('SELECT * FROM sfx_library WHERE id=?', (sfx_id,)).fetchone()
   if not row:
    raise Problem('音效不存在', 404)
   if c.execute('SELECT 1 FROM sfx_library WHERE tag=? AND id!=?', (clean_tag, sfx_id)).fetchone():
    raise Problem(f'标签「{clean_tag}」已被其他音效占用', 409)
   if selected_dolls is not None:
    c.execute('UPDATE sfx_library SET title=?, tag=?, doll_ids=? WHERE id=?',
              (clean_title, clean_tag, json.dumps(selected_dolls, ensure_ascii=False), sfx_id))
   else:
    c.execute('UPDATE sfx_library SET title=?, tag=? WHERE id=?', (clean_title, clean_tag, sfx_id))
   updated = c.execute('SELECT * FROM sfx_library WHERE id=?', (sfx_id,)).fetchone()
  return {'item': self._row_to_dict(updated)}

 def update_dolls(self, sfx_id, doll_ids):
  selected_dolls = self.normalize_doll_ids(doll_ids, default_all=False)
  with self.studio.connect() as c:
   c.execute('BEGIN IMMEDIATE')
   row = c.execute('SELECT * FROM sfx_library WHERE id=?', (sfx_id,)).fetchone()
   if not row:
    raise Problem('音效不存在', 404)
   c.execute('UPDATE sfx_library SET doll_ids=? WHERE id=?', (json.dumps(selected_dolls, ensure_ascii=False), sfx_id))
   updated = c.execute('SELECT * FROM sfx_library WHERE id=?', (sfx_id,)).fetchone()
  return {'item': self._row_to_dict(updated)}

 def delete(self, sfx_id):
  with self.studio.connect() as c:
   c.execute('BEGIN IMMEDIATE')
   row = c.execute('SELECT id FROM sfx_library WHERE id=?', (sfx_id,)).fetchone()
   if not row:
    raise Problem('音效不存在', 404)
   c.execute('DELETE FROM sfx_library WHERE id=?', (sfx_id,))
  (self.directory / f'{sfx_id}.mp3').unlink(missing_ok=True)
  return {'ok': True, 'id': sfx_id}
