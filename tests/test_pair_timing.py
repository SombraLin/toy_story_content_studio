import copy,json,time,unittest
from studio.core import Problem
from studio.custom import Custom,validate
from studio.timing import schedule
from tests import test_batches as fixtures
MODEL=fixtures.MODEL
from realtime_mock.peer_greetings import recommend,resolve,read_pack
from studio.release_library import update_pool

class TimingTests(unittest.TestCase):
 def data(self):
  return {'timing_mode':'sync_groups_v1','performance_mode':'pair','lines':[
   {'speaker_id':'buzz','sync_group':1,'start_offset_ms':0},
   {'speaker_id':'woody','sync_group':1,'start_offset_ms':1800}]}
 def test_validation_and_identity(self):
  data=self.data();first=schedule(data);self.assertEqual(len(first['timing_sha256']),64)
  data['lines'][1]['start_offset_ms']=0;self.assertNotEqual(schedule(data),first)
  for mutate in [lambda d:d['lines'][1].update(speaker_id='buzz'),lambda d:d['lines'][0].update(start_offset_ms=True),lambda d:d['lines'][1].update(sync_group=3),lambda d:d['lines'][0].update(start_offset_ms=1),lambda d:d.update(timing_mode='serial')]:
   bad=self.data();mutate(bad)
   with self.assertRaises(ValueError):schedule(bad)

class PairPublicationTests(unittest.TestCase):
 setUp=fixtures.BatchTests.setUp
 tearDown=fixtures.BatchTests.tearDown
 connect_broker=fixtures.BatchTests.connect_broker
 def wait_custom(self,custom,id):
  for _ in range(1500):
   if not custom.lock.locked():return custom.get(id)
   time.sleep(.02)
  self.fail('custom worker timeout')
 def test_publish_route_fences_role_cues_history_and_immutable_timing(self):
  peer,_=self.connect_broker();root=peer/'assets/peer-greetings';custom=Custom(self.app,self.publisher)
  data={'creation_mode':'custom','performance_mode':'pair','main_role':'buzz','partner':'woody','timing_mode':'sync_groups_v1','lines':[
   {'speaker_id':'buzz','text':'巡逻报告，发现神秘的橡皮。','emotion':'neutral','audio_source':'tts','sync_group':1,'start_offset_ms':0},
   {'speaker_id':'woody','text':'等一下巴斯，那只是我的橡皮。','emotion':'neutral','audio_source':'tts','sync_group':1,'start_offset_ms':1800}]}
  w=custom.save(None,0,data);custom.start(w['id'],1,MODEL,1);w=self.wait_custom(custom,w['id']);self.assertEqual(w['status'],'ready',w.get('error'))
  self.assertEqual(len(self.calls),2)
  custom.start(w['id'],1,MODEL,1,True);w=self.wait_custom(custom,w['id']);self.assertEqual(w['status'],'published',w.get('error'))
  self.assertFalse(recommend(root,'buzz','woody','-',True)['available'])
  pick,_=resolve(root,'sync-v1/recommend-v2/MINI-BUZZ/MINI-WOODY/-.json');self.assertTrue(pick['available'])
  route=f"v{pick['version']}/full/wb_greeting_01.MINI-BUZZ.json"
  with self.assertRaises(FileNotFoundError):resolve(root,route)
  with self.assertRaises(FileNotFoundError):resolve(root,f"v{pick['version']}/wb_greeting_01.json")
  wire,_=resolve(root,'sync-v1/'+route);self.assertEqual(wire['timing_mode'],'sync_groups_v1')
  self.assertEqual(wire['lines'][1]['start_offset_ms'],1800);self.assertNotIn('file',wire['lines'][1]);self.assertIn('file',wire['lines'][0])
  for line in (wire['lines'][0],):
   for asset in (line,line['action']):self.assertTrue(resolve(root,f"v{pick['version']}/"+asset['file'])[1].exists())
  other,_=resolve(root,'sync-v1/'+route.replace('MINI-BUZZ','MINI-WOODY'));self.assertEqual(other['timing_sha256'],wire['timing_sha256'])
  self.assertFalse(resolve(root,'history/recommend/MINI-BUZZ/MINI-WOODY/A/B.json')[0]['available'])
  self.assertTrue(resolve(root,'sync-v1/history/recommend/MINI-BUZZ/MINI-WOODY/A/B.json')[0]['available'])
  manifest_path=root/f"v{pick['version']}/manifest.json";old=manifest_path.read_bytes();m=json.loads(old);m['scripts'][0]['lines'][1]['start_offset_ms']=0;manifest_path.write_text(json.dumps(m))
  with self.assertRaises(ValueError):read_pack(root,pick['version'])
  manifest_path.write_bytes(old)
  data['lines'][1]['start_offset_ms']=900;w=custom.save(w['id'],w['revision'],data)
  custom.start(w['id'],w['revision'],MODEL,1);w=self.wait_custom(custom,w['id']);self.assertEqual(w['status'],'ready',w.get('error'));self.assertEqual(len(self.calls),2)
  self.assertEqual(manifest_path.read_bytes(),old)

 def test_sync_republication_has_new_wire_id_and_is_unheard(self):
  from realtime_mock.listening_history import recommend_for_devices,complete
  from tests.test_publication import broker
  peer,_=self.connect_broker();root=peer/'assets/peer-greetings';custom=Custom(self.app,self.publisher)
  data={'creation_mode':'custom','performance_mode':'pair','main_role':'buzz','partner':'woody','timing_mode':'sync_groups_v1','lines':[
   {'speaker_id':'buzz','text':'巡逻开始！','emotion':'neutral','audio_source':'tts','sync_group':1,'start_offset_ms':0},
   {'speaker_id':'woody','text':'等等，我先说！','emotion':'neutral','audio_source':'tts','sync_group':1,'start_offset_ms':500}]}
  w=custom.save(None,0,data);custom.start(w['id'],1,MODEL,1);w=self.wait_custom(custom,w['id']);self.assertEqual(w['status'],'ready',w)
  custom.start(w['id'],1,MODEL,1,True);w=self.wait_custom(custom,w['id']);self.assertEqual(w['status'],'published',w)
  old=recommend_for_devices(root,'buzz','woody','DEVICE-A','DEVICE-B',True);complete(root,old['history_ticket']);calls=len(self.calls)
  new=broker.set_enabled(old['version'],old['script_id'],True,peer,republish=True,data=self.data)
  chosen=recommend_for_devices(root,'buzz','woody','DEVICE-A','DEVICE-B',True)
  self.assertEqual(chosen['content_id'],new['content_id']);self.assertNotEqual(chosen['content_id'],old['content_id']);self.assertEqual(chosen['recommendation_reason'],'unheard')
  for doll in ('MINI-BUZZ','MINI-WOODY'):
   oldwire,_=resolve(root,f"sync-v1/v{old['version']}/full/wb_greeting_01.{doll}.json")
   wire,_=resolve(root,f"sync-v1/v{new['version']}/full/wb_greeting_01.{doll}.json")
   self.assertEqual(wire['content_id'],new['content_id']);self.assertEqual(wire['timing_sha256'],oldwire['timing_sha256']);self.assertEqual(wire['lines'],oldwire['lines'])
  self.assertEqual(len(self.calls),calls)

