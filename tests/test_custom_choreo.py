import json, subprocess, tempfile, threading, unittest
from pathlib import Path
from urllib.request import Request, urlopen

from server import Server
from studio.core import Studio
from studio.doll_motion import generate_doll_motion
from studio.ws_bridge import parse_motion_frames


class FakeAccounts:
    def verify(self, headers):
        if headers.get("apptoken") == "ok" and headers.get("refreshtoken") == "ok":
            return "user_99"
        from studio.app_content import fail
        fail("UNAUTHENTICATED", "请先登录", 401)

    def owns(self, headers, sns):
        return None


def make_rhythm_wav(seconds: float = 12.0) -> bytes:
    return subprocess.check_output([
        "ffmpeg", "-v", "error", "-f", "lavfi",
        "-i", f"aevalsrc='(0.6+0.4*sin(2*PI*2*t))*sin(2*PI*330*t)':s=16000:d={seconds}",
        "-ac", "1", "-ar", "16000", "-f", "wav", "pipe:1",
    ])


class CustomChoreoTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.wav_path = Path(self.tmp.name) / "beat.wav"
        self.wav_bytes = make_rhythm_wav(12.0)
        self.wav_path.write_bytes(self.wav_bytes)
        self.studio = Studio(Path(self.tmp.name) / "studio")
        self.code = "test-access-code-123456"
        self.server = Server(("127.0.0.1", 0), self.studio, self.code)
        self.server.app_content.accounts = FakeAccounts()
        self.port = self.server.server_address[1]
        self.base = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.cookie = self._login()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def _login(self):
        req = Request(
            f"{self.base}/api/auth/setup",
            data=json.dumps({"code": self.code,"username":"test.admin","name":"测试管理员","password":"test-password-123456"}).encode(),
            headers={"Content-Type": "application/json", "X-Studio-Request": "1"},
        )
        with urlopen(req) as r:
            return r.headers.get("Set-Cookie").split(";", 1)[0]

    def _req(self, path, data=None, headers=None):
        h = dict(headers or {})
        body = None
        if isinstance(data, (bytes, bytearray)):
            body = bytes(data)
        elif data is not None:
            body = json.dumps(data).encode()
            h.setdefault("Content-Type", "application/json")
        req = Request(f"{self.base}{path}", data=body, headers=h)
        with urlopen(req) as r:
            return r.status, r.read()

    def test_custom_choreo_parameters_change_excursion_and_density_across_all_dolls(self):
        for role in ("woody", "buzz", "jessie", "lotso", "rex", "alien"):
            raw, diag = generate_doll_motion(
                self.wav_path, 10000, role=role, motion_type="music", intensity="intense",
                motion_style={
                    "type": "music", "intensity": "intense", "algorithm": "custom_choreo",
                    "custom_params": {"amplitude": "large", "repetition": "high", "tempo": "energetic", "sharpness": "punchy", "focus": "arms"},
                },
            )
            self.assertEqual(len(raw) % 59, 0)
            self.assertEqual(diag["algorithm"], "custom_choreo")

        # Compare small/calm vs large/energetic on Woody
        raw_small, d_small = generate_doll_motion(
            self.wav_path, 12000, role="woody", motion_type="music", intensity="intense",
            motion_style={
                "type": "music", "intensity": "intense", "algorithm": "custom_choreo",
                "custom_params": {"amplitude": "small", "repetition": "high", "tempo": "calm", "sharpness": "smooth", "focus": "balanced"},
            },
        )
        raw_large, d_large = generate_doll_motion(
            self.wav_path, 12000, role="woody", motion_type="music", intensity="intense",
            motion_style={
                "type": "music", "intensity": "intense", "algorithm": "custom_choreo",
                "custom_params": {"amplitude": "large", "repetition": "low", "tempo": "energetic", "sharpness": "punchy", "focus": "balanced"},
            },
        )
        def max_exc(raw_bytes):
            fs = parse_motion_frames(raw_bytes)
            base = fs[0]["joints"][:4]
            return max(max(abs(f["joints"][j] - base[j]) for j in range(4)) for f in fs)

        self.assertLess(max_exc(raw_small), max_exc(raw_large))
        self.assertLess(d_small["beat_count"], d_large["beat_count"])

    def test_preset_crud_app_styles_and_creation_flow(self):
        admin_h = {"Cookie": self.cookie, "X-Studio-Request": "1"}
        app_h = {"apptoken": "ok", "refreshtoken": "ok"}

        # 1. Create a named preset in studio
        status, raw = self._req(
            "/api/custom-styles/create",
            data={
                "name": "高燃大摆臂",
                "params": {"amplitude": "large", "repetition": "high", "tempo": "energetic", "sharpness": "punchy", "focus": "arms"},
            },
            headers=admin_h,
        )
        self.assertEqual(status, 201)
        preset = json.loads(raw)
        self.assertTrue(preset["id"].startswith("cp_"))

        # 2. Verify preset + custom_choreo both show up in APP music styles
        status, raw = self._req("/api/v1/user-creations/music/styles?doll_id=MINI-WOODY&mode=single", headers=app_h)
        self.assertEqual(status, 200)
        styles = json.loads(raw)["styles"]
        ids = [s["id"] for s in styles]
        self.assertIn(preset["id"], ids)
        self.assertIn("custom_choreo", ids)
        custom_item = next(s for s in styles if s["id"] == "custom_choreo")
        self.assertTrue(custom_item.get("is_custom"))

        # 3. Upload a song to music library & create dance with both saved preset and ad-hoc custom_params
        status, raw = self._req(
            "/api/music-library/upload?title=DemoBeat&filename=beat.wav",
            data=self.wav_bytes,
            headers={**admin_h, "Content-Type": "application/octet-stream"},
        )
        self.assertEqual(status, 201)
        track = json.loads(raw)

        orig_gen = self.server.app_content.generate_music
        self.server.app_content.generate_music = lambda cid: None
        try:
            # 3a. Using saved preset cp_*
            status, raw = self._req(
                "/api/v1/user-creations/music",
                data={
                    "device": {"sn": "SN123456", "doll_id": "MINI-WOODY"},
                    "partner": None,
                    "title": "PresetDance",
                    "style": preset["id"],
                    "library_music_id": track["id"],
                },
                headers={**app_h, "Idempotency-Key": "idem-preset-123456"},
            )
            self.assertEqual(status, 202)
            # 3b. Using ad-hoc custom_choreo + custom_params
            status, raw = self._req(
                "/api/v1/user-creations/music",
                data={
                    "device": {"sn": "SN123456", "doll_id": "MINI-WOODY"},
                    "partner": None,
                    "title": "AdhocDance",
                    "style": "custom_choreo",
                    "custom_params": {"amplitude": "small", "repetition": "low", "tempo": "calm", "sharpness": "smooth", "focus": "head_waist"},
                    "library_music_id": track["id"],
                },
                headers={**app_h, "Idempotency-Key": "idem-adhoc-123456"},
            )
            self.assertEqual(status, 202)
        finally:
            self.server.app_content.generate_music = orig_gen

        # 4. Verify per-doll joint_labels for Lotso and single-DOF locking
        _, raw_lotso = self._req("/api/v1/user-creations/music/styles?doll_id=MINI-LOTSO&mode=single", headers=app_h)
        lotso_custom = next(s for s in json.loads(raw_lotso)["styles"] if s["id"] == "custom_choreo")
        self.assertEqual(lotso_custom["joint_labels"], ["眉毛耳朵", "眼睛", "右臂", "左臂"])

        raw_one_dof, _ = generate_doll_motion(
            self.wav_path, 8000, role="woody", motion_type="music", intensity="intense",
            motion_style={
                "type": "music", "intensity": "intense", "algorithm": "custom_choreo",
                "custom_params": {"amplitude": 90, "repetition": 4, "tempo": "normal", "sharpness": 70, "active_joints": [2]},
            },
        )
        fs = parse_motion_frames(raw_one_dof)
        base = fs[0]["joints"][:4]
        # Joints 0, 1, 3 must stay completely locked at stand; joint 2 must move vividly
        for j in (0, 1, 3):
            self.assertTrue(all(f["joints"][j] == base[j] for f in fs), f"Unselected joint {j} moved!")
        self.assertGreater(max(abs(f["joints"][2] - base[2]) for f in fs), 10)

        # 5. Delete preset
        status, _ = self._req("/api/custom-styles/delete", data={"id": preset["id"]}, headers=admin_h)
        self.assertEqual(status, 200)
        _, raw = self._req("/api/v1/user-creations/music/styles?doll_id=MINI-WOODY&mode=single", headers=app_h)
        self.assertNotIn(preset["id"], [s["id"] for s in json.loads(raw)["styles"]])

    def test_sub_four_dof_locks_every_beat_with_selected_joints(self):
        cases = [
            ("woody", [0]),
            ("woody", [0, 1]),
            ("woody", [0, 2, 3]),
            ("jessie", [2]),
            ("jessie", [0, 2]),
            ("lotso", [0]),
            ("lotso", [1]),
            ("rex", [1]),
            ("alien", [2, 3]),
        ]
        for role, aj in cases:
            raw, diag = generate_doll_motion(
                self.wav_path, 12000, role=role, motion_type="music", intensity="intense",
                motion_style={
                    "type": "music", "intensity": "intense", "algorithm": "custom_choreo",
                    "custom_params": {
                        "amplitude": 80, "repetition": 6, "tempo": "normal",
                        "sharpness": 50, "active_joints": aj,
                    },
                },
            )
            fs = parse_motion_frames(raw)
            base = fs[0]["joints"][:4]
            self.assertGreaterEqual(diag["beat_count"], 10)
            # Unselected joints must remain strictly locked at stand
            for j in range(4):
                if j not in aj:
                    self.assertTrue(
                        all(f["joints"][j] == base[j] for f in fs),
                        f"{role} aj={aj}: unselected joint {j} moved",
                    )
            self.assertEqual(diag["max_arrival_error_ms"], 0)
            # Ignore explicit waits at the current pose; actual beat moves remain visible.
            prev = base
            per_joint_hits = {j: 0 for j in aj}
            for f in fs[1:-1]:
                cur = f["joints"][:4]
                if cur == prev:
                    continue  # pre-move wait, not a musical hit
                delta = max(abs(cur[j] - prev[j]) for j in aj)
                self.assertGreaterEqual(delta, 10, f"{role} aj={aj}: dead beat (delta={delta})")
                for j in aj:
                    if abs(cur[j] - prev[j]) >= 10:
                        per_joint_hits[j] += 1
                prev = cur
            # Every selected joint must actively participate in beat hits
            for j in aj:
                self.assertGreater(per_joint_hits[j], 0, f"{role} aj={aj}: selected joint {j} never moved")


if __name__ == "__main__":
    unittest.main()
