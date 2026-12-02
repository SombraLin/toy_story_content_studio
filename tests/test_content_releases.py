import copy
import hashlib
import json
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from studio.core import Studio, Problem
from studio.custom import Custom
from studio.publication import Publisher
from studio.app_content import AppContent
from studio.free_content import FreeContent


class ContentReleaseTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  with tempfile.TemporaryDirectory() as tmp:
   file=Path(tmp)/'beats.wav'
   subprocess.run(['ffmpeg','-v','error','-y','-f','lavfi','-i',r'aevalsrc=0.6*sin(2*PI*120*t)*lt(mod(t\,0.5)\,0.09):s=8000:d=6',str(file)],check=True)
   cls.audio=file.read_bytes()
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.studio=Studio(self.tmp.name)
  self.publisher=Publisher(self.studio)
  self.publisher.rpc=lambda q:{'contents':[],'errors':[]} if q['operation']=='library' else (_ for _ in ()).throw(AssertionError(q))
  self.custom=Custom(self.studio,self.publisher);self.free=FreeContent(self.studio,AppContent(self.studio))
  asset=self.custom.upload(self.audio)
  self.data={'performance_mode':'solo','main_role':'woody','title':'内容生命周期测试','motion_style':{'type':'music','intensity':'intense'},'lines':[{'speaker_id':'woody','audio_source':'upload','audio_asset_id':asset['fingerprint']}]}
 def tearDown(self):
  self.wait();self.tmp.cleanup()
 def wait(self):
  for _ in range(1000):
   if not self.custom.lock.locked():return
   time.sleep(.02)
  self.fail('worker timed out')
 def prepare(self,w):
  self.custom.start(w['id'],w['revision'],None,None);self.wait();w=self.custom.get(w['id']);self.assertEqual(w['status'],'ready',w);return w
 def publish(self,w):
  self.custom.start(w['id'],w['revision'],None,None,True);self.wait();w=self.custom.get(w['id']);self.assertEqual(w['status'],'published',w);return w
 def result(self,w):
  with self.studio.connect() as c:return json.loads(c.execute('SELECT result FROM publications WHERE id=?',(w['job_id'],)).fetchone()[0])
 def test_edit_publish_republish_inventory_delete_and_old_playback(self):
  w=self.custom.save(None,0,self.data);w=self.publish(self.prepare(w));first=self.result(w)
  first_item=next(i for i in self.publisher.library()['contents'] if i['content_id']==first['content_id'])
  self.assertEqual(first_item['channel'],'app_free');self.assertEqual(first_item['lines'][0]['action_diagnostics']['source_action'],'woody_dance_v1:music_intense')
  folder,meta=self.free.material(next(i for i in self.free.catalog('MINI-WOODY') if i['content_id']==first['content_id']))
  old_motion=(folder/'motion.sh').read_bytes()
  # A currently playing ticket remains valid after replacement and deletion.
  token='T'*32
  with self.studio.connect() as c:c.execute('INSERT INTO free_playbacks VALUES(?,?,?,?,?,?)',(token,'owner','sn',first['content_id'],str(folder),time.time()+900))
  updated=copy.deepcopy(w['data']);updated['motion_style']['intensity']='gentle';w=self.custom.save(w['id'],w['revision'],updated)
  with self.assertRaises(Problem):self.custom.start(w['id'],w['revision'],None,None,True)
  w=self.prepare(w)
  self.assertTrue(next(i for i in self.publisher.library()['contents'] if i['content_id']==first['content_id'])['has_prepared_update'])
  w=self.publish(w);second=self.result(w)
  self.assertNotEqual(first['content_id'],second['content_id'])
  new_item=next(i for i in self.publisher.library()['contents'] if i['content_id']==second['content_id'])
  self.assertEqual(new_item['lines'][0]['action_diagnostics']['source_action'],'woody_dance_v1:music_gentle')
  self.assertEqual((folder/'motion.sh').read_bytes(),old_motion)
  self.assertEqual({i['content_id'] for i in self.free.catalog('MINI-WOODY')},{second['content_id']})
  # Already-published works can explicitly publish again, with a new edition.
  w=self.publish(w);third=self.result(w);self.assertNotEqual(second['content_id'],third['content_id'])
  republished=self.publisher.republish(None,None,'app_free',third['content_id']);fourth=republished['content_id']
  self.assertNotEqual(third['content_id'],fourth)
  self.publisher.set_enabled(None,None,False,'app_free',fourth)
  self.assertFalse(self.free.catalog('MINI-WOODY'))
  self.publisher.set_enabled(None,None,True,'app_free',fourth)
  self.publisher.delete(None,None,'app_free',first['content_id'])
  self.assertNotIn(first['content_id'],{i['content_id'] for i in self.publisher.library()['contents']})
  self.assertEqual(self.free.asset(token,'motion.sh')[0].read_bytes(),old_motion)
  with self.assertRaises(Problem):self.publisher.set_enabled(None,None,True,'app_free',first['content_id'])
  self.publisher.delete(None,None,'app_free',fourth)
  self.assertFalse(self.free.catalog('MINI-WOODY'))
  # Original source audio/work is retained for a new generation after deletion.
  self.assertEqual(self.custom.get(w['id'])['data']['title'],self.data['title'])
 def test_corrupt_immutable_target_cannot_report_publication_success(self):
  w=self.custom.save(None,0,self.data);w=self.publish(self.prepare(w));result=self.result(w)
  with self.studio.connect() as c:row=c.execute('SELECT folder FROM custom_free_contents WHERE content_id=?',(result['content_id'],)).fetchone()
  (Path(row['folder'])/'motion.sh').write_bytes(b'corrupt')
  with self.assertRaises(Problem):self.custom._publish_app_free(w,w['job_id'])
 def test_invalid_management_requests_and_missing_broker_do_not_hide_local_contents(self):
  w=self.custom.save(None,0,self.data);w=self.publish(self.prepare(w));cid=self.result(w)['content_id']
  for channel,cid_,state in [('invalid',cid,False),('app_free','../../etc/passwd',True),('app_free',cid,'false')]:
   with self.assertRaises(Problem):self.publisher.set_enabled(None,None,state,channel,cid_)
  self.publisher.rpc=lambda q:(_ for _ in ()).throw(Problem('offline',503))
  self.assertIn(cid,{r['content_id'] for r in self.publisher.library()['contents']})


if __name__=='__main__':unittest.main()
