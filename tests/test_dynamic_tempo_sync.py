"""Regressions for section entrances and physical arrival times in serialized motion."""
import tempfile
import unittest
from pathlib import Path

from studio.dynamic_tempo_motion import _refine_boundaries, _build_beat_events, generate_dynamic_tempo_motion, segment_tempo_zones
from studio.motion_library import normalize_style
from studio.ws_bridge import parse_motion_frames


def analysis_fixture(duration_ms=16000, change_s=6.8):
    n = duration_ms // 20
    split = round(change_s / .02)
    active = [split <= i < split + 200 for i in range(n)]
    return {
        'rms_envelope': [.2 if high else .05 for high in active],
        'timbre_features': [[3. if high else 1.] * 8 for high in active],
        'beats': [.4 + i * .5 for i in range(duration_ms // 500)],
        'bpm': 120., 'reliable': True, 'confidence': .8, 'beat_count': duration_ms // 500,
        'tempo_prominence': .8, 'analysis_hop_ms': 20, 'silence': False,
    }


class DynamicTempoSyncTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.audio = Path(self.tmp.name) / 'audio.mp3'
        self.audio.write_bytes(b'analysis supplied by test')
        self.addCleanup(self.tmp.cleanup)

    def test_short_window_change_is_not_pushed_to_four_beat_boundary(self):
        a = analysis_fixture()
        zones = segment_tempo_zones(a, 16000)
        fast = next(z for z in zones if z['rate'] == 2.)
        self.assertAlmostEqual(fast['detected_start_s'], 6.8, delta=.04)
        self.assertAlmostEqual(fast['start_s'], 6.9, delta=.001)
        self.assertEqual(fast['boundary_origin'], 'spectral_change')
        self.assertEqual(zones[0]['start_s'], 0.)
        self.assertEqual(zones[-1]['end_s'], 16.)
        for left, right in zip(zones, zones[1:]):
            self.assertEqual(left['end_s'], right['start_s'])
            self.assertGreater(left['end_s'], left['start_s'])

    def test_single_transient_does_not_replace_sustained_change(self):
        a = analysis_fixture()
        a['rms_envelope'][300] = 2.
        a['timbre_features'][300] = [40.] * 8
        zones = [{'start_s': 0., 'end_s': 6.5, 'rate': .5},
                 {'start_s': 6.5, 'end_s': 16., 'rate': 2.}]
        refined = _refine_boundaries(zones, a)
        self.assertAlmostEqual(refined[1]['detected_start_s'], 6.8, delta=.04)

    def test_half_rate_cannot_skip_zone_entrance_and_does_not_accelerate_early(self):
        beats = [.5 + i for i in range(12)]
        zones = [{'start_s': 0., 'end_s': 3.5, 'rate': .5},
                 {'start_s': 3.5, 'end_s': 8., 'rate': 2.},
                 {'start_s': 8., 'end_s': 12., 'rate': .5}]
        events = _build_beat_events(beats, zones, 12.)
        self.assertIn((3.5, 2.), events)  # index 3 used to disappear in i += 2
        self.assertIn((4., 2.), events)
        self.assertIn((8., .5), events)  # off-grid slowdown must also survive
        self.assertFalse(any(rate > .5 for t, rate in events if t < 3.5))
        self.assertEqual(events, sorted(set(events)))

    def test_frames_arrive_on_beats_for_all_roles_and_offsets(self):
        a = analysis_fixture()
        for role in ('woody', 'buzz', 'jessie', 'lotso', 'rex', 'alien'):
            for offset in (-500, 0, 500):
                with self.subTest(role=role, offset=offset):
                    style = normalize_style({'type': 'music', 'intensity': 'intense',
                                             'algorithm': 'dynamic_tempo_rhythm', 'sync_offset_ms': offset}, role)
                    raw, diag = generate_dynamic_tempo_motion(self.audio, 16000, style, role=role, _analysis=a)
                    frames = parse_motion_frames(raw)
                    clock = 0
                    previous = frames[0]['joints']
                    arrivals = []
                    for frame in frames:
                        if frame['joints'] != previous:
                            arrivals.append(clock + frame['speed'] * 50)
                            # No hold after a musical target: sp ends exactly at the beat.
                            if clock + frame['duration_ms'] < 15000:
                                self.assertEqual(frame['delay'], 0)
                        clock += frame['duration_ms']
                        previous = frame['joints']
                    self.assertEqual(clock, 16000)
                    self.assertLessEqual(diag['max_joint_velocity'], 220.)
                    self.assertGreater(len(diag['beat_hits']), 5)
                    for hit in diag['beat_hits']:
                        self.assertIn(hit['arrival_ms'], arrivals)
                        self.assertLessEqual(abs(hit['arrival_ms'] - hit['requested_ms']), 25)
                        self.assertEqual(hit['requested_ms'] - hit['audio_time_ms'], offset)
                    first_fast = next(h for h in diag['beat_hits'] if h['rate'] == 2.)
                    self.assertAlmostEqual(first_fast['arrival_ms'], 6900 + offset, delta=25)

    def test_hold_precedes_slow_beat_move(self):
        a = analysis_fixture()
        a.pop('rms_envelope')
        a.pop('timbre_features')
        a['beats'] = [1. + 2 * i for i in range(8)]
        style = normalize_style({'type': 'music', 'intensity': 'natural', 'algorithm': 'dynamic_tempo_rhythm'}, 'woody')
        raw, diag = generate_dynamic_tempo_motion(self.audio, 16000, style, role='woody', _analysis=a)
        self.assertTrue(any(f['delay'] for f in parse_motion_frames(raw)))
        self.assertTrue(all(h['move_start_ms'] < h['arrival_ms'] for h in diag['beat_hits']))
        self.assertEqual(diag['max_beat_alignment_error_ms'], 0)

    def test_silence_and_short_audio_have_exact_duration(self):
        for duration in (500, 1000, 16000):
            a = analysis_fixture(duration, change_s=0.)
            a['rms_envelope'] = [0.] * (duration // 20)
            a['silence'] = True
            a['reliable'] = False
            style = normalize_style({'type': 'music', 'intensity': 'natural', 'algorithm': 'dynamic_tempo_rhythm'}, 'woody')
            raw, diag = generate_dynamic_tempo_motion(self.audio, duration, style, role='woody', _analysis=a)
            self.assertEqual(sum(f['duration_ms'] for f in parse_motion_frames(raw)), duration)
            self.assertEqual(diag['beat_hits'], [])

    def test_old_drafts_upgrade_version_without_rejecting_saved_style(self):
        style = normalize_style({'type': 'music', 'intensity': 'intense', 'algorithm': 'dynamic_tempo_rhythm',
                                 'algorithm_version': '1.0.0'}, 'woody')
        self.assertEqual(style['algorithm_version'], '1.1.0')
