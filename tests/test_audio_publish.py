import hashlib,json,subprocess,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from studio.audio_publish import normalize,measure

class AudioPublicationTest(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.source=self.root/'03_woody.mp3';self.ref=self.root/'reference.mp3';self.output=self.root/'output.mp3'
  self.source.write_bytes(b'original source');self.ref.write_bytes(b'original reference')
 def tearDown(self):self.tmp.cleanup()
 def data(self,i,tp=-1.5):return {'input_i':str(i),'input_tp':str(tp),'input_lra':'5.0','input_thresh':'-27.45','target_offset':'1.35'}
 def mocks(self,after):
  readings=[self.data(-14.55),self.data(-16.78)]+[self.data(i,tp) for i,tp in after]
  return patch('studio.audio_publish.measure',side_effect=readings),patch('studio.audio_publish._scan',return_value=self.data(-16.78)),patch('studio.audio_publish.subprocess.run')
 def test_dynamic_mp3_shortfall_is_corrected_without_reencoding_source(self):
  a,b,c=self.mocks([(-15.76,-1.65),(-15.30,-1.56)])
  with a,b,c as run:info=normalize(self.source,self.ref,self.output)
  self.assertEqual(len(info['attempts']),2);self.assertEqual(info['after_lufs'],-15.30)
  commands=[call.args[0] for call in run.call_args_list]
  for cmd in commands:self.assertEqual(cmd[cmd.index('-i')+1],str(self.source))
  self.assertIn('linear=true',commands[0][commands[0].index('-af')+1])
  self.assertIn('offset=2.5600:linear=false',commands[1][commands[1].index('-af')+1])
  self.assertTrue(self.output.exists());self.assertEqual(self.source.read_bytes(),b'original source')
 def test_peak_overshoot_reduces_render_ceiling_instead_of_relaxing_validation(self):
  a,b,c=self.mocks([(-14.55,.2),(-14.70,-1.60)])
  with a,b,c as run:info=normalize(self.source,self.ref,self.output)
  self.assertEqual(info['peak_ceiling_dbtp'],-2.7)
  self.assertLessEqual(info['after_true_peak_dbtp'],-.5)
 def test_loudness_shortfall_no_longer_blocks_peak_safe_publication(self):
  readings=[self.data(-14.55),self.data(-22)]+[self.data(-18,-1.6)]*3+[self.data(-17.4,-1.)]
  with patch('studio.audio_publish.measure',side_effect=readings),patch('studio.audio_publish._scan',return_value=self.data(-22)),patch('studio.audio_publish.subprocess.run'):
   info=normalize(self.source,self.ref,self.output)
  self.assertTrue(self.output.exists());self.assertFalse(info['loudness_matched'])
  self.assertIsNotNone(info['quality_warning']);self.assertLessEqual(info['after_true_peak_dbtp'],-.5)
  self.assertEqual(self.source.read_bytes(),b'original source')
  self.assertEqual(list(self.root.glob('.normalize-*')),[])
  self.assertEqual(list(self.root.glob('.gain-*')),[])
 def test_gain_correction_repairs_reported_compressed_shortfall(self):
  readings=[self.data(-13.56),self.data(-22)]+[self.data(-15.6,-2)]*3+[self.data(-13.56),self.data(-23)]+[self.data(-15.45,-2.19)]*3+[self.data(-14.26,-1)]
  with patch('studio.audio_publish.measure',side_effect=readings),patch('studio.audio_publish._scan',return_value=self.data(-22)),patch('studio.audio_publish.subprocess.run') as run:
   info=normalize(self.source,self.ref,self.output)
  self.assertTrue(info['loudness_matched']);self.assertIsNone(info['quality_warning'])
  self.assertEqual(info['after_lufs'],-14.26);self.assertEqual(info['after_true_peak_dbtp'],-1)
  gain_commands=[call.args[0] for call in run.call_args_list if 'volume=' in call.args[0][call.args[0].index('-af')+1]]
  self.assertIn('volume=1.1900dB',gain_commands[0])
  self.assertEqual(info['source_sha256'],hashlib.sha256(self.source.read_bytes()).hexdigest())
 def test_short_utterance_uses_remaining_headroom_after_first_correction(self):
  readings=[self.data(-13.56),self.data(-23)]+[self.data(-15.45,-2.19)]*3+[self.data(-14.74,-1.34),self.data(-14.39,-1.42)]
  with patch('studio.audio_publish.measure',side_effect=readings),patch('studio.audio_publish._scan',return_value=self.data(-23)),patch('studio.audio_publish.subprocess.run') as run:
   info=normalize(self.source,self.ref,self.output,allow_compression=False)
  self.assertTrue(info['loudness_matched']);self.assertEqual(info['after_lufs'],-14.39)
  commands=[call.args[0] for call in run.call_args_list][-2:]
  self.assertEqual(commands[0][commands[0].index('-i')+1],commands[1][commands[1].index('-i')+1])
  self.assertIn('volume=1.5300dB',commands[1])
 def test_unrepairable_unsafe_peak_preserves_existing_output(self):
  self.output.write_bytes(b'existing published output')
  readings=[self.data(-14),self.data(-22)]+[self.data(-18,1)]*3+[self.data(-18,1)]*3
  with patch('studio.audio_publish.measure',side_effect=readings),patch('studio.audio_publish._scan',return_value=self.data(-22)),patch('studio.audio_publish.subprocess.run'):
   with self.assertRaisesRegex(ValueError,'peak protection failed'):normalize(self.source,self.ref,self.output)
  self.assertEqual(self.output.read_bytes(),b'existing published output')
  self.assertEqual(list(self.root.glob('.gain-*')),[])
 def test_real_ffmpeg_output_meets_same_limits_and_preserves_source_hash(self):
  for path,volume in [(self.source,'0.1'),(self.ref,'1.0')]:
   subprocess.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','sine=frequency=440:duration=4','-af','volume='+volume,'-ar','24000',str(path)],check=True)
  before=hashlib.sha256(self.source.read_bytes()).hexdigest()
  info=normalize(self.source,self.ref,self.output);after=measure(self.output)
  self.assertLessEqual(abs(float(after['input_i'])-info['target_lufs']),1.)
  self.assertLessEqual(float(after['input_tp']),-.5)
  self.assertEqual(hashlib.sha256(self.source.read_bytes()).hexdigest(),before)
 def test_never_overwrite_original_source_or_reference(self):
  for path in [self.source,self.ref]:
   with self.assertRaises(ValueError):normalize(self.source,self.ref,path)

 def test_peak_limited_shortfall_uses_one_lossless_compressor_fallback(self):
  readings=[self.data(-13.62),self.data(-22.0)]+[self.data(-14.99,-1.15)]*3+[self.data(-13.62),self.data(-23.14),self.data(-14.34,-1.14)]
  with patch('studio.audio_publish.measure',side_effect=readings),patch('studio.audio_publish._scan',return_value=self.data(-22)),patch('studio.audio_publish.subprocess.run') as run:
   info=normalize(self.source,self.ref,self.output)
  self.assertEqual(info['source_sha256'],hashlib.sha256(b'original source').hexdigest())
  self.assertEqual(info['before_lufs'],-22.0);self.assertEqual(info['after_lufs'],-14.34)
  self.assertLessEqual(abs(info['after_lufs']-info['target_lufs']),1)
  self.assertEqual(info['preprocessing']['ratio'],4);self.assertEqual(len(info['attempts']),4)
  self.assertEqual(run.call_count,5);self.assertEqual(self.source.read_bytes(),b'original source')
  self.assertEqual(list(self.root.glob('.compress-*')),[])
 def test_compression_fallback_also_fixes_a_peak_overshoot(self):
  readings=[self.data(-14.46),self.data(-17.0)]+[self.data(-15.90,.09)]*3+[self.data(-14.46),self.data(-23),self.data(-15.16,-1.51)]
  with patch('studio.audio_publish.measure',side_effect=readings),patch('studio.audio_publish._scan',return_value=self.data(-17)),patch('studio.audio_publish.subprocess.run'):
   info=normalize(self.source,self.ref,self.output)
  self.assertLessEqual(abs(info['after_lufs']-info['target_lufs']),1)
  self.assertLessEqual(info['after_true_peak_dbtp'],-.5)
  self.assertIn('preprocessing',info)
 def test_peak_only_failure_with_acceptable_loudness_uses_bounded_fallback(self):
  # Actual failure shape: integrated loudness is within 1 LUFS, but MP3 true
  # peak overshoots. It must be corrected, never published with relaxed limits.
  readings=[self.data(-13.62),self.data(-14.22),self.data(-15.0,-1.69),self.data(-14.68,-1.33),self.data(-14.58,.75),self.data(-13.62),self.data(-24),self.data(-14.0,-1.47)]
  with patch('studio.audio_publish.measure',side_effect=readings),patch('studio.audio_publish._scan',return_value=self.data(-14.22)),patch('studio.audio_publish.subprocess.run'):
   info=normalize(self.source,self.ref,self.output)
  self.assertEqual(len(info['attempts']),4)
  self.assertEqual(info['after_lufs'],-14.0);self.assertEqual(info['after_true_peak_dbtp'],-1.47)
  self.assertEqual(info['source_sha256'],hashlib.sha256(b'original source').hexdigest())
