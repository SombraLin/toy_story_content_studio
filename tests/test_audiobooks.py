"""Full chapter management and app activation, without cloud calls or real devices."""
import hashlib,json,tempfile,time,threading,unittest,zipfile
from pathlib import Path
from unittest.mock import patch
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
 def test_delete_draft_hides_list_and_keeps_authorized_assets(self):
  row=self.books.upload(self.package());id=row['id']
  self.books.delete(id)
  self.assertEqual(self.books.listing()['chapters'],[])
  self.assertEqual(self.books.row(id)['status'],'imported')
  self.assertEqual(self.books.asset(id,'chapter.mp3').read_bytes(),self.audio)
  with self.assertRaises(Problem):self.books.publish(id)
  self.assertEqual(self.books.upload(self.package())['id'],id)
  self.assertEqual(len(self.books.listing()['chapters']),1)
  with self.studio.connect() as c:c.execute("UPDATE audiobook_imports SET status='preparing' WHERE id=?",(id,))
  with self.assertRaises(Problem):self.books.delete(id)
 def test_latest_speech_algorithm_and_immutable_upgrade(self):
  old=self.ready();self.books.publish(old)
  original=self.books.row(old)['prepared']
  old_data=json.loads((Path(original)/'performance.json').read_text())
  self.assertEqual(old_data['motion']['algorithm'],'multi_role_speech_dance_listener_v1')
  self.assertTrue(all(a['diagnostics']['algorithm']=='co_speech_gesture_v2' for a in old_data['motion']['actions']))
  with patch('studio.audiobooks.speech_motion_revision',return_value='next-engine'),patch('studio.audiobook_performance.speech_motion_revision',return_value='next-engine'):
   self.assertFalse(self.books.detail(old)['motion_current'])
   with self.assertRaises(Problem):self.books.publish(old)
   new=self.books.prepare(old)['id'];self.assertNotEqual(old,new)
   deadline=time.monotonic()+10
   while self.books.detail(new)['status']=='preparing' and time.monotonic()<deadline:time.sleep(.02)
   self.assertEqual(self.books.detail(new)['status'],'ready',self.books.detail(new))
   self.assertTrue(self.books.detail(new)['motion_current'])
   self.assertEqual(self.books.row(old)['status'],'published')
   self.assertEqual(self.books.row(old)['prepared'],original)
   self.assertEqual(json.loads((Path(original)/'performance.json').read_text()),old_data)
   self.assertEqual(self.books.asset(new,'chapter.mp3').read_bytes(),self.audio)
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
   _,_,h=req('/api/auth/setup',{'code':'test-long-studio-access-code','username':'test.admin','name':'测试管理员','password':'test-password-123456'},{'X-Studio-Request':'1','Content-Type':'application/json'})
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
   req('/api/audiobooks/delete',{'id':id},browser)
   _,raw,_=req('/api/audiobooks',headers=browser);self.assertEqual(json.loads(raw)['chapters'],[])
   self.assertEqual(self.books.asset(id,'chapter.mp3').read_bytes(),self.audio)
  finally:server.shutdown();server.server_close();thread.join()

 def test_multi_doll_selection_and_per_doll_free_content_playback(self):
  from studio.free_content import FreeContent
  row=self.books.upload(self.package());id=row['id']
  self.assertEqual(row['target_roles'],['woody'])
  updated=self.books.set_roles(id,['woody','buzz','jessie'])
  self.assertEqual(updated['target_roles'],['woody','buzz','jessie'])
  self.books.prepare(id)
  deadline=time.monotonic()+15
  while self.books.detail(id)['status']=='preparing' and time.monotonic()<deadline:time.sleep(.02)
  ready=self.books.detail(id)
  self.assertEqual(ready['status'],'ready',ready)
  self.assertEqual(ready['generated_roles'],['woody','buzz','jessie'])
  self.assertFalse(ready['roles_dirty'])
  self.books.publish(id)
  self.assertEqual(len(self.books.app_listing('TESTSN1','MINI-WOODY')),1)
  self.assertEqual(len(self.books.app_listing('TESTSN1','MINI-BUZZ')),1)
  self.assertEqual(len(self.books.app_listing('TESTSN1','MINI-JESSIE')),1)
  self.assertEqual(self.books.app_listing('TESTSN1','MINI-REX'),[])
  from studio.publication import Publisher
  publisher=Publisher(self.studio);publisher.rpc=lambda q:{'contents':[],'errors':[]}
  release_item=next(r for r in publisher.library()['contents'] if r['content_id']==id)
  self.assertEqual(release_item['target_roles'],['woody','buzz','jessie'])
  free=FreeContent(self.studio,self.app)
  woody_folder,_=free.material({'content_id':id,'title':'测试','content_type':'audiobook','doll_id':'MINI-WOODY','duration_ms':3000})
  buzz_folder,_=free.material({'content_id':id,'title':'测试','content_type':'audiobook','doll_id':'MINI-BUZZ','duration_ms':3000})
  jessie_folder,_=free.material({'content_id':id,'title':'测试','content_type':'audiobook','doll_id':'MINI-JESSIE','duration_ms':3000})
  self.assertNotEqual((woody_folder/'motion.sh').read_bytes(),(buzz_folder/'motion.sh').read_bytes())
  self.assertNotEqual((woody_folder/'motion.sh').read_bytes(),(jessie_folder/'motion.sh').read_bytes())
  self.assertEqual((woody_folder/'audio.mp3').read_bytes(),self.audio)
  self.assertEqual((jessie_folder/'audio.mp3').read_bytes(),self.audio)

 def test_album_management_and_add_album_to_custom_playlist(self):
  from studio.free_content import FreeContent
  id=self.ready()
  album=self.books.save_album('alb_woody_story','胡迪冒险专辑','经典有声故事合集')
  self.assertEqual(album['title'],'胡迪冒险专辑')
  updated=self.books.set_chapter_meta(id,'alb_woody_story',2)
  self.assertEqual(updated['album_id'],'alb_woody_story')
  self.assertEqual(updated['album_title'],'胡迪冒险专辑')
  self.assertEqual(updated['chapter_order'],2)
  self.books.publish(id)
  free=FreeContent(self.studio,self.app)
  listing=free.listing('MINI-WOODY')
  self.assertEqual(len(listing['albums']),1)
  self.assertEqual(listing['albums'][0]['album_id'],'alb_woody_story')
  self.assertEqual(listing['albums'][0]['title'],'胡迪冒险专辑')
  self.assertEqual(listing['albums'][0]['chapter_count'],1)
  # 加入整张专辑到自定义歌单
  headers={'apptoken':'owner'}
  member={'sn':'TESTSN1','doll_id':'MINI-WOODY'}
  added=self.app.change_playlist('owner',headers,{'device':member,'album_id':'alb_woody_story','action':'add'})
  self.assertTrue(added['ok'])
  self.assertEqual(added['content_ids'],[id])
  pl=self.app.playlist('owner',headers,member)
  self.assertEqual([c['content_id'] for c in pl['contents']],[id])
  self.assertEqual(pl['contents'][0]['album_title'],'胡迪冒险专辑')
  # 移除专辑
  self.app.change_playlist('owner',headers,{'device':member,'album_id':'alb_woody_story','action':'remove'})
  self.assertEqual(self.app.playlist('owner',headers,member)['contents'],[])

if __name__=='__main__':unittest.main()
