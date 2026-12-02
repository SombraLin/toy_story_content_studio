"""Graceful lyrical sway choreography for acapella, classical, piano, and slow emotional music."""
from __future__ import annotations

import hashlib
from pathlib import Path

from .arranged_motion import _role_rig
from .beat_dance import MAX_FRAMES, analyze_beats, append_hold_move, make_energy_gate
from .human_choreo_motion import _role_choreo_bank
from .motion_library import algorithms
from .woody_speech_motion import NO_AUDIO_CODE, TICK_MS, _serialize_frame, _validate

ENGINE = "lyrical_sway_v1"


def _blend(a: tuple[float, ...], b: tuple[float, ...], t: float) -> tuple[float, ...]:
    t = max(0.0, min(1.0, t))
    return tuple(x + (y - x) * t for x, y in zip(a, b))


def _clamp_full(pose4: tuple[float, ...], stand_full: tuple[int, ...], limits_4: list[tuple[int, int]]) -> tuple[int, ...]:
    out = list(stand_full)
    for i in range(min(4, len(pose4))):
        lo, hi = limits_4[i]
        out[i] = max(lo, min(hi, int(round(pose4[i]))))
    return tuple(out)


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
    total_ticks = max(20, duration_ms // TICK_MS)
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

    # Dynamic tempo range: sparse opening/ending (~2.4s) -> dense climax (~0.90s)
    slow_arc_s = min(3.2, max(2.2, arc_s * 1.20))
    fast_arc_s = max(0.85, min(1.15, arc_s * 0.48))

    # Build slow-to-fast adaptive A-A'-B-C phrase targets
    events: list[tuple[int, tuple[int, ...], int]] = []
    arcs_used: list[float] = []
    t = 0.0
    step_idx = 0
    prev_density = density_at(0.0)
    prev_pose = stand_full
    while t < dur_s - 0.8:
        raw_d = density_at(t + 0.5)
        eff_d = 0.65 * raw_d + 0.35 * prev_density
        prev_density = eff_d
        step_arc_s = slow_arc_s - eff_d * (slow_arc_s - fast_arc_s)
        next_t = min(dur_s - 0.3, t + step_arc_s)
        tick = max(1, min(total_ticks - 2, int(round(next_t * 1000.0 / TICK_MS))))
        e = energy_at((t + next_t) * 0.5)
        g = gate((t + next_t) * 0.5)
        phrase = step_idx // 4
        slot = step_idx % 4  # A, A', B, C
        mirror = (phrase % 2 == 1)

        eff_g = 0.0 if g < 0.08 else (0.82 + 0.18 * g)
        if next_t >= dur_s - 3.5 or eff_g <= 0.0:
            target4 = stand
        elif t < 3.0 and e < 0.45:
            # Graceful opening arm sweep instead of tiny invisible movement
            p = bank["left_arm"] if slot % 2 == 0 else bank["right_arm"]
            target4 = _blend(stand, p, 0.82 * amp * eff_g)
        elif e >= 0.60 or eff_d >= 0.68:
            # Vocal/melodic swell or dense climax: full-range wide open -> mirror -> full double-arm lift -> sweeping contrast
            if slot == 0:
                p = bank["stagger_r"] if mirror else bank["stagger_l"]
                target4 = _blend(stand, p, 1.00 * amp * eff_g)
            elif slot == 1:
                p = bank["stagger_l"] if mirror else bank["stagger_r"]
                target4 = _blend(stand, p, 1.00 * amp * eff_g)
            elif slot == 2:
                target4 = _blend(stand, bank["full_pose"], 1.00 * amp * eff_g)
            else:
                target4 = _blend(stand, bank["low_slam"], 0.88 * amp * eff_g)
        else:
            # Lyrical verse: bold single-arm sweeps + mirror + staggered wide open + head-up listening pose
            if slot == 0:
                p = bank["right_arm"] if mirror else bank["left_arm"]
                target4 = _blend(stand, p, 0.92 * amp * eff_g)
            elif slot == 1:
                p = bank["left_arm"] if mirror else bank["right_arm"]
                target4 = _blend(stand, p, 0.92 * amp * eff_g)
            elif slot == 2:
                p = bank["stagger_l"] if mirror else bank["stagger_r"]
                target4 = _blend(stand, p, 0.98 * amp * eff_g)
            else:
                target4 = _blend(stand, bank["head_up"], 0.95 * amp * eff_g)

        target_full = _clamp_full(target4, stand_full, limits_4)
        # Adaptive glide ratio: slow sections breathe longer, dense climax flows faster while honoring servo limits
        move_ratio = 0.68 + 0.17 * eff_d
        min_safe = max(6, max(int(abs(target_full[j] - prev_pose[j]) / max(1.0, (max_vels[j] - 25.0) * 0.05)) + 1 for j in range(4)))
        move_ticks = max(min_safe, min(42, int(round((next_t - t) * 1000.0 / TICK_MS * move_ratio))))
        if not events or tick > events[-1][0]:
            events.append((tick, target_full, move_ticks))
            arcs_used.append(next_t - t)
            prev_pose = target_full
        t = next_t
        step_idx += 1

    steps: list[tuple[tuple[int, ...], int, int]] = [(stand_full, 1, 0)]
    cursor = 1
    for tick, target_full, move_ticks in events:
        gap = tick - cursor
        if gap <= 0:
            continue
        append_hold_move(steps, target_full, gap, move_ticks=min(gap, move_ticks))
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
        frames=len(final_steps),
        bytes=len(raw_bytes),
    )
    return raw_bytes, checked
