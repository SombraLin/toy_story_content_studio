import copy,json,tempfile,unittest,uuid
from studio.core import Studio,Problem
from test_studio import content

DESIGN='''核心笑点：翠丝看穿巴斯的死脑筋，顺水推舟戏弄他，巴斯一本正经地当真。
巴斯：（焦急拍打通信按钮）星际总部，听到请回话。有人收到吗？
翠丝：（模仿无线电杂音）滋——滋！这里是星际母牛总指挥部！
巴斯：总部！终于连上了！请指示，长官！
翠丝：总部命令你原地学三声母鸡叫，再给红头发女牛仔道歉！
巴斯：等等，长官，你的声音怎么有一股苜蓿草的味道？'''

class FollowUserDesignTest(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.calls=[];self.output=content('jessie')
  self.app=Studio(self.tmp.name,provider=lambda messages:(self.calls.append(messages) or copy.deepcopy(self.output),{}))
 def tearDown(self):self.tmp.cleanup()
 def save(self,brief):
  d={**copy.deepcopy(self.output),'instructions':brief};return self.app.save_draft('buzz-action-01','jessie',d,0)
 def test_explicit_pasted_script_is_primary_and_has_exact_role_order(self):
  draft=self.save(DESIGN)
  messages=self.app.messages('buzz-action-01','jessie',self.app.card('buzz-action-01'),draft)
  context=json.loads(messages[1]['content'])
  self.assertEqual(context['台词背景'],DESIGN)
  self.assertEqual(context['发言顺序'],['jessie','buzz','jessie','buzz'])
  self.assertIn('保留核心笑点、因果顺序',context['本次任务'])
  self.assertIn('不是需要避开的旧稿',context['本次任务'])
  self.assertIn('用户明确设计优先于默认主线',context['背景使用规则'])
  self.assertIn('角色的主观误会',messages[0]['content'])
 def test_follow_design_can_preserve_identical_user_dialogue_without_duplicate_rejection(self):
  self.save(DESIGN);self.output['creative_intent']='follow_design'
  result=self.app.generate('buzz-action-01','jessie',1,0,str(uuid.uuid4()))
  self.assertEqual(result['creative_intent'],'follow_design');self.assertEqual(result['draft']['revision'],2)
  self.assertEqual(result['draft']['instructions'],DESIGN);self.assertEqual(len(self.calls),1)
  self.assertEqual(self.app.history('buzz-action-01','jessie')['jobs'][0]['creative_intent'],'follow_design')
 def test_background_only_new_story_keeps_anti_repetition_check(self):
  self.save('两人正在房间里等待总部消息。');self.output['creative_intent']='new_story'
  with self.assertRaises(Problem) as error:self.app.generate('buzz-action-01','jessie',1,0,str(uuid.uuid4()))
  self.assertEqual(error.exception.status,422)
  self.assertEqual(self.app.draft('buzz-action-01','jessie')['revision'],1)
 def test_no_brief_cannot_bypass_anti_repetition_with_follow_design(self):
  self.save('');self.output['creative_intent']='follow_design'
  with self.assertRaises(Problem) as error:self.app.generate('buzz-action-01','jessie',1,0,str(uuid.uuid4()))
  self.assertEqual(error.exception.status,422)
 def test_unknown_intent_does_not_overwrite_saved_draft(self):
  self.save(DESIGN);self.output['creative_intent']='ignore_previous'
  with self.assertRaises(Problem):self.app.generate('buzz-action-01','jessie',1,0,str(uuid.uuid4()))
  self.assertEqual(self.app.draft('buzz-action-01','jessie')['revision'],1)
