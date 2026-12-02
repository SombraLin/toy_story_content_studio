import json,shutil,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from studio.core import ROOT
from studio.release_library import inventory,update_pool
from tests.test_publication import PublicationTests,broker
from realtime_mock.peer_greetings import resolve

class ReleaseLibraryTests(unittest.TestCase):
 setUp=PublicationTests.setUp
 tearDown=PublicationTests.tearDown
 fixture=PublicationTests.fixture
 def test_same_action_variants_survive_and_alternate(self):
  peer,job,folder,helper=self.fixture();broker.commit(job,peer,self.data);root=peer/'assets/peer-greetings'
  second=root/'v50005';shutil.copytree(root/'v50004',second)
  p=second/'manifest.json';m=json.loads(p.read_text());m['version']=50005;m['studio']['content_id']='cp-'+'b'*32;m['studio']['publication_fingerprint']='b'*64;p.write_text(json.dumps(m))
  pool,bindings,_=update_pool(root,50005,1,True);(root/'latest.json').write_text(json.dumps(pool));(root/'device-bindings.json').write_text(json.dumps(bindings))
  inv=inventory(root)['contents'];self.assertEqual({r['version'] for r in inv if r['enabled']},{50004,50005})
  first=resolve(root,'recommend/MINI-BUZZ/MINI-WOODY/-.json')[0]
  second=resolve(root,f"recommend/MINI-BUZZ/MINI-WOODY/{first['content_id']}.json")[0]
  self.assertNotEqual(first['content_id'],second['content_id']);self.assertEqual({first['version'],second['version']},{50004,50005})
  for result in (first,second):
   for doll in ('MINI-BUZZ','MINI-WOODY'):
    full=resolve(root,f"v{result['version']}/full/wb_greeting_01.{doll}.json")[0];self.assertEqual(full['content_id'],result['content_id'])
  pool,bindings,_=update_pool(root,50005,1,False);(root/'latest.json').write_text(json.dumps(pool));(root/'device-bindings.json').write_text(json.dumps(bindings))
  self.assertEqual(resolve(root,'recommend/MINI-BUZZ/MINI-WOODY/-.json')[0]['version'],50004)
  pool,bindings,_=update_pool(root,50004,1,False);(root/'latest.json').write_text(json.dumps(pool));(root/'device-bindings.json').write_text(json.dumps(bindings))
  self.assertFalse(resolve(root,'recommend/MINI-BUZZ/MINI-WOODY/-.json')[0]['available'])
  self.assertEqual(len(resolve(root,'v50005/full/wb_greeting_01.MINI-BUZZ.json')[0]['lines']),5)
  self.assertNotIn('50001:1',bindings['bindings'])
 def test_publication_time_survives_disable_and_enable(self):
  peer,job,folder,helper=self.fixture();broker.commit(job,peer,self.data);root=peer/'assets/peer-greetings'
  before=json.loads((root/'latest.json').read_text());stamp=before['publication_times']['50004:1'];self.assertGreater(stamp,0)
  broker.set_enabled(50004,1,False,peer);broker.set_enabled(50004,1,True,peer)
  after=json.loads((root/'latest.json').read_text());self.assertEqual(after['publication_times']['50004:1'],stamp)
  self.assertTrue(all(e['published_at']==stamp for e in after['entries'].values() if e['version']==50004))
 def test_republish_creates_new_identity_and_is_unheard_after_old_completion(self):
  from realtime_mock.listening_history import recommend_for_devices,complete,connect
  peer,job,folder,helper=self.fixture();broker.commit(job,peer,self.data);root=peer/'assets/peer-greetings'
  assets={p.relative_to(root/'v50004'):p.read_bytes() for p in (root/'v50004').rglob('*') if p.is_file()}
  first=recommend_for_devices(root,'buzz','woody','DEVICE-A','DEVICE-B');complete(root,first['history_ticket'])
  late=recommend_for_devices(root,'buzz','woody','DEVICE-C','DEVICE-D')
  version=50004;ids={first['content_id']}
  for _ in range(2):
   result=broker.set_enabled(version,1,True,peer,republish=True,data=self.data)
   helper.verify(peer);self.assertTrue(result['republished']);self.assertTrue(result['enabled'])
   self.assertNotIn(result['content_id'],ids);ids.add(result['content_id']);self.assertGreater(result['version'],version)
   self.assertEqual(result['previous_version'],version)
   pick=recommend_for_devices(root,'buzz','woody','DEVICE-A','DEVICE-B')
   self.assertEqual(pick['content_id'],result['content_id']);self.assertEqual(pick['recommendation_reason'],'unheard')
   self.assertEqual(pick['version'],result['version']);self.assertNotEqual(pick['history_ticket'],first['history_ticket'])
   wire=resolve(root,f"v{result['version']}/full/wb_greeting_01.MINI-BUZZ.json")[0]
   self.assertEqual(wire['content_id'],result['content_id'])
   for name,raw in assets.items():
    self.assertEqual((root/'v50004'/name).read_bytes(),raw)
    if name.name!='manifest.json':self.assertEqual((root/f"v{result['version']}"/name).read_bytes(),raw)
   rows=inventory(root)['contents'];self.assertFalse(next(r for r in rows if r['version']==version)['enabled'])
   self.assertTrue(next(r for r in rows if r['version']==result['version'])['enabled'])
   complete(root,pick['history_ticket']);version=result['version'];broker.set_enabled(version,1,False,peer)
  complete(root,late['history_ticket'])
  with connect(root) as c:
   self.assertEqual(c.execute('SELECT COUNT(*) FROM heard WHERE content_id=?',(first['content_id'],)).fetchone()[0],4)

 def test_republish_rejects_bad_parameters_and_rolls_back_new_version(self):
  peer,job,folder,helper=self.fixture();broker.commit(job,peer,self.data);root=peer/'assets/peer-greetings'
  for version,sid,enabled,republish in [(True,1,True,True),(50004,True,True,True),(50004,1,False,True),(50004,1,True,'true')]:
   with self.assertRaises(ValueError):broker.set_enabled(version,sid,enabled,peer,republish=republish,data=self.data)
  paths=[root/'latest.json',root/'device-bindings.json',peer/'release-manifest.json']
  before={p:p.read_bytes() for p in paths};versions=set(root.glob('v*'));original=broker.atomic;failed=False
  def fail_once(path,raw):
   nonlocal failed
   if path.name=='release-manifest.json' and not failed:failed=True;raise OSError('injected')
   return original(path,raw)
  with patch.object(broker,'atomic',side_effect=fail_once):
   with self.assertRaises(OSError):broker.set_enabled(50004,1,True,peer,republish=True,data=self.data)
  self.assertEqual({p:p.read_bytes() for p in paths},before);self.assertEqual(set(root.glob('v*')),versions);helper.verify(peer)

 def test_invalid_state_and_corrupt_assets_cannot_be_enabled(self):
  peer,job,folder,helper=self.fixture();broker.commit(job,peer,self.data);root=peer/'assets/peer-greetings'
  for args in [(True,1,True),(50004,1,'true'),(50004,True,False)]:
   with self.assertRaises(ValueError):update_pool(root,*args)
  (root/'v50004/wb_greeting_01/01_woody.mp3').write_bytes(b'corrupt')
  with self.assertRaises(ValueError):update_pool(root,50004,1,True)
 def test_delete_hides_inventory_and_recommendations_but_keeps_immutable_assets(self):
  peer,job,folder,helper=self.fixture();broker.commit(job,peer,self.data);root=peer/'assets/peer-greetings'
  before={p.relative_to(root/'v50004'):p.read_bytes() for p in (root/'v50004').rglob('*') if p.is_file()}
  result=broker.set_enabled(50004,1,False,peer,delete=True);self.assertTrue(result['deleted']);helper.verify(peer)
  self.assertFalse(any(r['version']==50004 for r in inventory(root)['contents']))
  self.assertFalse(resolve(root,'recommend/MINI-BUZZ/MINI-WOODY/-.json')[0]['available'])
  self.assertEqual(before,{p.relative_to(root/'v50004'):p.read_bytes() for p in (root/'v50004').rglob('*') if p.is_file()})
  with self.assertRaises(ValueError):broker.set_enabled(50004,1,True,peer)
  with self.assertRaises(ValueError):broker.set_enabled(50004,1,True,peer,republish=True,data=self.data)
 def test_state_commit_rollback_and_release_hash(self):
  peer,job,folder,helper=self.fixture();broker.commit(job,peer,self.data);helper.verify(peer)
  broker.set_enabled(50004,1,False,peer);helper.verify(peer);self.assertFalse(any(r['enabled'] for r in inventory(peer/'assets/peer-greetings')['contents']))
  broker.set_enabled(50004,1,True,peer);helper.verify(peer)
  before=(peer/'assets/peer-greetings/latest.json').read_bytes();original=broker.atomic;failed=False
  def fail_once(path,raw):
   nonlocal failed
   if path.name=='release-manifest.json' and not failed:failed=True;raise OSError('injected')
   return original(path,raw)
  with patch.object(broker,'atomic',side_effect=fail_once):
   with self.assertRaises(OSError):broker.set_enabled(50004,1,False,peer)
  helper.verify(peer);self.assertEqual((peer/'assets/peer-greetings/latest.json').read_bytes(),before)

 def test_music_opener_preserves_original_and_does_not_invent_spoken_text(self):
  from studio.native_registry import original,opener
  source=original('buzz-action-12','woody');identity=opener('buzz-action-12','woody')
  self.assertTrue(source['music_only']);self.assertEqual(identity['already_played_text'],'')
  self.assertEqual(identity['already_played_kind'],'music')
  self.assertEqual(identity['audio_sha256'],source['audio_sha256'])
  self.assertIn('Flamenco',identity['already_played_description'])
