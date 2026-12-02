import tempfile,unittest,uuid
from studio.core import Studio,DEFAULT_MAINLINE
from test_studio import content

class GenerationDefaultsTest(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.calls=[]
  self.app=Studio(self.tmp.name,provider=lambda messages:(self.calls.append(messages) or content(),{}))
 def tearDown(self):self.tmp.cleanup()
 def test_all_transcribed_sources_have_default_mainline(self):
  for source in self.app.catalog:
   card=self.app.card(source['id'])
   if card['transcript'] and not card['music_only']:
    self.assertTrue(card['mainline'].strip(),source['id'])
 def test_blank_custom_mainline_can_generate_without_audio(self):
  source='buzz-action-01';card=self.app.card(source)
  data={k:card[k] for k in ('title','transcript','mainline','notes')};data['mainline']=''
  card=self.app.save_card(source,data,0)
  self.assertTrue(card['mainline']);result=self.app.generate(source,'woody',0,card['revision'],str(uuid.uuid4()))
  self.assertEqual(len(result['draft']['lines']),4);self.assertEqual(len(self.calls),1)
 def test_custom_mainline_preserved(self):
  source='buzz-action-02';card=self.app.card(source)
  data={k:card[k] for k in ('title','transcript','mainline','notes')};data['mainline']='两人讨论迫降之后如何安全返回。'
  self.assertEqual(self.app.save_card(source,data,0)['mainline'],data['mainline'])
 def test_other_source_uses_shared_rules(self):
  self.assertEqual(self.app.card('buzz-action-02')['mainline'],DEFAULT_MAINLINE)
