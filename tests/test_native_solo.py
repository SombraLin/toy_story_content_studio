import copy,json,unittest,uuid
from pathlib import Path
from studio.core import Problem,ROOT
from studio.release_library import inventory
from tests.test_batches import BatchTests,MODEL
from realtime_mock.peer_greetings import resolve,recommend,full_script

class NativeSoloTests(unittest.TestCase):
 setUp=BatchTests.setUp
 tearDown=BatchTests.tearDown
 connect_broker=BatchTests.connect_broker
 wait=BatchTests.wait
 def files(self):
  return [{'name':'woody_solo.json','data':{'schema_version':1,'entries':[{
   'source':'woody-action-01','partner':None,'variant_id':'v01','creative_intent':'new_story','title':'一个人的晨会','premise':'晨会无人回应，警长和帽子配对收场。',
   'lines':[{'speaker_id':'woody','text':text,'emotion':'serious','qwen_tts_text':'[serious]'+text} for text in ['已经找到搭档的，请举起手来让我看一看！','怎么没有人举手，今天难道只有我值班？','既然只有我在，这顶牛仔帽就是我的搭档。','全票通过，今天的晨会到此结束，散会！']]}]}}]
 def test_import_catalog_all_woody_sources_preserves_version_and_tags(self):
  files=self.files();base=files[0]['data']['entries'][0]
  sources=[s for s in self.app.sources if s.startswith('woody-action-')]
  files[0]['data']['entries']=[dict(copy.deepcopy(base),source=s) for s in sources]
  result=self.manager.parse(files,str(uuid.uuid4()));self.assertEqual(len(result['entries']),len(sources));self.assertEqual(self.calls,[])
  row=result['entries'][0];self.assertEqual(row['partner'],'solo');self.assertEqual(row['data']['variant_id'],'v01');self.assertEqual(row['data']['creative_intent'],'new_story');self.assertTrue(row['data']['lines'][0]['qwen_tts_text'])
 def test_native_solo_real_prepare_publish_full_script_and_recommendation(self):
  peer,helper=self.connect_broker();root=peer/'assets/peer-greetings';before=(root/'device-bindings.json').read_bytes()
  batch=self.manager.parse(self.files(),str(uuid.uuid4()));bid=batch['id']
  self.manager.generate(bid,MODEL);batch=self.wait(bid);self.assertEqual(batch['status'],'ready',batch);self.assertEqual(batch['counts'],{'prepared':1})
  self.assertFalse(recommend(root,'woody','solo','-',True)['available'])
  self.manager.publish(bid);batch=self.wait(bid);self.assertEqual(batch['status'],'published',batch)
  pick=recommend(root,'woody','solo','-',True);self.assertTrue(pick['available']);self.assertFalse(recommend(root,'woody','buzz','-',True)['available'])
  script,_=resolve(root,f"v{pick['version']}/full/wb_greeting_01.MINI-WOODY.json")
  from realtime_mock.listening_history import recommend_for_devices,complete
  history=recommend_for_devices(root,'woody','solo','TEST-NATIVE-SOLO','-');self.assertEqual(history['content_id'],pick['content_id']);complete(root,history['history_ticket'])
  self.assertEqual(recommend_for_devices(root,'woody','solo','TEST-NATIVE-SOLO','-')['recommendation_reason'],'all_heard_random')
  self.assertEqual(len(script['lines']),5);self.assertTrue(all(l['role']==1 for l in script['lines']));self.assertEqual(script['peer_doll_id'],'')
  self.assertEqual(script['lines'][0]['playback_type'],'native');self.assertEqual(script['lines'][0]['action']['local_file'],'/sdcard/SpeAction/Action1.sh');self.assertEqual(script['lines'][0]['source_policy'],'prefer_local')
  self.assertTrue(all(l['playback_type']=='generated_url' for l in script['lines'][1:]))
  for line in script['lines']:
   for asset in (line,line['action']):self.assertTrue(resolve(root,f"v{pick['version']}/"+asset['file'])[1].exists())
  self.assertEqual(json.loads((root/'device-bindings.json').read_text()),json.loads(before))
  item=next(c for c in inventory(root)['contents'] if c['version']==pick['version']);self.assertEqual(item['performance_mode'],'solo');self.assertEqual(item['variant_id'],'v01');self.assertTrue(item['premise']);helper.verify(peer)
 def test_mixed_speakers_rejected_and_solo_variants_have_distinct_identity(self):
  broken=self.files();broken[0]['data']['entries'][0]['lines'][0]['speaker_id']='buzz'
  with self.assertRaises(Problem):self.manager.parse(broken,str(uuid.uuid4()))
  self.connect_broker();a=self.files()[0]['data']['entries'][0];b=copy.deepcopy(a);b['variant_id']='v02'
  batch=self.manager.parse([{'name':'versions.json','data':{'schema_version':1,'entries':[a,b]}}],str(uuid.uuid4()))
  self.manager.generate(batch['id'],MODEL);ready=self.wait(batch['id']);self.assertEqual(ready['counts'],{'prepared':2},ready)
  self.manager.publish(batch['id']);done=self.wait(batch['id']);self.assertEqual(done['status'],'published',done)
  rows=self.publisher.library()['contents'];ids={r['content_id'] for r in rows if r['partner']=='solo'};self.assertEqual(len(ids),2)
