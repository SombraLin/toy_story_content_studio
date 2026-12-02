import asyncio,copy,json,tempfile,unittest,uuid
from pathlib import Path
from unittest.mock import patch
from studio.core import Studio,Problem,ROOT,qwen
from studio.speech import synthesize

SOURCE='buzz-action-01'
class SpeechTest(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.calls=[]
  self.mp3=(ROOT/'assets/native/buzz-action-01/original.mp3').read_bytes()
  def provider(*args):self.calls.append(args);return self.mp3,{'model':args[1]}
  self.app=Studio(self.tmp.name,tts_provider=provider)
  draft=self.app.draft(SOURCE,'woody')
  for row in draft['lines']:row['text']='通讯中断，也不能忘记守护眼前的伙伴。'
  self.app.save_draft(SOURCE,'woody',draft,0)
 def tearDown(self):self.tmp.cleanup()
 def make(self,request=None,**kw):
  params=dict(source=SOURCE,partner='woody',index=1,model='cosyvoice-v3.5-plus',rate=1.,revision=1,request_id=request or str(uuid.uuid4()));params.update(kw);return self.app.synthesize(**params)
 def test_explicit_synthesis_cache_and_identity(self):
  self.assertEqual(self.app.speech_status(SOURCE,'woody','cosyvoice-v3.5-plus',1.),[None]*4);self.assertFalse(self.calls)
  request=str(uuid.uuid4());a=self.make(request);b=self.make(request);c=self.make()
  self.assertFalse(a['cached']);self.assertTrue(b['cached'] and c['cached']);self.assertEqual(len(self.calls),1)
  self.assertIn('hudi',self.calls[0][2]);self.assertEqual(self.calls[0][3],'neutral')
  self.assertEqual(self.app.speech_ready(a['fingerprint'])['sha256'],a['sha256'])
 def test_changes_invalidate_cache_and_old_revision_rejected(self):
  a=self.make();draft=self.app.draft(SOURCE,'woody');draft['lines'][0]['text']='现在的任务是留意周围，等候新的消息。';self.app.save_draft(SOURCE,'woody',draft,1)
  self.assertIsNone(self.app.speech_status(SOURCE,'woody','cosyvoice-v3.5-plus',1.)[0])
  with self.assertRaises(Problem):self.make()
  b=self.make(revision=2);self.assertNotEqual(a['fingerprint'],b['fingerprint'])
 def test_incompatible_voice_and_invalid_audio(self):
  draft=self.app.draft(SOURCE,'rex')
  for row in draft['lines']:row['text']='不用担心，我们会一起留意周围的情况。'
  self.app.save_draft(SOURCE,'rex',draft,0)
  next(m for m in self.app.tts_models if m['id']=='qwen-audio-3.1-tts-flash')['voices'].pop('rex',None)
  with self.assertRaises(Problem):self.make(partner='rex',model='qwen-audio-3.1-tts-flash')
  self.assertFalse(self.calls)
  self.app.tts_provider=lambda *args:(b'invalid-audio'*100,{})
  request=str(uuid.uuid4())
  with self.assertRaises(Problem):self.make(request)
  with self.assertRaises(Problem):self.make(request)
  self.assertFalse(list(self.app.audio_dir.glob('*.mp3')))
 def test_models_select_the_actual_provider_payload(self):
  class Response:
   def __enter__(self):return self
   def __exit__(self,*a):pass
   def read(self,n):return json.dumps({'choices':[{'finish_reason':'stop','message':{'content':'{}'}}]}).encode()
  with patch('studio.core.provider_config',return_value={'api_key':'fake','base_url':'https://example.invalid','model':'qwen-plus'}),patch('urllib.request.urlopen',return_value=Response()) as opened:
   qwen([],model='qwen-max')
   self.assertEqual(json.loads(opened.call_args.args[0].data)['model'],'qwen-max')
 def test_actual_ws_protocol_and_failure(self):
  sent=[];audio=self.mp3
  class WS:
   async def __aenter__(self):return self
   async def __aexit__(self,*args):pass
   async def send(self,packet):sent.append(json.loads(packet))
   def __aiter__(self):self.step=0;return self
   async def __anext__(self):
    self.step+=1;task=sent[0]['header']['task_id']
    if self.step==1:return json.dumps({'header':{'event':'task-started','task_id':task}})
    if self.step==2:return audio
    if self.step==3:return json.dumps({'header':{'event':'task-finished','task_id':task}})
    raise StopAsyncIteration
  cfg={'api_key':'fake','base_url':'https://fake.cn-beijing.maas.aliyuncs.com/v1','workspace_id':'fake','ws_url':''}
  with patch('studio.speech.provider_config',return_value=cfg),patch('websockets.connect',return_value=WS()):
   result,meta=synthesize('继续守护伙伴。','qwen-audio-3.1-tts-flash','bound-voice','serious',1.)
  self.assertEqual(result,audio);self.assertEqual([p['header']['action'] for p in sent],['run-task','continue-task','finish-task'])
  self.assertEqual(sent[0]['payload']['parameters']['voice'],'bound-voice');self.assertEqual(sent[0]['payload']['parameters']['format'],'mp3')
  self.assertEqual(sent[1]['payload']['input']['text'],'[serious]继续守护伙伴。')
  sent.clear()
  with patch('studio.speech.provider_config',return_value=cfg),patch('websockets.connect',return_value=WS()):
   synthesize('[sarcastic]你可真会挑时候。[giggles][serious]我们先走吧。','qwen-audio-3.1-tts-flash','bound-voice','neutral',1.)
  self.assertEqual(sent[1]['payload']['input']['text'],'[sarcastic]你可真会挑时候。[sarcastic][giggles][serious]我们先走吧。')
if __name__=='__main__':unittest.main()
