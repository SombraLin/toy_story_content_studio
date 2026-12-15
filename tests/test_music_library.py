import json, subprocess, tempfile, threading, unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from server import Server
from studio.core import Studio


class FakeAccounts:
 def verify(self, headers):
  if headers.get('apptoken') == 'ok-token' and headers.get('refreshtoken') == 'ok-refresh':
   return 'user_42'
  from studio.app_content import fail
  fail('UNAUTHENTICATED', '请先登录 App', 401)

 def owns(self, headers, sns):
  return None


def make_test_wav(seconds=2.0):
 return subprocess.check_output([
  'ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', f'sine=frequency=440:duration={seconds}',
  '-ar', '16000', '-ac', '1', '-f', 'wav', 'pipe:1'
 ])


class MusicLibraryTests(unittest.TestCase):
 def setUp(self):
  self.tmp = tempfile.TemporaryDirectory()
  self.studio = Studio(Path(self.tmp.name))
  self.code = 'test-access-code-123456'
  self.server = Server(('127.0.0.1', 0), self.studio, self.code)
  self.server.app_content.accounts = FakeAccounts()
  self.port = self.server.server_address[1]
  self.base = f'http://127.0.0.1:{self.port}'
  self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
  self.thread.start()
  self.cookie = self._login()

 def tearDown(self):
  self.server.shutdown()
  self.server.server_close()
  self.tmp.cleanup()

 def _login(self):
  req = Request(
   f'{self.base}/api/auth/setup',
   data=json.dumps({'code': self.code,'username':'test.admin','name':'测试管理员','password':'test-password-123456'}).encode(),
   headers={'Content-Type': 'application/json', 'X-Studio-Request': '1'}
  )
  with urlopen(req) as r:
   return r.headers.get('Set-Cookie').split(';', 1)[0]

 def _req(self, path, data=None, headers=None, method=None):
  h = dict(headers or {})
  body = None
  if isinstance(data, (bytes, bytearray)):
   body = bytes(data)
  elif data is not None:
   body = json.dumps(data).encode()
   h.setdefault('Content-Type', 'application/json')
  req = Request(f'{self.base}{path}', data=body, headers=h, method=method)
  with urlopen(req) as r:
   return r.status, r.headers, r.read()

 def test_admin_and_app_music_library_flow(self):
  admin_h = {'Cookie': self.cookie, 'X-Studio-Request': '1'}
  app_h = {'apptoken': 'ok-token', 'refreshtoken': 'ok-refresh'}

  # 1. Static page served
  status, _, html = self._req('/music-library.html')
  self.assertEqual(status, 200)
  self.assertIn('APP 音乐库管理', html.decode())

  # 2. Empty initially
  _, _, raw = self._req('/api/music-library', headers=admin_h)
  self.assertEqual(json.loads(raw)['tracks'], [])

  # 3. Upload a track
  wav = make_test_wav(2.0)
  status, _, raw = self._req(
   '/api/music-library/upload?title=TestSong&filename=demo.wav',
   data=wav,
   headers={**admin_h, 'Content-Type': 'application/octet-stream'}
  )
  self.assertEqual(status, 201)
  track = json.loads(raw)
  self.assertTrue(track['id'].startswith('ml_'))
  self.assertEqual(track['title'], 'TestSong')
  self.assertGreaterEqual(track['duration_ms'], 1800)

  # 4. Admin audio preview + Range
  status, hdrs, audio_full = self._req(f"/music-library-media/{track['id']}.mp3", headers=admin_h)
  self.assertEqual(status, 200)
  self.assertGreater(len(audio_full), 100)
  status, hdrs, audio_part = self._req(
   f"/music-library-media/{track['id']}.mp3",
   headers={**admin_h, 'Range': 'bytes=0-99'}
  )
  self.assertEqual(status, 206)
  self.assertEqual(len(audio_part), 100)

  # 5. Rename track
  status, _, raw = self._req('/api/music-library/rename', data={'id': track['id'], 'title': 'Cowboy Dance'}, headers=admin_h)
  self.assertEqual(status, 200)
  self.assertEqual(json.loads(raw)['title'], 'Cowboy Dance')

  # 6. App lists music library & previews audio
  status, _, raw = self._req('/api/v1/user-creations/music/library', headers=app_h)
  self.assertEqual(status, 200)
  tracks = json.loads(raw)['tracks']
  self.assertEqual(len(tracks), 1)
  self.assertEqual(tracks[0]['title'], 'Cowboy Dance')

  status, _, app_audio = self._req(f"/api/v1/user-creations/music/library/{track['id']}/audio.mp3", headers=app_h)
  self.assertEqual(status, 200)
  self.assertEqual(app_audio, audio_full)

  # 7. App creates dance from library (without uploading audio bytes)
  payload = {
   'device': {'sn': 'SN123456', 'doll_id': 'MINI-WOODY'},
   'partner': None,
   'title': 'My Cowboy Dance',
   'style': 'auto',
   'library_music_id': track['id'],
  }
  # Prevent background generation thread from touching external resources in unit test
  orig_gen = self.server.app_content.generate_music
  self.server.app_content.generate_music = lambda cid: None
  try:
   status, _, raw = self._req(
    '/api/v1/user-creations/music',
    data=payload,
    headers={**app_h, 'Idempotency-Key': 'idem-key-12345678'}
   )
   self.assertEqual(status, 202)
   created = json.loads(raw)
   self.assertTrue(created['content_id'].startswith('uc_'))
   # Idempotency check
   status2, _, raw2 = self._req(
    '/api/v1/user-creations/music',
    data=payload,
    headers={**app_h, 'Idempotency-Key': 'idem-key-12345678'}
   )
   self.assertEqual(status2, 202)
   self.assertEqual(json.loads(raw2)['content_id'], created['content_id'])
  finally:
   self.server.app_content.generate_music = orig_gen

  # 8. Delete track from library
  status, _, raw = self._req('/api/music-library/delete', data={'id': track['id']}, headers=admin_h)
  self.assertEqual(status, 200)
  self.assertTrue(json.loads(raw)['ok'])

  # Library is now empty, audio returns 404, but created dance still exists
  _, _, raw = self._req('/api/v1/user-creations/music/library', headers=app_h)
  self.assertEqual(json.loads(raw)['tracks'], [])
  with self.assertRaises(HTTPError) as ctx:
   self._req(f"/api/v1/user-creations/music/library/{track['id']}/audio.mp3", headers=app_h)
  self.assertEqual(ctx.exception.code, 404)

  status, _, detail_raw = self._req(f"/api/v1/user-creations/{created['content_id']}", headers=app_h)
  self.assertEqual(status, 200)
  self.assertEqual(json.loads(detail_raw)['title'], 'My Cowboy Dance')

 def test_upload_mp3_with_cover_art_and_reject_video(self):
  admin_h = {'Cookie': self.cookie, 'X-Studio-Request': '1', 'Content-Type': 'application/octet-stream'}
  with tempfile.TemporaryDirectory() as d:
   mp3_with_cover = Path(d) / 'cover.mp3'
   subprocess.run([
    'ffmpeg', '-v', 'error', '-y',
    '-f', 'lavfi', '-i', 'sine=frequency=440:duration=2.0',
    '-f', 'lavfi', '-i', 'color=c=red:s=64x64:d=1',
    '-map', '0:a', '-map', '1:v',
    '-c:a', 'libmp3lame', '-b:a', '96k',
    '-c:v', 'mjpeg', '-disposition:v:0', 'attached_pic',
    '-id3v2_version', '3',
    str(mp3_with_cover)
   ], check=True)
   status, _, raw = self._req(
    '/api/music-library/upload?title=CoverSong&filename=cover.mp3',
    data=mp3_with_cover.read_bytes(),
    headers=admin_h
   )
   self.assertEqual(status, 201)
   self.assertEqual(json.loads(raw)['title'], 'CoverSong')

   video_mov = Path(d) / 'video.mov'
   subprocess.run([
    'ffmpeg', '-v', 'error', '-y',
    '-f', 'lavfi', '-i', 'sine=frequency=440:duration=2.0',
    '-f', 'lavfi', '-i', 'color=c=blue:s=64x64:d=2.0',
    '-c:a', 'aac', '-c:v', 'mpeg4',
    str(video_mov)
   ], check=True)
   with self.assertRaises(HTTPError) as ctx:
    self._req(
     '/api/music-library/upload?title=Video&filename=video.mov',
     data=video_mov.read_bytes(),
     headers=admin_h
    )
   self.assertEqual(ctx.exception.code, 400)

 def test_music_library_doll_compatibility(self):
  admin_h = {'Cookie': self.cookie, 'X-Studio-Request': '1'}
  app_h = {'apptoken': 'ok-token', 'refreshtoken': 'ok-refresh'}
  wav = make_test_wav(1.5)

  # 1. Default upload supports all dolls
  status, _, raw = self._req(
   '/api/music-library/upload?title=AllDolls&filename=all.wav',
   data=wav,
   headers={**admin_h, 'Content-Type': 'application/octet-stream'}
  )
  self.assertEqual(status, 201)
  all_track = json.loads(raw)
  self.assertEqual(len(all_track['doll_ids']), 6)

  # 2. Upload restricted to Woody & Buzz
  status, _, raw = self._req(
   '/api/music-library/upload?title=DuoOnly&filename=duo.wav&doll_ids=MINI-WOODY,MINI-BUZZ',
   data=wav,
   headers={**admin_h, 'Content-Type': 'application/octet-stream'}
  )
  self.assertEqual(status, 201)
  duo_track = json.loads(raw)
  self.assertEqual(duo_track['doll_ids'], ['MINI-BUZZ', 'MINI-WOODY'])

  # 3. Empty doll_ids rejected
  with self.assertRaises(HTTPError) as ctx:
   self._req(
    '/api/music-library/upload?title=None&filename=none.wav&doll_ids=',
    data=wav,
    headers={**admin_h, 'Content-Type': 'application/octet-stream'}
   )
  self.assertEqual(ctx.exception.code, 400)

  # 4. App library filtering (no filter, single doll, dual dolls)
  _, _, raw = self._req('/api/v1/user-creations/music/library', headers=app_h)
  self.assertEqual(len(json.loads(raw)['tracks']), 2)

  _, _, raw = self._req('/api/v1/user-creations/music/library?doll_id=MINI-WOODY', headers=app_h)
  self.assertEqual({t['id'] for t in json.loads(raw)['tracks']}, {all_track['id'], duo_track['id']})

  _, _, raw = self._req('/api/v1/user-creations/music/library?doll_id=MINI-REX', headers=app_h)
  self.assertEqual([t['id'] for t in json.loads(raw)['tracks']], [all_track['id']])

  _, _, raw = self._req('/api/v1/user-creations/music/library?doll_id=MINI-WOODY&partner_doll_id=MINI-BUZZ', headers=app_h)
  self.assertEqual({t['id'] for t in json.loads(raw)['tracks']}, {all_track['id'], duo_track['id']})

  _, _, raw = self._req('/api/v1/user-creations/music/library?doll_id=MINI-WOODY&partner_doll_id=MINI-REX', headers=app_h)
  self.assertEqual([t['id'] for t in json.loads(raw)['tracks']], [all_track['id']])

  # 5. Creation enforces doll compatibility (solo & dual intersection)
  with self.assertRaises(HTTPError) as ctx:
   self._req(
    '/api/v1/user-creations/music',
    data={'device': {'sn': 'SN123456', 'doll_id': 'MINI-REX'}, 'partner': None, 'title': 'Solo', 'style': 'auto', 'library_music_id': duo_track['id']},
    headers={**app_h, 'Idempotency-Key': 'idem-unsupported-solo'}
   )
  self.assertEqual(ctx.exception.code, 400)

  with self.assertRaises(HTTPError) as ctx:
   self._req(
    '/api/v1/user-creations/music',
    data={'device': {'sn': 'SN123456', 'doll_id': 'MINI-WOODY'}, 'partner': {'sn': 'SN654321', 'doll_id': 'MINI-REX'}, 'title': 'Dual', 'style': 'auto', 'library_music_id': duo_track['id']},
    headers={**app_h, 'Idempotency-Key': 'idem-unsupported-dual'}
   )
  self.assertEqual(ctx.exception.code, 400)

  # 6. Admin updates supported dolls on existing track
  with self.assertRaises(HTTPError) as ctx:
   self._req('/api/music-library/dolls', data={'id': duo_track['id'], 'doll_ids': []}, headers=admin_h)
  self.assertEqual(ctx.exception.code, 400)

  status, _, raw = self._req('/api/music-library/dolls', data={'id': duo_track['id'], 'doll_ids': ['MINI-WOODY', 'MINI-REX']}, headers=admin_h)
  self.assertEqual(status, 200)
  self.assertEqual(json.loads(raw)['doll_ids'], ['MINI-WOODY', 'MINI-REX'])

  _, _, raw = self._req('/api/v1/user-creations/music/library?doll_id=MINI-REX', headers=app_h)
  self.assertEqual({t['id'] for t in json.loads(raw)['tracks']}, {all_track['id'], duo_track['id']})


if __name__ == '__main__':
 unittest.main()
