"""Exercise real uploaded audio/motion generation and account playlist grants offline."""
import hashlib,json,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from urllib.parse import urlencode,urlsplit
import threading
from studio.core import Studio,ROOT,Problem
from studio.app_content import AppContent
from tests.test_app_content import Accounts

class CreationLibraryTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
  self.studio=Studio(self.tmp.name,provider=lambda m:({},{}),tts_provider=lambda *a: (_ for _ in ()).throw(AssertionError('music must not call TTS')))
  self.app=AppContent(self.studio,Accounts())
  self.body={'device':{'sn':'TESTSN1','doll_id':'MINI-BUZZ'},'partner':None,'title':'快乐的小舞步'}
  self.raw=(ROOT.parent/'aliyun_realtime_mock/assets/peer-greetings/v50003/wb_greeting_01/01_woody.mp3').read_bytes()
 def create(self,body=None,key='music-test-111'):
  with patch('studio.app_creation_library.threading.Thread'):return self.app.create_music('owner',{},body or self.body,self.raw,key)
 def ready(self,body=None,key='music-test-111'):
  id=self.create(body,key)['content_id'];self.app.generate_music(id)
  self.assertEqual(self.app.row(id)['status'],'ready',self.app.row(id));return id
 def test_music_real_motion_idempotency_and_private_history(self):
  first=self.create();self.assertEqual(first,self.create())
  with self.assertRaises(Problem):self.create({**self.body,'title':'changed'})
  with self.assertRaises(Problem):self.create({**self.body,'device':{'sn':'NOTMINE','doll_id':'MINI-BUZZ'}},'music-test-222')
  self.app.generate_music(first['content_id']);work=self.app.detail(first['content_id'],'owner')
  self.assertEqual(work['status'],'ready',work);self.assertGreater(work['duration_ms'],500)
  self.assertEqual(work['creation_kind'],'music_dance');self.assertEqual(work['title'],self.body['title'])
  self.assertEqual(len(self.app.listing('owner','TESTSN1',doll_id='MINI-BUZZ',creation_kind='music_dance')['contents']),1)
  self.assertEqual(self.app.listing('owner','TESTSN1',doll_id='MINI-WOODY',creation_kind='music_dance')['contents'],[])
  self.assertEqual(self.app.listing('owner',creation_kind='blessing')['contents'],[])
  self.assertEqual(self.app.listing('other')['contents'],[])
  self.assertFalse(list(self.studio.data_dir.glob('publication-jobs/*')))
  with patch.object(self.app.custom,'upload',return_value={'duration_ms':300001}):
   with self.assertRaises(Problem):self.create(key='too-long-test')
 def test_playlist_references_fresh_grants_integrity_expiry_and_ownership(self):
  id=self.ready();body={'device':self.body['device'],'content_id':id,'action':'add'}
  self.app.change_playlist('owner',{},body);self.app.change_playlist('owner',{},body)
  self.assertEqual([r['content_id'] for r in self.app.playlist('owner',{},self.body['device'])['contents']],[id])
  self.assertEqual(self.app.playlist('other',{},self.body['device'])['contents'],[])
  with self.assertRaises(Problem):self.app.change_playlist('other',{},body)
  with self.assertRaises(Problem):self.app.change_playlist('owner',{},dict(body,device={'sn':'TESTSN2','doll_id':'MINI-WOODY'}))
  payload={'device':self.body['device'],'partner':None}
  a=self.app.creation_playback('owner',{},id,payload);b=self.app.creation_playback('owner',{},id,payload)
  self.assertNotEqual(a['participants'][0]['audio_url'],b['participants'][0]['audio_url'])
  token=a['participants'][0]['audio_url'].split('/')[-2]
  path,kind=self.app.creation_asset(token,'motion.sh');self.assertEqual(kind,'application/octet-stream')
  from studio.content_tracks import frames,milliseconds
  self.assertEqual(milliseconds(frames(path.read_bytes())),a['participants'][0]['duration_ms'])
  original=path.read_bytes();path.write_bytes(original+b'broken')
  with self.assertRaises(Problem):self.app.creation_asset(token,'motion.sh')
  path.write_bytes(original)
  with self.app.private.connect() as c:c.execute('UPDATE creation_media_grants SET expires=?',(time.time()-1,))
  with self.assertRaises(Problem) as e:self.app.creation_asset(token,'audio.mp3')
  self.assertEqual(e.exception.status,410)
  self.app.change_playlist('owner',{},dict(body,action='remove'));self.assertEqual(self.app.playlist('owner',{},self.body['device'])['contents'],[])
 def test_dual_music_prepares_distinct_role_motion(self):
  body={**self.body,'partner':{'sn':'TESTSN2','doll_id':'MINI-WOODY'}};id=self.ready(body)
  playback=self.app.creation_playback('owner',{},id,{k:body[k] for k in ('device','partner')})
  self.assertEqual([m['doll_id'] for m in playback['participants']],['MINI-BUZZ','MINI-WOODY'])
  self.assertNotEqual(playback['participants'][0]['action_url'],playback['participants'][1]['action_url'])
  from studio.creation_audio import decode
  main_tok=playback['participants'][0]['audio_url'].split('/')[-2]
  partner_tok=playback['participants'][1]['audio_url'].split('/')[-2]
  main_audio,_=self.app.creation_asset(main_tok,'audio.mp3')
  partner_audio,_=self.app.creation_asset(partner_tok,'audio.mp3')
  self.assertTrue(any(b!=0 for b in decode(main_audio)))
  self.assertFalse(any(b!=0 for b in decode(partner_audio)))
  detail=self.app.detail(id,'owner')
  self.assertIn(detail['style_id'],('dual_dance','dual_hiphop_battle','dual_lyrical_sway','dual_kids_playful','dual_rock_anthem'))
  for idx,alg in enumerate(('dual_dance','dual_hiphop_battle','dual_lyrical_sway','dual_kids_playful','dual_rock_anthem')):
   sid=self.ready({**body,'style':alg},key=f'dual-style-{idx}')
   sd=self.app.detail(sid,'owner')
   self.assertEqual(sd['style_id'],alg)
   self.assertGreater(sd['duration_ms'],500)
  with self.assertRaises(Problem):self.app.creation_playback('owner',{},id,{'device':body['device'],'partner':None})
 def test_http_binary_upload_playlist_and_audio_ranges(self):
  from server import Server
  server=Server(('127.0.0.1',0),self.studio,'long-test-access-code');server.app_content=self.app
  worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start();base='http://127.0.0.1:'+str(server.server_port)
  def call(path,data=None,headers=None):
   with urlopen(Request(base+path,data=data,headers=headers or {}),timeout=15) as r:return r.status,r.read()
  query=urlencode({'device_sn':'TESTSN1','doll_id':'MINI-BUZZ','title':self.body['title']})
  headers={'apptoken':'owner','Content-Type':'application/octet-stream','Idempotency-Key':'http-music-test'}
  try:
   with self.assertRaises(HTTPError) as e:call('/api/v1/user-creations/music?'+query,self.raw)
   self.assertEqual(e.exception.code,401)
   with patch.object(self.app,'generate_music'):
    status,raw=call('/api/v1/user-creations/music?'+query,self.raw,headers)
   self.assertEqual(status,202);id=json.loads(raw)['content_id'];self.app.generate_music(id)
   account={'apptoken':'owner','Content-Type':'application/json'}
   call('/api/v1/user-creations/playlist',json.dumps({'device':self.body['device'],'content_id':id}).encode(),account)
   _,raw=call('/api/v1/user-creations/playlist?'+query,headers=account);self.assertEqual(len(json.loads(raw)['contents']),1)
   _,raw=call(f'/api/v1/user-creations/{id}/playback',json.dumps({'device':self.body['device']}).encode(),account)
   path=urlsplit(json.loads(raw)['participants'][0]['audio_url']).path.removeprefix('/toy-studio')
   status,raw=call(path,headers={'Range':'bytes=0-127'});self.assertEqual(status,206);self.assertEqual(len(raw),128)
   _,raw=call('/api/v1/user-creations/music/styles?doll_id=MINI-BUZZ&mode=single',headers=account)
   styles=json.loads(raw)['styles'];self.assertEqual(styles[0]['id'],'auto');self.assertTrue(styles[0]['is_default']);self.assertTrue(any(s['id']=='human_choreo_rhythm' and s['label']=='流行欢快' for s in styles));self.assertTrue(any(s['id']=='lyrical_sway' and s['label']=='抒情慢歌' for s in styles))
   self.assertTrue(all(s['description']=='' and '（' not in s['label'] and '(' not in s['label'] for s in styles))
   _,raw=call('/api/v1/user-creations/music/styles?doll_id=MINI-BUZZ&mode=dual',headers=account)
   self.assertEqual([s['id'] for s in json.loads(raw)['styles']],['auto','dual_dance','dual_hiphop_battle','dual_lyrical_sway','dual_kids_playful','dual_rock_anthem'])
   from studio.motion_library import recommend_music_style
   self.assertEqual(recommend_music_style(None,120000,'woody','solo',{'silence':False,'confidence':0.6,'tempo_prominence':0.6,'percussiveness':0.6,'bpm':96.7,'active':[1.0]*100,'energy':[0.6]*100}),'dynamic_tempo_rhythm')
   self.assertEqual(recommend_music_style(None,120000,'woody','solo',{'silence':False,'confidence':0.6,'tempo_prominence':0.5,'percussiveness':0.5,'bpm':110.0,'active':[0.0]*50+[1.0]*50,'energy':[0.1]*30+[0.8]*30+[0.4]*40}),'buzz_arrangement_d3')
   self.assertEqual(recommend_music_style(None,120000,'woody','solo',{'silence':False,'confidence':0.35,'tempo_prominence':0.4,'percussiveness':0.5,'bpm':90.0,'active':[0.4]*100,'energy':[0.4]*100}),'human_choreo_rhythm')
   self.assertEqual(recommend_music_style(None,120000,'woody','solo',{'silence':False,'confidence':0.536,'tempo_prominence':0.121,'percussiveness':0.2,'bpm':176.47,'active':[0.96]*100,'energy':[0.5]*100}),'lyrical_sway')
   self.assertEqual(recommend_music_style(None,120000,'woody','pair',{'silence':False,'confidence':0.8,'tempo_prominence':0.7,'percussiveness':0.7,'bpm':120.0,'active':[1.0]*100,'energy':[0.8]*100}),'dual_dance')
   self.assertEqual(recommend_music_style(None,120000,'woody','pair',{'silence':False,'confidence':0.536,'tempo_prominence':0.121,'percussiveness':0.2,'bpm':176.47,'active':[0.96]*100,'energy':[0.5]*100}),'dual_lyrical_sway')
   styled_query=urlencode({'device_sn':'TESTSN1','doll_id':'MINI-BUZZ','title':'风格测试','style':'human_choreo_rhythm'})
   with patch.object(self.app,'generate_music'):
    status,raw=call('/api/v1/user-creations/music?'+styled_query,self.raw,{**headers,'Idempotency-Key':'http-music-styled'})
   self.assertEqual(status,202);styled_id=json.loads(raw)['content_id']
   self.assertEqual(self.app.custom.get(self.app.row(styled_id)['work_id'])['data']['motion_style']['algorithm'],'human_choreo_rhythm')
   _,raw=call(f'/api/v1/user-creations/{id}/delete',b'{}',account);self.assertTrue(json.loads(raw)['ok'])
   _,raw=call('/api/v1/user-creations/playlist?'+query,headers=account);self.assertEqual(len(json.loads(raw)['contents']),0)
   with self.assertRaises(HTTPError) as e:call(f'/api/v1/user-creations/{id}',headers=account)
   self.assertEqual(e.exception.code,404)
  finally:server.shutdown();server.server_close();worker.join()
