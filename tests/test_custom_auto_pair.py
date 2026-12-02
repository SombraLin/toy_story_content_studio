"""Background-to-duet generation through the actual custom writer and publisher."""
import copy,json,time,unittest
from unittest.mock import patch
from studio.core import Problem,ROOT
from studio.custom import Custom,writer_context
from tests import test_batches as fixtures
from realtime_mock.peer_greetings import resolve

class AutoPairWriterTests(unittest.TestCase):
 connect_broker=fixtures.BatchTests.connect_broker
 def setUp(self):
  fixtures.BatchTests.setUp(self);self.custom=Custom(self.app,self.publisher)
 def tearDown(self):
  for _ in range(1500):
   if not self.custom.lock.locked():break
   time.sleep(.02)
  fixtures.BatchTests.tearDown(self)
 def draft_data(self):
  return {'performance_mode':'pair','main_role':'woody','partner':'buzz','instructions':'胡迪鼓励巴斯一起冒险，最后两人齐声喊：飞向宇宙，浩瀚无垠！','lines':[{'speaker_id':'woody','text':'','emotion':'neutral','audio_source':'tts'}]}
 def script(self):
  texts=[('woody',1,'巴斯，前面再难我们也能闯过去，你准备好了吗？'),('buzz',2,'随时准备着，牛仔。有你在我身边，没有任何任务是不可能的。'),('woody',3,'好，兄弟，那就让我们一起上吧！'),('woody',4,'飞向宇宙，浩瀚无垠！'),('buzz',4,'飞向宇宙，浩瀚无垠！')]
  return {'lines':[{'speaker_id':role,'text':text,'emotion':'excited','sync_group':g,'start_offset_ms':0} for role,g,text in texts]}
 def generate(self,w):
  with patch('studio.custom.available_models',return_value=[{'id':'qwen-plus'}]):return self.custom.generate(w['id'],w['revision'],'qwen-plus')
 def test_background_generates_five_lines_four_groups_without_tts_or_publication(self):
  def provider(messages):
   payload=json.loads(messages[1]['content']);self.assertEqual(payload['locked_prefix'],[])
   self.assertEqual(payload['work']['instructions'],self.draft_data()['instructions'])
   self.assertEqual(payload['generation_spec'],{'timing_mode':'sync_groups_v1','first_sync_group':1,'max_new_lines':16,'require_simultaneous_group':True})
   self.assertIn('一起说',messages[0]['content']);return self.script(),{}
  self.app.provider=provider;w=self.generate(self.custom.save(None,0,self.draft_data()))
  self.assertEqual(w['data']['timing_mode'],'sync_groups_v1');self.assertEqual(w['status'],'draft')
  self.assertEqual([l['sync_group'] for l in w['data']['lines']],[1,2,3,4,4])
  self.assertEqual(w['data']['lines'][-2]['text'],w['data']['lines'][-1]['text']);self.assertFalse(self.calls)
 def test_generated_schedule_survives_audio_actions_publication_and_both_wire_roles(self):
  peer,_=self.connect_broker();self.app.provider=lambda messages:(self.script(),{})
  w=self.generate(self.custom.save(None,0,self.draft_data()))
  def wait():
   for _ in range(1500):
    if not self.custom.lock.locked():return self.custom.get(w['id'])
    time.sleep(.02)
   self.fail('custom worker timeout')
  self.custom.start(w['id'],w['revision'],fixtures.MODEL,1.);w=wait();self.assertEqual(w['status'],'ready',w.get('error'));self.assertEqual(len(self.calls),5)
  self.custom.start(w['id'],w['revision'],fixtures.MODEL,1.,True);w=wait();self.assertEqual(w['status'],'published',w.get('error'))
  root=peer/'assets/peer-greetings';pick,_=resolve(root,'sync-v1/history/recommend/MINI-WOODY/MINI-BUZZ/A/B.json')
  wires=[resolve(root,f"sync-v1/v{pick['version']}/full/wb_greeting_01.MINI-{role}.json")[0] for role in ['WOODY','BUZZ']]
  for wire in wires:
   self.assertEqual([l['sync_group'] for l in wire['lines']],[1,2,3,4,4]);self.assertEqual([l['start_offset_ms'] for l in wire['lines']],[0]*5)
  self.assertEqual(wires[0]['timing_sha256'],wires[1]['timing_sha256'])
 def test_uploaded_prefix_and_its_timing_remain_and_new_groups_follow(self):
  raw=(ROOT.parent/'aliyun_realtime_mock/assets/peer-greetings/v50003/wb_greeting_01/01_woody.mp3').read_bytes();asset=self.custom.upload(raw)
  data=self.draft_data();data['timing_mode']='sync_groups_v1';data['lines'][0].update(text='巴斯，我们一起去冒险。',audio_source='upload',audio_asset_id=asset['fingerprint'],sync_group=1,start_offset_ms=0)
  data['lines'].append({'speaker_id':'buzz','text':'','emotion':'neutral','audio_source':'tts','sync_group':2,'start_offset_ms':0})
  w=self.custom.save(None,0,data);prefix=copy.deepcopy(w['data']['lines'][0])
  def provider(messages):
   payload=json.loads(messages[1]['content']);self.assertEqual(payload['locked_prefix'],[prefix]);self.assertEqual(payload['generation_spec']['first_sync_group'],2)
   result=self.script();result['lines']=result['lines'][-2:]
   for l in result['lines']:l['sync_group']=2
   return result,{}
  self.app.provider=provider;out=self.generate(w);self.assertEqual(out['data']['lines'][0],prefix);self.assertEqual(len(out['data']['lines']),3);self.assertFalse(self.calls)
 def test_one_repair_attempt_and_failed_output_does_not_overwrite_draft(self):
  w=self.custom.save(None,0,self.draft_data());attempts=[]
  def provider(messages):
   attempts.append(len(messages));return ({'lines':[{'speaker_id':'woody','text':'我们准备出发！'}]} if len(attempts)==1 else self.script()),{}
  self.app.provider=provider;out=self.generate(w);self.assertEqual(attempts,[2,4]);self.assertEqual(out['revision'],2)
  before=copy.deepcopy(out);attempts.clear();self.app.provider=lambda messages:(attempts.append(1) or {'lines':[None]}, {})
  with self.assertRaises(Problem) as error:self.generate(out)
  self.assertEqual(error.exception.status,502);self.assertEqual(len(attempts),2);self.assertEqual(self.custom.get(w['id'])['data'],before['data']);self.assertEqual(self.custom.get(w['id'])['revision'],before['revision'])
 def test_prefix_placeholder_compaction_preserves_relative_timing_and_budget(self):
  data=self.draft_data();data['timing_mode']='sync_groups_v1'
  locked=[{'speaker_id':'buzz','text':'随时准备出发！','sync_group':2,'start_offset_ms':900}]
  clean,spec=writer_context(data,locked);self.assertEqual(clean[0]['sync_group'],1);self.assertEqual(clean[0]['start_offset_ms'],0);self.assertEqual(locked[0]['sync_group'],2);self.assertEqual(spec['first_sync_group'],2)
  locked=[{'speaker_id':r,'text':'一起出发吧！','sync_group':1,'start_offset_ms':0} for r in ['woody','buzz']]
  clean,spec=writer_context(data,locked);self.assertEqual(clean,locked);self.assertFalse(spec['require_simultaneous_group'])
  data.pop('timing_mode')
  with self.assertRaises(Problem):writer_context(data,[{'speaker_id':'woody','text':'准备出发！'}]*15)
 def test_script_parser_remains_usable_from_default_sync_draft(self):
  data=self.draft_data();data['timing_mode']='sync_groups_v1'
  out=self.custom.parse_text(data,'胡迪：巴斯，我们一起去冒险！\n巴斯：随时准备着，牛仔！')
  self.assertEqual([l['sync_group'] for l in out['lines']],[1,2]);self.assertEqual([l['start_offset_ms'] for l in out['lines']],[0,0]);self.assertFalse(self.calls)
 def test_serial_only_output_and_role_collisions_are_rejected(self):
  for mutate in [lambda r:r['lines'][-1].update(sync_group=5),lambda r:r['lines'][-1].update(speaker_id='woody'),lambda r:r['lines'][-1].update(start_offset_ms=True)]:
   w=self.custom.save(None,0,self.draft_data());bad=self.script();mutate(bad);self.app.provider=lambda messages:(bad,{})
   with self.assertRaises(Problem) as error:self.generate(w)
   self.assertEqual(error.exception.status,502);self.assertEqual(self.custom.get(w['id'])['revision'],1)
