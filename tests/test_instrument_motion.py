"""Instrument binding, channel mapping, safe trajectories and work persistence."""
import json
import unittest
from unittest.mock import patch
from pathlib import Path
from studio.core import Problem
from studio.instrument_motion import instrument_options,normalize_instruments,playing_state,map_instrument_pose
from studio.dual_dance import generate_dual_dance_pair,_semantic_rig
from studio.debug_editor import profile
from studio.ws_bridge import parse_motion_frames
from tests import test_release_motion_editor as release_tests


class InstrumentMotionTests(unittest.TestCase):
 def test_accompaniment_preserves_beats_without_energy_double_time(self):
  from studio.dual_dance import _build_shared_beat_events
  beats=[.23+i*.86 for i in range(10)]
  analysis={'reliable':True,'bpm':69.8,'beats':beats}
  zones=[{'start_s':0.,'end_s':10.,'rate':2.0}]
  with patch('studio.dual_dance.analyze_beats',return_value=analysis),patch('studio.dual_dance.segment_tempo_zones',return_value=zones):
   dance,_=_build_shared_beat_events('/unused',10000)
   comp,_=_build_shared_beat_events('/unused',10000,accompaniment=True)
  self.assertGreater(len(dance),len(beats))
  self.assertEqual(comp,[(t,1.) for t in beats])
 def test_slow_fallback_does_not_jump_from_60_to_108_bpm(self):
  from studio.dual_dance import _build_shared_beat_events
  with patch('studio.dual_dance.analyze_beats',return_value={'reliable':False,'bpm':60,'beats':[]}):
   events,_=_build_shared_beat_events('/unused',10000,accompaniment=True)
  self.assertAlmostEqual(events[1][0]-events[0][0],1.)
 def test_role_bound_defaults_and_capabilities(self):
  self.assertEqual(normalize_instruments(None,'buzz','woody'),{'buzz':'melodica','woody':'banjo'})
  self.assertEqual({i['id'] for i in instrument_options('rex')},{'drums','piano'})
  for value in ({'woody':'unknown'},{'eve':'piano'},{'woody':[]},[]):
   with self.assertRaises(Problem):normalize_instruments(value,'woody','buzz')
  with self.assertRaises(Problem):normalize_instruments({'rex':'violin'},'rex','buzz')
 def test_jessie_mapping_and_face_channels_are_preserved(self):
  rig=_semantic_rig('jessie');p0=map_instrument_pose(rig,playing_state('melodica',0));p1=map_instrument_pose(rig,playing_state('melodica',1))
  self.assertEqual((p0[0],p0[2]),(p1[0],p1[2]));self.assertGreater(p0[0],80);self.assertLessEqual(p0[3],60)
  for role,index in [('lotso',0),('alien',1)]:
   rig=_semantic_rig(role);pose=map_instrument_pose(rig,playing_state('drums',0));self.assertEqual(pose[index],rig['stand_4'][index])
 def test_all_instruments_have_distinct_safe_clock_aligned_motion(self):
  events=[(i*.5,1.) for i in range(1,15)]
  segments=[{'start_ms':0,'end_ms':8000,'focus':'both','label':'合奏'}]
  with patch('studio.dual_dance._build_shared_beat_events',return_value=(events,{'reliable':False,'bpm':120})):
   for role in ['woody','buzz','jessie','eve','lotso','alien','rex']:
    hashes=set()
    for option in instrument_options(role):
     inst=option['id'];other='buzz' if role!='buzz' else 'woody'
     a,b,diag=generate_dual_dance_pair(Path('/unused'),8000,role,other,focus_segments=segments,algorithm='dual_accompaniment',instruments={role:inst,other:'piano'})
     hashes.add(a);self.assertEqual(diag['instruments'][role],inst)
     for did,raw in [(diag['main_doll_id'],a),(diag['partner_doll_id'],b)]:
      cfg=profile(did);prev=cfg['stand'];frames=parse_motion_frames(raw);self.assertEqual(sum(f['duration_ms'] for f in frames),8000);self.assertEqual(frames[-1]['joints'],cfg['stand'])
      for f in frames:
       for j,v in enumerate(f['joints']):
        self.assertTrue(cfg['limits'][j][0]<=v<=cfg['limits'][j][1],(role,inst,j,v))
        self.assertLessEqual(abs(v-prev[j])*20/f['speed'],cfg['velocities'][j]+.01,(role,inst,j))
       prev=f['joints']
    self.assertEqual(len(hashes),len(instrument_options(role)),role)

