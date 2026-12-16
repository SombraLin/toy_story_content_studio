"""Dynamic 8-emotion motif speech choreography for all 6 dolls (woody, buzz, jessie, lotso, rex, alien).

Replaces static 1-peak-1-pose gestures with expressive, character-tailored multi-step
motion phrases (e.g. joy double-arm pump 2-3x, angry rapid high-arm shake >=5x,
panicked inward frantic glance, warm breathing open, surprised anticipation pop,
playful alternating tease, sincere proud pump, sad slow sigh-sway).
"""
from __future__ import annotations

import hashlib
import math
from pathlib import Path

from .arranged_motion import _role_rig
from .beat_dance import MAX_FRAMES, append_hold_move
from .human_choreo_motion import _role_choreo_bank
from .woody_speech_motion import (
    NO_AUDIO_CODE,
    TICK_MS,
    TICK_SEC,
    _analyze_pcm,
    _decode_pcm_16k,
    _serialize_frame,
    _validate,
)

EMOTION_TO_ARCHETYPE: dict[str, str] = {
    # 1. Joy / Celebration
    "excited": "joy_celebrate",
    "shouting": "joy_celebrate",
    # 2. Angry / Rage (distinct high-raised rapid shake >= 5x)
    "angry": "angry_rage",
    # 3. Panicked / Nervous (inward tuck + rapid side-to-side glance)
    "panicked": "panicked_nervous",
    "trembling": "panicked_nervous",
    "very fast": "panicked_nervous",
    # 4. Warm / Tender
    "empathetic": "warm_tender",
    "whispers": "warm_tender",
    "asmr": "warm_tender",
    "neutral": "warm_tender",
    # 5. Surprised / Curious
    "amazed": "surprised_curious",
    "curious": "surprised_curious",
    # 6. Playful / Tease
    "mischievously": "playful_tease",
    "sarcastic": "playful_tease",
    "scornful": "playful_tease",
    "like dracula": "playful_tease",
    # 7. Sincere / Proud Encouragement
    "serious": "sincere_proud",
    "deep and loud shouting": "sincere_proud",
    # 8. Sad / Nostalgic
    "sad": "sad_nostalgic",
    "crying": "sad_nostalgic",
    "tired": "sad_nostalgic",
    "bored": "sad_nostalgic",
    "reluctantly": "sad_nostalgic",
    "very slowly": "sad_nostalgic",
}

ARCHETYPE_COMPAT_PROFILE: dict[str, str] = {
    "joy_celebrate": "intense",
    "angry_rage": "intense",
    "panicked_nervous": "intense",
    "surprised_curious": "animated",
    "playful_tease": "animated",
    "sincere_proud": "conversational",
    "warm_tender": "conversational",
    "sad_nostalgic": "calm",
}

# Subtle character personality tuning (amplitude multiplier, speed multiplier)
ROLE_PERSONALITY: dict[str, tuple[float, float]] = {
    "woody": (0.96, 1.00),
    "buzz": (1.00, 0.88),   # Crisp, heroic, decisive
    "jessie": (1.00, 0.92), # Lively, full-range cowgirl
    "lotso": (0.96, 1.06),  # Deliberate brow/eye + arm hugs (still snaps fast in angry_rage)
    "rex": (0.96, 0.95),
    "alien": (0.94, 1.00),
}


def _blend(a: tuple[float, ...], b: tuple[float, ...], t: float) -> tuple[float, ...]:
    t = max(0.0, min(1.0, t))
    return tuple(x + (y - x) * t for x, y in zip(a, b))


def _clamp4(pose4: tuple[float, ...], limits_4: list[tuple[int, int]]) -> tuple[int, ...]:
    return tuple(max(limits_4[j][0], min(limits_4[j][1], int(round(pose4[j])))) for j in range(4))


def _min_safe_ticks(src: tuple[int, ...], dst: tuple[int, ...], max_vels: tuple[float, ...], margin: float = 20.0) -> int:
    ticks = 2
    for j in range(4):
        diff = abs(dst[j] - src[j])
        if diff > 0:
            v = max(40.0, float(max_vels[j]) - margin)
            ticks = max(ticks, math.ceil((diff / v) / TICK_SEC))
    return ticks


