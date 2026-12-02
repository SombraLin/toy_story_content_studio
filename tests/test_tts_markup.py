import copy,json,tempfile,unittest,uuid
from unittest.mock import patch
from studio.core import Studio,Problem,ROOT
from studio.tts_markup import validate_markup,tts_text,MODEL
class TTSMarkupTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.calls=[];mp3=(ROOT/'assets/native/buzz-action-01/original.mp3').read_bytes()
  self.app=Studio(self.tmp.name,tts_provider=lambda *args:(self.calls.append(args) or mp3,{}))
  self.draft=self.app.draft('buzz-action-01','woody')
  for row in self.draft['lines']:row.update(text='放心，警长。我们都会留意周围。',emotion='empathetic',qwen_tts_text='[empathetic]放心，警长。[giggles][serious]我们都会留意周围。')
  self.app.save_draft('buzz-action-01','woody',self.draft,0)
 def tearDown(self):self.tmp.cleanup()
 def test_markup_roundtrip_and_qwen_only_synthesis(self):
  draft=self.app.draft('buzz-action-01','woody');self.assertEqual(draft['lines'][0]['qwen_tts_text'],self.draft['lines'][0]['qwen_tts_text'])
  self.app.synthesize('buzz-action-01','woody',1,MODEL,1.,1,str(uuid.uuid4()))
  self.assertIn('[giggles]',self.calls[-1][0]);self.assertIn('[serious]',self.calls[-1][0])
  self.app.synthesize('buzz-action-01','woody',1,'cosyvoice-v3.5-plus',1.,1,str(uuid.uuid4()))
  self.assertEqual(self.calls[-1][0],self.draft['lines'][0]['text']);self.assertNotIn('[',self.calls[-1][0])
 def test_unknown_tags_and_changed_spoken_words_rejected(self):
  for value in ['[happy]放心，警长。我们都会留意周围。','[sighing]完全不同的话。','[gasp放心，警长。我们都会留意周围。']:
   d=copy.deepcopy(self.draft);d['lines'][0]['qwen_tts_text']=value
   with self.assertRaises(Problem):self.app.save_draft('buzz-action-01','woody',d,1)
 def test_annotation_only_change_invalidates_qwen_cache_only(self):
  before={m:self.app.speech_input('buzz-action-01','woody',1,m,1.)[0] for m in (MODEL,'cosyvoice-v3.5-plus','seed-audio-1.0')}
  d=self.app.draft('buzz-action-01','woody');d['lines'][0]['qwen_tts_text']='[empathetic]放心，警长。[sighing]我们都会留意周围。';self.app.save_draft('buzz-action-01','woody',d,1)
  after={m:self.app.speech_input('buzz-action-01','woody',1,m,1.)[0] for m in before}
  self.assertNotEqual(before[MODEL],after[MODEL])
  for m in ('cosyvoice-v3.5-plus','seed-audio-1.0'):self.assertEqual(before[m],after[m])
 def test_control_changes_and_idempotent_render(self):
  text='[sarcastic]这可真巧。[giggles][serious]现在听我说。'
  rendered=tts_text(text,MODEL,'neutral');self.assertEqual(rendered,'[sarcastic]这可真巧。[sarcastic][giggles][serious]现在听我说。');self.assertEqual(tts_text(rendered,MODEL,'neutral'),rendered)
  self.assertEqual(tts_text(text,'cosyvoice-v3.5-plus'),'这可真巧。现在听我说。')
 def test_writer_prompt_requests_separate_markup(self):
  self.assertIn('qwen_tts_text',self.app.system_prompt);self.assertIn('[sighing]',self.app.system_prompt)

 def test_generated_markup_is_preserved_in_saved_draft(self):
  result={'title':'通讯插曲','premise':'两人围绕总部失联互相调侃','instructions':'','lines':[]}
  for role in ('woody','buzz','woody','buzz'):
   result['lines'].append({'speaker_id':role,'emotion':'curious','text':'通讯可能只是暂时中断，我们先留在原地吧。','qwen_tts_text':'[curious]通讯可能只是暂时中断，[serious]我们先留在原地吧。'})
  app=Studio(self.tmp.name+'/generated',provider=lambda messages:(copy.deepcopy(result),{}))
  generated=app.generate('buzz-action-01','woody',0,0,str(uuid.uuid4()))
  self.assertIn('[serious]',generated['draft']['lines'][0]['qwen_tts_text'])
  self.assertEqual(app.draft('buzz-action-01','woody')['lines'][0]['qwen_tts_text'],result['lines'][0]['qwen_tts_text'])
