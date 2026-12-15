"""Verify blessing default no-BGM and post-TTS title/BGM/SFX remixing with locked TTS lines."""
import json, tempfile, unittest
from unittest.mock import patch
from studio.core import Studio, ROOT, Problem
from studio.app_content import AppContent
from tests.test_app_content import Accounts


class BlessingRemixTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        sample = (ROOT.parent / "aliyun_realtime_mock/assets/peer-greetings/v50003/wb_greeting_01/01_woody.mp3").read_bytes()

        def provider(messages):
            payload = json.loads(messages[-1]["content"])
            if "lines" in payload and isinstance(payload["lines"], list):
                return {
                    "lines": [
                        {"index": l["index"], "emotion": "excited", "qwen_tts_text": f"[excited]{l['text']}"}
                        for l in payload["lines"]
                    ]
                }, {}
            return {
                "title": "生日快乐",
                "background_music": "温暖",
                "lines": [{"speaker_id": "buzz", "text": "祝你生日快乐，天天开心！", "emotion": "excited"}],
            }, {}

        self.studio = Studio(self.tmp.name, provider=provider, tts_provider=lambda *a, **kw: (sample, {}))
        self.app = AppContent(self.studio, Accounts())

    def test_default_no_bgm_and_post_tts_fast_remix_locks_text(self):
        body = {"device": {"sn": "TESTSN1", "doll_id": "MINI-BUZZ"}, "partner": None, "creation_request": "生日祝福"}
        with patch("studio.app_content.threading.Thread"):
            cid = self.app.create("owner", {}, body, "blessing-remix-create")["content_id"]
        self.app.generate(cid)
        draft = self.app.detail(cid, "owner")
        self.assertEqual(draft["status"], "draft")
        # Default must have NO background music
        self.assertEqual(draft["background_music"], "")
        self.assertTrue(len(draft["background_music_choices"]) > 0)

        with patch("studio.app_content.threading.Thread"):
            self.app.confirm("owner", {}, cid, {"revision": draft["revision"]}, "blessing-confirm-1")
        self.app.synthesize(cid)
        ready = self.app.detail(cid, "owner")
        self.assertEqual(ready["status"], "ready")
        self.assertEqual(ready["background_music"], "")
        self.assertEqual(ready["mix"], {})

        # Playback works without BGM
        pb1 = self.app.creation_playback("owner", {}, cid, {"device": body["device"], "partner": None})
        self.assertEqual(len(pb1["participants"]), 1)

        # Editing TTS text after ready must be rejected with 409 TTS_LOCKED
        base_lines = [{k: v for k, v in l.items() if k != "index"} for l in ready["lines"]]
        tampered = [{**base_lines[0], "text": "我要强行修改台词！"}]
        with self.assertRaises(Problem) as exc:
            self.app.edit("owner", {}, cid, {"revision": ready["revision"], "title": "新标题", "lines": tampered, "background_music": "温暖"})
        self.assertEqual(exc.exception.status, 409)
        self.assertIn("音频已合成", str(exc.exception))

        # Editing title + BGM on ready keeps status == ready
        edited = self.app.edit("owner", {}, cid, {"revision": ready["revision"], "title": "温暖生日祝福", "lines": base_lines, "background_music": "温暖"})
        self.assertEqual(edited["status"], "ready")
        self.assertEqual(edited["title"], "温暖生日祝福")
        self.assertEqual(edited["background_music"], "温暖")

        # Confirm + synthesize uses fast remix (does NOT re-run custom.start / TTS!)
        with patch("studio.app_content.threading.Thread"):
            self.app.confirm("owner", {}, cid, {"revision": edited["revision"]}, "blessing-confirm-2")
        with patch.object(self.app.custom, "start", side_effect=AssertionError("BGM-only remix must skip TTS/custom.start")):
            self.app.synthesize(cid)
        remixed = self.app.detail(cid, "owner")
        self.assertEqual(remixed["status"], "ready")
        self.assertEqual(remixed["background_music"], "温暖")
        self.assertEqual(remixed["mix"].get("background_music"), "温暖")

        # Removing BGM and remixing again cleanly removes mixed-pack
        cleared = self.app.edit("owner", {}, cid, {"revision": remixed["revision"], "title": "纯人声祝福", "lines": base_lines, "background_music": ""})
        with patch("studio.app_content.threading.Thread"):
            self.app.confirm("owner", {}, cid, {"revision": cleared["revision"]}, "blessing-confirm-3")
        with patch.object(self.app.custom, "start", side_effect=AssertionError("BGM removal remix must skip TTS/custom.start")):
            self.app.synthesize(cid)
        final = self.app.detail(cid, "owner")
        self.assertEqual(final["status"], "ready")
        self.assertEqual(final["background_music"], "")
        self.assertEqual(final["mix"], {})


if __name__ == "__main__":
    unittest.main()
