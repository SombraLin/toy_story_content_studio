"""Human-authored-style beat choreography: direct keyframes, isolated limbs, steady start, and pose holds."""
from __future__ import annotations

import hashlib
import math
from pathlib import Path

from .arranged_motion import _role_rig
from .beat_dance import MAX_FRAMES, analyze_beats, append_hold_move, make_energy_gate
from .motion_library import algorithms
from .motion_timing import append_arrival_move, arrival_diagnostics, build_dynamic_beat_schedule
from .music_sections import phrase_at, include_section_entrances
from .woody_speech_motion import NO_AUDIO_CODE, TICK_MS, _serialize_frame, _validate

ENGINE = "human_choreo_v2"


def _role_choreo_bank(role: str, rig: dict) -> dict:
    """Return full-range isolated-limb & extreme pose bank for a given doll."""
    r = (role or "buzz").strip().lower()
    stand = rig["stand"]
    if r == "jessie":
        # [L_arm(20->100), waist(10..60..105), R_arm(20->100), head(5..60)]
        return {
            "head_down": (20., 60., 20., 5.),
            "head_up": (20., 60., 20., 60.),
            "left_arm": (100., 22., 20., 60.),
            "right_arm": (20., 98., 100., 60.),
            "stagger_l": (100., 22., 100., 60.),
            "stagger_r": (20., 22., 100., 20.),
            "full_pose": (100., 60., 100., 60.),
            "low_slam": (20., 60., 20., 8.),
        }
    if r == "woody":
        # [L_arm(70->5), R_arm(70->5), head(5..40..70), waist(10..80..155)]
        return {
            "head_down": (70., 70., 8., 80.),
            "head_up": (70., 70., 66., 80.),
            "left_arm": (6., 70., 56., 32.),
            "right_arm": (70., 6., 56., 128.),
            "stagger_l": (6., 70., 40., 32.),
            "stagger_r": (6., 6., 64., 128.),
            "full_pose": (6., 6., 68., 80.),
            "low_slam": (70., 70., 10., 80.),
        }
    if r == "buzz":
        # [L_arm(173->10), R_arm(173->10), head(10..60..80), waist(10..90..173)]
        return {
            "head_down": (173., 173., 16., 90.),
            "head_up": (173., 173., 78., 90.),
            "left_arm": (18., 173., 74., 32.),
            "right_arm": (173., 18., 74., 148.),
            "stagger_l": (18., 173., 60., 32.),
            "stagger_r": (18., 18., 78., 148.),
            "full_pose": (16., 16., 80., 90.),
            "low_slam": (173., 173., 18., 90.),
        }
    if r == "eve":
        # [L_arm(170->15), R_arm(170->15), pitch(40..50..135), yaw(15..95..155)]
        return {
            "head_down": (170., 170., 40., 95.),
            "head_up": (170., 170., 130., 95.),
            "left_arm": (20., 170., 105., 35.),
            "right_arm": (170., 20., 105., 150.),
            "stagger_l": (20., 170., 80., 35.),
            "stagger_r": (20., 20., 125., 150.),
            "full_pose": (15., 15., 135., 95.),
            "low_slam": (170., 170., 40., 95.),
        }
    if r == "walle":
        # [L_arm(155->15), R_arm(155->15), pitch(15..70..135), yaw(15..90..145)]
        return {
            "head_down": (155., 155., 18., 90.),
            "head_up": (155., 155., 130., 90.),
            "left_arm": (20., 155., 105., 35.),
            "right_arm": (155., 20., 105., 145.),
            "stagger_l": (20., 155., 55., 35.),
            "stagger_r": (20., 20., 120., 145.),
            "full_pose": (15., 15., 135., 90.),
            "low_slam": (155., 155., 20., 90.),
        }
    if r == "lotso":
        # [brow(10..70), eye(180=open,120=blink), R_arm(180->35), L_arm(180->30)]
        return {
            "head_down": (10., 125., 180., 180.),
            "head_up": (68., 180., 180., 180.),
            "left_arm": (55., 180., 180., 30.),
            "right_arm": (55., 180., 35., 180.),
            "stagger_l": (10., 180., 35., 30.),
            "stagger_r": (65., 130., 180., 30.),
            "full_pose": (70., 180., 35., 30.),
            "low_slam": (10., 180., 172., 172.),
        }
    m0_up, m0_dn = rig["motifs"][0]
    m1_up, m1_dn = rig["motifs"][1]
    m2_up, m2_dn = rig["motifs"][2]
    return {
        "head_down": rig["hits"][0],
        "head_up": rig["base"],
        "left_arm": m1_up,
        "right_arm": m2_up,
        "stagger_l": m1_dn,
        "stagger_r": m2_dn,
        "full_pose": rig["ready"],
        "low_slam": m0_dn,
    }


