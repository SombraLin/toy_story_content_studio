"""Pure-stdlib RFC 6455 WebSocket relay bridge for live device servo debugging."""
from __future__ import annotations

import base64
import hashlib
import json
import math
import os
import secrets
import shutil
import socket
import struct
import subprocess
import tempfile
import threading
import time
from pathlib import Path

WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
DEFAULT_DEBUG_TOKEN = os.getenv("STUDIO_WS_DEBUG_TOKEN", "robosen-servo-debug-v1")


def accept_key(client_key: str) -> str:
    digest = hashlib.sha1((client_key.strip() + WS_GUID).encode("ascii")).digest()
    return base64.b64encode(digest).decode("ascii")


def _recv_exact(sock: socket.socket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise EOFError("WebSocket closed")
        buf.extend(chunk)
    return bytes(buf)


def read_frame(sock: socket.socket, max_bytes: int = 65536) -> tuple[int, bytes]:
    b1, b2 = _recv_exact(sock, 2)
    opcode = b1 & 0x0F
    masked = bool(b2 & 0x80)
    length = b2 & 0x7F
    if length == 126:
        (length,) = struct.unpack("!H", _recv_exact(sock, 2))
    elif length == 127:
        (length,) = struct.unpack("!Q", _recv_exact(sock, 8))
    if length > max_bytes:
        raise ValueError("WebSocket frame too large")
    mask_key = _recv_exact(sock, 4) if masked else b""
    payload = _recv_exact(sock, length) if length else b""
    if masked and payload:
        payload = bytes(b ^ mask_key[i % 4] for i, b in enumerate(payload))
    return opcode, payload


def send_frame(sock: socket.socket, lock: threading.Lock, opcode: int, payload: bytes) -> None:
    n = len(payload)
    if n < 126:
        header = bytes([0x80 | opcode, n])
    elif n <= 65535:
        header = struct.pack("!BBH", 0x80 | opcode, 126, n)
    else:
        header = struct.pack("!BBQ", 0x80 | opcode, 127, n)
    with lock:
        sock.sendall(header + payload)


def send_json(sock: socket.socket, lock: threading.Lock, obj: dict) -> None:
    send_frame(sock, lock, 0x1, json.dumps(obj, ensure_ascii=False).encode("utf-8"))


class WsBridge:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._devices: dict[str, dict] = {}
        self._consoles: dict[str, set[tuple[socket.socket, threading.Lock]]] = {}

    def list_devices(self) -> list[dict]:
        with self._lock:
            return [
                {"sn": d["sn"], "doll_id": d["doll_id"], "connected_at": d["connected_at"]}
                for d in self._devices.values()
            ]

    def _broadcast_consoles(self, sn: str, msg: dict) -> None:
        with self._lock:
            targets = list(self._consoles.get(sn, ()))
        for sock, lock in targets:
            try:
                send_json(sock, lock, msg)
            except OSError:
                pass

    def handle_device(self, sock: socket.socket, sn: str, doll_id: str) -> None:
        send_lock = threading.Lock()
        sock.settimeout(90)
        entry = {"sn": sn, "doll_id": doll_id, "sock": sock, "lock": send_lock, "connected_at": time.time()}
        with self._lock:
            old = self._devices.get(sn)
            self._devices[sn] = entry
        if old and old["sock"] is not sock:
            try:
                old["sock"].close()
            except OSError:
                pass
        self._broadcast_consoles(sn, {"event": "device_online", "sn": sn, "doll_id": doll_id})
        try:
            while True:
                try:
                    opcode, payload = read_frame(sock)
                except socket.timeout:
                    send_frame(sock, send_lock, 0x9, b"hb")
                    continue
                if opcode == 0x8:
                    break
                if opcode == 0x9:
                    send_frame(sock, send_lock, 0xA, payload)
                elif opcode == 0x1:
                    try:
                        data = json.loads(payload.decode("utf-8"))
                    except (UnicodeDecodeError, ValueError):
                        continue
                    if isinstance(data, dict):
                        self._broadcast_consoles(sn, data)
        except (EOFError, OSError, ValueError):
            pass
        finally:
            with self._lock:
                if self._devices.get(sn) is entry:
                    del self._devices[sn]
            self._broadcast_consoles(sn, {"event": "device_offline", "sn": sn})
            try:
                sock.close()
            except OSError:
                pass

    def handle_console(self, sock: socket.socket, sn: str) -> None:
        send_lock = threading.Lock()
        sock.settimeout(90)
        peer = (sock, send_lock)
        with self._lock:
            self._consoles.setdefault(sn, set()).add(peer)
            dev = self._devices.get(sn)
        try:
            send_json(
                sock,
                send_lock,
                {
                    "event": "state",
                    "sn": sn,
                    "online": bool(dev),
                    "doll_id": dev["doll_id"] if dev else "",
                },
            )
            while True:
                try:
                    opcode, payload = read_frame(sock)
                except socket.timeout:
                    send_frame(sock, send_lock, 0x9, b"hb")
                    continue
                if opcode == 0x8:
                    break
                if opcode == 0x9:
                    send_frame(sock, send_lock, 0xA, payload)
                elif opcode == 0x1:
                    try:
                        cmd = json.loads(payload.decode("utf-8"))
                    except (UnicodeDecodeError, ValueError):
                        continue
                    if not isinstance(cmd, dict):
                        continue
                    with self._lock:
                        target = self._devices.get(sn)
                    if not target:
                        send_json(sock, send_lock, {"event": "error", "error": "设备调试 WS 未连接"})
                        continue
                    try:
                        send_json(target["sock"], target["lock"], cmd)
                    except OSError:
                        send_json(sock, send_lock, {"event": "error", "error": "下发设备失败，设备可能已断开"})
        except (EOFError, OSError, ValueError):
            pass
        finally:
            with self._lock:
                peers = self._consoles.get(sn)
                if peers:
                    peers.discard(peer)
                    if not peers:
                        del self._consoles[sn]
            try:
                sock.close()
            except OSError:
                pass


def parse_motion_frames(raw: bytes) -> list[dict]:
    if not raw or len(raw) % 59:
        raise ValueError("动作文件必须为 59 字节整数倍")
    out = []
    for i in range(0, len(raw), 59):
        f = raw[i : i + 59]
        sp = f[55]
        dl = f[56]
        out.append({
            "loop": f[0],
            "joints": [f[7], f[8], f[9], f[10]],
            "speed": sp,
            "delay": dl,
            "audio_code": int.from_bytes(f[57:59], "little"),
            "duration_ms": sp * 50 + dl * 100,
        })
    return out


def pack_motion_frames(frames: list[dict], stand: tuple[int, ...] = (70, 70, 40, 80)) -> bytes:
    if not frames or len(frames) > 4096:
        raise ValueError("帧数量须为 1～4096")
    buf = bytearray()
    for fr in frames:
        j = fr["joints"]
        sp = max(1, min(199, int(fr.get("speed", 8))))
        dl = max(0, min(255, int(fr.get("delay", 0))))
        loop = max(0, min(255, int(fr.get("loop", 0))))
        row = bytearray(59)
        row[0] = loop
        for idx in range(4):
            row[7 + idx] = max(0, min(255, int(j[idx])))
        row[55] = sp
        row[56] = dl
        row[57:59] = b"\xfc\xfc"
        buf.extend(row)
    return bytes(buf)


def extract_peaks(audio_path: Path) -> dict:
    cache = Path(str(audio_path) + ".peaks.json")
    if cache.exists():
        return json.loads(cache.read_text())
    probe = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(audio_path)], timeout=20))
    duration = float(probe["format"]["duration"])
    raw = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", str(audio_path), "-ac", "1", "-ar", "8000", "-f", "f32le", "-"], capture_output=True, check=True, timeout=120).stdout
    n = len(raw) // 4
    samples = struct.unpack(f"<{n}f", raw[: n * 4]) if n else ()
    step = max(1, math.ceil(n / 2400))
    peaks = []
    for i in range(0, n, step):
        chunk = samples[i : i + step]
        peaks.append([round(min(chunk), 4), round(max(chunk), 4)])
    res = {"duration": duration, "peaks": peaks}
    cache.write_text(json.dumps(res))
    return res


class DebugMediaStore:
    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._tokens: dict[str, dict] = {}

    def register(self, *, audio_path: Path | None = None, action_path: Path | None = None) -> tuple[str, dict]:
        tok = secrets.token_urlsafe(24)
        folder = self.root / tok
        folder.mkdir(parents=True, exist_ok=True)
        info: dict = {"folder": folder, "expires": time.time() + 7200}
        if audio_path is not None:
            dst = folder / "audio.mp3"
            shutil.copyfile(audio_path, dst)
            info["audio"] = dst
        if action_path is not None:
            dst = folder / "motion.sh"
            shutil.copyfile(action_path, dst)
            info["motion"] = dst
        with self._lock:
            now = time.time()
            for k in [k for k, v in self._tokens.items() if v["expires"] < now]:
                shutil.rmtree(self._tokens.pop(k)["folder"], ignore_errors=True)
            self._tokens[tok] = info
        return tok, info

    def get(self, tok: str, name: str) -> Path | None:
        with self._lock:
            rec = self._tokens.get(tok)
            if not rec or rec["expires"] < time.time():
                return None
            return rec.get("audio" if name == "audio.mp3" else "motion")

