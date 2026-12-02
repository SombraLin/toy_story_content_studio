"""Full chapter management and app activation, without cloud calls or real devices."""
import hashlib,json,tempfile,time,threading,unittest,zipfile
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from studio.core import Studio,Problem
from studio.app_content import AppContent
from tests.test_app_content import Accounts
from tests.test_audiobook_performance import AudiobookPerformanceTests

class ChapterTests(AudiobookPerformanceTests):
 def setUp(self):
  super().setUp();self.studio=Studio(self.root/'studio',provider=lambda m:({},{}));self.app=AppContent(self.studio,Accounts());self.books=self.app.audiobooks
 def ready(self):
  row=self.books.upload(self.package());id=row['id'];self.books.prepare(id)
  deadline=time.monotonic()+10
  while self.books.detail(id)['status']=='preparing' and time.monotonic()<deadline:time.sleep(.02)
  self.assertEqual(self.books.detail(id)['status'],'ready',self.books.detail(id));return id
 def test_import_prepare_publish_preserves_mp3_and_hides_drafts(self):
  row=self.books.upload(self.package());self.assertEqual(self.books.upload(self.package())['id'],row['id'])
  self.assertEqual(self.books.app_listing(),[])
  with self.assertRaises(Problem):self.books.publish(row['id'])
  id=self.ready();self.books.publish(id)
  self.assertEqual(self.books.asset(id,'chapter.mp3').read_bytes(),self.audio)
  self.assertEqual(len(self.books.app_listing('TESTSN1','MINI-WOODY')),1)
  self.assertEqual(self.books.app_listing('TESTSN1','MINI-BUZZ'),[])
  self.assertEqual(self.app.listing('owner','TESTSN1',doll_id='MINI-WOODY')['contents'][0]['content_id'],id)
  self.books.publish(id,False);self.assertFalse(self.books.app_listing())
  from studio.publication import Publisher
  publisher=Publisher(self.studio);publisher.rpc=lambda q:{'contents':[],'errors':[]}
  self.assertEqual(next(r for r in publisher.library()['contents'] if r['content_id']==id)['channel'],'audiobook')
  publisher.set_enabled(None,None,True,'audiobook',id);self.assertTrue(self.books.app_listing())
  publisher.delete(None,None,'audiobook',id);self.assertFalse(self.books.app_listing())
  self.assertNotIn(id,{r['content_id'] for r in publisher.library()['contents']})
  self.assertEqual(self.books.asset(id,'chapter.mp3').read_bytes(),self.audio)
  self.books.publish(id);self.assertTrue(self.books.app_listing())
  self.assertIn(id,{r['content_id'] for r in publisher.library()['contents']})
 def test_http_upload_actions_app_activation_and_device_assets(self):
  from server import Server
  server=Server(('127.0.0.1',0),self.studio,'test-long-studio-access-code');server.app_content=self.app
  thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start();base='http://127.0.0.1:'+str(server.server_address[1])
  def req(path,data=None,headers=None,raw=False):
   payload=data if raw else json.dumps(data).encode() if data is not None else None
   with urlopen(Request(base+path,data=payload,headers=headers or {}),timeout=15) as r:return r.status,r.read(),r.headers
  account={'apptoken':'owner','Content-Type':'application/json','Idempotency-Key':'chapter-http-test'}
  try:
   with self.assertRaises(HTTPError) as e:req('/api/audiobooks')
   self.assertEqual(e.exception.code,401)
   _,_,h=req('/api/login',{'code':'test-long-studio-access-code'},{'X-Studio-Request':'1','Content-Type':'application/json'})
   cookie=h['Set-Cookie'].split(';')[0];browser={'Cookie':cookie,'X-Studio-Request':'1','Content-Type':'application/octet-stream'}
   _,raw,_=req('/api/audiobooks/upload',self.package().read_bytes(),browser,True);id=json.loads(raw)['id']
   browser['Content-Type']='application/json'
   _,raw,_=req('/api/audiobooks/prepare',{'id':id},browser)
   deadline=time.monotonic()+10
   while self.books.detail(id)['status']=='preparing' and time.monotonic()<deadline:time.sleep(.02)
   req('/api/audiobooks/publish',{'id':id},browser)
   status,raw,h=req('/audiobook-media/'+id+'/chapter.mp3',headers={**browser,'Range':'bytes=0-127'})
   self.assertEqual(status,206);self.assertEqual(raw,self.audio[:128])
   _,raw,_=req('/api/v1/user-creations?device_sn=TESTSN1&doll_id=MINI-WOODY',headers=account)
   self.assertEqual(json.loads(raw)['contents'][0]['content_id'],id)
   body={'device':{'sn':'TESTSN1','doll_id':'MINI-WOODY'},'partner':None}
   with self.assertRaises(HTTPError):req('/api/v1/user-creations/'+id+'/activations',{**body,'device':{'sn':'NOTMINE','doll_id':'MINI-WOODY'}},account)
   _,raw,_=req('/api/v1/user-creations/'+id+'/activations',body,account);activation=json.loads(raw)
   _,again,_=req('/api/v1/user-creations/'+id+'/activations',body,account);self.assertEqual(json.loads(again),activation)
   args=activation['staging_commands'][0]['arguments'];self.assertEqual(args['timing_mode'],'audiobook_timeline_v1')
   device={'Authorization':'Bearer '+args['credential'],'X-Playback-Ticket':args['ticket'],'X-Device-SN':'TESTSN1'}
   prefix='/api/v1/device/user-playbacks/'+activation['activation_id']+'/assets/'
   _,raw,_=req(prefix+'manifest',headers=device);manifest=json.loads(raw)
   self.assertEqual(manifest['audio']['sha256'],hashlib.sha256(self.audio).hexdigest());self.assertEqual(manifest['kind'],'audiobook')
   _,raw,_=req(prefix+'chapter.mp3',headers=device);self.assertEqual(raw,self.audio)
   status,raw,_=req(prefix+'chapter.mp3',headers={**device,'Range':'bytes=0-127'});self.assertEqual(status,206);self.assertEqual(raw,self.audio[:128])
   with self.assertRaises(HTTPError):req(prefix+'chapter.mp3',headers={**device,'X-Device-SN':'TESTSN2'})
   with self.assertRaises(HTTPError):req(prefix+'../../source.zip',headers=device)
   req('/api/v1/user-creations/'+id+'/activations/'+activation['activation_id']+'/cancel',{},account)
   with self.assertRaises(HTTPError):req(prefix+'chapter.mp3',headers=device)
  finally:server.shutdown();server.server_close();thread.join()

if __name__=='__main__':unittest.main()
