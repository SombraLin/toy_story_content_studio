"""Graceful lyrical sway choreography for acapella, classical, piano, and slow emotional music."""
from __future__ import annotations

import hashlib
from pathlib import Path

from .arranged_motion import _role_rig
from .beat_dance import MAX_FRAMES, analyze_beats, append_hold_move, make_energy_gate
from .human_choreo_motion import _role_choreo_bank
from .motion_library import algorithms
from .motion_timing import append_arrival_move, arrival_diagnostics, build_dynamic_beat_schedule
from .music_sections import segment_tempo_zones
from .woody_speech_motion import NO_AUDIO_CODE, TICK_MS, _serialize_frame, _validate

ENGINE = "lyrical_sway_v2"


def _blend(a: tuple[float, ...], b: tuple[float, ...], t: float) -> tuple[float, ...]:
    t = max(0.0, min(1.0, t))
    return tuple(x + (y - x) * t for x, y in zip(a, b))


def _clamp_full(pose4: tuple[float, ...], stand_full: tuple[int, ...], limits_4: list[tuple[int, int]]) -> tuple[int, ...]:
    out = list(stand_full)
    for i in range(min(4, len(pose4))):
        lo, hi = limits_4[i]
        out[i] = max(lo, min(hi, int(round(pose4[i]))))
    return tuple(out)


from .motion_v5 import generated


