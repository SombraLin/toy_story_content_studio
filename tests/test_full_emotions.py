import copy,json,tempfile,unittest,uuid
from studio.core import Studio,Problem,EMOTIONS
from studio.tts_markup import CONTROL_TAGS,RICH_TAGS,EMOTION_LABELS,RICH_LABELS,MODEL,tts_text,validate_markup
from test_studio import content

class FullEmotionsTest(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.result=content();self.app=Studio(self.tmp.name,provider=lambda messages:(copy.deepcopy(self.result),{}))
 def tearDown(self):self.tmp.cleanup()
 def test_all_control_and_nonverbal_tags_roundtrip_and_render(self):
  self.assertEqual(len(CONTROL_TAGS),23);self.assertEqual(len(RICH_TAGS),7)
  self.assertEqual(set(EMOTIONS),set(EMOTION_LABELS));self.assertEqual(set(RICH_TAGS),set(RICH_LABELS))
  text='呃，我是说，你的头发很好看。'
  for emotion in EMOTIONS:
   for rich in RICH_TAGS:
    with self.subTest(emotion=emotion,rich=rich):
     draft=self.app.draft('buzz-action-10','woody');draft['lines'][0].update(text=text,emotion=emotion,qwen_tts_text=f'[{rich}]'+text)
     clean=self.app.validate(draft,'buzz-action-10','woody');self.assertEqual(clean['lines'][0]['emotion'],emotion)
     rendered=tts_text(clean['lines'][0]['qwen_tts_text'],MODEL,emotion)
     self.assertIn(f'[{rich}]',rendered);validate_markup(rendered,text)
     if emotion!='neutral':self.assertTrue(rendered.startswith(f'[{emotion}]'))
     self.assertEqual(tts_text(rendered,'cosyvoice-v3.5-plus'),text)
 def test_generated_full_emotion_and_fill_missing_markup(self):
  for row,emotion in zip(self.result['lines'],['trembling','panicked','excited','reluctantly']):
   row.update(emotion=emotion,text='呃，我是说，我们可以先把这件事说清楚。')
  result=self.app.generate('buzz-action-10','woody',0,0,str(uuid.uuid4()))
  for row in result['draft']['lines']:
   self.assertTrue(row['qwen_tts_text'].startswith('['+row['emotion']+']'))
   self.assertTrue(row['text'].startswith('呃，'));validate_markup(row['qwen_tts_text'],row['text'])
 def test_rich_tags_are_not_sentence_emotions(self):
  draft=self.app.draft('buzz-action-10','woody')
  for tag in RICH_TAGS:
   draft['lines'][0]['emotion']=tag
   with self.assertRaises(Problem):self.app.validate(draft,'buzz-action-10','woody')
 def test_prompt_selects_emotions_and_oral_particles_automatically(self):
  self.assertIn('语气词是实际说出口的字',self.app.system_prompt)
  self.assertIn('不要局限于 serious',self.app.system_prompt)
  for tag in CONTROL_TAGS+RICH_TAGS:self.assertIn('['+tag+']',self.app.system_prompt)
