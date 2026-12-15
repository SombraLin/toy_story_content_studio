import copy,json,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
from studio.core import Studio,ROOT,Problem
from studio.publication import Publisher
from studio.custom import Custom,validate
from tests.test_batches import BatchTests,MODEL
from studio.release_library import inventory,update_pool
from realtime_mock.peer_greetings import recommend,resolve

class CustomTests(BatchTests):
 # Reuse the isolated real publisher fixture, not the parent suite's tests.
 def setUp(self):
  super().setUp();self.custom=Custom(self.app,self.publisher)
 def tearDown(self):
  for _ in range(1500):
   if not self.custom.lock.locked():break
   time.sleep(.02)
  super().tearDown()
 def work_data(self,pair=False):
  return {'creation_mode':'custom','performance_mode':'pair' if pair else 'solo','main_role':'buzz','partner':'woody' if pair else None,'instructions':'在桌面巡逻，发现橡皮。','lines':[{'speaker_id':'buzz','text':'巡逻报告：这块橡皮刚刚消灭了我的作战计划。','emotion':'serious','audio_source':'tts'}]+([{'speaker_id':'woody','text':'别紧张，巴斯，只要下次别把计划写在橡皮上。','emotion':'sarcastic','audio_source':'tts'}] if pair else [])}
 def wait_custom(self,id):
  for _ in range(1500):
   if not self.custom.lock.locked():return self.custom.get(id)
   time.sleep(.02)
  self.fail('custom worker timed out')
 def test_custom_solo_real_processing_publication_and_capability(self):
  peer,helper=self.connect_broker();root=peer/'assets/peer-greetings'
  w=self.custom.save(None,0,self.work_data());self.assertEqual(self.calls,[])
  self.custom.start(w['id'],1,MODEL,1);w=self.wait_custom(w['id']);self.assertEqual(w['status'],'ready',w)
  self.assertEqual(len(w['motions']),1);self.assertTrue(w['motions'][0]['continuous']);self.assertTrue(self.custom.media(w['id'],1).exists())
  self.assertEqual(recommend(root,'buzz','solo','-',True),{'available':False})
  self.custom.start(w['id'],1,MODEL,1,True);w=self.wait_custom(w['id']);self.assertEqual(w['status'],'published',w)
  pick=recommend(root,'buzz','solo','-',True);self.assertTrue(pick['available'])
  wire,_=resolve(root,f"v{pick['version']}/full/wb_greeting_01.MINI-BUZZ.json")
  self.assertEqual(len(wire['lines']),1);self.assertEqual(wire['peer_doll_id'],'');self.assertEqual(wire['lines'][0]['playback_type'],'generated_url')
  for asset in (wire['lines'][0],wire['lines'][0]['action']):self.assertTrue(resolve(root,f"v{pick['version']}/"+asset['file'])[1].exists())
  helper.verify(peer)
 def test_user_soundtrack_publication_keeps_confirmed_source_lines(self):
  peer,helper=self.connect_broker();data=self.work_data();data['background_music']='温暖'
  data['lines'].append({**data['lines'][0],'text':'放心，我会把新的计划写进本子，再认真出发。'})
  w=self.custom.save(None,0,data);self.custom.start(w['id'],1,MODEL,1);w=self.wait_custom(w['id'])
  self.assertEqual(w['status'],'ready',w);self.assertIn('mix',w);self.assertEqual(len(w['motions']),1)
  job=self.data/'publication-jobs'/w['job_id'];manifest=json.loads(next((job/'pack').glob('v*/manifest.json')).read_text())
  self.assertEqual([l['text'] for l in manifest['scripts'][0]['source_lines']],[l['text'] for l in data['lines']])
  self.assertEqual(len(manifest['scripts'][0]['lines']),1)
  self.custom.start(w['id'],1,MODEL,1,True);w=self.wait_custom(w['id']);self.assertEqual(w['status'],'published',w)
  helper.verify(peer)
 def test_custom_pair_upload_and_no_hidden_opener(self):
  peer,_=self.connect_broker();root=peer/'assets/peer-greetings';data=self.work_data(True)
  raw=(ROOT.parent/'aliyun_realtime_mock/assets/peer-greetings/v50003/wb_greeting_01/01_woody.mp3').read_bytes()
  upload=self.custom.upload(raw);data['lines'][0].update(audio_source='upload',audio_asset_id=upload['fingerprint'])
  w=self.custom.save(None,0,data);self.custom.start(w['id'],1,MODEL,1);w=self.wait_custom(w['id']);self.assertEqual(w['status'],'ready',w)
  self.assertEqual(len(self.calls),1)
  self.custom.start(w['id'],1,MODEL,1,True);w=self.wait_custom(w['id']);self.assertEqual(w['status'],'published',w)
  self.assertFalse(recommend(root,'buzz','woody','-')['available'])
  pick=recommend(root,'buzz','woody','-',True);self.assertTrue(pick['available'])
  wire,_=resolve(root,f"v{pick['version']}/full/wb_greeting_01.MINI-BUZZ.json");self.assertEqual(len(wire['lines']),2)
  self.assertNotIn('local_file',wire['lines'][0]);self.assertEqual(wire['lines'][0]['role'],2)
  self.assertEqual(inventory(root)['contents'][0]['creation_mode'],'custom')
 def test_import_atomic_revision_and_generation_preserves_prefix(self):
  bad=self.work_data();bad['main_role']='unknown'
  with self.assertRaises(Problem):self.custom.import_files([{'data':{'schema_version':2,'entries':[self.work_data(),bad]}}])
  self.assertFalse(self.custom.list()['works'])
  w=self.custom.save(None,0,self.work_data())
  with self.assertRaises(Problem):self.custom.save(w['id'],0,self.work_data())
  with self.assertRaises(Problem):self.custom.start(w['id'],1,MODEL,1,True)
  def provider(messages,**kwargs):
   self.assertIn('locked_prefix',messages[1]['content']);return {'lines':[{'speaker_id':'buzz','text':'任务调整：下次把作战计划写到本子上。','emotion':'neutral'}]},{}
  self.app.provider=provider
  with patch('studio.custom.available_models',return_value=[{'id':'qwen-plus'}]):out=self.custom.generate(w['id'],1,'qwen-plus')
  self.assertEqual(out['data']['lines'][0],w['data']['lines'][0]);self.assertEqual(len(out['data']['lines']),2)
 def test_background_group_parse_text_and_explicit_publish(self):
  peer,_=self.connect_broker();first=self.work_data();second=copy.deepcopy(first);second['lines'][0]['text']='巡逻报告：发现一块神秘的橡皮陨石，必须小心保管。'
  group=self.custom.import_files([{'data':{'schema_version':2,'entries':[first,second]}}]);gid=group['group_id']
  self.assertEqual(self.calls,[]);self.assertEqual(self.custom.group(gid)['status'],'parsed')
  parsed=self.custom.parse_text(self.work_data(True),'巴斯：巡逻发现一块神秘橡皮。\n胡迪：把它放好，免得你的计划又消失。')
  self.assertEqual([l['speaker_id'] for l in parsed['lines']],['buzz','woody'])
  self.assertEqual(self.calls,[])
  self.custom.group_start(gid,'prepare',MODEL,1.)
  for _ in range(1500):
   if not self.custom.group_lock.locked():break
   time.sleep(.02)
  self.assertEqual(self.custom.group(gid)['status'],'ready',self.custom.group(gid))
  self.assertFalse([x for x in inventory(peer/'assets/peer-greetings')['contents'] if x['enabled']])
  self.custom.group_start(gid,'publish',MODEL,1.)
  for _ in range(1500):
   if not self.custom.group_lock.locked():break
   time.sleep(.02)
  self.assertEqual(self.custom.group(gid)['status'],'published',self.custom.group(gid))
  self.assertEqual(len([x for x in inventory(peer/'assets/peer-greetings')['contents'] if x['enabled']]),2)
 def test_upload_only_without_text_model_or_any_generation(self):
  peer,_=self.connect_broker()
  raw=(ROOT.parent/'aliyun_realtime_mock/assets/peer-greetings/v50003/wb_greeting_01/01_woody.mp3').read_bytes()
  asset=self.custom.upload(raw)
  # Fail immediately if the direct-upload path ever invokes either model.
  def forbidden(*args,**kwargs):raise AssertionError('Upload playback must not call TTS or LLM')
  self.app.provider=forbidden;self.app.tts_provider=forbidden
  data={'performance_mode':'solo','main_role':'buzz','lines':[{'speaker_id':'buzz','audio_source':'upload','audio_asset_id':asset['fingerprint']}]}
  w=self.custom.save(None,0,data);self.assertEqual(w['data']['lines'][0]['text'],'')
  self.custom.start(w['id'],1,None,None);w=self.wait_custom(w['id'])
  self.assertEqual(w['status'],'ready',w);self.assertEqual(w['model'],'upload');self.assertEqual(len(w['motions']),1)
  self.assertTrue(self.custom.media(w['id'],1).exists())
  self.custom.start(w['id'],1,None,None,True);w=self.wait_custom(w['id'])
  self.assertEqual(w['status'],'published',w);self.assertEqual(self.calls,[])
  self.assertTrue(recommend(peer/'assets/peer-greetings','buzz','solo','-',True)['available'])
 def test_greeting_publication_is_random_pair_scoped_separate_from_content(self):
  import shutil
  from realtime_mock.peer_greetings import recommendation_choices
  peer,_=self.connect_broker();root=peer/'assets/peer-greetings'
  data=self.work_data(True);data['purpose']='greeting'
  w=self.custom.save(None,0,data);self.custom.start(w['id'],1,MODEL,1);w=self.wait_custom(w['id']);self.assertEqual(w['status'],'ready',w)
  self.custom.start(w['id'],1,MODEL,1,True);w=self.wait_custom(w['id']);self.assertEqual(w['status'],'published',w)
  first,_=resolve(root,'hello/MINI-BUZZ/MINI-WOODY.json');self.assertTrue(first['available'])
  reverse,_=resolve(root,'hello/MINI-WOODY/MINI-BUZZ.json');self.assertEqual(reverse['content_id'],first['content_id']);self.assertEqual(reverse['doll_id'],'MINI-WOODY')
  self.assertFalse(recommend(root,'buzz','woody','-',True)['available'])
  wire,_=resolve(root,f"v{first['version']}/full/wb_greeting_01.MINI-BUZZ.json");self.assertEqual(len(wire['lines']),2)
  second=first['version']+1;shutil.copytree(root/f"v{first['version']}",root/f'v{second}')
  path=root/f'v{second}/manifest.json';manifest=json.loads(path.read_text());manifest['version']=second;manifest['studio']['content_id']='cp-'+'f'*32;path.write_text(json.dumps(manifest))
  pool,_,_=update_pool(root,second,1,True);(root/'latest.json').write_text(json.dumps(pool))
  choices,_=recommendation_choices(root,'buzz','woody',True,True);self.assertEqual(len(choices),2)
  for choice in choices.values():
   with patch('realtime_mock.peer_greetings.secrets.choice',return_value=choice):self.assertEqual(resolve(root,'hello/MINI-BUZZ/MINI-WOODY.json')[0]['content_id'],choice['content_id'])
  self.assertFalse(resolve(root,'hello/MINI-BUZZ/MINI-JESSIE.json')[0]['available'])
  self.assertEqual(inventory(root)['contents'][0]['purpose'],'greeting')
  pool,_,_=update_pool(root,second,1,False);(root/'latest.json').write_text(json.dumps(pool));self.assertEqual(len(recommendation_choices(root,'buzz','woody',True,True)[0]),1)
 def test_greeting_requires_exactly_one_line_per_role(self):
  data=self.work_data();data['purpose']='greeting'
  with self.assertRaises(Problem):validate(self.app,data)
  data=self.work_data(True);data['purpose']='greeting';data['lines']*=2
  with self.assertRaises(Problem):validate(self.app,data)
  data['lines']=data['lines'][:2];data['lines'][1]['speaker_id']='buzz'
  with self.assertRaises(Problem):validate(self.app,data)
 def test_invalid_upload_and_roles(self):
  with self.assertRaises(Problem):self.custom.upload(b'not audio'*100)
  d=self.work_data();d['partner']='woody'
  with self.assertRaises(Problem):validate(self.app,d)
  d=self.work_data(True);d['lines']=d['lines'][:1]
  with self.assertRaises(Problem):validate(self.app,d,True)

 def test_solo_long_audio_bypasses_peer_limit_and_publishes_to_free_content(self):
  import re,subprocess
  from studio.app_content import AppContent
  from studio.free_content import FreeContent
  peer,_=self.connect_broker()
  with tempfile.TemporaryDirectory() as tmp:
   long_mp3=Path(tmp)/'long65.mp3'
   subprocess.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','sine=frequency=440:duration=65','-ac','1','-ar','24000','-c:a','libmp3lame','-b:a','96k',str(long_mp3)],check=True)
   asset=self.custom.upload(long_mp3.read_bytes())
  self.assertGreater(asset['duration_ms'],64000)
  pair_work={'performance_mode':'pair','main_role':'woody','partner':'buzz','lines':[{'speaker_id':'woody','audio_source':'upload','audio_asset_id':asset['fingerprint']},{'speaker_id':'buzz','audio_source':'upload','audio_asset_id':asset['fingerprint']}]}
  with self.assertRaises(Problem):self.custom.save(None,0,pair_work)
  fc=FreeContent(self.app,AppContent(self.app))
  for role,doll_id,prefix in (('woody','MINI-WOODY','woody_speech_v1:'),('buzz','MINI-BUZZ','')):
   solo={'performance_mode':'solo','main_role':role,'title':f'{role}超长音频','lines':[{'speaker_id':role,'audio_source':'upload','audio_asset_id':asset['fingerprint']}]}
   w=self.custom.save(None,0,solo)
   self.custom.start(w['id'],1,None,None);w=self.wait_custom(w['id'])
   self.assertEqual(w['status'],'ready',w);self.assertEqual(w.get('publish_channel'),'app_free',w)
   self.assertGreater(w['motions'][0]['diagnostics']['duration_ms'],64000)
   self.assertEqual(w['motions'][0]['diagnostics']['analysis_scope'],'whole_track')
   if prefix:self.assertTrue(w['motions'][0]['source_action'].startswith(prefix),w)
   self.custom.start(w['id'],1,None,None,True);w=self.wait_custom(w['id'])
   self.assertEqual(w['status'],'published',w)
   items=[it for it in fc.catalog(doll_id) if it['title']==f'{role}超长音频']
   self.assertEqual(len(items),1,items)
   self.assertEqual(items[0]['content_type'],'role_content')
   self.assertRegex(items[0]['content_id'],r'^ab_[a-f0-9]{32}$')
   self.assertGreater(items[0]['duration_ms'],64000)
   folder,meta=fc.material(items[0])
   self.assertTrue((folder/'audio.mp3').is_file() and (folder/'motion.sh').is_file())
   self.assertEqual(len((folder/'motion.sh').read_bytes()),meta['action']['bytes'])

 def test_short_solo_lines_share_gesture_cooldown(self):
  import subprocess
  self.connect_broker()
  with tempfile.TemporaryDirectory() as tmp:
   audio=Path(tmp)/'voice.mp3'
   expr='if(lt(mod(t,4),3.3),(0.45+0.4*max(0,sin(2*PI*3.4*t)))*sin(2*PI*320*t),0)'
   subprocess.run(['ffmpeg','-v','error','-y','-f','lavfi','-i',f"aevalsrc='{expr}':s=16000:d=3.3",str(audio)],check=True)
   asset=self.custom.upload(audio.read_bytes())
  line={'speaker_id':'buzz','audio_source':'upload','audio_asset_id':asset['fingerprint'],'text':'放心吧，我们一定可以！','emotion':'neutral'}
  w=self.custom.save(None,0,{'performance_mode':'solo','main_role':'buzz','lines':[dict(line),dict(line)]})
  self.custom.start(w['id'],1,None,None);w=self.wait_custom(w['id'])
  self.assertEqual(w['status'],'ready',w)
  manifests=list((self.data/'publication-jobs'/w['job_id']/'pack').glob('v*/manifest.json'))
  lines=json.loads(manifests[0].read_text())['scripts'][0]['lines']
  self.assertEqual(lines[0]['action_diagnostics']['signature_motifs'],['affirm_nod'])
  self.assertEqual(lines[1]['action_diagnostics']['signature_motifs'],[])
  self.assertGreater(lines[1]['action_diagnostics']['suppressed_repeat'],0)

 def test_waveform_and_audio_edit_with_auto_prepare_for_any_doll(self):
  import subprocess
  from studio.app_content import AppContent
  from studio.free_content import FreeContent
  with tempfile.TemporaryDirectory() as tmp:
   clip=Path(tmp)/'clip12.mp3'
   subprocess.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','sine=frequency=440:duration=12','-ac','1','-ar','24000','-c:a','libmp3lame','-b:a','96k',str(clip)],check=True)
   asset=self.custom.upload(clip.read_bytes())
  wf=self.custom.waveform(asset['fingerprint'])
  self.assertGreater(wf['duration'],11.5);self.assertTrue(1<=len(wf['peaks'])<=2400)
  jessie={'performance_mode':'solo','main_role':'jessie','title':'翠丝编辑测试','lines':[{'speaker_id':'jessie','audio_source':'upload','audio_asset_id':asset['fingerprint']}]}
  w=self.custom.save(None,0,jessie)
  edited=self.custom.apply_audio_edit(w['id'],w['revision'],{'start':1.0,'end':9.0,'gainDb':3.0,'fadeIn':0.5,'fadeOut':0.8,'gains':[{'start':2.0,'end':4.0,'db':-3.0}],'motion_style':{'type':'music','intensity':'intense'},'auto_prepare':True})
  w=self.wait_custom(edited['id'])
  self.assertEqual(w['status'],'ready',w)
  self.assertEqual(w['motions'][0]['source_action'],'jessie_dance_v2:music_intense')
  self.assertTrue(7500<=w['motions'][0]['duration_ms']<=8500,w['motions'][0])
  self.custom.start(w['id'],w['revision'],None,None,True);w=self.wait_custom(w['id'])
  self.assertEqual(w['status'],'published',w)
  fc=FreeContent(self.app,AppContent(self.app))
  items=[it for it in fc.catalog('MINI-JESSIE') if it['title']=='翠丝编辑测试']
  self.assertEqual(len(items),1,items)

 def test_music_strategy_whole_track_settings_preview_and_publication(self):
  import subprocess,hashlib
  from studio.free_content import FreeContent
  from studio.app_content import AppContent
  from studio.motion_library import normalize_style
  self.connect_broker()
  with tempfile.TemporaryDirectory() as tmp:
   clip=Path(tmp)/'music.wav'
   subprocess.run(['ffmpeg','-v','error','-y','-f','lavfi','-i',r'aevalsrc=0.6*sin(2*PI*120*t)*lt(mod(t\,0.5)\,0.09):s=8000:d=65',str(clip)],check=True)
   asset=self.custom.upload(clip.read_bytes())
  settings=normalize_style({'type':'music','intensity':'intense'},'woody')
  data={'performance_mode':'solo','main_role':'woody','title':'策略集成测试','motion_style':settings,'lines':[{'speaker_id':'woody','audio_source':'upload','audio_asset_id':asset['fingerprint']}]}
  w=self.custom.save(None,0,data)
  self.custom.start(w['id'],w['revision'],None,None);w=self.wait_custom(w['id'])
  self.assertEqual(w['status'],'ready',w)
  self.assertEqual(w['motions'][0]['source_action'],'woody_dance_v2:music_intense')
  self.assertGreater(w['motions'][0]['duration_ms'],64000)
  self.custom.start(w['id'],w['revision'],None,None,True);w=self.wait_custom(w['id'])
  self.assertEqual(w['status'],'published',w)
  fc=FreeContent(self.app,AppContent(self.app))
  item=next(i for i in fc.catalog('MINI-WOODY') if i['title']=='策略集成测试')
  folder,meta=fc.material(item)
  self.assertEqual(meta['duration_ms'],w['motions'][0]['duration_ms'])