class NativeTimingPublicationTests(unittest.TestCase):
 setUp=fixtures.BatchTests.setUp
 tearDown=fixtures.BatchTests.tearDown
 connect_broker=fixtures.BatchTests.connect_broker
 files=fixtures.BatchTests.files
 wait=fixtures.BatchTests.wait
 def test_native_full_opener_and_sync_lookup(self):
  import uuid
  peer,_=self.connect_broker();root=peer/'assets/peer-greetings';files=self.files()
  item=files[0]['data']['entries'][0];item['timing_mode']='sync_groups_v1'
  for i,line in enumerate(item['lines']):line.update(sync_group=i//2+1,start_offset_ms=0 if i%2==0 else 500)
  batch=self.manager.parse(files,str(uuid.uuid4()));self.manager.generate(batch['id'],MODEL);ready=self.wait(batch['id'])
  self.assertEqual(ready['status'],'ready',ready)
  self.manager.publish(batch['id']);done=self.wait(batch['id']);self.assertEqual(done['status'],'published',done)
  pick,_=resolve(root,'sync-v1/recommend-v2/MINI-BUZZ/MINI-WOODY/-.json');version=pick['version'];sid=pick['script_id']
  wire,_=resolve(root,f'sync-v1/v{version}/full/wb_greeting_{sid:02d}.MINI-BUZZ.json')
  self.assertEqual(wire['lines'][0]['sync_group'],0);self.assertEqual(wire['lines'][1]['sync_group'],1)
  self.assertEqual(wire['lines'][0]['playback_type'],'native')
  for line in wire['lines']:
   if line['role']==2:
    for asset in (line,line['action']):self.assertTrue(resolve(root,f'v{version}/'+asset['file'])[1].exists())
  manifest=json.loads((root/f'v{version}/manifest.json').read_text());opener=manifest['scripts'][0]['opener']
  route=f"lookup/MINI-BUZZ/MINI-WOODY/{opener['action_sha256']}/{opener['audio_sha256']}.json"
  self.assertEqual(resolve(root,'sync-v1/'+route)[0]['version'],version)
  legacy=resolve(root,route)[0]
  self.assertTrue(not legacy.get('available') or legacy['version']!=version)
