"""Pure-stdlib + ffmpeg speech-driven motion generator for MINI-WOODY."""
from __future__ import annotations

import array
import hashlib
import json
import math
import random
import subprocess
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Sequence

FRAME_SIZE = 59
JOINT_COUNT = 48
TICK_MS = 50
TICK_SEC = 0.05
NO_AUDIO_CODE = 0xFCFC
DATA_DIR = Path(__file__).resolve().parents[1] / "data"
POSES_PATH = DATA_DIR / "woody_speech_poses.json"
SPEECH_POSE_FILES = {
    "woody": DATA_DIR / "woody_speech_poses.json",
    "buzz": DATA_DIR / "buzz_speech_poses.json",
    "jessie": DATA_DIR / "jessie_speech_poses.json",
}


@dataclass(frozen=True)
class PoseDef:
    pose_id: str
    joints: tuple[int, ...]
    family: str
    direction: str
    level: str
    intensity: float
    roles: tuple[str, ...]


@dataclass(frozen=True)
class WoodyCatalog:
    stand_pose_id: str
    max_joint_velocities: tuple[float, ...]
    poses: dict[str, PoseDef]
    limits: tuple[tuple[int, int], ...]

    @property
    def stand_joints(self) -> tuple[int, ...]:
        return self.poses[self.stand_pose_id].joints


@dataclass(frozen=True)
class SpeechProfile:
    name: str
    speed_min: int
    speed_max: int
    default_speed: int
    min_peak_gap_sec: float
    clause_families: tuple[str, ...]


PROFILES: dict[str, SpeechProfile] = {
    "intense": SpeechProfile("intense", 4, 7, 6, 0.36, ("open_high", "debate", "point_left", "point_right", "scan")),
    "animated": SpeechProfile("animated", 5, 8, 7, 0.44, ("point_left", "open", "point_right", "scan", "head")),
    "conversational": SpeechProfile("conversational", 6, 10, 8, 0.50, ("point_left", "open", "point_right", "head", "scan")),
    "calm": SpeechProfile("calm", 8, 12, 10, 0.62, ("sad", "head", "open")),
}

EMOTION_TO_PROFILE: dict[str, str] = {
    "angry": "intense", "shouting": "intense", "deep and loud shouting": "intense",
    "excited": "intense", "panicked": "intense",
    "curious": "animated", "amazed": "animated", "mischievously": "animated",
    "sarcastic": "animated", "scornful": "animated", "very fast": "animated", "like dracula": "animated",
    "neutral": "conversational", "serious": "conversational", "empathetic": "conversational",
    "sad": "calm", "crying": "calm", "tired": "calm", "bored": "calm",
    "whispers": "calm", "asmr": "calm", "reluctantly": "calm", "very slowly": "calm", "trembling": "calm",
}


@dataclass(frozen=True)
class _Peak:
    time_sec: float
    strength: float
    is_strong: bool


@dataclass(frozen=True)
class _Clause:
    start_sec: float
    end_sec: float
    mean_energy: float
    peak_energy: float
    end_ratio: float
    peaks: tuple[_Peak, ...]


@dataclass(frozen=True)
class _Anchor:
    arrival_tick: int
    pose_id: str
    preferred_speed: int


@lru_cache(maxsize=8)
def load_speech_catalog(role: str = "woody") -> WoodyCatalog:
    norm = (role or "woody").strip().lower()
    path = SPEECH_POSE_FILES.get(norm)
    if path is not None:
        payload = json.loads(path.read_text(encoding="utf-8"))
        poses: dict[str, PoseDef] = {}
        for item in payload["poses"]:
            raw_j = [int(v) for v in item["joints"][:JOINT_COUNT]]
            raw_j.extend([0] * (JOINT_COUNT - len(raw_j)))
            poses[item["id"]] = PoseDef(
                pose_id=item["id"],
                joints=tuple(raw_j),
                family=item["family"],
                direction=item["direction"],
                level=item["level"],
                intensity=float(item["intensity"]),
                roles=tuple(item.get("roles", ())),
            )
        joint_cols = list(zip(*(p.joints for p in poses.values())))
        limits = tuple((min(col), max(col)) for col in joint_cols)
        return WoodyCatalog(
            stand_pose_id=payload["stand_pose_id"],
            max_joint_velocities=tuple(float(v) for v in payload["max_joint_velocities"]),
            poses=poses,
            limits=limits,
        )
    from .dolls import SUPPORTED_ROLES
    if norm in SUPPORTED_ROLES:
        return _build_derived_speech_catalog(norm)
    raise ValueError(f"Unsupported speech motion role: {role}")


