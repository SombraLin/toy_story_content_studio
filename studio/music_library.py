"""Server-managed music library for App music-dance creation."""
import hashlib, json, re, secrets, subprocess, tempfile, time
from pathlib import Path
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
    created REAL NOT NULL
   )''')

 def _row_to_admin(self, row):
  return {
   'id': row['id'],
   'title': row['title'],
   'duration_ms': row['duration_ms'],
   'bytes': row['bytes'],
   'sha256': row['sha256'],
   'filename': row['filename'],
   'created': row['created'],
   'audio_url': f"music-library-media/{row['id']}.mp3",
  }

 def _row_to_app(self, row):
  return {
   'id': row['id'],
   'title': row['title'],
   'duration_ms': row['duration_ms'],
   'audio_url': f"/api/v1/user-creations/music/library/{row['id']}/audio.mp3",
  }

 def list(self):
  with self.studio.connect() as c:
   rows = c.execute('SELECT * FROM music_library ORDER BY created DESC, id DESC').fetchall()
  return {'tracks': [self._row_to_admin(r) for r in rows]}

 def app_list(self):
  with self.studio.connect() as c:
   rows = c.execute('SELECT * FROM music_library ORDER BY created DESC, id DESC').fetchall()
  return {'tracks': [self._row_to_app(r) for r in rows]}

 def get(self, music_id):
  if not isinstance(music_id, str) or not re.fullmatch(r'ml_[0-9a-f]{16}', music_id):
   raise Problem('音乐不存在', 404)
  with self.studio.connect() as c:
   row = c.execute('SELECT * FROM music_library WHERE id=?', (music_id,)).fetchone()
  if not row:
   raise Problem('音乐不存在', 404)
  path = self.directory / f'{music_id}.mp3'
  if not path.is_file():
   raise Problem('音乐文件已丢失', 404)
  return {**self._row_to_admin(row), 'path': path}

 def add(self, raw, title='', filename=''):
  if not isinstance(raw, (bytes, bytearray)) or not 128 <= len(raw) <= MAX_BYTES:
   raise Problem('音乐大小须在 128 B～64 MB 之间', 413)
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
   try:
    probe = json.loads(subprocess.check_output(
     ['ffprobe', '-v', 'error', '-protocol_whitelist', 'file,pipe', '-format_whitelist', 'mp3,wav,mov',
      '-show_entries', 'format=duration:stream=codec_type,codec_name', '-of', 'json', str(src)],
     timeout=30, stderr=subprocess.PIPE
    ))
    if not probe.get('streams') or any(
     s.get('codec_type') != 'audio' or s.get('codec_name') not in (
      'mp3', 'aac', 'pcm_s16le', 'pcm_s24le', 'pcm_s32le', 'pcm_f32le', 'pcm_u8'
     ) for s in probe['streams']
    ):
     raise ValueError('unsupported stream')
    src_duration = float(probe['format']['duration'])
    if not MIN_DURATION_S <= src_duration <= MAX_DURATION_S:
     raise Problem('音乐时长须在 0.5 秒～5 分钟之间')
    subprocess.run(
     ['ffmpeg', '-v', 'error', '-y', '-protocol_whitelist', 'file,pipe', '-format_whitelist', 'mp3,wav,mov',
      '-i', str(src), '-vn', '-ac', '1', '-ar', '24000', '-c:a', 'libmp3lame', '-b:a', '96k', str(dst)],
     capture_output=True, timeout=240, check=True
    )
    from .audio_publish import measure
    measure(dst)
    duration = float(json.loads(subprocess.check_output(
     ['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'json', str(dst)],
     timeout=30
    ))['format']['duration'])
    if not MIN_DURATION_S <= duration <= MAX_DURATION_S:
     raise Problem('转码后时长须在 0.5 秒～5 分钟之间')
   except Problem:
    raise
   except (ValueError, KeyError, OSError, subprocess.SubprocessError):
    raise Problem('无法解码音频，或内容为静音；请选择 MP3、WAV、M4A') from None
   audio_bytes = dst.read_bytes()
   digest = hashlib.sha256(audio_bytes).hexdigest()
   music_id = 'ml_' + secrets.token_hex(8)
   target = self.directory / f'{music_id}.mp3'
   dst.replace(target)
   now = time.time()
   duration_ms = round(duration * 1000)
   with self.studio.connect() as c:
    c.execute(
     'INSERT INTO music_library(id,title,duration_ms,bytes,sha256,filename,created) VALUES(?,?,?,?,?,?,?)',
     (music_id, clean_title, duration_ms, len(audio_bytes), digest, clean_name or f'{clean_title}.mp3', now)
    )
  return {
   'id': music_id,
   'title': clean_title,
   'duration_ms': duration_ms,
   'bytes': len(audio_bytes),
   'sha256': digest,
   'filename': clean_name or f'{clean_title}.mp3',
   'created': now,
   'audio_url': f'music-library-media/{music_id}.mp3',
  }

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
  return {'ok': True, 'id': music_id}
