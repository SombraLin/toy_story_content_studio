import copy,json,tempfile,unittest,uuid
from studio.core import Studio,Problem,too_similar
from test_studio import content,SOURCE
class VariationTest(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.calls=[]
  def provider(messages):self.calls.append(messages);return content(),{}
  self.app=Studio(self.tmp.name,provider);self.app.generate(SOURCE,'woody',0,0,str(uuid.uuid4()))
 def tearDown(self):self.tmp.cleanup()
 def test_new_uses_history_only_as_negative_reference(self):
  with self.app.connect() as c:
   draft=self.app.draft(SOURCE,'woody',c);recent=self.app.recent_scripts(c,SOURCE,'woody',draft)
  ctx=json.loads(self.app.messages(SOURCE,'woody',self.app.card(SOURCE),draft,'new',recent)[1]['content'])
  self.assertNotIn('本组合现有草稿',ctx);self.assertEqual(ctx['生成方式'],'new')
  self.assertEqual(len(ctx['避免复用的近期旧稿（仅用于排除重复，不能作为改写底稿）']),1)
 def test_punctuation_only_change_rejected_and_original_preserved(self):
  changed=content()
  for line in changed['lines']:line['text']=line['text'].replace('，','——').replace('。','！')
  self.app.provider=lambda m:(changed,{})
  with self.assertRaises(Problem) as error:self.app.generate(SOURCE,'woody',1,0,str(uuid.uuid4()))
  self.assertEqual(error.exception.status,422);self.assertEqual(self.app.draft(SOURCE,'woody')['revision'],1)
  self.assertEqual(self.app.history(SOURCE,'woody')['jobs'][0]['status'],'failed')
  self.assertEqual(len(self.calls),1) # only the initial provider, no automatic retry
 def test_polish_can_keep_existing_plot(self):
  result=self.app.generate(SOURCE,'woody',1,0,str(uuid.uuid4()),mode='polish')
  self.assertEqual(result['draft']['revision'],2)
  ctx=json.loads(self.calls[-1][1]['content']);self.assertIn('本组合现有草稿',ctx);self.assertEqual(ctx['生成方式'],'polish')
 def test_distinct_expression_is_allowed(self):
  new=content();texts=['你这架势，倒像在等一封永远找不到邮差的信。','信号也许迷了路，太空骑警可以先把这里当作临时驻地。','驻地可以，不过别把我的帽子登记成停机坪。','放心，牛仔。帽子归警长，等待消息的耐心归我。']
  for row,text in zip(new['lines'],texts):row['text']=text
  self.assertFalse(too_similar(new,content()));self.app.provider=lambda m:(new,{})
  self.assertEqual(self.app.generate(SOURCE,'woody',1,0,str(uuid.uuid4()))['draft']['revision'],2)
if __name__=='__main__':unittest.main()