def _resolve_archetype(emotion: str, text: str = "") -> str:
    norm = (emotion or "neutral").strip().lower()
    if norm in EMOTION_TO_ARCHETYPE and norm != "neutral":
        return EMOTION_TO_ARCHETYPE[norm]
    # When neutral, infer obvious blessing intent from Chinese/English cues if present
    t = (text or "").strip()
    if t:
        if any(w in t for w in ("生气", "气死", "讨厌", "哼！", "过分", "闭嘴", "混蛋")):
            return "angry_rage"
        if any(w in t for w in ("生日快乐", "新年快乐", "节日快乐", "恭喜", "太棒", "万岁", "欢呼", "耶！", "干杯")):
            return "joy_celebrate"
        if any(w in t for w in ("加油", "一定可以", "相信你", "勇敢", "飞向宇宙", "冲鸭", "必胜")):
            return "sincere_proud"
        if any(w in t for w in ("哇", "天哪", "真的吗", "居然", "惊喜", "猜猜")):
            return "surprised_curious"
        if any(w in t for w in ("难过", "舍不得", "想念", "别哭", "再见", "孤单", "伤心")):
            return "sad_nostalgic"
        if any(w in t for w in ("糟糕", "不好了", "快跑", "完蛋", "害怕", "紧张")):
            return "panicked_nervous"
    return "warm_tender"


def _emotion_pose_bank(role: str, rig: dict, bank: dict) -> dict[str, tuple[float, ...]]:
    """Build hardware-safe, perceptible (>=55% on 10cm dolls) emotion pose vocabulary for any doll."""
    stand = tuple(float(v) for v in rig["stand"])
    full_pose = tuple(float(v) for v in bank["full_pose"])
    low_slam = tuple(float(v) for v in bank["low_slam"])
    left_arm = tuple(float(v) for v in bank["left_arm"])
    right_arm = tuple(float(v) for v in bank["right_arm"])
    stagger_l = tuple(float(v) for v in bank["stagger_l"])
    stagger_r = tuple(float(v) for v in bank["stagger_r"])
    head_up = tuple(float(v) for v in bank["head_up"])
    head_down = tuple(float(v) for v in bank["head_down"])

    # Angry high pose: arms raised high + intense head/brow posture
    # Big 68% shake stroke so 10cm doll servos travel a bold, unmistakable furious arc at full safe speed
    if role == "lotso":
        # Lotso: s0=brow(10=angry low, 70=happy high), s1=eye(180=wide open), s2=R_arm(35=up), s3=L_arm(30=up)
        angry_high = (10.0, 180.0, 32.0, 28.0)
        angry_shake_lo = (10.0, 180.0, 116.0, 112.0)
        angry_alt_l = (10.0, 180.0, 118.0, 28.0)
        angry_alt_r = (10.0, 180.0, 32.0, 118.0)
        angry_slam = (10.0, 180.0, 174.0, 174.0)
        sad_low = (10.0, 145.0, 176.0, 176.0)
        sad_open_eye = (10.0, 180.0, 176.0, 176.0)
        warm_hug = (64.0, 180.0, 65.0, 62.0)
        warm_hug_half = (50.0, 180.0, 118.0, 115.0)
    else:
        angry_high = full_pose
        angry_shake_lo = _blend(full_pose, low_slam, 0.68)
        angry_alt_l = _blend(left_arm, full_pose, 0.32)
        angry_alt_r = _blend(right_arm, full_pose, 0.32)
        angry_slam = low_slam
        sad_low = _blend(stand, head_down, 0.88)
        sad_open_eye = sad_low
        warm_hug = left_arm
        warm_hug_half = _blend(stand, left_arm, 0.48)

    return {
        "stand": stand,
        "both_high": full_pose,
        "both_half": _blend(stand, full_pose, 0.45),
        "angry_high": angry_high,
        "angry_shake_lo": angry_shake_lo,
        "angry_alt_l": angry_alt_l,
        "angry_alt_r": angry_alt_r,
        "angry_slam": angry_slam,
        "left_open": left_arm,
        "right_open": right_arm,
        "left_half": _blend(stand, left_arm, 0.48),
        "right_half": _blend(stand, right_arm, 0.48),
        "warm_a": warm_hug,
        "warm_a_half": warm_hug_half,
        "warm_b": right_arm if role != "lotso" else (60.0, 180.0, 82.0, 78.0),
        "stagger_l": stagger_l,
        "stagger_r": stagger_r,
        "head_up": _blend(stand, head_up, 0.88),
        "head_down": _blend(stand, head_down, 0.85),
        "sad_low": sad_low,
        "sad_sway_l": _blend(sad_open_eye, left_arm, 0.32),
        "sad_sway_r": _blend(sad_open_eye, right_arm, 0.32),
        "panic_l": _blend(stand, left_arm, 0.62),
        "panic_r": _blend(stand, right_arm, 0.62),
        "panic_shiver_a": _blend(stand, stagger_l, 0.52),
        "panic_shiver_b": _blend(stand, stagger_r, 0.52),
    }


