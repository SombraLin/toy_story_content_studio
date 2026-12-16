import copy,http.cookiejar,json,tempfile,threading,unittest,urllib.error,urllib.request,uuid
from pathlib import Path
from unittest.mock import patch
from studio.core import Studio,Problem,qwen
from server import Server

SOURCE='buzz-action-01'
def content(partner='woody'):
 return {'title':'总部没有回话','premise':'伙伴作出回应，巴斯坚持守护伙伴并自然收场。','lines':[
  {'speaker_id':partner,'emotion':'neutral','text':'这里是房间，巴斯，也许通讯暂时受到了影响。'},
  {'speaker_id':'buzz','emotion':'serious','text':'通讯中断不代表任务取消，我仍然会守护这里的伙伴。'},
  {'speaker_id':partner,'emotion':'neutral','text':'那就一起留意周围的情况，等候新的消息吧。'},
  {'speaker_id':'buzz','emotion':'serious','text':'任务确认，我会守护伙伴，继续等待总部的消息。'}]}
class CoreTest(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.calls=[]
  def provider(messages):self.calls.append(messages);return content(),{'model':'mock-qwen'}
  self.app=Studio(self.tmp.name,provider)
 def tearDown(self):self.tmp.cleanup()
 def test_no_generation_on_reads_saves_and_catalog(self):
  self.assertEqual(len(self.app.catalog),78);self.assertEqual(len(self.app.roles),6)
  self.app.card(SOURCE);draft=self.app.draft(SOURCE,'woody');self.app.save_draft(SOURCE,'woody',draft,0);self.app.history(SOURCE,'woody')
  self.assertEqual(self.calls,[])
 def test_manual_generation_idempotent_and_provenance(self):
  key=str(uuid.uuid4());result=self.app.generate(SOURCE,'woody',0,0,key)
  self.assertEqual(result['draft']['revision'],1);self.assertEqual(len(self.calls),1)
  duplicate=self.app.generate(SOURCE,'woody',0,0,key);self.assertTrue(duplicate['duplicate']);self.assertEqual(len(self.calls),1)
  h=self.app.history(SOURCE,'woody');self.assertEqual(h['jobs'][0]['status'],'completed');self.assertEqual(h['revisions'][0]['origin'],'qwen')
  context=json.loads(self.calls[0][1]['content']);self.assertEqual(context['已经完整播放的原声'],self.app.card(SOURCE)['transcript'])
 def test_source_lock_and_missing_transcript(self):
  old=self.app.card(SOURCE);data={k:old[k] for k in ['title','transcript','mainline','notes']};data['transcript']='修改原厂台词'
  with self.assertRaises(Problem):self.app.save_card(SOURCE,data,0)
  with self.assertRaises(Problem):self.app.generate('jessie-action-01','buzz',0,0,str(uuid.uuid4()))
  self.assertFalse(self.calls)
 def test_revision_and_pair_isolation(self):
  draft=self.app.draft(SOURCE,'woody');self.app.save_draft(SOURCE,'woody',draft,0)
  with self.assertRaises(Problem) as ctx:self.app.save_draft(SOURCE,'woody',draft,0)
  self.assertEqual(ctx.exception.status,409);self.assertEqual(self.app.draft(SOURCE,'rex')['revision'],0)
  with self.assertRaises(Problem):self.app.pair(SOURCE,'buzz')
 def test_invalid_model_output_does_not_overwrite(self):
  self.app.provider=lambda m:({**content(),'lines':content()['lines'][:3]}, {})
  with self.assertRaises(Problem):self.app.generate(SOURCE,'woody',0,0,str(uuid.uuid4()))
  self.assertEqual(self.app.draft(SOURCE,'woody')['revision'],0)
  self.assertEqual(self.app.history(SOURCE,'woody')['jobs'][0]['status'],'failed')
 def test_all_five_partners_and_canonical_prompt(self):
  for partner in ['woody','jessie','rex','alien','lotso']:
   self.app.provider=lambda m,p=partner:(content(p),{'model':'mock'})
   self.app.generate(SOURCE,partner,0,0,str(uuid.uuid4()))
  self.assertIn('不能写成治愈陪伴角色',self.app.system_prompt)
  self.assertIn('控制欲',self.app.role_map['lotso']['profile'])
 def test_late_result_preserved_without_overwriting(self):
  entered=threading.Event();release=threading.Event();results=[]
  def provider(m):entered.set();release.wait(5);return content(),{}
  self.app.provider=provider
  t=threading.Thread(target=lambda:results.append(self.app.generate(SOURCE,'woody',0,0,str(uuid.uuid4()))));t.start();self.assertTrue(entered.wait(3))
  draft=self.app.draft(SOURCE,'woody');draft['title']='用户的新稿';self.app.save_draft(SOURCE,'woody',draft,0)
  release.set();t.join(5);self.assertTrue(results[0]['detached']);self.assertEqual(self.app.draft(SOURCE,'woody')['title'],'用户的新稿')
  self.assertEqual(self.app.history(SOURCE,'woody')['jobs'][0]['result']['title'],'总部没有回话')
 def test_provider_request_and_bad_json(self):
  class Response:
   def __enter__(self):return self
   def __exit__(self,*a):pass
   def read(self,n):return json.dumps({'choices':[{'finish_reason':'stop','message':{'content':json.dumps(content(),ensure_ascii=False)}}],'usage':{'total_tokens':50}}).encode()
  requests=[]
  def fake(req,timeout):requests.append(req);return Response()
  with patch('studio.core.provider_config',return_value={'api_key':'test-key','base_url':'https://example.invalid/v1','model':'qwen-plus'}),patch('urllib.request.urlopen',side_effect=fake):
   result,metadata=qwen([{'role':'user','content':'test'}])
  self.assertEqual(metadata['model'],'qwen-plus');self.assertEqual(requests[0].full_url,'https://example.invalid/v1/chat/completions')
  self.assertEqual(json.loads(requests[0].data)['model'],'qwen-plus');self.assertEqual(len(result['lines']),4)

class HTTPTest(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.calls=[]
  def provider(m):self.calls.append(m);return content(),{}
  self.studio=Studio(self.tmp.name,provider);self.server=Server(('127.0.0.1',0),self.studio,'test-access-code-123456')
  self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
  self.base='http://127.0.0.1:'+str(self.server.server_address[1]);self.client=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
 def tearDown(self):self.server.shutdown();self.server.server_close();self.thread.join();self.tmp.cleanup()
 def request(self,path,data=None,headers=None):
  h={'Content-Type':'application/json','X-Studio-Request':'1',**(headers or {})};req=urllib.request.Request(self.base+path,data=json.dumps(data).encode() if data is not None else None,headers=h)
  return self.client.open(req,timeout=5)
 def login(self):self.request('/api/auth/setup',{'code':'test-access-code-123456','username':'test.admin','name':'测试管理员','password':'test-password-123456'}).close()
 def test_auth_csrf_and_read_only_endpoints(self):
  with self.assertRaises(urllib.error.HTTPError) as e:self.request('/api/catalog')
  self.assertEqual(e.exception.code,401);self.login()
  from studio.dolls import SUPPORTED_ROLES
  with self.request('/api/catalog') as r:self.assertCountEqual([role['id'] for role in json.load(r)['roles']],SUPPORTED_ROLES)
  with self.request('/api/health') as r:self.assertFalse(json.load(r)['automatic_generation'])
  with self.assertRaises(urllib.error.HTTPError) as e:self.request('/api/draft',{},headers={'Origin':'http://attacker.invalid'})
  self.assertEqual(e.exception.code,403);self.assertFalse(self.calls)
 def test_batch_import_upload_budget_auth_errors_and_no_generation(self):
  with self.assertRaises(urllib.error.HTTPError) as e:self.request('/api/batches')
  self.assertEqual(e.exception.code,401);self.login()
  item={'source':'buzz-action-01','partner':'woody',**content(),'instructions':'背景'*2000}
  entries=[{**item,'variant_id':str(i)} for i in range(20)]
  payload={'request_id':str(uuid.uuid4()),'files':[{'name':'large.json','data':{'schema_version':1,'entries':entries}}]}
  self.assertGreater(len(json.dumps(payload).encode()),65536)
  with self.request('/api/batches/import',payload) as r:result=json.load(r)
  self.assertEqual(len(result['entries']),20);self.assertEqual(result['status'],'parsed')
  self.assertEqual(self.studio.draft('buzz-action-01','woody')['revision'],0)
  with self.request('/api/batches') as r:self.assertEqual(len(json.load(r)['batches']),1)
  with self.assertRaises(urllib.error.HTTPError) as e:self.request('/api/batches/import',payload,headers={'Origin':'http://attacker.invalid'})
  self.assertEqual(e.exception.code,403)
  bad={**payload,'request_id':str(uuid.uuid4()),'files':[{'name':'invalid.json','data':{'schema_version':1,'entries':[{'source':'bad'}]}}]}
  with self.assertRaises(urllib.error.HTTPError) as e:self.request('/api/batches/import',bad)
  self.assertTrue(json.load(e.exception)['errors']);self.assertFalse(self.calls)
 def test_release_center_requires_login_and_explicit_validated_state(self):
  with self.assertRaises(urllib.error.HTTPError) as e:self.request('/api/releases')
  self.assertEqual(e.exception.code,401);self.login()
  with patch.object(self.server.publisher,'rpc',return_value={'contents':[],'errors':[]}) as rpc:
   with self.request('/api/releases') as r:
    data=json.load(r);self.assertEqual(data['contents'],[]);self.assertEqual(data['drafts'],[])
   self.assertEqual(rpc.call_args.args[0],{'operation':'library'})
  with patch.object(self.server.publisher,'rpc',return_value={'enabled':True}) as rpc:
   with self.request('/api/releases/state',{'version':50004,'script_id':1,'enabled':True}) as r:self.assertTrue(json.load(r)['enabled'])
   self.assertEqual(rpc.call_args.args[0],{'operation':'set_enabled','version':50004,'script_id':1,'enabled':True})
  for path in ['/published-media/../../etc/passwd','/published-media/v50004/manifest.json']:
   with self.assertRaises(urllib.error.HTTPError) as e:self.request(path)
   self.assertEqual(e.exception.code,404)
  self.assertFalse(self.calls)
 def test_republish_requires_login_csrf_and_explicit_operation(self):
  payload={'version':50133,'script_id':1}
  with self.assertRaises(urllib.error.HTTPError) as e:self.request('/api/releases/republish',payload)
  self.assertEqual(e.exception.code,401);self.login()
  with patch.object(self.server.publisher,'rpc',return_value={'enabled':True,'republished':True}) as rpc:
   with self.assertRaises(urllib.error.HTTPError) as e:self.request('/api/releases/republish',payload,headers={'Origin':'http://attacker.invalid'})
   self.assertEqual(e.exception.code,403);rpc.assert_not_called()
   with self.request('/api/releases/republish',payload) as r:self.assertTrue(json.load(r)['republished'])
   self.assertEqual(rpc.call_args.args[0],{'operation':'republish',**payload})
   self.server.publisher.lock.acquire()
   try:
    with self.assertRaises(urllib.error.HTTPError) as e:self.request('/api/releases/republish',payload)
    self.assertEqual(e.exception.code,409)
   finally:self.server.publisher.lock.release()
  self.assertFalse(self.calls)
 def test_audio_range_and_http_generate_click(self):
  self.login()
  with self.request('/media/'+SOURCE,headers={'Range':'bytes=0-58'}) as r:self.assertEqual(r.status,206);self.assertEqual(len(r.read()),59)
  data={'source':SOURCE,'partner':'woody','revision':0,'card_revision':0,'request_id':str(uuid.uuid4())}
  with self.request('/api/generate',data) as r:self.assertEqual(json.load(r)['draft']['revision'],1)
  with self.request('/api/generate',data) as r:self.assertTrue(json.load(r)['duplicate'])
  self.assertEqual(len(self.calls),1)
 def test_http_tts_preview_and_range(self):
  self.login();draft=self.studio.draft(SOURCE,'woody')
  for row in draft['lines']:row['text']='通讯没有恢复，我们也会继续守护眼前的伙伴。'
  self.studio.save_draft(SOURCE,'woody',draft,0)
  from studio.core import ROOT
  self.studio.tts_provider=lambda *a:((ROOT/'assets/native/buzz-action-01/original.mp3').read_bytes(),{'mock':True})
  request={'source':SOURCE,'partner':'woody','revision':1,'model':'cosyvoice-v3.5-plus','rate':1.,'index':1,'request_id':str(uuid.uuid4())}
  with self.request('/api/tts',request) as r:result=json.load(r)
  with self.request('/'+result['url'],headers={'Range':'bytes=0-58'}) as r:self.assertEqual(r.status,206);self.assertEqual(len(r.read()),59)
  with self.request('/api/tts?source='+SOURCE+'&partner=woody&model=cosyvoice-v3.5-plus&rate=1') as r:self.assertEqual(json.load(r)['lines'][0]['fingerprint'],result['fingerprint'])
 def test_no_secret_or_database_paths(self):
  self.login()
  for p in ['/.access-code','/data/studio.sqlite3','/studio/core.py','/media/../../server.py']:
   with self.assertRaises(urllib.error.HTTPError) as e:self.request(p)
   self.assertEqual(e.exception.code,404)
if __name__=='__main__':unittest.main()
