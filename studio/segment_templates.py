"""Universal interval motion templates for replacing any '自动过渡' span across all algorithms & all 18 dolls."""
from __future__ import annotations

import math
from typing import Any

from .debug_editor import profile as doll_profile

SEGMENT_TEMPLATES: tuple[dict[str, str], ...] = (
    {
        "id": "calm_wide",
        "name": "慢摆舒展（大幅慢速）",
        "desc": "大幅度缓慢连贯舒展，适合静谧铺垫与慢歌过渡",
    },
    {
        "id": "slow_groove",
        "name": "缓步律动（中慢稳健）",
        "desc": "中慢速稳健摇摆，克制推进，适合主歌与中段过渡",
    },
    {
        "id": "progressive_build",
        "name": "递进蓄力（由慢渐快）",
        "desc": "区间内动作频率从慢到快循序加速，适合高潮前铺垫",
    },
    {
        "id": "medium_bounce",
        "name": "中速律动（1x 踩拍）",
        "desc": "标准节奏左右交替律动，适合常规副歌与明快段落",
    },
    {
        "id": "fast_impact",
        "name": "高潮爆发（高速冲击）",
        "desc": "高速大幅强反差冲击，EVE 自动配合胸灯爆闪",
    },
    {
        "id": "wave_sway",
        "name": "波浪摇摆（连贯流动）",
        "desc": "双臂与身体连贯波浪流动，适合间奏与旋律起伏",
    },
    {
        "id": "still_hold",
        "name": "待机静止（微呼吸保持）",
        "desc": "以当前姿态或站姿为中心小幅呼吸，适合留白停顿",
    },
)

_TEMPLATE_BY_ID = {t["id"]: t for t in SEGMENT_TEMPLATES}


def template_catalog() -> list[dict[str, str]]:
    return [dict(t) for t in SEGMENT_TEMPLATES]


# Normalized poses (0.0 = joint min limit, 1.0 = joint max limit) for [s0, s1, s2, s3].
# Mapped to each doll's own calibrated [lo, hi] limits and blended toward stand by `amplitude`.
_POSES_CALM_WIDE = (
    (0.16, 0.84, 0.80, 0.16),
    (0.84, 0.16, 0.80, 0.84),
    (0.14, 0.14, 0.88, 0.50),
    (0.88, 0.25, 0.16, 0.22),
    (0.25, 0.88, 0.16, 0.78),
    (0.22, 0.22, 0.24, 0.50),
)

_POSES_SLOW_GROOVE = (
    (0.22, 0.78, 0.76, 0.24),
    (0.78, 0.22, 0.76, 0.76),
    (0.25, 0.25, 0.82, 0.50),
    (0.82, 0.30, 0.28, 0.30),
    (0.30, 0.82, 0.28, 0.70),
    (0.28, 0.28, 0.68, 0.50),
)

_POSES_MEDIUM = (
    (0.14, 0.82, 0.78, 0.22),
    (0.82, 0.14, 0.78, 0.78),
    (0.18, 0.18, 0.88, 0.50),
    (0.85, 0.85, 0.22, 0.50),
    (0.16, 0.72, 0.68, 0.18),
    (0.72, 0.16, 0.68, 0.82),
)

_POSES_IMPACT = (
    (0.06, 0.06, 0.94, 0.50),
    (0.06, 0.52, 0.88, 0.08),
    (0.52, 0.06, 0.88, 0.92),
    (0.10, 0.10, 0.08, 0.88),
    (0.06, 0.06, 0.94, 0.14),
    (0.08, 0.88, 0.82, 0.12),
    (0.88, 0.08, 0.82, 0.88),
    (0.12, 0.12, 0.90, 0.50),
)

_POSES_WAVE = (
    (0.15, 0.85, 0.72, 0.20),
    (0.35, 0.35, 0.84, 0.40),
    (0.85, 0.15, 0.72, 0.80),
    (0.65, 0.65, 0.32, 0.60),
)


def _norm_to_joints(
    norm_pose: tuple[float, float, float, float],
    limits: list[list[int]],
    stand: list[int],
    amp: float,
) -> list[int]:
    out: list[int] = []
    for j in range(4):
        lo, hi = int(limits[j][0]), int(limits[j][1])
        target = lo + (hi - lo) * norm_pose[j]
        val = stand[j] + (target - stand[j]) * amp
        out.append(max(lo, min(hi, int(round(val)))))
    return out


def _clamp_joints(joints: list[int], limits: list[list[int]]) -> list[int]:
    return [
        max(int(limits[j][0]), min(int(limits[j][1]), int(round(joints[j]))))
        for j in range(4)
    ]