@generated
def generate_lyrical_sway_motion(
    path: str | Path,
    duration_ms: int,
    style: dict,
    *,
    start_ms: int = 0,
    audio_code: int = NO_AUDIO_CODE,
    role: str = "buzz",
    _analysis: dict | None = None,
) -> tuple[bytes, dict]:
    norm_role = (role or "buzz").strip().lower()
    total_ticks = max(1, duration_ms // TICK_MS)
    duration_ms = total_ticks * TICK_MS
    dur_s = duration_ms / 1000.0
    path = Path(path)

    analysis = _analysis if _analysis is not None else analyze_beats(path, duration_ms, start_ms=start_ms, include_features=True)
    rig = _role_rig(norm_role)
    cat = rig["cat"]
    stand = tuple(float(v) for v in rig["stand"])
    stand_full = rig["stand_full"]
    limits_4 = rig["limits"][:4]
    bank = _role_choreo_bank(norm_role, rig)

    # Lyrical != tiny movement: on a ~10cm doll, arms/waist need full, bold travel at slow, smooth speed.
    amp_map = {"gentle": 0.80, "natural": 0.95, "intense": 1.00}
    amp = min(1.0, amp_map.get(style.get("intensity", "natural"), 0.95) * float(style.get("amplitude", 1.0)))

    # Choose a calm, unhurried breathing cadence (1.6s ~ 2.4s per lyrical sway arc)
    bpm = float(analysis.get("bpm") or 0.0)
    if analysis.get("reliable") and 60.0 <= bpm <= 105.0 and float(analysis.get("tempo_prominence", 0.0)) >= 0.18:
        arc_s = max(1.5, min(2.4, (60.0 / bpm) * 2.0))
    else:
        arc_s = 2.0
    if style.get("pace") == "half":
        arc_s = min(3.2, arc_s * 1.4)

    energy = analysis.get("energy") or []
    onset = analysis.get("onset_envelope") or []
    hop_s = (analysis.get("analysis_hop_ms") or 20) / 1000.0
    gate = make_energy_gate(analysis)
    max_vels = rig["max_vels"]

    # Build a 4-second smoothed local onset-density curve [0.0, 1.0] to sense musical acceleration/deceleration
    win_half = max(10, int(round(2.0 / hop_s)))
    density_samples: list[float] = []
    if onset:
        prefix = [0.0]
        for v in onset:
            prefix.append(prefix[-1] + float(v))
        n_on = len(onset)
        for i in range(0, n_on, max(1, win_half // 4)):
            a = max(0, i - win_half)
            b = min(n_on, i + win_half)
            density_samples.append((prefix[b] - prefix[a]) / max(1, b - a))
        d_sorted = sorted(density_samples)
        d_lo = d_sorted[int(0.15 * (len(d_sorted) - 1))] if d_sorted else 0.0
        d_hi = d_sorted[int(0.90 * (len(d_sorted) - 1))] if d_sorted else 1.0
        d_span = max(0.06, d_hi - d_lo)
    else:
        prefix, n_on, d_lo, d_span = [0.0], 0, 0.0, 1.0

    def density_at(t_s: float) -> float:
        if n_on <= 0:
            return 0.5
        idx = max(0, min(n_on - 1, int(round(t_s / hop_s))))
        a = max(0, idx - win_half)
        b = min(n_on, idx + win_half)
        val = (prefix[b] - prefix[a]) / max(1, b - a)
        return max(0.0, min(1.0, (val - d_lo) / d_span))

    def energy_at(t_s: float) -> float:
        if not energy:
            return 0.5
        idx = max(0, min(len(energy) - 1, int(round(t_s / hop_s))))
        return float(energy[idx])

    offset_s = style.get('sync_offset_ms', 0) / 1000.
    pace_mode = "half" if style.get("pace") == "half" else "normal"
    schedule = build_dynamic_beat_schedule(
        analysis, duration_ms, offset_s=offset_s, cur_tick=1,
        max_rate=1.0, min_rate=0.5, pace=pace_mode, allow_rest=True, tail_ticks=6, fallback_step_ticks=20,
    )

    # Beat-anchored lyrical A-A'-B-C phrase targets (0.5x gentle verse breathing -> 1.0x chorus sway)
    events: list[tuple[int, tuple[int, ...], int]] = []
    arcs_used: list[float] = []
    prev_tick = 1
    step_idx = 0
    prev_rate = None
    for tick, rate in schedule:
        t_s = tick * 0.05 - offset_s
        if rate != prev_rate:
            step_idx = 0
            prev_rate = rate
        e = energy_at(t_s)
        d = density_at(t_s)
        g = gate(t_s)
        phrase = step_idx // 4
        slot = step_idx % 4
        mirror = (phrase % 2 == 1)

        eff_g = 0.0 if (rate <= 0.0 or g < 0.08) else max(0.84, 0.84 + 0.16 * g)
        active_amp = max(0.62, amp * eff_g)
        if t_s >= dur_s - 2.5 or eff_g <= 0.0:
            target4 = stand
        elif t_s < 3.0 and e < 0.45:
            p = bank["left_arm"] if slot % 2 == 0 else bank["right_arm"]
            target4 = _blend(stand, p, max(0.62, 0.84 * active_amp))
        elif rate >= 0.99 and (e >= 0.55 or d >= 0.62):
            if slot == 0:
                p = bank["stagger_r"] if mirror else bank["stagger_l"]
                target4 = _blend(stand, p, active_amp)
            elif slot == 1:
                p = bank["stagger_l"] if mirror else bank["stagger_r"]
                target4 = _blend(stand, p, active_amp)
            elif slot == 2:
                target4 = _blend(stand, bank["full_pose"], active_amp)
            else:
                target4 = _blend(stand, bank["low_slam"], max(0.62, 0.90 * active_amp))
        else:
            scale = 0.88 if rate <= 0.51 else 0.95
            if slot == 0:
                p = bank["right_arm"] if mirror else bank["left_arm"]
                target4 = _blend(stand, p, max(0.62, scale * active_amp))
            elif slot == 1:
                p = bank["left_arm"] if mirror else bank["right_arm"]
                target4 = _blend(stand, p, max(0.62, scale * active_amp))
            elif slot == 2:
                p = bank["stagger_l"] if mirror else bank["stagger_r"]
                target4 = _blend(stand, p, min(1.0, max(0.62, (scale + 0.04) * active_amp)))
            else:
                target4 = _blend(stand, bank["head_up"], max(0.62, scale * active_amp))

        target_full = _clamp_full(target4, stand_full, limits_4)
        mv_cap = 15 if rate >= 0.99 else 18
        if 1 < tick < total_ticks - 2 and (not events or tick > events[-1][0]):
            events.append((tick, target_full, mv_cap))
            arcs_used.append((tick - prev_tick) * 0.05)
            prev_tick = tick
        step_idx += 1

    lyrical_max_vels = tuple(min(180.0, max(1.0, v)) for v in max_vels)
    steps: list[tuple[tuple[int, ...], int, int]] = [(stand_full, 1, 0)]
    cursor = 1
    for tick, target_full, move_ticks in events:
        gap = tick - cursor
        if gap <= 0:
            continue
        append_arrival_move(steps, target_full, gap, move_ticks=min(gap, move_ticks), max_velocities=lyrical_max_vels)
        cursor = tick

    rem = total_ticks - cursor
    if rem > 0:
        append_hold_move(steps, stand_full, rem, move_ticks=min(rem, 24))

    final_steps = steps[:MAX_FRAMES]
    raw_bytes = b"".join(
        _serialize_frame(joints, speed, dl, audio_code if i == 0 else NO_AUDIO_CODE)
        for i, (joints, speed, dl) in enumerate(final_steps)
    )

    definition = next((a for a in algorithms() if a["id"] == style["algorithm"]), {"name": "抒情摇摆", "version": "1.0.0"})
    checked = _validate(final_steps, cat, total_ticks)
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
        bpm=round(bpm, 2),
        beat_confidence=analysis.get("confidence", 0.0),
        tempo_prominence=analysis.get("tempo_prominence", 0.0),
        percussiveness=analysis.get("percussiveness", 0.0),
        arc_s=round(arc_s, 2),
        arc_range_s=[round(min(arcs_used), 2), round(max(arcs_used), 2)] if arcs_used else [round(arc_s, 2), round(arc_s, 2)],
        **arrival_diagnostics(final_steps, [e[0] for e in events]),
        frames=len(final_steps),
        bytes=len(raw_bytes),
    )
    return raw_bytes, checked
