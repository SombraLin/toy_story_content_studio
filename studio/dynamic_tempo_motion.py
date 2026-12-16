"""Variable-tempo beat & vocal-transition dance generator for all six dolls."""
from __future__ import annotations

import hashlib
import math
from pathlib import Path

from .arranged_motion import _role_rig
from .beat_dance import MAX_FRAMES, analyze_beats, append_hold_move, make_energy_gate
from .motion_library import algorithms
from .music_sections import segment_tempo_zones, _refine_boundaries
from .woody_speech_motion import NO_AUDIO_CODE, TICK_MS, _serialize_frame, _validate

ENGINE = "dynamic_tempo_v2"
PLAN_SCHEMA = "dynamic_tempo_plan/1"
MAX_SEGMENTS = 256
VALID_RATES = (0.0, 0.5, 1.0, 2.0)
_ANALYSIS_CACHE: dict[tuple[str, int], dict] = {}

MOTIF_META = (
    ("auto", "自动轮换（默认）", None),
    ("climax_2x", "交替+高潮定格", 2.0),
    ("lr_stagger_2x", "左左右右+错手收尾", 2.0),
    ("rise_fall_2x", "齐起齐落+波浪", 2.0),
    ("stair_wave_2x", "阶梯波浪+抬头呼吸", 2.0),
    ("alt_steps_1x", "左右交替+错手", 1.0),
    ("head_groove_1x", "抬头点头+定格", 1.0),
    ("side_beat_1x", "单侧打拍+回中", 1.0),
    ("arm_call_1x", "左臂·右臂·双臂定格", 1.0),
    ("idle_breath", "慢摆呼吸", 0.5),
)
_MOTIF_NAMES = {mid: name for mid, name, _ in MOTIF_META}


def motif_catalog() -> list[dict]:
    return [{"id": mid, "name": name, "rate": rate} for mid, name, rate in MOTIF_META]


def _rate_label(rate: float) -> str:
    if rate <= 0.0:
        return "待机静止"
    if rate <= 0.51:
        return "0.5x 慢摆"
    if rate >= 1.99:
        return "2x 快拍"
    return "1x 律动"


def _segment_display_name(rate: float, motif: str) -> str:
    if rate <= 0.0:
        return "待机静止"
    if motif == "auto":
        return f"自动轮换 · {_rate_label(rate)}"
    return _MOTIF_NAMES.get(motif, motif)


def validate_segment_plan(plan: dict, duration_ms: int, role: str) -> dict:
    if not isinstance(plan, dict) or plan.get("schema") != PLAN_SCHEMA:
        raise ValueError("电音热舞段落计划格式无效")
    if plan.get("doll_id") != f"MINI-{role.upper()}" or plan.get("duration_ms") != duration_ms:
        raise ValueError("段落计划与玩偶或音频时长不一致")
    segs = plan.get("segments")
    if not isinstance(segs, list) or not 1 <= len(segs) <= MAX_SEGMENTS:
        raise ValueError("段落数量须为 1～256")
    cursor = 0
    ids: set[str] = set()
    for s in segs:
        if not isinstance(s, dict) or not isinstance(s.get("id"), str) or s["id"] in ids:
            raise ValueError("段落标识无效或重复")
        ids.add(s["id"])
        a, b = s.get("start_ms"), s.get("end_ms")
        if type(a) is not int or type(b) is not int or a != cursor or b <= a or b > duration_ms:
            raise ValueError("段落须首尾相接且覆盖完整音频时长")
        rate = s.get("rate")
        if type(rate) not in (int, float) or float(rate) not in VALID_RATES:
            raise ValueError("段落倍速须为 0 / 0.5 / 1 / 2")
        motif = s.get("motif", "auto")
        if motif not in _MOTIF_NAMES:
            raise ValueError("段落动作组合无效")
        amp = s.get("amp", 1.0)
        if type(amp) not in (int, float) or not math.isfinite(amp) or not 0.3 <= float(amp) <= 1.0:
            raise ValueError("段落幅度须在 30%～100%")
        cursor = b
    if cursor != duration_ms:
        raise ValueError("段落总时长须等于音频时长")
    return plan


