"""Unit & HTTP tests for dynamic_tempo_rhythm segment/group editing layer."""
import copy
import json
import shutil
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from server import Server
from studio.core import Problem, ROOT, Studio
from studio.debug_editor import profile as editor_profile, validate as validate_editor
from studio.dynamic_tempo_motion import (
    PLAN_SCHEMA,
    generate_dynamic_tempo_motion,
    motif_catalog,
    validate_segment_plan,
)
from studio.motion_library import normalize_style
from studio.ws_bridge import parse_motion_frames


def synthetic_dance_analysis(duration_ms=48000, bpm=120.0):
    period = 60.0 / bpm
    beats = [0.25 + i * period for i in range(int((duration_ms / 1000.0 - 0.25) / period))]
    hop_ms = 20
    n = duration_ms // hop_ms
    rms, feats = [], []
    for i in range(n):
        t = i * hop_ms / 1000.0
        if t < 8.0 or t >= 40.0:
            rms.append(0.04)
            feats.append([0.5] * 8)
        elif 16.0 <= t < 32.0:
            rms.append(0.28)
            feats.append([3.5] * 8)
        else:
            rms.append(0.15)
            feats.append([1.5] * 8)
    return {
        "rms_envelope": rms,
        "timbre_features": feats,
        "beats": beats,
        "bpm": bpm,
        "reliable": True,
        "confidence": 0.85,
        "beat_count": len(beats),
        "tempo_prominence": 0.8,
        "analysis_hop_ms": hop_ms,
        "silence": False,
    }


class DynamicTempoSegmentTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.audio = Path(self.tmp.name) / "dance.mp3"
        self.audio.write_bytes(b"synthetic dance track for dynamic_tempo segment tests")
        self.addCleanup(self.tmp.cleanup)
        self.analysis = synthetic_dance_analysis()

    def _style(self, role="woody", **extra):
        return normalize_style(
            {"type": "music", "intensity": "intense", "amplitude": 1.0, "algorithm": "dynamic_tempo_rhythm", **extra},
            role,
        )

    def test_default_generates_contiguous_segment_plan_for_all_six_dolls(self):
        for role in ("woody", "buzz", "jessie", "rex", "alien", "lotso"):
            with self.subTest(role=role):
                style = self._style(role)
                raw, diag = generate_dynamic_tempo_motion(
                    self.audio, 48000, style, role=role, _analysis=self.analysis
                )
                plan = diag["group_plan"]
                self.assertEqual(plan["schema"], PLAN_SCHEMA)
                validate_segment_plan(plan, 48000, role)
                self.assertGreaterEqual(len(plan["segments"]), 2)
                self.assertEqual(plan["segments"][0]["start_ms"], 0)
                self.assertEqual(plan["segments"][-1]["end_ms"], 48000)

                # Re-rendering the exact plan produces valid motion
                raw2, diag2 = generate_dynamic_tempo_motion(
                    self.audio, 48000, style, role=role, _analysis=self.analysis, plan=plan
                )
                self.assertEqual(diag2["plan_source"], "edited")
                self.assertEqual(diag2["duration_ms"], 48000)
                self.assertGreater(len(raw2), 0)

    def test_edit_rate_motif_amp_and_boundary_changes_output(self):
        style = self._style("woody")
        raw0, diag0 = generate_dynamic_tempo_motion(
            self.audio, 48000, style, role="woody", _analysis=self.analysis
        )
        plan = copy.deepcopy(diag0["group_plan"])

        # Change segment 0 to 2x climax_2x at medium amp
        p1 = copy.deepcopy(plan)
        p1["segments"][0]["rate"] = 2.0
        p1["segments"][0]["motif"] = "climax_2x"
        p1["segments"][0]["amp"] = 0.8
        raw1, diag1 = generate_dynamic_tempo_motion(
            self.audio, 48000, style, role="woody", _analysis=self.analysis, plan=p1
        )
        self.assertNotEqual(raw0, raw1)
        self.assertEqual(diag1["group_timeline"][0]["motif"], "climax_2x")

        # Change segment 1 to stand (rate=0)
        p2 = copy.deepcopy(plan)
        p2["segments"][1]["rate"] = 0.0
        raw2, diag2 = generate_dynamic_tempo_motion(
            self.audio, 48000, style, role="woody", _analysis=self.analysis, plan=p2
        )
        self.assertNotEqual(raw0, raw2)
        self.assertEqual(diag2["group_timeline"][1]["beats"], 0)

    def test_validate_segment_plan_rejects_broken_structures(self):
        style = self._style("woody")
        _, diag = generate_dynamic_tempo_motion(
            self.audio, 48000, style, role="woody", _analysis=self.analysis
        )
        plan = diag["group_plan"]

        bad_gap = copy.deepcopy(plan)
        bad_gap["segments"][0]["end_ms"] -= 100
        with self.assertRaises(ValueError):
            validate_segment_plan(bad_gap, 48000, "woody")

        bad_rate = copy.deepcopy(plan)
        bad_rate["segments"][0]["rate"] = 3.0
        with self.assertRaises(ValueError):
            validate_segment_plan(bad_rate, 48000, "woody")

        bad_motif = copy.deepcopy(plan)
        bad_motif["segments"][0]["motif"] = "no_such_motif"
        with self.assertRaises(ValueError):
            validate_segment_plan(bad_motif, 48000, "woody")

    def test_debug_editor_validates_embedded_segment_plan(self):
        style = self._style("woody")
        raw, diag = generate_dynamic_tempo_motion(
            self.audio, 48000, style, role="woody", _analysis=self.analysis
        )
        frames = parse_motion_frames(raw)
        cfg = editor_profile("MINI-WOODY")
        n = 48000 // 50
        project = {
            "schema_version": 1,
            "doll_id": "MINI-WOODY",
            "tick_ms": 50,
            "duration_ticks": n,
            "audio_duration_ms": 48000,
            "profile": cfg,
            "source": [cfg["stand"][:] for _ in range(n + 1)],
            "anchors": [],
            "beats": [],
            "group_plan": diag["group_plan"],
            "group_timeline": diag["group_timeline"],
        }
        validated, packed = validate_editor(project, frames, "MINI-WOODY")
        self.assertEqual(validated["group_plan"], diag["group_plan"])
        self.assertEqual(len(packed), len(raw))

        bad = copy.deepcopy(project)
        bad["group_plan"]["segments"][0]["rate"] = 9.0
        with self.assertRaises(Problem):
            validate_editor(bad, frames, "MINI-WOODY")

    def test_frontend_group_editor_mutations_pass_python_validation(self):
        if not shutil.which("node"):
            self.skipTest("node required")
        subprocess.run(["node", "--check", str(ROOT / "web/group-editor.js")], check=True)
        subprocess.run(["node", "--check", str(ROOT / "web/servo-debug.js")], check=True)

        style = self._style("woody")
        _, diag = generate_dynamic_tempo_motion(
            self.audio, 48000, style, role="woody", _analysis=self.analysis
        )
        plan = diag["group_plan"]
        script = f"""
const assert = require('node:assert/strict');
const GE = require({json.dumps(str(ROOT / 'web/group-editor.js'))});
let p = {json.dumps(plan)};
const results = [];

// 1. setRate, setMotif, setAmp
const s0 = p.segments[0].id;
p = GE.setRate(p, s0, 2);
p = GE.setMotif(p, s0, 'climax_2x');
p = GE.setAmp(p, s0, 0.8);
results.push(p);

// 2. moveBoundary
if (p.segments.length >= 2) {{
  const targetMs = p.segments[0].end_ms + 1000;
  p = GE.moveBoundary(p, s0, targetMs);
  assert.equal(p.segments[0].end_ms, p.segments[1].start_ms);
  results.push(p);
}}

// 3. splitAt + mergeNext
const mid = Math.round((p.segments[0].start_ms + p.segments[0].end_ms) / 2);
const sp = GE.splitAt(p, mid);
p = sp.plan;
results.push(p);
p = GE.mergeNext(p, p.segments[0].id);
results.push(p);

process.stdout.write(JSON.stringify(results));
"""
        out = subprocess.check_output(["node", "-e", script], text=True)
        mutated = json.loads(out)
        self.assertGreaterEqual(len(mutated), 4)
        for mp in mutated:
            validate_segment_plan(mp, 48000, "woody")
            raw, d = generate_dynamic_tempo_motion(
                self.audio, 48000, style, role="woody", _analysis=self.analysis, plan=mp
            )
            self.assertEqual(d["duration_ms"], 48000)
            self.assertGreater(len(raw), 0)


class DynamicTempoSegmentHTTPTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.studio = Studio(self.tmp.name)
        self.server = Server(("127.0.0.1", 0), self.studio, "test-access-code-123456")
        user = self.server.staff.create(
            {"username": "editor", "name": "编辑员工", "password": "test-password-123456"},
            bootstrap=True,
        )
        self.cookie = self.server.staff.session(user["id"])
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_port}"
        wav = Path(self.tmp.name) / "beat.wav"
        subprocess.run(
            ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=12.0", "-y", str(wav)],
            check=True,
        )
        tok, _ = self.server.debug_media.register(audio_path=wav)
        self.audio_url = f"debug-media/{tok}/audio.mp3"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.tmp.cleanup()

    def request(self, path, data=None):
        headers = {
            "Content-Type": "application/json",
            "X-Studio-Request": "1",
            "Cookie": "studio_session=" + self.cookie,
        }
        try:
            with urlopen(
                Request(self.base + path, data=json.dumps(data).encode() if data is not None else None, headers=headers),
                timeout=30,
            ) as r:
                return r.status, json.load(r)
        except HTTPError as e:
            return e.code, json.load(e)

    def test_http_regenerate_edit_save_reopen_roundtrip(self):
        with urlopen(self.base + "/group-editor.js", timeout=10) as r:
            self.assertEqual(r.status, 200)
            self.assertIn(b"GroupEditor", r.read())

        style = {"type": "music", "intensity": "intense", "amplitude": 1.0, "algorithm": "dynamic_tempo_rhythm"}
        code, gen = self.request(
            "/api/debug/regenerate-motion",
            {"audio_url": self.audio_url, "doll_id": "MINI-WOODY", "motion_style": style},
        )
        self.assertEqual(code, 200)
        plan = gen["diagnostics"]["group_plan"]
        self.assertEqual(plan["schema"], PLAN_SCHEMA)

        # Edit segment 0: 2x, climax_2x, amp 0.8
        edited = copy.deepcopy(plan)
        edited["segments"][0]["rate"] = 2.0
        edited["segments"][0]["motif"] = "climax_2x"
        edited["segments"][0]["amp"] = 0.8
        code, ren = self.request(
            "/api/debug/render-group-plan",
            {"audio_url": self.audio_url, "doll_id": "MINI-WOODY", "motion_style": style, "plan": edited},
        )
        self.assertEqual(code, 200)
        self.assertEqual(ren["group_timeline"][0]["motif"], "climax_2x")

        cfg = editor_profile("MINI-WOODY")
        n = edited["duration_ms"] // 50
        project = {
            "schema_version": 1,
            "doll_id": "MINI-WOODY",
            "tick_ms": 50,
            "duration_ticks": n,
            "audio_duration_ms": edited["duration_ms"],
            "profile": cfg,
            "source": [cfg["stand"][:] for _ in range(n + 1)],
            "anchors": [],
            "beats": [],
            "group_plan": ren["group_plan"],
            "group_timeline": ren["group_timeline"],
            "group_style": style,
        }
        code, saved = self.request(
            "/api/debug/project/save",
            {
                "id": None,
                "revision": 0,
                "title": "电音热舞段落微调测试",
                "doll_id": "MINI-WOODY",
                "audio_url": self.audio_url,
                "project": project,
                "frames": ren["frames"],
            },
        )
        self.assertEqual(code, 200)
        self.assertEqual(saved["revision"], 1)

        code, reopened = self.request(f"/api/debug/project?id={saved['id']}")
        self.assertEqual(code, 200)
        self.assertEqual(reopened["project"]["group_plan"], ren["group_plan"])
        self.assertTrue(len(reopened.get("motif_catalog") or []) >= 9)

        # Slice preview for a single group segment
        seg0 = ren["group_timeline"][0]
        code, sl = self.request(
            "/api/debug/slice-preview",
            {
                "audio_url": self.audio_url,
                "doll_id": "MINI-WOODY",
                "frames": ren["frames"],
                "start_ms": seg0["start_ms"],
                "end_ms": min(seg0["end_ms"], seg0["start_ms"] + 4000),
            },
        )
        self.assertEqual(code, 200)
        self.assertGreater(sl["frames"], 0)
        self.assertTrue(sl["device_action_url"].endswith("/motion.sh"))
        self.assertTrue(sl["device_audio_url"].endswith("/audio.mp3"))


if __name__ == "__main__":
    unittest.main()