from .motion_v5 import generated


@generated
def generate_human_choreo_motion(
    path: str | Path,
    duration_ms: int,
    style: dict,
    *,
    start_ms: int = 0,
    audio_code: int = NO_AUDIO_CODE,
    role: str = "buzz",
    _analysis: dict | None = None,
) -> tuple[bytes, dict]:
    """Generate clean direct-keyframe choreography inspired by human-authored Action11.sh."""
    if not 500 <= duration_ms <= 1800000 or not Path(path).is_file():
        raise ValueError("大师编舞需要0.5秒～30分钟的有效音频")
    if start_ms:
        raise ValueError("大师编舞须对完整音轨生成")

    norm_role = (role or "buzz").strip().lower()
    total_ticks = duration_ms // TICK_MS
    duration_ms = total_ticks * TICK_MS
    dur_s = duration_ms / 1000.0
    path = Path(path)

    analysis = _analysis if _analysis is not None else analyze_beats(path, duration_ms, include_features=True)
    rig = _role_rig(norm_role)
    cat = rig["cat"]
    stand = rig["stand"]
    stand_full = rig["stand_full"]
    limits_4 = rig["limits"][:4]
    max_vels = rig["max_vels"]
    bank = _role_choreo_bank(norm_role, rig)

    amp_map = {"gentle": 0.65, "natural": 0.92, "intense": 1.0}
    amp = min(1.0, amp_map[style["intensity"]] * style["amplitude"])

    def scale_pose(raw_q: tuple[float, ...], local_amp: float = 1.0) -> tuple[int, ...]:
        s = max(0.58, amp * local_amp)
        return tuple(
            max(limits_4[j][0], min(limits_4[j][1], round(stand[j] + s * (raw_q[j] - stand[j]))))
            for j in range(4)
        )

    stand_4 = tuple(round(v) for v in stand)

    # 1. Steady opening hold (~0.60s) like human Action11.sh (#01: 700ms stand)
    steady_ticks = min(12, max(6, total_ticks // 8))
    steps: list[tuple[tuple[int, ...], int, int]] = [(stand_4, steady_ticks, 0)]
    cur_tick = steady_ticks
    cur_pose = stand_4

    # 2. Build section-aware, A-A-B-C phrase-structured beat schedule (zero micro-step slicing!)
    from .music_analyzer import segment_phrases
    phrases = segment_phrases(analysis, duration_ms, beats_per_phrase=8)

    def section_at(t_s: float) -> tuple[str, int]:
        p = phrase_at(phrases, t_s)
        return p["section"], p["index"]

    offset_s = style.get("sync_offset_ms", 0) / 1000.0
    pace_mode = "half" if style.get("pace") == "half" else "normal"
    schedule = build_dynamic_beat_schedule(
        analysis, duration_ms, offset_s=offset_s, cur_tick=cur_tick,
        max_rate=2.0, min_rate=0.5, pace=pace_mode, allow_rest=True, tail_ticks=14, fallback_step_ticks=12,
    )
    beat_ticks = [tk for tk, _ in schedule]
    rate_by_tick = {tk: r for tk, r in schedule}

    beat_ticks = include_section_entrances(beat_ticks, phrases, offset_s, cur_tick, total_ticks)

    verse_a = [("left_arm", 0), ("low_slam", 0), ("right_arm", 0), ("low_slam", 0), ("head_up", 0), ("head_down", 0), ("left_arm", 0), ("head_up", 2)]
    verse_b = [("right_arm", 0), ("low_slam", 0), ("left_arm", 0), ("low_slam", 0), ("head_up", 0), ("head_down", 0), ("stagger_l", 0), ("low_slam", 2)]
    chorus_a = [("stagger_l", 0), ("stagger_r", 0), ("full_pose", 4), ("low_slam", 0), ("left_arm", 0), ("right_arm", 0), ("full_pose", 4), ("low_slam", 2)]
    chorus_b = [("full_pose", 2), ("low_slam", 0), ("stagger_r", 0), ("stagger_l", 0), ("right_arm", 0), ("left_arm", 0), ("full_pose", 4), ("low_slam", 2)]
    calm_seq = [("head_up", 0), ("head_down", 0), ("left_arm", 0), ("head_down", 0), ("head_up", 0), ("head_down", 0), ("right_arm", 0), ("head_up", 2)]

    energy_gate = make_energy_gate(analysis)
    prev_section = None
    hold_after_previous = 0

    pattern_origin = 0
    last_change = None
    for idx, target_tick in enumerate(beat_ticks):
        if target_tick <= cur_tick:
            continue
        t_s = target_tick * 0.05 - offset_s
        rate = rate_by_tick.get(target_tick, 1.0)
        eg = energy_gate(t_s)
        if rate <= 0.0 or eg <= 0.0:
            if cur_pose != stand_4:
                gap = target_tick - cur_tick
                cur_pose = append_arrival_move(steps, stand_4, gap, move_ticks=min(gap, 12), max_velocities=max_vels)
                cur_tick = target_tick
            continue
        phrase = phrase_at(phrases, t_s)
        if phrase.get("boundary_origin") == "spectral_change" and phrase["index"] != last_change:
            pattern_origin, last_change = idx, phrase["index"]
        beat_index = idx - pattern_origin
        sec, p_idx = section_at(t_s)
        slot = beat_index % 8
        if prev_section is not None and sec != prev_section:
            # Smooth section-boundary bridge pose before switching energy tier
            key, want_dl = ("head_up", 0)
        elif rate <= 0.51 or sec in ("intro", "outro"):
            key, want_dl = calm_seq[slot]
        elif rate >= 1.99 or sec == "chorus":
            key, want_dl = (chorus_a if p_idx % 2 == 0 else chorus_b)[slot]
        else:
            key, want_dl = (verse_a if p_idx % 2 == 0 else verse_b)[slot]
        prev_section = sec
        sec_gain = 0.88 if (rate <= 0.51 or sec in ("intro", "outro")) else (1.0 if (rate >= 1.99 or sec == "chorus") else 0.96)
        # On the final beat before outro, give a prominent hero pose hold if long enough
        if idx == len(beat_ticks) - 1 and total_ticks - target_tick >= 16:
            key, want_dl = "full_pose", 6
            sec_gain = 1.0

        target = scale_pose(bank[key], local_amp=eg * sec_gain)
        gap = target_tick - cur_tick
        mv_cap = 9 if rate >= 1.99 else (13 if rate <= 0.51 else 11)
        desired_move = min(gap, mv_cap)
        target = append_arrival_move(steps, target, gap, move_ticks=desired_move, max_velocities=max_vels)

        cur_tick = target_tick
        cur_pose = target
        hold_after_previous = want_dl

    # 3. Smooth outro return to stand_joints
    rem = total_ticks - cur_tick
    min_s = max(4, max(math.ceil(abs(stand_4[j] - cur_pose[j]) / ((max_vels[j] - 20.0) * 0.05)) for j in range(4)))
    if rem < min_s and steps:
        rem = max(1, rem)
    append_hold_move(steps, stand_4, max(1, rem), move_ticks=max(min_s, 12))

    # Reconcile exact tick sum
    sum_t = sum(sp + dl * 2 for _, sp, dl in steps)
    if sum_t != total_ticks:
        diff = total_ticks - sum_t
        if diff > 0:
            while diff > 0:
                c = min(199, diff)
                steps.append((stand_4, c, 0))
                diff -= c
        else:
            need = -diff
            while need > 0 and steps:
                lp, ls, ld = steps.pop()
                st = ls + ld * 2
                if st <= need:
                    need -= st
                else:
                    rem_t = st - need
                    steps.append((lp, rem_t, 0))
                    need = 0
            if not steps or steps[-1][0] != stand_4:
                steps.append((stand_4, 1, 0))

    full_steps = [(p + stand_full[4:], sp, dl) for p, sp, dl in steps]
    checked = _validate(full_steps, cat, total_ticks)
    raw = b"".join(_serialize_frame(q, sp, dl, audio_code if i == 0 else NO_AUDIO_CODE) for i, (q, sp, dl) in enumerate(full_steps))

    definition = next((a for a in algorithms() if a["id"] == style["algorithm"]), {"id": style["algorithm"], "name": style["algorithm"], "version": "1.0.0"})
    checked.update(
        engine=ENGINE,
        source_action=f"{ENGINE}:{style['algorithm']}@{definition['version']}",
        doll_id=f"MINI-{norm_role.upper()}",
        continuous=False,
        motion_type="music",
        intensity=style["intensity"],
        algorithm=style["algorithm"],
        algorithm_name=definition["name"],
        algorithm_version=definition["version"],
        settings=style,
        audio_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        analysis_scope="whole_track",
        bpm=round(analysis["bpm"], 2),
        beat_confidence=analysis["confidence"],
        **arrival_diagnostics(full_steps, beat_ticks),
        frames=len(full_steps),
        bytes=len(raw),
        encoding=style.get("encoding", "keyframes"),
    )
    return raw, checked
