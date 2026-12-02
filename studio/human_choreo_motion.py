"""Human-authored-style beat choreography: direct keyframes, isolated limbs, steady start, and pose holds."""
from __future__ import annotations

import hashlib
import math
from pathlib import Path

from .arranged_motion import _role_rig
from .beat_dance import MAX_FRAMES, analyze_beats, append_hold_move, make_energy_gate
from .motion_library import algorithms
from .woody_speech_motion import NO_AUDIO_CODE, TICK_MS, _serialize_frame, _validate

ENGINE = "human_choreo_v1"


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
        s = amp * local_amp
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
        for p in phrases:
            if p["start_s"] <= t_s <= p["end_s"] + 0.05:
                return p["section"], p["index"]
        return ("verse", 0)

    beats = analysis.get("beats") or []
    offset_s = style.get("sync_offset_ms", 0) / 1000.0
    pace = 2 if style.get("pace") == "half" else 1
    beat_ticks: list[int] = []
    if analysis.get("reliable") and len(beats) >= 2:
        for i in range(0, len(beats), pace):
            tk = int(round((beats[i] + offset_s) / 0.05))
            if tk >= cur_tick + 7 and tk <= total_ticks - 14:
                if not beat_ticks or tk - beat_ticks[-1] >= 7:
                    beat_ticks.append(tk)
    else:
        step_t = 12 * pace
        tk = cur_tick + step_t
        while tk <= total_ticks - 14:
            beat_ticks.append(tk)
            tk += step_t

    verse_a = [("left_arm", 0), ("low_slam", 0), ("right_arm", 0), ("low_slam", 0), ("head_up", 0), ("head_down", 0), ("left_arm", 0), ("head_up", 2)]
    verse_b = [("right_arm", 0), ("low_slam", 0), ("left_arm", 0), ("low_slam", 0), ("head_up", 0), ("head_down", 0), ("stagger_l", 0), ("low_slam", 2)]
    chorus_a = [("stagger_l", 0), ("stagger_r", 0), ("full_pose", 4), ("low_slam", 0), ("left_arm", 0), ("right_arm", 0), ("full_pose", 4), ("low_slam", 2)]
    chorus_b = [("full_pose", 2), ("low_slam", 0), ("stagger_r", 0), ("stagger_l", 0), ("right_arm", 0), ("left_arm", 0), ("full_pose", 4), ("low_slam", 2)]
    calm_seq = [("head_up", 0), ("head_down", 0), ("left_arm", 0), ("head_down", 0), ("head_up", 0), ("head_down", 0), ("right_arm", 0), ("head_up", 2)]

    energy_gate = make_energy_gate(analysis)
    prev_section = None

    for idx, target_tick in enumerate(beat_ticks):
        if target_tick <= cur_tick:
            continue
        t_s = target_tick * 0.05
        eg = energy_gate(t_s)
        if eg <= 0.0:
            if cur_pose != stand_4:
                gap = target_tick - cur_tick
                min_safe = max(
                    4,
                    max(math.ceil(abs(stand_4[j] - cur_pose[j]) / ((max_vels[j] - 20.0) * 0.05)) for j in range(4)),
                )
                if gap >= min_safe:
                    append_hold_move(steps, stand_4, gap, move_ticks=max(min_safe, 12))
                    cur_tick = target_tick
                    cur_pose = stand_4
            continue
        sec, p_idx = section_at(t_s)
        slot = idx % 8
        if prev_section is not None and sec != prev_section:
            # Smooth section-boundary bridge pose before switching energy tier
            key, want_dl = ("head_up", 0)
        elif sec in ("intro", "outro"):
            key, want_dl = calm_seq[slot]
        elif sec == "chorus":
            key, want_dl = (chorus_a if p_idx % 2 == 0 else chorus_b)[slot]
        else:
            key, want_dl = (verse_a if p_idx % 2 == 0 else verse_b)[slot]
        prev_section = sec
        sec_gain = 0.88 if sec in ("intro", "outro") else (1.0 if sec == "chorus" else 0.96)
        # On the final beat before outro, give a prominent hero pose hold if long enough
        if idx == len(beat_ticks) - 1 and total_ticks - target_tick >= 16:
            key, want_dl = "full_pose", 6
            sec_gain = 1.0

        target = scale_pose(bank[key], local_amp=eg * sec_gain)
        gap = target_tick - cur_tick

        # Respect hardware joint velocity limits strictly
        min_safe = max(
            4,
            max(math.ceil(abs(target[j] - cur_pose[j]) / ((max_vels[j] - 20.0) * 0.05)) for j in range(4)),
        )
        if gap < min_safe:
            continue

        # Direct 1-frame interpolation (sp <= 14 for crisp motion, remaining even ticks -> dl hold)
        if want_dl > 0 and gap >= min_safe + 4:
            dl = min(want_dl, (gap - min_safe) // 2, 15)
            sp = gap - dl * 2
            while sp > 199:
                steps.append((cur_pose, 199, 0))
                sp -= 199
            steps.append((target, sp, dl))
        else:
            # Cap single move duration at 14 ticks (700ms) and place extra wait into dl hold
            if gap > 16:
                dl = min(255, (gap - 12) // 2)
                sp = gap - dl * 2
            else:
                sp, dl = gap, 0
            steps.append((target, sp, dl))

        cur_tick = target_tick
        cur_pose = target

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
        frames=len(full_steps),
        bytes=len(raw),
        encoding=style.get("encoding", "keyframes"),
    )
    return raw, checked
