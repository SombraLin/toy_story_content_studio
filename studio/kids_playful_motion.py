"""Cheerful, bouncy kids & cartoon choreography: friendly waves, cute nods, symmetric sways, rounded speed."""
from __future__ import annotations

import hashlib
from pathlib import Path

from .arranged_motion import _role_rig
from .beat_dance import MAX_FRAMES, analyze_beats, append_hold_move, make_energy_gate
from .human_choreo_motion import _role_choreo_bank
from .motion_library import algorithms
from .motion_timing import append_arrival_move, arrival_diagnostics, build_dynamic_beat_schedule
from .music_sections import phrase_at, include_section_entrances
from .music_analyzer import segment_phrases
from .woody_speech_motion import NO_AUDIO_CODE, TICK_MS, _serialize_frame, _validate

ENGINE = "kids_playful_v2"


from .motion_v5 import generated


@generated
def generate_kids_playful_motion(
    path: str | Path,
    duration_ms: int,
    style: dict,
    *,
    start_ms: int = 0,
    audio_code: int = NO_AUDIO_CODE,
    role: str = "woody",
    _analysis: dict | None = None,
) -> tuple[bytes, dict]:
    norm_role = (role or "woody").strip().lower()
    total_ticks = max(1, duration_ms // TICK_MS)
    duration_ms = total_ticks * TICK_MS
    path = Path(path)

    analysis = _analysis if _analysis is not None else analyze_beats(path, duration_ms, start_ms=start_ms, include_features=True)
    rig = _role_rig(norm_role)
    cat = rig["cat"]
    stand = tuple(float(v) for v in rig["stand"])
    stand_full = rig["stand_full"]
    limits_4 = rig["limits"][:4]
    max_vels = rig["max_vels"]
    bank = _role_choreo_bank(norm_role, rig)

    amp_map = {"gentle": 0.78, "natural": 0.92, "intense": 1.00}
    amp = min(1.0, amp_map.get(style.get("intensity", "natural"), 0.92) * float(style.get("amplitude", 1.0)))

    def scale_pose(pose4: tuple[float, ...], local_amp: float = 1.0) -> tuple[int, ...]:
        eff = max(0.60, amp * local_amp)
        return tuple(
            max(limits_4[j][0], min(limits_4[j][1], int(round(stand[j] + eff * (pose4[j] - stand[j])))))
            for j in range(4)
        )

    stand_4 = tuple(int(round(v)) for v in stand)
    steady_ticks = min(8, max(4, total_ticks // 20))
    steps: list[tuple[tuple[int, ...], int, int]] = [(stand_4, steady_ticks, 0)]
    cur_tick = steady_ticks
    cur_pose = stand_4

    bpm = float(analysis.get("bpm") or 0.0)
    offset_s = style.get("sync_offset_ms", 0) / 1000.0
    pace_mode = "half" if (style.get("pace") == "half" or bpm > 135.0) else "normal"
    schedule = build_dynamic_beat_schedule(
        analysis, duration_ms, offset_s=offset_s, cur_tick=cur_tick,
        max_rate=2.0, min_rate=0.5, pace=pace_mode, allow_rest=True, tail_ticks=12, fallback_step_ticks=12,
    )
    beat_ticks = [tk for tk, _ in schedule]
    rate_by_tick = {tk: r for tk, r in schedule}

    phrases = segment_phrases(analysis, duration_ms, beats_per_phrase=8)
    beat_ticks = include_section_entrances(beat_ticks, phrases, offset_s, cur_tick, total_ticks)

    def section_at(t_s: float) -> str:
        return phrase_at(phrases, t_s)["section"]

    gate = make_energy_gate(analysis)

    # Playful symmetric nursery patterns: friendly alternating waves + cute nods -> cheerful chorus open
    verse_pat = ("left_arm", "head_down", "right_arm", "head_down")
    chorus_pat = ("stagger_l", "full_pose", "stagger_r", "full_pose")

    pattern_origin = 0
    last_change = None
    for idx, target_tick in enumerate(beat_ticks):
        if target_tick <= cur_tick:
            continue
        t_s = target_tick * 0.05 - offset_s
        rate = rate_by_tick.get(target_tick, 1.0)
        eg = gate(t_s)
        if rate <= 0.0 or eg <= 0.0:
            if cur_pose != stand_4:
                cur_pose = append_arrival_move(steps, stand_4, target_tick - cur_tick, move_ticks=min(12, target_tick - cur_tick), max_velocities=max_vels)
                cur_tick = target_tick
            continue

        phrase = phrase_at(phrases, t_s)
        if phrase.get("boundary_origin") == "spectral_change" and phrase["index"] != last_change:
            pattern_origin, last_change = idx, phrase["index"]
        beat_index = idx - pattern_origin
        sec = section_at(t_s)
        if rate >= 1.99 or sec == "chorus":
            key = chorus_pat[beat_index % 4]
            local_amp = 0.94 if key == "full_pose" else 0.84
        else:
            key = verse_pat[beat_index % 4]
            local_amp = (0.65 if key == "head_down" else 0.84) * (0.86 if rate <= 0.51 else 1.0)

        raw_target = scale_pose(bank[key], local_amp=local_amp * (0.88 + 0.12 * eg))
        gap = target_tick - cur_tick
        mv_cap = 10 if rate >= 1.99 else (14 if rate <= 0.51 else 12)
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

    definition = next((a for a in algorithms() if a["id"] == style["algorithm"]), {"name": "儿歌童趣", "version": "1.0.0"})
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
        bpm=round(bpm, 2),
        beat_confidence=analysis.get("confidence", 0.0),
        tempo_prominence=analysis.get("tempo_prominence", 0.0),
        percussiveness=analysis.get("percussiveness", 0.0),
        beat_count=len(beat_ticks),
        **arrival_diagnostics(full_steps, beat_ticks),
        frames=len(full_steps),
        bytes=len(raw_bytes),
    )
    return raw_bytes, checked
