import base64,copy,hashlib,json,tempfile,unittest,uuid
from pathlib import Path
from unittest.mock import patch
from studio.core import Studio,ROOT,Problem
from studio.volc import generate

SOURCE='buzz-action-01'
class VolcIntegrationTest(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.prompt_calls=[];self.audio_calls=[]
  self.audio=(ROOT/'assets/native/buzz-action-01/original.mp3').read_bytes()
  def prompt(messages,model):self.prompt_calls.append((messages,model));return {'prompt':'模仿 @音频1 的声线，带轻微调侃；结尾用轻柔环境音烘托气氛，音效不盖过对白。'}
  def audio(spec,prompt):self.audio_calls.append((spec,prompt));return self.audio,{'prompt':prompt,'effects_default':True}
  self.app=Studio(self.tmp.name,volc_provider=audio,audio_prompt_provider=prompt)
  draft=self.app.draft(SOURCE,'woody')
  for row in draft['lines']:row['text']='通讯暂时中断了，我们也能守护眼前的伙伴。'
  self.app.save_draft(SOURCE,'woody',draft,0)
 def tearDown(self):self.tmp.cleanup()
 def synth(self,**kw):
  args=dict(source=SOURCE,partner='woody',index=1,model='seed-audio-1.0',rate=1.,revision=1,request_id=str(uuid.uuid4()),prompt_model='qwen-plus');args.update(kw);return self.app.synthesize(**args)
 def test_reads_do_not_generate_and_all_six_references_bound(self):
  state=self.app.audio_prompt_state(SOURCE,'woody',1);self.assertFalse(state['manual']);self.assertIn('音效',state['prompt'])
  self.app.speech_status(SOURCE,'woody','seed-audio-1.0',1.)
  self.assertEqual(self.prompt_calls,[]);self.assertEqual(self.audio_calls,[])
  for role,ref in self.app.volc_references.items():
   self.assertEqual(hashlib.sha256((ROOT/'assets'/ref['file']).read_bytes()).hexdigest(),ref['sha256']);self.assertLessEqual(ref['duration_ms'],30000)
  self.assertEqual(len(self.app.volc_references),6)
 def test_click_builds_context_prompt_then_audio_and_cache_reused(self):
  result=self.synth();self.assertEqual(len(self.prompt_calls),1);self.assertEqual(len(self.audio_calls),1)
  context=json.loads(self.prompt_calls[0][0][1]['content']);self.assertEqual(context['目标角色']['id'],'woody');self.assertEqual(context['目标台词'],'通讯暂时中断了，我们也能守护眼前的伙伴。');self.assertEqual(len(context['全部续演']),4)
  again=self.synth();self.assertTrue(again['cached']);self.assertEqual(len(self.prompt_calls),1);self.assertEqual(result['fingerprint'],again['fingerprint'])
 def test_manual_prompt_invalidates_audio_and_skips_qwen(self):
  first=self.synth();state=self.app.audio_prompt_state(SOURCE,'woody',1)
  new=self.app.save_audio_prompt(SOURCE,'woody',1,1,state['context_key'],0,'声线遵循 @音频1，略带疑惑，加入轻柔环境音，台词清晰。')
  self.assertTrue(new['manual']);self.assertEqual(new['revision'],1)
  second=self.synth();self.assertNotEqual(first['fingerprint'],second['fingerprint']);self.assertEqual(len(self.prompt_calls),1)
  with self.assertRaises(Problem):self.app.save_audio_prompt(SOURCE,'woody',1,1,state['context_key'],0,'旧窗口试图覆盖')
  reset=self.app.save_audio_prompt(SOURCE,'woody',1,1,state['context_key'],1,'',True)
  self.assertFalse(reset['manual']);self.assertEqual(reset['revision'],2)
  with self.assertRaises(Problem):self.app.save_audio_prompt(SOURCE,'woody',1,1,state['context_key'],0,'重置前的旧窗口')
 def test_changed_dialogue_does_not_reuse_stale_prompt(self):
  state=self.app.audio_prompt_state(SOURCE,'woody',1);self.app.save_audio_prompt(SOURCE,'woody',1,1,state['context_key'],0,'旧台词氛围')
  draft=self.app.draft(SOURCE,'woody');draft['lines'][0]['text']='你是在等总部，还是在等晚餐的铃声呢？';self.app.save_draft(SOURCE,'woody',draft,1)
  now=self.app.audio_prompt_state(SOURCE,'woody',1);self.assertFalse(now['manual']);self.assertNotEqual(now['context_key'],state['context_key'])
  with self.assertRaises(Problem):self.app.save_audio_prompt(SOURCE,'woody',1,1,state['context_key'],1,'过期内容')
 def test_prompt_failure_stops_before_volc_and_no_retry(self):
  self.app.audio_prompt_provider=lambda *args:{'bad':'format'}
  request=str(uuid.uuid4())
  with self.assertRaises(Problem):self.synth(request_id=request)
  with self.assertRaises(Problem):self.synth(request_id=request)
  self.assertFalse(self.audio_calls)
 def test_actual_adapter_sends_reference_exact_text_and_effects(self):
  spec,_unused=None,None
  _,spec=self.app.speech_input(SOURCE,'woody',1,'seed-audio-1.0',1.2,1)
  captured=[];audio=self.audio
  class Response:
   def __enter__(self):return self
   def __exit__(self,*args):pass
   def read(self,n):return json.dumps({'code':0,'audio':base64.b64encode(audio).decode()}).encode()
  def call(req,timeout):captured.append(req);return Response()
  with patch('studio.volc.config',return_value={'api_key':'private-test-key','endpoint':'https://openspeech.bytedance.com/api/v3/tts/create'}),patch('urllib.request.urlopen',side_effect=call):
   actual,metadata=generate(spec,'带轻柔氛围的表演，使用 @音频1。')
  self.assertEqual(actual,audio);payload=json.loads(captured[0].data);self.assertEqual(payload['model'],'seed-audio-1.0');self.assertEqual(payload['audio_config']['speech_rate'],20)
  self.assertIn(spec['text'],payload['text_prompt']);self.assertIn('氛围音效',payload['text_prompt']);self.assertEqual(len(payload['references']),1)
  self.assertEqual(hashlib.sha256(base64.b64decode(payload['references'][0]['audio_data'])).hexdigest(),spec['reference_sha256']);self.assertNotIn('private-test-key',json.dumps(metadata))
 def test_private_download_url_rejected(self):
  _,spec=self.app.speech_input(SOURCE,'woody',1,'seed-audio-1.0',1.)
  class Response:
   def __enter__(self):return self
   def __exit__(self,*args):pass
   def read(self,n):return b'{"code":0,"url":"http://127.0.0.1/private"}'
  with patch('studio.volc.config',return_value={'api_key':'test','endpoint':'https://openspeech.bytedance.com/api/v3/tts/create'}),patch('urllib.request.urlopen',return_value=Response()):
   with self.assertRaises(Problem):generate(spec,'音效与台词')
if __name__=='__main__':unittest.main()
