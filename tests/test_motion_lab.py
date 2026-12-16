import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from studio.motion_lab import ROLES, describe, parse_turns, render
from studio.performance_planner import Track, dialogue, dance
from studio.speech_gesture import get_doll_rig
from studio.ws_bridge import DebugMediaStore
from studio.woody_speech_motion import _Clause
from studio.core import Problem


def voice(path, duration, start, lip):
    return (_Clause(0,duration/1000,.6,1,.8,()),),[]


class MotionLabTests(unittest.TestCase):
    def test_turns(self):
        self.assertEqual(parse_turns('0 A 你好\n1.25 B',2,40),[(0,0,'你好'),(25,1,'')])
        for text in ('','-1 A','1 A\n0 B','0 A\n.25 B','nan A','1.9 A'):
            with self.assertRaises(ValueError):
                parse_turns(text,2,40)

    @patch('studio.performance_planner._analyze_speech_audio',voice)
    def test_short_and_continuous(self):
        for role in ROLES:
            for length in (10,14,16,20,29,30,40,80):
                t=Track(get_doll_rig(role),4*length)
                dialogue(None,[t],[(i*length,(i+1)*length,0,'') for i in range(4)])
                diag=describe(t.finish(),t)
                self.assertTrue(diag['safe'],(role,length))
                self.assertLess(diag['resets'],4)
                self.assertTrue(t.recent)
                if length==40:
                    self.assertGreater(len(set(t.recent)),1,role)

    @patch('studio.performance_planner._analyze_speech_audio',voice)
    def test_listener_and_opt_out(self):
        for enabled in (True,False):
            tracks=[Track(get_doll_rig(r),120) for r in ('woody','buzz')]
            dialogue(None,tracks,[(0,60,0,'准备好吗？'),(60,120,1,'当然！')],enabled)
            for t in tracks:
                self.assertEqual(t.reactions,int(enabled))
                self.assertTrue(describe(t.finish(),t)['safe'])

    def test_fast_duet(self):
        ev=[(i*.25,2) for i in range(1,40)]
        with patch('studio.dual_dance._build_shared_beat_events',return_value=(ev,{})):
            for mode in ('mirror','relay','echo'):
                for a,b in (('woody','buzz'),('alien','lotso'),('rex','jessie')):
                    tracks=[Track(get_doll_rig(r),210) for r in (a,b)]
                    self.assertGreater(dance(None,tracks,mode),10)
                    self.assertEqual(tracks[0].tick,tracks[1].tick)
                    for t in tracks:self.assertTrue(describe(t.finish(),t)['safe'])

    def test_music_comparison_uses_independent_limits(self):
        with tempfile.TemporaryDirectory() as d:
            s=SimpleNamespace(debug_media=DebugMediaStore(d),free_content=SimpleNamespace(public_base=''))
            result=render(s,dict(roles=['woody','buzz'],mode='mirror'))
            for version in ('original','v5'):
                for row in result['versions'][version]:
                    self.assertTrue(row['safe'],(version,row['role']))

    def test_demo(self):
        with tempfile.TemporaryDirectory() as d:
            s=SimpleNamespace(debug_media=DebugMediaStore(d),free_content=SimpleNamespace(public_base=''))
            for roles in ([],['woody','woody'],['bad']):
                with self.assertRaises(Problem):render(s,dict(roles=roles,mode='dialogue'))
            r=render(s,dict(roles=['woody','buzz'],mode='dialogue'))
            for before,after in zip(r['versions']['original'],r['versions']['v5']):
                self.assertLess(after['resets'],before['resets'])
                self.assertTrue(after['safe'])
                self.assertGreater(after['reactions'],0)
