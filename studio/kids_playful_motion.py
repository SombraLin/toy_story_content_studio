"""Cheerful, bouncy kids & cartoon choreography: friendly waves, cute nods, symmetric sways, rounded speed."""
from __future__ import annotations

import hashlib
from pathlib import Path

from .arranged_motion import _role_rig
from .beat_dance import MAX_FRAMES, analyze_beats, append_hold_move, make_energy_gate
from .human_choreo_motion import _role_choreo_bank
from .motion_library import algorithms
from .music_analyzer import segment_phrases
from .woody_speech_motion import NO_AUDIO_CODE, TICK_MS, _serialize_frame, _validate

ENGINE = "kids_playful_v1"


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
    total_ticks = max(20, duration_ms // TICK_MS)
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

    amp_map = {"gentle": 0.70, "natural": 0.86, "intense": 0.94}
    amp = min(1.0, amp_map.get(style.get("intensity", "natural"), 0.86) * float(style.get("amplitude", 1.0)))

    def scale_pose(pose4: tuple[float, ...], local_amp: float = 1.0) -> tuple[int, ...]:
        eff = amp * local_amp
        return tuple(
            max(limits_4[j][0], min(limits_4[j][1], int(round(stand[j] + eff * (pose4[j] - stand[j])))))
            for j in range(4)
        )

    stand_4 = tuple(int(round(v)) for v in stand)
    steady_ticks = min(8, max(4, total_ticks // 20))
    steps: list[tuple[tuple[int, ...], int, int]] = [(stand_4, steady_ticks, 0)]
    cur_tick = steady_ticks
    cur_pose = stand_4

    beats = analysis.get("beats") or []
    bpm = float(analysis.get("bpm") or 0.0)
    offset_s = style.get("sync_offset_ms", 0) / 1000.0
    pace = 2 if (style.get("pace") == "half" or bpm > 135.0) else 1

    beat_ticks: list[int] = []
    if analysis.get("reliable") and len(beats) >= 2:
        for i in range(0, len(beats), pace):
            tk = int(round((beats[i] + offset_s) / 0.05))
            if tk >= cur_tick + 5 and tk <= total_ticks - 12:
                if not beat_ticks or tk - beat_ticks[-1] >= 5:
                    beat_ticks.append(tk)
    else:
        step_t = 12 * pace
        tk = cur_tick + step_t
        while tk <= total_ticks - 12:
            beat_ticks.append(tk)
            tk += step_t

    phrases = segment_phrases(analysis, duration_ms, beats_per_phrase=8)

    def section_at(t_s: float) -> str:
        for p in phrases:
            if p["start_s"] <= t_s <= p["end_s"]:
                return p["section"]
        return "verse"

    gate = make_energy_gate(analysis)

    # Playful symmetric nursery patterns: friendly alternating waves + cute nods -> cheerful chorus open
    verse_pat = ("left_arm", "head_down", "right_arm", "head_down")
    chorus_pat = ("stagger_l", "full_pose", "stagger_r", "full_pose")

    for idx, target_tick in enumerate(beat_ticks):
        if target_tick <= cur_tick:
            continue
        t_s = target_tick * 0.05
        eg = gate(t_s)
        if eg <= 0.0:
            if cur_pose != stand_4:
                append_hold_move(steps, stand_4, target_tick - cur_tick, move_ticks=min(12, target_tick - cur_tick))
                cur_tick = target_tick
                cur_pose = stand_4
            continue

        sec = section_at(t_s)
        if sec == "chorus":
            key = chorus_pat[idx % 4]
            local_amp = 0.92 if key == "full_pose" else 0.82
        else:
            key = verse_pat[idx % 4]
            local_amp = 0.65 if key == "head_down" else 0.84

        raw_target = scale_pose(bank[key], local_amp=local_amp * (0.88 + 0.12 * eg))
        gap = target_tick - cur_tick
        min_safe = max(
            5,
            max(int(abs(raw_target[j] - cur_pose[j]) / max(1.0, (max_vels[j] - 25.0) * 0.05)) + 1 for j in range(4)),
        )
        # Rounded, bouncy glide (~78% of beat gap)
        desired_move = max(min_safe, int(round(gap * 0.78)))
        if desired_move > gap:
            dt = gap * 0.05
            safe_scale = 1.0
            for j in range(4):
                diff = abs(raw_target[j] - cur_pose[j])
                max_diff = max(1.0, (max_vels[j] - 25.0) * dt)
                if diff > max_diff:
                    safe_scale = min(safe_scale, max_diff / diff)
            target = tuple(
                max(limits_4[j][0], min(limits_4[j][1], int(round(cur_pose[j] + safe_scale * (raw_target[j] - cur_pose[j])))))
                for j in range(4)
            )
            move_ticks = gap
        else:
            target = raw_target
            move_ticks = desired_move

        append_hold_move(steps, target, gap, move_ticks=move_ticks)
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
        frames=len(full_steps),
        bytes=len(raw_bytes),
    )
    return raw_bytes, checked
