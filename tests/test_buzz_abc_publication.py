import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from studio.core import Studio,ROOT
from studio.custom import Custom
from studio.publication import Publisher
from studio.motion_library import normalize_style
from studio.free_content import FreeContent
from studio.app_content import AppContent


class BuzzABCReleaseTests(unittest.TestCase):
 def test_preflight_publication_regeneration_and_idempotency(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);audio=root/'source.wav'
   subprocess.run(['ffmpeg','-v','error','-y','-f','lavfi','-i',r'aevalsrc=0.6*sin(2*PI*120*t)*lt(mod(t\,0.5)\,0.09):s=8000:d=12',str(audio)],check=True)
   studio=Studio(root/'data');publisher=Publisher(studio);custom=Custom(studio,publisher)
   asset=custom.upload(audio.read_bytes())
   data={'performance_mode':'solo','main_role':'buzz','title':'Gravity_Unbound fixture','motion_style':{'type':'music','intensity':'natural'},'lines':[{'speaker_id':'buzz','audio_source':'upload','audio_asset_id':asset['fingerprint']}]}
   w=custom.save(None,0,data)
   def wait():
    for _ in range(1000):
     if not custom.lock.locked():return
     time.sleep(.02)
    self.fail('worker timeout')
   custom.start(w['id'],w['revision'],None,None);wait();w=custom.get(w['id']);self.assertEqual(w['status'],'ready',w)
   custom.start(w['id'],w['revision'],None,None,True);wait();w=custom.get(w['id']);self.assertEqual(w['status'],'published',w)
   with studio.connect() as c:source=dict(c.execute('SELECT * FROM custom_free_contents').fetchone())
   command=[sys.executable,'-m','scripts.publish_buzz_abc','--data-dir',str(studio.data_dir),'--source-content-id',source['content_id'],'--output-dir',str(root/'bundle')]
   subprocess.run(command,cwd=ROOT,capture_output=True,check=True)
   with studio.connect() as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM custom_free_contents').fetchone()[0],1)
   subprocess.run(command+['--publish'],cwd=ROOT,capture_output=True,check=True)
   report=json.loads((root/'bundle/report.json').read_text());self.assertTrue(report['published']);self.assertEqual(len(report['candidates']),3)
   free=FreeContent(studio,AppContent(studio));self.assertEqual(len(free.catalog('MINI-BUZZ')),4)
   hashes=[]
   for rec in report['candidates']:
    work=custom.get(rec['work_id']);self.assertEqual(work['status'],'published');self.assertEqual(normalize_style(work['data']['motion_style'],'buzz')['algorithm'],'buzz_beat_'+rec['variant'].lower())
    with studio.connect() as c:row=dict(c.execute('SELECT * FROM custom_free_contents WHERE content_id=?',(rec['content_id'],)).fetchone())
    self.assertEqual(custom.motion_preview(rec['work_id'],1)['points'][0],[0,173,173,60,90])
    hashes.append(json.loads(row['meta'])['action']['sha256']);self.assertEqual(hashlib.sha256((Path(row['folder'])/'audio.mp3').read_bytes()).hexdigest(),report['audio_sha256'])
   self.assertEqual(len(set(hashes)),3)
   subprocess.run(command+['--publish'],cwd=ROOT,capture_output=True,check=True)
   with studio.connect() as c:
    self.assertEqual(c.execute('SELECT COUNT(*) FROM custom_free_contents').fetchone()[0],4)
    self.assertEqual(dict(c.execute('SELECT * FROM custom_free_contents WHERE content_id=?',(source['content_id'],)).fetchone()),source)
   # The saved choice goes through the normal workbench generator too.
   candidate=custom.get(report['candidates'][1]['work_id']);custom.start(candidate['id'],candidate['revision'],None,None);wait()
   candidate=custom.get(candidate['id']);self.assertEqual(candidate['status'],'ready',candidate)
   self.assertEqual(candidate['motions'][0]['diagnostics']['algorithm'],'buzz_beat_b')


if __name__=='__main__':unittest.main()
