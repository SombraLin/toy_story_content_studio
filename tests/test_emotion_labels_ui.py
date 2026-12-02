import json,shutil,subprocess,unittest
from studio.core import ROOT
from studio.tts_markup import EMOTION_LABELS

class EmotionLabelUITest(unittest.TestCase):
 def test_full_localized_labels_with_or_without_catalog_metadata(self):
  if not shutil.which('node'):self.skipTest('node is required')
  source=(ROOT/'web/app.js').read_text()
  code=source[source.index('const emotionNames='):source.index('function el(')]
  code='const assert=require("node:assert/strict");let S={catalog:null};'+code
  code+='\nconst expected='+json.dumps(EMOTION_LABELS,ensure_ascii=False)+';'
  code+='''
  for(const catalog of [null,{}, {emotion_labels:{}}, {emotion_labels:{sad:''}}]){
   S.catalog=catalog;
   for(const [value,label] of Object.entries(expected))assert.equal(emotionLabel(value),label);
  }
  S.catalog={emotion_labels:{sad:'悲伤（服务端名称）'}};assert.equal(emotionLabel('sad'),'悲伤（服务端名称）');
  assert.equal(emotionLabel('future-tag'),'future-tag');assert.equal(emotionLabel(''),'自然');
  '''
  subprocess.run(['node','-e',code],check=True)
 def test_html_loads_versioned_frontend_resources(self):
  html=(ROOT/'web/index.html').read_text()
  self.assertIn('src="app.js?v=',html);self.assertIn('href="style.css?v=',html)
