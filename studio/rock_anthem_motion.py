"""Authentic Rock choreography: driving headbangs, air-guitar strumming, verse/chorus contrast, and fist-pump climax."""
from __future__ import annotations

import hashlib
from pathlib import Path

from .arranged_motion import _role_rig
from .beat_dance import MAX_FRAMES, analyze_beats, append_hold_move, make_energy_gate
from .human_choreo_motion import _role_choreo_bank
from .motion_library import algorithms
from .music_analyzer import segment_phrases
from .woody_speech_motion import NO_AUDIO_CODE, TICK_MS, _serialize_frame, _validate

ENGINE = "rock_anthem_v1"


def _blend(a: tuple[float, ...], b: tuple[float, ...], t: float) -> tuple[float, ...]:
    t = max(0.0, min(1.0, t))
    return tuple(x + (y - x) * t for x, y in zip(a, b))


def generate_rock_anthem_motion(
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
    max_vels = rig["max_vels"]
    bank = _role_choreo_bank(norm_role, rig)

    amp_map = {"gentle": 0.76, "natural": 0.94, "intense": 1.00}
    amp = min(1.0, amp_map.get(style.get("intensity", "intense"), 1.00) * float(style.get("amplitude", 1.0)))

    def scale_pose(pose4: tuple[float, ...], local_amp: float = 1.0) -> tuple[int, ...]:
        eff = amp * local_amp
        return tuple(
            max(limits_4[j][0], min(limits_4[j][1], int(round(stand[j] + eff * (pose4[j] - stand[j])))))
            for j in range(4)
        )

    # Rock-specific pose vocabulary built from each doll's verified 4-axis pose bank
    rock_bank = {
        "headbang_dn": bank["head_down"],
        "headbang_up": bank["head_up"],
        "strum_l_hi": bank["left_arm"],
        "strum_l_lo": _blend(bank["left_arm"], bank["head_down"], 0.45),
        "strum_r_hi": bank["right_arm"],
        "strum_r_lo": _blend(bank["right_arm"], bank["head_down"], 0.45),
        "fist_l": bank["stagger_l"],
        "fist_r": bank["stagger_r"],
        "power_slam": bank["low_slam"],
        "chorus_explode": bank["full_pose"],
    }

    stand_4 = tuple(int(round(v)) for v in stand)
    steady_ticks = min(6, max(2, total_ticks // 24))
    steps: list[tuple[tuple[int, ...], int, int]] = [(stand_4, steady_ticks, 0)]
    cur_tick = steady_ticks
    cur_pose = stand_4

    beats = analysis.get("beats") or []
    bpm = float(analysis.get("bpm") or 0.0)
    offset_s = style.get("sync_offset_ms", 0) / 1000.0
    pace = 2 if style.get("pace") == "half" else 1
    # Fast punk/thrash (>165 BPM) locks to half-time headbang so servos stay crisp and bold
    if bpm > 165.0 and pace == 1:
        pace = 2

    beat_ticks: list[int] = []
    if analysis.get("reliable") and len(beats) >= 2:
        for i in range(0, len(beats), pace):
            tk = int(round((beats[i] + offset_s) / 0.05))
            if tk >= cur_tick + 4 and tk <= total_ticks - 12:
                if not beat_ticks or tk - beat_ticks[-1] >= 4:
                    beat_ticks.append(tk)
    else:
        step_t = 10 * pace  # ~120 BPM driving rock fallback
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

    energy = analysis.get("energy") or []
    hop_s = (analysis.get("analysis_hop_ms") or 20) / 1000.0

    def energy_at(t_s: float) -> float:
        if not energy:
            return 0.6
        idx = max(0, min(len(energy) - 1, int(round(t_s / hop_s))))
        return float(energy[idx])

    gate = make_energy_gate(analysis)

    # Rock phrase patterns (4-beat bars):
    # - intro/breakdown: heavy driving headbangs
    # - verse: air-guitar power-chord strumming alternating L/R every 4 beats
    # - chorus: full-energy power slam -> double-arm fist-pump explosion & stage rock
    intro_pat = ("headbang_dn", "headbang_up", "headbang_dn", "headbang_up")
    verse_l = ("strum_l_hi", "strum_l_lo", "strum_l_hi", "headbang_dn")
    verse_r = ("strum_r_hi", "strum_r_lo", "strum_r_hi", "headbang_dn")
    chorus_a = ("power_slam", "chorus_explode", "power_slam", "chorus_explode")
    chorus_b = ("fist_l", "power_slam", "fist_r", "chorus_explode")

    section_counts = {"intro": 0, "verse": 0, "chorus": 0, "outro": 0}
    last_active_idx = len(beat_ticks) - 1

    for idx, target_tick in enumerate(beat_ticks):
        if target_tick <= cur_tick:
            continue
        t_s = target_tick * 0.05
        eg = gate(t_s)
        if eg <= 0.0:
            if cur_pose != stand_4:
                append_hold_move(steps, stand_4, target_tick - cur_tick, move_ticks=min(10, target_tick - cur_tick))
                cur_tick = target_tick
                cur_pose = stand_4
            continue

        sec = section_at(t_s)
        e = energy_at(t_s)
        bar_idx = idx // 4
        beat_in_bar = idx % 4

        # Final beat before outro settles into a dramatic rock concert freeze pose
        if idx == last_active_idx and dur_s >= 4.0:
            key = "chorus_explode"
            local_amp = 1.0
            section_counts["outro"] += 1
        elif sec == "intro" and e < 0.55:
            key = intro_pat[beat_in_bar]
            local_amp = 0.78
            section_counts["intro"] += 1
        elif sec == "chorus" or e >= 0.65:
            pat = chorus_a if (bar_idx % 2 == 0) else chorus_b
            key = pat[beat_in_bar]
            local_amp = 1.00
            section_counts["chorus"] += 1
        else:
            pat = verse_l if (bar_idx % 2 == 0) else verse_r
            key = pat[beat_in_bar]
            local_amp = 0.88 + 0.12 * min(1.0, e)
            section_counts["verse"] += 1

        raw_target = scale_pose(rock_bank[key], local_amp=min(1.0, local_amp * (0.88 + 0.12 * eg)))
        gap = target_tick - cur_tick

        # Punchy rock attack: fast travel (55-68% of beat) + crisp beat hold, respecting servo limits
        min_safe = max(
            3,
            max(int(abs(raw_target[j] - cur_pose[j]) / max(1.0, (max_vels[j] - 20.0) * 0.05)) + 1 for j in range(4)),
        )
        desired_move = max(min_safe, int(round(gap * 0.62)))
        if desired_move > gap:
            # Never drop a rock downbeat: scale travel cleanly to fit available ticks
            dt = gap * 0.05
            safe_scale = 1.0
            for j in range(4):
                diff = abs(raw_target[j] - cur_pose[j])
                max_diff = max(1.0, (max_vels[j] - 20.0) * dt)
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
        append_hold_move(steps, stand_4, total_ticks - cur_tick, move_ticks=min(total_ticks - cur_tick, 12))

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

    definition = next((a for a in algorithms() if a["id"] == style["algorithm"]), {"name": "活力摇滚", "version": "1.0.0"})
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
        section_counts=section_counts,
        frames=len(full_steps),
        bytes=len(raw_bytes),
    )
    return raw_bytes, checked