def _emit_frame_ticks(
    out: list[dict[str, Any]],
    joints: list[int],
    ticks: int,
    s4: int,
) -> None:
    rem = max(1, int(ticks))
    while rem > 0:
        sp = min(199, rem)
        out.append({
            "joints": list(joints),
            "s4": 1 if s4 else 0,
            "speed": sp,
            "delay": 0,
            "loop": 0,
            "duration_ms": sp * 50,
        })
        rem -= sp


def _resolve_s4(has_s4: bool, s4_mode: str, default_val: int, step_idx: int) -> int:
    if not has_s4:
        return 0
    mode = (s4_mode or "auto").strip().lower()
    if mode == "off":
        return 0
    if mode == "on":
        return 1
    if mode == "pulse":
        return 1 if (step_idx % 2 == 1) else 0
    return 1 if default_val else 0


def render_segment_template(
    doll_id: str,
    template_id: str,
    duration_ticks: int,
    *,
    amplitude: float = 1.0,
    speed_scale: float = 1.0,
    s4_mode: str = "auto",
    start_joints: list[int] | None = None,
    end_joints: list[int] | None = None,
) -> dict[str, Any]:
    """Generate physically valid frames for a single transition interval summing to `duration_ticks`."""
    tid = (template_id or "").strip()
    if tid not in _TEMPLATE_BY_ID:
        raise ValueError(f"不支持的动作模板：{tid}")
    total = int(duration_ticks)
    if total < 2:
        raise ValueError("区间时长过短（至少 0.1 秒）")
    if total > 12000:
        raise ValueError("单段模板区间过长")

    try:
        prof = doll_profile(doll_id)
    except Exception:
        did_u = (doll_id or "").strip().upper()
        if did_u in ("MINI-EVE", "EVE"):
            from .dolls.eve import EVE_LIMITS, EVE_STAND, EVE_VELOCITIES
            prof = {
                "doll_id": "MINI-EVE",
                "stand": list(EVE_STAND),
                "limits": [list(r) for r in EVE_LIMITS],
                "velocities": list(EVE_VELOCITIES),
                "has_s4": True,
            }
        else:
            raise
    limits = prof["limits"]
    stand = [int(v) for v in prof["stand"]]
    has_s4 = bool(prof.get("has_s4"))

    amp = max(0.35, min(1.0, float(amplitude)))
    spd = max(0.5, min(2.0, float(speed_scale)))

    def scaled_step(base_ticks: int, min_t: int = 4, max_t: int = 120) -> int:
        return max(min_t, min(max_t, int(round(base_ticks / spd))))

    frames: list[dict[str, Any]] = []
    pos = 0
    step_idx = 0

    if tid == "still_hold":
        base_pose = _clamp_joints(start_joints, limits) if (start_joints and len(start_joints) >= 4) else list(stand)
        breath_hi = _clamp_joints(
            [base_pose[0], base_pose[1], base_pose[2] + int(round(6 * amp)), base_pose[3]],
            limits,
        )
        breath_lo = _clamp_joints(
            [base_pose[0], base_pose[1], base_pose[2] - int(round(4 * amp)), base_pose[3]],
            limits,
        )
        while pos < total:
            rem = total - pos
            step = scaled_step(44, min_t=16, max_t=90)
            if rem <= int(step * 1.4):
                step = rem
            pose = breath_hi if step_idx % 2 == 0 else breath_lo
            s4 = _resolve_s4(has_s4, s4_mode, 0, step_idx)
            _emit_frame_ticks(frames, pose, step, s4)
            pos += step
            step_idx += 1

    elif tid == "calm_wide":
        while pos < total:
            rem = total - pos
            step = scaled_step(56 if step_idx % 2 == 0 else 64, min_t=20, max_t=110)
            if rem <= int(step * 1.35):
                step = rem
            pose = _norm_to_joints(_POSES_CALM_WIDE[step_idx % len(_POSES_CALM_WIDE)], limits, stand, amp)
            s4 = _resolve_s4(has_s4, s4_mode, 0, step_idx)
            _emit_frame_ticks(frames, pose, step, s4)
            pos += step
            step_idx += 1

    elif tid == "slow_groove":
        while pos < total:
            rem = total - pos
            step = scaled_step(38 if step_idx % 2 == 0 else 32, min_t=14, max_t=80)
            if rem <= int(step * 1.35):
                step = rem
            pose = _norm_to_joints(_POSES_SLOW_GROOVE[step_idx % len(_POSES_SLOW_GROOVE)], limits, stand, amp)
            s4 = _resolve_s4(has_s4, s4_mode, 0, step_idx)
            _emit_frame_ticks(frames, pose, step, s4)
            pos += step
            step_idx += 1

    elif tid == "progressive_build":
        while pos < total:
            rem = total - pos
            u = pos / max(1, total)  # 0.0 -> 1.0
            # Accelerate smoothly from ~1.5s (30 ticks) down to ~0.45s (9 ticks)
            base_t = int(round(30 - 21 * u))
            step = scaled_step(base_t, min_t=6, max_t=60)
            if rem <= step + 5:
                step = rem
            pool = _POSES_IMPACT if u >= 0.65 else (_POSES_MEDIUM if u >= 0.30 else _POSES_SLOW_GROOVE)
            pose = _norm_to_joints(pool[step_idx % len(pool)], limits, stand, min(1.0, amp * (0.85 + 0.15 * u)))
            default_s4 = 1 if (u >= 0.50 and step_idx % 2 == 1) else 0
            s4 = _resolve_s4(has_s4, s4_mode, default_s4, step_idx)
            _emit_frame_ticks(frames, pose, step, s4)
            pos += step
            step_idx += 1

    elif tid == "medium_bounce":
        while pos < total:
            rem = total - pos
            step = scaled_step(16 if step_idx % 2 == 0 else 14, min_t=7, max_t=36)
            if rem <= step + 5:
                step = rem
            pose = _norm_to_joints(_POSES_MEDIUM[step_idx % len(_POSES_MEDIUM)], limits, stand, amp)
            default_s4 = 1 if (step_idx % 2 == 1) else 0
            s4 = _resolve_s4(has_s4, s4_mode, default_s4, step_idx)
            _emit_frame_ticks(frames, pose, step, s4)
            pos += step
            step_idx += 1

    elif tid == "wave_sway":
        while pos < total:
            rem = total - pos
            step = scaled_step(22, min_t=10, max_t=48)
            if rem <= step + 6:
                step = rem
            pose = _norm_to_joints(_POSES_WAVE[step_idx % len(_POSES_WAVE)], limits, stand, amp)
            default_s4 = 1 if (step_idx % 4 == 1) else 0
            s4 = _resolve_s4(has_s4, s4_mode, default_s4, step_idx)
            _emit_frame_ticks(frames, pose, step, s4)
            pos += step
            step_idx += 1

    elif tid == "fast_impact":
        while pos < total:
            rem = total - pos
            step = scaled_step(5 if step_idx % 2 == 0 else 7, min_t=4, max_t=16)
            if rem <= step + 3:
                step = rem
            pose = _norm_to_joints(_POSES_IMPACT[step_idx % len(_POSES_IMPACT)], limits, stand, amp)
            default_s4 = 1 if (step_idx % 3 != 2) else 0
            s4 = _resolve_s4(has_s4, s4_mode, default_s4, step_idx)
            _emit_frame_ticks(frames, pose, step, s4)
            pos += step
            step_idx += 1

    # Optionally blend the final frame smoothly toward end_joints if provided and interval is long enough
    if end_joints and len(end_joints) >= 4 and len(frames) >= 2:
        ej = _clamp_joints(end_joints, limits)
        last = frames[-1]["joints"]
        frames[-1]["joints"] = [int(round(0.45 * last[j] + 0.55 * ej[j])) for j in range(4)]

    # Respect each doll's physical/editor max angular velocity so saving project never fails velocity validation
    vels = prof.get("velocities") or [300.0, 300.0, 300.0, 300.0]
    prev_j = _clamp_joints(start_joints, limits) if (start_joints and len(start_joints) >= 4) else list(stand)
    initial = list(prev_j)
    for fr in frames:
        sp = max(1, int(fr["speed"]))
        cur_j = list(fr["joints"])
        for j in range(4):
            max_delta = max(1, int(math.floor((float(vels[j]) - 0.5) * sp / 20.0)))
            diff = cur_j[j] - prev_j[j]
            if abs(diff) > max_delta:
                cur_j[j] = prev_j[j] + (max_delta if diff > 0 else -max_delta)
        fr["joints"] = _clamp_joints(cur_j, limits)
        prev_j = fr["joints"]

    from .motion_v5 import VERSION, motion_revision, refine
    from .ws_bridge import pack_motion_frames, parse_motion_frames
    raw, stats = refine(pack_motion_frames(frames), prof, start=initial, closed=False, budget=4096)
    frames = parse_motion_frames(raw)
    return {
        "motion_version": VERSION, "motion_revision": motion_revision(), "trajectory": stats,
        "template_id": tid,
        "template_name": _TEMPLATE_BY_ID[tid]["name"],
        "doll_id": prof["doll_id"],
        "has_s4": has_s4,
        "duration_ticks": total,
        "frames": frames,
    }
