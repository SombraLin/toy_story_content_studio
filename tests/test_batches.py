import copy,hashlib,json,shutil,tempfile,time,unittest,uuid
from pathlib import Path
from unittest.mock import patch
from studio.core import Studio,ROOT,Problem
from studio.publication import Publisher
from studio.batches import Batches
from tests.test_studio import content
import tests.test_publication as fixtures
from studio.release_library import inventory

MODEL='qwen-audio-3.1-tts-flash'
class BatchTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.data=Path(self.tmp.name)/'data';self.calls=[]
  raw=(ROOT.parent/'aliyun_realtime_mock/assets/peer-greetings/v50003/wb_greeting_01/01_woody.mp3').read_bytes()
  def tts(*args):self.calls.append(args);return raw,{'model':MODEL}
  self.app=Studio(self.data,tts_provider=tts);self.publisher=Publisher(self.app);self.manager=Batches(self.app,self.publisher)
 def tearDown(self):
  for _ in range(500):
   if not self.manager.worker.locked():break
   time.sleep(.02)
  self.tmp.cleanup()
 def files(self,two=False):
  item={'source':'buzz-action-01','partner':'woody','variant_id':'v01',**content()}
  entries=[item]
  if two:
   other=copy.deepcopy(item);other['variant_id']='v02';other['title']='第二个笑点';other['lines'][0]['text']='警长听见了，可你的总部这会儿好像在打盹。';entries.append(other)
  return [{'name':'example.json','data':{'schema_version':1,'entries':entries}}]
 def wait(self,batch_id):
  for _ in range(1500):
   if not self.manager.worker.locked():return self.manager.details(batch_id)
   time.sleep(.02)
  self.fail('batch worker timed out')
 def connect_broker(self):
  peer,job,folder,helper=fixtures.PublicationTests.fixture(self)
  shutil.copytree(ROOT.parent/'aliyun_realtime_mock/assets/action-library',peer/'assets/action-library')
  files=helper.managed(peer);(peer/'release-manifest.json').write_text(json.dumps({'release_id':'test-base','files':files,'content_sha256':helper.digest(files)}))
  def rpc(payload):
   if payload['operation']=='status':return fixtures.broker.version_status(peer,self.data,payload.get('reserve',False))
   if payload['operation']=='publish':return fixtures.broker.commit(payload['job_id'],peer,self.data)
   if payload['operation']=='library':return inventory(peer/'assets/peer-greetings')
   raise AssertionError(payload)
  self.publisher.rpc=rpc;return peer,helper
 def test_parse_is_atomic_no_model_calls_no_draft_overwrite_and_idempotent(self):
  draft=self.app.save_draft('buzz-action-01','woody',content(),0)
  request=str(uuid.uuid4())
  result=self.manager.parse(self.files(two=True),request)
  self.assertEqual(len(result['entries']),2);self.assertEqual(result['audio_total'],8)
  self.assertEqual(self.calls,[]);self.assertEqual(self.app.draft('buzz-action-01','woody'),draft)
  self.assertEqual(self.manager.parse(self.files(two=True),request)['id'],request)
  broken=self.files();broken[0]['data']['entries'][0]['lines'][0]['text']='bad'
  with self.assertRaises(Problem) as error:self.manager.parse(broken,str(uuid.uuid4()))
  self.assertTrue(error.exception.extra['errors']);self.assertEqual(len(self.manager.list()['batches']),1)
 def test_duplicates_tags_and_unknown_roles_rejected(self):
  for mutate in [lambda e:e.update(partner='unknown'),lambda e:e['lines'][0].update(qwen_tts_text='[happy]invalid'),lambda e:e['lines'][0].update(speaker_id='buzz')]:
   files=self.files();mutate(files[0]['data']['entries'][0])
   with self.assertRaises(Problem):self.manager.parse(files,str(uuid.uuid4()))
  files=self.files();files[0]['data']['entries']*=2
  with self.assertRaises(Problem):self.manager.parse(files,str(uuid.uuid4()))
 def test_audio_motion_then_explicit_publish_supports_two_variants(self):
  peer,helper=self.connect_broker();original=self.app.draft('buzz-action-01','woody')
  batch=self.manager.parse(self.files(two=True),str(uuid.uuid4()));bid=batch['id'];root=peer/'assets/peer-greetings';before=(root/'device-bindings.json').read_bytes()
  self.manager.generate(bid,MODEL);ready=self.wait(bid)
  self.assertEqual(ready['status'],'ready',ready)
  self.assertEqual(ready['counts'],{'prepared':2});self.assertEqual(len(self.calls),5) # Three unchanged clips reused.
  self.assertEqual((root/'device-bindings.json').read_bytes(),before)
  self.assertFalse((root/'v50004').exists());self.assertFalse((root/'v50005').exists())
  self.assertEqual(self.app.draft('buzz-action-01','woody'),original)
  ids=[e['id'] for e in ready['entries']]
  self.assertTrue(self.manager.media(ids[0],1).is_file());self.assertTrue(all(len(e['motions'])==4 for e in ready['entries']))
  self.manager.publish(bid);done=self.wait(bid);self.assertEqual(done['status'],'published',done)
  helper.verify(peer);self.assertEqual(len([e for e in inventory(root)['contents'] if e['enabled']]),2)
  with self.assertRaises(Problem):self.manager.publish(bid)
  self.assertEqual(len(self.calls),5)
 def test_reimport_reuses_exact_published_audio_and_motion_before_publish(self):
  peer,_=self.connect_broker();batch=self.manager.parse(self.files(),str(uuid.uuid4()))
  self.manager.generate(batch['id'],MODEL);ready=self.wait(batch['id']);self.manager.publish(batch['id']);published=self.wait(batch['id'])
  self.assertEqual(published['status'],'published',published);version=published['entries'][0]['result']['version']
  again=self.manager.parse(self.files(),str(uuid.uuid4()));calls=len(self.calls)
  self.manager.generate(again['id'],MODEL);prepared=self.wait(again['id'])
  self.assertEqual(prepared['status'],'ready',prepared);self.assertEqual(len(self.calls),calls)
  self.assertEqual(self.manager.media(prepared['entries'][0]['id'],1).read_bytes(),self.manager.media(published['entries'][0]['id'],1).read_bytes())
  self.assertEqual(prepared['entries'][0]['motions'][0]['source_action'],ready['entries'][0]['motions'][0]['source_action'])
  self.manager.publish(again['id']);done=self.wait(again['id']);self.assertEqual(done['entries'][0]['result']['version'],version)
 def test_cache_only_never_calls_tts_provider(self):
  batch=self.manager.parse(self.files(),str(uuid.uuid4()));self.manager.generate(batch['id'],MODEL,cache_only=True);result=self.wait(batch['id'])
  self.assertEqual(result['status'],'partial');self.assertEqual(self.calls,[])
  self.assertIn('缓存',result['entries'][0]['error'])
 def test_failure_retry_reuses_successful_clips_and_never_auto_publishes(self):
  peer,_=self.connect_broker();calls=[];provider=self.app.tts_provider
  def once(*args):
   calls.append(args[0])
   if len(calls)==1:raise Problem('simulated temporary failure')
   return provider(*args)
  self.app.tts_provider=once;batch=self.manager.parse(self.files(),str(uuid.uuid4()));self.manager.generate(batch['id'],MODEL);failed=self.wait(batch['id'])
  self.assertEqual(failed['counts'],{'failed':1})
  self.app.tts_provider=provider;self.manager.generate(batch['id'],MODEL);ready=self.wait(batch['id'])
  self.assertEqual(ready['status'],'ready',ready);self.assertEqual(ready['entries'][0]['status'],'prepared')
  self.assertFalse((peer/'assets/peer-greetings/v50004').exists())
 def test_publish_before_prepare_and_model_changes_are_rejected(self):
  batch=self.manager.parse(self.files(),str(uuid.uuid4()))
  with self.assertRaises(Problem):self.manager.publish(batch['id'])
  self.manager.generate(batch['id'],MODEL,cache_only=True);self.wait(batch['id'])
  with self.assertRaises(Problem):self.manager.generate(batch['id'],'cosyvoice-v3.5-plus')
 def test_version_reservations_are_unique_without_live_materials(self):
  peer,_=self.connect_broker();a=fixtures.broker.version_status(peer,self.data,True);b=fixtures.broker.version_status(peer,self.data,True)
  self.assertNotEqual(a['next_version'],b['next_version']);self.assertFalse((peer/f"assets/peer-greetings/v{a['next_version']}").exists())
 def test_restart_does_not_generate_or_publish(self):
  batch=self.manager.parse(self.files(),str(uuid.uuid4()))
  with self.app.connect() as c:
   c.execute("UPDATE batches SET status='generating' WHERE id=?",(batch['id'],));c.execute("UPDATE batch_entries SET status='audio_generating' WHERE batch_id=?",(batch['id'],))
  manager=Batches(self.app,self.publisher);result=manager.details(batch['id'])
  self.assertEqual(result['status'],'interrupted');self.assertEqual(result['entries'][0]['status'],'failed');self.assertEqual(self.calls,[])
