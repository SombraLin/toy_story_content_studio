import math
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

from studio.doll_motion import INTENSITIES, MOTION_TYPES, generate_doll_motion, load_doll_catalog


class DollMotionTests(unittest.TestCase):
    def test_all_six_dolls_dialogue_and_music_across_three_intensities(self):
        with tempfile.TemporaryDirectory() as tmp:
            wav = Path(tmp) / "beat.wav"
            # Synthesize 4s rhythmic pulsed audio (120 BPM = 0.5s beats)
            subprocess.run(
                [
                    "ffmpeg", "-v", "error", "-y",
                    "-f", "lavfi",
                    "-i", "aevalsrc=0.6*sin(2*PI*440*t)*lt(mod(t\\,0.5)\\,0.15)+0.05*sin(2*PI*220*t):s=16000:d=4",
                    str(wav),
                ],
                check=True,
            )
            for role in ("woody", "buzz", "jessie", "rex", "alien", "lotso"):
                cat = load_doll_catalog(role)
                disps = {}
                for mtype in MOTION_TYPES:
                    for intensity in INTENSITIES:
                        binary, diag = generate_doll_motion(
                            wav,
                            4000,
                            role=role,
                            motion_type=mtype,
                            intensity=intensity,
                            seed_material=f"test:{role}:{mtype}:{intensity}",
                        )
                        self.assertEqual(len(binary) % 59, 0, (role, mtype, intensity))
                        frames = [binary[i : i + 59] for i in range(0, len(binary), 59)]
                        self.assertEqual(tuple(frames[-1][7:55]), cat.stand_joints, (role, mtype, intensity))
                        total_ms = sum(f[55] * 50 + f[56] * 100 for f in frames)
                        self.assertEqual(total_ms, 4000, (role, mtype, intensity))
                        self.assertEqual(diag["doll_id"], f"MINI-{role.upper()}")
                        if mtype == "dialogue":
                            self.assertEqual(diag["engine"], f"{role}_speech_v1")
                        max_disp = max(
                            sum(abs(f[7 + k] - cat.stand_joints[k]) for k in range(4))
                            for f in frames
                        )
                        disps[(mtype, intensity)] = max_disp
                self.assertLessEqual(disps[("music", "gentle")], disps[("music", "intense")] + 5, role)

    def test_buzz_and_jessie_use_calibrated_speech_engine(self):
        from studio.woody_speech_motion import load_speech_catalog

        bounds = {
            "buzz": ((10, 173), (10, 190), (10, 95), (10, 173)),
            "jessie": ((10, 100), (10, 105), (10, 100), (5, 60)),
        }
        stands = {
            "buzz": (173, 173, 60, 90),
            "jessie": (20, 60, 20, 60),
        }
        with tempfile.TemporaryDirectory() as tmp:
            wav = Path(tmp) / "speech.wav"
            subprocess.run(
                [
                    "ffmpeg", "-v", "error", "-y",
                    "-f", "lavfi",
                    "-i", "aevalsrc=0.5*sin(2*PI*300*t)*lt(mod(t\\,0.6)\\,0.25):s=16000:d=3",
                    str(wav),
                ],
                check=True,
            )
            for role in ("buzz", "jessie"):
                cat = load_speech_catalog(role)
                self.assertEqual(cat.stand_joints[:4], stands[role])
                self.assertEqual(len(cat.poses), 28)
                binary, diag = generate_doll_motion(
                    wav,
                    3000,
                    role=role,
                    motion_type="dialogue",
                    intensity="natural",
                    emotion="excited",
                    text="真的吗？太棒了！",
                    seed_material=f"speech:{role}",
                )
                self.assertEqual(diag["engine"], f"{role}_speech_v1")
                self.assertEqual(diag["doll_id"], f"MINI-{role.upper()}")
                frames = [binary[i : i + 59] for i in range(0, len(binary), 59)]
                self.assertEqual(tuple(frames[-1][7:11]), stands[role])
                for f in frames:
                    for k, (lo, hi) in enumerate(bounds[role]):
                        self.assertGreaterEqual(f[7 + k], lo, (role, k))
                        self.assertLessEqual(f[7 + k], hi, (role, k))

                # Also verify music mode uses structured continuous dance (no freeze-hold stutter)
                mb, mdi = generate_doll_motion(
                    wav,
                    3000,
                    role=role,
                    motion_type="music",
                    intensity="natural",
                    seed_material=f"dance:{role}",
                )
                self.assertEqual(mdi["engine"], f"{role}_dance_v2")
                mframes = [mb[i : i + 59] for i in range(0, len(mb), 59)]
                self.assertEqual(tuple(mframes[-1][7:11]), stands[role])
                for i in range(1, len(mframes) - 1):
                    if mframes[i][7:11] == mframes[i - 1][7:11]:
                        self.assertLessEqual(mframes[i][55], 6, (role, i))

    def test_music_algorithms_suppress_motion_in_mid_and_tail_silence(self):
        import wave
        from studio.arranged_motion import _role_rig, generate_arranged_motion
        from studio.dynamic_tempo_motion import generate_dynamic_tempo_motion
        from studio.human_choreo_motion import generate_human_choreo_motion

        with tempfile.TemporaryDirectory() as td:
            wav = Path(td) / "silent_sections.wav"
            sr = 16000
            total_s = 12
            buf = bytearray()
            for i in range(sr * total_s):
                t = i / sr
                if (0.5 <= t < 4.0) or (7.0 <= t < 9.0):
                    env = 1.0 if (int(t * 2) == int((t + 0.08) * 2)) else 0.35
                    sample = int(14000 * env * math.sin(2 * math.pi * 220 * t))
                else:
                    sample = 0
                buf.extend(struct.pack("<h", sample))
            with wave.open(str(wav), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(sr)
                wf.writeframes(bytes(buf))

            stand = tuple(round(v) for v in _role_rig("lotso")["stand"])
            base_style = {
                "type": "music",
                "intensity": "intense",
                "amplitude": 1.0,
                "pace": "normal",
                "sync_offset_ms": 0,
                "encoding": "keyframes",
            }
            runners = [
                ("human_choreo_rhythm", lambda: generate_human_choreo_motion(wav, 12000, {**base_style, "algorithm": "human_choreo_rhythm"}, role="lotso")),
                ("dynamic_tempo_rhythm", lambda: generate_dynamic_tempo_motion(wav, 12000, {**base_style, "algorithm": "dynamic_tempo_rhythm"}, role="lotso")),
                ("buzz_arrangement_d3", lambda: generate_arranged_motion(wav, 12000, {**base_style, "algorithm": "buzz_arrangement_d3", "arrangement": {}}, role="lotso")),
            ]
            for alg, fn in runners:
                raw, info = fn()
                frames = [raw[i : i + 59] for i in range(0, len(raw), 59)]
                total_ms = sum(f[55] * 50 + f[56] * 100 for f in frames)
                self.assertEqual(total_ms, 12000, alg)
                self.assertEqual(info["duration_ms"], 12000, alg)
                # Verify frames arriving well inside mid-track silence (5.2..6.8s) or tail silence (10.0..12.0s) stay at stand
                t_ms = 0
                for f in frames:
                    t_ms += f[55] * 50 + f[56] * 100
                    pose = tuple(f[7:11])
                    if (5200 <= t_ms <= 6800) or (10000 <= t_ms <= 12000):
                        max_dev = max(abs(pose[j] - stand[j]) for j in range(4))
                        self.assertLessEqual(max_dev, 2, (alg, t_ms, pose, stand))


if __name__ == "__main__":
    unittest.main()