class InstrumentPersistenceTests(release_tests.ReleaseMotionEditorTests):
 # Reuse the real authenticated HTTP fixture without repeating the inherited tests.
 def test_instrument_binding_save_generate_and_manifest(self):
  from studio.custom import Custom
  custom=self.server.custom
  asset=custom.upload((self.folder/'audio.mp3').read_bytes())
  data={'performance_mode':'pair','purpose':'content','main_role':'woody','partner':'buzz','title':'吉他与架子鼓','dual_algorithm':'dual_accompaniment','dual_instruments':{'woody':'guitar','buzz':'drums'},'lines':[{'speaker_id':'woody','audio_source':'upload','audio_asset_id':asset['fingerprint']}]}
  w=custom.save(None,0,data);self.assertEqual(w['data']['dual_instruments'],data['dual_instruments']);self.assertEqual(len(w['dual_instrument_options']['woody']),6)
  code,result=self.request('/api/custom/dual-focus',{'id':w['id'],'revision':w['revision'],'dual_instruments':{'woody':'violin','buzz':'piano'},'auto_prepare':False});self.assertEqual(code,200,result);self.assertEqual(result['status'],'draft');self.assertEqual(result['data']['dual_instruments']['woody'],'violin')
  code,result=self.request('/api/custom/dual-focus',{'id':w['id'],'revision':result['revision'],'dual_instruments':{'woody':'bad','buzz':'piano'},'auto_prepare':False});self.assertEqual(code,400)
  current=custom.get(w['id']);self.assertEqual(current['data']['dual_instruments']['woody'],'violin')
  custom.start(w['id'],current['revision'],'upload',1.)
  import time
  for _ in range(500):
   if not custom.lock.locked():break
   time.sleep(.02)
  ready=custom.get(w['id']);self.assertEqual(ready['status'],'ready',ready.get('error'));self.assertEqual(ready['pair_manifest']['instruments'],{'woody':'violin','buzz':'piano'});self.assertIn('小提琴×钢琴',ready['pair_manifest']['algorithm_name'])
  custom.start(w['id'],ready['revision'],None,None,True)
  for _ in range(500):
   if not custom.lock.locked():break
   time.sleep(.02)
  published=custom.get(w['id']);self.assertEqual(published['status'],'published',published.get('error'))
  with self.studio.connect() as c:meta=json.loads(c.execute('SELECT meta FROM custom_pair_free_contents WHERE work_id=?',(w['id'],)).fetchone()[0])
  self.assertEqual(meta['instruments'],{'woody':'violin','buzz':'piano'})

 def test_browser_selects_each_roles_instrument_before_generation(self):
  from playwright.sync_api import sync_playwright,expect
  custom=self.server.custom;asset=custom.upload((self.folder/'audio.mp3').read_bytes())
  w=custom.save(None,0,{'performance_mode':'pair','main_role':'woody','partner':'buzz','purpose':'content','title':'乐器选择测试','dual_algorithm':'dual_accompaniment','lines':[{'speaker_id':'woody','audio_source':'upload','audio_asset_id':asset['fingerprint']}]})
  self.server.publisher.rpc=lambda q:{'contents':[],'errors':[]}
  with sync_playwright() as pw:
   browser=pw.chromium.launch(executable_path='/usr/bin/google-chrome',headless=True,args=['--no-sandbox']);context=browser.new_context(viewport={'width':1400,'height':1000});context.add_cookies([{'name':'studio_session','value':self.cookie,'url':self.base}]);page=context.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
   page.goto(self.base+'/index.html#custom');page.locator('#customStudio').wait_for(state='visible');page.evaluate('(w)=>{C.importedWorks=[w];renderCurrentImportWorks();}',w)
   woody=page.locator('[data-instrument-role="woody"]');buzz=page.locator('[data-instrument-role="buzz"]');expect(woody).to_have_value('banjo');expect(buzz).to_have_value('melodica')
   woody.select_option('guitar');expect(page.locator('#toast')).to_contain_text('角色乐器已保存');expect(woody).to_have_value('guitar');expect(buzz).to_be_enabled();buzz.select_option('drums');expect(buzz).to_have_value('drums');expect(page.locator('#customWorks')).to_contain_text('架子鼓');expect(buzz).to_be_enabled()
   saved=custom.get(w['id']);self.assertEqual(saved['data']['dual_instruments'],{'woody':'guitar','buzz':'drums'});self.assertEqual(saved['status'],'draft');self.assertIsNone(saved['job_id'])
   page.screenshot(path='/tmp/dual-instrument-selection.png',full_page=True);browser.close();self.assertFalse(errors,errors)

# Only the extra persistence test is needed from this inherited fixture.
for _name in list(release_tests.ReleaseMotionEditorTests.__dict__):
 if _name.startswith('test_'):setattr(InstrumentPersistenceTests,_name,None)
