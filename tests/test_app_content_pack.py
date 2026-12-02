"""Build a real isolated private pack with fake providers; no cloud inference/publish."""
import json,time,unittest
from unittest.mock import patch
from tests.test_batches import BatchTests
from studio.app_content import AppContent
from studio.core import Problem
from tests.test_app_content import Accounts

class PrivatePackTests(BatchTests):
 def test_private_solo_materials_and_sn_scoped_gateway(self):
  def provider(messages):
   return {'lines':[{'speaker_id':'buzz','text':text,'emotion':'excited','qwen_tts_text':'[excited]'+text} for text in ['老林，四十三岁生日快乐！今天的风头全是你的。','愿你每天开开心心，好运常伴左右。','祝你心想事成，往后的日子越来越精彩。']]},{}
  self.app.provider=provider;manager=AppContent(self.app,Accounts())
  body={'device':{'sn':'TESTSN1','doll_id':'MINI-BUZZ'},'partner':None,'creation_request':'老林43岁生日祝福'}
  with patch.object(manager,'generate') as worker:
   response=manager.create('owner',{},body,'pack-test-key')
   for _ in range(20):
    if worker.called:break
    time.sleep(.01)
  id=response['content_id'];manager.generate(id)
  draft=manager.detail(id,'owner');self.assertEqual(draft['status'],'draft');self.assertEqual(len(list(manager.private.audio_dir.glob('*.mp3'))),0)
  with patch('studio.app_content.threading.Thread'):
   manager.confirm('owner',{},id,{'revision':draft['revision']},'confirm-test-key')
  manager.synthesize(id)
  ready=manager.detail(id,'owner');self.assertEqual(ready['status'],'ready',ready)
  act=manager.activate('owner',{},id,{'device':body['device'],'partner':None},'private-play-key')
  args=act['staging_commands'][0]['arguments'];headers={'Authorization':'Bearer '+args['credential'],'X-Playback-Ticket':args['ticket'],'X-Device-SN':'TESTSN1'}
  raw,kind=manager.asset(act['activation_id'],headers,'manifest');meta=json.loads(raw)
  self.assertEqual(meta['private_content_id'],id);self.assertGreaterEqual(len(meta['lines']),1)
  self.assertGreater(ready['duration_ms'],3000);self.assertLessEqual(ready['duration_ms'],300000)
  self.assertEqual(len(act['staging_commands']),1)
  self.assertEqual(args['peer_sn'],'')
  self.assertNotEqual(meta.get('timing_mode'),'sync_groups_v1')
  self.assertTrue(all(line['speaker_id']=='buzz' for line in ready['lines']))
  for line in meta['lines']:
   for asset in (line,line['action']):
    raw,_=manager.asset(act['activation_id'],headers,f"v60000/{asset['file']}");self.assertEqual(len(raw),asset['bytes'])
  with self.assertRaises(Problem):manager.asset(act['activation_id'],headers,'v60000/full/wb_greeting_01.MINI-WOODY.json')
  with self.assertRaises(Problem):manager.asset(act['activation_id'],{**headers,'X-Device-SN':'OTHERDEVICE'},'manifest')
  calls=len(self.calls)
  playback=manager.creation_playback('owner',{},id,{'device':body['device'],'partner':None})
  token=playback['participants'][0]['audio_url'].split('/')[-2]
  audio,_=manager.creation_asset(token,'audio.mp3');motion,_=manager.creation_asset(token,'motion.sh')
  from studio.content_tracks import frames,milliseconds,pcm_duration
  self.assertAlmostEqual(pcm_duration(audio),playback['participants'][0]['duration_ms'],delta=50)
  self.assertEqual(milliseconds(frames(motion.read_bytes())),playback['participants'][0]['duration_ms'])
  self.assertEqual(len(self.calls),calls)
  self.assertFalse(self.manager.list()['batches'])
 def test_long_solo_music_pack_exceeds_old_duration_and_total_preload_limits(self):
  text='勇敢面对每一天的小挑战，祝你不断进步，越来越自信。'
  self.app.provider=lambda messages:({'background_music':'温暖','lines':[{'speaker_id':'buzz','text':text,'emotion':'neutral'} for _ in range(12)]},{})
  manager=AppContent(self.app,Accounts());body={'device':{'sn':'TESTSN1','doll_id':'MINI-BUZZ'},'creation_request':'写一篇长一些的鼓励故事'}
  with patch('studio.app_content.threading.Thread'):id=manager.create('owner',{},body,'long-music-create')['content_id']
  manager.generate(id);draft=manager.detail(id,'owner');self.assertEqual(draft['status'],'draft',draft)
  with patch('studio.app_content.threading.Thread'):manager.confirm('owner',{},id,{'revision':draft['revision']},'long-music-confirm')
  manager.synthesize(id);ready=manager.detail(id,'owner');self.assertEqual(ready['status'],'ready',ready)
  self.assertGreater(ready['duration_ms'],120000);self.assertLessEqual(ready['duration_ms'],300000)
  w=manager.custom.get(manager.row(id)['work_id']);root=manager.pack(w);manifest=json.loads(next(root.glob('v*/manifest.json')).read_text())
  lines=manifest['scripts'][0]['lines'];self.assertGreater(len(lines),1)
  self.assertGreater(sum(l['bytes'] for l in lines),2*1024*1024)
  self.assertTrue(all(l['bytes']<=1024*1024 and l['duration_ms']<=60000 for l in lines))
  from studio.creation_audio import decode
  self.assertAlmostEqual(len(decode(root/'preview.mp3'))/32,ready['duration_ms'],delta=50)
 def test_private_pair_views_never_serve_opponent_audio(self):
  def provider(messages):
   return {'lines':[{'speaker_id':'buzz','text':'老林，四十三岁生日快乐！今天你就是主角。','emotion':'excited','sync_group':1,'start_offset_ms':0}, {'speaker_id':'woody','text':'祝你往后的好日子越来越多，笑口常开！','emotion':'empathetic','sync_group':1,'start_offset_ms':0}]},{}
  self.app.provider=provider;manager=AppContent(self.app,Accounts())
  body={'device':{'sn':'TESTSN1','doll_id':'MINI-BUZZ'},'partner':{'sn':'TESTSN2','doll_id':'MINI-WOODY'},'creation_request':'给老林43岁生日祝福。'}
  with patch.object(manager,'generate') as worker:
   response=manager.create('owner',{},body,'pair-pack-key')
   for _ in range(20):
    if worker.called:break
    time.sleep(.01)
  id=response['content_id'];manager.generate(id)
  draft=manager.detail(id,'owner');self.assertEqual(draft['status'],'draft')
  with patch('studio.app_content.threading.Thread'):manager.confirm('owner',{},id,{'revision':draft['revision']},'confirm-pair-key')
  manager.synthesize(id);ready=manager.detail(id,'owner');self.assertEqual(ready['status'],'ready',ready)
  self.assertEqual(ready['timing_mode'],'sync_groups_v1');self.assertEqual([l['sync_group'] for l in ready['lines']],[1,1])
  w=manager.custom.get(manager.row(id)['work_id']);self.assertGreaterEqual(ready['duration_ms'],max(m['duration_ms'] for m in w['motions'])+2900)
  act=manager.activate('owner',{},id,{k:v for k,v in body.items() if k!='creation_request'},'pair-play-key')
  for stage,role_index,role_name,other_name in zip(act['staging_commands'],[0,1],['buzz','woody'],['woody','buzz']):
   args=stage['arguments'];headers={'Authorization':'Bearer '+args['credential'],'X-Playback-Ticket':args['ticket'],'X-Device-SN':stage['sn']}
   raw,_=manager.asset(act['activation_id'],headers,'manifest');meta=json.loads(raw)
   track_raw,_=manager.asset(act['activation_id'],headers,'role-track.json');track=json.loads(track_raw)
   pcm,kind=manager.asset(act['activation_id'],headers,'role-track.mp3');self.assertEqual(len(pcm),track['bytes']);self.assertEqual(kind,'audio/mpeg');self.assertEqual(track['codec'],'mp3')
   with self.assertRaises(Problem):manager.asset(act['activation_id'],headers,f'role-track.{other_name}.pcm')
   self.assertEqual(meta['timing_mode'],'sync_groups_v1');self.assertEqual([l['start_offset_ms'] for l in meta['lines']],[0,0])
   prefixed,_=manager.asset(act['activation_id'],headers,f'sync-v1/v60000/full/wb_greeting_01.MINI-{role_name.upper()}.json');self.assertEqual(json.loads(prefixed)['timing_sha256'],meta['timing_sha256'])
   with self.assertRaises(Problem):manager.asset(act['activation_id'],headers,f'sync-v1/v60000/full/wb_greeting_01.MINI-{other_name.upper()}.json')
   self.assertEqual(len(meta['lines']),2);self.assertIn('file',meta['lines'][role_index]);self.assertNotIn('file',meta['lines'][1-role_index]);self.assertNotIn('text',meta['lines'][1-role_index])
   own=meta['lines'][role_index]
   for asset in (own,own['action']):
    raw,_=manager.asset(act['activation_id'],headers,f"v60000/{asset['file']}");self.assertEqual(len(raw),asset['bytes'])
   with self.assertRaises(Problem):manager.asset(act['activation_id'],headers,f'v60000/full/wb_greeting_01/0{2-role_index}_{other_name}.mp3')