def _build_motif_plan(archetype: str, span_ticks: int, role: str, speed_mult: float, variant: int = 0) -> list[tuple[str, int, int]]:
    """Return a list of (pose_key, move_ticks, hold_ticks) forming a dynamic emotion phrase.

    Each emotion provides 3 distinct variants so consecutive lines with the same emotion never look robotic.
    """
    def sp(base: int) -> int:
        return max(2, int(round(base * speed_mult)))

    v = variant % 3

    if archetype == "angry_rage":
        # Big-stroke rapid furious motion (>=5 cycles at fastest hardware-safe servo speed)
        cycles = max(5, min(7, (span_ticks - 8) // 6)) if span_ticks >= 32 else 5
        if v == 0:
            # Variant 0: Both arms raised high -> big-stroke rapid shake >=5x -> sharp slam
            plan: list[tuple[str, int, int]] = [("angry_high", 4, 0)]
            for _ in range(cycles):
                plan.append(("angry_shake_lo", 3, 0))
                plan.append(("angry_high", 3, 0))
            plan.append(("angry_slam", 4, 2))
            return plan
        if v == 1:
            # Variant 1: Furious alternating left/right pointing slams (>=5 swings) -> double slam
            plan = []
            for _ in range(cycles):
                plan.append(("angry_alt_l", 3, 0))
                plan.append(("angry_alt_r", 3, 0))
            plan.append(("angry_high", 3, 0))
            plan.append(("angry_slam", 4, 2))
            return plan
        # Variant 2: Low crouch build-up -> explosive high arms + wide rapid shake >=5x -> slam
        plan = [("angry_slam", 4, 1), ("angry_high", 3, 0)]
        for _ in range(cycles):
            plan.append(("angry_shake_lo", 3, 0))
            plan.append(("angry_high", 3, 0))
        plan.append(("angry_slam", 4, 2))
        return plan

    if archetype == "joy_celebrate":
        pumps = 3 if span_ticks >= 44 else 2
        if v == 0:
            # Raise high -> drop to half -> repeat 2~3x -> hold high
            plan = [("both_high", sp(6), 1)]
            for _ in range(pumps):
                plan.append(("both_half", sp(5), 0))
                plan.append(("both_high", sp(5), 2))
            return plan
        if v == 1:
            # Alternating left/right high cheers -> double-arm high finale
            plan = [
                ("left_open", sp(5), 0),
                ("right_open", sp(5), 0),
                ("left_open", sp(5), 0),
                ("right_open", sp(5), 0),
                ("both_half", sp(5), 0),
                ("both_high", sp(5), 4),
            ]
            return plan
        # Open-wide flourish -> double pump high
        return [
            ("stagger_l", sp(6), 0),
            ("stagger_r", sp(6), 0),
            ("both_high", sp(5), 1),
            ("both_half", sp(5), 0),
            ("both_high", sp(5), 1),
            ("both_half", sp(5), 0),
            ("both_high", sp(5), 3),
        ]

    if archetype == "panicked_nervous":
        if v == 0:
            return [
                ("panic_l", sp(4), 0), ("panic_r", sp(4), 0),
                ("panic_l", sp(4), 0), ("panic_r", sp(4), 0),
                ("panic_shiver_a", sp(3), 0), ("panic_shiver_b", sp(3), 0),
                ("panic_shiver_a", sp(3), 0), ("panic_shiver_b", sp(3), 2),
            ]
        if v == 1:
            return [
                ("panic_shiver_a", sp(3), 0), ("panic_shiver_b", sp(3), 0),
                ("panic_shiver_a", sp(3), 0), ("panic_shiver_b", sp(3), 0),
                ("panic_l", sp(4), 1), ("panic_r", sp(4), 1),
                ("panic_l", sp(4), 2),
            ]
        return [
            ("head_up", sp(4), 0), ("panic_r", sp(4), 0), ("panic_l", sp(4), 0),
            ("panic_shiver_b", sp(3), 0), ("panic_shiver_a", sp(3), 0),
            ("panic_r", sp(4), 2),
        ]

    if archetype == "surprised_curious":
        if v == 0:
            return [("head_down", sp(5), 1), ("both_high", sp(5), 4), ("both_half", sp(6), 1), ("stagger_l", sp(7), 3), ("stagger_r", sp(7), 3)]
        if v == 1:
            return [("stagger_l", sp(6), 2), ("stagger_r", sp(6), 2), ("head_up", sp(5), 3), ("right_open", sp(6), 4)]
        return [("both_half", sp(5), 1), ("both_high", sp(5), 3), ("left_open", sp(6), 2), ("head_up", sp(6), 3)]

    if archetype == "playful_tease":
        if v == 0:
            return [("left_open", sp(6), 1), ("right_open", sp(6), 1), ("stagger_l", sp(6), 2), ("stagger_r", sp(6), 2), ("head_up", sp(6), 3)]
        if v == 1:
            return [("stagger_l", sp(5), 1), ("stagger_r", sp(5), 1), ("left_open", sp(6), 1), ("right_open", sp(6), 2), ("stagger_l", sp(6), 2)]
        return [("head_down", sp(6), 1), ("right_open", sp(5), 2), ("left_open", sp(5), 2), ("head_up", sp(6), 3)]

    if archetype == "sincere_proud":
        lead = "right_open" if (role == "buzz" or v == 0) else "left_open"
        lead_half = "right_half" if lead == "right_open" else "left_half"
        other = "left_open" if lead == "right_open" else "right_open"
        if v == 2:
            return [("both_half", sp(6), 1), ("both_high", sp(6), 4), ("head_up", sp(6), 3), (lead, sp(6), 3)]
        return [(lead, sp(6), 2), (lead_half, sp(5), 0), (lead, sp(5), 3), (lead_half, sp(5), 0), (other, sp(6), 4)]

    if archetype == "sad_nostalgic":
        if v == 0:
            return [("sad_low", sp(14), 5), ("sad_sway_l", sp(14), 4), ("sad_sway_r", sp(14), 4), ("sad_low", sp(15), 8)]
        if v == 1:
            return [("sad_low", sp(13), 4), ("left_half", sp(14), 3), ("sad_low", sp(15), 8)]
        return [("head_up", sp(13), 3), ("sad_low", sp(16), 6), ("sad_sway_r", sp(15), 4), ("sad_low", sp(15), 6)]

    # Default: warm_tender
    if v == 0:
        return [("warm_a", sp(10), 3), ("warm_a_half", sp(9), 1), ("head_down", sp(9), 2), ("warm_b", sp(10), 4)]
    if v == 1:
        return [("both_half", sp(10), 3), ("head_down", sp(9), 2), ("warm_b", sp(10), 3), ("both_half", sp(10), 3)]
    return [("warm_b", sp(10), 3), ("warm_a_half", sp(9), 1), ("head_up", sp(10), 2), ("warm_a", sp(10), 4)]


from .motion_v5 import generated


@generated
def generate_emotion_speech_motion(
    audio_path: str | Path | None,
    duration_ms: int,
    *,
    role: str = "woody",
    intensity: str = "natural",
    start_ms: int = 0,
    emotion: str = "neutral",
    text: str = "",
    audio_code: int = NO_AUDIO_CODE,
    seed_material: str = "",
    variant_hint: int | None = None,
) -> tuple[bytes, dict]:
    """Generate a 59-byte hardware-safe dynamic emotion speech motion stream for any of the 6 dolls."""
    if type(duration_ms) is not int or duration_ms < 500:
        raise ValueError("Invalid speech action budget (< 500ms)")

    norm_role = (role or "woody").strip().lower()
    norm_int = (intensity or "natural").strip().lower()
    total_ticks = max(10, duration_ms // TICK_MS)
    duration_ms = total_ticks * TICK_MS
    duration_sec = total_ticks * TICK_SEC

    rig = _role_rig(norm_role)
    cat = rig["cat"]
    stand = tuple(float(v) for v in rig["stand"])
    stand_full = rig["stand_full"]
    limits_4 = rig["limits"][:4]
    max_vels = rig["max_vels"]
    bank = _role_choreo_bank(norm_role, rig)
    poses = _emotion_pose_bank(norm_role, rig, bank)

    archetype = _resolve_archetype(emotion, text)
    compat_profile = ARCHETYPE_COMPAT_PROFILE[archetype]
    if norm_int == "gentle":
        compat_profile = "calm"
    elif norm_int == "intense":
        compat_profile = "intense"

    role_amp, role_speed = ROLE_PERSONALITY.get(norm_role, (0.96, 1.0))
    int_amp = {"gentle": 0.68, "natural": 0.94, "intense": 1.00}.get(norm_int, 0.94)
    amp = min(1.0, role_amp * int_amp)
    speed_mult = role_speed * (1.25 if norm_int == "gentle" else (0.90 if norm_int == "intense" else 1.0))

    # Detect spoken clauses so motion starts/stops cleanly with actual speech
    path_obj = Path(audio_path) if audio_path is not None else None
    clauses = ()
    if path_obj is not None and path_obj.is_file():
        samples = _decode_pcm_16k(path_obj, start_ms=start_ms, span_ms=duration_ms)
        clauses, _ = _analyze_pcm(samples, duration_sec, 0.42)

    # Worst-case ticks to safely return from any pose to stand_4 (always leaves exact stand_full ending)
    max_ret_ticks = max(
        _min_safe_ticks(_clamp4(poses[k], limits_4), tuple(int(round(v)) for v in stand), max_vels)
        for k in ("both_high", "angry_high", "left_open", "right_open")
    )
    return_margin = max(max_ret_ticks + 1, min(12, total_ticks // 5))
    if clauses:
        active_windows = [
            (max(1, int(round(c.start_sec / TICK_SEC))), min(total_ticks - return_margin, int(round(c.end_sec / TICK_SEC))))
            for c in clauses
            if min(total_ticks - return_margin, int(round(c.end_sec / TICK_SEC))) - max(1, int(round(c.start_sec / TICK_SEC))) >= 8
        ]
    else:
        active_windows = []
    if not active_windows:
        active_windows = [(1, max(6, total_ticks - return_margin))]

    # Merge very close clauses (< 0.45s gap) so dynamic motifs play smoothly without awkward resets
    merged: list[tuple[int, int]] = []
    for s_tk, e_tk in active_windows:
        if merged and s_tk - merged[-1][1] <= 9:
            merged[-1] = (merged[-1][0], max(merged[-1][1], e_tk))
        else:
            merged.append((s_tk, e_tk))

    stand_4 = tuple(int(round(v)) for v in stand)
    steps: list[tuple[tuple[int, ...], int, int]] = []
    cur_tick = 0
    cur_pose = stand_4
    executed_steps = 0
    shake_count = 0

    base_variant = variant_hint if variant_hint is not None else int(hashlib.sha256(f"{seed_material}:{text}:{emotion}".encode()).hexdigest()[:8], 16)
    motif_iter = 0

    for win_start, win_end in merged:
        win_start = max(cur_tick, win_start)
        win_end = min(total_ticks - return_margin, win_end)
        if win_end - win_start < 6:
            continue

        # Hold calmly at stand during pre-speech silence
        if win_start > cur_tick:
            gap = win_start - cur_tick
            append_hold_move(steps, stand_4, gap, move_ticks=min(gap, 10))
            cur_tick = win_start
            cur_pose = stand_4

        # Repeat motif cleanly with rotating variants if a single continuous speech window is long
        sub_cursor = win_start
        while sub_cursor < win_end - 5:
            remaining = win_end - sub_cursor
            plan = _build_motif_plan(archetype, remaining, norm_role, speed_mult, variant=base_variant + motif_iter)
            motif_iter += 1
            if not plan:
                break

            # Compute safe travel ticks for every step in this motif (never shrink angry shake amplitude!)
            resolved: list[tuple[str, tuple[int, ...], int, int]] = []
            sim_pose = cur_pose
            for pose_key, want_move, want_hold in plan:
                target4 = _clamp4(_blend(stand, poses[pose_key], amp), limits_4)
                margin = 10.0 if archetype == "angry_rage" else 22.0
                safe_move = _min_safe_ticks(sim_pose, target4, max_vels, margin=margin)
                mv = max(safe_move, want_move)
                resolved.append((pose_key, target4, mv, want_hold))
                sim_pose = target4

            # Compress holds first if total motif slightly exceeds remaining window
            total_need = sum(mv + hd for _, _, mv, hd in resolved)
            if total_need > remaining:
                resolved = [(k, p, mv, 0) for k, p, mv, _ in resolved]

            progressed = False
            for pose_key, target4, mv, hd in resolved:
                left = win_end - cur_tick
                if left < mv:
                    break
                steps.append((target4, mv, 0))
                cur_tick += mv
                cur_pose = target4
                executed_steps += 1
                progressed = True
                if archetype == "angry_rage" and pose_key in ("angry_shake_lo", "angry_alt_l"):
                    shake_count += 1
                if hd > 0 and win_end - cur_tick > 0:
                    actual_hd = min(hd, win_end - cur_tick)
                    append_hold_move(steps, cur_pose, actual_hd, move_ticks=actual_hd)
                    cur_tick += actual_hd

            if not progressed or (win_end - cur_tick) < 10:
                break
            sub_cursor = cur_tick

    # Smoothly return to stand at the end of the line (strictly honoring servo velocity limits)
    rem = total_ticks - cur_tick
    if rem > 0:
        min_ret = _min_safe_ticks(cur_pose, stand_4, max_vels)
        if rem < min_ret:
            dt = rem * TICK_SEC
            safe_end = tuple(
                max(
                    limits_4[j][0],
                    min(
                        limits_4[j][1],
                        int(round(cur_pose[j] + max(-1.0, min(1.0, (stand_4[j] - cur_pose[j]) / max(1.0, abs(stand_4[j] - cur_pose[j])))) * min(abs(stand_4[j] - cur_pose[j]), max(1.0, (float(max_vels[j]) - 20.0) * dt)))),
                    ),
                )
                for j in range(4)
            )
            append_hold_move(steps, safe_end, rem, move_ticks=rem)
        else:
            move_ret = min(rem, max(min_ret, 12 if archetype == "sad_nostalgic" else 8))
            append_hold_move(steps, stand_4, rem, move_ticks=move_ret)

    if not steps:
        steps = [(stand_4, total_ticks, 0)]

    full_steps: list[tuple[tuple[int, ...], int, int]] = []
    for p4, sp_tk, dl in steps[:MAX_FRAMES]:
        full = list(stand_full)
        for j in range(4):
            full[j] = p4[j]
        full_steps.append((tuple(full), sp_tk, dl))

    raw_bytes = b"".join(
        _serialize_frame(joints, sp_tk, dl, audio_code if i == 0 else NO_AUDIO_CODE)
        for i, (joints, sp_tk, dl) in enumerate(full_steps)
    )

    engine_tag = f"{norm_role}_speech_v1"
    checked = _validate(full_steps, cat, total_ticks)
    checked.update(
        engine=engine_tag,
        doll_id=f"MINI-{norm_role.upper()}",
        continuous=True,
        source_action=f"{engine_tag}:{compat_profile}",
        motion_type="dialogue",
        intensity=norm_int,
        emotion=emotion,
        emotion_archetype=archetype,
        motif_steps=executed_steps,
        angry_shakes=shake_count,
        audio_duration_ms=duration_ms,
        frames=len(full_steps),
        bytes=len(raw_bytes),
    )
    return raw_bytes, checked
