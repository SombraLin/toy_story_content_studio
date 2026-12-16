import json, shutil, subprocess, tempfile, unittest
from pathlib import Path
from unittest.mock import patch

from studio.core import Problem, Studio
from studio.tts_markup import plain_text, validate_markup
from studio.sfx_mixer import compute_norm_gain_db, split_sfx_segments, synthesize_with_sfx
from studio.user_creation import UserCreation
from studio.custom import Custom
from studio.publication import Publisher


def make_test_mp3(path: Path, freq=440, duration=0.4):
 subprocess.run(
  ['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', f'sine=frequency={freq}:duration={duration}',
   '-ar', '24000', '-ac', '1', '-c:a', 'libmp3lame', '-b:a', '96k', str(path)],
  check=True, capture_output=True,
 )
 return path.read_bytes()


class SfxLibraryTests(unittest.TestCase):
 def setUp(self):
  self.tmp = Path(tempfile.mkdtemp(prefix='sfx-test-'))
  self.studio = Studio(self.tmp / 'data')
  # Verify release seed bundle populated default SFX and BGM libraries, then clear seeded rows
  # so unit tests below can test creating tags like ba_dum_tss / studio_laugh / 轻快喜剧 from scratch.
  self.assertGreaterEqual(len(self.studio.sfx_library.list()['items']), 70)
  self.assertGreaterEqual(len(self.studio.bgm_library.list()['items']), 12)
  with self.studio.connect() as c:
   c.execute('DELETE FROM sfx_library')
   c.execute('DELETE FROM bgm_library WHERE is_builtin=0')

 def tearDown(self):
  shutil.rmtree(self.tmp, ignore_errors=True)

 def test_llm_prompt_generate_trim_save_update_delete(self):
  def fake_provider(messages):
   return {
    'title': '冷笑话鼓点',
    'tag': 'ba_dum_tss',
    'duration_s': 2,
    'prompt': 'Audio Duration: 2s。\n【限制】禁止人声。\n【BGM】原声爵士架子鼓。\n【收尾】干净结束。',
   }, {}

  self.studio.provider = fake_provider
  prompt_res = self.studio.sfx_library.generate_prompt('2秒冷笑话鼓点')
  self.assertEqual(prompt_res['tag'], 'ba_dum_tss')
  self.assertIn('Audio Duration: 2s', prompt_res['prompt'])

  sample_mp3 = make_test_mp3(self.tmp / 'sample.mp3', freq=520, duration=1.0)
  with patch('studio.volc.generate_sfx', return_value=(sample_mp3, {'model': 'seed-audio-1.5'})):
   draft = self.studio.sfx_library.generate_draft(prompt_res['prompt'])
  self.assertTrue(draft['draft_id'].startswith('sfxd_'))
  self.assertGreaterEqual(draft['duration_ms'], 900)

  wf = self.studio.sfx_library.waveform(draft['draft_id'], is_draft=True)
  self.assertTrue(len(wf['peaks']) > 0)

  trimmed = self.studio.sfx_library.trim(draft['draft_id'], is_draft=True, start_s=0.1, end_s=0.5, gain_db=2.0, fade_in_s=0.05, fade_out_s=0.05)
  self.assertLessEqual(trimmed['duration_ms'], 550)
  self.assertGreaterEqual(trimmed['duration_ms'], 300)

  saved = self.studio.sfx_library.save_draft(draft['draft_id'], '经典鼓点', 'ba_dum_tss', prompt_res['prompt'])
  item = saved['item']
  self.assertEqual(item['tag'], 'ba_dum_tss')
  self.assertIn('ba_dum_tss', self.studio.sfx_library.tag_map())

  updated = self.studio.sfx_library.update(item['id'], '经典冷笑话鼓点', 'rimshot_01')
  self.assertEqual(updated['item']['tag'], 'rimshot_01')
  self.assertEqual(updated['item']['title'], '经典冷笑话鼓点')

  self.studio.sfx_library.delete(item['id'])
  self.assertNotIn(item['id'], {x['id'] for x in self.studio.sfx_library.list()['items']})

  up = self.studio.sfx_library.upload_draft(sample_mp3, filename='custom_whip.mp3')
  self.assertTrue(up['draft_id'].startswith('sfxd_'))
  self.assertEqual(up['title'], 'custom_whip')
  self.assertGreaterEqual(up['duration_ms'], 900)

  # Verify HTTP media playback endpoint returns 200 audio/mpeg
  import http.cookiejar, threading, urllib.request
  from server import Server
  srv = Server(('127.0.0.1', 0), self.studio, 'test-access-code-long-enough')
  th = threading.Thread(target=srv.serve_forever, daemon=True)
  th.start()
  base = f'http://127.0.0.1:{srv.server_port}'
  opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
  try:
   req = urllib.request.Request(
    base + '/api/auth/setup',
    data=json.dumps({'code': 'test-access-code-long-enough', 'username': 'sfx.admin', 'name': '管理员', 'password': 'test-password-123456'}).encode(),
    headers={'Content-Type': 'application/json', 'X-Studio-Request': '1'},
   )
   with opener.open(req, timeout=10) as r:
    self.assertEqual(r.status, 200)
   with opener.open(base + '/' + up['audio_url'], timeout=10) as r:
    self.assertEqual(r.status, 200)
    self.assertEqual(r.headers.get('Content-Type'), 'audio/mpeg')
    self.assertGreater(len(r.read()), 500)
   with opener.open(base + '/api/sfx-library/prompt-catalog', timeout=10) as r:
    self.assertEqual(r.status, 200)
    cat_payload = json.loads(r.read().decode('utf-8'))
    self.assertGreaterEqual(cat_payload['total_count'], 100)
    self.assertEqual(len(cat_payload['items']), cat_payload['total_count'])
    self.assertGreaterEqual(len(cat_payload['categories']), 8)
    first_preset = next(x for x in cat_payload['items'] if not x['already_in_library'])
    self.assertFalse(first_preset['already_in_library'])

   # Saving an item matching a preset tag marks already_in_library=True
   self.studio.sfx_library.save_draft(up['draft_id'], first_preset['title'], first_preset['tag'], first_preset['prompt'])
   refreshed_catalog = self.studio.sfx_library.prompt_catalog()
   matched = next(x for x in refreshed_catalog['items'] if x['tag'] == first_preset['tag'])
   self.assertTrue(matched['already_in_library'])
  finally:
   srv.shutdown()
   srv.server_close()
   th.join(2)

 def test_sfx_mixer_and_tts_markup_with_sfx(self):
  sfx_mp3 = make_test_mp3(self.tmp / 'sfx.mp3', freq=880, duration=0.4)
  tts_mp3 = make_test_mp3(self.tmp / 'tts.mp3', freq=330, duration=0.5)
  draft_mp3 = self.tmp / 'sfx_draft.mp3'
  draft_mp3.write_bytes(sfx_mp3)
  with patch('studio.volc.generate_sfx', return_value=(sfx_mp3, {'model': 'seed-audio-1.5'})):
   draft = self.studio.sfx_library.generate_draft('Audio Duration: 1s。测试音效')
  self.studio.sfx_library.save_draft(draft['draft_id'], '掌声', 'studio_laugh', 'test')

  # Verify markup validation accepts [sfx:studio_laugh]
  marked = validate_markup('[excited]讲个笑话给你听[sfx:studio_laugh]', '讲个笑话给你听')
  self.assertIn('[sfx:studio_laugh]', marked)
  self.assertEqual(plain_text(marked), '讲个笑话给你听')

  # Verify split & ffmpeg concatenation
  sfx_map = self.studio.sfx_library.tag_map()
  segs = split_sfx_segments('[excited]讲个笑话给你听[sfx:studio_laugh]', sfx_map)
  self.assertEqual([k for k, _ in segs], ['tts', 'sfx'])
  # Tag-only fragment before [sfx:...] must carry forward onto spoken text, never invoke TTS with empty text
  carry_segs = split_sfx_segments('[shouting][sfx:studio_laugh]胡迪你给我等着！', sfx_map)
  self.assertEqual([k for k, _ in carry_segs], ['sfx', 'tts'])
  self.assertEqual(carry_segs[1][1], '[shouting]胡迪你给我等着！')

  calls = []
  def fake_tts(seg_text):
   calls.append(seg_text)
   return tts_mp3, {'mock': True}

  mixed_bytes, meta = synthesize_with_sfx(marked, sfx_map, fake_tts)
  self.assertEqual(calls, ['[excited]讲个笑话给你听'])
  self.assertTrue(meta['sfx_applied'])
  out_file = self.tmp / 'mixed.mp3'
  out_file.write_bytes(mixed_bytes)
  probe = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'json', str(out_file)], capture_output=True, check=True)
  dur = float(json.loads(probe.stdout)['format']['duration'])
  # 0.5s speech + 0.4s trailing SFX overlapped by 0.25s => ~0.65s (not hard 0.9s concat)
  self.assertGreater(dur, 0.55)
  self.assertLess(dur, 0.85)
  self.assertEqual(meta.get('mix_mode'), 'timeline_amix_v3')
  self.assertTrue(meta.get('loudness_normalized'))

  # Verify explicit role='intro' + role='outro' via intro_tag/outro_tag
  intro_mp3 = make_test_mp3(self.tmp / 'intro.mp3', freq=620, duration=4.0)
  outro_mp3 = make_test_mp3(self.tmp / 'outro.mp3', freq=480, duration=4.0)
  with patch('studio.volc.generate_sfx', return_value=(intro_mp3, {'model': 'seed-audio-1.5'})):
   d_in = self.studio.sfx_library.generate_draft('Audio Duration: 4s。新闻开场')
  self.studio.sfx_library.save_draft(d_in['draft_id'], '新闻开场', 'news_intro', 'test', role='intro', tier='core')
  with patch('studio.volc.generate_sfx', return_value=(outro_mp3, {'model': 'seed-audio-1.5'})):
   d_out = self.studio.sfx_library.generate_draft('Audio Duration: 4s。新闻落幕')
  self.studio.sfx_library.save_draft(d_out['draft_id'], '新闻落幕', 'news_outro', 'test', role='outro', tier='core')
  intro_tag, outro_tag = self.studio.sfx_library.resolve_scene_sfx('news_broadcast')
  self.assertEqual((intro_tag, outro_tag), ('news_intro', 'news_outro'))
  mixed_io, meta_io = synthesize_with_sfx(
   '[excited]欢迎收看玩具星际快讯！',
   self.studio.sfx_library.tag_map(),
   fake_tts,
   role_map=self.studio.sfx_library.role_map(),
   intro_tag=intro_tag,
   outro_tag=outro_tag,
  )
  self.assertEqual(meta_io.get('sfx_count'), 2)
  self.assertGreater(len(mixed_io), 2000)

  # Verify loudness normalization math: loud clip gets attenuated, quiet clip gets boosted without clipping peak
  self.assertAlmostEqual(compute_norm_gain_db(-11.89, 3.86, target_lufs=-18.0), -6.11, places=2)
  self.assertAlmostEqual(compute_norm_gain_db(-36.10, -11.62, target_lufs=-19.5), 10.12, places=2)
  self.assertAlmostEqual(compute_norm_gain_db(-22.77, -8.22, target_lufs=-19.5), 3.27, places=2)

 def test_user_creation_tag_tts_markup_receives_available_sfx(self):
  sfx_mp3 = make_test_mp3(self.tmp / 'laugh.mp3', freq=660, duration=0.4)
  with patch('studio.volc.generate_sfx', return_value=(sfx_mp3, {'model': 'seed-audio-1.5'})):
   draft = self.studio.sfx_library.generate_draft('Audio Duration: 1s。爆笑')
  self.studio.sfx_library.save_draft(draft['draft_id'], '演播厅爆笑', 'studio_laugh', 'test')

  seen = []
  def provider(messages):
   ctx = json.loads(messages[1]['content'])
   seen.append(ctx)
   return {
    'lines': [{'index': 1, 'emotion': 'excited', 'qwen_tts_text': '[excited]老林今天帅爆全场！[sfx:plastic_click_empty]'}],
    'new_sfx': [{
     'tag': 'plastic_click_empty',
     'title': '塑料按钮空按咔哒',
     'prompt': 'Audio Duration: 2s。\n【限制】禁止人声。\n【BGM】无音乐。\n【0s-2s SFX】塑料按钮空按咔哒声。\n【收尾】干净结束。',
    }],
   }, {}

  self.studio.provider = provider
  uc = UserCreation(self.studio, Custom(self.studio, Publisher(self.studio)))
  with patch('studio.volc.generate_sfx', return_value=(sfx_mp3, {'model': 'seed-audio-1.5'})):
   updated = uc.tag_tts_markup({
    'title': '生日祝福', 'instructions': '夸老林帅', 'performance_mode': 'solo', 'main_role': 'buzz',
    'lines': [{'speaker_id': 'buzz', 'text': '老林今天帅爆全场！', 'emotion': 'neutral'}],
   }, 'qwen-plus')
  self.assertEqual(seen[0]['available_sfx'][0]['tag'], 'studio_laugh')
  self.assertIn('[sfx:plastic_click_empty]', updated['lines'][0]['qwen_tts_text'])
  # Newly generated SFX is pending until approved by staff
  all_items = self.studio.sfx_library.list()['items']
  pending_item = next(x for x in all_items if x['tag'] == 'plastic_click_empty')
  self.assertEqual(pending_item['status'], 'pending')
  self.assertNotIn('plastic_click_empty', [x['tag'] for x in self.studio.sfx_library.list(only_approved=True)['items']])
  self.assertIn('plastic_click_empty', self.studio.sfx_library.tag_map())
  approved = self.studio.sfx_library.approve(pending_item['id'])['item']
  self.assertEqual(approved['status'], 'approved')
  self.assertIn('plastic_click_empty', [x['tag'] for x in self.studio.sfx_library.list(only_approved=True)['items']])

 def test_custom_generate_and_refine_with_sfx_and_scene_package(self):
  sfx_mp3 = make_test_mp3(self.tmp / 'boom.mp3', freq=220, duration=1.0)
  with patch('studio.volc.generate_sfx', return_value=(sfx_mp3, {'model': 'seed-audio-1.5'})):
   d1 = self.studio.sfx_library.generate_draft('Audio Duration: 2s。灵魂重击')
  self.studio.sfx_library.save_draft(d1['draft_id'], '灵魂重击定格', 'vine_boom_impact', 'test', role='reaction', tier='core')

  calls = []
  def provider(messages):
   ctx = json.loads(messages[1]['content'])
   calls.append(ctx)
   if ctx.get('mode') == 'refine':
    return {
     'scene_package': 'news_broadcast',
     'lines': [
      {'speaker_id': 'woody', 'text': '突发快讯，巴斯的电池又被抠走了！', 'emotion': 'excited', 'qwen_tts_text': '[excited]突发快讯，巴斯的电池又被抠走了！[sfx:vine_boom_impact]'},
      {'speaker_id': 'woody', 'text': '请星际指挥部立刻支援两节五号电池。', 'emotion': 'serious', 'qwen_tts_text': '[serious]请星际指挥部立刻支援两节五号电池。'},
     ],
    }, {}
   return {
    'scene_package': 'talk_show',
    'lines': [
     {'speaker_id': 'woody', 'text': '伙计们，今天聊聊巴斯的激光枪。', 'emotion': 'excited', 'qwen_tts_text': '[excited]伙计们，今天聊聊巴斯的激光枪。[sfx:vine_boom_impact][sfx:nonexistent_tag]'},
     {'speaker_id': 'woody', 'text': '其实它只配逗猫玩。', 'emotion': 'sarcastic', 'qwen_tts_text': '[sarcastic]其实它只配逗猫玩。'},
    ],
   }, {}

  self.studio.provider = provider
  custom = Custom(self.studio, Publisher(self.studio))
  w = custom.save(None, 0, {
   'creation_mode': 'custom', 'purpose': 'content', 'performance_mode': 'solo',
   'main_role': 'woody', 'partner': None, 'title': '胡迪吐槽', 'instructions': '写一段胡迪吐槽巴斯电池的脱口秀',
   'lines': [{'speaker_id': 'woody', 'text': '', 'emotion': 'neutral', 'audio_source': 'tts'}],
  })
  gen = custom.generate(w['id'], w['revision'], 'qwen-plus')
  self.assertEqual(gen['data'].get('scene_package'), 'talk_show')
  self.assertIn('[sfx:vine_boom_impact]', gen['data']['lines'][0]['qwen_tts_text'])
  self.assertNotIn('[sfx:nonexistent_tag]', gen['data']['lines'][0]['qwen_tts_text'])
  self.assertTrue(any(x['tag'] == 'vine_boom_impact' for x in calls[0]['available_sfx']))

  ref = custom.generate(gen['id'], gen['revision'], 'qwen-plus', mode='refine', feedback='改成新闻播报风格')
  self.assertEqual(ref['data'].get('scene_package'), 'news_broadcast')
  self.assertIn('突发快讯', ref['data']['lines'][0]['text'])
  self.assertIn('[sfx:vine_boom_impact]', ref['data']['lines'][0]['qwen_tts_text'])
  self.assertEqual(calls[1]['mode'], 'refine')
  self.assertEqual(calls[1]['refine_feedback'], '改成新闻播报风格')

  # Regression: publish_device_continuation passes SimpleNamespace(role_map=...) without sfx_library
  from types import SimpleNamespace
  from studio.custom import validate as custom_validate
  ns_validated = custom_validate(SimpleNamespace(role_map=self.studio.role_map), ref['data'], True)
  self.assertEqual(ns_validated.get('scene_package'), 'news_broadcast')

 def test_bgm_library_and_sidechain_ducking(self):
  # Built-in 4 BGMs are auto-seeded
  names = self.studio.bgm_library.catalog_names()
  self.assertTrue({'开心', '温暖', '节日', '忧伤'}.issubset(set(names)))
  sample_bgm = make_test_mp3(self.tmp / 'bgm30.mp3', freq=260, duration=4.0)
  with patch('studio.volc.generate_sfx', return_value=(sample_bgm, {'model': 'seed-audio-1.5'})):
   draft = self.studio.bgm_library.generate_draft('Audio Duration: 30s。轻快喜剧纯器乐循环背景乐')
  saved = self.studio.bgm_library.save_draft(draft['draft_id'], '轻快喜剧', '适合脱口秀斗嘴', 'test')
  self.assertEqual(saved['item']['name'], '轻快喜剧')
  self.assertIn('轻快喜剧', self.studio.bgm_library.catalog_names())

  # Verify sidechain ducking mix executes cleanly for both solo and pair (with duck_guide)
  from studio.creation_audio import mix
  voice_wav = self.tmp / 'voice.wav'
  guide_wav = self.tmp / 'guide.wav'
  subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'sine=frequency=440:duration=4.0', '-ar', '16000', '-ac', '1', str(voice_wav)], check=True, capture_output=True)
  shutil.copyfile(voice_wav, guide_wav)
  out_solo = self.tmp / 'mixed_solo.mp3'
  out_pair = self.tmp / 'mixed_pair.mp3'
  import os
  old_env = os.environ.get('STUDIO_DATA_DIR')
  os.environ['STUDIO_DATA_DIR'] = str(self.studio.data_dir)
  try:
   info_s = mix(voice_wav, out_solo, '轻快喜剧', 8000)
   self.assertTrue(info_s['ducking'])
   self.assertEqual(info_s['algorithm'], 'user-soundtrack-v3-envelope')
   self.assertGreater(out_solo.stat().st_size, 1000)
   info_p = mix(voice_wav, out_pair, '轻快喜剧', 8000, duck_guide=guide_wav)
   self.assertTrue(info_p['ducking'])
   self.assertGreater(out_pair.stat().st_size, 1000)
  finally:
   if old_env is None: os.environ.pop('STUDIO_DATA_DIR', None)
   else: os.environ['STUDIO_DATA_DIR'] = old_env


if __name__ == '__main__':
 unittest.main()