def _build_derived_speech_catalog(role: str) -> WoodyCatalog:
    """Build a hardware-safe semantic speech catalog for lotso/rex/alien from action-library."""
    from .doll_motion import load_doll_catalog

    dcat = load_doll_catalog(role)
    stand = dcat.stand_joints
    pool_all = (stand,) + dcat.poses_low + dcat.poses_mid + dcat.poses_high
    limits = tuple((min(p[j] for p in pool_all), max(p[j] for p in pool_all)) for j in range(JOINT_COUNT))

    def clamp_pose(j4: tuple[int, int, int, int]) -> tuple[int, ...]:
        out = list(stand)
        for k in range(4):
            lo, hi = limits[k]
            out[k] = max(lo, min(hi, int(round(j4[k]))))
        return tuple(out)

    poses: dict[str, PoseDef] = {
        "stand": PoseDef("stand", stand, "stand", "center", "mid", 0.0, ("stand",)),
    }

    if role == "lotso":
        # Calibrated Lotso channels: [s0=brow(10..70), s1=eye(100..180,180=open), s2=R_arm(55..180), s3=L_arm(20..180)]
        specs = (
            ("engage_up", (55, 180, 125, 120), "open", "center", "high", 0.55, ("accent_up",)),
            ("listen_tilt_l", (38, 180, 175, 138), "head", "left", "low", 0.30, ("accent_down",)),
            ("listen_tilt_r", (38, 180, 138, 175), "head", "right", "low", 0.30, ("accent_down",)),
            ("settle_left", (30, 180, 178, 152), "head", "left", "low", 0.22, ("accent_down",)),
            ("settle_right", (30, 180, 152, 178), "head", "right", "low", 0.22, ("accent_down",)),
            ("sad_turn_l", (12, 145, 178, 165), "sad", "left", "low", 0.25, ("accent_down",)),
            ("sad_low_r", (12, 150, 165, 178), "sad", "right", "low", 0.28, ("accent_down",)),
            ("sad_soft", (18, 155, 155, 155), "sad", "center", "low", 0.32, ("accent_down",)),
            ("head_nod_mild", (46, 180, 160, 160), "head", "center", "mid", 0.35, ("accent_up",)),
            ("head_soft_blink", (52, 145, 150, 150), "head", "center", "low", 0.40, ("accent_down",)),
            ("open_mild", (55, 180, 115, 110), "open", "center", "mid", 0.55, ("accent_up",)),
            ("open_mild_nod", (48, 180, 130, 125), "open", "center", "low", 0.48, ("accent_down",)),
            ("open_warm", (64, 180, 95, 90), "open", "center", "high", 0.68, ("accent_up",)),
            ("open_strong", (70, 180, 62, 40), "open_high", "center", "high", 0.90, ("accent_up",)),
            ("open_high_mid", (62, 180, 88, 72), "open_high", "center", "low", 0.72, ("accent_down",)),
            ("point_left_mild", (48, 180, 172, 95), "point_left", "left", "mid", 0.55, ("accent_up",)),
            ("point_left_low", (35, 180, 175, 125), "point_left", "left", "low", 0.42, ("accent_down",)),
            ("point_left_high", (65, 180, 170, 35), "point_left", "left", "high", 0.85, ("accent_up",)),
            ("point_right_mild", (48, 180, 98, 172), "point_right", "right", "mid", 0.55, ("accent_up",)),
            ("point_right_low", (35, 180, 128, 175), "point_right", "right", "low", 0.42, ("accent_down",)),
            ("point_right_high", (65, 180, 60, 170), "point_right", "right", "high", 0.85, ("accent_up",)),
            ("scan_left_up", (58, 180, 145, 72), "scan", "left", "high", 0.65, ("accent_up",)),
            ("scan_right_up", (58, 180, 78, 145), "scan", "right", "high", 0.65, ("accent_up",)),
            ("scan_center_low", (42, 180, 132, 132), "scan", "center", "low", 0.45, ("accent_down",)),
            ("debate_l", (22, 180, 155, 42), "debate", "left", "high", 0.82, ("accent_up",)),
            ("debate_r", (22, 180, 62, 155), "debate", "right", "high", 0.82, ("accent_up",)),
            ("debate_low", (15, 180, 128, 125), "debate", "center", "low", 0.60, ("accent_down",)),
        )
        for pid, j4, fam, direc, lvl, inten, roles in specs:
            poses[pid] = PoseDef(pid, clamp_pose(j4), fam, direc, lvl, inten, roles)
    else:
        # Rex & Alien: directly reuse verified factory poses from action-library (100% hardware-safe)
        lows = list(dcat.poses_low) or [stand]
        mids = list(dcat.poses_mid) or lows
        highs = list(dcat.poses_high) or mids

        def pick(pool: list[tuple[int, ...]], idx: int) -> tuple[int, ...]:
            return pool[idx % len(pool)]

        # Partition mid/high poses into left-biased vs right-biased by joint asymmetry so alternation is natural
        def split_lr(pool: list[tuple[int, ...]]) -> tuple[list[tuple[int, ...]], list[tuple[int, ...]]]:
            ordered = sorted(pool, key=lambda p: (p[0] - stand[0]) - (p[3] - stand[3]))
            half = max(1, len(ordered) // 2)
            return ordered[:half], ordered[half:] or ordered

        mid_l, mid_r = split_lr(mids)
        high_l, high_r = split_lr(highs)
        low_l, low_r = split_lr(lows)

        specs_raw = (
            ("engage_up", pick(mids, 0), "open", "center", "high", 0.55, ("accent_up",)),
            ("listen_tilt_l", pick(low_l, 0), "head", "left", "low", 0.30, ("accent_down",)),
            ("listen_tilt_r", pick(low_r, 0), "head", "right", "low", 0.30, ("accent_down",)),
            ("settle_left", pick(low_l, 1), "head", "left", "low", 0.24, ("accent_down",)),
            ("settle_right", pick(low_r, 1), "head", "right", "low", 0.24, ("accent_down",)),
            ("sad_turn_l", pick(low_l, 0), "sad", "left", "low", 0.26, ("accent_down",)),
            ("sad_low_r", pick(low_r, 0), "sad", "right", "low", 0.28, ("accent_down",)),
            ("sad_soft", pick(lows, 2), "sad", "center", "low", 0.32, ("accent_down",)),
            ("head_nod_mild", pick(lows, 3), "head", "center", "mid", 0.38, ("accent_up",)),
            ("open_mild", pick(mids, 1), "open", "center", "mid", 0.55, ("accent_up",)),
            ("open_mild_nod", pick(lows, 4), "open", "center", "low", 0.45, ("accent_down",)),
            ("open_warm", pick(mids, 2), "open", "center", "high", 0.65, ("accent_up",)),
            ("open_strong", pick(highs, 0), "open_high", "center", "high", 0.88, ("accent_up",)),
            ("open_high_mid", pick(mids, 3), "open_high", "center", "low", 0.68, ("accent_down",)),
            ("point_left_mild", pick(mid_l, 0), "point_left", "left", "mid", 0.55, ("accent_up",)),
            ("point_left_low", pick(low_l, 2), "point_left", "left", "low", 0.40, ("accent_down",)),
            ("point_left_high", pick(high_l, 0), "point_left", "left", "high", 0.82, ("accent_up",)),
            ("point_right_mild", pick(mid_r, 0), "point_right", "right", "mid", 0.55, ("accent_up",)),
            ("point_right_low", pick(low_r, 2), "point_right", "right", "low", 0.40, ("accent_down",)),
            ("point_right_high", pick(high_r, 0), "point_right", "right", "high", 0.82, ("accent_up",)),
            ("scan_left_up", pick(mid_l, 1), "scan", "left", "high", 0.62, ("accent_up",)),
            ("scan_right_up", pick(mid_r, 1), "scan", "right", "high", 0.62, ("accent_up",)),
            ("scan_center_low", pick(lows, 1), "scan", "center", "low", 0.42, ("accent_down",)),
            ("debate_l", pick(high_l, 1), "debate", "left", "high", 0.85, ("accent_up",)),
            ("debate_r", pick(high_r, 1), "debate", "right", "high", 0.85, ("accent_up",)),
            ("debate_low", pick(mids, 4), "debate", "center", "low", 0.60, ("accent_down",)),
        )
        for pid, joints, fam, direc, lvl, inten, roles in specs_raw:
            poses[pid] = PoseDef(pid, joints, fam, direc, lvl, inten, roles)

    return WoodyCatalog(
        stand_pose_id="stand",
        max_joint_velocities=dcat.max_joint_velocities,
        poses=poses,
        limits=limits,
    )


def load_woody_catalog() -> WoodyCatalog:
    return load_speech_catalog("woody")


def _decode_pcm_16k(audio_path: Path, start_ms: int = 0, span_ms: int | None = None) -> array.array:
    cmd = ["ffmpeg", "-v", "error", "-nostdin"]
    if start_ms > 0:
        cmd += ["-ss", f"{start_ms / 1000.0:.3f}"]
    cmd += ["-i", str(audio_path)]
    if span_ms is not None and span_ms > 0:
        cmd += ["-t", f"{span_ms / 1000.0:.3f}"]
    cmd += ["-vn", "-ac", "1", "-ar", "16000", "-f", "s16le", "pipe:1"]
    raw = subprocess.run(cmd, check=True, capture_output=True, timeout=60).stdout
    samples = array.array("h")
    samples.frombytes(raw[: len(raw) - (len(raw) % 2)])
    return samples


def _moving_average(values: Sequence[float], window: int) -> list[float]:
    n = len(values)
    if window <= 1 or n == 0:
        return list(values)
    pad_l = window // 2
    pad_r = window - 1 - pad_l
    padded = [values[0]] * pad_l + list(values) + [values[-1]] * pad_r
    running = sum(padded[:window])
    out = [running / window]
    for i in range(window, len(padded)):
        running += padded[i] - padded[i - window]
        out.append(running / window)
    return out


def _percentile(sorted_vals: Sequence[float], q: float) -> float:
    if not sorted_vals:
        return 0.0
    pos = (len(sorted_vals) - 1) * (q / 100.0)
    lo = int(math.floor(pos))
    hi = min(len(sorted_vals) - 1, lo + 1)
    frac = pos - lo
    return sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac


def _analyze_pcm(samples: array.array, duration_sec: float, min_gap_sec: float) -> tuple[tuple[_Clause, ...], str]:
    hop = 320  # 20 ms
    win = 640  # 40 ms
    dt = 0.02
    n_samples = len(samples)
    if n_samples < hop:
        return (), "calm"

    # Compute RMS and high-pass consonant RMS in O(N) using prefix sums
    sq_pref = [0.0] * (n_samples + 1)
    hp_pref = [0.0] * (n_samples + 1)
    prev_x = 0.0
    for idx, s in enumerate(samples):
        x = s / 32768.0
        hp = x - 0.95 * prev_x
        prev_x = x
        sq_pref[idx + 1] = sq_pref[idx] + x * x
        hp_pref[idx + 1] = hp_pref[idx] + hp * hp

    rms: list[float] = []
    hp_rms: list[float] = []
    for center in range(0, n_samples, hop):
        a = max(0, center - win // 2)
        b = min(n_samples, center + win // 2)
        cnt = max(1, b - a)
        rms.append(math.sqrt((sq_pref[b] - sq_pref[a]) / cnt))
        hp_rms.append(math.sqrt((hp_pref[b] - hp_pref[a]) / cnt))

    rms_smooth = _moving_average(rms, 4)  # 80 ms
    onset_env = [0.0] * len(rms_smooth)
    for i in range(1, len(rms_smooth)):
        onset_env[i] = max(0.0, hp_rms[i] - hp_rms[i - 1]) + 0.5 * max(0.0, rms[i] - rms[i - 1])

    sorted_rms = sorted(rms_smooth)
    p10 = _percentile(sorted_rms, 10.0)
    p90 = _percentile(sorted_rms, 90.0)
    if p90 <= 1e-6 or sorted_rms[-1] <= 1e-6:
        return (), "calm"

    span = max(1e-6, p90 - p10)
    norm_rms = [min(1.5, max(0.0, (v - p10) / span)) for v in rms_smooth]
    onset_p95 = max(1e-6, _percentile(sorted(onset_env), 95.0))
    onset_smooth = _moving_average([min(1.5, v / onset_p95) for v in onset_env], 3)
    salience = [0.65 * r + 0.35 * o for r, o in zip(norm_rms, onset_smooth)]

    vad_thr = max(p10 + 0.12 * span, p90 * 0.09)
    active = [v >= vad_thr for v in rms_smooth]

    max_gap_frames = max(1, round(0.24 / dt))
    raw_spans: list[list[int]] = []
    start_idx = None
    for i, flag in enumerate(active):
        if flag and start_idx is None:
            start_idx = i
        elif not flag and start_idx is not None:
            raw_spans.append([start_idx, i])
            start_idx = None
    if start_idx is not None:
        raw_spans.append([start_idx, len(active)])

    merged: list[list[int]] = []
    for s in raw_spans:
        if merged and s[0] - merged[-1][1] <= max_gap_frames:
            merged[-1][1] = s[1]
        else:
            merged.append(s)

    min_clause_frames = max(1, round(0.12 / dt))
    clause_spans = [s for s in merged if (s[1] - s[0]) >= min_clause_frames or max(norm_rms[s[0]:s[1]]) >= 0.65]
    min_peak_frames = max(2, round(min_gap_sec / dt))

    clauses: list[_Clause] = []
    speech_frames = 0
    for s_idx, e_idx in clause_spans:
        speech_frames += e_idx - s_idx
        seg_r = norm_rms[s_idx:e_idx]
        seg_s = salience[s_idx:e_idx]
        c_mean = sum(seg_r) / len(seg_r)
        c_peak = max(seg_r)
        tail_n = max(1, min(len(seg_r), round(0.25 / dt)))
        end_ratio = (sum(seg_r[-tail_n:]) / tail_n) / max(0.05, c_mean)

        max_sal = max(seg_s)
        cands: list[tuple[float, int]] = []
        for li, val in enumerate(seg_s):
            left = seg_s[li - 1] if li > 0 else -1.0
            right = seg_s[li + 1] if li + 1 < len(seg_s) else -1.0
            if val >= left and val >= right and val >= max(0.20, 0.28 * max_sal):
                cands.append((val, s_idx + li))
        if not cands and (e_idx - s_idx) * dt >= 0.25:
            best_li = max(range(len(seg_s)), key=lambda idx: seg_s[idx])
            cands.append((seg_s[best_li], s_idx + best_li))

        cands.sort(key=lambda item: (-item[0], item[1]))
        chosen: list[tuple[int, float]] = []
        for val, g_idx in cands:
            if all(abs(g_idx - ex) >= min_peak_frames for ex, _ in chosen):
                chosen.append((g_idx, val))
        chosen.sort(key=lambda item: item[0])

        peaks = tuple(
            _Peak(
                time_sec=min(duration_sec, g_idx * dt),
                strength=min(1.0, norm_rms[g_idx]),
                is_strong=(norm_rms[g_idx] >= 0.72 or val >= 0.85),
            )
            for g_idx, val in chosen
        )
        clauses.append(_Clause(s_idx * dt, min(duration_sec, e_idx * dt), c_mean, c_peak, end_ratio, peaks))

    speech_ratio = speech_frames / float(max(1, len(rms_smooth)))
    act_vals = [v for v, f in zip(rms_smooth, active) if f] or rms_smooth
    mean_v = sum(act_vals) / len(act_vals)
    std_v = math.sqrt(sum((v - mean_v) ** 2 for v in act_vals) / len(act_vals))
    dyn = std_v / max(1e-6, mean_v)
    peak_rate = sum(len(c.peaks) for c in clauses) / max(0.3, speech_frames * dt)

    if (dyn >= 0.65 and peak_rate >= 1.80) or peak_rate >= 2.20:
        inferred = "intense"
    elif speech_ratio <= 0.56 and peak_rate <= 1.85:
        inferred = "calm"
    elif peak_rate >= 1.95 or speech_ratio >= 0.80:
        inferred = "animated"
    else:
        inferred = "conversational"
    return tuple(clauses), inferred


def _min_safe_ticks(before: Sequence[int], after: Sequence[int], catalog: WoodyCatalog) -> int:
    req = 1
    for j, (b, a) in enumerate(zip(before, after)):
        delta = abs(int(a) - int(b))
        if delta == 0:
            continue
        lim = catalog.max_joint_velocities[j] if j < len(catalog.max_joint_velocities) else 275.0
        req = max(req, math.ceil(delta / (lim * TICK_SEC)))
    return req


def _text_hints(text: str, tts_markup: str = "") -> dict[str, bool]:
    t = (text or "").strip()
    m = (tts_markup or "").lower()
    combined = f"{t} {m}"
    return {
        "has_question": ("？" in t or "?" in t or any(w in t for w in ("吗", "呢", "谁", "哪儿", "怎么"))),
        "has_exclaim": ("！" in t or "!" in t),
        "has_scan": any(w in t for w in ("大家", "你们", "谁", "找", "帽子", "瞧", "看", "哪儿")),
        "has_sigh": "[sighing]" in combined or "叹" in t,
        "has_gasp": "[gasp]" in combined,
        "has_laugh": "[giggles]" in combined or "[laughing]" in combined or "哈哈" in t or "嘿嘿" in t,
        "has_throat": "[clears throat]" in combined,
    }


def _emotion_family_bias(emotion: str) -> dict[str, float]:
    emo = (emotion or "neutral").strip().lower()
    if emo in ("excited", "shouting", "amazed"):
        return {"open_high": 0.75, "open": 0.45}
    if emo in ("angry", "deep and loud shouting", "scornful"):
        return {"debate": 0.85, "point_left": 0.4, "point_right": 0.4}
    if emo in ("empathetic", "whispers", "asmr"):
        return {"open": 0.7, "head": 0.5, "open_high": -0.6, "debate": -0.8}
    if emo in ("mischievously", "curious", "sarcastic", "like dracula"):
        return {"point_left": 0.5, "point_right": 0.5, "scan": 0.6}
    if emo in ("sad", "crying", "tired", "bored", "reluctantly", "very slowly"):
        return {"sad": 0.9, "head": 0.5, "open_high": -1.0, "debate": -1.0}
    if emo in ("serious",):
        return {"point_right": 0.45, "head": 0.45, "open": 0.35}
    return {}


def _choose_family(
    profile: SpeechProfile,
    clause: _Clause,
    prev_family: str | None,
    balance: int,
    hints: dict[str, bool],
    rng: random.Random,
    emotion_bias: dict[str, float] | None = None,
) -> str:
    cands = list(profile.clause_families)
    if hints["has_scan"] and "scan" not in cands:
        cands.append("scan")
    if (hints["has_exclaim"] or hints["has_laugh"]) and clause.peak_energy >= 0.70 and "open_high" not in cands:
        cands.append("open_high")
    if hints["has_sigh"] and "sad" not in cands:
        cands.append("sad")

    bias = emotion_bias or {}
    scored: list[tuple[float, str]] = []
    for fam in cands:
        sc = rng.random() * 0.25 + bias.get(fam, 0.0)
        if fam == prev_family:
            sc -= 3.0
        if fam == "point_left" and balance > 0:
            sc += 0.9
        elif fam == "point_right" and balance < 0:
            sc += 0.9
        if fam == "scan" and hints["has_scan"]:
            sc += 1.2
        if fam in ("open", "open_high") and hints["has_laugh"]:
            sc += 0.65
        if fam in ("open_high", "debate") and clause.peak_energy >= 0.75:
            sc += 0.8
        elif fam in ("open_high", "debate") and clause.peak_energy < 0.45:
            sc -= 1.0
        if fam == "sad" and clause.mean_energy < 0.42:
            sc += 0.9
        scored.append((sc, fam))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return scored[0][1]


def _pick_pose(
    catalog: WoodyCatalog,
    family: str,
    want_up: bool,
    strength: float,
    is_strong: bool,
    prev1: str,
    prev2: str,
    prev3: str,
    rng: random.Random,
) -> str:
    pool = [p for p in catalog.poses.values() if p.family == family]
    if len(pool) < 4:
        for extra in ("head", "open", "point_left", "point_right"):
            for p in catalog.poses.values():
                if p.family == extra and p not in pool:
                    pool.append(p)
    scored: list[tuple[float, str]] = []
    for pose in pool:
        s = rng.random() * 0.15
        if pose.pose_id == prev1:
            s -= 100.0
        if pose.pose_id == prev2 and prev1 != prev2:
            s -= 100.0 if prev3 == prev1 else 2.5
        if pose.family == family:
            s += 1.2
        if want_up and ("accent_up" in pose.roles or pose.level == "high"):
            s += 1.4
        if not want_up and ("accent_down" in pose.roles or pose.level == "low"):
            s += 1.4
        if is_strong and pose.intensity >= 0.6:
            s += 0.8
        elif not is_strong and pose.intensity <= 0.65:
            s += 0.5
        s -= abs(pose.intensity - strength) * 0.8
        scored.append((s, pose.pose_id))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return scored[0][1]


def _build_anchors(
    catalog: WoodyCatalog,
    clauses: tuple[_Clause, ...],
    profile: SpeechProfile,
    hints: dict[str, bool],
    body_end_tick: int,
    rng: random.Random,
    emotion_bias: dict[str, float] | None = None,
) -> list[_Anchor]:
    events: list[_Anchor] = []
    prev_family: str | None = None
    p1 = p2 = p3 = catalog.stand_pose_id
    balance = 0

    def push(tick: int, pose_id: str, spd: int) -> None:
        nonlocal p1, p2, p3
        events.append(_Anchor(tick, pose_id, spd))
        p3, p2, p1 = p2, p1, pose_id

    for c_idx, clause in enumerate(clauses):
        start_tick = round(clause.start_sec / TICK_SEC)
        end_tick = round(clause.end_sec / TICK_SEC)
        if start_tick >= body_end_tick - 2:
            break

        family = _choose_family(profile, clause, prev_family, balance, hints, rng, emotion_bias)
        if "left" in family:
            balance -= 1
        elif "right" in family:
            balance += 1

        prev_end = clauses[c_idx - 1].end_sec if c_idx > 0 else 0.0
        first_peak = clause.peaks[0].time_sec if clause.peaks else clause.end_sec
        if (c_idx == 0 and start_tick >= 6) or (clause.start_sec - prev_end >= 0.35 and first_peak - clause.start_sec >= 0.30):
            prep = "engage_up" if (hints["has_gasp"] or hints["has_throat"] or profile.name != "calm") else "listen_tilt_l"
            if prep == p1:
                prep = "listen_tilt_r"
            prep_tick = max(4, min(body_end_tick - 2, start_tick))
            if not events or prep_tick - events[-1].arrival_tick >= profile.speed_min:
                push(prep_tick, prep, profile.default_speed)

        if not clause.peaks:
            mid_tick = max(4, min(body_end_tick - 2, round((clause.start_sec + clause.end_sec) * 0.5 / TICK_SEC)))
            if not events or mid_tick - events[-1].arrival_tick >= profile.speed_min:
                push(mid_tick, _pick_pose(catalog, family, True, clause.mean_energy, False, p1, p2, p3, rng), profile.default_speed)

        want_up = True
        sub_family = family
        for p_idx, peak in enumerate(clause.peaks):
            if p_idx > 0 and p_idx % 3 == 0:
                sub_family = _choose_family(profile, clause, sub_family, balance, hints, rng, emotion_bias)
                if "left" in sub_family:
                    balance -= 1
                elif "right" in sub_family:
                    balance += 1
            p_tick = round(peak.time_sec / TICK_SEC)
            if p_tick >= body_end_tick - 1:
                break
            target_up = True if (p_idx == len(clause.peaks) - 1 and (hints["has_question"] or clause.end_ratio >= 1.05)) else want_up
            want_up = not want_up
            pose_id = _pick_pose(catalog, sub_family, target_up, peak.strength, peak.is_strong, p1, p2, p3, rng)
            spd = profile.speed_min if peak.is_strong else profile.default_speed
            if not events:
                p_tick = max(spd, min(body_end_tick - 2, p_tick))
            if not events or p_tick - events[-1].arrival_tick >= profile.speed_min:
                push(p_tick, pose_id, spd)

        next_start = clauses[c_idx + 1].start_sec if c_idx + 1 < len(clauses) else (body_end_tick * TICK_SEC)
        pause_sec = next_start - clause.end_sec
        if pause_sec >= 0.85:
            relax_tick = min(body_end_tick - 4, end_tick + 9)
            if events and relax_tick - events[-1].arrival_tick >= 10:
                relax_id = "sad_turn_l" if profile.name == "calm" else ("listen_tilt_l" if balance >= 0 else "listen_tilt_r")
                if relax_id != p1:
                    push(relax_tick, relax_id, min(12, profile.speed_max + 1))
                if pause_sec >= 1.80:
                    mid_pause = min(body_end_tick - 4, relax_tick + round((pause_sec * 0.5) / TICK_SEC))
                    if mid_pause - events[-1].arrival_tick >= 12:
                        push(mid_pause, "listen_tilt_r" if relax_id == "listen_tilt_l" else "listen_tilt_l", 12)
        prev_family = sub_family

    return events


def _serialize_frame(pose: Sequence[int], speed: int, delay: int, audio_code: int) -> bytes:
    out = bytearray(FRAME_SIZE)
    out[0] = 0
    out[7:55] = bytes(int(v) & 0xFF for v in pose)
    out[55] = speed & 0xFF
    out[56] = delay & 0xFF
    out[57] = (audio_code >> 8) & 0xFF
    out[58] = audio_code & 0xFF
    return bytes(out)


def _validate(steps: Sequence[tuple[tuple[int, ...], int, int]], catalog: WoodyCatalog, duration_tick: int) -> dict:
    if not steps:
        raise ValueError("Generated action has no frames")
    total_ticks = sum(sp + dl * 2 for _, sp, dl in steps)
    if total_ticks != duration_tick:
        raise ValueError(f"Duration mismatch: generated={total_ticks} expected={duration_tick}")
    if steps[-1][0] != catalog.stand_joints:
        raise ValueError("Last frame does not return to Woody resting pose")

    max_vel = 0.0
    prev = catalog.stand_joints
    for idx, (pose, sp, dl) in enumerate(steps):
        if not 1 <= sp < 200 or not 0 <= dl <= 255:
            raise ValueError(f"Frame {idx} speed/delay out of range: speed={sp}, delay={dl}")
        for j, (v, (lo, hi)) in enumerate(zip(pose, catalog.limits)):
            if not lo <= v <= hi:
                raise ValueError(f"Frame {idx} joint {j}={v} outside [{lo}, {hi}]")
            vel = abs(v - prev[j]) / (sp * TICK_SEC)
            max_vel = max(max_vel, vel)
            lim = catalog.max_joint_velocities[j] if j < len(catalog.max_joint_velocities) else 275.0
            if vel > lim + 1e-9:
                raise ValueError(f"Frame {idx} joint {j} velocity {vel:.1f} exceeds {lim:.1f}")
        prev = pose

    return {
        "frame_count": len(steps),
        "duration_ticks": total_ticks,
        "duration_ms": total_ticks * TICK_MS,
        "delay_frame_count": sum(1 for _, _, dl in steps if dl > 0),
        "unique_pose_count": len({p for p, _, _ in steps}),
        "max_joint_velocity": round(max_vel, 2),
    }


def generate_speech_action(
    audio_path: str | Path | None,
    duration_ms: int,
    *,
    role: str = "woody",
    intensity: str = "natural",
    start_ms: int = 0,
    emotion: str = "neutral",
    text: str = "",
    tts_markup: str = "",
    audio_code: int = NO_AUDIO_CODE,
    seed_material: str = "",
    frame_limit: int = 250,
    motion_state=None,
    timeline_start_ms: int | None = None,
    speech_window_ms: tuple[int | None, int | None] | None = None,
) -> tuple[bytes, dict]:
    """Generate a 59-byte expanded co-speech body-language stream for any of the 6 dolls."""
    from .speech_gesture import generate_co_speech_motion

    return generate_co_speech_motion(
        audio_path,
        duration_ms,
        role=role,
        intensity=intensity,
        start_ms=start_ms,
        emotion=emotion,
        text=text,
        tts_markup=tts_markup,
        audio_code=audio_code,
        seed_material=seed_material,
        frame_limit=frame_limit,
        motion_state=motion_state,
        timeline_start_ms=timeline_start_ms,
        speech_window_ms=speech_window_ms,
    )


def generate_woody_speech_action(
    audio_path: str | Path | None,
    duration_ms: int,
    *,
    start_ms: int = 0,
    emotion: str = "neutral",
    text: str = "",
    audio_code: int = NO_AUDIO_CODE,
    seed_material: str = "",
) -> tuple[bytes, dict]:
    """Generate a 59-byte expanded MINI-WOODY motion stream aligned to speech audio."""
    return generate_speech_action(
        audio_path,
        duration_ms,
        role="woody",
        start_ms=start_ms,
        emotion=emotion,
        text=text,
        audio_code=audio_code,
        seed_material=seed_material,
    )
