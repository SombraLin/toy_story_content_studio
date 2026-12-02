"""Actual ffmpeg role composition, with exact silence and sample placement."""
import hashlib,json,subprocess,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from studio.role_tracks import RoleTracks
class RoleTrackTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.pack=self.root/'packs/v60000';folder=self.pack/'wb_greeting_01';folder.mkdir(parents=True)
  rows=[]
  for i,(role,group,offset,duration) in enumerate([('woody',1,0,.6),('buzz',2,0,.7),('woody',3,0,.5),('buzz',3,100,.6)],1):
   path=folder/f'{i:02d}_{role}.mp3'
   subprocess.run(['ffmpeg','-v','error','-y','-f','lavfi','-i',f'sine=frequency={300+i*100}:sample_rate=24000:duration={duration}','-c:a','libmp3lame','-b:a','96k',str(path)],check=True)
   raw=path.read_bytes();rows.append({'index':i,'speaker_id':role,'sync_group':group,'start_offset_ms':offset,'file':'wb_greeting_01/'+path.name,'bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest()})
  self.manifest={'kind':'custom_content','version':60000,'scripts':[{'id':'wb_greeting_01','performance_mode':'pair','timing_mode':'sync_groups_v1','lines':rows}]}
  (self.pack/'manifest.json').write_text(json.dumps(self.manifest));self.builder=RoleTracks(self.root/'tracks')
 def tearDown(self):self.tmp.cleanup()
 def test_two_equal_tracks_correct_silence_and_overlap(self):
  directory,meta=self.builder.ensure(self.pack.parent,60000)
  a=meta['woody'];b=meta['buzz'];self.assertEqual(a['frames'],b['frames']);self.assertEqual(a['layout_sha256'],b['layout_sha256'])
  for role,other in [('woody','buzz'),('buzz','woody')]:
   raw=(directory/f'{role}.mp3').read_bytes();self.assertEqual(len(raw),meta[role]['bytes']);self.assertEqual(hashlib.sha256(raw).hexdigest(),meta[role]['sha256']);self.assertEqual(meta[role]['codec'],'mp3')
   decoded=subprocess.run(['ffmpeg','-v','error','-i',str(directory/f'{role}.mp3'),'-ac','1','-ar','16000','-f','s16le','pipe:1'],check=True,capture_output=True).stdout
   import array
   samples=array.array('h',decoded)
   self.assertLess(abs(len(samples)-a['frames']),2500) # MP3 encoder/decoder padding
   for isolated in (0,1):
    at=a['starts'][isolated]+2400;end=a['starts'][isolated]+a['lengths'][isolated]-1200
    energy=sum(abs(x) for x in samples[at:end])/max(1,end-at)
    if self.manifest['scripts'][0]['lines'][isolated]['speaker_id']==role:self.assertGreater(energy,100)
    else:self.assertLess(energy,5)
   payload,kind=self.builder.asset(self.pack.parent,60000,1,role,True);self.assertEqual(payload,raw);self.assertEqual(kind,'audio/mpeg')
  self.assertEqual(len((directory/'woody.mp3').read_bytes()),len((directory/'buzz.mp3').read_bytes()))
  self.assertEqual(a['starts'][3]-a['starts'][2],1600)
  with patch('studio.role_tracks.subprocess.run',side_effect=AssertionError('must reuse derived cache')):self.assertEqual(self.builder.ensure(self.pack.parent,60000)[0],directory)
 def test_source_integrity_and_path_rejection(self):
  self.manifest['scripts'][0]['lines'][0]['file']='../../private.mp3';(self.pack/'manifest.json').write_text(json.dumps(self.manifest))
  with self.assertRaises(ValueError):self.builder.ensure(self.pack.parent,60000)
 def test_not_solo_or_serial(self):
  self.manifest['scripts'][0]['performance_mode']='solo';(self.pack/'manifest.json').write_text(json.dumps(self.manifest))
  with self.assertRaises(ValueError):self.builder.ensure(self.pack.parent,60000)
if __name__=='__main__':unittest.main()