def _build_beat_events(beats: list[float], zones: list[dict], dur_s: float) -> list[tuple[float, float]]:
    """Keep every zone entrance, including changes on a skipped half-rate beat."""
    if len(beats) < 2:
        return []
    events: dict[float, float] = {}
    for zone in zones:
        start, end, rate = zone["start_s"], zone["end_s"], zone["rate"]
        if rate <= 0.0:
            if 0.1 <= start < dur_s - 0.5:
                events[round(start, 6)] = 0.0
            continue
        anchors = [t for t in beats if start <= t < end and 0.1 <= t < dur_s - 0.5]
        # An evidenced change outside the beat-snap tolerance is still a hard
        # entrance. Do not postpone it until the next globally numbered beat.
        if start >= 0.1 and (not anchors or abs(anchors[0] - start) > 0.001):
            anchors.insert(0, start)
        for i, t in enumerate(anchors):
            if rate <= 0.51 and i % 2:
                continue
            if 0.1 <= t < dur_s - 0.5:
                events[round(t, 6)] = rate
            if rate >= 1.99 and i + 1 < len(anchors) and t in beats and anchors[i + 1] in beats:
                mid = (t + anchors[i + 1]) / 2.0
                if 0.1 <= mid < dur_s - 0.5:
                    events[round(mid, 6)] = rate
    return sorted(events.items())


from .motion_v5 import generated


