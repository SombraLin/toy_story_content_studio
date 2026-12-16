"""Dialogue background music (BGM) library powered by Volcengine Seed-Audio 1.5 (30s loopable tracks)."""
import hashlib, json, re, secrets, shutil, subprocess, tempfile, time
from pathlib import Path
from .core import Problem, ROOT, available_models, provider_config, qwen

BUILTIN_BGMS = [
 ('开心', '欢快明朗，适合搞笑、派对、游戏、日常趣事与开心祝福'),
 ('温暖', '温柔治愈，适合日常关怀、友情陪伴、鼓励打气与通用祝福'),
 ('节日', '喜庆热闹，适合生日、新年、春节、圣诞、纪念日与节日庆祝'),
 ('忧伤', '柔和略带感伤，适合想念、告别、安慰失落与走心倾诉'),
]


def probe_bgm_mp3(path: Path) -> int:
 try:
  checked = subprocess.run(
   ['ffprobe', '-v', 'error', '-show_entries', 'format=duration:stream=codec_name', '-of', 'json', str(path)],
   capture_output=True, timeout=15, check=True,
  )
  probe = json.loads(checked.stdout)
  duration = float(probe['format']['duration'])
  if not 3.0 <= duration <= 300.0 or not probe.get('streams'):
   raise ValueError()
  return round(duration * 1000)
 except Exception:
  raise Problem('背景音乐解码校验失败（须为 3～300 秒有效音频）', 502) from None


def normalize_bgm_audio(path: Path, target_lufs: float = -20.0):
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


def normalize_bgm_name(raw):
 name = str(raw or '').strip()
 if not 1 <= len(name) <= 30 or any(c in name for c in '/\\'):
  raise Problem('背景音乐名称须为 1～30 个字符，且不能包含斜杠')
 return name


