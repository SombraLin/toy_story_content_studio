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
    PAIR_CODE_TTL = 600

    def __init__(self, studio=None) -> None:
        self._lock = threading.Lock()
        self._studio = studio
        self._devices: dict[str, dict] = {}
        self._consoles: dict[str, set[tuple[socket.socket, threading.Lock]]] = {}
        self._pair_codes: dict[str, dict] = {}
        self._mem_bindings: dict[str, dict] = {}
        if self._studio is not None:
            with self._studio.connect() as c:
                c.execute(
                    """CREATE TABLE IF NOT EXISTS debug_device_bindings(
                        sn TEXT PRIMARY KEY,
                        staff_id TEXT NOT NULL,
                        doll_id TEXT NOT NULL DEFAULT '',
                        bound_at REAL NOT NULL
                    )"""
                )

    def _prune_codes_locked(self) -> None:
        now = time.time()
        expired = [k for k, v in self._pair_codes.items() if v["expires_at"] <= now]
        for k in expired:
            del self._pair_codes[k]

    def issue_pair_code(self, sn: str, doll_id: str = "") -> dict:
        doll = (doll_id or "").strip()
        now = time.time()
        with self._lock:
            self._prune_codes_locked()
            for k in [k for k, v in self._pair_codes.items() if v["sn"] == sn]:
                del self._pair_codes[k]
            live = self._devices.get(sn)
            if not doll and live:
                doll = live.get("doll_id", "")
            code = ""
            for _ in range(32):
                cand = f"{secrets.randbelow(10000):04d}"
                if cand not in self._pair_codes:
                    code = cand
                    break
            if not code:
                raise ValueError("配对码生成繁忙，请重试")
            self._pair_codes[code] = {"sn": sn, "doll_id": doll, "expires_at": now + self.PAIR_CODE_TTL}
        if doll:
            self.update_doll(sn, doll)
        return {"code": code, "sn": sn, "doll_id": doll, "expires_in": self.PAIR_CODE_TTL}

    def bind_with_code(self, staff_id: str, code: str) -> dict:
        clean = (code or "").strip()
        if not (len(clean) == 4 and clean.isdigit()):
            raise ValueError("请输入 4 位数字配对码")
        with self._lock:
            self._prune_codes_locked()
            entry = self._pair_codes.pop(clean, None)
            if not entry:
                raise ValueError("配对码无效或已过期，请在 App 重新开启调试获取")
            sn = entry["sn"]
            live = self._devices.get(sn)
            doll = (live.get("doll_id") if live else "") or entry.get("doll_id", "")
            online = bool(live)
        now = time.time()
        if self._studio is not None:
            with self._studio.connect() as c:
                c.execute(
                    """INSERT INTO debug_device_bindings(sn, staff_id, doll_id, bound_at)
                       VALUES(?,?,?,?)
                       ON CONFLICT(sn) DO UPDATE SET staff_id=excluded.staff_id, doll_id=CASE WHEN excluded.doll_id!='' THEN excluded.doll_id ELSE debug_device_bindings.doll_id END, bound_at=excluded.bound_at""",
                    (sn, staff_id, doll, now),
                )
        else:
            with self._lock:
                self._mem_bindings[sn] = {"sn": sn, "staff_id": staff_id, "doll_id": doll, "bound_at": now}
        return {"sn": sn, "doll_id": doll, "online": online}

    def unbind_device(self, staff_id: str, sn: str) -> bool:
        if self._studio is not None:
            with self._studio.connect() as c:
                cur = c.execute("DELETE FROM debug_device_bindings WHERE sn=? AND staff_id=?", (sn, staff_id))
                return cur.rowcount > 0
        with self._lock:
            b = self._mem_bindings.get(sn)
            if b and b["staff_id"] == staff_id:
                del self._mem_bindings[sn]
                return True
            return False

    def is_bound(self, staff_id: str, sn: str) -> bool:
        if self._studio is not None:
            with self._studio.connect() as c:
                r = c.execute("SELECT 1 FROM debug_device_bindings WHERE sn=? AND staff_id=?", (sn, staff_id)).fetchone()
                return r is not None
        with self._lock:
            b = self._mem_bindings.get(sn)
            return bool(b and b["staff_id"] == staff_id)

    def update_doll(self, sn: str, doll_id: str) -> bool:
        doll = (doll_id or "").strip()
        if not doll:
            return False
        changed = False
        with self._lock:
            dev = self._devices.get(sn)
            if dev and dev.get("doll_id") != doll:
                dev["doll_id"] = doll
                changed = True
            for v in self._pair_codes.values():
                if v["sn"] == sn:
                    v["doll_id"] = doll
        if self._studio is not None:
            with self._studio.connect() as c:
                old = c.execute("SELECT doll_id FROM debug_device_bindings WHERE sn=?", (sn,)).fetchone()
                if old and old["doll_id"] != doll:
                    changed = True
                    c.execute("UPDATE debug_device_bindings SET doll_id=? WHERE sn=?", (doll, sn))
        else:
            with self._lock:
                b = self._mem_bindings.get(sn)
                if b and b["doll_id"] != doll:
                    b["doll_id"] = doll
                    changed = True
        if changed:
            self._broadcast_consoles(sn, {"event": "doll_changed", "sn": sn, "doll_id": doll})
        return changed

    def list_devices(self, staff_id: str | None = None) -> list[dict]:
        if staff_id is None:
            with self._lock:
                return [
                    {"sn": d["sn"], "doll_id": d["doll_id"], "online": True, "connected_at": d["connected_at"]}
                    for d in self._devices.values()
                ]
        if self._studio is not None:
            with self._studio.connect() as c:
                rows = [dict(r) for r in c.execute("SELECT sn, doll_id, bound_at FROM debug_device_bindings WHERE staff_id=? ORDER BY bound_at DESC", (staff_id,))]
        else:
            with self._lock:
                rows = [dict(v) for v in self._mem_bindings.values() if v["staff_id"] == staff_id]
        with self._lock:
            out = []
            for r in rows:
                live = self._devices.get(r["sn"])
                out.append({
                    "sn": r["sn"],
                    "doll_id": (live["doll_id"] if live and live.get("doll_id") else r["doll_id"]),
                    "online": bool(live),
                    "bound_at": r["bound_at"],
                })
            return out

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
        if doll_id:
            self.update_doll(sn, doll_id)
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
                        if data.get("event") == "doll_changed" and data.get("doll_id"):
                            self.update_doll(sn, str(data["doll_id"]))
                        else:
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
            "s4": f[11],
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
        row[11] = max(0, min(255, int(fr.get("s4", 0))))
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

