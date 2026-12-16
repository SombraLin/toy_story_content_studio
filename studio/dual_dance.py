"""First-principles Dual-Role Beat-Locked Co-Dance Choreographer (v2).

Combines:
  1. Acoustic texture segmentation (lead_a / lead_b / both / outro)
  2. Real beat tracking + variable-tempo zones (0.5x / 1x / 2x) from dynamic_tempo_motion
  3. Cross-doll Semantic Pose Vocabulary (_role_rig + _role_choreo_bank) so all 18 dolls
     — even with different DOF layouts — hit unified synchronized poses in duet (`both`),
     expressive phrase-structured choreography when leading (`lead_a` / `lead_b`),
     and lively beat-synced accompaniment (never frozen!) when supporting.
"""
from __future__ import annotations

import math
import re
import struct
import subprocess
from pathlib import Path
from typing import Any

from .arranged_motion import _role_rig
from .beat_dance import analyze_beats, make_energy_gate
from .debug_editor import profile as doll_profile
from .dolls import doll_id_for_role
from .dynamic_tempo_motion import _build_beat_events
from .human_choreo_motion import _role_choreo_bank
from .music_sections import segment_tempo_zones
from .ws_bridge import pack_motion_frames

FOCUS_LABELS = {
    "lead_a": "主角主舞",
    "lead_b": "伙伴主舞",
    "both": "双人合舞",
    "outro": "尾声归位",
    "instrumental": "纯器乐",
    "spoken": "念白笑声",
    "solo_a": "主角独唱",
    "solo_b": "伙伴独唱",
    "duet_build": "导歌合声",
    "duet_chorus": "副歌合声",
    "duet_hum": "柔和哼唱",
}

DUAL_DANCE_STYLES = {
    "dual_dance": "流行齐舞",
    "dual_hiphop_battle": "街舞对飙",
    "dual_lyrical_sway": "抒情双摇",
    "dual_kids_playful": "童趣接力",
    "dual_rock_anthem": "摇滚双炸",
}

DUAL_ALGORITHMS = {
    **DUAL_DANCE_STYLES,
    "dual_accompaniment": "双人伴奏",
    "dual_duet_singing": "双人合唱",
}

_MIRROR_TOKEN = {
    "left_arm": "right_arm",
    "right_arm": "left_arm",
    "m1_up": "m2_up",
    "m2_up": "m1_up",
    "m1_dn": "m2_dn",
    "m2_dn": "m1_dn",
    "stagger_l": "stagger_r",
    "stagger_r": "stagger_l",
}

_ROLE_KEYWORDS: dict[str, tuple[str, ...]] = {
    "woody": ("胡迪", "woody", "男中音", "低沉", "沙哑"),
    "buzz": ("巴斯", "buzz", "男高音", "清亮", "高亢"),
    "jessie": ("翠丝", "jessie", "女声", "女高音"),
    "rex": ("抱抱龙", "rex"),
    "alien": ("三眼仔", "alien"),
    "lotso": ("草莓熊", "lotso"),
    "eve": ("伊娃", "eve"),
    "walle": ("瓦力", "walle", "wall-e"),
}

# === Duet Singing Choreography Patterns ===
_SING_INSTRUMENTAL_PATTERNS: tuple[tuple[str, ...], ...] = (
    ("head_up", "base", "m1_dn", "base", "head_up", "base", "m2_dn", "base"),
    ("ready", "base", "head_up", "head_down", "m1_dn", "base", "m2_dn", "base"),
)

_SING_SPOKEN_PATTERNS: tuple[tuple[str, ...], ...] = (
    ("head_up", "head_down", "left_arm", "base", "head_up", "head_down", "ready", "base"),
    ("m1_up", "head_down", "head_up", "base", "m2_up", "head_down", "head_up", "ready"),
)

_SING_SOLO_LEAD_PATTERNS: tuple[tuple[str, ...], ...] = (
    ("left_arm", "head_up", "ready", "base", "right_arm", "head_up", "full_pose", "m0_dn"),
    ("m1_up", "base", "head_up", "stagger_l", "m2_up", "base", "ready", "head_down"),
    ("ready", "head_up", "left_arm", "m1_dn", "right_arm", "head_up", "full_pose", "base"),
    ("m1_up", "m1_dn", "head_up", "m2_up", "m2_dn", "ready", "stagger_r", "base"),
)

_SING_SOLO_LISTEN_PATTERNS: tuple[tuple[str, ...], ...] = (
    ("head_up", "head_down", "m1_dn", "base", "head_up", "head_down", "m2_dn", "base"),
    ("ready", "base", "head_up", "head_down", "m1_dn", "base", "ready", "base"),
)

_SING_BUILD_PATTERNS: tuple[tuple[str, ...], ...] = (
    ("left_arm", "base", "right_arm", "base", "m1_up", "m2_up", "ready", "full_pose"),
    ("m1_dn", "m2_dn", "left_arm", "right_arm", "head_up", "ready", "m0_up", "full_pose"),
)

_SING_CHORUS_PATTERNS: tuple[tuple[str, ...], ...] = (
    ("left_arm", "m1_dn", "right_arm", "m2_dn", "m0_up", "low_slam", "full_pose", "m0_dn"),
    ("m1_up", "m2_up", "stagger_l", "stagger_r", "head_up", "ready", "full_pose", "base"),
    ("ready", "m0_dn", "left_arm", "right_arm", "m1_up", "m2_up", "full_pose", "m0_dn"),
    ("m0_up", "low_slam", "stagger_l", "stagger_r", "left_arm", "right_arm", "full_pose", "base"),
)

_SING_HUM_PATTERNS: tuple[tuple[str, ...], ...] = (
    ("m1_dn", "base", "head_up", "base", "m2_dn", "base", "head_up", "base"),
)

def normalize_dual_algorithm(value: Any) -> str:
    alg = str(value or "dual_dance").strip().lower()
    return alg if alg in DUAL_ALGORITHMS else "dual_dance"

# === Semantic Choreo Patterns (cross-doll DOF-agnostic tokens) ===
# Rich A-A-B-C phrase-structured motion units inspired by 电音热舞 (dynamic_tempo_motion)
_LEAD_2X_PATTERNS: tuple[tuple[str, ...], ...] = (
    ("m1_up", "m2_up", "m1_up", "m2_up", "m1_up", "ready", "m2_up", "full_pose"),       # 交替+高潮定格
    ("m1_up", "m1_dn", "m1_up", "m0_dn", "m2_up", "m2_dn", "m2_up", "stagger_r"),       # 左左右右+错手收尾
    ("ready", "m0_dn", "m0_up", "low_slam", "stagger_l", "stagger_r", "full_pose", "m0_dn"),  # 齐起齐落+波浪
    ("left_arm", "ready", "right_arm", "m0_dn", "m2_up", "ready", "m1_up", "head_up"),  # 阶梯波浪+抬头呼吸
)

_LEAD_1X_PATTERNS: tuple[tuple[str, ...], ...] = (
    ("m1_up", "m1_dn", "m2_up", "m2_dn", "m1_up", "m2_up", "stagger_l", "base"),        # 左右交替+错手
    ("m1_up", "m2_up", "ready", "low_slam", "head_up", "head_down", "full_pose", "m0_dn"),  # 抬头点头+重拍定格
    ("left_arm", "base", "right_arm", "base", "stagger_r", "m0_dn", "ready", "base"),   # 单侧打拍+回中
    ("left_arm", "m1_dn", "right_arm", "m2_dn", "m0_up", "ready", "full_pose", "head_down"),  # 左臂·右臂·双臂定格
    ("ready", "stagger_l", "head_up", "stagger_r", "m1_up", "m2_up", "full_pose", "base"),    # 流动波浪+展开
)

_LEAD_HALF_PATTERNS: tuple[tuple[str, ...], ...] = (
    ("ready", "base", "head_up", "base", "left_arm", "base", "right_arm", "head_down"),
    ("m1_up", "base", "m2_up", "head_up", "ready", "base", "full_pose", "base"),
)

# Unified synchronized duet patterns: BOTH roles execute the exact same semantic token on the same beat!
_DUET_2X_PATTERNS: tuple[tuple[str, ...], ...] = (
    ("ready", "m0_dn", "full_pose", "low_slam", "m1_up", "m2_up", "full_pose", "m0_dn"),
    ("left_arm", "m1_dn", "right_arm", "m2_dn", "stagger_l", "stagger_r", "full_pose", "base"),
    ("m1_up", "m2_up", "m1_up", "m2_up", "head_up", "head_down", "full_pose", "m0_dn"),
    ("m0_up", "low_slam", "left_arm", "right_arm", "m0_up", "ready", "full_pose", "base"),
)

_DUET_1X_PATTERNS: tuple[tuple[str, ...], ...] = (
    ("left_arm", "base", "right_arm", "base", "m0_up", "m0_dn", "full_pose", "base"),
    ("m1_up", "m1_dn", "m2_up", "m2_dn", "head_up", "head_down", "ready", "base"),
    ("ready", "m0_dn", "stagger_l", "stagger_r", "m1_up", "m2_up", "full_pose", "m0_dn"),
)

# Lively beat-synced support accompaniment patterns (active ~62% amplitude, never standing still!)
_SUPPORT_PATTERNS: tuple[tuple[str, ...], ...] = (
    ("head_up", "head_down", "m1_dn", "base", "head_up", "head_down", "m2_dn", "base"),     # 节拍点头+肩部律动
    ("ready", "base", "head_up", "head_down", "m1_up", "base", "m2_up", "base"),            # 应援挥手+点头呼应
    ("m1_dn", "m2_dn", "ready", "base", "head_up", "head_down", "ready", "base"),           # 左右摇摆跟拍
    ("left_arm", "base", "head_down", "head_up", "right_arm", "base", "head_down", "ready"),  # 单臂打拍应援
)

