"""Server-managed music library for App music-dance creation."""
import hashlib, json, re, secrets, tempfile, time
from pathlib import Path
from .audio_publish import transcode_uploaded_audio
from .core import Problem

MAX_BYTES = 64 * 1024 * 1024
MAX_DURATION_S = 300.0
MIN_DURATION_S = 0.5


class MusicLibrary:
 def __init__(self, studio):
  self.studio = studio
  self.directory = studio.data_dir / 'music-library'
  self.directory.mkdir(parents=True, exist_ok=True)
  with studio.connect() as c:
   c.execute('''CREATE TABLE IF NOT EXISTS music_library(
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    duration_ms INTEGER NOT NULL,
    bytes INTEGER NOT NULL,
    sha256 TEXT NOT NULL,
    filename TEXT NOT NULL,
    created REAL NOT NULL,
    doll_ids TEXT
   )''')
   cols = {r['name'] for r in c.execute('PRAGMA table_info(music_library)').fetchall()}
   if 'doll_ids' not in cols:
    c.execute('ALTER TABLE music_library ADD COLUMN doll_ids TEXT')
   if 'oss_key' not in cols:
    c.execute('ALTER TABLE music_library ADD COLUMN oss_key TEXT')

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

 def normalize_doll_ids(self, raw_dolls, *, default_all=False):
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

 def _row_to_admin(self, row):
  return {
   'id': row['id'],
   'title': row['title'],
   'duration_ms': row['duration_ms'],
   'bytes': row['bytes'],
   'sha256': row['sha256'],
   'filename': row['filename'],
   'created': row['created'],
   'doll_ids': self._parse_doll_ids(row['doll_ids']),
   'audio_url': f"music-library-media/{row['id']}.mp3",
  }

 def _row_to_app(self, row):
  return {
   'id': row['id'],
   'title': row['title'],
   'duration_ms': row['duration_ms'],
   'doll_ids': self._parse_doll_ids(row['doll_ids']),
   'audio_url': f"/api/v1/user-creations/music/library/{row['id']}/audio.mp3",
  }

 def list(self):
  with self.studio.connect() as c:
   rows = c.execute('SELECT * FROM music_library ORDER BY created DESC, id DESC').fetchall()
  return {'tracks': [self._row_to_admin(r) for r in rows], 'dolls': self.dolls()}

 def app_list(self, doll_ids=None):
  from .dolls import canonical_doll_id
  with self.studio.connect() as c:
   rows = c.execute('SELECT * FROM music_library ORDER BY created DESC, id DESC').fetchall()
  tracks = [self._row_to_app(r) for r in rows]
  if doll_ids:
   required = [canonical_doll_id(d) for d in doll_ids if str(d or '').strip()]
   if required:
    tracks = [t for t in tracks if all(d in t['doll_ids'] for d in required)]
  return {'tracks': tracks}

 def get(self, music_id):
  if not isinstance(music_id, str) or not re.fullmatch(r'ml_[0-9a-f]{16}', music_id):
   raise Problem('音乐不存在', 404)
  with self.studio.connect() as c:
   row = c.execute('SELECT * FROM music_library WHERE id=?', (music_id,)).fetchone()
  if not row:
   raise Problem('音乐不存在', 404)
  path = self.directory / f'{music_id}.mp3'
  oss_key = row['oss_key'] if 'oss_key' in row.keys() else None
  if not oss_key and not path.is_file():
   raise Problem('音乐文件已丢失', 404)
  return {**self._row_to_admin(row), 'path': path, 'oss_key': oss_key}

 def audio_response(self, music_id, expires_in=1800):
  item = self.get(music_id)
  if item.get('oss_key'):
   from .oss_storage import OssStorage
   oss = OssStorage.load_optional()
   if oss is not None:
    return 'redirect', str(oss.presign_get(item['oss_key'], expires_in=expires_in)['url'])
  if not item['path'].is_file():
   raise Problem('音乐文件已丢失', 404)
  return 'file', item['path']

 def read_bytes(self, music_id):
  item = self.get(music_id)
  if item['path'].is_file():
   return item['path'].read_bytes()
  if item.get('oss_key'):
   from .oss_storage import OssStorage
   oss = OssStorage.load_optional()
   if oss is not None:
    return oss.get_bytes(item['oss_key'])
  raise Problem('音乐文件已丢失', 404)

 def migrate_all_to_oss(self):
  from .oss_storage import OssStorage
  oss = OssStorage.load_optional()
  if oss is None:
   return {'migrated': 0, 'skipped': 0, 'freed_bytes': 0}
  migrated = 0
  skipped = 0
  freed_bytes = 0
  with self.studio.connect() as c:
   rows = c.execute('SELECT id, oss_key FROM music_library ORDER BY created ASC').fetchall()
  for row in rows:
   mid = row['id']
   local = self.directory / f'{mid}.mp3'
   oss_key = row['oss_key']
   if not oss_key:
    if not local.is_file():
     skipped += 1
     continue
    key = f'ml/{mid}.mp3'
    oss.put_file(key, local, content_type='audio/mpeg')
    with self.studio.connect() as c:
     c.execute('UPDATE music_library SET oss_key=? WHERE id=?', (key, mid))
    migrated += 1
   else:
    skipped += 1
   if local.is_file():
    freed_bytes += local.stat().st_size
    local.unlink(missing_ok=True)
  return {'migrated': migrated, 'skipped': skipped, 'freed_bytes': freed_bytes}

 def add(self, raw, title='', filename='', doll_ids=None):
  if not isinstance(raw, (bytes, bytearray)) or not 128 <= len(raw) <= MAX_BYTES:
   raise Problem('音乐大小须在 128 B～64 MB 之间', 413)
  selected_dolls = self.normalize_doll_ids(doll_ids, default_all=(doll_ids is None))
  clean_name = Path(str(filename or '')).name[:120]
  clean_title = str(title or '').strip()
  if not clean_title and clean_name:
   clean_title = Path(clean_name).stem.strip()
  clean_title = clean_title[:100]
  if not clean_title:
   clean_title = '未命名音乐'
  with tempfile.TemporaryDirectory(dir=self.directory) as tmp:
   src = Path(tmp) / 'input'
   dst = Path(tmp) / 'audio.mp3'
   src.write_bytes(raw)
   duration = transcode_uploaded_audio(
    src, dst, MIN_DURATION_S, MAX_DURATION_S,
    '音乐时长须在 0.5 秒～5 分钟之间',
    '转码后时长须在 0.5 秒～5 分钟之间',
   )
   audio_bytes = dst.read_bytes()
   digest = hashlib.sha256(audio_bytes).hexdigest()
   music_id = 'ml_' + secrets.token_hex(8)
   oss_key = None
   from .oss_storage import OssStorage
   oss = OssStorage.load_optional()
   if oss is not None:
    oss_key = f'ml/{music_id}.mp3'
    oss.put_file(oss_key, dst, content_type='audio/mpeg')
   else:
    target = self.directory / f'{music_id}.mp3'
    dst.replace(target)
   now = time.time()
   duration_ms = round(duration * 1000)
   with self.studio.connect() as c:
    c.execute(
     'INSERT INTO music_library(id,title,duration_ms,bytes,sha256,filename,created,doll_ids,oss_key) VALUES(?,?,?,?,?,?,?,?,?)',
     (music_id, clean_title, duration_ms, len(audio_bytes), digest, clean_name or f'{clean_title}.mp3', now, json.dumps(selected_dolls), oss_key)
    )
  return {
   'id': music_id,
   'title': clean_title,
   'duration_ms': duration_ms,
   'bytes': len(audio_bytes),
   'sha256': digest,
   'filename': clean_name or f'{clean_title}.mp3',
   'created': now,
   'doll_ids': selected_dolls,
   'audio_url': f'music-library-media/{music_id}.mp3',
  }

 def update_dolls(self, music_id, doll_ids):
  self.get(music_id)
  selected_dolls = self.normalize_doll_ids(doll_ids, default_all=False)
  with self.studio.connect() as c:
   c.execute('UPDATE music_library SET doll_ids=? WHERE id=?', (json.dumps(selected_dolls), music_id))
   row = c.execute('SELECT * FROM music_library WHERE id=?', (music_id,)).fetchone()
  return self._row_to_admin(row)

 def rename(self, music_id, title):
  self.get(music_id)
  clean_title = str(title or '').strip() if isinstance(title, str) else ''
  if not clean_title or len(clean_title) > 100:
   raise Problem('音乐名称须为 1～100 字')
  with self.studio.connect() as c:
   c.execute('UPDATE music_library SET title=? WHERE id=?', (clean_title, music_id))
   row = c.execute('SELECT * FROM music_library WHERE id=?', (music_id,)).fetchone()
  return self._row_to_admin(row)

 def delete(self, music_id):
  item = self.get(music_id)
  with self.studio.connect() as c:
   c.execute('DELETE FROM music_library WHERE id=?', (music_id,))
  item['path'].unlink(missing_ok=True)
  if item.get('oss_key'):
   from .oss_storage import OssStorage
   oss = OssStorage.load_optional()
   if oss is not None:
    try: oss.delete_object(item['oss_key'])
    except Exception: pass
  return {'ok': True, 'id': music_id}
