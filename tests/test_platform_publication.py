import json,unittest
from tests.test_publication import PublicationTests,broker
from tests.test_content_releases import ContentReleaseTests

class PeerPlatformPublicationTests(unittest.TestCase):
 setUp=PublicationTests.setUp
 tearDown=PublicationTests.tearDown
 fixture=PublicationTests.fixture
 def test_stage_preserves_recommendations_then_explicit_enable(self):
  peer,job,folder,helper=self.fixture();path=peer/'assets/peer-greetings/device-bindings.json';before=path.read_bytes()
  result=broker.commit(job,peer,self.data)
  self.assertFalse(result['enabled']);self.assertEqual(result['publication_target'],'content_platform');self.assertEqual(path.read_bytes(),before)
  pool=json.loads((peer/'assets/peer-greetings/latest.json').read_text());self.assertFalse(pool['entries']);helper.verify(peer)
  broker.set_enabled(50004,1,True,peer);helper.verify(peer)
  self.assertEqual(json.loads(path.read_text())['bindings']['50001:1']['version'],50004)
 def test_release_drift_keeps_publication_guard(self):
  peer,job,folder,helper=self.fixture();(peer/'scripts/untracked.py').write_text('unexpected')
  with self.assertRaisesRegex(RuntimeError,'Release file mismatch'):broker.commit(job,peer,self.data)
  self.assertFalse((peer/'assets/peer-greetings/v50004').exists())

class AppPlatformPublicationTests(unittest.TestCase):
 setUpClass=classmethod(ContentReleaseTests.setUpClass.__func__)
 setUp=ContentReleaseTests.setUp
 tearDown=ContentReleaseTests.tearDown
 wait=ContentReleaseTests.wait
 prepare=ContentReleaseTests.prepare
 publish=ContentReleaseTests.publish
 result=ContentReleaseTests.result
 def test_app_stage_is_managed_but_invisible_until_enabled(self):
  work=self.custom.save(None,0,self.data);work=self.publish(self.prepare(work));result=self.result(work);cid=result['content_id']
  self.assertFalse(result['enabled']);self.assertFalse(self.free.catalog('MINI-WOODY'))
  item=next(i for i in self.publisher.library()['contents'] if i['content_id']==cid);self.assertFalse(item['enabled'])
  self.publisher.set_enabled(None,None,True,'app_free',cid);self.assertIn(cid,{r['content_id'] for r in self.free.catalog('MINI-WOODY')})
  work=self.publish(work);second=self.result(work)['content_id'];self.assertNotEqual(cid,second)
  self.assertEqual({r['content_id'] for r in self.free.catalog('MINI-WOODY')},{cid})
  republished=self.publisher.republish(None,None,'app_free',second);self.assertFalse(republished['enabled'])
  self.assertEqual({r['content_id'] for r in self.free.catalog('MINI-WOODY')},{cid})
