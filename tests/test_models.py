import unittest
from unittest.mock import patch
from studio.core import available_models,dialogue_model,_model_cache
class ModelListTest(unittest.TestCase):
 def test_text_families_and_non_dialogue_exclusions(self):
  for name in ['qwen3.8-max','qwen3.8-flash','qwen3.8-max-0902','qwen3.8-27b','qwen3.8-2.4t-a95b','qwen3.7-plus','qwen3.5-plus','qwen-plus','qwen4.1-max']:
   self.assertTrue(dialogue_model(name),name)
  for name in ['qwen3.8-omni-flash','qwen3.8-omni-flash-realtime','qwen3.8-livetranslate-flash-realtime','qwen3.5-ocr','qwen3-coder-flash','qwen-audio-3.1-tts-flash','qwen3-vl-plus','cmaas-qwen3.8-flash',None]:
   self.assertFalse(dialogue_model(name),name)
 def test_provider_metadata_includes_new_versions_without_truncation(self):
  names=['qwen-plus','qwen3.8-max','qwen3.8-flash','qwen3.8-27b','qwen3.8-omni-flash']+[f'qwen-plus-2025-01-{d:02}' for d in range(1,29)]
  class Response:
   def __enter__(self):return self
   def __exit__(self,*a):pass
  before=dict(_model_cache)
  try:
   _model_cache.update(at=0,items=None)
   with patch('studio.core.provider_config',return_value={'api_key':'mock','base_url':'https://example.invalid','model':'qwen-plus'}),patch('urllib.request.urlopen',return_value=Response()),patch('studio.core.json.load',return_value={'data':[{'id':n} for n in names]}):
    found=[m['id'] for m in available_models()]
   self.assertEqual(found[0],'qwen-plus');self.assertEqual(found[1],'qwen3.8-27b');self.assertIn('qwen3.8-max',found);self.assertIn('qwen3.8-flash',found);self.assertNotIn('qwen3.8-omni-flash',found);self.assertGreater(len(found),24)
  finally:_model_cache.update(before)
if __name__=='__main__':unittest.main()
