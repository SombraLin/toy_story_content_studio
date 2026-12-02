import copy,json,tempfile,unittest,uuid
from studio.core import Studio,Problem
from test_studio import content

BACKGROUND='安迪的妈妈把玩具们误当成垃圾装袋。巴斯试图向翠丝表白，紧张地把漂亮的头发说成漂亮的毛发。'
class DialogueBackgroundTest(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.calls=[];self.result=content()
  self.app=Studio(self.tmp.name,provider=lambda messages:(self.calls.append(messages) or copy.deepcopy(self.result),{}))
 def tearDown(self):self.tmp.cleanup()
 def test_action10_background_survives_save_and_reaches_writer(self):
  d=self.app.draft('buzz-action-10','woody');d['instructions']=BACKGROUND
  self.app.save_draft('buzz-action-10','woody',d,0)
  self.app.generate('buzz-action-10','woody',1,0,str(uuid.uuid4()))
  context=json.loads(self.calls[0][1]['content'])
  self.assertEqual(context['台词背景'],BACKGROUND)
  self.assertIn('不增加本 CP 之外的发言人',context['背景使用规则'])
  self.assertEqual(self.app.draft('buzz-action-10','woody')['instructions'],BACKGROUND)
 def test_generated_asides_removed_and_qwen_tags_preserved(self):
  for i,aside in enumerate(['（忍住笑）','(紧张地结巴)','【调侃】','[清嗓]']):
   row=self.result['lines'][i];plain=row['text'];row['text']=aside+plain
   row['qwen_tts_text']='[curious]'+aside+plain
  result=self.app.generate('buzz-action-10','woody',0,0,str(uuid.uuid4()))
  for row,original in zip(result['draft']['lines'],content()['lines']):
   self.assertEqual(row['text'],original['text']);self.assertEqual(row['qwen_tts_text'],'[curious]'+original['text'])
 def test_accidental_qwen_tags_in_plain_text_not_spoken(self):
  row=self.result['lines'][0];plain=row['text'];row['text']='[giggles]'+plain;row['qwen_tts_text']='[giggles]'+plain
  result=self.app.generate('buzz-action-10','woody',0,0,str(uuid.uuid4()))
  self.assertEqual(result['draft']['lines'][0]['text'],plain)
  self.assertEqual(result['draft']['lines'][0]['qwen_tts_text'],'[giggles]'+plain)
 def test_only_asides_or_mismatched_markup_fail_without_overwriting(self):
  for text,markup in [('（结巴）','（结巴）'),('说得可真好，我们都听见了。','[curious]完全不同的台词。')]:
   self.result['lines'][0].update(text=text,qwen_tts_text=markup)
   with self.assertRaises(Problem):self.app.generate('buzz-action-10','woody',0,0,str(uuid.uuid4()))
   self.assertEqual(self.app.draft('buzz-action-10','woody')['revision'],0)
 def test_manual_edits_remain_strict(self):
  d=self.app.draft('buzz-action-10','woody');d['lines'][0]['text']='（结巴）我不是这个意思，你听我说。'
  with self.assertRaises(Problem):self.app.save_draft('buzz-action-10','woody',d,0)
