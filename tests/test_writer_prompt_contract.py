import json,re,tempfile,unittest
from studio.core import Studio
from studio.tts_markup import EMOTIONS,CONTROL_TAGS,RICH_TAGS,EMOTION_LABELS,RICH_LABELS,validate_markup

class WriterPromptContractTest(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.app=Studio(self.tmp.name)
 def tearDown(self):self.tmp.cleanup()
 def test_rendered_prompt_includes_exact_complete_registry(self):
  prompt=self.app.system_prompt
  self.assertNotIn('{{',prompt)
  controls=prompt.split('完整支持范围及中文含义：\n',1)[1].split('\n',1)[0]
  rich=prompt.split('拟声标签在当前位置插入声音，不改变前后情绪风格。完整支持范围及中文含义：\n',1)[1].split('\n',1)[0]
  self.assertEqual(re.findall(r'\[([^\]]+)\]',controls),list(CONTROL_TAGS))
  self.assertEqual(re.findall(r'\[([^\]]+)\]',rich),list(RICH_TAGS))
  for tag in CONTROL_TAGS:self.assertIn(EMOTION_LABELS[tag],controls)
  for tag in RICH_TAGS:self.assertIn(RICH_LABELS[tag],rich)
  enum=prompt.split('拟声不能作为 emotion。\n',1)[1].split('\n',1)[0]
  self.assertEqual(enum.split('、'),list(EMOTIONS))
 def test_schema_example_obeys_default_emotion_and_plain_text_contract(self):
  schema=json.loads(next(line for line in self.app.system_prompt.splitlines() if line.startswith('{') and '"lines":' in line))
  self.assertEqual(len(schema['lines']),4)
  for row in schema['lines']:
   validate_markup(row['qwen_tts_text'],row['text'])
   if row['emotion']!='neutral':self.assertTrue(row['qwen_tts_text'].startswith('['+row['emotion']+']'))
 def test_all_partner_contexts_use_exact_speaker_order_and_same_contract(self):
  for partner in ['woody','jessie','rex','alien','lotso']:
   messages=self.app.messages('buzz-action-10',partner,self.app.card('buzz-action-10'),self.app.draft('buzz-action-10',partner))
   context=json.loads(messages[1]['content'])
   self.assertEqual(context['发言顺序'],[partner,'buzz',partner,'buzz'])
   self.assertEqual(messages[0]['content'],self.app.system_prompt)
