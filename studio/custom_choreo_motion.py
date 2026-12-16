"""Parameterized music choreography engine: sliders for amplitude/repetition/sharpness/tempo + selectable 4-DOF joints."""
from __future__ import annotations

import hashlib
from pathlib import Path

from .arranged_motion import _role_rig
from .beat_dance import MAX_FRAMES, analyze_beats, append_hold_move, make_energy_gate
from .core import Problem
from .human_choreo_motion import _role_choreo_bank
from .motion_library import algorithms
from .motion_timing import append_arrival_move, arrival_diagnostics
from .music_sections import phrase_at, include_section_entrances
from .music_analyzer import segment_phrases
from .woody_speech_motion import NO_AUDIO_CODE, TICK_MS, _serialize_frame, _validate

ENGINE = "custom_choreo_v2"

ROLE_JOINT_LABELS: dict[str, tuple[str, str, str, str]] = {
    "woody": ("左臂", "右臂", "头部", "腰部"),
    "buzz": ("左臂", "右臂", "头部", "腰部"),
    "jessie": ("左臂", "腰部", "右臂", "头部"),
    "lotso": ("眉毛耳朵", "眼睛", "右臂", "左臂"),
    "rex": ("嘴巴", "双臂", "尾巴", "转头"),
    "alien": ("转头", "眼睛", "右臂", "左臂"),
    "eve": ("左臂", "右臂", "俯仰", "转体"),
    "walle": ("左臂", "右臂", "头部", "转头"),
    "minion_james": ("左臂(眼镜)", "右臂(喇叭)", "眼睛", "腰部"),
    "minion_henry": ("左臂(黑板)", "右臂(摄影机)", "眼睛", "腰部"),
}

TEMPO_OPTIONS = ("calm", "normal", "energetic")
TEMPO_LABELS = {"calm": "舒缓 0.5×", "normal": "适中 1×", "energetic": "动感 1.5×"}

LEGACY_AMPLITUDE = {"small": 56, "medium": 78, "large": 100}
LEGACY_REPETITION = {"low": 2, "medium": 6, "high": 12}
LEGACY_SHARPNESS = {"smooth": 10, "crisp": 50, "punchy": 90}

PARAM_DEFAULTS: dict[str, object] = {
    "amplitude": 80,
    "repetition": 6,
    "tempo": "normal",
    "sharpness": 50,
    "active_joints": [0, 1, 2, 3],
}


def joint_labels_for_role(role: str) -> list[str]:
    from .dolls import role_for_doll_id
    r = role_for_doll_id(role)
    return list(ROLE_JOINT_LABELS.get(r, ("自由度1", "自由度2", "自由度3", "自由度4")))


def _parse_int_param(raw_val, legacy_map: dict[str, int], lo: int, hi: int, name: str) -> int:
    if isinstance(raw_val, str):
        key = raw_val.strip().lower()
        if key in legacy_map:
            return legacy_map[key]
        try:
            raw_val = int(round(float(key)))
        except ValueError:
            raise Problem(f"自定义参数 {name} 取值无效") from None
    elif isinstance(raw_val, bool) or not isinstance(raw_val, (int, float)):
        raise Problem(f"自定义参数 {name} 取值无效")
    val = int(round(float(raw_val)))
    if not lo <= val <= hi:
        raise Problem(f"自定义参数 {name} 须在 {lo}～{hi} 之间")
    return val


