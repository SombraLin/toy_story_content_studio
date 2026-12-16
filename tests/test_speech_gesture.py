import subprocess
import tempfile
import unittest
from pathlib import Path

from studio.doll_motion import generate_doll_motion
from studio.speech_gesture import generate_co_speech_motion, get_doll_rig
from studio.ws_bridge import parse_motion_frames


class CoSpeechGestureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.wav = Path(cls._tmp.name) / "speech.wav"
        # Two spoken clauses separated by a 0.7s pause, with rhythmic syllable modulation
        expr = (
            "if(between(t,0.12,2.05), (0.45+0.42*max(0,sin(2*PI*3.2*t)))*sin(2*PI*360*t),"
            "if(between(t,2.75,4.35), (0.42+0.40*max(0,sin(2*PI*2.8*t)))*sin(2*PI*330*t), 0))"
        )
        subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"aevalsrc='{expr}':s=16000:d=4.8", "-ac", "1", "-ar", "16000", str(cls.wav)],
            check=True,
        )

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_all_six_dolls_hardware_invariants_and_gesture_space_sustenance(self):
        for role in ("woody", "buzz", "jessie", "lotso", "rex", "alien"):
            rig = get_doll_rig(role)
            raw, diag = generate_doll_motion(
                self.wav,
                4800,
                role=role,
                motion_type="dialogue",
                intensity="natural",
                emotion="excited",
                text="老林，生日快乐！祝你往后的每一天都心想事成！",
                tts_markup="[excited]老林，生日快乐！[giggles]祝你往后的每一天都心想事成！",
                seed_material=f"gesture-test:{role}",
            )
            self.assertEqual(diag["algorithm"], "co_speech_gesture_v5")
            self.assertEqual(diag["engine"], f"{role}_speech_v1")
            self.assertLessEqual(len(raw), 16384)
            frames = parse_motion_frames(raw)
            self.assertEqual(sum(f["duration_ms"] for f in frames), 4800)
            self.assertEqual(tuple(frames[-1]["joints"]), rig.stand[:4])

            # Hands/body must stay active in gesture space during spoken clauses (not resetting to stand every frame)
            active_ms = sum(f['duration_ms'] for f in frames if tuple(f['joints'][:4]) != rig.stand[:4])
            self.assertGreaterEqual(active_ms, 2400, role)

    def test_semantic_cues_produce_distinct_human_body_language(self):
        raw_cel, _ = generate_co_speech_motion(
            self.wav, 4800, role="buzz", emotion="excited", text="太棒了，祝你生日快乐！干杯！"
        )
        raw_warm, _ = generate_co_speech_motion(
            self.wav, 4800, role="buzz", emotion="empathetic", text="谢谢你一直默默照顾我们，辛苦了。"
        )
        raw_q, _ = generate_co_speech_motion(
            self.wav, 4800, role="woody", emotion="curious", text="大家快看那边，这是真的吗？"
        )
        self.assertNotEqual(raw_cel, raw_warm)
        cel_frames = parse_motion_frames(raw_cel)
        warm_frames = parse_motion_frames(raw_warm)
        # Buzz s0/s1: 173 = down, smaller = higher arm raise. Celebration raises both arms higher than warm gratitude.
        cel_peak_raise = max((173 - f["joints"][0]) + (173 - f["joints"][1]) for f in cel_frames)
        warm_peak_raise = max((173 - f["joints"][0]) + (173 - f["joints"][1]) for f in warm_frames)
        self.assertGreater(cel_peak_raise, warm_peak_raise)

        # Woody s2: 40 = level head, >40 = head lift on question
        q_frames = parse_motion_frames(raw_q)
        self.assertGreater(max(f["joints"][2] for f in q_frames), 48)

    def test_rex_mouth_lipsync_and_lotso_brow_blink_secondary_channels(self):
        raw_rex, _ = generate_co_speech_motion(
            self.wav, 4800, role="rex", emotion="excited", text="哇，终于有人陪我一起玩了！太好了！"
        )
        rex_frames = parse_motion_frames(raw_rex)
        # Rex s0=mouth (170 closed, <120 open), s2=tail (90 center)
        self.assertLess(min(f["joints"][0] for f in rex_frames), 120)
        self.assertEqual(rex_frames[-1]["joints"][0], 170)
        self.assertGreater(len({f["joints"][2] for f in rex_frames}), 2)

        raw_lotso, _ = generate_co_speech_motion(
            self.wav, 4800, role="lotso", emotion="empathetic", text="欢迎来到阳光幼儿园，今天请多关照。"
        )
        lotso_frames = parse_motion_frames(raw_lotso)
        # Lotso s0=brow (10 rest, >30 raised), s1=eye (180 open at end, brief blink <160 in middle)
        self.assertGreater(max(f["joints"][0] for f in lotso_frames), 30)
        self.assertEqual(lotso_frames[-1]["joints"][1], 180)

    def test_signature_motifs_and_universal_emblems(self):
        # 1. Buzz wrist communicator: right arm (s1) high, left arm (s0) down, head nods & waist turns
        raw_comm, d_comm = generate_co_speech_motion(
            self.wav, 4800, role="buzz", emotion="serious", text="巴斯光年呼叫星际总部，收到请回话！"
        )
        self.assertIn("buzz_comm", d_comm["signature_motifs"])
        comm_fr = parse_motion_frames(raw_comm)
        self.assertLessEqual(min(f["joints"][1] for f in comm_fr), 30)
        self.assertTrue(all(f["joints"][0] >= 165 for f in comm_fr))
        self.assertGreater(max(f["joints"][2] for f in comm_fr) - min(f["joints"][2] for f in comm_fr), 35)
        self.assertGreater(max(f["joints"][3] for f in comm_fr) - min(f["joints"][3] for f in comm_fr), 20)

        # 2. Affirmation uses one nod/blink, with cooldown across clauses.
        raw_nod, d_nod = generate_co_speech_motion(
            self.wav, 4800, role="woody", emotion="serious", text="放心吧，我们一定没问题！"
        )
        self.assertIn("affirm_nod", d_nod["signature_motifs"])
        nod_fr = parse_motion_frames(raw_nod)
        self.assertEqual(sum(1 for f in nod_fr if f["joints"][2] <= 20), 1)
        self.assertEqual(d_nod["signature_motifs"].count("affirm_nod"), 1)

        raw_blink, d_blink = generate_co_speech_motion(
            self.wav, 4800, role="lotso", emotion="empathetic", text="当然没问题，肯定答应你！"
        )
        self.assertIn("affirm_nod", d_blink["signature_motifs"])
        blink_fr = parse_motion_frames(raw_blink)
        self.assertEqual(sum(1 for f in blink_fr if f["joints"][1] <= 145), 1)
        self.assertEqual(blink_fr[-1]["joints"][1], 180)

        # 3. Negation: Buzz shakes waist left-right
        raw_no, d_no = generate_co_speech_motion(
            self.wav, 4800, role="buzz", emotion="serious", text="不行，这个决定是错误的。"
        )
        self.assertIn("negate_shake", d_no["signature_motifs"])
        no_fr = parse_motion_frames(raw_no)
        self.assertLess(min(f["joints"][3] for f in no_fr), 60)
        self.assertGreater(max(f["joints"][3] for f in no_fr), 120)

        # 4. Welcome: both hands raised to max height
        raw_wel, d_wel = generate_co_speech_motion(
            self.wav, 4800, role="jessie", emotion="excited", text="热烈欢迎大家的到来！"
        )
        self.assertIn("welcome_open", d_wel["signature_motifs"])
        wel_fr = parse_motion_frames(raw_wel)
        self.assertGreaterEqual(max(f["joints"][0] for f in wel_fr), 95)
        self.assertGreaterEqual(max(f["joints"][2] for f in wel_fr), 95)

        # 5. Farewell: right arm raised high and waved repeatedly while left arm stays relaxed
        raw_bye, d_bye = generate_co_speech_motion(
            self.wav, 4800, role="buzz", emotion="empathetic", text="祝你一路顺风，明天见拜拜！"
        )
        self.assertIn("farewell_wave", d_bye["signature_motifs"])
        bye_fr = parse_motion_frames(raw_bye)
        self.assertLessEqual(min(f["joints"][1] for f in bye_fr), 30)
        self.assertGreater(max(f["joints"][1] for f in bye_fr[:-2]) - min(f["joints"][1] for f in bye_fr[:-2]), 50)
        self.assertGreaterEqual(min(f["joints"][0] for f in bye_fr[:3]), 140)

    def test_intro_outro_sfx_window_suppresses_curtain_gestures(self):
        raw, diag = generate_co_speech_motion(
            self.wav, 4800, role="woody", emotion="excited", text="大家好，欢迎来到玩具剧场！",
            speech_window_ms=(1500, 3300),
        )
        events = diag.get("gesture_events") or []
        self.assertTrue(len(events) >= 1)
        self.assertTrue(all(1500 <= ev["time_ms"] <= 3300 for ev in events), events)
        fr = parse_motion_frames(raw)
        # First 1.0s (during intro SFX before opening transition) stays calmly at rest pose
        intro_frames = []
        t = 0
        for f in fr:
            intro_frames.append(f)
            t += f["speed"] * 50 + f["delay"] * 100
            if t >= 1000:
                break
        self.assertTrue(all(f["joints"][:4] == fr[0]["joints"][:4] for f in intro_frames))


if __name__ == "__main__":
    unittest.main()
