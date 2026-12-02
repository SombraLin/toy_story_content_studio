"""Tests for lyrical_sway choreography, music_analyzer classification, and bar/phrase segmentation."""
import subprocess
import tempfile
import unittest
from pathlib import Path

from studio.doll_motion import generate_doll_motion
from studio.music_analyzer import analyze_music_profile, recommend_algorithm


class LyricalAndAnalyzerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.audio = Path(cls.tmp.name) / "lyrical.wav"
        # Smooth continuous sine chord (no drum transients) simulating acapella/strings
        subprocess.run(
            [
                "ffmpeg", "-v", "error", "-y", "-f", "lavfi",
                "-i", "aevalsrc=0.25*sin(2*PI*440*t)*(0.6+0.4*sin(2*PI*0.35*t)):s=8000:d=12",
                "-c:a", "pcm_s16le", str(cls.audio),
            ],
            check=True,
        )

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_smooth_non_percussive_audio_routes_to_lyrical_sway(self):
        profile = analyze_music_profile(self.audio, 12000)
        self.assertEqual(profile["music_type"], "lyrical")
        self.assertEqual(recommend_algorithm(profile, "woody", "solo"), "lyrical_sway")
        self.assertGreaterEqual(len(profile["phrases"]), 1)

    def test_lyrical_sway_generates_valid_gentle_motion_for_all_six_dolls(self):
        style = {"type": "music", "intensity": "intense", "algorithm": "lyrical_sway"}
        for role in ("woody", "buzz", "jessie", "rex", "alien", "lotso"):
            with self.subTest(role=role):
                raw, diag = generate_doll_motion(
                    self.audio, 12000, role=role, motion_type="music", intensity="intense", motion_style=style, audio_code=0xFCFC
                )
                self.assertGreater(len(raw), 0)
                self.assertEqual(len(raw) % 59, 0)
                self.assertEqual(diag["engine"], "lyrical_sway_v1")
                self.assertEqual(diag["algorithm"], "lyrical_sway")
                self.assertLessEqual(diag["max_joint_velocity"], 220.0)

    def test_hiphop_classification_and_all_six_dolls_generation(self):
        fake_hiphop = {
            "silence": False,
            "bpm": 93.75,
            "confidence": 0.50,
            "tempo_prominence": 0.755,
            "percussiveness": 1.0,
            "active": [1.0] * 100,
            "energy": [0.6] * 100,
            "beats": [i * 0.64 for i in range(18)],
            "reliable": True,
            "timbre_features": [[3.2, 3.0, 2.3, 1.8, 1.3, 1.1, 1.1, 0.9]] * 100,
            "rms_envelope": [0.02] * 30 + [0.10] * 40 + [0.22] * 30,
            "analysis_hop_ms": 20,
        }
        profile = analyze_music_profile(self.audio, 12000, _analysis=fake_hiphop)
        self.assertEqual(profile["music_type"], "hiphop")
        self.assertEqual(recommend_algorithm(profile, "woody", "solo"), "hiphop_groove")

        style = {"type": "music", "intensity": "intense", "algorithm": "hiphop_groove"}
        for role in ("woody", "buzz", "jessie", "rex", "alien", "lotso"):
            with self.subTest(role=role):
                raw, diag = generate_doll_motion(
                    self.audio, 12000, role=role, motion_type="music", intensity="intense", motion_style=style, audio_code=0xFCFC
                )
                self.assertGreater(len(raw), 0)
                self.assertEqual(len(raw) % 59, 0)
                self.assertEqual(diag["engine"], "hiphop_groove_v1")
                self.assertEqual(diag["algorithm"], "hiphop_groove")


if __name__ == "__main__":
    unittest.main()
