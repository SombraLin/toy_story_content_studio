import json
import shutil
import subprocess
import unittest
from studio.core import ROOT


class MotionStyleSelectionTests(unittest.TestCase):
 def test_saved_strategy_survives_editor_and_filters_by_role(self):
  if not shutil.which('node'):self.skipTest('node required')
  code="const assert=require('node:assert/strict');const S={catalog:{motion_algorithms:"+json.dumps(json.loads((ROOT/'data/motion_algorithms.json').read_text())['algorithms'])+"}};\n"
  code+=(ROOT/'web/motion-style.js').read_text()
  code+=r'''
const arranged={type:'music',intensity:'intense',algorithm:'buzz_arrangement_d3',algorithm_version:'3.0.0',amplitude:1,pace:'normal',sync_offset_ms:0,encoding:'keyframes',arrangement:{mode:'manual',density:'spacious',accents_ms:[16100,32100],quiet_ranges:[{start_ms:20000,end_ms:24000,gain:.35}],audio_id:'a'.repeat(64),duration_ms:40000}};
assert.deepEqual(motionStyleForContext(arranged,'buzz'),arranged);
assert.deepEqual(motionStyleForContext(arranged,'woody'),arranged);
assert.equal(motionAlgorithms('buzz','solo','music').length,10);
assert.equal(motionAlgorithms('woody','solo','music').length,10);
assert.equal(motionAlgorithms('jessie','solo','music').length,10);
assert.equal(motionAlgorithms('rex','solo','music').length,10);
assert.equal(motionAlgorithms('alien','solo','music').length,10);
assert.equal(motionAlgorithms('lotso','solo','music').length,10);
assert.equal(motionAlgorithms('buzz','pair','music').length,0);
assert.equal(motionAlgorithms('buzz','solo','dialogue').length,0);
assert.deepEqual(motionStyleForContext({type:'music',intensity:'gentle'},'buzz'),{type:'music',intensity:'gentle'});
'''
  subprocess.run(['node','-e',code],check=True)
