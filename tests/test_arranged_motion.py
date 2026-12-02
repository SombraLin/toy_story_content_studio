import copy
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from studio.arrangement_plan import normalize_arrangement,validate_duration,resolve_plan,automatic_plan,reviewed_plans
from studio.arranged_motion import build_trajectory,generate_arranged_motion,quiet_gain
from studio.core import Problem
from studio.doll_motion import generate_doll_motion
from studio.motion_library import normalize_style
from studio.woody_speech_motion import load_speech_catalog,_validate


def style(plan=None,**extra):
 from studio.arrangement_plan import normalize_arrangement
 d={'type':'music','intensity':'intense','algorithm':'buzz_arrangement_d','algorithm_version':'1.0.0','amplitude':1.0,'pace':'normal','sync_offset_ms':0,'encoding':'keyframes',**extra}
 if plan is not None:d['arrangement']=normalize_arrangement(plan)
 return d


def analysis(duration=121400):
 return {'beats':[i*.5 for i in range(duration//500+2)],'bpm':120.,'reliable':True,'confidence':1.,'beat_count':duration//500,'energy':[1.]*(duration//20+1),'active':[1.]*(duration//20+1),'silence':False,'analysis_hop_ms':20}


def gravity():return copy.deepcopy(reviewed_plans()[0]['plan'])


class ArrangementPlanTests(unittest.TestCase):
 def test_manual_validation_and_audio_binding(self):
  p=normalize_arrangement(gravity());validate_duration(p,121400)
  for override in [{'accents_ms':[16100,16100]},{'accents_ms':[16100,18000]},{'accents_ms':[float('nan')]},{'quiet_ranges':[{'start_ms':15000,'end_ms':17000}]},{'quiet_ranges':[{'start_ms':80000,'end_ms':94000,'gain':True}]},{'audio_id':'bad'},{'mode':'auto'},{'extra':1}]:
   with self.subTest(override=override),self.assertRaises(Problem):normalize_arrangement({**gravity(),**override})
  with self.assertRaises(Problem):validate_duration(p,100000)
  with self.assertRaises(Problem):validate_duration({**p,'audio_id':'a'*64},121400,'b'*64)
  # Empty manual marks may be saved as a draft, but cannot be generated.
  empty=normalize_arrangement({'mode':'manual'})
  with self.assertRaises(Problem):validate_duration(empty,12000)
 def test_reviewed_audio_is_not_matched_by_title_or_duration_alone(self):
  with tempfile.TemporaryDirectory() as tmp:
   path=Path(tmp)/'Gravity_Unbound.mp3';path.write_bytes(b'other music')
   p,origin,_=resolve_plan(path,121400,{},analysis(),None)
   self.assertEqual(origin,'automatic_candidates');self.assertFalse(p['accents_ms'])
   known=reviewed_plans()[0]['input_audio_ids'][0]
   p,origin,_=resolve_plan(path,121400,{},analysis(),known)
   self.assertTrue(origin.startswith('reviewed_audio:'));self.assertEqual(p['accents_ms'],gravity()['accents_ms'])
   p,origin,_=resolve_plan(path,60000,{},analysis(60000),known)
   self.assertEqual(origin,'automatic_candidates')
 def test_other_music_proposals_follow_its_structure_and_low_energy(self):
  def sample(shift):
   n=4000;features=[];rms=[]
   for i in range(n):
    t=i*.02-shift
    state=0 if t<10 else 1 if t<28 else 2 if t<50 else 3
    features.append([state*1.2]*8);rms.append(.04 if state==0 else .14 if state==1 else .18 if state==2 else .22)
   return {**analysis(80000),'timbre_features':features,'rms_envelope':rms,'onset_envelope':[1. if i%25==0 else 0. for i in range(n)]}
  p,_=automatic_plan(sample(0),80000,'spacious');p2,_=automatic_plan(sample(4),80000,'spacious')
  self.assertTrue(p['accents_ms']);self.assertTrue(p2['accents_ms'])
  self.assertTrue(any(abs(t-10000)<1500 for t in p['accents_ms']))
  self.assertTrue(any(abs(t-14000)<1500 for t in p2['accents_ms']))
  self.assertNotEqual(p['accents_ms'],p2['accents_ms'])
  a=sample(0);a['rms_envelope'][2000:2600]=[.03]*600
  p,_=automatic_plan(a,80000,'spacious')
  self.assertTrue(any(r['start_ms']<=41000 and r['end_ms']>=51000 for r in p['quiet_ranges']))
  self.assertTrue(all(not any(r['start_ms']<=t<r['end_ms'] for r in p['quiet_ranges']) for t in p['accents_ms']))


class ArrangedMotionTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.tmp=tempfile.TemporaryDirectory();cls.path=Path(cls.tmp.name)/'audio.wav'
  subprocess.run(['ffmpeg','-v','error','-y','-f','lavfi','-i',r'aevalsrc=0.6*sin(2*PI*120*t)*lt(mod(t\,0.5)\,0.09):s=8000:d=12',str(cls.path)],check=True)
 @classmethod
 def tearDownClass(cls):cls.tmp.cleanup()
 def test_confirmed_timeline_has_slow_intro_five_hits_rest_and_slow_outro(self):
  q,segments,_=build_trajectory(121400,analysis(),style(),gravity())
  impacts=[s for s in segments if s['kind']=='impact']
  self.assertEqual([s['end_tick']*50 for s in impacts],[16100,32100,48900,96100,107600])
  self.assertEqual(segments[0]['kind'],'intro_prepare');self.assertEqual(segments[0]['end_tick']*50,15100)
  self.assertFalse(any(s['kind']=='accompany' and s['start_tick']<322 for s in segments))
  self.assertEqual(segments[-1]['kind'],'outro');self.assertEqual(segments[-1]['start_tick']*50,107850)
  self.assertGreater(sum((s['end_tick']-s['start_tick'])*50 for s in segments if s['kind']=='rest'),25000)
  self.assertTrue(all(min(s['joint_scales'])>.99 for s in segments))
  for j in range(4):
   # The final section only returns toward rest, with no periodic nod or arm layer.
   distances=[abs(row[j]-q[-1][j]) for row in q[2157:]]
   self.assertTrue(all(b<=a+1e-8 for a,b in zip(distances,distances[1:])))
  # A deliberate hold between accompaniment groups contains no hidden head oscillation.
  rests=[s for s in segments if s['kind']=='rest' and s['end_tick']-s['start_tick']>20]
  self.assertTrue(rests)
  for s in rests:self.assertEqual(len(set(q[s['start_tick']:s['end_tick']+1])),1)
 def test_quiet_region_reduces_accompaniment_without_shifting_impacts(self):
  p=gravity();q,s,_=build_trajectory(121400,analysis(),style(),p)
  p['quiet_ranges']=[];full,_,_=build_trajectory(121400,analysis(),style(),p)
  base=(144,144,64,90)
  for i in range(1620,1860):
   if any(x['kind']=='accompany' and x['start_tick']<=i<=x['end_tick'] for x in s):
    for j in range(4):self.assertAlmostEqual(q[i][j]-base[j],.35*(full[i][j]-base[j]),places=7)
  self.assertAlmostEqual(quiet_gain(80000,gravity()['quiet_ranges']),.35)
 def test_no_confident_beat_disables_groups_and_no_accents_stays_slow(self):
  a=analysis();a['reliable']=False
  _,s,_=build_trajectory(121400,a,style(),gravity())
  self.assertFalse(any(x['kind']=='accompany' for x in s));self.assertEqual(sum(x['kind']=='impact' for x in s),5)
  p={**gravity(),'accents_ms':[],'quiet_ranges':[]}
  _,s,_=build_trajectory(12000,analysis(12000),style(),p)
  self.assertFalse(any(x['kind'] in ('impact','accompany') for x in s))
 def test_protocol_compression_reconstruction_and_shift_all_events(self):
  p={'mode':'manual','accents_ms':[4000,10000],'quiet_ranges':[],'density':'spacious'}
  dense,_=generate_arranged_motion(self.path,12000,style(p,encoding='dense'),_analysis=analysis(12000))
  compact,d=generate_arranged_motion(self.path,12000,style(p),audio_code=0x0201,_analysis=analysis(12000))
  self.assertLess(len(compact),len(dense));self.assertEqual(compact[57:59],bytes([2,1]))
  cat=load_speech_catalog('buzz');steps=[(tuple(compact[i+7:i+55]),compact[i+55],compact[i+56]) for i in range(0,len(compact),59)];_validate(steps,cat,240)
  original=[cat.stand_joints[:4]]+[tuple(dense[i+7:i+11]) for i in range(0,len(dense),59)];previous=original[0];cursor=0
  for q,ticks,_ in steps:
   for k in range(1,ticks+1):self.assertLessEqual(max(abs(previous[j]+(q[j]-previous[j])*k/ticks-original[cursor+k][j]) for j in range(4)),1+1e-8)
   cursor+=ticks;previous=q
  self.assertEqual(d['impact_times_ms'],[4000,10000])
  _,shift=generate_arranged_motion(self.path,12000,style(p,sync_offset_ms=-100),_analysis=analysis(12000))
  self.assertEqual(shift['impact_times_ms'],[3900,9900])
 def test_late_hit_keeps_its_time_and_closes_safely_with_local_reduction(self):
  p={'mode':'manual','accents_ms':[1000,11000],'quiet_ranges':[],'density':'spacious'}
  raw,d=generate_arranged_motion(self.path,12000,style(p),_analysis=analysis(12000))
  self.assertEqual(d['impact_times_ms'],[1000,11000]);self.assertTrue(d['local_reduced_segments'])
  self.assertEqual(raw[-52:-4],bytes(load_speech_catalog('buzz').stand_joints))

 def test_automatic_analysis_of_another_track_finds_its_own_entries(self):
  other=Path(self.tmp.name)/'different_music.wav'
  expr=r'aevalsrc=if(lt(t\,10)\,0.08*sin(2*PI*1600*t)\,if(lt(t\,24)\,0.5*sin(2*PI*120*t)\,if(lt(t\,30)\,0.08*sin(2*PI*1600*t)\,0.5*sin(2*PI*440*t))))*(0.4+0.6*lt(mod(t\,0.5)\,0.15)):s=8000:d=48'
  subprocess.run(['ffmpeg','-v','error','-y','-f','lavfi','-i',expr,str(other)],check=True)
  _,d=generate_doll_motion(other,48000,role='buzz',motion_type='music',intensity='intense',motion_style=style(algorithm='buzz_arrangement_d3',algorithm_version='3.0.0'))
  times=d['arrangement_plan']['accents_ms']
  self.assertEqual(d['arrangement_origin'],'automatic_candidates')
  self.assertTrue(any(abs(t-10000)<1500 for t in times),times)
  self.assertTrue(any(abs(t-30000)<1500 for t in times),times)
  self.assertTrue(any(r['start_ms']<25000 and r['end_ms']>29000 for r in d['arrangement_plan']['quiet_ranges']))

 def test_regular_pulses_do_not_become_many_automatic_major_hits(self):
  raw,d=generate_doll_motion(self.path,12000,role='buzz',motion_type='music',intensity='intense',motion_style=style(algorithm='buzz_arrangement_d3',algorithm_version='3.0.0'))
  self.assertLessEqual(len(d['impact_times_ms']),1)
  self.assertEqual(d['arrangement_origin'],'automatic_candidates')
  self.assertLess(len(raw),512*1024)


if __name__=='__main__':unittest.main()
