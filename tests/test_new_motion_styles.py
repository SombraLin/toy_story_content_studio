import subprocess, tempfile, unittest
from pathlib import Path

from studio.doll_motion import generate_doll_motion
from studio.music_analyzer import analyze_music_profile, recommend_algorithm
from studio.ws_bridge import parse_motion_frames


def make_rhythm_wav(path: Path, seconds: float = 20.0):
    # Generate a 120 BPM pulsed tone so beat tracking and envelope extraction both have real signal
    subprocess.run([
        "ffmpeg", "-v", "error", "-y", "-f", "lavfi",
        "-i", f"aevalsrc='(0.6+0.4*sin(2*PI*2*t))*sin(2*PI*330*t)':s=16000:d={seconds}",
        "-ac", "1", "-ar", "16000", str(path),
    ], check=True)


def make_narration_wav(path: Path, seconds: float = 24.0):
    # Alternating speech-like bursts (3s on, 1s pause) with mid-frequency modulation
    subprocess.run([
        "ffmpeg", "-v", "error", "-y", "-f", "lavfi",
        "-i", f"aevalsrc='if(lt(mod(t,4),3), (0.5+0.3*sin(2*PI*5*t))*sin(2*PI*520*t), 0)':s=16000:d={seconds}",
        "-ac", "1", "-ar", "16000", str(path),
    ], check=True)


class NewMotionStylesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.rhythm_wav = Path(cls._tmp.name) / "rhythm.wav"
        cls.narration_wav = Path(cls._tmp.name) / "narration.wav"
        make_rhythm_wav(cls.rhythm_wav, 20.0)
        make_narration_wav(cls.narration_wav, 24.0)

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_all_four_new_algorithms_on_all_six_dolls(self):
        roles = ("woody", "buzz", "jessie", "rex", "alien", "lotso")
        algos = ("rock_anthem", "audiobook_listener", "kids_playful", "jazz_chill")
        for algo in algos:
            audio = self.narration_wav if algo == "audiobook_listener" else self.rhythm_wav
            dur_ms = 12000
            for role in roles:
                raw, diag = generate_doll_motion(
                    audio,
                    dur_ms,
                    role=role,
                    motion_type="music",
                    intensity="natural",
                    motion_style={"type": "music", "intensity": "natural", "algorithm": algo},
                )
                self.assertEqual(len(raw) % 59, 0, f"{algo}/{role} frame alignment failed")
                self.assertEqual(diag["algorithm"], algo)
                self.assertEqual(diag["duration_ms"], dur_ms)
                frames = parse_motion_frames(raw)
                self.assertEqual(sum(f["duration_ms"] for f in frames), dur_ms)

    def test_audiobook_listener_is_calm_low_frequency_and_restrained_vs_rock(self):
        rock_raw, rock_diag = generate_doll_motion(
            self.rhythm_wav,
            20000,
            role="woody",
            motion_type="music",
            intensity="intense",
            motion_style={"type": "music", "intensity": "intense", "algorithm": "rock_anthem"},
        )
        book_raw, book_diag = generate_doll_motion(
            self.narration_wav,
            24000,
            role="woody",
            motion_type="music",
            intensity="natural",
            motion_style={"type": "music", "intensity": "natural", "algorithm": "audiobook_listener"},
        )
        # Audiobook listener should react calmly every ~3.5-7s, far fewer frames than driving rock
        self.assertGreaterEqual(book_diag["reaction_count"], 2)
        self.assertGreaterEqual(book_diag["avg_interval_s"], 3.0)
        self.assertLess(book_diag["frames"], rock_diag["frames"])

        # Measure max 4-joint excursion from initial resting frame
        def max_excursion(raw_bytes: bytes) -> int:
            frames = parse_motion_frames(raw_bytes)
            base = frames[0]["joints"][:4]
            return max(
                max(abs(f["joints"][j] - base[j]) for j in range(4))
                for f in frames
            )

        rock_exc = max_excursion(rock_raw)
        book_exc = max_excursion(book_raw)
        self.assertGreaterEqual(book_exc, rock_exc * 0.50)  # Perceptible (>=50%) on a 10cm doll
        self.assertLess(book_exc, rock_exc)  # Clearly more restrained than rock

    def test_analyzer_routes_rock_audiobook_and_jazz(self):
        rock_analysis = {
            "silence": False,
            "bpm": 128.0,
            "confidence": 0.72,
            "tempo_prominence": 0.58,
            "percussiveness": 0.78,
            "active": [1.0] * 100,
            "energy": [0.75] * 100,
            "timbre_features": [[0.8, 0.8, 1.4, 1.5, 1.3, 1.2, 1.1, 1.0]] * 20,
            "rms_envelope": [0.4] * 100,
        }
        prof_rock = analyze_music_profile(self.rhythm_wav, 20000, _analysis=rock_analysis)
        self.assertEqual(recommend_algorithm(prof_rock, "buzz", "solo"), "rock_anthem")

        book_analysis = {
            "silence": False,
            "bpm": 0.0,
            "confidence": 0.12,
            "tempo_prominence": 0.10,
            "percussiveness": 0.18,
            "active": ([1.0] * 15 + [0.0] * 10) * 4,
            "energy": ([0.45] * 15 + [0.02] * 10) * 4,
            "timbre_features": [[0.2, 0.25, 0.9, 1.1, 0.85, 0.25, 0.2, 0.15]] * 20,
            "rms_envelope": ([0.25] * 15 + [0.01] * 10) * 4,
        }
        prof_book = analyze_music_profile(self.narration_wav, 24000, _analysis=book_analysis)
        self.assertEqual(recommend_algorithm(prof_book, "woody", "solo"), "audiobook_listener")

        jazz_analysis = {
            "silence": False,
            "bpm": 92.0,
            "confidence": 0.42,
            "tempo_prominence": 0.34,
            "percussiveness": 0.38,
            "active": [0.85] * 100,
            "energy": [0.50] * 100,
        }
        prof_jazz = analyze_music_profile(self.rhythm_wav, 20000, _analysis=jazz_analysis)
        self.assertEqual(recommend_algorithm(prof_jazz, "jessie", "solo"), "jazz_chill")


if __name__ == "__main__":
    unittest.main()
