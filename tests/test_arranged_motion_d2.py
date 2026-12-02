import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from studio.arranged_motion import build_trajectory,generate_arranged_motion
from studio.woody_speech_motion import load_speech_catalog,_validate
from tests.test_arranged_motion import style,gravity,analysis


def d2(plan=None,**extra):return style(plan,algorithm='buzz_arrangement_d2',**extra)


class MultistageDownstrokeTests(unittest.TestCase):
 def test_intro_traverses_distinct_slow_poses_and_every_accent_is_a_downstroke(self):
  q,s,_=build_trajectory(121400,analysis(),d2(),gravity())
  intro=[x for x in s if x['kind']=='intro_prepare'];hits=[x for x in s if x['kind']=='impact'];prepare=[x for x in s if x['kind']=='prepare']
  self.assertEqual(len(intro),4);self.assertEqual(intro[-1]['end_tick']*50,15300)
  self.assertEqual([x['to'][:2] for x in intro],[(118.,154.),(82.,126.),(122.,78.),(32.,32.)])
  self.assertGreater(max(p[0] for p in q[:307])-min(p[0] for p in q[:307]),120)
  self.assertTrue(all(x['speed_ratio']==.35 for x in intro))
  self.assertEqual([x['end_tick']*50 for x in hits],gravity()['accents_ms'])
  for h in hits:
   self.assertEqual(h['from'][:2],(32.,32.))
   self.assertTrue(all(b>a+50 for a,b in zip(h['from'][:2],h['to'][:2])))
   self.assertLess(h['to'][2],h['from'][2]-40)
  # Post-intro preparations glide smoothly (~1.0s at 0.75x speed) right before the fast downstroke.
  self.assertEqual(len(prepare),4)
  self.assertTrue(all(x['speed_ratio']==.75 and x['to'][:2]==(32.,32.) and 15<=x['end_tick']-x['start_tick']<=95 for x in prepare))
  self.assertTrue(all(min(x['joint_scales'])>.99 for x in s))
 def test_two_repeat_pulses_then_change_motif_and_keep_rests(self):
  _,s,_=build_trajectory(121400,analysis(),d2(),gravity())
  pulses=[x for x in s if x.get('part')=='pulse']
  self.assertGreaterEqual(len(pulses),6)
  for first,second in zip(pulses[::2],pulses[1::2]):
   self.assertEqual(first['motif'],second['motif']);self.assertEqual(first['to'],second['to'])
   self.assertAlmostEqual((second['end_tick']-first['end_tick'])*.05,1.,places=5)
  motifs=[p['motif'] for p in pulses[::2]]
  self.assertEqual(motifs[:3],['double_pulse','left_pulse','right_pulse'])
  self.assertTrue(all(a!=b for a,b in zip(motifs,motifs[1:])))
  self.assertTrue(any(x['kind']=='rest' and x['end_tick']-x['start_tick']>=40 for x in s))
 def test_reusable_intro_lengths_and_short_intro_never_strikes_upward(self):
  for first in [1000,4000,8000,25000]:
   p={'mode':'manual','density':'spacious','accents_ms':[first],'quiet_ranges':[]}
   _,s,_=build_trajectory(first+6000,analysis(first+6000),d2(),p)
   hit=next(x for x in s if x['kind']=='impact')
   self.assertEqual(hit['end_tick']*50,first)
   self.assertTrue(all(b>=a for a,b in zip(hit['from'][:2],hit['to'][:2])))
   if first>=8000:self.assertGreaterEqual(sum(x['kind']=='intro_prepare' for x in s),3)
 def test_impossibly_early_hit_reports_limited_downstroke(self):
  with tempfile.TemporaryDirectory() as tmp:
   path=Path(tmp)/'fixture.mp3';path.write_bytes(b'injected analysis')
   plan={'mode':'manual','density':'spacious','accents_ms':[750],'quiet_ranges':[]}
   _,d=generate_arranged_motion(path,8000,d2(plan),_analysis=analysis(8000))
   self.assertEqual(d['impact_times_ms'],[750]);self.assertEqual(d['impact_motion'][0]['direction'],'limited')
   self.assertTrue(any('蓄力时间不足' in w for w in d['warnings']))

 def test_quiet_region_still_scales_new_pulse_motifs(self):
  plan=gravity();q,s,_=build_trajectory(121400,analysis(),d2(),plan);plan['quiet_ranges']=[]
  full,_,_=build_trajectory(121400,analysis(),d2(),plan);base=(158,158,60,90);checked=0
  for x in s:
   if x['kind']!='accompany':continue
   for i in range(max(1620,x['start_tick']),min(1820,x['end_tick'])+1):
    for j in range(4):self.assertAlmostEqual(q[i][j]-base[j],.35*(full[i][j]-base[j]),places=7)
    checked+=1
  self.assertGreater(checked,10)
 def test_dense_and_compact_keep_slow_path_and_all_downstroke_endpoints(self):
  with tempfile.TemporaryDirectory() as tmp:
   path=Path(tmp)/'fixture.mp3';path.write_bytes(b'test injected analysis')
   raw,d=generate_arranged_motion(path,121400,d2(gravity()),_analysis=analysis())
   dense,_=generate_arranged_motion(path,121400,d2(gravity(),encoding='dense'),_analysis=analysis())
   self.assertEqual(d['engine'],'arranged_music_v2');self.assertEqual(d['intro_motion']['stages'],4)
   self.assertTrue(all(x['direction']=='downstroke' for x in d['impact_motion']));self.assertFalse(d['local_reduced_segments'])
   self.assertLess(max(d['intro_motion']['design_peak_velocities']),45)
   self.assertGreater(d['design_max_velocities'][0],5*max(d['intro_motion']['design_peak_velocities']))
   cat=load_speech_catalog('buzz');steps=[(tuple(raw[i+7:i+55]),raw[i+55],raw[i+56]) for i in range(0,len(raw),59)];_validate(steps,cat,2428)
   original=[cat.stand_joints[:4]]+[tuple(dense[i+7:i+11]) for i in range(0,len(dense),59)];cursor=0;previous=original[0];intro_frames=0
   for target,ticks,_ in steps:
    for k in range(1,ticks+1):self.assertLessEqual(max(abs(previous[j]+(target[j]-previous[j])*k/ticks-original[cursor+k][j]) for j in range(4)),1+1e-8)
    cursor+=ticks;previous=target
    if cursor*50<=15300:intro_frames+=1
   self.assertGreater(intro_frames,10)

 def test_continuous_density_repeats_four_times_without_rest(self):
  plan=gravity();plan['density']='continuous'
  _,s,_=build_trajectory(121400,analysis(),d2(plan),plan)
  self.assertEqual([x for x in s if x['kind']=='rest'],[])
  pulses=[x for x in s if x.get('part')=='pulse']
  self.assertGreaterEqual(len(pulses),8)
  self.assertTrue(all(x['motif']=='double_pulse' for x in pulses[:4]))
  self.assertTrue(all(x['motif']=='left_pulse' for x in pulses[4:8]))
  with tempfile.TemporaryDirectory() as tmp:
   path=Path(tmp)/'fixture.mp3';path.write_bytes(b'test intense continuous')
   for enc in ('keyframes','dense'):
    raw,d=generate_arranged_motion(path,121400,d2(plan,intensity='intense',encoding=enc),_analysis=analysis())
    self.assertEqual(d['engine'],'arranged_music_v2')
    self.assertGreater(len(raw),0)


 def test_d3_ease_in_coalesce_rebound_moving_hold_and_phase_lag(self):
  plan=gravity()
  with tempfile.TemporaryDirectory() as tmp:
   path=Path(tmp)/'fixture.mp3';path.write_bytes(b'test d3')
   for enc in ('keyframes','dense'):
    for dens in ('spacious','continuous'):
     p={**plan,'density':dens}
     s3=style(p,algorithm='buzz_arrangement_d3',sync_offset_ms=250,encoding=enc)
     raw,d=generate_arranged_motion(path,121400,s3,_analysis=analysis())
     self.assertEqual(d['engine'],'arranged_music_v3')
     self.assertTrue(all(x['direction']=='downstroke' for x in d['impact_motion']))
     self.assertFalse(d['local_reduced_segments'])
     cat=load_speech_catalog('buzz')
     steps=[(tuple(raw[i+7:i+55]),raw[i+55],raw[i+56]) for i in range(0,len(raw),59)]
     _validate(steps,cat,2428)
   # Check dynamic rebound and moving hold on D3
   _,segs,_=build_trajectory(121400,analysis(),style(plan,algorithm='buzz_arrangement_d3'),plan)
   holds=[x for x in segs if x['kind']=='impact_hold']
   self.assertTrue(any(x['from']!=x['to'] for x in holds))
   rests=[x for x in segs if x['kind']=='rest' and x['speed_ratio']==.45]
   self.assertGreater(len(rests),0)

 def test_d3_supports_all_six_roles_safely(self):
  from studio.doll_motion import generate_doll_motion
  plan=gravity()
  with tempfile.TemporaryDirectory() as tmp:
   path=Path(tmp)/'fixture.mp3';path.write_bytes(b'test d3 all roles')
   for role in ('woody','buzz','jessie','rex','alien','lotso'):
    s3=style(plan,algorithm='buzz_arrangement_d3',algorithm_version='3.0.0')
    raw,d=generate_arranged_motion(path,121400,s3,_analysis=analysis(),role=role)
    self.assertEqual(d['engine'],'arranged_music_v3')
    self.assertEqual(d['doll_id'],f'MINI-{role.upper()}')
    self.assertEqual(len(raw)%59,0)
    self.assertGreater(len(raw),0)


if __name__=='__main__':unittest.main()