def normalize_custom_params(raw) -> dict[str, object]:
    if raw is None:
        return {**PARAM_DEFAULTS, "active_joints": list(PARAM_DEFAULTS["active_joints"])}
    if not isinstance(raw, dict):
        raise Problem("自定义动作参数须为对象")
    allowed_keys = {"amplitude", "repetition", "tempo", "sharpness", "active_joints", "focus"}
    if set(raw) - allowed_keys:
        raise Problem("包含不支持的自定义动作参数")

    out: dict[str, object] = {
        "amplitude": PARAM_DEFAULTS["amplitude"],
        "repetition": PARAM_DEFAULTS["repetition"],
        "tempo": PARAM_DEFAULTS["tempo"],
        "sharpness": PARAM_DEFAULTS["sharpness"],
        "active_joints": list(PARAM_DEFAULTS["active_joints"]),
    }

    if raw.get("amplitude") is not None:
        out["amplitude"] = _parse_int_param(raw["amplitude"], LEGACY_AMPLITUDE, 50, 100, "amplitude")
    if raw.get("repetition") is not None:
        out["repetition"] = _parse_int_param(raw["repetition"], LEGACY_REPETITION, 2, 16, "repetition")
    if raw.get("sharpness") is not None:
        out["sharpness"] = _parse_int_param(raw["sharpness"], LEGACY_SHARPNESS, 0, 100, "sharpness")
    if raw.get("tempo") is not None:
        t = str(raw["tempo"]).strip().lower()
        if t not in TEMPO_OPTIONS:
            raise Problem("自定义参数 tempo 取值无效")
        out["tempo"] = t

    if raw.get("active_joints") is not None:
        aj = raw["active_joints"]
        if not isinstance(aj, list):
            raise Problem("参与自由度须为数组")
        cleaned: list[int] = []
        for item in aj:
            if isinstance(item, bool) or not isinstance(item, int) or item not in (0, 1, 2, 3):
                raise Problem("自由度索引须为 0～3 的整数")
            if item not in cleaned:
                cleaned.append(item)
        if not cleaned:
            raise Problem("请至少选择一个参与舞蹈的自由度")
        out["active_joints"] = sorted(cleaned)
    elif raw.get("focus") is not None:
        # Backward compatibility for legacy focus presets
        f = str(raw["focus"]).strip().lower()
        if f not in ("balanced", "arms", "head_waist"):
            raise Problem("自定义参数 focus 取值无效")
        out["focus"] = f

    return out


def describe_custom_params(params: dict[str, object], role: str = "") -> str:
    p = normalize_custom_params(params)
    aj = p["active_joints"]
    if role:
        labels = joint_labels_for_role(role)
        dof_text = "、".join(labels[i] for i in aj)
    else:
        dof_text = "全部4轴" if len(aj) == 4 else f"自由度{','.join(str(i + 1) for i in aj)}"
    return (
        f"幅度 {p['amplitude']}% · "
        f"重复 {p['repetition']}拍 · "
        f"节奏 {TEMPO_LABELS[p['tempo']]} · "
        f"质感 {p['sharpness']}% · "
        f"部位 {dof_text}"
    )


def _blend(a: tuple[float, ...], b: tuple[float, ...], t: float) -> tuple[float, ...]:
    t = max(0.0, min(1.0, t))
    return tuple(x + (y - x) * t for x, y in zip(a, b))


from .motion_v5 import generated


