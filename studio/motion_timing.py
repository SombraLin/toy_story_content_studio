"""Exact arrival deadlines for the 50ms move / 100ms hold device protocol."""
from __future__ import annotations
import math


def append_wait(steps, pose, ticks):
    """Wait at the CURRENT pose; split long waits within sp/dl field limits."""
    while ticks > 0:
        delay = min(255, max(0, (ticks - 1) // 2))
        speed = min(199, ticks - 2 * delay)
        steps.append((pose, speed, delay))
        ticks -= speed + delay * 2


def append_arrival_move(steps, target, gap, *, move_ticks=None, max_velocities=None):
    """Reach target at the end of gap. Wait first, move last, never hold after.

    A travel that cannot fit is scaled proportionally across all joints (matching
    dynamic_tempo_motion), preserving pose geometry without postponing the beat
    deadline. Returns the actual target pose.
    """
    if gap <= 0:
        return steps[-1][0]
    previous = steps[-1][0]
    move = min(gap, 199, max(1, gap if move_ticks is None else int(move_ticks)))
    target = tuple(target)
    if max_velocities is not None:
        dt = move * 0.05
        safe_scale = 1.0
        for j, limit in enumerate(max_velocities):
            if j >= len(target):
                break
            dist = abs(target[j] - previous[j])
            cap = max(1.0, max(1.0, limit - 20.0) * dt)
            if dist > cap:
                safe_scale = min(safe_scale, cap / dist)
        if safe_scale < 1.0:
            target = tuple(
                previous[j] + math.trunc(safe_scale * (target[j] - previous[j]))
                for j in range(len(target))
            )
    append_wait(steps, previous, gap - move)
    steps.append((target, move, 0))
    return target


def build_dynamic_beat_schedule(
    analysis: dict,
    duration_ms: int,
    *,
    offset_s: float = 0.0,
    cur_tick: int = 0,
    max_rate: float = 2.0,
    min_rate: float = 0.5,
    pace: str = "normal",
    allow_rest: bool = True,
    tail_ticks: int = 4,
    fallback_step_ticks: int = 10,
) -> list[tuple[int, float]]:
    """Shared dynamic-tempo beat scheduler derived from dynamic_tempo_motion.

    Uses segment_tempo_zones + _build_beat_events so every style gets automatic
    0x / 0.5x / 1x / 2x section responsiveness clamped to its own rate envelope.
    """
    from .dynamic_tempo_motion import _build_beat_events
    from .music_sections import segment_tempo_zones

    total_ticks = max(1, duration_ms // 50)
    dur_s = total_ticks * 0.05
    beats = analysis.get("beats") or []
    lyrical_octave = analysis.get("tempo_prominence", 1.0) < 0.25 and analysis.get("bpm", 0.0) > 135

    if analysis.get("reliable") and len(beats) >= 2:
        zones = segment_tempo_zones(analysis, duration_ms)
        clamped_zones = []
        for z in zones:
            r = float(z.get("rate", 1.0))
            if r <= 0.0:
                nr = 0.0 if allow_rest else min_rate
            else:
                if pace == "half" or lyrical_octave:
                    r = max(0.5, r * 0.5)
                nr = max(min_rate, min(max_rate, r))
            clamped_zones.append({**z, "rate": nr})
        raw_events = _build_beat_events(beats, clamped_zones, dur_s)
        schedule: list[tuple[int, float]] = []
        last_tk = cur_tick
        for t_sec, rate in raw_events:
            tk = int(round((t_sec + offset_s) / 0.05))
            if tk > total_ticks - tail_ticks or tk <= last_tk + 3:
                continue
            schedule.append((tk, rate))
            last_tk = tk
        if schedule:
            return schedule

    # Fallback regular grid when audio beat tracking is unavailable/unreliable
    step = max(4, fallback_step_ticks * (2 if pace == "half" else 1))
    tk = max(cur_tick + 4, step)
    fallback_rate = min(max_rate, 0.5 if pace == "half" else 1.0)
    out: list[tuple[int, float]] = []
    while tk <= total_ticks - tail_ticks:
        out.append((tk, fallback_rate))
        tk += step
    return out


def arrival_diagnostics(steps, target_ticks):
    """Measure serialized moving-frame arrivals against selected 50ms anchors."""
    targets = set(target_ticks)
    clock = 0
    previous = steps[0][0]
    events = []
    for pose, speed, delay in steps:
        end = clock + speed + 2 * delay
        if end in targets and pose != previous:
            events.append({'target_ms': end * 50, 'arrival_ms': (clock + speed) * 50})
        previous = pose
        clock = end
    return {'arrival_policy': 'pose_on_anchor', 'arrival_events': events,
            'max_arrival_error_ms': max((abs(e['arrival_ms'] - e['target_ms']) for e in events), default=0)}
