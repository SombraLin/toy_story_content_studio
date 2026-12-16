"""Steady beat-locked Hip-Hop groove choreography with clear musical section switches
(Right-arm beat -> Both-arms climax -> Left-arm beat -> Alternating L/R -> Final climax).
"""
from __future__ import annotations

import hashlib
from pathlib import Path

from .arranged_motion import _role_rig
from .beat_dance import MAX_FRAMES, analyze_beats, append_hold_move, make_energy_gate
from .human_choreo_motion import _role_choreo_bank
from .motion_library import algorithms
from .motion_timing import append_arrival_move, arrival_diagnostics, build_dynamic_beat_schedule
from .music_analyzer import segment_phrases
from .music_sections import phrase_at, include_section_entrances
from .woody_speech_motion import NO_AUDIO_CODE, TICK_MS, _serialize_frame, _validate

ENGINE = "hiphop_groove_v2"


from .motion_v5 import generated


@generated
def generate_hiphop_groove_motion(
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
    path = Path(path)

    analysis = _analysis if _analysis is not None else analyze_beats(path, duration_ms, start_ms=start_ms, include_features=True)
    rig = _role_rig(norm_role)
    cat = rig["cat"]
    stand = rig["stand"]
    stand_full = rig["stand_full"]
    limits_4 = rig["limits"][:4]
    max_vels = rig["max_vels"]
    bank = _role_choreo_bank(norm_role, rig)

    amp_map = {"gentle": 0.78, "natural": 0.94, "intense": 1.00}
    amp = min(1.0, amp_map.get(style.get("intensity", "intense"), 1.00) * float(style.get("amplitude", 1.0)))

    def scale_pose(pose4: tuple[float, ...], local_amp: float = 1.0) -> tuple[int, ...]:
        eff = max(0.62, amp * local_amp)
        return tuple(
            max(limits_4[j][0], min(limits_4[j][1], int(round(stand[j] + eff * (pose4[j] - stand[j])))))
            for j in range(4)
        )

    stand_4 = tuple(int(round(v)) for v in stand)
    steady_ticks = min(8, max(4, total_ticks // 16))
    steps: list[tuple[tuple[int, ...], int, int]] = [(stand_4, steady_ticks, 0)]
    cur_tick = steady_ticks
    cur_pose = stand_4

    offset_s = style.get("sync_offset_ms", 0) / 1000.0
    pace_mode = "half" if style.get("pace") == "half" else "normal"
    schedule = build_dynamic_beat_schedule(
        analysis, duration_ms, offset_s=offset_s, cur_tick=cur_tick,
        max_rate=2.0, min_rate=0.5, pace=pace_mode, allow_rest=True, tail_ticks=10, fallback_step_ticks=12,
    )
    beat_ticks = [tk for tk, _ in schedule]
    rate_by_tick = {tk: r for tk, r in schedule}

    phrases = segment_phrases(analysis, duration_ms)
    beat_ticks = include_section_entrances(beat_ticks, phrases, offset_s, cur_tick, total_ticks, tail_ticks=10)

    # Distinct section beat styles: each section holds one unmistakable visual silhouette
    # before switching cleanly at a bar boundary (e.g. Right-arm -> Both-arms climax -> Left-arm -> Alt -> Both-arms).
    section_patterns = {
        "right_beat": ("head_down", "right_arm"),
        "both_beat": ("low_slam", "full_pose"),
        "left_beat": ("head_down", "left_arm"),
        "alt_beat": ("left_arm", "low_slam", "right_arm", "low_slam"),
    }
    section_order = ("right_beat", "both_beat", "left_beat", "alt_beat", "both_beat")
    n_beats = len(beat_ticks)
    if n_beats >= 64:
        # Align each section to 8-beat bars (~4-5 distinct sections across a full song)
        seg_beats = max(16, ((n_beats // len(section_order)) // 8) * 8)
    elif n_beats >= 24:
        seg_beats = max(8, ((n_beats // 3) // 4) * 4)
    else:
        seg_beats = max(4, n_beats // 2 if n_beats >= 8 else max(1, n_beats))

    energy_gate = make_energy_gate(analysis)
    feats = analysis.get("timbre_features") or []
    hop_s = (analysis.get("analysis_hop_ms") or 20) / 1000.0
    vocal_win = max(10, int(round(0.75 / hop_s)))  # 1.5s centered window
    if feats and len(feats[0]) >= 6:
        v_raw = [(row[3] + row[4] + row[5]) / 3.0 for row in feats]
        v_prefix = [0.0]
        for v in v_raw:
            v_prefix.append(v_prefix[-1] + v)
        n_v = len(v_raw)
        v_sorted = sorted(v for v in v_raw if v > 0.05)
        v_ref = v_sorted[int(0.70 * (len(v_sorted) - 1))] if v_sorted else 1.0
        v_ref = max(1e-4, v_ref)
    else:
        v_prefix, n_v, v_ref = [0.0], 0, 1.0

    def vocal_gain_at(t_s: float) -> float:
        if n_v <= 0:
            return 1.0
        idx = max(0, min(n_v - 1, int(round(t_s / hop_s))))
        a = max(0, idx - vocal_win)
        b = min(n_v, idx + vocal_win)
        level = (v_prefix[b] - v_prefix[a]) / max(1, b - a)
        ratio = level / v_ref
        if ratio >= 0.80:
            return 1.00
        if ratio <= 0.45:
            return 0.72
        return 0.72 + 0.28 * ((ratio - 0.45) / 0.35)

    section_log: list[dict] = []
    previous_phrase_change = None
    section_origin = 0
    section_serial = 0
    prev_sec_name = None
    active_sec_name = section_order[0]
    vocal_gains_used: list[float] = []

    for idx, target_tick in enumerate(beat_ticks):
        if target_tick <= cur_tick:
            continue
        t_s = target_tick * 0.05 - offset_s
        rate = rate_by_tick.get(target_tick, 1.0)
        eg = energy_gate(t_s)
        if rate <= 0.0 or eg <= 0.0:
            if cur_pose != stand_4:
                cur_pose = append_arrival_move(steps, stand_4, target_tick - cur_tick,
                                               move_ticks=min(10, target_tick - cur_tick), max_velocities=max_vels)
                cur_tick = target_tick
            continue

        phrase = phrase_at(phrases, t_s)
        changed = phrase.get('boundary_origin') == 'spectral_change' and phrase['index'] != previous_phrase_change
        if changed or idx - section_origin >= seg_beats:
            section_serial += 1
            section_origin = idx
            active_sec_name = section_order[min(len(section_order) - 1, section_serial)]
        if changed:
            previous_phrase_change = phrase['index']
        if (changed and phrase['section'] == 'chorus') or rate >= 1.99:
            active_sec_name = 'both_beat'
        sec_name = active_sec_name
        if sec_name != prev_sec_name or changed:
            section_log.append({'section': sec_name, 'start_beat': idx, 'start_s': round(t_s, 2),
                                'origin': 'spectral_change' if changed else 'phrase_variation'})
            prev_sec_name = sec_name
        pat = section_patterns[sec_name]
        key = pat[(idx - section_origin) % len(pat)]
        vg = vocal_gain_at(t_s)
        vocal_gains_used.append(vg)
        eff_eg = (0.88 + 0.12 * eg) * vg * (0.85 if rate <= 0.51 else 1.0)
        raw_target = scale_pose(bank[key], local_amp=min(1.0, eff_eg))

        gap = target_tick - cur_tick
        # Crisp hip-hop snap: wait-before-move with capped travel ticks so every beat hits & freezes!
        mv_cap = 8 if rate >= 1.99 else (12 if rate <= 0.51 else 10)
        target = append_arrival_move(steps, raw_target, gap, move_ticks=min(gap, mv_cap), max_velocities=max_vels)

        cur_tick = target_tick
        cur_pose = target

    if cur_tick < total_ticks:
        append_hold_move(steps, stand_4, total_ticks - cur_tick, move_ticks=min(total_ticks - cur_tick, 14))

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

    definition = next((a for a in algorithms() if a["id"] == style["algorithm"]), {"name": "嘻哈律动", "version": "1.0.0"})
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
        bpm=round(float(analysis.get("bpm") or 0.0), 2),
        beat_confidence=analysis.get("confidence", 0.0),
        tempo_prominence=analysis.get("tempo_prominence", 0.0),
        percussiveness=analysis.get("percussiveness", 0.0),
        beat_count=len(beat_ticks),
        sections=section_log,
        vocal_gain_range=[round(min(vocal_gains_used), 2), round(max(vocal_gains_used), 2)] if vocal_gains_used else [1.0, 1.0],
        **arrival_diagnostics(full_steps, beat_ticks),
        frames=len(full_steps),
        bytes=len(raw_bytes),
    )
    return raw_bytes, checked
