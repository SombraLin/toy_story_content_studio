import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from studio.content_tracks import frames, milliseconds
from studio.core import ROOT
from studio.woody_speech_motion import generate_woody_speech_action, load_woody_catalog


class WoodySpeechMotionTests(unittest.TestCase):
    def test_generates_expanded_speech_action_matching_studio_audio_and_tracks(self):
        sample = ROOT / "data" / "audio" / "woody1101.mp3"
        if not sample.is_file():
            self.skipTest("woody1101.mp3 not present")

        binary, diag = generate_woody_speech_action(
            sample,
            6120,
            emotion="excited",
            text="大家听我说，这可是个大消息！",
            audio_code=0x0201,
            seed_material="woody1101-test",
        )
        self.assertEqual(diag["engine"], "woody_speech_v1")
        self.assertTrue(diag["continuous"])
        self.assertEqual(diag["profile"], "intense")
        self.assertGreater(diag["delay_frame_count"], 0)
        self.assertEqual(binary[57:59], b"\x02\x01")

        # Verify studio content_tracks.frames() contract (strips audio triggers & enforces expanded bounds)
        rows = frames(binary)
        self.assertEqual(milliseconds(rows), 6100)
        catalog = load_woody_catalog()
        self.assertEqual(tuple(rows[-1][7:55]), catalog.stand_joints)

    def test_fallback_without_audio_file_satisfies_duration_and_resting_pose(self):
        binary, diag = generate_woody_speech_action(
            None,
            2000,
            emotion="sad",
            text="好吧……",
            audio_code=0xFCFC,
            seed_material="fallback",
        )
        rows = frames(binary)
        self.assertEqual(milliseconds(rows), 2000)
        self.assertEqual(diag["profile"], "calm")
        self.assertEqual(tuple(rows[-1][7:55]), load_woody_catalog().stand_joints)

    def test_publish_device_continuation_uses_woody_speech_for_solo_only(self):
        import scripts.publish_device_continuation as builder

        sample = ROOT / "data" / "audio" / "woody1101.mp3"
        if not sample.is_file():
            self.skipTest("woody1101.mp3 not present")
        peer_root = ROOT.parent / "aliyun_realtime_mock" / "assets" / "peer-greetings"
        if not peer_root.is_dir():
            self.skipTest("aliyun_realtime_mock peer-greetings not present")

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            snap_dir = tmp_path / "job"
            snap_dir.mkdir()
            raw = sample.read_bytes()
            audio_file = snap_dir / "01_woody.mp3"
            audio_file.write_bytes(raw)
            snapshot = {
                "custom_work_id": "test-woody-solo",
                "publication_fingerprint": "a" * 64,
                "draft": {
                    "source": "custom-test-woody-solo",
                    "partner": "",
                    "revision": 1,
                    "data": {
                        "title": "胡迪独白测试",
                        "creation_mode": "custom",
                        "performance_mode": "solo",
                        "main_role": "woody",
                        "partner": None,
                        "purpose": "content",
                        "lines": [
                            {
                                "speaker_id": "woody",
                                "text": "嘿伙计，咱们一起出发！",
                                "emotion": "excited",
                                "audio_source": "tts",
                            }
                        ],
                    },
                },
                "speech": [
                    {
                        "index": 1,
                        "speaker_id": "woody",
                        "text": "嘿伙计，咱们一起出发！",
                        "emotion": "excited",
                        "model": "qwen-audio-3.1-tts-flash",
                        "file": "01_woody.mp3",
                        "bytes": len(raw),
                        "sha256": hashlib.sha256(raw).hexdigest(),
                        "duration_ms": 6165,
                        "fingerprint": "b" * 64,
                    }
                ],
            }
            snap_path = snap_dir / "snapshot.json"
            snap_path.write_text(json.dumps(snapshot, ensure_ascii=False))
            out_root = tmp_path / "pack"
            result = builder.build(snap_path, peer_root, 50004, out_root)
            manifest = json.loads((out_root / "v50004" / "manifest.json").read_text())
            line = manifest["scripts"][0]["lines"][0]
            self.assertEqual(line["action_diagnostics"]["engine"], "woody_speech_v1")
            self.assertTrue(line["action_diagnostics"]["continuous"])
            self.assertEqual(result["actions"][0]["source"], "woody_speech_v1:intense")

    def test_audiobook_import_and_chapter_actions_compile_with_woody_speech(self):
        import zipfile
        from studio.audiobook_performance import import_package
        from studio.content_tracks import chapter_actions

        sample = ROOT / "data" / "audio" / "woody1101.mp3"
        if not sample.is_file():
            self.skipTest("woody1101.mp3 not present")
        library = ROOT.parent / "aliyun_realtime_mock" / "assets" / "action-library"
        if not library.is_dir():
            self.skipTest("action-library not present")

        raw = sample.read_bytes()
        perf = {
            "schemaVersion": "audiobook-performance-1.0",
            "kind": "single_role_audiobook",
            "roleId": "woody",
            "dollId": "MINI-WOODY",
            "clock": "chapter_audio_position_ms",
            "outsideCueBehavior": "idle",
            "status": "ready",
            "chapter": {"title": "胡迪测试章", "durationMs": 6165},
            "audio": {
                "file": "chapter/chapter.mp3",
                "format": "mp3",
                "bytes": len(raw),
                "sha256": hashlib.sha256(raw).hexdigest(),
            },
            "pending": [],
            "omitted": [],
            "cues": [
                {
                    "cueId": "u1/l1",
                    "unitId": "u1",
                    "lineId": "l1",
                    "roleId": "woody",
                    "dollId": "MINI-WOODY",
                    "character": "胡迪",
                    "text": "大家都听见了吗？",
                    "startMs": 200,
                    "endMs": 6000,
                    "durationMs": 5800,
                    "needsReview": False,
                    "timingSource": "original_decoded_audio",
                }
            ],
            "dialogueTimeline": {
                "schemaVersion": "audiobook-dialogue-timeline-1.0",
                "kind": "chapter_dialogue_timeline",
                "clock": "chapter_audio_position_ms",
                "chapter": {"title": "胡迪测试章", "durationMs": 6165},
                "audio": {
                    "file": "chapter/chapter.mp3",
                    "format": "mp3",
                    "bytes": len(raw),
                    "sha256": hashlib.sha256(raw).hexdigest(),
                },
                "status": "ready",
                "pending": [],
                "omitted": [],
                "cues": [
                    {
                        "cueId": "u1/l1",
                        "unitId": "u1",
                        "lineId": "l1",
                        "character": "胡迪",
                        "roleType": "character",
                        "text": "大家都听见了吗？",
                        "startMs": 200,
                        "endMs": 6000,
                        "durationMs": 5800,
                        "needsReview": False,
                        "clipped": False,
                        "timingSource": "original_decoded_audio",
                    }
                ],
            },
        }
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            pkg = tmp_path / "chap.zip"
            with zipfile.ZipFile(pkg, "w") as z:
                z.writestr("performance.json", json.dumps(perf, ensure_ascii=False))
                z.writestr("chapter/chapter.mp3", raw)
            imported = import_package(pkg, tmp_path / "out", action_library=library)
            built = json.loads((imported / "performance.json").read_text())
            self.assertEqual(built["motion"]["mode"], "multi_role_speech_dance_listener_v1")
            self.assertEqual(len(built["motion"]["actions"]), 1)
            self.assertEqual(built["motion"]["actions"][0]["diagnostics"]["algorithm"], "co_speech_gesture_v4")
            track_bin, track_diag = chapter_actions(built, imported, bytes(load_woody_catalog().stand_joints))
            self.assertGreater(len(track_bin), 0)
            self.assertEqual(track_diag["duration_ms"], 6200)

    def test_regenerate_woody_solo_native_upgrades_pool_and_is_idempotent(self):
        import importlib.util
        import uuid
        from realtime_mock.authored_actions import match
        from realtime_mock.peer_greetings import recommend
        from scripts.regenerate_woody_solo_native import regenerate
        from studio.native_registry import opener
        from studio.release_library import inventory, update_pool

        sample = ROOT / "data" / "audio" / "woody1101.mp3"
        if not sample.is_file():
            self.skipTest("woody1101.mp3 not present")
        peer_src = ROOT.parent / "aliyun_realtime_mock"
        if not (peer_src / "assets" / "action-library").is_dir():
            self.skipTest("aliyun_realtime_mock assets not present")

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            peer = tmp_path / "peer"
            data_dir = tmp_path / "data"
            root = peer / "assets" / "peer-greetings"
            root.mkdir(parents=True)
            shutil.copytree(peer_src / "assets" / "action-library", peer / "assets" / "action-library")
            shutil.copytree(peer_src / "assets" / "native-performances", peer / "assets" / "native-performances")
            for v in (50001, 50003):
                (root / f"v{v}").mkdir()
                shutil.copyfile(peer_src / f"assets/peer-greetings/v{v}/manifest.json", root / f"v{v}/manifest.json")
            (root / "device-bindings.json").write_text(json.dumps({"schema_version": 1, "bindings": {}}))
            (peer / "scripts").mkdir()
            shutil.copyfile(peer_src / "scripts" / "release_bundle.py", peer / "scripts" / "release_bundle.py")
            spec = importlib.util.spec_from_file_location("rb_test", peer / "scripts" / "release_bundle.py")
            helper = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(helper)

            # Seed one enabled legacy Woody solo native continuation (v50004)
            v_dir = root / "v50004"
            line_dir = v_dir / "wb_greeting_01"
            line_dir.mkdir(parents=True)
            raw_mp3 = sample.read_bytes()
            raw_bin, legacy_diag = match("MINI-WOODY", 6120, root=peer / "assets" / "action-library", seed="legacy", continuous=True)
            lines = []
            for i in range(1, 5):
                mp3_rel = f"wb_greeting_01/{i:02d}_woody.mp3"
                bin_rel = f"wb_greeting_01/{i:02d}_woody.bin"
                (v_dir / mp3_rel).write_bytes(raw_mp3)
                (v_dir / bin_rel).write_bytes(raw_bin)
                lines.append({
                    "index": i,
                    "speaker_id": "woody",
                    "text": f"大家都听见了？第{i}句！",
                    "emotion": "serious",
                    "file": mp3_rel,
                    "sha256": hashlib.sha256(raw_mp3).hexdigest(),
                    "bytes": len(raw_mp3),
                    "normalization": {"loudness_matched": True},
                    "audio_duration_ms": 6120,
                    "duration_ms": 16120,
                    "playback_type": "generated_url",
                    "action": {
                        "file": bin_rel,
                        "sha256": hashlib.sha256(raw_bin).hexdigest(),
                        "bytes": len(raw_bin),
                    },
                    "action_diagnostics": legacy_diag,
                })
            cid = "cp-" + uuid.uuid4().hex
            manifest = {
                "schema_version": 1,
                "pack_id": "woody_buzz_peer_greetings",
                "version": 50004,
                "gap_ms": 280,
                "model": "qwen-audio-3.1-tts-flash",
                "kind": "native_solo_continuations",
                "studio": {
                    "source": "woody-action-01",
                    "partner": "solo",
                    "draft_revision": 1,
                    "publication_fingerprint": "f" * 64,
                    "content_id": cid,
                },
                "scripts": [{
                    "id": "wb_greeting_01",
                    "title": "旧动作胡迪独白",
                    "roles": ["woody"],
                    "performance_mode": "solo",
                    "main_role": "woody",
                    "opener": opener("woody-action-01", "solo"),
                    "lines": lines,
                }],
            }
            (v_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False))
            pool, bindings, _ = update_pool(root, 50004, 1, True, published_at=12345.0)
            (root / "latest.json").write_text(json.dumps(pool))
            (root / "device-bindings.json").write_text(json.dumps(bindings))
            files = helper.managed(peer)
            (peer / "release-manifest.json").write_text(json.dumps({"release_id": "base", "files": files, "content_sha256": helper.digest(files)}))

            dry = regenerate(peer, data_dir, dry_run=True)
            self.assertEqual(dry["count"], 1)
            self.assertEqual(dry["targets"][0]["version"], 50004)

            res = regenerate(peer, data_dir)
            self.assertEqual(res["count"], 1)
            new_ver = res["regenerated"][0]["new_version"]
            self.assertEqual(new_ver, 50005)
            helper.verify(peer)

            pick = recommend(root, "woody", "solo", "-", True)
            self.assertEqual(pick["version"], new_ver)
            new_manifest = json.loads((root / f"v{new_ver}/manifest.json").read_text())
            self.assertTrue(all(l["action_diagnostics"]["engine"] == "woody_speech_v1" for l in new_manifest["scripts"][0]["lines"]))

            # Old version disabled, new version enabled, published_at preserved
            inv = {c["version"]: c for c in inventory(root)["contents"]}
            self.assertFalse(inv[50004]["enabled"])
            self.assertTrue(inv[new_ver]["enabled"])
            self.assertEqual(inv[new_ver]["published_at"], 12345.0)

            # Second run must be idempotent
            again = regenerate(peer, data_dir)
            self.assertEqual(again["count"], 0)


if __name__ == "__main__":
    unittest.main()