# === Style-Specific Dual Dance Pattern Banks ===
# 1. dual_hiphop_battle (街舞对飙): crisp 8-beat 1v1 battle turns + power freeze drops
_HIPHOP_LEAD_PATTERNS: tuple[tuple[str, ...], ...] = (
    ("low_slam", "m1_up", "stagger_l", "low_slam", "m2_up", "stagger_r", "full_pose", "low_slam"),
    ("m1_up", "m0_dn", "m2_up", "m0_dn", "stagger_l", "stagger_r", "m0_up", "low_slam"),
    ("left_arm", "low_slam", "right_arm", "low_slam", "m1_up", "m2_up", "full_pose", "m0_dn"),
)
_HIPHOP_HYPE_PATTERNS: tuple[tuple[str, ...], ...] = (
    ("head_down", "head_up", "m0_dn", "ready", "head_down", "head_up", "m1_dn", "base"),
    ("m0_dn", "ready", "head_down", "head_up", "m0_dn", "ready", "m2_dn", "base"),
)
_HIPHOP_DUET_PATTERNS: tuple[tuple[str, ...], ...] = (
    ("low_slam", "m0_up", "stagger_l", "stagger_r", "low_slam", "m1_up", "m2_up", "full_pose"),
    ("m0_dn", "left_arm", "m0_dn", "right_arm", "low_slam", "ready", "full_pose", "low_slam"),
)

# 2. dual_lyrical_sway (抒情双摇): slow gentle arcs, call-and-response + mirrored waltz sway
_LYRICAL_LEAD_PATTERNS: tuple[tuple[str, ...], ...] = (
    ("left_arm", "base", "head_up", "base", "right_arm", "base", "ready", "base"),
    ("m1_dn", "base", "head_up", "head_down", "m2_dn", "base", "ready", "base"),
)
_LYRICAL_SUPPORT_PATTERNS: tuple[tuple[str, ...], ...] = (
    ("base", "head_up", "base", "m1_dn", "base", "head_up", "base", "m2_dn"),
    ("base", "ready", "base", "head_down", "base", "head_up", "base", "base"),
)
_LYRICAL_DUET_PATTERNS: tuple[tuple[str, ...], ...] = (
    ("left_arm", "base", "right_arm", "base", "head_up", "ready", "m1_dn", "base"),
    ("m1_dn", "base", "m2_dn", "base", "left_arm", "right_arm", "head_up", "base"),
)

# 3. dual_kids_playful (童趣接力): friendly waving, rounded nods, 1-beat canon wave relay
_KIDS_LEAD_PATTERNS: tuple[tuple[str, ...], ...] = (
    ("left_arm", "base", "right_arm", "base", "head_up", "head_down", "ready", "base"),
    ("m1_up", "base", "m2_up", "base", "left_arm", "right_arm", "head_up", "base"),
)
_KIDS_SUPPORT_PATTERNS: tuple[tuple[str, ...], ...] = (
    ("head_up", "head_down", "left_arm", "base", "head_up", "head_down", "right_arm", "base"),
    ("ready", "base", "m1_dn", "base", "ready", "base", "m2_dn", "base"),
)
_KIDS_CANON_PATTERNS: tuple[tuple[str, ...], ...] = (
    ("left_arm", "right_arm", "m1_up", "m2_up", "head_up", "ready", "left_arm", "base"),
    ("m1_up", "m2_up", "ready", "base", "left_arm", "right_arm", "head_up", "base"),
)

# 4. dual_rock_anthem (摇滚双炸): driving duo band split + heavy headbang & double-fist chorus
_ROCK_LEAD_PATTERNS: tuple[tuple[str, ...], ...] = (
    ("m1_up", "m1_dn", "m1_up", "m1_dn", "right_arm", "low_slam", "full_pose", "m0_dn"),
    ("head_down", "head_up", "m2_up", "m2_dn", "stagger_l", "stagger_r", "full_pose", "low_slam"),
)
_ROCK_RHYTHM_PATTERNS: tuple[tuple[str, ...], ...] = (
    ("head_down", "head_up", "m0_dn", "low_slam", "head_down", "head_up", "ready", "m0_dn"),
    ("m0_dn", "head_down", "m0_up", "head_up", "m1_dn", "m2_dn", "low_slam", "ready"),
)
_ROCK_DUET_PATTERNS: tuple[tuple[str, ...], ...] = (
    ("head_down", "head_up", "m0_up", "low_slam", "m1_up", "m2_up", "full_pose", "low_slam"),
    ("m0_up", "low_slam", "head_down", "head_up", "left_arm", "right_arm", "full_pose", "m0_dn"),
)


