import base64
import json
import os
import socket
import threading
import unittest
from urllib.parse import urlsplit

from studio.ws_bridge import DEFAULT_DEBUG_TOKEN, read_frame, send_json
from tests.test_studio import HTTPTest


def _ws_connect(base_url, path, cookie=None):
    parts = urlsplit(base_url)
    sock = socket.create_connection((parts.hostname, parts.port), timeout=5)
    key = base64.b64encode(os.urandom(16)).decode("ascii")
    headers = [
        f"GET {path} HTTP/1.1",
        f"Host: {parts.netloc}",
        "Upgrade: websocket",
        "Connection: Upgrade",
        f"Sec-WebSocket-Key: {key}",
        "Sec-WebSocket-Version: 13",
    ]
    if cookie:
        headers.append(f"Cookie: {cookie}")
    sock.sendall(("\r\n".join(headers) + "\r\n\r\n").encode("ascii"))
    buf = b""
    while b"\r\n\r\n" not in buf:
        chunk = sock.recv(1)
        if not chunk:
            break
        buf += chunk
    status_line = buf.split(b"\r\n", 1)[0].decode("ascii", "replace")
    return sock, status_line


def _send_masked_json(sock, obj):
    payload = json.dumps(obj).encode("utf-8")
    mask = os.urandom(4)
    n = len(payload)
    if n < 126:
        header = bytes([0x81, 0x80 | n]) + mask
    else:
        header = bytes([0x81, 0x80 | 126]) + n.to_bytes(2, "big") + mask
    masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
    sock.sendall(header + masked)


