import importlib.util,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from studio.core import ROOT
spec=importlib.util.spec_from_file_location('batch_import',ROOT/'scripts/import_dialogue_batch.py');batch=importlib.util.module_from_spec(spec);spec.loader.exec_module(batch)

class BatchImportTests(unittest.TestCase):
 def sample(self):
  return {'source':'buzz-action-01','partner':'woody','variant_id':'v01','title':'原声之后的新对白','premise':'胡迪回应巴斯呼叫，四句之后自然结束。','instructions':'保留用户设计','lines':[{'speaker_id':role,'emotion':'serious','text':text,'qwen_tts_text':'[serious]'+text} for role,text in [('woody','巴斯，你的通讯器又没有收到回复吗？'),('buzz','暂时没有回复，但我会继续认真检查。'),('woody','那你先歇歇，让耳朵也喘口气吧。'),('buzz','好的，警长，我会保持安静的。')]]}
 def test_validates_without_using_production_api_and_preserves_markup(self):
  with tempfile.TemporaryDirectory() as tmp:
   path=Path(tmp)/'input.json';item=self.sample();path.write_text(json.dumps({'schema_version':1,'entries':[item]}))
   with patch.object(batch.Client,'call',side_effect=AssertionError('No network on validation')):
    rows=batch.load_entries([path])
   self.assertEqual(rows[0]['data']['lines'],item['lines']);self.assertEqual(rows[0]['partner'],'woody')
 def test_bad_tags_and_duplicate_pairs_rejected_before_network(self):
  with tempfile.TemporaryDirectory() as tmp:
   path=Path(tmp)/'input.json';item=self.sample();item['lines'][0]['qwen_tts_text']='[happy]'+item['lines'][0]['text']
   path.write_text(json.dumps({'schema_version':1,'entries':[item]}))
   with self.assertRaises(Exception):batch.load_entries([path])
   item=self.sample();path.write_text(json.dumps({'schema_version':1,'entries':[item,item]}))
   with self.assertRaisesRegex(ValueError,'Duplicate'):batch.load_entries([path])
 def test_music_opener_can_be_imported_without_speaking_music_description(self):
  with tempfile.TemporaryDirectory() as tmp:
   path=Path(tmp)/'input.json';item=self.sample();item['source']='buzz-action-12'
   path.write_text(json.dumps({'schema_version':1,'entries':[item]}));rows=batch.load_entries([path])
   self.assertEqual(rows[0]['data']['lines'],item['lines'])

 def test_resume_after_all_drafts_imported_publishes_without_reimport(self):
  from unittest.mock import Mock
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);path=root/'input.json';item=self.sample();path.write_text(json.dumps({'schema_version':1,'entries':[item]}))
   rows=batch.load_entries([path]);folder=root/'state';folder.mkdir();progress=folder/'progress.json'
   progress.write_text(json.dumps({'plan_sha256':batch.digest(rows),'entries':{'buzz-action-01/woody':{'source':'buzz-action-01','partner':'woody','revision':1,'status':'failed'}},'started':0,'status':'needs_attention'}))
   calls=[]
   def api(path,data=None):
    calls.append(path)
    if path=='/api/catalog':return {'tts_models':[{'id':batch.MODEL,'role_ids':['buzz','woody']}]}
    if path.startswith('/api/workspace'):return {'draft':{'revision':1}}
    if path=='/api/tts':return {'duration_ms':1000,'cached':True}
    if path=='/api/publish':return {'version':50032}
    raise AssertionError(path)
   client=Mock();client.call.side_effect=api
   with patch.object(batch,'Client',return_value=client),patch.object(batch,'backup_database'),patch('sys.argv',['batch',str(path),'--output',str(folder),'--execute','--synthesize-partners','woody']):batch.main()
   saved=json.loads(progress.read_text());self.assertEqual(saved['status'],'completed')
   self.assertEqual(saved['entries']['buzz-action-01/woody']['publication']['version'],50032)
   self.assertNotIn('/api/draft',calls)
