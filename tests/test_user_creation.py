import json,tempfile,unittest,threading
from unittest.mock import patch
from studio.core import Studio,Problem
from studio.custom import Custom
from studio.publication import Publisher
from studio.user_creation import UserCreation
from server import Server
import urllib.request,urllib.error,http.cookiejar

class UserCreationTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.calls=[]
  def provider(messages):
   self.calls.append(messages)
   return {'lines':[{'speaker_id':'buzz','text':'老林，四十三岁生日快乐！祝你英俊潇洒，好运连连。','emotion':'excited','qwen_tts_text':'[excited]老林，四十三岁生日快乐！祝你英俊潇洒，好运连连。'}]},{}
  self.app=Studio(self.tmp.name,provider=provider);self.custom=Custom(self.app,Publisher(self.app));self.users=UserCreation(self.app,self.custom)
  self.data={'performance_mode':'solo','main_role':'buzz','instructions':'今天是老林43岁生日，先夸他，再送祝福。','lines':[{'speaker_id':'buzz','text':'旧稿里的太空巡逻，今天应该重新创作。','emotion':'neutral'}]}
 def tearDown(self):self.tmp.cleanup()
 def generate(self,w,**kwargs):
  with patch('studio.user_creation.available_models',return_value=[{'id':'qwen-plus'}]):return self.users.generate(w['id'],w['revision'],'qwen-plus',**kwargs)
 def test_rewrite_continue_and_isolation(self):
  old=self.custom.save(None,0,self.data)
  with self.assertRaises(Problem):self.users.get(old['id'])
  w=self.users.save(None,0,self.data);out=self.generate(w)
  context=json.loads(self.calls[-1][1]['content']);self.assertEqual(context['locked_prefix'],[]);self.assertEqual(context['previous_draft_for_avoidance'][0]['text'],self.data['lines'][0]['text']);self.assertNotIn('lines',context['work'])
  self.assertEqual(len(out['data']['lines']),1);self.assertNotEqual(out['data']['lines'][0]['text'],self.data['lines'][0]['text'])
  out=self.generate(out,action='continue');self.assertEqual(len(out['data']['lines']),2)
  out=self.generate(out,locked_count=1);self.assertEqual(len(out['data']['lines']),2)
  self.assertEqual(len(self.users.list()['works']),1)
  self.assertIn('用户目标决定内容',self.calls[0][0]['content']);self.assertNotIn('{{',self.calls[-1][0]['content'])
 def test_editor_gets_candidate_and_failure_keeps_old_draft(self):
  w=self.users.save(None,0,self.data)
  phase=[]
  def provider(messages):
   context=json.loads(messages[1]['content']);phase.append(context)
   if 'candidate' in context:raise Problem('校对暂不可用',502)
   return {'lines':[{'speaker_id':'buzz','text':'老林，四十三岁生日快乐，祝你好运连连！','emotion':'excited'}]},{}
  self.app.provider=provider
  with self.assertRaises(Problem):self.generate(w)
  self.assertEqual(len(phase),2);self.assertIn('candidate',phase[1])
  self.assertEqual(self.users.get(w['id'])['data']['lines'],w['data']['lines'])
  self.assertEqual(self.users.get(w['id'])['revision'],w['revision'])
 def test_failed_generation_does_not_replace_and_checks_roles(self):
  w=self.users.save(None,0,self.data)
  self.app.provider=lambda messages:({'lines':[{'speaker_id':'woody','text':'这是不属于当前单角色作品的台词。'}]}, {})
  with self.assertRaises(Problem):self.generate(w)
  self.assertEqual(self.users.get(w['id'])['revision'],w['revision'])
  with self.assertRaises(Problem):self.generate(w,locked_count=20)
  with self.assertRaises(Problem):self.generate(w,action='unknown')
 def pair_data(self):
  return {**self.data,'performance_mode':'pair','partner':'woody','instructions':'给老林送生日祝福，最后巴斯和胡迪一起喊生日快乐！'}
 def duet(self):
  return {'lines':[{'speaker_id':r,'text':t,'emotion':'excited','sync_group':g,'start_offset_ms':0} for r,g,t in [('buzz',1,'老林，今天你就是主角！'),('woody',2,'祝你往后的日子笑口常开！'),('buzz',3,'来，咱们一起送上祝福！'),('buzz',4,'生日快乐！'),('woody',4,'生日快乐！')]]}
 def test_pair_writer_editor_and_short_slogan_timing(self):
  phases=[]
  def provider(messages):
   context=json.loads(messages[1]['content']);phases.append(context)
   self.assertTrue(context['generation_spec']['require_simultaneous_group']);self.assertEqual(context['generation_spec']['first_sync_group'],1)
   if 'candidate' in context:self.assertEqual([l['sync_group'] for l in context['candidate']],[1,2,3,4,4]);self.assertIn('不得漏掉字段',messages[0]['content'])
   return self.duet(),{}
  self.app.provider=provider;w=self.generate(self.users.save(None,0,self.pair_data()))
  self.assertEqual(len(phases),2);self.assertEqual(w['data']['timing_mode'],'sync_groups_v1');self.assertEqual([l['sync_group'] for l in w['data']['lines']],[1,2,3,4,4]);self.assertEqual(w['data']['lines'][-1]['text'],'生日快乐！')
 def test_editor_repairs_missing_timing_and_continuation_retains_whole_chorus(self):
  def provider(messages):
   context=json.loads(messages[1]['content']);result=self.duet()
   if 'candidate' not in context:
    for l in result['lines']:l.pop('sync_group');l.pop('start_offset_ms')
   return result,{}
  self.app.provider=provider;w=self.generate(self.users.save(None,0,self.pair_data()));prefix=w['data']['lines']
  def continuation(messages):
   context=json.loads(messages[1]['content']);self.assertEqual(context['locked_prefix'],prefix);self.assertFalse(context['generation_spec']['require_simultaneous_group']);self.assertEqual(context['generation_spec']['first_sync_group'],5)
   return {'lines':[{'speaker_id':'buzz','text':'还有更多好日子等着你！','emotion':'excited','sync_group':5,'start_offset_ms':0}]},{}
  self.app.provider=continuation;out=self.generate(w,action='continue');self.assertEqual(out['data']['lines'][:5],prefix);self.assertEqual(out['data']['lines'][-1]['sync_group'],5)
 def test_partial_slogan_lock_and_editor_dropping_timing_keep_original(self):
  self.app.provider=lambda messages:(self.duet(),{});w=self.generate(self.users.save(None,0,self.pair_data()))
  with self.assertRaisesRegex(Problem,'同组台词须一起保留'):self.generate(w,locked_count=4)
  def invalid_editor(messages):
   result=self.duet()
   if 'candidate' in json.loads(messages[1]['content']):
    for l in result['lines']:l.pop('sync_group')
   return result,{}
  self.app.provider=invalid_editor
  with self.assertRaises(Problem) as error:self.generate(w)
  self.assertEqual(error.exception.status,502);self.assertEqual(self.users.get(w['id'])['data'],w['data']);self.assertEqual(self.users.get(w['id'])['revision'],w['revision'])
 def test_http_auth_static_and_saved_work_routing(self):
  server=Server(('127.0.0.1',0),self.app,'test-access-code-long-enough');thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
  base='http://127.0.0.1:'+str(server.server_address[1]);client=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
  def request(path,data=None):
   r=urllib.request.Request(base+path,data=json.dumps(data).encode() if data is not None else None,headers={'Content-Type':'application/json','X-Studio-Request':'1'})
   with client.open(r) as response:return response.read()
  try:
   self.assertIn('用户创作',request('/user-create.html').decode())
   with self.assertRaises(urllib.error.HTTPError) as error:request('/api/user-creation')
   self.assertEqual(error.exception.code,401)
   request('/api/auth/setup',{'code':'test-access-code-long-enough','username':'test.admin','name':'测试管理员','password':'test-password-123456'})
   w=json.loads(request('/api/user-creation/save',{'revision':0,'data':self.data}));self.assertEqual(json.loads(request('/api/user-creation/detail?id='+w['id']))['id'],w['id'])
   self.assertEqual(len(json.loads(request('/api/user-creation'))['works']),1)
  finally:server.shutdown();server.server_close();thread.join()
 def test_refine_passes_current_draft_and_reconstructs_full_lines(self):
  seen=[]
  def provider(messages):
   context=json.loads(messages[1]['content']);seen.append(context)
   return {'background_music':'节日','lines':[
    {'speaker_id':'woody','text':'老林，四十三岁生日快乐！今天你就是最亮眼的牛仔！','emotion':'excited','qwen_tts_text':'[excited]老林，四十三岁生日快乐！今天你就是最亮眼的牛仔！','sync_group':1,'start_offset_ms':0},
    {'speaker_id':'buzz','text':'收到！祝福火力全开，愿你天天开心、财源滚滚！','emotion':'excited','qwen_tts_text':'[excited]收到！祝福火力全开，愿你天天开心、财源滚滚！','sync_group':2,'start_offset_ms':0},
    {'speaker_id':'woody','text':'生日快乐！','emotion':'excited','qwen_tts_text':'[excited]生日快乐！','sync_group':3,'start_offset_ms':0},
    {'speaker_id':'buzz','text':'生日快乐！','emotion':'excited','qwen_tts_text':'[excited]生日快乐！','sync_group':3,'start_offset_ms':0},
   ]},{}
  self.app.provider=provider
  edited=self.pair_data()
  edited['lines']=[
   {'speaker_id':'woody','text':'老林生日快乐，今天最帅！','emotion':'neutral','audio_source':'tts'},
   {'speaker_id':'buzz','text':'祝你发大财！','emotion':'neutral','audio_source':'tts'},
  ]
  w=self.users.save(None,0,edited)
  out=self.generate(w,action='refine')
  self.assertTrue(all(ctx['action']=='refine' and ctx['current_draft']==w['data']['lines'] for ctx in seen))
  self.assertEqual(len(out['data']['lines']),4)
  self.assertEqual(out['data']['background_music'],'节日')
  self.assertEqual(out['data']['timing_mode'],'sync_groups_v1')