# Avoid inherited cases being run twice; keep only local methods plus fixture helpers.
for name in list(BatchTests.__dict__):
 if name.startswith('test_') and name not in CustomTests.__dict__:setattr(CustomTests,name,None)

from tests.test_studio import HTTPTest
import urllib.request,urllib.error
class CustomHTTPTests(HTTPTest):
 def test_upload_auth_csrf_range_and_no_inference_on_save(self):
  raw=(ROOT.parent/'aliyun_realtime_mock/assets/peer-greetings/v50003/wb_greeting_01/01_woody.mp3').read_bytes()
  def upload(origin=None):
   headers={'Content-Type':'application/octet-stream','X-Studio-Request':'1'}
   if origin:headers['Origin']=origin
   return self.client.open(urllib.request.Request(self.base+'/api/custom/upload',data=raw,headers=headers),timeout=15)
  with self.assertRaises(urllib.error.HTTPError) as error:upload()
  self.assertEqual(error.exception.code,401);self.login()
  with self.assertRaises(urllib.error.HTTPError) as error:upload('http://attacker.invalid')
  self.assertEqual(error.exception.code,403)
  with upload() as response:info=json.load(response)
  with self.request('/'+info['url'],headers={'Range':'bytes=0-9'}) as response:self.assertEqual(response.status,206);self.assertEqual(len(response.read()),10)
  data={'performance_mode':'solo','main_role':'buzz','lines':[{'speaker_id':'buzz','audio_source':'upload','audio_asset_id':info['fingerprint'],'emotion':'neutral','text':''}]}
  with self.request('/api/custom/save',{'revision':0,'data':data}) as response:w=json.load(response)
  self.assertEqual(w['status'],'draft');self.assertEqual(len(w['audio']),1);self.assertEqual(self.calls,[])
  with self.request('/custom.js') as response:self.assertIn(b'customAction',response.read())
for name in HTTPTest.__dict__:
 if name.startswith('test_') and name not in CustomHTTPTests.__dict__:setattr(CustomHTTPTests,name,None)
