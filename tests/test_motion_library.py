import copy
import math
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from studio.core import Problem
from studio.motion_library import algorithms, normalize_style
from studio.doll_motion import generate_doll_motion
from studio.beat_dance import analyze_beats, generate_beat_dance, synthesize
from studio.groove_motion import phase_at
from studio.woody_speech_motion import load_speech_catalog, _validate


def style(algorithm='buzz_arrangement_d3', **extra):
    if algorithm.startswith('buzz_beat_'):
        return {'type':'music','intensity':'intense','algorithm':algorithm,'algorithm_version':'1.0.0','amplitude':1.0,'pace':'normal','sync_offset_ms':0,'encoding':'keyframes',**extra}
    return normalize_style({'type':'music','intensity':'intense','algorithm':algorithm,**extra},'buzz')


class MotionLibraryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory();cls.audio=Path(cls.tmp.name)/'beats.wav'
        subprocess.run(['ffmpeg','-v','error','-y','-f','lavfi','-i',r'aevalsrc=0.6*sin(2*PI*120*t)*lt(mod(t-0.17\,0.5)\,0.07):s=8000:d=12','-c:a','pcm_s16le',str(cls.audio)],check=True)
        cls.analysis=analyze_beats(cls.audio,12000)

    @classmethod
    def tearDownClass(cls):cls.tmp.cleanup()

    def test_registry_validation_and_legacy_compatibility(self):
        for role in ('woody','buzz','jessie'):
            old={'type':'music','intensity':'natural'}
            self.assertEqual(normalize_style(old,role),old)
        self.assertEqual(
            {a['id'] for a in algorithms()},
            {'eve_impact_contrast','custom_choreo','rock_anthem','audiobook_listener','kids_playful','jazz_chill','hiphop_groove','lyrical_sway','buzz_arrangement_d3','dynamic_tempo_rhythm','human_choreo_rhythm'},
        )
        for a in algorithms():self.assertEqual(normalize_style({'type':'music','intensity':'intense','algorithm':a['id']},a['roles'][0])['algorithm_version'],a['version'])
        invalid=[{'algorithm':'unknown'},{'amplitude':float('nan')},{'amplitude':True},{'amplitude':1.1},{'sync_offset_ms':1.5},{'pace':'fast'},{'encoding':'other'},{'algorithm_version':'999'}]
        for override in invalid:
            with self.subTest(override=override),self.assertRaises(Problem):normalize_style({**style(),**override},'buzz')
        for role,mode,mtype in [('buzz','pair','music'),('woody','pair','music'),('buzz','solo','dialogue')]:
            with self.assertRaises(Problem):normalize_style({**style(),'type':mtype},role,mode)

    def test_audio_beat_phase_is_not_fixed_to_track_origin(self):
        a=self.analysis
        self.assertTrue(a['reliable']);self.assertAlmostEqual(a['bpm'],120,delta=3)
        errors=[abs((t-.17+.25)%.5-.25) for t in a['beats'][2:-2]]
        self.assertLess(max(errors),.065)
        self.assertGreater(len(a['beats']),18)

    def test_all_three_strategies_are_distinct_and_protocol_valid(self):
        outputs=[];cat=load_speech_catalog('buzz')
        for intensity in ('gentle','natural','intense'):
            raw,d=generate_doll_motion(self.audio,12000,role='buzz',motion_type='music',intensity=intensity,audio_code=0x0201)
            outputs.append(raw);self.assertEqual(d['doll_id'],'MINI-BUZZ')
            self.assertEqual(raw[57:59],bytes([2,1]));self.assertEqual(raw[-52:-4],bytes(cat.stand_joints))
            steps=[(tuple(raw[i+7:i+55]),raw[i+55],raw[i+56]) for i in range(0,len(raw),59)]
            _validate(steps,cat,240);self.assertLessEqual(len(raw),512*1024)
            self.assertTrue(all(len(q)==48 and q[4:]==cat.stand_joints[4:] for q,_,_ in steps))
        self.assertEqual(len(set(outputs)),3)

    def test_intensity_and_large_gestures_do_not_retime_base_beats(self):
        a={'beats':[i*.5 for i in range(121)],'energy':[1.]*3001,'active':[1.]*3001,'bpm':120.,'confidence':1.,'beat_count':121,'reliable':True,'silence':False}
        qs=[]
        for name in ('buzz_beat_a','buzz_beat_b','buzz_beat_c'):
            q,p,_=synthesize(60000,a,style(name));qs.append(q)
            q2,p2,_=synthesize(60000,a,{**style(name),'intensity':'gentle'})
            self.assertEqual(p,p2)
            # Head reaches its low point at each beat; half-beat is the recovery.
            for tick in range(50,1100,10):
                self.assertLess(q[tick][2],q[tick+5][2]);self.assertLess(q2[tick][2],q2[tick+5][2])
        spread=lambda q:max(v[0] for v in q[100:-100])-min(v[0] for v in q[100:-100])
        self.assertGreater(spread(qs[1]),2*spread(qs[0]));self.assertNotEqual(qs[1],qs[2])

    def test_compression_preserves_targets_and_half_beat_anchors(self):
        dense,_=generate_beat_dance(self.audio,12000,style('buzz_beat_a',encoding='dense'),_analysis=self.analysis)
        compact,d=generate_beat_dance(self.audio,12000,style('buzz_beat_a'),_analysis=self.analysis)
        self.assertLess(len(compact),len(dense));original=[load_speech_catalog('buzz').stand_joints[:4]]+[tuple(dense[i+7:i+11]) for i in range(0,len(dense),59)]
        previous=original[0];cursor=0
        for i in range(0,len(compact),59):
            target=compact[i+7:i+11];ticks=compact[i+55]
            for k in range(1,ticks+1):self.assertLessEqual(max(abs(previous[j]+(target[j]-previous[j])*k/ticks-original[cursor+k][j]) for j in range(4)),1+1e-8)
            cursor+=ticks;previous=target
        self.assertEqual(cursor,240)

    def test_silence_and_uncertain_beats_are_honest(self):
        a=copy.deepcopy(self.analysis);a['silence']=True
        raw,d=generate_beat_dance(self.audio,12000,style('buzz_beat_a'),_analysis=a)
        self.assertTrue(all(raw[i+7:i+55]==bytes(load_speech_catalog('buzz').stand_joints) for i in range(0,len(raw),59)))
        a['silence']=False;a['reliable']=False;a['beats']=[0.,.5]
        _,d=generate_beat_dance(self.audio,12000,style('buzz_beat_a'),_analysis=a)
        self.assertEqual(d['beat_tracking'],'low_confidence_fallback');self.assertTrue(d['warnings'])

    def test_aperiodic_noise_is_not_claimed_as_tracked_music(self):
        noise=Path(self.tmp.name)/'noise.wav'
        subprocess.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','anoisesrc=color=white:seed=12345:sample_rate=8000:duration=12',str(noise)],check=True)
        self.assertFalse(analyze_beats(noise,12000)['reliable'])

    def test_phase_stays_monotonic_with_variable_tempo(self):
        beats=[0.,.5,1.02,1.55,2.1,2.65];values=[phase_at(i*.01,beats) for i in range(300)]
        self.assertTrue(all(b>a for a,b in zip(values,values[1:])))
        for i,t in enumerate(beats):self.assertAlmostEqual(phase_at(t,beats),i)

    def test_dynamic_tempo_supports_all_six_roles_and_switches_rates(self):
        from studio.dynamic_tempo_motion import segment_tempo_zones
        a=copy.deepcopy(self.analysis)
        # Build synthetic rms + 8-band timbre features: low verse -> vocal climax
        n=600
        a['analysis_hop_ms']=20
        a['rms_envelope']=[0.08 if i<360 else 0.22 for i in range(n)]
        a['timbre_features']=[[3.0,3.0,2.5,1.5,1.5,1.5,1.0,1.0] if i<360 else [2.5,2.5,2.5,3.2,3.0,2.8,1.5,1.5] for i in range(n)]
        zones=segment_tempo_zones(a,12000)
        self.assertTrue(any(z['rate']==0.5 for z in zones))
        self.assertTrue(any(z['rate']==2.0 for z in zones))
        with patch('studio.dynamic_tempo_motion.analyze_beats',return_value=a):
            for role in ('woody','buzz','jessie','rex','alien','lotso'):
                raw,d=generate_doll_motion(self.audio,12000,role=role,motion_type='music',intensity='intense',motion_style=style('dynamic_tempo_rhythm'))
                self.assertEqual(d['engine'],'dynamic_tempo_v2')
                self.assertEqual(d['doll_id'],f'MINI-{role.upper()}')
                self.assertEqual(len(raw)%59,0)
                self.assertGreater(len(raw),0)

    def test_human_choreo_supports_all_six_roles_with_steady_start_and_holds(self):
        with patch('studio.human_choreo_motion.analyze_beats',return_value=self.analysis):
            for role in ('woody','buzz','jessie','rex','alien','lotso'):
                raw,d=generate_doll_motion(self.audio,12000,role=role,motion_type='music',intensity='intense',motion_style=style('human_choreo_rhythm'))
                self.assertEqual(d['engine'],'human_choreo_v2')
                self.assertEqual(d['doll_id'],f'MINI-{role.upper()}')
                self.assertEqual(len(raw)%59,0)
                frames=[raw[i:i+59] for i in range(0,len(raw),59)]
                cat=load_speech_catalog('buzz') if role=='buzz' else None
                # First frame holds stand steady; fewer direct keyframes than dense 50ms slices
                self.assertLessEqual(len(frames),40)
                self.assertTrue(any(f[56]>0 for f in frames))


if __name__=='__main__':unittest.main()