class BgmLibrary:
 def __init__(self, studio):
  self.studio = studio
  self.directory = studio.data_dir / 'bgm-library'
  self.draft_dir = self.directory / 'drafts'
  self.directory.mkdir(parents=True, exist_ok=True)
  self.draft_dir.mkdir(parents=True, exist_ok=True)
  with studio.connect() as c:
   c.execute('''CREATE TABLE IF NOT EXISTS bgm_library(
    id TEXT PRIMARY KEY,
    name TEXT UNIQUE NOT NULL,
    mood TEXT NOT NULL DEFAULT '',
    prompt TEXT NOT NULL DEFAULT '',
    duration_ms INTEGER NOT NULL,
    bytes INTEGER NOT NULL,
    sha256 TEXT NOT NULL,
    created REAL NOT NULL,
    is_builtin INTEGER NOT NULL DEFAULT 0
   )''')
  self._seed_builtins()

 def _seed_builtins(self):
  builtin_dir = ROOT / 'data/audio/background'
  with self.studio.connect() as c:
   existing = {r['name'] for r in c.execute('SELECT name FROM bgm_library').fetchall()}
   existing_ids = {r['id'] for r in c.execute('SELECT id FROM bgm_library').fetchall()}
   if builtin_dir.is_dir():
    for name, mood in BUILTIN_BGMS:
     src = builtin_dir / f'{name}.mp3'
     if not src.is_file():
      continue
     bgm_id = 'bgm_builtin_' + hashlib.sha256(name.encode()).hexdigest()[:12]
     dest = self.directory / f'{bgm_id}.mp3'
     if not dest.is_file():
      shutil.copyfile(src, dest)
     if name in existing or bgm_id in existing_ids:
      continue
     raw = dest.read_bytes()
     try:
      dur_ms = probe_bgm_mp3(dest)
     except Problem:
      dur_ms = 30000
     c.execute(
      'INSERT OR IGNORE INTO bgm_library(id,name,mood,prompt,duration_ms,bytes,sha256,created,is_builtin) VALUES(?,?,?,?,?,?,?,?,1)',
      (bgm_id, name, mood, '', dur_ms, len(raw), hashlib.sha256(raw).hexdigest(), time.time()),
     )
     existing.add(name)
     existing_ids.add(bgm_id)

   seed_dir = ROOT / 'data/audio/bgm'
   manifest_path = seed_dir / 'manifest.json'
   if manifest_path.is_file():
    try:
     entries = json.loads(manifest_path.read_text(encoding='utf-8'))
    except Exception:
     entries = []
    for item in entries if isinstance(entries, list) else []:
     if not isinstance(item, dict):
      continue
     bgm_id = str(item.get('id') or '').strip()
     name = str(item.get('name') or '').strip()
     if not bgm_id or not name:
      continue
     src = seed_dir / f'{bgm_id}.mp3'
     if not src.is_file():
      continue
     dest = self.directory / f'{bgm_id}.mp3'
     if not dest.is_file():
      shutil.copyfile(src, dest)
     if name in existing or bgm_id in existing_ids:
      continue
     raw = dest.read_bytes()
     c.execute(
      'INSERT OR IGNORE INTO bgm_library(id,name,mood,prompt,duration_ms,bytes,sha256,created,is_builtin) VALUES(?,?,?,?,?,?,?,?,?)',
      (
       bgm_id,
       name,
       str(item.get('mood') or ''),
       str(item.get('prompt') or ''),
       int(item.get('duration_ms') or 30000),
       int(item.get('bytes') or len(raw)),
       str(item.get('sha256') or hashlib.sha256(raw).hexdigest()),
       float(item.get('created') or time.time()),
       int(item.get('is_builtin') or 0),
      ),
     )
     existing.add(name)
     existing_ids.add(bgm_id)

 def _row_to_dict(self, row):
  return {
   'id': row['id'],
   'name': row['name'],
   'mood': row['mood'] or '',
   'prompt': row['prompt'] or '',
   'duration_ms': row['duration_ms'],
   'bytes': row['bytes'],
   'sha256': row['sha256'],
   'created': row['created'],
   'is_builtin': bool(row['is_builtin']),
   'audio_url': f"bgm-library-media/{row['id']}.mp3",
  }

 def list(self):
  with self.studio.connect() as c:
   rows = c.execute('SELECT * FROM bgm_library ORDER BY is_builtin DESC, created DESC, id DESC').fetchall()
  return {'items': [self._row_to_dict(r) for r in rows]}

 def catalog_names(self):
  with self.studio.connect() as c:
   rows = c.execute('SELECT name FROM bgm_library ORDER BY is_builtin DESC, created DESC, id DESC').fetchall()
  return [r['name'] for r in rows]

 def catalog_for_llm(self):
  with self.studio.connect() as c:
   rows = c.execute('SELECT name, mood FROM bgm_library ORDER BY is_builtin DESC, created DESC, id DESC').fetchall()
  return [{'name': r['name'], 'mood': r['mood'] or r['name']} for r in rows]

 def resolve_path(self, name):
  clean = str(name or '').strip()
  if not clean:
   return None
  with self.studio.connect() as c:
   row = c.execute('SELECT id FROM bgm_library WHERE name=?', (clean,)).fetchone()
  if row:
   p = self.directory / f"{row['id']}.mp3"
   if p.is_file():
    return p
  builtin = ROOT / 'data/audio/background' / f'{clean}.mp3'
  return builtin if builtin.is_file() else None

 def media_path(self, filename):
  name = str(filename or '').strip()
  if re.fullmatch(r'bgm_(?:builtin_[a-f0-9]{12}|[a-f0-9]{24})\.mp3', name):
   p = self.directory / name
   if p.is_file():
    return p
  if re.fullmatch(r'bgmd_[a-f0-9]{24}\.mp3', name):
   p = self.draft_dir / name
   if p.is_file():
    return p
  raise Problem('背景音乐文件不存在', 404)

 def _resolve_draft_path(self, draft_id):
  did = str(draft_id or '').strip()
  if not re.fullmatch(r'bgmd_[a-f0-9]{24}', did):
   raise Problem('无效背景音乐草稿 ID')
  p = self.draft_dir / f'{did}.mp3'
  if not p.is_file():
   raise Problem('背景音乐草稿不存在或已过期', 404)
  return p

 def generate_prompt(self, description, model=None):
  desc = str(description or '').strip()
  if not 2 <= len(desc) <= 1000:
   raise Problem('请填写 2～1000 字的背景音乐风格描述')
  chosen = model or provider_config()['model']
  if chosen not in {m['id'] for m in available_models()}:
   raise Problem('请选择可用的文本模型')
  system_prompt = (ROOT / 'prompts/bgm_prompt.md').read_text(encoding='utf-8')
  messages = [
   {'role': 'system', 'content': system_prompt},
   {'role': 'user', 'content': desc},
  ]
  if self.studio.provider and self.studio.provider is not qwen:
   result, _ = self.studio.provider(messages)
  else:
   result, _ = qwen(messages, model=chosen, temperature=0.65)
  if not isinstance(result, dict) or not str(result.get('prompt') or '').strip():
   raise Problem('大模型未能生成有效的背景音乐 Prompt，请重试', 502)
  return {
   'name': str(result.get('name') or '').strip()[:30],
   'mood': str(result.get('mood') or '').strip()[:120],
   'duration_s': int(result.get('duration_s') or 30),
   'prompt': str(result['prompt']).strip(),
  }

 def generate_draft(self, prompt):
  from .volc import generate_sfx
  text = str(prompt or '').strip()
  if not 4 <= len(text) <= 4000:
   raise Problem('背景音乐 Prompt 须为 4～4000 字')
  audio_bytes, meta = generate_sfx(text, timeout=120)
  draft_id = 'bgmd_' + secrets.token_hex(12)
  out_path = self.draft_dir / f'{draft_id}.mp3'
  out_path.write_bytes(audio_bytes)
  try:
   probe_bgm_mp3(out_path)
   normalize_bgm_audio(out_path)
   duration_ms = probe_bgm_mp3(out_path)
  except Problem:
   out_path.unlink(missing_ok=True)
   raise
  return {
   'draft_id': draft_id,
   'audio_url': f'bgm-library-media/{draft_id}.mp3?t={int(time.time() * 1000)}',
   'duration_ms': duration_ms,
   'prompt': text,
   'provider': meta,
  }

 def upload_draft(self, raw_bytes, filename=''):
  if not isinstance(raw_bytes, (bytes, bytearray)) or not 128 <= len(raw_bytes) <= 32 * 1024 * 1024:
   raise Problem('背景音乐大小须在 128 B～32 MB 之间')
  draft_id = 'bgmd_' + secrets.token_hex(12)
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
   probe_bgm_mp3(out_path)
   normalize_bgm_audio(out_path)
   duration_ms = probe_bgm_mp3(out_path)
  except Problem:
   out_path.unlink(missing_ok=True)
   raise
  except Exception:
   out_path.unlink(missing_ok=True)
   raise Problem('上传的音频格式不支持或无法解码，请使用 MP3 / WAV / M4A / OGG', 400) from None
  finally:
   src_path.unlink(missing_ok=True)
  stem = Path(str(filename or '')).stem.strip()[:30]
  return {
   'draft_id': draft_id,
   'audio_url': f'bgm-library-media/{draft_id}.mp3?t={int(time.time() * 1000)}',
   'duration_ms': duration_ms,
   'name': stem,
   'mood': '',
   'prompt': '',
  }

 def save_draft(self, draft_id, name, mood='', prompt=''):
  src = self._resolve_draft_path(draft_id)
  clean_name = normalize_bgm_name(name)
  clean_mood = str(mood or '').strip()[:120]
  raw = src.read_bytes()
  duration_ms = probe_bgm_mp3(src)
  sha = hashlib.sha256(raw).hexdigest()
  bgm_id = 'bgm_' + secrets.token_hex(12)
  dest = self.directory / f'{bgm_id}.mp3'
  now = time.time()
  with self.studio.connect() as c:
   c.execute('BEGIN IMMEDIATE')
   if c.execute('SELECT 1 FROM bgm_library WHERE name=?', (clean_name,)).fetchone():
    raise Problem(f'背景音乐名称「{clean_name}」已存在，请换一个名称', 409)
   src.replace(dest)
   c.execute(
    'INSERT INTO bgm_library(id,name,mood,prompt,duration_ms,bytes,sha256,created,is_builtin) VALUES(?,?,?,?,?,?,?,?,0)',
    (bgm_id, clean_name, clean_mood, str(prompt or '').strip(), duration_ms, len(raw), sha, now),
   )
   row = c.execute('SELECT * FROM bgm_library WHERE id=?', (bgm_id,)).fetchone()
  return {'item': self._row_to_dict(row)}

 def update(self, bgm_id, name, mood=''):
  clean_name = normalize_bgm_name(name)
  clean_mood = str(mood or '').strip()[:120]
  with self.studio.connect() as c:
   c.execute('BEGIN IMMEDIATE')
   row = c.execute('SELECT * FROM bgm_library WHERE id=?', (bgm_id,)).fetchone()
   if not row:
    raise Problem('背景音乐不存在', 404)
   if c.execute('SELECT 1 FROM bgm_library WHERE name=? AND id!=?', (clean_name, bgm_id)).fetchone():
    raise Problem(f'名称「{clean_name}」已被其他背景音乐占用', 409)
   c.execute('UPDATE bgm_library SET name=?, mood=? WHERE id=?', (clean_name, clean_mood, bgm_id))
   updated = c.execute('SELECT * FROM bgm_library WHERE id=?', (bgm_id,)).fetchone()
  return {'item': self._row_to_dict(updated)}

 def delete(self, bgm_id):
  with self.studio.connect() as c:
   c.execute('BEGIN IMMEDIATE')
   row = c.execute('SELECT id, is_builtin FROM bgm_library WHERE id=?', (bgm_id,)).fetchone()
   if not row:
    raise Problem('背景音乐不存在', 404)
   if row['is_builtin']:
    raise Problem('系统内置默认背景音乐不可删除，可修改场景描述或新增其他背景音乐', 400)
   c.execute('DELETE FROM bgm_library WHERE id=?', (bgm_id,))
  (self.directory / f'{bgm_id}.mp3').unlink(missing_ok=True)
  return {'deleted': bgm_id}
