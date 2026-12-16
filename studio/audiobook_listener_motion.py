"""Natural audiobook listener companion motion: calm, low-frequency, gentle reactions to narration."""
from __future__ import annotations

import hashlib
import math
from pathlib import Path

from .arranged_motion import _role_rig
from .beat_dance import MAX_FRAMES, append_hold_move
from .human_choreo_motion import _role_choreo_bank
from .motion_library import algorithms
from .motion_timing import append_arrival_move, arrival_diagnostics
from .woody_speech_motion import NO_AUDIO_CODE, TICK_MS, _decode_pcm_16k, _percentile, _serialize_frame, _validate

ENGINE = "audiobook_listener_v2"


def _blend(a: tuple[float, ...], b: tuple[float, ...], t: float) -> tuple[float, ...]:
    t = max(0.0, min(1.0, t))
    return tuple(x + (y - x) * t for x, y in zip(a, b))


def _clamp4(pose4: tuple[float, ...], limits_4: list[tuple[int, int]]) -> tuple[int, ...]:
    return tuple(max(limits_4[j][0], min(limits_4[j][1], int(round(pose4[j])))) for j in range(4))


def _extract_speech_envelope(path: Path, duration_ms: int, start_ms: int = 0, _analysis: dict | None = None) -> tuple[list[float], float]:
    """Return (rms_frames, hop_s) at ~50ms resolution for pause & emphasis detection."""
    if _analysis is not None and _analysis.get("energy"):
        hop_s = (_analysis.get("analysis_hop_ms") or 20) / 1000.0
        return [float(v) for v in _analysis["energy"]], hop_s
    if not path.is_file():
        n = max(1, duration_ms // 50)
        return [0.35] * n, 0.05
    samples = _decode_pcm_16k(path, start_ms=start_ms, span_ms=duration_ms)
    hop = 800  # 50ms at 16kHz
    frames: list[float] = []
    for i in range(0, len(samples), hop):
        blk = samples[i : i + hop]
        if not blk:
            continue
        rms = math.sqrt(sum(v * v for v in blk) / len(blk)) / 32768.0
        frames.append(rms)
    if not frames:
        return [0.0], 0.05
    p95 = max(1e-5, _percentile(sorted(frames), 95.0))
    return [min(1.0, v / p95) for v in frames], 0.05


def _listener_pose_bank(role: str, stand: tuple[float, ...], bank: dict) -> dict[str, tuple[float, ...]]:
    """Build bold, clearly perceptible (82%..95% travel on a ~10cm doll), calm listener poses."""
    return {
        "calm_rest": stand,
        "nod_agree": _blend(stand, bank["head_down"], 0.95),
        "attentive_up": _blend(stand, bank["head_up"], 0.92),
        "tilt_l": _blend(stand, bank["left_arm"], 0.82),
        "tilt_r": _blend(stand, bank["right_arm"], 0.82),
        "soft_react_l": _blend(stand, bank["left_arm"], 0.95),
        "soft_react_r": _blend(stand, bank["right_arm"], 0.95),
    }


from .motion_v5 import generated


@generated
def generate_audiobook_listener_motion(
    path: str | Path,
    duration_ms: int,
    style: dict,
    *,
    start_ms: int = 0,
    audio_code: int = NO_AUDIO_CODE,
    role: str = "woody",
    _analysis: dict | None = None,
) -> tuple[bytes, dict]:
    """Generate calm, natural bystander/listener companion motion for audiobooks and storytelling."""
    norm_role = (role or "woody").strip().lower()
    total_ticks = max(1, duration_ms // TICK_MS)
    duration_ms = total_ticks * TICK_MS
    dur_s = duration_ms / 1000.0
    path = Path(path)

    rig = _role_rig(norm_role)
    cat = rig["cat"]
    stand = tuple(float(v) for v in rig["stand"])
    stand_full = rig["stand_full"]
    limits_4 = rig["limits"][:4]
    max_vels = rig["max_vels"]
    bank = _role_choreo_bank(norm_role, rig)
    poses = _listener_pose_bank(norm_role, stand, bank)

    # Keep listener calm via low frequency and unhurried speed, while ensuring >=50% perceptible travel on a ~10cm doll
    amp_map = {"gentle": 0.85, "natural": 0.95, "intense": 1.00}
    amp = min(1.0, amp_map.get(style.get("intensity", "natural"), 0.95) * float(style.get("amplitude", 1.0)))

    env, hop_s = _extract_speech_envelope(path, duration_ms, start_ms=start_ms, _analysis=_analysis)
    n_env = len(env)
    non_silent = sorted(v for v in env if v > 0.04)
    speech_thr = max(0.06, _percentile(non_silent, 15.0) * 0.7) if non_silent else 0.08
    emphasis_thr = max(0.45, _percentile(non_silent, 82.0)) if non_silent else 0.70

    def env_mean(t0: float, t1: float) -> float:
        i0 = max(0, min(n_env - 1, int(round(t0 / hop_s))))
        i1 = max(i0 + 1, min(n_env, int(round(t1 / hop_s))))
        return sum(env[i0:i1]) / max(1, i1 - i0)

    def env_peak(t0: float, t1: float) -> float:
        i0 = max(0, min(n_env - 1, int(round(t0 / hop_s))))
        i1 = max(i0 + 1, min(n_env, int(round(t1 / hop_s))))
        return max(env[i0:i1]) if i1 > i0 else 0.0

    # Natural organic spacing: ~3.6s to 6.6s between listener reactions (even slower in half pace)
    pace_scale = 1.35 if style.get("pace") == "half" else 1.0
    min_gap_s = 3.6 * pace_scale
    max_gap_s = 6.6 * pace_scale

    stand_4 = tuple(int(round(v)) for v in stand)
    steps: list[tuple[tuple[int, ...], int, int]] = [(stand_4, min(16, max(4, total_ticks // 20)), 0)]
    cur_tick = steps[0][1]
    cur_pose = stand_4

    # Deterministic organic variation from duration/role so gestures don't feel mechanically looped
    cycle_tilts = ("tilt_l", "tilt_r")
    tilt_idx = 0
    reaction_idx = 0
    reactions: list[dict] = []

    offset_s = style.get("sync_offset_ms", 0) / 1000.
    t = max(1.2, cur_tick * 0.05 - offset_s)
    while t < dur_s - 1.4:
        # Search for a natural sentence pause or narration emphasis within [t + min_gap_s, t + max_gap_s]
        win_start = t + min_gap_s
        win_end = min(dur_s - 1.2, t + max_gap_s)
        if win_start >= dur_s - 1.2:
            break

        best_t = None
        event_kind = "shift"

        # 1) Look for a clear narration pause (>= 0.40s quiet following speech)
        scan = win_start
        while scan <= win_end:
            prev_e = env_mean(max(0.0, scan - 0.8), scan)
            cur_e = env_mean(scan, min(dur_s, scan + 0.45))
            if prev_e >= speech_thr and cur_e < speech_thr:
                best_t = scan + 0.15
                # Long pause -> calm settle; short sentence pause -> agreeing nod
                long_e = env_mean(scan, min(dur_s, scan + 1.4))
                event_kind = "rest" if long_e < speech_thr else "pause_nod"
                break
            scan += 0.20

        # 2) Otherwise look for an emphasis / emotional peak in narration
        if best_t is None:
            scan = win_start
            peak_val = 0.0
            peak_t = None
            while scan <= win_end:
                pk = env_peak(scan, min(dur_s, scan + 0.35))
                if pk > peak_val:
                    peak_val = pk
                    peak_t = scan
                scan += 0.25
            if peak_t is not None and peak_val >= emphasis_thr:
                best_t = peak_t
                event_kind = "emphasis"
            else:
                # 3) Continuous steady narration: gentle organic posture shift or nod
                offset = ((reaction_idx * 37) % 10) * 0.14  # organic 0..1.26s jitter
                best_t = min(win_end, win_start + 0.8 + offset)
                event_kind = "quiet_rest" if env_mean(best_t - 0.5, best_t + 0.5) < speech_thr else "shift"

        target_tick = int(round((best_t + offset_s) / 0.05))
        if target_tick <= cur_tick + 12 or target_tick >= total_ticks - 14:
            t = best_t
            continue

        # Select natural listener gesture with organic variety (avoid repeating only head nods)
        if event_kind in ("rest", "quiet_rest"):
            pose_key = "calm_rest"
            move_ticks = 18
        elif event_kind == "pause_nod":
            if reaction_idx % 3 == 0:
                pose_key = "nod_agree"
                move_ticks = 13
            elif reaction_idx % 3 == 1:
                pose_key = cycle_tilts[tilt_idx % 2]
                tilt_idx += 1
                move_ticks = 17
            else:
                pose_key = "attentive_up"
                move_ticks = 15
        elif event_kind == "emphasis":
            if reaction_idx % 2 == 0:
                pose_key = "soft_react_l" if tilt_idx % 2 == 0 else "soft_react_r"
                tilt_idx += 1
            else:
                pose_key = "attentive_up"
            move_ticks = 15
        else:
            if reaction_idx % 2 == 0:
                pose_key = cycle_tilts[tilt_idx % 2]
                tilt_idx += 1
            else:
                pose_key = "nod_agree"
            move_ticks = 16

        target4 = _clamp4(_blend(stand, poses[pose_key], amp), limits_4)
        min_safe = max(
            10,
            max(int(abs(target4[j] - cur_pose[j]) / max(1.0, (max_vels[j] - 40.0) * 0.05)) + 1 for j in range(4)),
        )
        move_ticks = max(min_safe, min(24, move_ticks))

        gap = target_tick - cur_tick
        target4 = append_arrival_move(steps, target4, gap, move_ticks=min(gap, move_ticks), max_velocities=max_vels)
        cur_tick = target_tick
        cur_pose = target4
        reactions.append({"t_s": round(best_t, 2), "target_ms": target_tick * 50, "kind": event_kind, "pose": pose_key})

        # For a subtle nod, gently return to resting/tilted listening stance ~0.65s later
        if pose_key == "nod_agree" and cur_tick + 24 < total_ticks - 12:
            settle_key = cycle_tilts[tilt_idx % 2] if (reaction_idx % 3 == 1) else "calm_rest"
            settle_pose = _clamp4(_blend(stand, poses[settle_key], amp * 0.90), limits_4)
            settle_pose = append_arrival_move(steps, settle_pose, 14, move_ticks=12, max_velocities=max_vels)
            cur_tick += 14
            cur_pose = settle_pose

        reaction_idx += 1
        t = cur_tick * 0.05 - offset_s

    if cur_tick < total_ticks:
        append_hold_move(steps, stand_4, total_ticks - cur_tick, move_ticks=min(total_ticks - cur_tick, 20))

    full_steps: list[tuple[tuple[int, ...], int, int]] = []
    for p4, sp, dl in steps[:MAX_FRAMES]:
        full = list(stand_full)
        for j in range(4):
            full[j] = p4[j]
        full_steps.append((tuple(full), sp, dl))

    raw_bytes = b"".join(
        _serialize_frame(joints, sp, dl, audio_code if i == 0 else NO_AUDIO_CODE)
        for i, (joints, sp, dl) in enumerate(full_steps)
    )

    definition = next((a for a in algorithms() if a["id"] == style["algorithm"]), {"name": "有声读物", "version": "1.0.0"})
    checked = _validate(full_steps, cat, total_ticks)
    checked.update(
        engine=ENGINE,
        source_action=f'{ENGINE}:{style["algorithm"]}@{definition["version"]}',
        doll_id=f"MINI-{norm_role.upper()}",
        continuous=True,
        motion_type="music",
        intensity=style["intensity"],
        algorithm=style["algorithm"],
        algorithm_name=definition["name"],
        algorithm_version=definition["version"],
        settings=style,
        audio_sha256=hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else "",
        reaction_count=len(reactions),
        avg_interval_s=round(dur_s / max(1, len(reactions)), 2),
        reactions=reactions,
        **arrival_diagnostics(full_steps, [r["target_ms"] // 50 for r in reactions]),
        frames=len(full_steps),
        bytes=len(raw_bytes),
    )
    return raw_bytes, checked
