"""Shared timing regressions measured from serialized device frames, not total length alone."""
import copy
import importlib
import tempfile
import unittest
from pathlib import Path

from studio.motion_library import normalize_style
from studio.motion_timing import append_arrival_move
from studio.music_analyzer import segment_phrases
from studio.ws_bridge import parse_motion_frames
from tests.test_dynamic_tempo_sync import analysis_fixture

SPECS = {
    'rock_anthem': ('rock_anthem_motion', 'generate_rock_anthem_motion'),
    'kids_playful': ('kids_playful_motion', 'generate_kids_playful_motion'),
    'jazz_chill': ('jazz_chill_motion', 'generate_jazz_chill_motion'),
    'human_choreo_rhythm': ('human_choreo_motion', 'generate_human_choreo_motion'),
    'custom_choreo': ('custom_choreo_motion', 'generate_custom_choreo_motion'),
    'hiphop_groove': ('hiphop_groove_motion', 'generate_hiphop_groove_motion'),
    'lyrical_sway': ('lyrical_sway_motion', 'generate_lyrical_sway_motion'),
    'audiobook_listener': ('audiobook_listener_motion', 'generate_audiobook_listener_motion'),
    'dynamic_tempo_rhythm': ('dynamic_tempo_motion', 'generate_dynamic_tempo_motion'),
    'buzz_arrangement_d3': ('arranged_motion', 'generate_arranged_motion'),
}
ROLES = ('woody', 'buzz', 'jessie', 'rex', 'alien', 'lotso')


def generate(aid, audio, analysis, duration=16000, role='woody', offset=0, pace='normal'):
    mod, name = SPECS[aid]
    func = getattr(importlib.import_module('studio.' + mod), name)
    style = normalize_style({'type': 'music', 'intensity': 'intense', 'algorithm': aid,
                             'sync_offset_ms': offset, 'pace': pace}, role)
    return func(audio, duration, style, role=role, _analysis=analysis)


def moving_arrivals(raw):
    frames = parse_motion_frames(raw)
    previous = frames[0]['joints']
    clock, arrivals = 0, []
    for frame in frames:
        if frame['joints'] != previous:
            arrivals.append(clock + frame['speed'] * 50)
        clock += frame['duration_ms']
        previous = frame['joints']
    return clock, arrivals


class MotionArrivalTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.audio = Path(self.tmp.name) / 'analysis-supplied.mp3'
        self.audio.write_bytes(b'features supplied explicitly')
        self.a = analysis_fixture()
        self.a['energy'] = [.8 if r > .1 else .15 for r in self.a['rms_envelope']]

    def test_wait_before_travel_exact_deadline_and_velocity_limited_reach(self):
        for gap in (1, 2, 3, 16, 17, 199, 710, 5000):
            with self.subTest(gap=gap):
                steps = [((0, 10), 1, 0)]
                target = append_arrival_move(steps, (100, 80), gap, move_ticks=12, max_velocities=(100, 80))
                self.assertEqual(sum(sp + dl * 2 for _, sp, dl in steps), gap + 1)
                self.assertEqual(steps[-1][2], 0)
                self.assertEqual(steps[-1][0], target)
                for pose, sp, dl in steps[1:-1]:
                    self.assertEqual(pose, (0, 10))
                    self.assertTrue(1 <= sp <= 199 and 0 <= dl <= 255)
                self.assertLessEqual(target[0] / (steps[-1][1] * .05), 80)

    def test_change_boundary_splits_energy_phrase(self):
        phrases = segment_phrases(self.a, 16000)
        change = next(p for p in phrases if p['boundary_origin'] == 'spectral_change')
        self.assertAlmostEqual(change['start_s'], 6.9)
        self.assertEqual(change['section'], 'chorus')
        for left, right in zip(phrases, phrases[1:]):
            self.assertEqual(left['end_s'], right['start_s'])

    def test_six_beat_engines_arrive_at_quantized_anchors_with_offsets_and_half_pace(self):
        for aid in tuple(SPECS)[:6]:
            for role in ROLES:
                for offset in (-300, 300):
                    with self.subTest(algorithm=aid, role=role, offset=offset):
                        raw, diag = generate(aid, self.audio, self.a, role=role, offset=offset, pace='half')
                        total, arrivals = moving_arrivals(raw)
                        self.assertEqual(total, 16000)
                        self.assertEqual(diag['max_arrival_error_ms'], 0)
                        self.assertGreater(len(diag['arrival_events']), 3)
                        for event in diag['arrival_events']:
                            self.assertEqual(event['arrival_ms'], event['target_ms'])
                            self.assertIn(event['arrival_ms'], arrivals)
                        # Even a beat skipped by the half-time grid must host a section entrance.
                        self.assertIn(6900 + offset, arrivals)

    def test_silent_middle_and_tail_resets_honor_selected_anchors(self):
        a = copy.deepcopy(self.a)
        for i in range(800):
            if 8. < i * .02 < 9.5 or i * .02 > 13.5:
                a['rms_envelope'][i] = 0.
                a['energy'][i] = 0.
                a['timbre_features'][i] = [0.] * 8
        for aid in tuple(SPECS)[:6]:
            for role in ROLES:
                with self.subTest(algorithm=aid, role=role):
                    raw, diag = generate(aid, self.audio, a, role=role)
                    self.assertEqual(moving_arrivals(raw)[0], 16000)
                    self.assertEqual(diag['max_arrival_error_ms'], 0)

    def test_lyrical_and_listener_offsets_shift_source_anchors(self):
        for aid in ('lyrical_sway', 'audiobook_listener'):
            base_raw, base = generate(aid, self.audio, self.a)
            shifted_raw, shifted = generate(aid, self.audio, self.a, offset=300)
            self.assertNotEqual(base_raw, shifted_raw)
            base_times = {e['target_ms'] for e in base['arrival_events']}
            shifted_times = {e['target_ms'] - 300 for e in shifted['arrival_events']}
            self.assertGreater(len(base_times & shifted_times), 0)
            for raw, diag in ((base_raw, base), (shifted_raw, shifted)):
                total, arrivals = moving_arrivals(raw)
                self.assertEqual(total, 16000)
                self.assertEqual(diag['max_arrival_error_ms'], 0)
                self.assertTrue(all(e['arrival_ms'] in arrivals for e in diag['arrival_events']))

    def test_all_algorithms_short_silent_clip_preserves_500ms_on_all_roles(self):
        a = copy.deepcopy(self.a)
        for k, v in a.items():
            if isinstance(v, list):
                a[k] = v[:25] if k != 'beats' else []
        a.update(silence=True, reliable=False, rms_envelope=[0.] * 25, energy=[0.] * 25)
        for aid in SPECS:
            for role in ROLES:
                with self.subTest(algorithm=aid, role=role):
                    raw, diag = generate(aid, self.audio, a, duration=500, role=role)
                    self.assertEqual(moving_arrivals(raw)[0], 500)
                    self.assertEqual(diag['duration_ms'], 500)

    def test_old_minor_versions_remain_regeneratable(self):
        for aid in SPECS:
            if aid == 'buzz_arrangement_d3':
                continue
            style = normalize_style({'type': 'music', 'intensity': 'intense', 'algorithm': aid,
                                     'algorithm_version': '1.0.0'}, 'woody')
            self.assertEqual(style['algorithm_version'], '1.1.0')
