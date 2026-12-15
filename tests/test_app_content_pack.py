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
 def test_edited_blessing_generates_fresh_tts_tags_before_synthesis_and_uses_legacy_motion(self):
  seen_tts=[]
  base_tts=self.app.tts_provider
  def capture_tts(text,model,voice,emotion,rate):
   seen_tts.append({'text':text,'model':model,'emotion':emotion})
   return base_tts(text,model,voice,emotion,rate)
  tag_inputs=[]
  def provider(messages):
   sys_prompt=messages[0]['content']
   payload=json.loads(messages[1]['content'])
   if '情绪与拟声词标注师' in sys_prompt:
    tag_inputs.append(payload)
    lines=payload['lines']
    return {'lines':[
     {'index':1,'emotion':'empathetic','qwen_tts_text':'[empathetic]'+lines[0]['text']},
     {'index':2,'emotion':'mischievously','qwen_tts_text':'[mischievously][giggles]'+lines[1]['text']},
    ]},{}
   return {'lines':[
    {'speaker_id':'buzz','text':'老林生日快乐，今天你是全场最亮的星！','emotion':'excited','qwen_tts_text':'[excited]老林生日快乐，今天你是全场最亮的星！'},
    {'speaker_id':'buzz','text':'祝你每天都开开心心，好运连连！','emotion':'excited','qwen_tts_text':'[excited]祝你每天都开开心心，好运连连！'},
   ]},{}
  self.app.provider=provider;self.app.tts_provider=capture_tts
  manager=AppContent(self.app,Accounts())
  body={'device':{'sn':'TESTSN1','doll_id':'MINI-BUZZ'},'partner':None,'creation_request':'老林生日祝福'}
  with patch('studio.app_content.threading.Thread'):
   id=manager.create('owner',{},body,'edit-tag-test-key')['content_id']
  manager.generate(id)
  draft=manager.detail(id,'owner');self.assertEqual(draft['status'],'draft')
  edited_lines=[
   {'speaker_id':'buzz','text':'谢谢你一直默默照顾大家，真的辛苦了。','emotion':'excited'},
   {'speaker_id':'buzz','text':'不过今晚蛋糕可别忘了分我一块呀！','emotion':'excited'},
  ]
  saved=manager.edit('owner',{},id,{'revision':draft['revision'],'title':'暖心祝福','lines':edited_lines,'background_music':'温暖'})
  with patch('studio.app_content.threading.Thread'):
   manager.confirm('owner',{},id,{'revision':saved['revision']},'edit-tag-confirm-key')
  manager.synthesize(id)
  ready=manager.detail(id,'owner');self.assertEqual(ready['status'],'ready',ready)
  self.assertEqual(len(tag_inputs),1)
  self.assertNotIn('emotion',tag_inputs[0]['lines'][0])
  self.assertEqual([l['text'] for l in ready['lines']],[l['text'] for l in edited_lines])
  self.assertEqual([l['emotion'] for l in ready['lines']],['empathetic','mischievously'])
  self.assertEqual(seen_tts,[
   {'text':'[empathetic]谢谢你一直默默照顾大家，真的辛苦了。','model':'qwen-audio-3.1-tts-flash','emotion':'empathetic'},
   {'text':'[mischievously][giggles]不过今晚蛋糕可别忘了分我一块呀！','model':'qwen-audio-3.1-tts-flash','emotion':'mischievously'},
  ])
  w=manager.custom.get(manager.row(id)['work_id'])
  manifest=json.loads(next(manager.pack(w).glob('v*/manifest.json')).read_text())
  for line in manifest['scripts'][0]['source_lines']:
   self.assertEqual(line['action_diagnostics']['engine'],'buzz_speech_v1')
   self.assertTrue(line['action_diagnostics']['continuous'])
   self.assertNotIn('emotion_archetype',line['action_diagnostics'])
 def test_blessing_refine_updates_draft_from_edited_lines(self):
  seen=[]
  def provider(messages):
   ctx=json.loads(messages[1]['content']);seen.append(ctx)
   if ctx.get('action')=='refine':
    return {'background_music':'开心','lines':[
     {'speaker_id':'buzz','text':'老林四十三岁啦，今天你最帅气！','emotion':'excited','qwen_tts_text':'[excited]老林四十三岁啦，今天你最帅气！'},
     {'speaker_id':'buzz','text':'祝你每天开心笑哈哈，钱包鼓鼓发大财！','emotion':'mischievously','qwen_tts_text':'[mischievously]祝你每天开心笑哈哈，钱包鼓鼓发大财！'},
    ]},{}
   return {'background_music':'温暖','lines':[
    {'speaker_id':'buzz','text':'老林生日快乐，今天你是主角！','emotion':'excited','qwen_tts_text':'[excited]老林生日快乐，今天你是主角！'},
    {'speaker_id':'buzz','text':'祝你天天开心，万事顺意！','emotion':'neutral','qwen_tts_text':'祝你天天开心，万事顺意！'},
   ]},{}
  self.app.provider=provider
  manager=AppContent(self.app,Accounts())
  body={'device':{'sn':'TESTSN1','doll_id':'MINI-BUZZ'},'partner':None,'creation_request':'老林生日祝福'}
  with patch('studio.app_content.threading.Thread'):
   id=manager.create('owner',{},body,'refine-create-key')['content_id']
  manager.generate(id)
  draft=manager.detail(id,'owner');self.assertEqual(draft['status'],'draft')
  edited_lines=[{'speaker_id':'buzz','text':'老林43岁最帅，祝你发大财！','emotion':'neutral'}]
  with patch('studio.app_content.threading.Thread'):
   queued=manager.refine('owner',{},id,{'revision':draft['revision'],'title':'老林专属祝福','lines':edited_lines,'background_music':'节日'},'refine-action-key')
  self.assertEqual(queued['status'],'queued')
  manager.run_refine(id)
  refined=manager.detail(id,'owner')
  self.assertEqual(refined['status'],'draft')
  self.assertEqual(refined['title'],'老林专属祝福')
  self.assertEqual(refined['background_music'],'开心')
  self.assertEqual(len(refined['lines']),2)
  self.assertTrue(any(c.get('action')=='refine' and c['current_draft'][0]['text']=='老林43岁最帅，祝你发大财！' for c in seen))
