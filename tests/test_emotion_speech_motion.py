import subprocess, tempfile, unittest
from pathlib import Path

from studio.doll_motion import generate_doll_motion
from studio.ws_bridge import parse_motion_frames


def make_speech_wav(path: Path, seconds: float = 3.6):
    subprocess.run([
        "ffmpeg", "-v", "error", "-y", "-f", "lavfi",
        "-i", f"aevalsrc='if(between(t,0.15,{seconds - 0.2}), (0.5+0.35*sin(2*PI*4*t))*sin(2*PI*480*t), 0)':s=16000:d={seconds}",
        "-ac", "1", "-ar", "16000", str(path),
    ], check=True)


class EmotionSpeechMotionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.speech_wav = Path(cls._tmp.name) / "speech.wav"
        make_speech_wav(cls.speech_wav, 3.6)

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_all_eight_emotions_across_all_six_dolls(self):
        roles = ("woody", "buzz", "jessie", "lotso", "rex", "alien")
        cases = (
            ("excited", "joy_celebrate"),
            ("angry", "angry_rage"),
            ("panicked", "panicked_nervous"),
            ("empathetic", "warm_tender"),
            ("amazed", "surprised_curious"),
            ("mischievously", "playful_tease"),
            ("serious", "sincere_proud"),
            ("sad", "sad_nostalgic"),
        )
        dur_ms = 3600
        for role in roles:
            for emo, expected_arch in cases:
                raw, diag = generate_doll_motion(
                    self.speech_wav,
                    dur_ms,
                    role=role,
                    motion_type="dialogue",
                    intensity="natural",
                    emotion=emo,
                )
                self.assertEqual(len(raw) % 59, 0, f"{role}/{emo} invalid frame size")
                self.assertEqual(diag["engine"], f"{role}_speech_v1")
                self.assertEqual(diag["emotion_archetype"], expected_arch)
                frames = parse_motion_frames(raw)
                self.assertEqual(sum(f["duration_ms"] for f in frames), dur_ms)
                if emo == "angry":
                    self.assertGreaterEqual(
                        diag["angry_shakes"],
                        5,
                        f"{role} angry should shake at least 5 times, got {diag['angry_shakes']}",
                    )

    def test_angry_is_faster_and_more_active_than_sad(self):
        angry_raw, angry_diag = generate_doll_motion(
            self.speech_wav, 3600, role="woody", motion_type="dialogue", intensity="natural", emotion="angry"
        )
        sad_raw, sad_diag = generate_doll_motion(
            self.speech_wav, 3600, role="woody", motion_type="dialogue", intensity="natural", emotion="sad"
        )
        self.assertGreaterEqual(angry_diag["angry_shakes"], 5)
        self.assertGreater(angry_diag["frames"], sad_diag["frames"])
        self.assertGreater(angry_diag["motif_steps"], sad_diag["motif_steps"])

    def test_neutral_infers_blessing_cues_cleanly(self):
        _, d_joy = generate_doll_motion(
            self.speech_wav, 3600, role="lotso", motion_type="dialogue", intensity="natural", emotion="neutral", text="生日快乐！祝你天天开心！"
        )
        _, d_warm = generate_doll_motion(
            self.speech_wav, 3600, role="lotso", motion_type="dialogue", intensity="natural", emotion="neutral", text="谢谢你一直以来的陪伴。"
        )
        self.assertEqual(d_joy["emotion_archetype"], "joy_celebrate")
        self.assertEqual(d_warm["emotion_archetype"], "warm_tender")


    def test_consecutive_same_emotion_lines_vary_and_angry_stroke_is_large(self):
        from studio.emotion_speech_motion import generate_emotion_speech_motion

        streams = []
        for v in range(3):
            raw, diag = generate_emotion_speech_motion(
                self.speech_wav, 3600, role="woody", intensity="natural", emotion="angry", variant_hint=v
            )
            self.assertGreaterEqual(diag["angry_shakes"], 5)
            streams.append(raw)
        # All 3 consecutive angry lines must produce distinct choreography
        self.assertEqual(len(set(streams)), 3)
        # Variant 0 (double-arm high shake) must have large perceptible stroke (>= 38 units on Woody's 65-unit arm)
        frames = parse_motion_frames(streams[0])
        arm_vals = [f["joints"][0] for f in frames]
        self.assertGreaterEqual(max(arm_vals) - min(arm_vals), 50)
        # Check reversal swings between adjacent shake frames are >= 38 units
        deltas = [abs(arm_vals[i] - arm_vals[i - 1]) for i in range(1, len(arm_vals))]
        big_swings = [d for d in deltas if d >= 38]
        self.assertGreaterEqual(len(big_swings), 8)


if __name__ == "__main__":
    unittest.main()