class WsBridgeTests(HTTPTest):
    def test_device_and_console_relay_servo_pose(self):
        # Reject bad device token
        bad_sock, status = _ws_connect(self.base, "/ws/device?sn=SNTEST01&doll_id=MINI-BUZZ&token=wrong")
        bad_sock.close()
        self.assertIn("403", status)

        dev_sock, status = _ws_connect(
            self.base,
            f"/ws/device?sn=SNTEST01&doll_id=MINI-BUZZ&token={DEFAULT_DEBUG_TOKEN}",
        )
        self.assertIn("101", status)
        try:
            self.login()
            # Unbound device must NOT be listed and console WS must be rejected (403)
            with self.request("/api/debug/devices") as resp:
                self.assertEqual(json.load(resp)["devices"], [])
            jar = next(h.cookiejar for h in self.client.handlers if hasattr(h, "cookiejar"))
            cookie_hdr = "; ".join(f"{c.name}={c.value}" for c in jar)
            denied_sock, denied_status = _ws_connect(self.base, "/ws/console?sn=SNTEST01", cookie=cookie_hdr)
            denied_sock.close()
            self.assertIn("403", denied_status)

            # App requests 4-digit pair code, staff binds with it
            with self.request("/api/debug/pair-code", {"sn": "SNTEST01", "doll_id": "MINI-BUZZ", "token": DEFAULT_DEBUG_TOKEN}) as resp:
                pair = json.load(resp)
            self.assertEqual(len(pair["code"]), 4)
            self.assertTrue(pair["code"].isdigit())

            with self.request("/api/debug/pair-bind", {"code": pair["code"]}) as resp:
                bound = json.load(resp)
            self.assertEqual(bound["sn"], "SNTEST01")
            self.assertEqual(bound["doll_id"], "MINI-BUZZ")
            self.assertTrue(bound["online"])

            with self.request("/api/debug/devices") as resp:
                devices = json.load(resp)["devices"]
            self.assertEqual(len(devices), 1)
            self.assertEqual(devices[0]["sn"], "SNTEST01")
            self.assertEqual(devices[0]["doll_id"], "MINI-BUZZ")

            con_sock, con_status = _ws_connect(self.base, "/ws/console?sn=SNTEST01", cookie=cookie_hdr)
            self.assertIn("101", con_status)
            try:
                _, raw_state = read_frame(con_sock)
                state = json.loads(raw_state)
                self.assertTrue(state["online"])
                self.assertEqual(state["doll_id"], "MINI-BUZZ")

                _send_masked_json(con_sock, {"cmd": "servo_pose", "mode": "frame", "speed": 6, "joints": [120, 130, 60, 90]})
                _, raw_cmd = read_frame(dev_sock)
                cmd = json.loads(raw_cmd)
                self.assertEqual(cmd, {"cmd": "servo_pose", "mode": "frame", "speed": 6, "joints": [120, 130, 60, 90]})

                _send_masked_json(dev_sock, {"event": "ack", "cmd": "servo_pose", "ok": True, "control_mode": "frame", "mcu_cmd": 1})
                _, raw_ack = read_frame(con_sock)
                self.assertEqual(json.loads(raw_ack), {"event": "ack", "cmd": "servo_pose", "ok": True, "control_mode": "frame", "mcu_cmd": 1})

                # Doll change via HTTP endpoint pushes doll_changed to console
                with self.request("/api/debug/device-doll", {"sn": "SNTEST01", "doll_id": "MINI-WOODY", "token": DEFAULT_DEBUG_TOKEN}) as resp:
                    self.assertTrue(json.load(resp)["changed"])
                _, raw_doll = read_frame(con_sock)
                self.assertEqual(json.loads(raw_doll), {"event": "doll_changed", "sn": "SNTEST01", "doll_id": "MINI-WOODY"})

                _send_masked_json(
                    con_sock,
                    {
                        "cmd": "action_play",
                        "audio_url": "http://example.com/a.mp3",
                        "action_url": "http://example.com/m.sh",
                    },
                )
                _, raw_play = read_frame(dev_sock)
                self.assertEqual(
                    json.loads(raw_play),
                    {
                        "cmd": "action_play",
                        "audio_url": "http://example.com/a.mp3",
                        "action_url": "http://example.com/m.sh",
                    },
                )
            finally:
                con_sock.close()

            with self.request("/api/debug/pair-unbind", {"sn": "SNTEST01"}) as resp:
                self.assertTrue(json.load(resp)["ok"])
            with self.request("/api/debug/devices") as resp:
                self.assertEqual(json.load(resp)["devices"], [])
        finally:
            dev_sock.close()

    def test_debug_media_upload_compile_and_published(self):
        import io
        import urllib.request
        import wave
        from studio.ws_bridge import pack_motion_frames

        self.login()
        with self.request("/api/debug/published") as resp:
            pub = json.load(resp)
        self.assertIn("contents", pub)

        raw_sh = pack_motion_frames([
            {"loop": 0, "joints": [10, 20, 30, 40], "speed": 6, "delay": 2},
            {"loop": 1, "joints": [50, 60, 70, 80], "speed": 8, "delay": 4},
        ])
        req = urllib.request.Request(
            f"{self.base}/api/debug/upload-action",
            data=raw_sh,
            method="POST",
            headers={"Content-Type": "application/octet-stream", "X-Studio-Request": "1"},
        )
        with self.client.open(req) as resp:
            up_act = json.load(resp)
        self.assertEqual(len(up_act["frames"]), 2)
        self.assertEqual(up_act["frames"][0]["joints"], [10, 20, 30, 40])
        self.assertTrue(up_act["action_url"].startswith("debug-media/"))

        with urllib.request.urlopen(f"{self.base}/{up_act['action_url']}") as resp:
            self.assertEqual(resp.read(), raw_sh)

        edited = [
            {"loop": 0, "joints": [15, 25, 35, 45], "speed": 10, "delay": 1},
            {"loop": 0, "joints": [55, 65, 75, 85], "speed": 12, "delay": 3},
        ]
        with self.request("/api/debug/compile-frames", {"frames": edited}) as resp:
            comp = json.load(resp)
        self.assertEqual(comp["bytes"], 118)
        with urllib.request.urlopen(f"{self.base}/{comp['action_url']}") as resp:
            compiled_bytes = resp.read()
        self.assertEqual(compiled_bytes[7:11], bytes([15, 25, 35, 45]))

        wav_buf = io.BytesIO()
        with wave.open(wav_buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(8000)
            wf.writeframes(b"\x00\x10" * 16000)
        req_au = urllib.request.Request(
            f"{self.base}/api/debug/upload-audio",
            data=wav_buf.getvalue(),
            method="POST",
            headers={"Content-Type": "application/octet-stream", "X-Studio-Request": "1"},
        )
        with self.client.open(req_au) as resp:
            up_au = json.load(resp)
        self.assertGreater(up_au["duration"], 0.3)
        self.assertTrue(len(up_au["peaks"]) > 0)
        with urllib.request.urlopen(f"{self.base}/{up_au['audio_url']}") as resp:
            self.assertGreater(len(resp.read()), 100)

        with self.request(
            "/api/debug/regenerate-motion",
            {
                "audio_url": up_au["audio_url"],
                "doll_id": "MINI-BUZZ",
                "motion_style": {"type": "dialogue", "intensity": "natural"},
            },
        ) as resp:
            regen = json.load(resp)
        self.assertGreater(len(regen["frames"]), 0)
        self.assertTrue(regen["action_url"].startswith("debug-media/"))

        with self.request(
            "/api/debug/publish",
            {
                "audio_url": up_au["audio_url"],
                "action_url": regen["action_url"],
                "doll_id": "MINI-BUZZ",
                "title": "调试台直发测试",
            },
        ) as resp:
            pub_res = json.load(resp)
        self.assertTrue(pub_res["content_id"].startswith("ab_"))
        self.assertEqual(pub_res["title"], "调试台直发测试")

        with self.request("/api/debug/published") as resp:
            pub_after = json.load(resp)
        self.assertTrue(any(c["content_id"] == pub_res["content_id"] for c in pub_after["contents"]))
        self.assertTrue(len(pub_after.get("algorithms", [])) > 0)


for name in list(HTTPTest.__dict__):
    if name.startswith("test_") and name not in WsBridgeTests.__dict__:
        setattr(WsBridgeTests, name, None)