def _percentile(sorted_vals: list[float], q: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = min(len(sorted_vals) - 1, max(0, int(round((len(sorted_vals) - 1) * q))))
    return sorted_vals[idx]


def _extract_texture_1s(audio_path: str | Path, duration_ms: int) -> list[dict[str, float]]:
    """Extract 1-second resolution acoustic texture descriptors (Crest, CV, Sustain, 4 bands)."""
    dur_s = max(1, int(math.ceil(duration_ms / 1000.0)))
    raw = subprocess.run(
        [
            "ffmpeg", "-v", "error", "-nostdin",
            "-i", str(audio_path),
            "-ac", "1", "-ar", "16000", "-f", "s16le", "-",
        ],
        capture_output=True,
        check=True,
        timeout=90,
    ).stdout
    n = len(raw) // 2
    if n <= 0:
        return [{"rms": 0.1, "crest": 4.0, "cv": 0.3, "sust": 0.6, "b2": 0.05, "b3": 0.03, "b4": 0.02, "b4f": 0.002} for _ in range(dur_s)]

    ints = struct.unpack(f"<{n}h", raw[: n * 2])
    inv = 1.0 / 32768.0
    lp1 = lp2 = lp3 = 0.0
    # Compute 20ms hop stats (50 hops per second) in one streaming pass
    hop = 320
    n_hops = n // hop
    rms20: list[float] = []
    pk20: list[float] = []
    b2_20: list[float] = []
    b3_20: list[float] = []
    b4_20: list[float] = []

    for h in range(n_hops):
        lo = h * hop
        hi = lo + hop
        ar = a2 = a3 = a4 = pk = 0.0
        for s in ints[lo:hi]:
            x = s * inv
            ax = -x if x < 0.0 else x
            if ax > pk:
                pk = ax
            lp1 += 0.093 * (x - lp1)
            lp2 += 0.300 * (x - lp2)
            lp3 += 0.550 * (x - lp3)
            v2 = lp2 - lp1
            v3 = lp3 - lp2
            v4 = x - lp3
            ar += x * x
            a2 += v2 * v2
            a3 += v3 * v3
            a4 += v4 * v4
        rms20.append(math.sqrt(ar / hop))
        pk20.append(pk)
        b2_20.append(math.sqrt(a2 / hop))
        b3_20.append(math.sqrt(a3 / hop))
        b4_20.append(math.sqrt(a4 / hop))

    b4_flux20 = [0.0] + [max(0.0, b4_20[i] - b4_20[i - 1]) for i in range(1, n_hops)]

    out: list[dict[str, float]] = []
    for sec in range(dur_s):
        h0 = sec * 50
        h1 = min(n_hops, (sec + 1) * 50)
        if h1 <= h0:
            out.append({"rms": 0.0, "crest": 1.0, "cv": 0.0, "sust": 0.0, "b2": 0.0, "b3": 0.0, "b4": 0.0, "b4f": 0.0})
            continue
        r_sub = rms20[h0:h1]
        cnt = len(r_sub)
        rms = math.sqrt(sum(v * v for v in r_sub) / cnt)
        pk = max(pk20[h0:h1])
        crest = pk / (rms + 1e-6)
        mean_r = sum(r_sub) / cnt
        std_r = math.sqrt(sum((v - mean_r) ** 2 for v in r_sub) / cnt)
        cv = std_r / (mean_r + 1e-6)
        sr = sorted(r_sub)
        sust = _percentile(sr, 0.25) / (_percentile(sr, 0.75) + 1e-6)
        b2 = math.sqrt(sum(v * v for v in b2_20[h0:h1]) / cnt)
        b3 = math.sqrt(sum(v * v for v in b3_20[h0:h1]) / cnt)
        b4 = math.sqrt(sum(v * v for v in b4_20[h0:h1]) / cnt)
        b4f = _percentile(sorted(b4_flux20[h0:h1]), 0.90)
        out.append({
            "rms": rms,
            "crest": crest,
            "cv": cv,
            "sust": sust,
            "b2": b2,
            "b3": b3,
            "b4": b4,
            "b4f": b4f,
        })
    return out


def analyze_dual_focus_timeline(
    audio_path: str | Path,
    duration_ms: int,
    main_role: str = "woody",
    partner_role: str = "buzz",
) -> list[dict[str, Any]]:
    """Segment audio into macro Lead-A / Lead-B / Both / Outro chapters using texture physics."""
    dur_ms = max(500, int(round(duration_ms / 50.0)) * 50)
    secs = _extract_texture_1s(audio_path, dur_ms)
    n_s = len(secs)
    if n_s < 8:
        return [{
            "index": 0, "start_ms": 0, "end_ms": dur_ms,
            "focus": "both", "texture": "duet", "label": FOCUS_LABELS["both"],
        }]

    # Detect trailing quiet outro (last seconds where rms < 25% of track median)
    pos_rms = sorted(s["rms"] for s in secs if s["rms"] > 0.01)
    med_rms = _percentile(pos_rms, 0.50) if pos_rms else 0.1
    active_end_s = n_s
    while active_end_s > 6 and secs[active_end_s - 1]["rms"] < med_rms * 0.45:
        active_end_s -= 1
    outro_start_s = active_end_s if (n_s - active_end_s >= 2) else n_s

    # Smooth 5-second window descriptors inside [0, outro_start_s)
    def win_avg(key: str, t: int, rad: int = 2) -> float:
        lo = max(0, t - rad)
        hi = min(outro_start_s, t + rad + 1)
        return sum(secs[k][key] for k in range(lo, hi)) / max(1, hi - lo)

    sm = [
        {
            "rms": win_avg("rms", t),
            "crest": win_avg("crest", t),
            "cv": win_avg("cv", t),
            "sust": win_avg("sust", t),
            "b3": win_avg("b3", t),
            "b4": win_avg("b4", t),
            "b4f": win_avg("b4f", t),
        }
        for t in range(outro_start_s)
    ]

    # Track-wide normalization for pluckiness vs sustained-reed index
    def norm_series(vals: list[float]) -> list[float]:
        s = sorted(vals)
        lo = _percentile(s, 0.10)
        hi = _percentile(s, 0.90)
        span = max(1e-6, hi - lo)
        return [max(0.0, min(1.0, (v - lo) / span)) for v in vals]

    n_crest = norm_series([x["crest"] for x in sm])
    n_cv = norm_series([x["cv"] for x in sm])
    n_sust = norm_series([x["sust"] for x in sm])
    n_b3 = norm_series([x["b3"] for x in sm])
    n_b4f = norm_series([x["b4f"] for x in sm])

    # Orthogonal texture indices in [0, 1]
    # Pluck/Percussive texture (Banjo): high Crest + high CV + low Sustain
    pluck_idx = [0.45 * n_crest[t] + 0.35 * n_cv[t] + 0.20 * (1.0 - n_sust[t]) for t in range(outro_start_s)]
    # Sustained Reed/Harmonic texture (Melodica): high Sustain + strong 900-2.5k B3 + bright harmonics
    sust_idx = [0.42 * n_sust[t] + 0.36 * n_b3[t] + 0.22 * n_b4f[t] for t in range(outro_start_s)]
    # Contrast curve: >0 favors Texture A (Pluck), <0 favors Texture B (Sustain)
    diff = [pluck_idx[t] - sust_idx[t] for t in range(outro_start_s)]

    # Detect structural texture-change boundaries using a 6s-before vs 6s-after novelty kernel
    min_seg_s = max(8, min(16, outro_start_s // 5))
    win = min(7, max(4, outro_start_s // 10))
    nov = [0.0] * outro_start_s
    for t in range(win, outro_start_s - win):
        dp = abs(sum(pluck_idx[t:t + win]) / win - sum(pluck_idx[t - win:t]) / win)
        ds = abs(sum(sust_idx[t:t + win]) / win - sum(sust_idx[t - win:t]) / win)
        db3 = abs(sum(n_b3[t:t + win]) / win - sum(n_b3[t - win:t]) / win)
        nov[t] = 0.40 * dp + 0.40 * ds + 0.20 * db3

    nov_pos = sorted(v for v in nov if v > 0.0)
    nov_th = max(0.18, _percentile(nov_pos, 0.72) if nov_pos else 0.20)
    cands: list[tuple[float, int]] = []
    for t in range(min_seg_s, outro_start_s - min_seg_s):
        v = nov[t]
        if v >= nov_th and v >= max(nov[max(0, t - 4):min(outro_start_s, t + 5)]):
            cands.append((v, t))
    cands.sort(key=lambda x: x[0], reverse=True)
    picked: list[int] = []
    for _sc, t in cands:
        if all(abs(t - p) >= min_seg_s for p in picked):
            picked.append(t)
    bounds = sorted([0, *picked, outro_start_s])

    # If song is long enough (>= 30s) and has < 3 active parts, ensure at least 3 natural chapters
    # (Lead A -> Lead B -> Ensemble) by splitting at the strongest internal novelty peaks
    while len(bounds) < 4 and outro_start_s >= 30:
        # Split longest segment
        longest_i = max(range(len(bounds) - 1), key=lambda i: bounds[i + 1] - bounds[i])
        lo, hi = bounds[longest_i], bounds[longest_i + 1]
        if hi - lo < min_seg_s * 2:
            break
        best_t = max(range(lo + min_seg_s, hi - min_seg_s), key=lambda k: nov[k])
        bounds.insert(longest_i + 1, best_t)

    # Classify each macro chapter into lead_a / lead_b / both
    chapters: list[dict[str, Any]] = []
    n_ch = len(bounds) - 1
    for i in range(n_ch):
        a, b = bounds[i], bounds[i + 1]
        avg_p = sum(pluck_idx[a:b]) / max(1, b - a)
        avg_s = sum(sust_idx[a:b]) / max(1, b - a)
        avg_d = sum(diff[a:b]) / max(1, b - a)
        pos_u = (0.5 * (a + b)) / max(1, outro_start_s)
        chapters.append({
            "a": a, "b": b, "avg_p": avg_p, "avg_s": avg_s, "avg_d": avg_d, "pos_u": pos_u,
        })

    # Determine which texture is dominant in the opening chapter (anchors Lead A = main_role)
    first_is_pluck = chapters[0]["avg_d"] >= 0.0
    assigned: list[tuple[str, str]] = []  # (focus, texture)
    for i, ch in enumerate(chapters):
        # Final active chapter in a >=3-chapter piece where BOTH textures are present -> Duet Ensemble!
        is_last = (i == n_ch - 1)
        both_present = (ch["avg_p"] >= 0.30 and ch["avg_s"] >= 0.30) or abs(ch["avg_d"]) < 0.16
        if n_ch >= 3 and is_last and ch["pos_u"] >= 0.62 and (both_present or ch["avg_s"] >= 0.32):
            assigned.append(("both", "duet"))
        elif i == 0:
            assigned.append(("lead_a", "pluck" if first_is_pluck else "sustain"))
        else:
            # Compare against opening texture
            same_as_first = (ch["avg_d"] >= 0.0) if first_is_pluck else (ch["avg_d"] < 0.0)
            if not same_as_first and abs(ch["avg_d"]) >= 0.12:
                assigned.append(("lead_b", "sustain" if first_is_pluck else "pluck"))
            elif both_present and ch["pos_u"] >= 0.58:
                assigned.append(("both", "duet"))
            elif same_as_first and abs(ch["avg_d"]) >= 0.12:
                assigned.append(("lead_a", "pluck" if first_is_pluck else "sustain"))
            else:
                # Fallback: alternate from previous chapter for clear duet contrast
                prev_f = assigned[-1][0]
                if prev_f == "lead_a":
                    assigned.append(("lead_b", "sustain" if first_is_pluck else "pluck"))
                elif prev_f == "lead_b":
                    assigned.append(("both", "duet"))
                else:
                    assigned.append(("lead_a", "pluck" if first_is_pluck else "sustain"))

    # Merge contiguous chapters with identical focus
    segments: list[dict[str, Any]] = []
    for ch, (focus, tex) in zip(chapters, assigned):
        s_ms = ch["a"] * 1000
        e_ms = min(dur_ms, ch["b"] * 1000)
        if segments and segments[-1]["focus"] == focus:
            segments[-1]["end_ms"] = e_ms
        else:
            segments.append({
                "index": len(segments),
                "start_ms": s_ms,
                "end_ms": e_ms,
                "focus": focus,
                "texture": tex,
                "label": FOCUS_LABELS[focus],
                "pluck_score": round(ch["avg_p"], 3),
                "sustain_score": round(ch["avg_s"], 3),
            })

    if outro_start_s < n_s and segments:
        segments[-1]["end_ms"] = outro_start_s * 1000
        segments.append({
            "index": len(segments),
            "start_ms": outro_start_s * 1000,
            "end_ms": dur_ms,
            "focus": "outro",
            "texture": "outro",
            "label": FOCUS_LABELS["outro"],
            "pluck_score": 0.0,
            "sustain_score": 0.0,
        })
    elif segments:
        segments[-1]["end_ms"] = dur_ms

    return segments


def _normalize_focus_segments(
    raw_segments: list[dict[str, Any]],
    duration_ms: int,
) -> list[dict[str, Any]]:
    """Validate and sanitize user-supplied or auto-detected focus segments to cover [0, duration_ms]."""
    dur_ms = max(500, int(round(duration_ms / 50.0)) * 50)
    clean: list[dict[str, Any]] = []
    for seg in raw_segments:
        if not isinstance(seg, dict):
            continue
        focus = str(seg.get("focus") or "both").strip()
        if focus not in FOCUS_LABELS:
            focus = "both"
        a = max(0, min(dur_ms, int(round(float(seg.get("start_ms", 0)) / 50.0)) * 50))
        b = max(0, min(dur_ms, int(round(float(seg.get("end_ms", dur_ms)) / 50.0)) * 50))
        if b <= a:
            continue
        tex = str(seg.get("texture") or ("pluck" if focus == "lead_a" else "sustain" if focus == "lead_b" else "duet"))
        accents = [int(round(float(x))) for x in (seg.get("accents_ms") or []) if isinstance(x, (int, float)) and a <= float(x) <= b]
        entry = {
            "index": len(clean),
            "start_ms": a,
            "end_ms": b,
            "focus": focus,
            "texture": tex,
            "label": str(seg.get("label") or FOCUS_LABELS[focus]),
            "pluck_score": float(seg.get("pluck_score", 0.0)),
            "sustain_score": float(seg.get("sustain_score", 0.0)),
        }
        if accents:
            entry["accents_ms"] = sorted(set(accents))
        if seg.get("note"):
            entry["note"] = str(seg["note"])[:120]
        clean.append(entry)
    if not clean:
        return [{"index": 0, "start_ms": 0, "end_ms": dur_ms, "focus": "both", "texture": "duet", "label": FOCUS_LABELS["both"], "pluck_score": 0.0, "sustain_score": 0.0}]
    clean.sort(key=lambda s: s["start_ms"])
    clean[0]["start_ms"] = 0
    for i in range(1, len(clean)):
        clean[i]["start_ms"] = clean[i - 1]["end_ms"]
        if clean[i]["end_ms"] <= clean[i]["start_ms"]:
            clean[i]["end_ms"] = min(dur_ms, clean[i]["start_ms"] + 500)
    clean = [s for s in clean if s["end_ms"] > s["start_ms"]]
    clean[-1]["end_ms"] = dur_ms
    for i, s in enumerate(clean):
        s["index"] = i
    return clean


def _semantic_rig(role: str) -> dict[str, Any]:
    """Build cross-doll semantic pose table from calibrated _role_rig + _role_choreo_bank."""
    norm_role = (role or "buzz").strip().lower()
    doll_id = doll_id_for_role(norm_role)
    prof = doll_profile(doll_id)
    try:
        rig = _role_rig(norm_role)
        bank = _role_choreo_bank(norm_role, rig)
        m0_up, m0_dn = rig["motifs"][0]
        m1_up, m1_dn = rig["motifs"][1]
        m2_up, m2_dn = rig["motifs"][2]
        stand = tuple(float(v) for v in rig["stand"])
        limits_4 = tuple((int(rig["limits"][j][0]), int(rig["limits"][j][1])) for j in range(4))
        max_vels = tuple(min(220.0, max(1.0, float(v) - 20.0)) for v in rig["max_vels"])
        tokens: dict[str, tuple[float, ...]] = {
            "stand": stand,
            "base": tuple(float(v) for v in rig["base"]),
            "ready": tuple(float(v) for v in rig["ready"]),
            "m0_up": tuple(float(v) for v in m0_up),
            "m0_dn": tuple(float(v) for v in m0_dn),
            "m1_up": tuple(float(v) for v in m1_up),
            "m1_dn": tuple(float(v) for v in m1_dn),
            "m2_up": tuple(float(v) for v in m2_up),
            "m2_dn": tuple(float(v) for v in m2_dn),
            "head_up": tuple(float(v) for v in bank["head_up"]),
            "head_down": tuple(float(v) for v in bank["head_down"]),
            "left_arm": tuple(float(v) for v in bank["left_arm"]),
            "right_arm": tuple(float(v) for v in bank["right_arm"]),
            "stagger_l": tuple(float(v) for v in bank["stagger_l"]),
            "stagger_r": tuple(float(v) for v in bank["stagger_r"]),
            "full_pose": tuple(float(v) for v in bank["full_pose"]),
            "low_slam": tuple(float(v) for v in bank["low_slam"]),
        }
    except (ValueError, KeyError, FileNotFoundError):
        # Fallback for dolls without an action-library catalog: derive semantic tokens from calibrated limits
        limits_4 = tuple((int(prof["limits"][j][0]), int(prof["limits"][j][1])) for j in range(4))
        stand = tuple(float(prof["stand"][j]) for j in range(4))
        max_vels = tuple(min(220.0, max(1.0, float(v) - 20.0)) for v in (prof.get("velocities") or [240.0] * 4)[:4])
        def _pt(u0: float, u1: float, u2: float, u3: float) -> tuple[float, ...]:
            us = (u0, u1, u2, u3)
            return tuple(limits_4[j][0] + (limits_4[j][1] - limits_4[j][0]) * us[j] for j in range(4))
        tokens = {
            "stand": stand,
            "base": _pt(0.85, 0.85, 0.45, 0.50),
            "ready": _pt(0.20, 0.20, 0.80, 0.50),
            "m0_up": _pt(0.15, 0.15, 0.85, 0.50),
            "m0_dn": _pt(0.85, 0.85, 0.25, 0.50),
            "m1_up": _pt(0.15, 0.85, 0.78, 0.22),
            "m1_dn": _pt(0.75, 0.88, 0.35, 0.38),
            "m2_up": _pt(0.85, 0.15, 0.78, 0.78),
            "m2_dn": _pt(0.88, 0.75, 0.35, 0.62),
            "head_up": _pt(0.85, 0.85, 0.88, 0.50),
            "head_down": _pt(0.85, 0.85, 0.15, 0.50),
            "left_arm": _pt(0.12, 0.88, 0.72, 0.22),
            "right_arm": _pt(0.88, 0.12, 0.72, 0.78),
            "stagger_l": _pt(0.15, 0.85, 0.55, 0.22),
            "stagger_r": _pt(0.15, 0.15, 0.82, 0.78),
            "full_pose": _pt(0.10, 0.10, 0.92, 0.50),
            "low_slam": _pt(0.88, 0.88, 0.18, 0.50),
        }
    return {
        "role": norm_role,
        "doll_id": doll_id,
        "stand": stand,
        "stand_4": tuple(int(round(v)) for v in stand),
        "limits_4": limits_4,
        "max_vels": max_vels,
        "has_s4": bool(prof.get("has_s4")),
        "instrument_limits": tuple(tuple(v) for v in prof["limits"]),
        "tokens": tokens,
    }


def _emit_ticks(out: list[dict[str, Any]], joints: list[int] | tuple[int, ...], ticks: int, s4: int = 0) -> None:
    rem = max(1, int(ticks))
    while rem > 0:
        sp = min(199, rem)
        out.append({
            "joints": [int(v) for v in joints[:4]],
            "s4": 1 if s4 else 0,
            "speed": sp,
            "delay": 0,
            "loop": 0,
            "duration_ms": sp * 50,
        })
        rem -= sp


def _build_shared_beat_events(
    audio_path: str | Path,
    dur_ms: int,
    *, accompaniment: bool = False,
) -> tuple[list[tuple[float, float]], dict[str, Any]]:
    """Analyze beats & variable-tempo zones once so both dolls lock to the exact same beat grid."""
    dur_s = dur_ms / 1000.0
    try:
        analysis = analyze_beats(Path(audio_path), dur_ms, include_features=True)
    except Exception:
        analysis = {"reliable": False, "bpm": 108.0, "beats": []}
    zones = segment_tempo_zones(analysis, dur_ms) if analysis.get("reliable") else [
        {"start_s": 0.0, "end_s": dur_s, "rate": 1.0, "reason": "fallback"}
    ]
    beats = list(analysis.get("beats") or [])
    events = _build_beat_events(beats, zones, dur_s) if (analysis.get("reliable") and len(beats) >= 2) else []
    if accompaniment and analysis.get("reliable"):
        # Instrument strokes use actual musical anchors, never dance energy multipliers
        # or off-beat section entrances. Both players share this unmodified clock.
        events = [(float(t), 1.0) for t in beats if 0.1 <= t < dur_s - 0.5]
    if len(events) < 2:
        bpm = float(analysis.get("bpm") or 108.0)
        if not (40.0 <= bpm <= 180.0):
            bpm = 108.0
        period = 60.0 / bpm
        t = min(0.5, period)
        events = []
        while t < dur_s - 0.35:
            events.append((round(t, 6), 1.0))
            t += period
    return events, analysis


def _synth_role_track(
    srig: dict[str, Any],
    segments: list[dict[str, Any]],
    events: list[tuple[float, float]],
    energy_gate,
    total_ticks: int,
    *,
    is_main: bool,
    style: str = "dual_dance",
    reach: dict | None = None,
    shared: dict | None = None,
) -> list[dict[str, Any]]:
    """Synthesize a beat-locked, phrase-structured semantic track for one role."""
    stand = srig["stand"]
    stand_4 = srig["stand_4"]
    limits_4 = srig["limits_4"]
    max_vels = srig["max_vels"]
    tokens = srig["tokens"]
    has_s4 = srig["has_s4"]

    def focus_at(t_ms: float) -> dict[str, Any]:
        for seg in segments:
            if seg["start_ms"] <= t_ms < seg["end_ms"]:
                return seg
        return segments[-1]

    frames: list[dict[str, Any]] = []
    first_tk = int(round(events[0][0] / 0.05)) if events else 10
    steady_ticks = max(1, min(10, first_tk - 4))
    _emit_ticks(frames, stand_4, steady_ticks, s4=0)
    cur_tick = steady_ticks
    cur_pose = stand_4

    # Independent phrase counters so lead/duet/support each have smooth 8-beat phrase structure;
    # duet_step is driven identically on both roles from the shared beat index!
    lead_fast = 0
    lead_mid = 0
    lead_half = 0
    duet_fast = 0
    duet_mid = 0
    support_step = 0
    support_sub = 0
    battle_step = 0
    lyrical_sub = 0
    prev_focus: str | None = None

    for t_sec, rate in events:
        tk = int(round(t_sec / 0.05))
        if tk > total_ticks - 4 or tk <= cur_tick + 3:
            continue
        seg = focus_at(t_sec * 1000.0)
        focus = seg["focus"]

        if focus != prev_focus:
            if focus == "both":
                duet_fast = duet_mid = 0
            elif (focus == "lead_a" and is_main) or (focus == "lead_b" and not is_main):
                lead_fast = lead_mid = lead_half = 0
            else:
                support_step = support_sub = 0
            prev_focus = focus

        if focus == "outro" or rate <= 0.0:
            if cur_pose != stand_4:
                gap = tk - cur_tick
                mv = min(gap, 14 if style == "dual_lyrical_sway" else 12)
                if gap > mv:
                    _emit_ticks(frames, cur_pose, gap - mv, s4=0)
                _emit_ticks(frames, stand_4, mv, s4=0)
                cur_tick = tk
                cur_pose = stand_4
            continue

        eg = float(energy_gate(t_sec))
        if eg <= 0.0:
            if cur_pose != stand_4:
                gap = tk - cur_tick
                mv = min(gap, 14 if style == "dual_lyrical_sway" else 12)
                if gap > mv:
                    _emit_ticks(frames, cur_pose, gap - mv, s4=0)
                _emit_ticks(frames, stand_4, mv, s4=0)
                cur_tick = tk
                cur_pose = stand_4
            continue
        eg_scale = max(0.80, min(1.12, eg))

        # Lyrical sway skips rapid 2x sub-beats for calm, flowing breathing phrasing
        if style == "dual_lyrical_sway" and rate >= 1.99:
            lyrical_sub += 1
            if lyrical_sub % 2 == 1:
                continue

        is_duet = (focus == "both")
        if style == "dual_hiphop_battle" and not is_duet:
            # Explicit 8-beat 1v1 battle alternation between main and partner
            turn_is_main = ((battle_step // 8) % 2) == 0
            is_lead = (turn_is_main == is_main)
            battle_step += 1
        else:
            is_lead = is_duet or (focus == "lead_a" and is_main) or (focus == "lead_b" and not is_main)

        mv_cap = 11 if is_lead else 13
        if style == "dual_hiphop_battle":
            mv_cap = (8 if rate >= 1.99 else (12 if rate <= 0.51 else 9)) if is_lead else 12
            rate_gain = 1.05 if rate >= 1.99 else (0.86 if rate <= 0.51 else 1.0)
            if is_duet:
                pat = _HIPHOP_DUET_PATTERNS[(duet_mid // 8) % len(_HIPHOP_DUET_PATTERNS)]
                tok = pat[duet_mid % len(pat)]
                if not is_main:
                    tok = _MIRROR_TOKEN.get(tok, tok)
                duet_mid += 1
                amp = 1.10 * rate_gain * eg_scale
                s4 = (1 if tok in ("full_pose", "m0_up", "low_slam") else 0) if has_s4 else 0
            elif is_lead:
                pat = _HIPHOP_LEAD_PATTERNS[(lead_mid // 8) % len(_HIPHOP_LEAD_PATTERNS)]
                tok = pat[lead_mid % len(pat)]
                lead_mid += 1
                amp = 1.08 * rate_gain * eg_scale
                s4 = (1 if tok in ("full_pose", "m0_up", "m1_up", "m2_up") else 0) if has_s4 else 0
            else:
                if rate >= 1.99:
                    support_sub += 1
                    if support_sub % 2 == 1:
                        continue
                pat = _HIPHOP_HYPE_PATTERNS[(support_step // 8) % len(_HIPHOP_HYPE_PATTERNS)]
                tok = pat[support_step % len(pat)]
                support_step += 1
                amp = 0.68 * rate_gain * eg_scale
                s4 = 0
        elif style == "dual_lyrical_sway":
            mv_cap = (15 if rate >= 0.99 else 18) if is_lead else 18
            rate_gain = 0.88 if rate <= 0.51 else 1.0
            if is_duet:
                pat = _LYRICAL_DUET_PATTERNS[(duet_mid // 8) % len(_LYRICAL_DUET_PATTERNS)]
                tok = pat[duet_mid % len(pat)]
                if not is_main:
                    tok = _MIRROR_TOKEN.get(tok, tok)
                duet_mid += 1
                amp = 0.88 * rate_gain * eg_scale
                s4 = 0
            elif is_lead:
                pat = _LYRICAL_LEAD_PATTERNS[(lead_mid // 8) % len(_LYRICAL_LEAD_PATTERNS)]
                tok = pat[lead_mid % len(pat)]
                lead_mid += 1
                amp = 0.84 * rate_gain * eg_scale
                s4 = 0
            else:
                pat = _LYRICAL_SUPPORT_PATTERNS[(support_step // 8) % len(_LYRICAL_SUPPORT_PATTERNS)]
                tok = pat[support_step % len(pat)]
                support_step += 1
                amp = 0.66 * rate_gain * eg_scale
                s4 = 0
        elif style == "dual_kids_playful":
            mv_cap = (10 if rate >= 1.99 else (14 if rate <= 0.51 else 12)) if is_lead else 13
            rate_gain = 1.04 if rate >= 1.99 else (0.86 if rate <= 0.51 else 1.0)
            if is_duet:
                # 1-beat canon wave relay + mirror waving so waves ripple from main -> partner!
                pat = _KIDS_CANON_PATTERNS[(duet_mid // 8) % len(_KIDS_CANON_PATTERNS)]
                idx = duet_mid if is_main else (duet_mid - 1)
                tok = pat[idx % len(pat)]
                if not is_main:
                    tok = _MIRROR_TOKEN.get(tok, tok)
                duet_mid += 1
                amp = 0.94 * rate_gain * eg_scale
                s4 = (1 if tok in ("head_up", "ready") else 0) if has_s4 else 0
            elif is_lead:
                pat = _KIDS_LEAD_PATTERNS[(lead_mid // 8) % len(_KIDS_LEAD_PATTERNS)]
                tok = pat[lead_mid % len(pat)]
                lead_mid += 1
                amp = 0.92 * rate_gain * eg_scale
                s4 = (1 if tok in ("m1_up", "m2_up", "head_up") else 0) if has_s4 else 0
            else:
                if rate >= 1.99:
                    support_sub += 1
                    if support_sub % 2 == 1:
                        continue
                pat = _KIDS_SUPPORT_PATTERNS[(support_step // 8) % len(_KIDS_SUPPORT_PATTERNS)]
                tok = pat[support_step % len(pat)]
                support_step += 1
                amp = 0.66 * rate_gain * eg_scale
                s4 = 0
        elif style == "dual_rock_anthem":
            mv_cap = (8 if rate >= 1.99 else (12 if rate <= 0.51 else 9)) if is_lead else 10
            rate_gain = 1.04 if rate >= 1.99 else (0.86 if rate <= 0.51 else 1.0)
            if is_duet:
                pat = _ROCK_DUET_PATTERNS[(duet_mid // 8) % len(_ROCK_DUET_PATTERNS)]
                tok = pat[duet_mid % len(pat)]
                if not is_main:
                    tok = _MIRROR_TOKEN.get(tok, tok)
                duet_mid += 1
                amp = 1.10 * rate_gain * eg_scale
                s4 = (1 if tok in ("full_pose", "m0_up", "low_slam") else 0) if has_s4 else 0
            elif is_lead:
                pat = _ROCK_LEAD_PATTERNS[(lead_mid // 8) % len(_ROCK_LEAD_PATTERNS)]
                tok = pat[lead_mid % len(pat)]
                lead_mid += 1
                amp = 1.08 * rate_gain * eg_scale
                s4 = (1 if tok in ("full_pose", "m1_up", "m2_up") else 0) if has_s4 else 0
            else:
                if rate >= 1.99:
                    support_sub += 1
                    if support_sub % 2 == 1:
                        continue
                pat = _ROCK_RHYTHM_PATTERNS[(support_step // 8) % len(_ROCK_RHYTHM_PATTERNS)]
                tok = pat[support_step % len(pat)]
                support_step += 1
                amp = 0.80 * rate_gain * eg_scale
                s4 = (1 if tok == "m0_up" else 0) if has_s4 else 0
        else:
            # dual_dance (流行齐舞): lead/support alternation + mirrored chorus sync
            mv_cap = (10 if rate >= 1.99 else (13 if rate <= 0.51 else 11)) if is_lead else 13
            if is_duet:
                if rate >= 1.99:
                    pat = _DUET_2X_PATTERNS[(duet_fast // 8) % len(_DUET_2X_PATTERNS)]
                    tok = pat[duet_fast % len(pat)]
                    duet_fast += 1
                    amp = 1.05 * eg_scale
                else:
                    pat = _DUET_1X_PATTERNS[(duet_mid // 8) % len(_DUET_1X_PATTERNS)]
                    tok = pat[duet_mid % len(pat)]
                    duet_mid += 1
                    amp = 1.02 * eg_scale
                if not is_main:
                    tok = _MIRROR_TOKEN.get(tok, tok)
                s4 = (1 if tok in ("full_pose", "m0_up", "ready") else 0) if has_s4 else 0
            elif is_lead:
                if rate >= 1.99:
                    pat = _LEAD_2X_PATTERNS[(lead_fast // 8) % len(_LEAD_2X_PATTERNS)]
                    tok = pat[lead_fast % len(pat)]
                    lead_fast += 1
                    amp = 1.08 * eg_scale
                elif rate <= 0.51:
                    pat = _LEAD_HALF_PATTERNS[(lead_half // 8) % len(_LEAD_HALF_PATTERNS)]
                    tok = pat[lead_half % len(pat)]
                    lead_half += 1
                    amp = 0.98 * eg_scale
                else:
                    pat = _LEAD_1X_PATTERNS[(lead_mid // 8) % len(_LEAD_1X_PATTERNS)]
                    tok = pat[lead_mid % len(pat)]
                    lead_mid += 1
                    amp = 1.04 * eg_scale
                s4 = (1 if tok in ("full_pose", "m0_up", "m1_up", "m2_up") else 0) if has_s4 else 0
            else:
                if rate >= 1.99:
                    support_sub += 1
                    if support_sub % 2 == 1:
                        continue
                pat = _SUPPORT_PATTERNS[(support_step // 8) % len(_SUPPORT_PATTERNS)]
                tok = pat[support_step % len(pat)]
                support_step += 1
                amp = 0.72 * eg_scale
                s4 = 0

        amp = max(0.58, amp)
        raw_target = tokens.get(tok, stand)
        target = tuple(
            max(limits_4[j][0], min(limits_4[j][1], int(round(stand[j] + amp * (raw_target[j] - stand[j])))))
            for j in range(4)
        )
        gap = tk - cur_tick
        move_ticks = min(gap, mv_cap)
        dt = move_ticks * 0.05
        safe_scale = 1.0
        for j in range(4):
            dist = abs(target[j] - cur_pose[j])
            cap = max(1.0, max_vels[j] * dt)
            safe_scale = min(safe_scale, cap / max(dist, 1e-9))
        if is_duet:
            if reach is not None:
                reach[tk] = safe_scale
            if shared is not None:
                safe_scale = min(safe_scale,shared.get(tk,1.))
        safe_target = tuple(
            max(limits_4[j][0], min(limits_4[j][1], cur_pose[j] + math.trunc(safe_scale * (target[j] - cur_pose[j]))))
            for j in range(4)
        )
        if safe_target == cur_pose:
            continue

        # Wait BEFORE movement so target pose lands RIGHT ON beat tk
        wait_ticks = gap - move_ticks
        if wait_ticks > 0:
            _emit_ticks(frames, cur_pose, wait_ticks, s4=0)
        _emit_ticks(frames, safe_target, move_ticks, s4=s4)
        cur_tick = tk
        cur_pose = safe_target

    rem = total_ticks - cur_tick
    if rem > 0:
        mv = min(rem, 12)
        _emit_ticks(frames, stand_4, mv, s4=0)
        if rem > mv:
            _emit_ticks(frames, stand_4, rem - mv, s4=0)

    return frames


def _synth_accompaniment_track(
    srig: dict[str, Any],
    segments: list[dict[str, Any]],
    events: list[tuple[float, float]],
    energy_gate,
    total_ticks: int,
    *,
    is_main: bool,
    instrument: str,
) -> list[dict[str, Any]]:
    """Synthesize instrument-simulation accompaniment track (Woody=Banjo, Buzz=Melodica).

    In `both` (ensemble) segments, each character keeps playing its own instrument independently
    at full 100% expressive energy — NO forced unison choreography.
    """
    # Preserve the original calibrated Woody banjo / Buzz melodica performance.
    if (srig["role"], instrument) not in (("woody", "banjo"), ("buzz", "melodica")):
        from .instrument_motion import synthesize_instrument
        return synthesize_instrument(srig, segments, events, energy_gate, total_ticks, is_main=is_main, instrument=instrument)
    role = srig["role"]
    stand = srig["stand"]
    stand_4 = srig["stand_4"]
    limits_4 = srig["limits_4"]
    max_vels = srig["max_vels"]
    tokens = srig["tokens"]
    has_s4 = srig["has_s4"]

    def clamp_j(j: int, v: float) -> int:
        return max(limits_4[j][0], min(limits_4[j][1], int(round(v))))

    def focus_at(t_ms: float) -> dict[str, Any]:
        for seg in segments:
            if seg["start_ms"] <= t_ms < seg["end_ms"]:
                return seg
        return segments[-1]

    # Calibrated instrument kinematics per doll
    if instrument == "banjo":
        if role == "woody":
            l_neck = 6.0
            r_up, r_dn = 22.0, 66.0
            r_sup_up, r_sup_dn = 38.0, 64.0
            h_up, h_mid, h_dn = 60.0, 42.0, 16.0
            w_c, w_l, w_r = 80.0, 52.0, 108.0
            w_sl, w_sr = 66.0, 94.0
        else:
            l_neck = tokens["left_arm"][0]
            r_up, r_dn = tokens["right_arm"][1], stand[1]
            r_sup_up = stand[1] + 0.55 * (r_up - stand[1])
            r_sup_dn = stand[1] + 0.12 * (r_up - stand[1])
            h_up, h_dn = tokens["head_up"][2], tokens["head_down"][2]
            h_mid = 0.5 * (h_up + h_dn)
            w_c = stand[3]
            w_span = (limits_4[3][1] - limits_4[3][0]) * 0.22
            w_l, w_r = w_c - w_span, w_c + w_span
            w_sl, w_sr = w_c - w_span * 0.5, w_c + w_span * 0.5
    else:
        # Melodica: both arms raised HIGH and held STEADY; waist yaw + head pitch drive the beat!
        if role == "buzz":
            l_hold, r_hold = 18.0, 18.0
            h_up, h_mid, h_dn = 78.0, 52.0, 16.0
            w_c = 90.0
            w_l, w_r = 28.0, 152.0
            w_sl, w_sr = 58.0, 122.0
        else:
            l_hold, r_hold = tokens["full_pose"][0], tokens["full_pose"][1]
            h_up, h_dn = tokens["head_up"][2], tokens["head_down"][2]
            h_mid = 0.5 * (h_up + h_dn)
            w_c = stand[3]
            w_span = (limits_4[3][1] - limits_4[3][0]) * 0.36
            w_l, w_r = w_c - w_span, w_c + w_span
            w_sl, w_sr = w_c - w_span * 0.45, w_c + w_span * 0.45

    frames: list[dict[str, Any]] = []
    first_tk = int(round(events[0][0] / 0.05)) if events else 10
    steady_ticks = max(1, min(10, first_tk - 4))
    _emit_ticks(frames, stand_4, steady_ticks, s4=0)
    cur_tick = steady_ticks
    cur_pose = stand_4

    beat_i = 0
    sup_sub = 0

    # Expressive 8-beat waist phrasing cycles
    banjo_waist_lead = (w_c, w_l, w_l, w_c, w_c, w_r, w_r, w_c)
    banjo_waist_sup = (w_c, w_sl, w_c, w_c, w_c, w_sr, w_c, w_c)
    melodica_waist_phrases = (
        (w_l, w_sl, w_r, w_sr, w_l, w_c, w_r, w_c),
        (w_l, w_l, w_c, w_r, w_r, w_sr, w_sl, w_c),
        (w_r, w_c, w_l, w_c, w_r, w_sr, w_l, w_sl),
    )
    melodica_waist_sup = (w_sl, w_c, w_sr, w_c, w_sl, w_sl, w_sr, w_c)

    for t_sec, rate in events:
        tk = int(round(t_sec / 0.05))
        if tk > total_ticks - 4 or tk <= cur_tick + 3:
            continue
        seg = focus_at(t_sec * 1000.0)
        focus = seg["focus"]

        if focus == "outro" or rate <= 0.0:
            if cur_pose != stand_4:
                gap = tk - cur_tick
                mv = min(gap, 12)
                if gap > mv:
                    _emit_ticks(frames, cur_pose, gap - mv, s4=0)
                _emit_ticks(frames, stand_4, mv, s4=0)
                cur_tick = tk
                cur_pose = stand_4
            continue

        eg = float(energy_gate(t_sec))
        if eg <= 0.0:
            # Brief quiet breath during active performance: keep holding instrument posture!
            continue

        # In `both` (ensemble), BOTH players play their own instrument at full lead energy — NOT unified!
        is_active_lead = (focus == "both") or (focus == "lead_a" and is_main) or (focus == "lead_b" and not is_main)

        if not is_active_lead and rate >= 1.99:
            sup_sub += 1
            if sup_sub % 2 == 1:
                continue  # Support comps on main 1x beats during 2x lead bursts

        if instrument == "banjo":
            # Left arm held highest on banjo headstock (tiny fretting vibrato every 4 beats)
            s0 = l_neck + (3.0 if (beat_i % 4 == 2) else 0.0)
            if is_active_lead:
                # Right arm repeatedly strums up/down on every beat
                s1 = r_up if (beat_i % 2 == 0) else r_dn
                # Crisp beat-locked head nod (deeper nod on strong downbeats)
                s2 = h_dn if (beat_i % 2 == 1) else (h_up if (beat_i % 4 == 0) else h_mid + 0.6 * (h_up - h_mid))
                s3 = banjo_waist_lead[beat_i % len(banjo_waist_lead)]
            else:
                # Supporting banjo comping: still holding neck high + lighter rhythmic strum & nod
                s1 = r_sup_up if (beat_i % 2 == 0) else r_sup_dn
                s2 = (h_mid + 0.45 * (h_dn - h_mid)) if (beat_i % 2 == 1) else (h_mid + 0.55 * (h_up - h_mid))
                s3 = banjo_waist_sup[beat_i % len(banjo_waist_sup)]
        else:
            # Melodica: BOTH hands raised high and held STEADY (no arm movement!)
            s0 = l_hold
            s1 = r_hold
            if is_active_lead:
                phrase = melodica_waist_phrases[(beat_i // 8) % len(melodica_waist_phrases)]
                s3 = phrase[beat_i % len(phrase)]
                # Expressive beat-locked head nod synced to melodica phrasing
                s2 = h_dn if (beat_i % 2 == 1) else h_up
            else:
                s3 = melodica_waist_sup[beat_i % len(melodica_waist_sup)]
                s2 = (h_mid + 0.45 * (h_dn - h_mid)) if (beat_i % 2 == 1) else (h_mid + 0.65 * (h_up - h_mid))

        beat_i += 1
        target = (clamp_j(0, s0), clamp_j(1, s1), clamp_j(2, s2), clamp_j(3, s3))
        gap = tk - cur_tick
        move_ticks = min(gap, 10 if (instrument == "banjo" and is_active_lead) else 12)
        dt = move_ticks * 0.05
        safe_scale = 1.0
        for j in range(4):
            dist = abs(target[j] - cur_pose[j])
            cap = max(1.0, max_vels[j] * dt)
            safe_scale = min(safe_scale, cap / max(dist, 1e-9))
        safe_target = tuple(
            max(limits_4[j][0], min(limits_4[j][1], cur_pose[j] + math.trunc(safe_scale * (target[j] - cur_pose[j]))))
            for j in range(4)
        )
        if safe_target == cur_pose:
            continue

        wait_ticks = gap - move_ticks
        if wait_ticks > 0:
            _emit_ticks(frames, cur_pose, wait_ticks, s4=0)
        s4 = (1 if (is_active_lead and beat_i % 2 == 0) else 0) if has_s4 else 0
        _emit_ticks(frames, safe_target, move_ticks, s4=s4)
        cur_tick = tk
        cur_pose = safe_target

    rem = total_ticks - cur_tick
    if rem > 0:
        mv = min(rem, 12)
        _emit_ticks(frames, stand_4, mv, s4=0)
        if rem > mv:
            _emit_ticks(frames, stand_4, rem - mv, s4=0)

    return frames


def _parse_mmss_ms(token: str) -> int:
    m = re.fullmatch(r"\s*(\d{1,2}):(\d{2}(?:\.\d+)?)\s*", token)
    if not m:
        raise ValueError(f"无效时间戳: {token}")
    mins = int(m.group(1))
    secs = float(m.group(2))
    return int(round((mins * 60.0 + secs) * 1000.0))


def parse_duet_timeline_text(
    text: str,
    duration_ms: int,
    main_role: str = "woody",
    partner_role: str = "buzz",
) -> list[dict[str, Any]]:
    """Parse human/LLM duet timestamp notes into normalized chorus focus segments.

    Example line:
      0:13 – 0:41：低沉沙哑男中音（胡迪） 独唱
      1:07 – 1:35：双人合声（副歌段，1:26–1:27 穿插呼喊）
    """
    dur_ms = max(500, int(round(duration_ms / 50.0)) * 50)
    main_r = (main_role or "woody").strip().lower()
    part_r = (partner_role or "buzz").strip().lower()
    main_kws = _ROLE_KEYWORDS.get(main_r, (main_r,)) + ("主角",)
    part_kws = _ROLE_KEYWORDS.get(part_r, (part_r,)) + ("伙伴",)

    line_re = re.compile(
        r"(\d{1,2}:\d{2}(?:\.\d+)?)\s*[-–—~～至到]+\s*(\d{1,2}:\d{2}(?:\.\d+)?)\s*[:：\-–—\s]*(.*)"
    )
    inline_ts_re = re.compile(r"(\d{1,2}:\d{2}(?:\.\d+)?)")

    parsed: list[dict[str, Any]] = []
    for raw_line in str(text or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        m = line_re.search(line)
        if not m:
            continue
        a_ms = max(0, min(dur_ms, int(round(_parse_mmss_ms(m.group(1)) / 50.0)) * 50))
        b_ms = max(0, min(dur_ms, int(round(_parse_mmss_ms(m.group(2)) / 50.0)) * 50))
        if b_ms <= a_ms:
            continue
        desc = m.group(3).strip()
        low = desc.lower()

        # Extract inline accent timestamps (e.g. "1:26–1:27 穿插呼喊", "2:13 穿插呼喊")
        accents_ms: list[int] = []
        if any(k in desc for k in ("呼喊", "重音", "定格", "高音", "爆发", "喊")):
            for tm in inline_ts_re.finditer(desc):
                t_ms = _parse_mmss_ms(tm.group(1))
                if a_ms <= t_ms <= b_ms:
                    accents_ms.append(int(round(t_ms / 50.0)) * 50)

        # Classify segment role/state
        if any(k in desc for k in ("尾奏", "尾声", "归位")):
            focus = "outro"
        elif any(k in desc for k in ("前奏", "间奏", "纯器乐", "器乐", "过门")):
            focus = "instrumental"
        elif any(k in desc for k in ("念白", "笑声", "对白", "独白", "欢笑")):
            focus = "spoken"
        elif any(k in desc for k in ("哼唱", "轻哼", "无词")):
            focus = "duet_hum"
        elif any(k in desc for k in ("副歌", "高潮", "齐唱")):
            focus = "duet_chorus"
        elif any(k in desc for k in ("双人", "合声", "合唱", "导歌", "预副歌")) and not any(k in desc for k in ("独唱", "主唱")):
            focus = "duet_build"
        else:
            # Check primary singer (strip parenthetical backing-vocal note before matching!)
            head_desc = re.sub(r"[（(][^）)]*[）)]", " ", desc)
            head_low = head_desc.lower()
            has_main = any(k in head_low for k in main_kws) or any(k in low for k in main_kws)
            has_part = any(k in head_low for k in part_kws) or any(k in low for k in part_kws)
            main_in_head = any(k in head_low for k in main_kws)
            part_in_head = any(k in head_low for k in part_kws)
            if main_in_head and not part_in_head:
                focus = "solo_a"
            elif part_in_head and not main_in_head:
                focus = "solo_b"
            elif has_main and not has_part:
                focus = "solo_a"
            elif has_part and not has_main:
                focus = "solo_b"
            else:
                focus = "duet_build"

        entry: dict[str, Any] = {
            "start_ms": a_ms,
            "end_ms": b_ms,
            "focus": focus,
            "texture": focus,
            "label": FOCUS_LABELS[focus],
            "note": desc[:100],
        }
        if accents_ms:
            entry["accents_ms"] = sorted(set(accents_ms))
        parsed.append(entry)

    if not parsed:
        return []

    parsed.sort(key=lambda s: s["start_ms"])
    # Fill leading/internal/trailing gaps cleanly (gaps >= 1500ms become instrumental; tiny gaps extend previous)
    filled: list[dict[str, Any]] = []
    cursor = 0
    for seg in parsed:
        a, b = seg["start_ms"], seg["end_ms"]
        if a > cursor:
            if a - cursor >= 1500 or not filled:
                filled.append({
                    "start_ms": cursor,
                    "end_ms": a,
                    "focus": "instrumental",
                    "texture": "instrumental",
                    "label": FOCUS_LABELS["instrumental"],
                })
            else:
                filled[-1]["end_ms"] = a
        elif a < cursor:
            a = cursor
        if b > a:
            filled.append({**seg, "start_ms": a, "end_ms": b})
            cursor = b
    if cursor < dur_ms:
        if dur_ms - cursor >= 1500 and filled and filled[-1]["focus"] != "outro":
            filled.append({
                "start_ms": cursor,
                "end_ms": dur_ms,
                "focus": "outro",
                "texture": "outro",
                "label": FOCUS_LABELS["outro"],
            })
        elif filled:
            filled[-1]["end_ms"] = dur_ms

    return _normalize_focus_segments(filled, dur_ms)


def _synth_duet_singing_track(
    srig: dict[str, Any],
    segments: list[dict[str, Any]],
    events: list[tuple[float, float]],
    energy_gate,
    total_ticks: int,
    *,
    is_main: bool,
) -> list[dict[str, Any]]:
    """Synthesize duet singing choreography with solo expression, listener interaction,
    crescendo build, and symmetrical left-right call-and-response chorus climax.
    """
    stand = srig["stand"]
    stand_4 = srig["stand_4"]
    limits_4 = srig["limits_4"]
    max_vels = srig["max_vels"]
    tokens = srig["tokens"]
    has_s4 = srig["has_s4"]

    def seg_at(t_ms: float) -> dict[str, Any]:
        for seg in segments:
            if seg["start_ms"] <= t_ms < seg["end_ms"]:
                return seg
        return segments[-1]

    frames: list[dict[str, Any]] = []
    first_tk = int(round(events[0][0] / 0.05)) if events else 10
    steady_ticks = max(1, min(10, first_tk - 4))
    _emit_ticks(frames, stand_4, steady_ticks, s4=0)
    cur_tick = steady_ticks
    cur_pose = stand_4

    step_i = 0
    sub_i = 0
    prev_seg_idx: int | None = None

    for t_sec, rate in events:
        tk = int(round(t_sec / 0.05))
        if tk > total_ticks - 4 or tk <= cur_tick + 3:
            continue
        t_ms = t_sec * 1000.0
        seg = seg_at(t_ms)
        focus = seg["focus"]
        seg_idx = seg.get("index", 0)
        if seg_idx != prev_seg_idx:
            step_i = 0
            sub_i = 0
            prev_seg_idx = seg_idx

        if focus == "outro" or rate <= 0.0:
            if cur_pose != stand_4:
                gap = tk - cur_tick
                mv = min(gap, 12)
                if gap > mv:
                    _emit_ticks(frames, cur_pose, gap - mv, s4=0)
                _emit_ticks(frames, stand_4, mv, s4=0)
                cur_tick = tk
                cur_pose = stand_4
            continue

        eg = float(energy_gate(t_sec))
        if eg <= 0.0 and focus not in ("spoken", "duet_hum"):
            continue
        eg_scale = max(0.82, min(1.12, eg if eg > 0.0 else 0.85))

        # Normalize legacy lead_a/lead_b/both into singing states
        if focus == "lead_a":
            focus = "solo_a"
        elif focus == "lead_b":
            focus = "solo_b"
        elif focus == "both":
            focus = "duet_chorus"

        # Check for inline shout / accent cue (e.g. 1:26, 2:13)
        accents = seg.get("accents_ms") or []
        is_shout = any(abs(t_ms - a) <= 450.0 for a in accents)

        # Rate thinning for calm/listening states during 2x beat bursts
        calm_state = focus in ("instrumental", "duet_hum") or (focus == "solo_a" and not is_main) or (focus == "solo_b" and is_main)
        if calm_state and rate >= 1.99:
            sub_i += 1
            if sub_i % 2 == 1:
                continue

        if is_shout:
            # Both roles synchronously fire an energetic shout climax freeze!
            tok = "full_pose"
            amp = 1.10
            s4 = 1 if has_s4 else 0
            mv_cap = 9
        elif focus == "instrumental":
            pat = _SING_INSTRUMENTAL_PATTERNS[(step_i // 8) % len(_SING_INSTRUMENTAL_PATTERNS)]
            tok = pat[step_i % len(pat)]
            if not is_main:
                tok = _MIRROR_TOKEN.get(tok, tok)
            amp = 0.48 * eg_scale
            s4 = 0
            mv_cap = 14
        elif focus == "spoken":
            pat = _SING_SPOKEN_PATTERNS[(step_i // 8) % len(_SING_SPOKEN_PATTERNS)]
            tok = pat[step_i % len(pat)]
            if not is_main:
                tok = _MIRROR_TOKEN.get(tok, tok)
            amp = 0.78 * eg_scale
            s4 = (1 if step_i % 2 == 0 else 0) if has_s4 else 0
            mv_cap = 10
        elif focus in ("solo_a", "solo_b"):
            is_singer = (focus == "solo_a" and is_main) or (focus == "solo_b" and not is_main)
            if is_singer:
                pat = _SING_SOLO_LEAD_PATTERNS[(step_i // 8) % len(_SING_SOLO_LEAD_PATTERNS)]
                tok = pat[step_i % len(pat)]
                amp = 1.02 * eg_scale
                s4 = (1 if tok in ("full_pose", "ready", "head_up") else 0) if has_s4 else 0
                mv_cap = 12
            else:
                pat = _SING_SOLO_LISTEN_PATTERNS[(step_i // 8) % len(_SING_SOLO_LISTEN_PATTERNS)]
                tok = pat[step_i % len(pat)]
                if not is_main:
                    tok = _MIRROR_TOKEN.get(tok, tok)
                amp = 0.56 * eg_scale
                s4 = 0
                mv_cap = 14
        elif focus == "duet_build":
            # Progressive crescendo from 68% -> 96% with symmetrical left-right opening
            span = max(1.0, float(seg["end_ms"] - seg["start_ms"]))
            prog = max(0.0, min(1.0, (t_ms - seg["start_ms"]) / span))
            pat = _SING_BUILD_PATTERNS[(step_i // 8) % len(_SING_BUILD_PATTERNS)]
            tok = pat[step_i % len(pat)]
            if not is_main:
                tok = _MIRROR_TOKEN.get(tok, tok)
            amp = (0.68 + 0.28 * prog) * eg_scale
            s4 = (1 if prog > 0.5 and step_i % 2 == 0 else 0) if has_s4 else 0
            mv_cap = 12
        elif focus == "duet_hum":
            pat = _SING_HUM_PATTERNS[0]
            tok = pat[step_i % len(pat)]
            if not is_main:
                tok = _MIRROR_TOKEN.get(tok, tok)
            amp = 0.55 * eg_scale
            s4 = 0
            mv_cap = 14
        else:
            # duet_chorus: high-energy beat-locked chorus with left-right symmetry & call-and-response!
            pat = _SING_CHORUS_PATTERNS[(step_i // 8) % len(_SING_CHORUS_PATTERNS)]
            tok = pat[step_i % len(pat)]
            # Partner mirrors directional left/right tokens for stage symmetry, while unison power poses stay identical!
            if not is_main:
                tok = _MIRROR_TOKEN.get(tok, tok)
            amp = 1.06 * eg_scale
            s4 = (1 if tok in ("full_pose", "m0_up", "ready") else 0) if has_s4 else 0
            mv_cap = 11

        step_i += 1
        amp = max(0.58, amp)
        raw_target = tokens.get(tok, stand)
        target = tuple(
            max(limits_4[j][0], min(limits_4[j][1], int(round(stand[j] + amp * (raw_target[j] - stand[j])))))
            for j in range(4)
        )
        gap = tk - cur_tick
        move_ticks = min(gap, mv_cap)
        dt = move_ticks * 0.05
        safe_scale = 1.0
        for j in range(4):
            dist = abs(target[j] - cur_pose[j])
            cap = max(1.0, max_vels[j] * dt)
            safe_scale = min(safe_scale, cap / max(dist, 1e-9))
        safe_target = tuple(
            max(limits_4[j][0], min(limits_4[j][1], cur_pose[j] + math.trunc(safe_scale * (target[j] - cur_pose[j]))))
            for j in range(4)
        )
        if safe_target == cur_pose:
            continue

        wait_ticks = gap - move_ticks
        if wait_ticks > 0:
            _emit_ticks(frames, cur_pose, wait_ticks, s4=0)
        _emit_ticks(frames, safe_target, move_ticks, s4=s4)
        cur_tick = tk
        cur_pose = safe_target

    rem = total_ticks - cur_tick
    if rem > 0:
        mv = min(rem, 12)
        _emit_ticks(frames, stand_4, mv, s4=0)
        if rem > mv:
            _emit_ticks(frames, stand_4, rem - mv, s4=0)

    return frames


def generate_dual_dance_pair(
    audio_path: str | Path,
    duration_ms: int,
    main_role: str,
    partner_role: str,
    *,
    focus_segments: list[dict[str, Any]] | None = None,
    algorithm: str = "dual_dance",
    instruments: dict[str, str] | None = None,
    timeline_text: str | None = None,
) -> tuple[bytes, bytes, dict[str, Any]]:
    """Generate coordinated (main_raw, partner_raw, diagnostics) for two dolls performing to one track."""
    alg = normalize_dual_algorithm(algorithm)
    dur_ms = max(500, int(round(duration_ms / 50.0)) * 50)
    total_ticks = dur_ms // 50

    if focus_segments:
        segments = _normalize_focus_segments(focus_segments, dur_ms)
    elif alg == "dual_duet_singing" and timeline_text and str(timeline_text).strip():
        segments = parse_duet_timeline_text(str(timeline_text), dur_ms, main_role, partner_role)
        if not segments:
            segments = analyze_dual_focus_timeline(audio_path, dur_ms, main_role, partner_role)
    else:
        segments = analyze_dual_focus_timeline(audio_path, dur_ms, main_role, partner_role)

    events, analysis = _build_shared_beat_events(audio_path, dur_ms, accompaniment=alg == "dual_accompaniment")
    energy_gate = make_energy_gate(analysis) if analysis.get("reliable") else (lambda _t: 1.0)

    shared = {}
    main_srig = _semantic_rig(main_role)
    partner_srig = _semantic_rig(partner_role)

    if alg == "dual_accompaniment":
        from .instrument_motion import normalize_instruments, INSTRUMENTS
        bindings = normalize_instruments(instruments, main_role, partner_role)
        main_inst, partner_inst = bindings[main_role], bindings[partner_role]
        main_frames = _synth_accompaniment_track(
            main_srig, segments, events, energy_gate, total_ticks, is_main=True, instrument=main_inst
        )
        partner_frames = _synth_accompaniment_track(
            partner_srig, segments, events, energy_gate, total_ticks, is_main=False, instrument=partner_inst
        )
        alg_id = "dual_accompaniment"
        alg_name = f"双人伴奏（{INSTRUMENTS[main_inst][0]}×{INSTRUMENTS[partner_inst][0]}）"
    elif alg == "dual_duet_singing":
        main_frames = _synth_duet_singing_track(main_srig, segments, events, energy_gate, total_ticks, is_main=True)
        partner_frames = _synth_duet_singing_track(partner_srig, segments, events, energy_gate, total_ticks, is_main=False)
        alg_id = "dual_duet_singing"
        alg_name = "双人合唱"
    else:
        # For simultaneous accents use the smaller achievable travel fraction.
        # A second pass retains each dancer's actual previous pose after a reduction.
        def render(rig, is_main, **options):
            return _synth_role_track(rig,segments,events,energy_gate,total_ticks,
                                     is_main=is_main,style=alg,**options)
        left, right = {}, {}
        main_frames = render(main_srig,True,reach=left)
        partner_frames = render(partner_srig,False,reach=right)
        shared = {k:min(left[k],right[k]) for k in left.keys() & right.keys()
                  if min(left[k],right[k]) < 1.}
        if shared:
            main_frames = render(main_srig,True,shared=shared)
            partner_frames = render(partner_srig,False,shared=shared)
        alg_id = alg
        alg_name = DUAL_DANCE_STYLES.get(alg, "流行齐舞")

    from .motion_v5 import refine, VERSION, motion_revision
    main_raw = pack_motion_frames(main_frames, main_srig["stand_4"])
    partner_raw = pack_motion_frames(partner_frames, partner_srig["stand_4"])

    def limits(rig):
        return dict(doll_profile(rig['doll_id']),velocities=rig['max_vels'])
    main_raw, main_stats = refine(main_raw, limits(main_srig))
    partner_raw, partner_stats = refine(partner_raw, limits(partner_srig))
    return main_raw, partner_raw, {
        "motion_version": VERSION, "motion_revision": motion_revision(),
        "trajectory": {"main": main_stats, "partner": partner_stats, "shared_reductions": len(shared)},
        "instruments": bindings if alg == "dual_accompaniment" else {},
        "algorithm": alg_id,
        "algorithm_name": alg_name,
        "source_action": alg_id,
        "continuous": True,
        "duration_ms": dur_ms,
        "bpm": round(float(analysis.get("bpm") or 0.0), 1),
        "beat_events": len(events),
        "beat_clock": "tracked_1x" if alg == "dual_accompaniment" and analysis.get("reliable") else "estimated_1x" if alg == "dual_accompaniment" else "dance_energy_zones",
        "main_role": main_role,
        "partner_role": partner_role,
        "main_doll_id": main_srig["doll_id"],
        "partner_doll_id": partner_srig["doll_id"],
        "main_frames": len(main_raw)//59,
        "partner_frames": len(partner_raw)//59,
        "focus_segments": segments,
    }
