"""Behavioral regressions for restrained, full-clock dialogue choreography."""
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from studio.speech_gesture import (
    SpeechMotionState, generate_co_speech_motion, get_doll_rig, match_signature_motif,
)
from studio.woody_speech_motion import _decode_pcm_16k, _Clause, _Peak


class SparseSpeechMotionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.speech = Path(cls.tmp.name) / 'speech.wav'
        cls.silent = Path(cls.tmp.name) / 'silent.wav'
        # Repeated syllables and real 0.7 s pauses; no external service needed.
        expression = 'if(lt(mod(t,4),3.3),(0.45+0.4*max(0,sin(2*PI*3.4*t)))*sin(2*PI*320*t),0)'
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i',
                        f"aevalsrc='{expression}':s=16000:d=95", str(cls.speech)], check=True)
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i',
                        'anullsrc=r=16000:cl=mono', '-t', '5', str(cls.silent)], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def assert_safe(self, raw, role, duration_ms):
        rig = get_doll_rig(role)
        prev = rig.stand
        clock = 0
        for i in range(0, len(raw), 59):
            f = raw[i:i+59]
            self.assertEqual(len(f), 59)
            self.assertTrue(1 <= f[55] < 200)
            for j, value in enumerate(f[7:55]):
                self.assertTrue(rig.limits[j][0] <= value <= rig.limits[j][1], (role, j, value))
                self.assertLessEqual(abs(value - prev[j]) / (f[55] * .05), (rig.max_vels[j] if j < len(rig.max_vels) else 275) + 1e-6)
            prev = tuple(f[7:55])
            clock += f[55] * 50 + f[56] * 100
        self.assertEqual(clock, duration_ms // 50 * 50)
        self.assertEqual(prev, rig.stand)

    def test_silence_and_missing_audio_never_fabricate_motion(self):
        for role in ('woody', 'buzz', 'jessie', 'lotso', 'rex', 'alien'):
            for source in (self.silent, None, Path(self.tmp.name) / 'absent.mp3'):
                raw, diag = generate_co_speech_motion(source, 5000, role=role,
                    emotion='excited', text='放心吧，当然可以，肯定没问题，我们一定成功！')
                self.assert_safe(raw, role, 5000)
                self.assertEqual(diag['gesture_events'], [])
                self.assertEqual({tuple(raw[i+7:i+55]) for i in range(0,len(raw),59)}, {get_doll_rig(role).stand})

    def test_full_length_density_cooldown_and_no_truncated_tail(self):
        for role in ('woody', 'rex'):
            calls = []
            def decode(path, start_ms=0, span_ms=None):
                calls.append((start_ms, span_ms))
                return _decode_pcm_16k(path, start_ms, span_ms)
            with patch('studio.speech_gesture._decode_pcm_16k', side_effect=decode):
                raw, diag = generate_co_speech_motion(self.speech, 95000, role=role, frame_limit=8886)
            self.assert_safe(raw, role, 95000)
            self.assertLessEqual(max(span for _, span in calls), 30000)
            self.assertEqual(sum(span for _, span in calls), 95000)
            events = diag['gesture_events']
            self.assertGreater(events[-1]['time_ms'], 85000)
            self.assertLessEqual(len(events), 38)
            for a, b in zip(events, events[1:]):
                self.assertGreaterEqual(b['time_ms'] - a['time_ms'], 2500)
            for e in events:
                self.assertLessEqual(sum(e['time_ms'] <= n['time_ms'] < e['time_ms'] + 10000 for n in events), 4)
            last = {}
            for e in events:
                self.assertGreaterEqual(e['time_ms'] - last.get(e['family'], -100000), 8000)
                last[e['family']] = e['time_ms']
            self.assertEqual(diag['delivery_style'], 'conversational')

    def test_repeat_cooldown_crosses_independent_selected_segments(self):
        history = SpeechMotionState()
        results = []
        for start in (0, 4000, 8000):
            raw, diag = generate_co_speech_motion(self.speech, 3300, start_ms=start,
                text='放心吧，我们一定可以！', motion_state=history)
            self.assert_safe(raw, 'woody', 3300)
            results.append(diag['signature_motifs'])
        self.assertEqual(results[0], ['affirm_nod'])
        self.assertEqual(results[1], [])
        self.assertEqual(results[2], ['affirm_nod'])

    def test_long_text_does_not_restart_motif_at_decoder_boundaries(self):
        raw, diag = generate_co_speech_motion(self.speech, 95000, role='buzz',
            text='巴斯光年呼叫星际总部，收到请回话！', frame_limit=8886)
        self.assert_safe(raw, 'buzz', 95000)
        self.assertEqual(diag['signature_motifs'], ['buzz_comm'])
        self.assertGreater(len(diag['gesture_events']), 20)
        self.assertLessEqual(diag['max_speaking_still_ms'], 5000)

    def test_reassurance_does_not_shake_no(self):
        for text in ('不要紧张', '别担心', '不是不可以', '绝对不会有问题'):
            self.assertNotEqual((match_signature_motif('woody', text) or {}).get('id'), 'negate_shake')
        self.assertIsNone(match_signature_motif('woody', '连胡迪警长以前也会紧张呢'))
        raw, diag = generate_co_speech_motion(self.speech, 3300, text='不要紧张，慢慢来。')
        self.assertEqual(diag['gesture_events'][0]['family'], 'reassure')
        self.assertLessEqual(max(abs(raw[i+10] - 80) for i in range(0,len(raw),59)), 10)

    def test_short_budgets_remain_safe_all_supported_dolls(self):
        for role in ("woody", "buzz", "jessie", "rex", "alien", "lotso"):
            for duration in (500, 750, 1000, 1550, 3000):
                raw, _ = generate_co_speech_motion(self.speech, duration, role=role,
                    text='当然可以，欢迎大家！', emotion='excited')
                self.assert_safe(raw, role, duration)

    def test_thirty_minute_export_keeps_tail_and_device_budget(self):
        clauses = tuple(_Clause(t, t+3.3, .6, 1.0, .8, (_Peak(t+.8, .8, True),))
                        for t in range(0, 1800, 4))
        energy = [.15 if (t//6)%2 else .85 for t in range(36000)]
        with patch('studio.speech_gesture._analyze_speech_audio', return_value=(clauses, energy)):
            raw, diag = generate_co_speech_motion(self.speech, 1800000, role='rex', frame_limit=8886)
        self.assert_safe(raw, 'rex', 1800000)
        self.assertLessEqual(len(raw), 512*1024)
        self.assertGreater(diag['gesture_events'][-1]['time_ms'], 1790000)

    def test_speaker_opens_wide_immediately_and_freezes(self):
        for role in ('woody', 'buzz'):
            rig = get_doll_rig(role)
            arms = [a for name, a in rig.axes if name in ('L', 'R')]
            for emotion in ('neutral', 'sad', 'empathetic', 'excited'):
                raw, diag = generate_co_speech_motion(self.speech, 9000, role=role, emotion=emotion,
                    text='这是一段普通的对白，接下来我们慢慢说清楚。')
                self.assert_safe(raw, role, 9000)
                first = raw[:59]
                self.assertLessEqual(first[55] * 50, 500)
                self.assertGreaterEqual(max(abs(first[7+a.index]-a.rest)/abs(a.pos-a.rest) for a in arms), .90)
                self.assertGreaterEqual(first[56] * 100, 1000)
                self.assertLessEqual(diag['max_speaking_still_ms'], 5000)

    def test_locked_scene_has_large_variations_while_preserving_communicator(self):
        raw, diag = generate_co_speech_motion(self.speech, 20000, role='buzz',
            text='巴斯光年呼叫星际总部，收到请回话！', frame_limit=8886)
        self.assertEqual(diag['signature_motifs'], ['buzz_comm'])
        self.assertGreaterEqual(len(diag['gesture_events']), 5)
        self.assertLessEqual(diag['max_speaking_still_ms'], 5000)
        # Opening and continuing body gestures retain the raised communicator arm.
        frames = [raw[i:i+59] for i in range(0,len(raw),59)]
        self.assertTrue(all(f[7] == 173 for f in frames))
        self.assertGreater(max(f[10] for f in frames)-min(f[10] for f in frames), 100)

    def test_short_voiced_bursts_do_not_leave_body_frozen(self):
        clauses = tuple(_Clause(i*.5, i*.5+.18, .6, 1., .8,
                               (_Peak(i*.5+.08, .8, True),)) for i in range(40))
        with patch('studio.speech_gesture._analyze_speech_audio', return_value=(clauses, [])):
            raw, diag = generate_co_speech_motion(self.speech, 20000,
                text='放心，当然，肯定，没问题。'*10, frame_limit=8886)
        self.assert_safe(raw, 'woody', 20000)
        self.assertLessEqual(diag['max_speaking_still_ms'], 5000)
        self.assertGreaterEqual(len(diag['gesture_events']), 4)