@generated
def generate_custom_choreo_motion(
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

    params = normalize_custom_params(style.get("custom_params"))
    analysis = _analysis if _analysis is not None else analyze_beats(path, duration_ms, start_ms=start_ms, include_features=True)
    rig = _role_rig(norm_role)
    cat = rig["cat"]
    stand = tuple(float(v) for v in rig["stand"])
    stand_full = rig["stand_full"]
    limits_4 = rig["limits"][:4]
    max_vels = rig["max_vels"]
    bank = _role_choreo_bank(norm_role, rig)

    active_set = set(params["active_joints"])
    active_list = sorted(active_set)
    # Legacy focus support when active_joints was not explicitly restricted
    focus = params.get("focus")

    # 1. Continuous amplitude slider (50%..100%)
    amp = min(1.0, (float(params["amplitude"]) / 100.0) * float(style.get("amplitude", 1.0)))

    # Precompute canonical travel levels per joint so any 1/2/3-DOF subset locks onto every beat cleanly
    joint_levels: list[dict[str, float]] = []
    joint_spans: list[float] = []
    for j in range(4):
        lo, hi = float(limits_4[j][0]), float(limits_4[j][1])
        st = stand[j]
        # Avoid holding Lotso's eye (j=1) shut for long: keep lower bound gentle
        if norm_role == "lotso" and j == 1:
            lo = max(lo, 130.0)
        up_room = hi - st
        dn_room = st - lo
        span = max(1.0, hi - lo)
        if up_room >= span * 0.25 and dn_room >= span * 0.25:
            # Bidirectional joint (e.g. waist/head/tail): full span hi <-> lo with neutral center M
            joint_levels.append({
                "A": hi,
                "B": lo,
                "M": st,
                "A_mid": st + 0.65 * (hi - st),
                "B_mid": st + 0.65 * (lo - st),
            })
            joint_spans.append(span)
        else:
            # Unidirectional joint (e.g. arm starting at rest): full span far <-> stand
            far = hi if up_room >= dn_room else lo
            joint_levels.append({
                "A": far,
                "B": st,
                "M": st + 0.45 * (far - st),
                "A_mid": st + 0.72 * (far - st),
                "B_mid": st + 0.15 * (far - st),
            })
            joint_spans.append(max(1.0, abs(far - st)))

    def _scale_joint(j: int, raw_val: float, eff: float) -> int:
        val = stand[j] + eff * (raw_val - stand[j])
        return max(limits_4[j][0], min(limits_4[j][1], int(round(val))))

    def build_sub_dof_target(step_levels: tuple[str, ...], local_amp: float, prev_pose: tuple[int, ...]) -> tuple[int, ...]:
        eff = min(1.0, amp * local_amp)
        out = [int(round(stand[j])) for j in range(4)]
        for j, lvl in zip(active_list, step_levels):
            out[j] = _scale_joint(j, joint_levels[j][lvl], eff)
        # Beat-lock guard: guarantee every beat produces a clear, visible hit from prev_pose
        # (prevents flat holds across motif/section boundaries).
        max_span = max(joint_spans[j] for j in active_list)
        min_beat_delta = max(10, int(round(0.25 * eff * max_span)))
        max_delta = max(abs(out[j] - prev_pose[j]) for j in active_list)
        if max_delta < min_beat_delta:
            for j in active_list:
                pa = _scale_joint(j, joint_levels[j]["A"], eff)
                pb = _scale_joint(j, joint_levels[j]["B"], eff)
                out[j] = pa if abs(pa - prev_pose[j]) >= abs(pb - prev_pose[j]) else pb
        return tuple(out)

    def mask_and_scale(pose4: tuple[float, ...], local_amp: float, prev_pose: tuple[int, ...]) -> tuple[int, ...]:
        eff = min(1.0, amp * local_amp)
        out = [int(round(stand[j])) for j in range(4)]
        for j in active_list:
            out[j] = _scale_joint(j, pose4[j], eff)
        max_delta = max(abs(out[j] - prev_pose[j]) for j in active_list)
        if max_delta < 8:
            for j in active_list:
                pa = _scale_joint(j, joint_levels[j]["A"], eff)
                pb = _scale_joint(j, joint_levels[j]["B"], eff)
                out[j] = pa if abs(pa - prev_pose[j]) >= abs(pb - prev_pose[j]) else pb
        return tuple(out)

    pose_map = {
        **bank,
        "half_both": _blend(stand, bank["full_pose"], 0.52),
    }

    use_sub_dof = len(active_list) < 4
    if len(active_list) == 1:
        sub_verse_motifs = [
            (("A",), ("B",)),
            (("A_mid",), ("B",), ("A",), ("B",)),
            (("A",), ("M",), ("A",), ("B",)),
            (("A",), ("B",), ("A_mid",), ("B",)),
        ]
        sub_chorus_motifs = [
            (("A",), ("B",)),
            (("A",), ("B",), ("A",), ("M",)),
            (("A",), ("M",), ("B",), ("A",)),
            (("A",), ("B",)),
        ]
    elif len(active_list) == 2:
        sub_verse_motifs = [
            (("A", "B"), ("B", "A")),
            (("A", "B"), ("B", "B"), ("B", "A"), ("B", "B")),
            (("A", "A"), ("B", "B")),
            (("A", "B"), ("B", "A"), ("A", "A"), ("B", "B")),
        ]
        sub_chorus_motifs = [
            (("A", "A"), ("B", "B")),
            (("A", "B"), ("B", "A"), ("A", "A"), ("B", "B")),
            (("A", "A"), ("M", "A"), ("A", "M"), ("B", "B")),
            (("A", "A_mid"), ("B", "A"), ("A_mid", "B"), ("A", "A")),
        ]
    elif len(active_list) == 3:
        sub_verse_motifs = [
            (("A", "B", "B"), ("B", "A", "B"), ("B", "B", "A"), ("B", "B", "B")),
            (("A", "B", "A"), ("B", "A", "B")),
            (("A", "A", "B"), ("B", "B", "A")),
            (("A", "B", "A_mid"), ("B", "A", "B"), ("A", "A", "A"), ("B", "B", "B")),
        ]
        sub_chorus_motifs = [
            (("A", "A", "A"), ("B", "B", "B")),
            (("A", "B", "A"), ("B", "A", "B"), ("A", "A", "A"), ("B", "B", "B")),
            (("A", "A", "B"), ("B", "A", "A"), ("A", "B", "A"), ("B", "B", "B")),
            (("A", "A", "A"), ("M", "M", "B"), ("A", "B", "A"), ("B", "B", "B")),
        ]
    else:
        sub_verse_motifs = []
        sub_chorus_motifs = []

    if focus == "arms":
        verse_motifs = [("left_arm", "half_both"), ("right_arm", "half_both"), ("left_arm", "right_arm"), ("full_pose", "half_both")]
        chorus_motifs = [("full_pose", "low_slam"), ("left_arm", "full_pose", "right_arm", "half_both"), ("stagger_l", "stagger_r"), ("full_pose", "half_both", "full_pose", "low_slam")]
    elif focus == "head_waist":
        verse_motifs = [("head_down", "head_up"), ("stagger_l", "stagger_r"), ("head_down", "left_arm"), ("head_down", "right_arm")]
        chorus_motifs = [("stagger_l", "head_up", "stagger_r", "head_down"), ("head_down", "head_up"), ("left_arm", "right_arm"), ("stagger_l", "head_down", "stagger_r", "head_up")]
    else:
        verse_motifs = [
            ("left_arm", "head_down"),
            ("right_arm", "head_down"),
            ("stagger_l", "stagger_r"),
            ("left_arm", "head_up", "right_arm", "head_down"),
        ]
        chorus_motifs = [
            ("low_slam", "full_pose"),
            ("stagger_l", "full_pose", "stagger_r", "low_slam"),
            ("left_arm", "right_arm", "full_pose", "half_both"),
            ("full_pose", "half_both"),
        ]

    # 2. Tempo (3-step beat-locked density)
    beats = analysis.get("beats") or []
    bpm = float(analysis.get("bpm") or 0.0)
    offset_s = style.get("sync_offset_ms", 0) / 1000.0
    if params["tempo"] == "calm":
        pace = 2
    elif params["tempo"] == "energetic":
        pace = 1
    else:
        pace = 2 if (style.get("pace") == "half" or bpm > 155.0) else 1

    stand_4 = tuple(int(round(v)) for v in stand)
    steady_ticks = min(8, max(4, total_ticks // 20))
    steps: list[tuple[tuple[int, ...], int, int]] = [(stand_4, steady_ticks, 0)]
    cur_tick = steady_ticks
    cur_pose = stand_4

    beat_ticks: list[int] = []
    min_gap_ticks = 4 if params["tempo"] == "energetic" else (8 if params["tempo"] == "calm" else 5)
    if analysis.get("reliable") and len(beats) >= 2:
        for i in range(0, len(beats), pace):
            tk = int(round((beats[i] + offset_s) / 0.05))
            if tk >= cur_tick + min_gap_ticks and tk <= total_ticks - 12:
                if not beat_ticks or tk - beat_ticks[-1] >= min_gap_ticks:
                    beat_ticks.append(tk)
    else:
        fallback_step = 18 if params["tempo"] == "calm" else (8 if params["tempo"] == "energetic" else 12)
        tk = cur_tick + fallback_step
        while tk <= total_ticks - 12:
            beat_ticks.append(tk)
            tk += fallback_step

    phrases = segment_phrases(analysis, duration_ms, beats_per_phrase=8)
    beat_ticks = include_section_entrances(beat_ticks, phrases, offset_s, cur_tick, total_ticks)

    def section_at(t_s: float) -> str:
        return phrase_at(phrases, t_s)["section"]

    if params["tempo"] == "energetic" and len(beat_ticks) >= 4:
        enriched: list[int] = []
        for idx, tk in enumerate(beat_ticks):
            enriched.append(tk)
            if idx + 1 < len(beat_ticks):
                nxt = beat_ticks[idx + 1]
                mid = (tk + nxt) // 2
                if (nxt - tk) >= 10 and section_at(tk * 0.05 - offset_s) == "chorus":
                    enriched.append(mid)
        beat_ticks = enriched

    # 3. Continuous repetition slider (2..16 beats per motif)
    motif_hold_beats = max(2, int(params["repetition"]))

    # 4. Continuous sharpness slider (0% smooth -> 88% glide, 100% punchy -> 42% glide)
    sharp_f = float(params["sharpness"]) / 100.0
    glide_ratio = 0.88 - 0.46 * sharp_f
    vel_margin = 34.0 - 20.0 * sharp_f

    gate = make_energy_gate(analysis)

    pattern_origin = 0
    last_change = None
    for idx, target_tick in enumerate(beat_ticks):
        if target_tick <= cur_tick:
            continue
        t_s = target_tick * 0.05 - offset_s
        eg = gate(t_s)
        if eg <= 0.0:
            if cur_pose != stand_4:
                cur_pose = append_arrival_move(steps, stand_4, target_tick - cur_tick, move_ticks=min(12, target_tick - cur_tick), max_velocities=max_vels)
                cur_tick = target_tick
            continue

        phrase = phrase_at(phrases, t_s)
        if phrase.get("boundary_origin") == "spectral_change" and phrase["index"] != last_change:
            pattern_origin, last_change = idx, phrase["index"]
        beat_index = idx - pattern_origin
        sec = section_at(t_s)
        local_amp = (1.00 if sec == "chorus" else 0.90) * (0.88 + 0.12 * eg)
        if use_sub_dof:
            sub_pool = sub_chorus_motifs if sec == "chorus" else sub_verse_motifs
            motif_idx = (beat_index // motif_hold_beats) % len(sub_pool)
            sub_pat = sub_pool[motif_idx]
            step_levels = sub_pat[beat_index % len(sub_pat)]
            raw_target = build_sub_dof_target(step_levels, local_amp=local_amp, prev_pose=cur_pose)
        else:
            pool = chorus_motifs if sec == "chorus" else verse_motifs
            motif_idx = (beat_index // motif_hold_beats) % len(pool)
            pat = pool[motif_idx]
            key = pat[beat_index % len(pat)]
            raw_target = mask_and_scale(pose_map[key], local_amp=local_amp, prev_pose=cur_pose)
        gap = target_tick - cur_tick
        min_safe = max(
            3,
            max(int(abs(raw_target[j] - cur_pose[j]) / max(1.0, (max_vels[j] - vel_margin) * 0.05)) + 1 for j in range(4)),
        )
        desired_move = max(min_safe, int(round(gap * glide_ratio)))
        if desired_move > gap:
            dt = gap * 0.05
            safe_scale = 1.0
            for j in range(4):
                diff = abs(raw_target[j] - cur_pose[j])
                max_diff = max(1.0, (max_vels[j] - vel_margin) * dt)
                if diff > max_diff:
                    safe_scale = min(safe_scale, max_diff / diff)
            target = tuple(
                stand_4[j] if j not in active_set else max(limits_4[j][0], min(limits_4[j][1], int(round(cur_pose[j] + safe_scale * (raw_target[j] - cur_pose[j])))))
                for j in range(4)
            )
            move_ticks = gap
        else:
            target = raw_target
            move_ticks = desired_move

        target = append_arrival_move(steps, target, gap, move_ticks=move_ticks, max_velocities=max_vels)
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

    definition = next((a for a in algorithms() if a["id"] == style["algorithm"]), {"name": "自定义组合", "version": "1.0.0"})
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
        custom_params=params,
        custom_params_summary=describe_custom_params(params, norm_role),
        settings=style,
        audio_sha256=hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else "",
        bpm=round(bpm, 2),
        beat_confidence=analysis.get("confidence", 0.0),
        beat_count=len(beat_ticks),
        **arrival_diagnostics(full_steps, beat_ticks),
        frames=len(full_steps),
        bytes=len(raw_bytes),
    )
    return raw_bytes, checked
