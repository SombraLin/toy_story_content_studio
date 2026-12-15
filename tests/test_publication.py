import hashlib,importlib.util,json,shutil,sqlite3,tempfile,unittest,uuid
from pathlib import Path
from unittest.mock import patch
from studio.core import Studio,ROOT,Problem
from studio.publication import Publisher
PEER=ROOT.parent/'aliyun_realtime_mock'
import sys
sys.path.append(str(PEER))
spec=importlib.util.spec_from_file_location('broker',ROOT/'scripts/publication_broker.py');broker=importlib.util.module_from_spec(spec);spec.loader.exec_module(broker)
class PublicationTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.data=Path(self.tmp.name)/'data';self.app=Studio(self.data);self.publisher=Publisher(self.app)
 def tearDown(self):self.tmp.cleanup()
 def test_status_and_missing_audio_never_build_or_publish(self):
  with patch('studio.publication.subprocess.run') as run,patch.object(self.publisher,'rpc') as rpc:
   state=self.publisher.status('buzz-action-01','woody','seed-audio-1.0',1.)
   self.assertFalse(state['eligible']);self.assertIn('1、2、3、4',state['reason']);self.assertFalse(run.called or rpc.called)
   with self.assertRaises(Problem):self.publisher.publish('buzz-action-01','woody',0,'seed-audio-1.0',1.,None,str(uuid.uuid4()))
   self.assertFalse(run.called or rpc.called)
 def test_other_cp_has_no_firmware_trigger_whitelist(self):
  state=self.publisher.status('buzz-action-01','lotso','seed-audio-1.0',1.);self.assertFalse(state['eligible']);self.assertIn('请先合成',state['reason'])
 def fixture(self):
  peer=Path(self.tmp.name)/'peer';root=peer/'assets/peer-greetings';root.mkdir(parents=True)
  for version in (50001,50003):
   p=root/f'v{version}';p.mkdir();shutil.copyfile(PEER/f'assets/peer-greetings/v{version}/manifest.json',p/'manifest.json')
  shutil.copytree(PEER/'assets/native-performances',peer/'assets/native-performances')
  (root/'device-bindings.json').write_text(json.dumps({'schema_version':1,'bindings':{'50001:1':{'version':50003,'script_id':1}}}))
  (peer/'scripts').mkdir();shutil.copyfile(PEER/'scripts/release_bundle.py',peer/'scripts/release_bundle.py')
  helper_spec=importlib.util.spec_from_file_location('release_helper',peer/'scripts/release_bundle.py');helper=importlib.util.module_from_spec(helper_spec);helper_spec.loader.exec_module(helper)
  files=helper.managed(peer);(peer/'release-manifest.json').write_text(json.dumps({'release_id':'test-base','files':files,'content_sha256':helper.digest(files)}))
  job=str(uuid.uuid4());folder=self.data/'publication-jobs'/job/'pack/v50004';shutil.copytree(PEER/'assets/peer-greetings/v50003',folder)
  p=folder/'manifest.json';manifest=json.loads(p.read_text());manifest['version']=50004;manifest['studio']['publication_fingerprint']='a'*64;p.write_text(json.dumps(manifest))
  draft={'lines':[{k:line[k] for k in ('speaker_id','text','emotion')} for line in manifest['scripts'][0]['lines']]}
  with self.app.connect() as c:
   c.execute('INSERT INTO drafts VALUES(?,?,?,?)',('buzz-action-01','woody',21,json.dumps(draft)))
   c.execute('INSERT INTO publications VALUES(?,?,?,?,?,?,?,?)',(job,'buzz-action-01','woody','a'*64,'building',None,None,0))
  return peer,job,folder,helper
 def test_commit_updates_immutable_assets_binding_manifest_and_reuses_same_content(self):
  peer,job,folder,helper=self.fixture();result=broker.commit(job,peer,self.data)
  self.assertEqual(result['version'],50004);self.assertEqual(result['lines'],4);helper.verify(peer)
  self.assertFalse(result['enabled']);self.assertEqual(json.loads((peer/'assets/peer-greetings/device-bindings.json').read_text())['bindings']['50001:1']['version'],50003)
  broker.set_enabled(50004,1,True,peer)
  binding=json.loads((peer/'assets/peer-greetings/device-bindings.json').read_text());self.assertEqual(binding['bindings']['50001:1']['version'],50004)
  self.assertTrue((peer/'assets/peer-greetings/v50003/manifest.json').exists());self.assertTrue(broker.commit(job,peer,self.data)['reused'])
 def test_corrupt_asset_or_changed_draft_never_updates_binding(self):
  peer,job,folder,helper=self.fixture();audio=folder/'wb_greeting_01/01_woody.mp3';audio.write_bytes(b'bad')
  with self.assertRaises(ValueError):broker.commit(job,peer,self.data)
  helper.verify(peer);self.assertFalse((peer/'assets/peer-greetings/v50004').exists())
 def test_changed_draft_never_updates_binding(self):
  peer,job,folder,helper=self.fixture()
  with self.app.connect() as c:c.execute('UPDATE drafts SET revision=22')
  with self.assertRaises(ValueError):broker.commit(job,peer,self.data)
  helper.verify(peer);self.assertFalse((peer/'assets/peer-greetings/v50004').exists())
 def test_invalid_job_path_rejected(self):
  with self.assertRaises(ValueError):broker.commit('../../etc/passwd',Path(self.tmp.name),self.data)
 def test_explicit_click_builds_normalized_audio_and_motion_without_model_calls(self):
  manifest=json.loads((PEER/'assets/peer-greetings/v50003/manifest.json').read_text())
  draft=self.app.draft('buzz-action-01','woody');draft['lines']=[{k:r[k] for k in ('speaker_id','text','emotion')} for r in manifest['scripts'][0]['lines']];self.app.save_draft('buzz-action-01','woody',draft,0)
  speech=[]
  for row in manifest['scripts'][0]['lines']:
   raw=(PEER/'assets/peer-greetings/v50003'/row['file']).read_bytes();fp=hashlib.sha256(raw).hexdigest();(self.app.audio_dir/(fp+'.mp3')).write_bytes(raw)
   speech.append({k:row[k] for k in ('text','speaker_id','emotion','bytes','sha256')}|{'model':'seed-audio-1.0','duration_ms':row['audio_duration_ms'],'fingerprint':fp})
  self.app.speech_status=lambda *args:speech
  request=str(uuid.uuid4());calls=[]
  def rpc(payload):
   calls.append(payload['operation'])
   if payload['operation']=='status':return {'peer_root':str(PEER/'assets/peer-greetings'),'next_version':50004}
   built=json.loads((self.data/'publication-jobs'/request/'pack/v50004/manifest.json').read_text())
   for row in built['scripts'][0]['lines']:
    self.assertIn('normalization',row);self.assertTrue(row['action_diagnostics']['continuous']);self.assertTrue((self.data/'publication-jobs'/request/'pack/v50004'/row['action']['file']).exists())
   return {'version':50004,'script_id':1}
  with patch.object(self.publisher,'rpc',side_effect=rpc):
   result=self.publisher.publish('buzz-action-01','woody',1,'seed-audio-1.0',1.,None,request)
   again=self.publisher.publish('buzz-action-01','woody',1,'seed-audio-1.0',1.,None,request)
  self.assertEqual(result,again);self.assertEqual(calls,['status','publish']);self.assertEqual(self.publisher.status('buzz-action-01','woody','seed-audio-1.0',1.)['latest']['status'],'ready')
 def test_commit_failure_restores_binding_and_release_manifest(self):
  peer,job,folder,helper=self.fixture();original=broker.atomic;failed=False
  def fail_once(path,raw):
   nonlocal failed
   if path.name=='release-manifest.json' and not failed:failed=True;raise OSError('injected commit failure')
   return original(path,raw)
  with patch.object(broker,'atomic',side_effect=fail_once):
   with self.assertRaises(OSError):broker.commit(job,peer,self.data)
  helper.verify(peer);self.assertFalse((peer/'assets/peer-greetings/v50004').exists())
  self.assertEqual(json.loads((peer/'assets/peer-greetings/device-bindings.json').read_text())['bindings']['50001:1']['version'],50003)
 def test_stale_revision_fails_before_build(self):
  self.publisher.input=lambda *args:({'revision':2},[],'a'*64)
  with patch.object(self.publisher,'rpc') as rpc:
   with self.assertRaises(Problem):self.publisher.publish('buzz-action-01','woody',1,'seed-audio-1.0',1.,None,str(uuid.uuid4()))
   self.assertFalse(rpc.called)

 def test_action10_build_commit_and_latest_lookup_without_legacy_alias(self):
  from studio.native_registry import opener,lookup_key
  build_spec=importlib.util.spec_from_file_location('dynamic_builder',ROOT/'scripts/publish_device_continuation.py');builder=importlib.util.module_from_spec(build_spec);build_spec.loader.exec_module(builder)
  peer,job,folder,helper=self.fixture();old=json.loads((folder/'manifest.json').read_text())
  snapshot=folder.parent.parent/'snapshot.json';rows=[]
  for i,line in enumerate(old['scripts'][0]['lines'],1):
   name=f"{i:02d}_{line['speaker_id']}.mp3";raw=(folder/line['file']).read_bytes();(snapshot.parent/name).write_bytes(raw)
   rows.append({**line,'model':old['model'],'file':name,'index':i,'duration_ms':line['audio_duration_ms'],'fingerprint':line.get('studio_audio_fingerprint','a'*64)})
  dialogue={k:old['scripts'][0]['lines'][0].get(k,'') for k in ('title','premise')};dialogue['lines']=[{k:line[k] for k in ('speaker_id','emotion','text')} for line in old['scripts'][0]['lines']]
  snapshot.write_text(json.dumps({'draft':{'source':'buzz-action-10','partner':'woody','revision':21,'data':dialogue},'speech':rows,'publication_fingerprint':'a'*64}))
  shutil.rmtree(folder)
  result=builder.build(snapshot,PEER/'assets/peer-greetings',50004,folder.parent)
  self.assertEqual(result['script_id'],1)
  with self.app.connect() as c:
   c.execute('DELETE FROM drafts');c.execute('INSERT INTO drafts VALUES(?,?,?,?)',('buzz-action-10','woody',21,json.dumps(dialogue)))
   c.execute('UPDATE publications SET source=? WHERE id=?',('buzz-action-10',job))
  committed=broker.commit(job,peer,self.data);self.assertEqual(committed['version'],50004);helper.verify(peer)
  self.assertFalse(committed['enabled']);broker.set_enabled(50004,1,True,peer)
  root=peer/'assets/peer-greetings';registry=json.loads((root/'latest.json').read_text());entry=registry['entries'][lookup_key('buzz-action-10','woody')]
  self.assertEqual(entry['version'],50004)
  self.assertEqual(json.loads((root/'device-bindings.json').read_text())['bindings']['50001:1']['version'],50003)
  identity=opener('buzz-action-10','woody')
  from realtime_mock.peer_greetings import resolve
  reply,_=resolve(root,f"lookup/buzz/woody/{identity['action_sha256']}/{identity['audio_sha256']}.json")
  self.assertTrue(reply['available']);self.assertEqual(reply['version'],50004)
