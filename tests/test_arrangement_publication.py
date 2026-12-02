import hashlib
import json
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from studio.core import Studio,ROOT,Problem
from studio.custom import Custom
from studio.publication import Publisher
from studio.free_content import FreeContent
from studio.app_content import AppContent
from studio.motion_library import normalize_style


class ArrangementPublicationTests(unittest.TestCase):
 def test_generic_manual_plan_publish_edit_regenerate_and_keep_source(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);clip=root/'music.wav'
   subprocess.run(['ffmpeg','-v','error','-y','-f','lavfi','-i',r'aevalsrc=0.6*sin(2*PI*120*t)*lt(mod(t\,0.5)\,0.09):s=8000:d=12',str(clip)],check=True)
   studio=Studio(root/'data');publisher=Publisher(studio);custom=Custom(studio,publisher);a=custom.upload(clip.read_bytes())
   data={'performance_mode':'solo','main_role':'buzz','title':'另一首音乐','motion_style':{'type':'music','intensity':'natural'},'lines':[{'speaker_id':'buzz','audio_source':'upload','audio_asset_id':a['fingerprint']}]}
   def wait():
    for _ in range(1000):
     if not custom.lock.locked():return
     time.sleep(.02)
    self.fail('worker timeout')
   w=custom.save(None,0,data);custom.start(w['id'],w['revision'],None,None);wait();w=custom.get(w['id']);self.assertEqual(w['status'],'ready',w)
   custom.start(w['id'],w['revision'],None,None,True);wait()
   with studio.connect() as c:source=dict(c.execute('SELECT * FROM custom_free_contents').fetchone())
   plan={'mode':'manual','density':'spacious','accents_ms':[4000,10000],'quiet_ranges':[{'start_ms':6000,'end_ms':8000,'gain':.35}]};(root/'plan.json').write_text(json.dumps(plan))
   command=[sys.executable,'-m','scripts.publish_arranged_content','--data-dir',str(studio.data_dir),'--source-content-id',source['content_id'],'--output-dir',str(root/'bundle'),'--plan-file',str(root/'plan.json')]
   subprocess.run(command,cwd=ROOT,capture_output=True,check=True)
   with studio.connect() as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM custom_free_contents').fetchone()[0],1)
   subprocess.run(command+['--publish'],cwd=ROOT,capture_output=True,check=True)
   report=json.loads((root/'bundle/report.json').read_text());self.assertTrue(report['published']);self.assertEqual(report['impact_times_ms'],[4000,10000])
   new=custom.get(report['work_id']);self.assertEqual(new['status'],'published');self.assertEqual(new['data']['motion_style']['arrangement']['accents_ms'],[4000,10000]);self.assertEqual(new['data']['motion_style']['arrangement']['audio_id'],a['fingerprint'])
   free=FreeContent(studio,AppContent(studio));self.assertEqual(len(free.catalog('MINI-BUZZ')),2)
   item=next(r for r in free.catalog('MINI-BUZZ') if r['content_id']==report['content_id']);folder,meta=free.material(item)
   self.assertEqual(hashlib.sha256((folder/'audio.mp3').read_bytes()).hexdigest(),report['audio_sha256'])
   subprocess.run(command+['--publish'],cwd=ROOT,capture_output=True,check=True)
   with studio.connect() as c:
    self.assertEqual(c.execute('SELECT COUNT(*) FROM custom_free_contents').fetchone()[0],2);self.assertEqual(dict(c.execute('SELECT * FROM custom_free_contents WHERE content_id=?',(source['content_id'],)).fetchone()),source)
   # A subsequent workbench regeneration retains marks, quiet regions and audio binding.
   custom.start(new['id'],new['revision'],None,None);wait();new=custom.get(new['id']);self.assertEqual(new['status'],'ready',new)
   self.assertEqual(new['motions'][0]['diagnostics']['impact_times_ms'],[4000,10000]);self.assertEqual(new['motions'][0]['diagnostics']['arrangement_origin'],'manual')
   # Empty manual drafts don't start a worker or call a model.
   data['motion_style']=normalize_style({'type':'music','intensity':'intense','algorithm':'buzz_arrangement_d','arrangement':{'mode':'manual'}},'buzz')
   empty=custom.save(None,0,data)
   with self.assertRaises(Problem):custom.start(empty['id'],empty['revision'],None,None)
   self.assertFalse(custom.lock.locked());self.assertEqual(custom.get(empty['id'])['status'],'draft')
   # The new version publishes separately and survives normal regeneration.
   subprocess.run(command+['--algorithm','buzz_arrangement_d2','--publish'],cwd=ROOT,capture_output=True,check=True)
   d2report=json.loads((root/'bundle/report.json').read_text());self.assertNotEqual(d2report['content_id'],report['content_id'])
   self.assertIn('D2',d2report['title']);d2work=custom.get(d2report['work_id']);self.assertEqual(d2work['data']['motion_style']['algorithm'],'buzz_arrangement_d2')
   self.assertTrue(all(x['direction']=='downstroke' for x in d2work['motions'][0]['diagnostics']['impact_motion']))
   custom.start(d2work['id'],d2work['revision'],None,None);wait();d2work=custom.get(d2work['id']);self.assertEqual(d2work['status'],'ready',d2work)
   self.assertTrue(all(x['direction']=='downstroke' for x in d2work['motions'][0]['diagnostics']['impact_motion']))
   with studio.connect() as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM custom_free_contents').fetchone()[0],3)
   data['lines']*=2
   with self.assertRaises(Problem):custom.save(None,0,data)


if __name__=='__main__':unittest.main()