@generated
def generate_dynamic_tempo_motion(
    path: str | Path,
    duration_ms: int,
    style: dict,
    *,
    start_ms: int = 0,
    audio_code: int = NO_AUDIO_CODE,
    role: str = "buzz",
    _analysis: dict | None = None,
    plan: dict | None = None,
) -> tuple[bytes, dict]:
    """Generate variable-tempo beat & vocal-climax choreography for any of the 6 dolls."""
    if not 500 <= duration_ms <= 1800000 or not Path(path).is_file():
        raise ValueError("变速踩拍需要0.5秒～30分钟的有效音频")
    if start_ms:
        raise ValueError("变速踩拍须对完整音轨生成")
    norm_role = (role or "buzz").strip().lower()
    total_ticks = duration_ms // TICK_MS
    duration_ms = total_ticks * TICK_MS
    dur_s = duration_ms / 1000.0
    path = Path(path)
    audio_sha = hashlib.sha256(path.read_bytes()).hexdigest()

    if _analysis is not None:
        analysis = _analysis
    else:
        cache_key = (audio_sha, duration_ms)
        analysis = _ANALYSIS_CACHE.get(cache_key)
        if analysis is None:
            analysis = analyze_beats(path, duration_ms, include_features=True)
            if len(_ANALYSIS_CACHE) >= 16:
                _ANALYSIS_CACHE.pop(next(iter(_ANALYSIS_CACHE)))
            _ANALYSIS_CACHE[cache_key] = analysis

    rig = _role_rig(norm_role)
    cat = rig["cat"]
    stand = rig["stand"]
    stand_full = rig["stand_full"]
    limits_4 = rig["limits"][:4]
    max_vels = tuple(min(220.0, max(1.0, v - 20.0)) for v in rig["max_vels"])

    strength = {"gentle": 0.70, "natural": 1.00, "intense": 1.15}[style["intensity"]] * style["amplitude"]
    lyrical_octave = analysis.get("tempo_prominence", 1.0) < 0.25 and analysis.get("bpm", 0.0) > 135

    if plan is not None:
        validate_segment_plan(plan, duration_ms, norm_role)
        segments = [
            {
                "id": s["id"],
                "start_ms": int(s["start_ms"]),
                "end_ms": int(s["end_ms"]),
                "rate": float(s["rate"]),
                "motif": s.get("motif", "auto"),
                "amp": float(s.get("amp", 1.0)),
            }
            for s in plan["segments"]
        ]
        zones = [
            {"start_s": s["start_ms"] / 1000.0, "end_s": s["end_ms"] / 1000.0, "rate": s["rate"], "reason": "edited"}
            for s in segments
        ]
        plan_source = "edited"
    else:
        zones = segment_tempo_zones(analysis, duration_ms)
        if style.get("pace") == "half" or lyrical_octave:
            zones = [{**z, "rate": max(0.5, z["rate"] * 0.5)} for z in zones]
            if lyrical_octave:
                strength *= 0.85
        segments = []
        cursor = 0
        for i, z in enumerate(zones):
            end_ms = duration_ms if i == len(zones) - 1 else max(cursor + 50, min(duration_ms, int(round(z["end_s"] * 1000 / 50)) * 50))
            if end_ms <= cursor:
                continue
            segments.append({
                "id": f"s{len(segments) + 1}",
                "start_ms": cursor,
                "end_ms": end_ms,
                "rate": float(z["rate"]),
                "motif": "auto",
                "amp": 1.0,
            })
            cursor = end_ms
        if not segments:
            segments = [{"id": "s1", "start_ms": 0, "end_ms": duration_ms, "rate": 1.0, "motif": "auto", "amp": 1.0}]
        elif segments[-1]["end_ms"] != duration_ms:
            segments[-1]["end_ms"] = duration_ms
        plan_source = "automatic"

    offset_s = style.get("sync_offset_ms", 0) / 1000.0
    events = _build_beat_events(analysis.get("beats") or [], zones, dur_s) if analysis.get("reliable") else []

    # Build A-A-B-C phrase-structured hand/waist/head combinations for rich variety
    from .human_choreo_motion import _role_choreo_bank
    bank = _role_choreo_bank(norm_role, rig)
    m0_up, m0_dn = rig["motifs"][0]
    m1_up, m1_dn = rig["motifs"][1]
    m2_up, m2_dn = rig["motifs"][2]
    ready = rig["ready"]
    base = rig["base"]
    patterns_2x = (
        (m1_up, m2_up, m1_up, m2_up, m1_up, ready, m2_up, bank["full_pose"]),             # A-A-B-C 交替+高潮定格
        (m1_up, m1_dn, m1_up, m0_dn, m2_up, m2_dn, m2_up, bank["stagger_r"]),              # 左左右右+错手收尾
        (ready, m0_dn, m0_up, m0_dn, bank["stagger_l"], bank["stagger_r"], bank["full_pose"], m0_dn),  # 齐起齐落+波浪
        (m1_up, ready, m2_up, m0_dn, m2_up, ready, m1_up, bank["head_up"]),                # 阶梯波浪+抬头呼吸
    )
    patterns_1x = (
        (m1_up, m1_dn, m2_up, m2_dn, m1_up, m2_up, bank["stagger_l"], base),
        (m1_up, m2_up, ready, m0_dn, bank["head_up"], bank["head_down"], bank["full_pose"], m0_dn),
        (m1_up, base, m2_up, base, bank["stagger_r"], m0_dn, ready, base),
        (bank["left_arm"], base, bank["right_arm"], base, m1_up, m2_up, bank["full_pose"], base),
    )
    sequence_half = (ready, base, bank["head_up"], base, m1_up, base, m2_up, bank["head_down"])
    motif_poses = {
        "climax_2x": patterns_2x[0],
        "lr_stagger_2x": patterns_2x[1],
        "rise_fall_2x": patterns_2x[2],
        "stair_wave_2x": patterns_2x[3],
        "alt_steps_1x": patterns_1x[0],
        "head_groove_1x": patterns_1x[1],
        "side_beat_1x": patterns_1x[2],
        "arm_call_1x": patterns_1x[3],
        "idle_breath": sequence_half,
    }

    def _segment_at(t_ms: float) -> dict:
        for s in segments:
            if s["start_ms"] <= t_ms < s["end_ms"]:
                return s
        return segments[-1]

    stand_4 = tuple(round(v) for v in stand)
    first_tick = round((events[0][0] + offset_s) / 0.05) if events else 14
    steady_ticks = max(1, min(10, first_tick - 4))
    steps: list[tuple[tuple[int, ...], int, int]] = [(stand_4, steady_ticks, 0)]
    cur_tick = steady_ticks
    cur_pose = stand_4

    energy_gate = make_energy_gate(analysis)
    fast_step = 0
    mid_step = 0
    half_step = 0
    custom_step = 0
    previous_rate = None
    previous_seg_id = None
    beat_hits = []
    seg_beats: dict[str, int] = {s["id"]: 0 for s in segments}

    for idx, (t_sec, rate) in enumerate(events):
        requested_ms = (t_sec + offset_s) * 1000
        tk = int(round(requested_ms / TICK_MS))
        if tk > total_ticks - 4 or tk <= cur_tick + 3:
            continue
        seg = _segment_at(t_sec * 1000.0)
        if rate <= 0.0:
            if cur_pose != stand_4:
                append_hold_move(steps, stand_4, tk - cur_tick, move_ticks=12)
                cur_tick = tk
                cur_pose = stand_4
            previous_rate = 0.0
            previous_seg_id = seg["id"]
            continue
        eg = energy_gate(t_sec)
        if eg <= 0.0:
            if cur_pose != stand_4:
                append_hold_move(steps, stand_4, tk - cur_tick, move_ticks=12)
                cur_tick = tk
                cur_pose = stand_4
            continue
        if rate != previous_rate:
            fast_step = mid_step = half_step = 0
            previous_rate = rate
        if seg["id"] != previous_seg_id:
            custom_step = 0
            previous_seg_id = seg["id"]

        seg_motif = seg["motif"]
        seg_amp = seg["amp"]
        if seg_motif != "auto" and seg_motif in motif_poses:
            pat = motif_poses[seg_motif]
            raw_target = pat[custom_step % len(pat)]
            custom_step += 1
            base_cap = 1.15 if rate >= 1.99 else (1.10 if rate <= 0.51 else 1.12)
            amp = min(base_cap, strength) * eg * seg_amp
        elif rate >= 1.99:
            # Switch hand combination every 10 fast beats (~4-5 cycles)
            pat = patterns_2x[(fast_step // 10) % len(patterns_2x)]
            raw_target = pat[(fast_step % 10) % len(pat)]
            fast_step += 1
            amp = min(1.15, strength) * eg * seg_amp
        elif rate <= 0.51:
            raw_target = sequence_half[half_step % len(sequence_half)]
            half_step += 1
            amp = min(1.10, strength) * eg * seg_amp
        else:
            pat = patterns_1x[(mid_step // 8) % len(patterns_1x)]
            raw_target = pat[(mid_step % 8) % len(pat)]
            mid_step += 1
            amp = min(1.12, strength) * eg * seg_amp

        amp = max(0.60, amp)
        target = tuple(
            max(limits_4[j][0], min(limits_4[j][1], round(stand[j] + amp * (raw_target[j] - stand[j]))))
            for j in range(4)
        )
        gap = tk - cur_tick
        move_ticks = min(gap, 12)
        dt = move_ticks * 0.05
        # Preserve the beat deadline; reduce displacement if motor travel cannot fit.
        safe_scale = 1.0
        for j in range(4):
            dist = abs(target[j] - cur_pose[j])
            cap = max(1.0, max_vels[j] * dt)
            safe_scale = min(safe_scale, cap / max(dist, 1e-9))
        safe_target = tuple(cur_pose[j] + math.trunc(safe_scale * (target[j] - cur_pose[j])) for j in range(4))
        if safe_target == cur_pose:
            continue

        # Waiting belongs BEFORE movement: the target pose must be reached
        # at tk, not reached early and held until tk. Each moving frame has dl=0.
        wait_ticks = gap - move_ticks
        if wait_ticks:
            append_hold_move(steps, cur_pose, wait_ticks, move_ticks=1)
        steps.append((safe_target, move_ticks, 0))
        beat_hits.append({"audio_time_ms": round(t_sec * 1000), "requested_ms": round(requested_ms),
                          "move_start_ms": (tk - move_ticks) * TICK_MS, "arrival_ms": tk * TICK_MS,
                          "rate": rate})
        seg_beats[seg["id"]] = seg_beats.get(seg["id"], 0) + 1
        cur_tick = tk
        cur_pose = safe_target

    # Smooth outro return to stand_joints
    rem = total_ticks - cur_tick
    if rem > 0:
        append_hold_move(steps, stand_4, rem, move_ticks=12)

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
                    steps.append((lp, st - need, 0))
                    need = 0
            if not steps or steps[-1][0] != stand_4:
                steps.append((stand_4, 1, 0))

    steps = [(p + stand_full[4:], sp, dl) for p, sp, dl in steps]
    if len(steps) > MAX_FRAMES:
        raise ValueError("动作帧数超过设备容量，请缩短音频或降低动作密度")
    checked = _validate(steps, cat, total_ticks)
    raw = b"".join(_serialize_frame(q, sp, dl, audio_code if i == 0 else NO_AUDIO_CODE) for i, (q, sp, dl) in enumerate(steps))

    definition = next((a for a in algorithms() if a["id"] == style["algorithm"]), {"id": style["algorithm"], "name": style["algorithm"], "version": "1.0.0"})
    beats_ms = [int(round(b * 1000)) for b in (analysis.get("beats") or []) if 0.0 <= b < dur_s] if analysis.get("reliable") else []
    group_plan = {
        "schema": PLAN_SCHEMA,
        "algorithm": "dynamic_tempo_rhythm",
        "doll_id": f"MINI-{norm_role.upper()}",
        "duration_ms": duration_ms,
        "beats_ms": beats_ms,
        "segments": segments,
    }
    group_timeline = [
        {
            **s,
            "name": _segment_display_name(s["rate"], s["motif"]),
            "beats": seg_beats.get(s["id"], 0),
        }
        for s in segments
    ]
    checked.update(
        engine=ENGINE,
        source_action=f"{ENGINE}:{style['algorithm']}@{definition['version']}",
        doll_id=f"MINI-{norm_role.upper()}",
        continuous=True,
        motion_type="music",
        intensity=style["intensity"],
        algorithm=style["algorithm"],
        algorithm_name=definition["name"],
        algorithm_version=definition["version"],
        settings=style,
        audio_sha256=audio_sha,
        analysis_scope="whole_track",
        plan_source=plan_source,
        group_plan=group_plan,
        group_timeline=group_timeline,
        motif_catalog=motif_catalog(),
        bpm=round(analysis["bpm"], 2),
        beat_confidence=analysis["confidence"],
        tempo_zones=[{**z, "start_s": round(z["start_s"], 2), "end_s": round(z["end_s"], 2)} for z in zones],
        beat_hits=beat_hits,
        max_beat_alignment_error_ms=max((abs(h["arrival_ms"] - h["requested_ms"]) for h in beat_hits), default=0),
        frames=len(steps),
        bytes=len(raw),
        encoding=style.get("encoding", "keyframes"),
    )
    return raw, checked
