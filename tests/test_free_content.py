import hashlib,json,shutil,threading,time,unittest
from pathlib import Path
from unittest.mock import patch
from urllib.request import Request,urlopen
from urllib.error import HTTPError
import tests.test_audiobooks as book_fixture
from studio.free_content import FreeContent
from studio.core import ROOT,Problem
from studio.content_tracks import frames,milliseconds

class FreeContentTests(unittest.TestCase):
 def setUp(self):
  self.fixture=book_fixture.ChapterTests();self.fixture.setUp();self.addCleanup(self.fixture.doCleanups)
  for name in ('root','audio','data','studio','app','books'):setattr(self,name,getattr(self.fixture,name))
  self.free=FreeContent(self.studio,self.app);self.peer=self.root/'peer';self.library=ROOT.parent/'aliyun_realtime_mock/assets/action-library';shutil.copytree(self.library,self.peer/'assets/action-library');self.free.peer=self.peer
 def published_book(self):
  id=self.fixture.ready();self.books.publish(id);return id
 def publish_role(self):
  from realtime_mock.authored_actions import match
  root=self.peer/'assets/peer-greetings';folder=root/'v50010/wb_greeting_01';folder.mkdir(parents=True)
  (folder/'01_woody.mp3').write_bytes(self.audio)
  raw,_=match('MINI-WOODY',3000,root=self.library,seed='free-content-test');(folder/'01_woody.bin').write_bytes(raw)
  line={'index':1,'speaker_id':'woody','text':'来吧伙计！','file':'wb_greeting_01/01_woody.mp3','bytes':len(self.audio),'sha256':hashlib.sha256(self.audio).hexdigest(),'duration_ms':13000,'audio_duration_ms':3000,'playback_type':'generated_url','action':{'file':'wb_greeting_01/01_woody.bin','bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest()}}
  manifest={'schema_version':1,'pack_id':'woody_buzz_peer_greetings','kind':'custom_content','version':50010,'studio':{'source':'custom-test','content_id':'cp-'+'a'*32},'scripts':[{'id':'wb_greeting_01','title':'胡迪的真诚祝福','purpose':'content','performance_mode':'solo','main_role':'woody','roles':['woody'],'lines':[line]}]}
  (root/'v50010/manifest.json').write_text(json.dumps(manifest));(root/'latest.json').write_text(json.dumps({'entries':{'custom/solo/woody/solo':{'version':50010,'script_id':1}}}))
  return 'rc_50010_1'
 def test_role_filter_real_published_sources_and_continuous_motion(self):
  id=self.published_book();role=self.publish_role()
  rows=self.free.catalog('HD-O-WJZDY5');self.assertEqual({r['content_id'] for r in rows},{id,role})
  self.assertEqual(self.free.catalog('MINI-BUZZ'),[]);self.assertEqual(self.free.catalog('UNKNOWN'),[])
  body={'device':{'sn':'TESTSN1','doll_id':'MINI-WOODY'}}
  for item in rows:
   result=self.free.playback('owner',{},item['content_id'],body);self.assertEqual(result['tool']['name'],'action_play');self.assertLess(len(result['audio_url'].encode()),256)
   token=result['audio_url'].split('/')[-2];file,_=self.free.asset(token,'motion.sh');raw=file.read_bytes();self.assertEqual(milliseconds(frames(raw)),3000);self.assertTrue(all(f[57:59]==b'\xfc\xfc' for f in frames(raw)))
   audio,_=self.free.asset(token,'audio.mp3')
   if item['content_id']==id:self.assertEqual(audio.read_bytes(),self.audio)
  with self.assertRaises(Problem):self.free.playback('owner',{},id,{'device':{'sn':'TESTSN1','doll_id':'MINI-BUZZ'}})
  with self.assertRaises(Problem):self.free.playback('owner',{},id,{'device':{'sn':'NOTMINE','doll_id':'MINI-WOODY'}})
  self.books.publish(id,False)
  with self.assertRaises(Problem):self.free.playback('owner',{},id,body)
 def test_free_http_account_link_expiry_and_streaming(self):
  id=self.published_book();self.publish_role()
  from server import Server
  server=Server(('127.0.0.1',0),self.studio,'long-test-access-code');server.app_content=self.app;server.free_content=self.free
  worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start();base='http://127.0.0.1:'+str(server.server_port);self.free.public_base=base
  def call(path,data=None,headers=None):
   with urlopen(Request(base+path,data=json.dumps(data).encode() if data is not None else None,headers=headers or {}),timeout=15) as r:return r.status,r.read()
  account={'apptoken':'owner','Content-Type':'application/json'}
  try:
   with self.assertRaises(HTTPError) as e:call('/api/v1/free-contents?doll_id=MINI-WOODY')
   self.assertEqual(e.exception.code,401)
   _,raw=call('/api/v1/free-contents?doll_id=MINI-WOODY',headers=account);self.assertEqual(len(json.loads(raw)['contents']),2)
   status,raw=call('/api/v1/free-contents/'+id+'/playback',{'device':{'sn':'TESTSN1','doll_id':'MINI-WOODY'}},account);self.assertEqual(status,201);result=json.loads(raw)
   path=result['audio_url'].removeprefix(base);status,raw=call(path,headers={'Range':'bytes=0-127'});self.assertEqual(status,206);self.assertEqual(raw,self.audio[:128])
   _,raw=call(result['action_url'].removeprefix(base));self.assertEqual(milliseconds(frames(raw)),3000)
   with self.studio.connect() as c:c.execute('UPDATE free_playbacks SET expires=?',(time.time()-1,))
   with self.assertRaises(HTTPError) as e:call(path)
   self.assertEqual(e.exception.code,410)
  finally:server.shutdown();server.server_close();worker.join()

 def test_material_cache_is_scoped_to_script(self):
  self.publish_role();root=self.peer/'assets/peer-greetings/v50010';manifest=json.loads((root/'manifest.json').read_text())
  import copy
  second=copy.deepcopy(manifest['scripts'][0]);second['id']='wb_greeting_02';second['title']='第二份内容'
  for line in second['lines']:
   line['file']=line['file'].replace('wb_greeting_01/','wb_greeting_02/');line['action']['file']=line['action']['file'].replace('wb_greeting_01/','wb_greeting_02/')
  manifest['scripts'].append(second);(root/'manifest.json').write_text(json.dumps(manifest));shutil.copytree(root/'wb_greeting_01',root/'wb_greeting_02')
  first=self.free.catalog('MINI-WOODY')[0];a,_=self.free.material(first)
  b,_=self.free.material({**first,'content_id':'rc_50010_2','script_id':2})
  self.assertNotEqual(a,b)

 def test_multiline_role_content_with_exact_duration_motion_aligns_across_280ms_gaps(self):
  from studio.woody_speech_motion import generate_woody_speech_action
  root=self.peer/'assets/peer-greetings';folder=root/'v50011/wb_greeting_01';folder.mkdir(parents=True)
  lines=[]
  raw_bin,_=generate_woody_speech_action(None,3000,emotion='neutral',seed_material='multiline')
  for idx in range(1,5):
   mp3_rel=f'wb_greeting_01/{idx:02d}_woody.mp3';bin_rel=f'wb_greeting_01/{idx:02d}_woody.bin'
   (root/'v50011'/mp3_rel).write_bytes(self.audio);(root/'v50011'/bin_rel).write_bytes(raw_bin)
   lines.append({'index':idx,'speaker_id':'woody','text':f'第{idx}句测试台词','file':mp3_rel,'bytes':len(self.audio),'sha256':hashlib.sha256(self.audio).hexdigest(),'duration_ms':13000,'audio_duration_ms':3000,'playback_type':'generated_url','action':{'file':bin_rel,'bytes':len(raw_bin),'sha256':hashlib.sha256(raw_bin).hexdigest()}})
  manifest={'schema_version':1,'pack_id':'woody_buzz_peer_greetings','kind':'custom_content','version':50011,'gap_ms':280,'studio':{'source':'custom-test-multi','content_id':'cp-'+'b'*32},'scripts':[{'id':'wb_greeting_01','title':'胡迪多句测试','purpose':'content','performance_mode':'solo','main_role':'woody','roles':['woody'],'lines':lines}]}
  (root/'v50011/manifest.json').write_text(json.dumps(manifest));(root/'latest.json').write_text(json.dumps({'entries':{'custom/solo/woody/solo':{'version':50011,'script_id':1}}}))
  item=next(r for r in self.free.catalog('MINI-WOODY') if r['content_id']=='rc_50011_1')
  folder_out,meta=self.free.material(item)
  self.assertGreater(meta['duration_ms'],12000)
  self.assertEqual(milliseconds(frames((folder_out/'motion.sh').read_bytes())),meta['duration_ms'])
