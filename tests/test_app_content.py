import json,tempfile,time,unittest,uuid,threading
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from unittest.mock import patch
from studio.core import Studio,Problem
from studio.app_content import AppContent,MODEL,TTS

class Accounts:
 def verify(self,headers):
  if not headers.get('apptoken'):raise Problem('login required',401)
  return headers['apptoken']
 def owns(self,headers,sns):
  if not set(sns)<={'TESTSN1','TESTSN2'}:raise Problem('not owned',403)
class PrivateContentTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.app=Studio(self.tmp.name,provider=lambda m:({},{}));self.manager=AppContent(self.app,Accounts())
  self.body={'device':{'sn':'TESTSN1','doll_id':'MINI-BUZZ'},'partner':{'sn':'TESTSN2','doll_id':'MINI-WOODY'},'creation_request':'今天是老林43岁生日，先夸他再送祝福。'}
 def tearDown(self):self.tmp.cleanup()
 def create(self,body=None,key='test-key-111'):
  with patch('studio.app_content.threading.Thread'):
   return self.manager.create('owner',{},body or self.body,key)
 def ready(self,id):self.manager.update(id,'ready')
 def activate(self,id,key='activate-key-1'):
  self.ready(id)
  with patch.object(self.manager,'version',return_value=60000),patch.object(self.manager,'prepare_tracks'):return self.manager.activate('owner',{},id,{k:v for k,v in self.body.items() if k!='creation_request'},key)
 def test_create_isolation_fixed_models_and_idempotency(self):
  a=self.create();b=self.create();self.assertEqual(a,b)
  self.assertEqual(len(self.manager.listing('owner')['contents']),1)
  self.assertFalse(self.manager.listing('other')['contents']);self.assertEqual(self.manager.private.data_dir,self.app.data_dir/'app-private')
  with self.assertRaises(Problem):self.manager.detail(a['content_id'],'other')
  with self.assertRaises(Problem):self.create({**self.body,'model':'other'})
  with self.assertRaises(Problem):self.create({**self.body,'creation_request':'changed'})
  self.assertEqual(MODEL,'qwen3.8-max');self.assertEqual(TTS,'qwen-audio-3.1-tts-flash')
  self.assertFalse(self.app.data_dir.joinpath('publication-jobs').exists())
 def test_activation_scopes_retry_expiry_and_terminal_events(self):
  id=self.create()['content_id'];act=self.activate(id);same=self.activate(id);self.assertEqual(act,same)
  stage=act['staging_commands'];self.assertEqual(len(stage),2)
  auth={'X-Device-SN':'TESTSN1','Authorization':'Bearer '+stage[0]['arguments']['credential'],'X-Playback-Ticket':stage[0]['arguments']['ticket']}
  a,m=self.manager.authorize_device(act['activation_id'],auth);self.assertEqual(m['sn'],'TESTSN1')
  with self.assertRaises(Problem):self.manager.authorize_device(act['activation_id'],{**auth,'X-Playback-Ticket':stage[1]['arguments']['ticket']})
  with self.assertRaises(Problem):self.manager.event(act['activation_id'],auth,{'sn':'TESTSN2','sequence':1,'state':'completed'})
  self.manager.event(act['activation_id'],auth,{'sn':'TESTSN1','sequence':1,'state':'completed'})
  self.assertNotEqual(self.manager.state(act['activation_id'],'owner')['status'],'completed')
  self.manager.event(act['activation_id'],auth,{'sn':'TESTSN1','sequence':2,'state':'playing'})
  self.assertEqual(self.manager.state(act['activation_id'],'owner')['participants'][0]['state'],'completed')
  auth2={'X-Device-SN':'TESTSN2','Authorization':'Bearer '+stage[1]['arguments']['credential'],'X-Playback-Ticket':stage[1]['arguments']['ticket']}
  self.manager.event(act['activation_id'],auth2,{'sn':'TESTSN2','sequence':1,'state':'completed'})
  self.assertEqual(self.manager.state(act['activation_id'],'owner')['status'],'completed')
  fresh=self.activate(id,'activate-key-2');self.manager.cancel(fresh['activation_id'],'owner')
  with self.assertRaises(Problem):self.manager.authorize_device(fresh['activation_id'],auth)
 def test_offline_expiry_and_no_shared_publication(self):
  id=self.create()['content_id'];act=self.activate(id)
  with self.manager.private.connect() as c:c.execute('UPDATE app_activations SET created=? WHERE id=?',(time.time()-61,act['activation_id']))
  self.assertEqual(self.manager.state(act['activation_id'],'owner')['status'],'expired')
  with self.assertRaises(Problem):self.manager.custom.publisher.rpc({'operation':'publish','job_id':'x'})
 def test_pair_mismatch_ownership_and_creation_budget(self):
  with self.assertRaises(Problem):self.create({**self.body,'partner':{'sn':'TESTSN1','doll_id':'MINI-WOODY'}})
  with self.assertRaises(Problem):self.create({**self.body,'device':{'sn':'NOTMINE','doll_id':'MINI-BUZZ'}})
  self.create();self.create(key='test-key-222')
  with self.assertRaises(Problem):self.create(key='test-key-333')

 def test_http_account_auth_and_private_namespace(self):
  from server import Server
  server=Server(('127.0.0.1',0),self.app,'test-long-studio-access-code');server.app_content=self.manager
  thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start();base='http://127.0.0.1:'+str(server.server_address[1])
  def request(path,body=None,owner='owner'):
   headers={'Content-Type':'application/json','Idempotency-Key':'http-test-key'}
   if owner:headers['apptoken']=owner
   with urlopen(Request(base+path,data=json.dumps(body).encode() if body is not None else None,headers=headers),timeout=5) as r:return r.status,json.load(r)
  try:
   with self.assertRaises(HTTPError) as e:request('/api/v1/user-creations',owner=None)
   self.assertEqual(e.exception.code,401)
   with patch.object(self.manager,'generate'):
    status,a=request('/api/v1/user-creations',self.body);status2,b=request('/api/v1/user-creations',self.body)
   self.assertEqual(status,202);self.assertEqual(a,b)
   _,detail=request('/api/v1/user-creations/'+a['content_id']);self.assertEqual(detail['device']['sn'],'TESTSN1')
   with self.assertRaises(HTTPError) as e:request('/api/v1/user-creations/'+a['content_id'],owner='other-owner')
   self.assertEqual(e.exception.code,404)
   with self.assertRaises(HTTPError) as e:request('/api/v1/user-creations?limit=bad')
   self.assertEqual(e.exception.code,400)
  finally:server.shutdown();server.server_close();thread.join()
