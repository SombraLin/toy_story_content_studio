import unittest
from pathlib import Path
from unittest.mock import patch

from studio.batches import Batches
from studio.content_tracks import frames, milliseconds, motion_track
from studio.debug_editor import profile
from studio.motion_v5 import motion_revision,refine
from studio.speech_gesture import SpeechMotionState,generate_co_speech_motion
from studio.woody_speech_motion import _Clause
from studio.ws_bridge import pack_motion_frames


class TestV5(unittest.TestCase):
    def test_ease_keeps_frame_budget_and_audio_and_light(self):
        cfg=profile('MINI-EVE')
        raw=bytearray(pack_motion_frames([dict(joints=[90,85,70,110],speed=15,s4=1,delay=4),
                                         dict(joints=cfg['stand'],speed=14)]))
        raw[57:59]=b'\x02\x01'
        self.assertEqual(refine(raw,cfg,budget=2)[0],raw)
        out,info=refine(raw,cfg)
        self.assertEqual(info['eased_moves'],2)
        self.assertEqual(milliseconds(frames(out)),milliseconds(frames(raw)))
        self.assertEqual(out[57:59],b'\x02\x01')
        self.assertTrue(all(f[57:59]==b'\xfc\xfc' for f in frames(out)[1:]))
        self.assertEqual([f[11] for f in frames(out)],[1,1,1,0,0,0])

    def test_new_revision_invalidates_generated_motion(self):
        def current(v):
            return Batches._current({'scripts':[{'lines':[{'action_diagnostics':{'motion_revision':v}}]}]})
        self.assertFalse(current('old'))
        self.assertTrue(current(motion_revision()))

    def test_full_timeline_and_peer_boundaries(self):
        cfg=profile('MINI-WOODY')
        history=SpeechMotionState()
        cues=[]
        with patch('studio.speech_gesture._analyze_speech_audio',return_value=([_Clause(0,2,.5,1,.6,())],[])):
            for i in range(4):
                raw,d=generate_co_speech_motion(Path(__file__),2000,motion_state=history,
                        timeline_start_ms=i*2300,audio_code=0x0201)
                self.assertEqual(d['motion_revision'],motion_revision())
                self.assertEqual(raw[57:59],b'\x02\x01')
                self.assertEqual(list(frames(raw)[-1][7:11]),cfg['stand'])
                cues.append(dict(startMs=i*2300,limitEndMs=i*2300+2000,raw=raw,speech=d))
        self.assertGreater(len(set(c['raw'][7:11] for c in cues)),1)
        raw,d=motion_track(8900,cues,frames(cues[0]['raw'])[-1][7:55])
        self.assertGreater(d['joined_speech_lines'],0)
        self.assertEqual(milliseconds(frames(raw)),8900)
        prev=cfg['stand']
        for f in frames(raw):
            for a,b,v in zip(prev,f[7:11],cfg['velocities']):
                self.assertLessEqual(abs(a-b)*20,v*f[55])
            prev=f[7:11]
        self.assertEqual(list(prev),cfg['stand'])

    def test_short_response_has_hold(self):
        with patch('studio.speech_gesture._analyze_speech_audio',return_value=([_Clause(0,.8,.5,1,.6,())],[])):
            raw,d=generate_co_speech_motion(Path(__file__),800)
        self.assertGreater(raw[56],0)
        self.assertEqual(d['gesture_events'][0]['family'],'short_response')
        self.assertEqual(milliseconds(frames(raw)),800)
