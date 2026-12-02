"""Variable-tempo beat & vocal-transition dance generator for all six dolls."""
from __future__ import annotations

import hashlib
import math
from pathlib import Path

from .arranged_motion import _role_rig
from .beat_dance import MAX_FRAMES, analyze_beats, append_hold_move, make_energy_gate
from .motion_library import algorithms
from .woody_speech_motion import NO_AUDIO_CODE, TICK_MS, _serialize_frame, _validate

ENGINE = "dynamic_tempo_v2"


def _median(vals: list[float]) -> float:
    s = sorted(vals)
    return s[len(s) // 2] if s else 0.0


def _refine_boundaries(zones: list[dict], analysis: dict) -> list[dict]:
    """Refine coarse density changes using centred 200ms spectral windows.

    Four tracked beats do not establish downbeat phase. Only snap a detected
    change to an actual nearby beat (<=150ms), never to an arbitrary bar index.
    """
    rms = analysis.get("rms_envelope") or []
    feats = analysis.get("timbre_features") or []
    if not rms or not feats:
        return zones
    hop_s = (analysis.get("analysis_hop_ms") or 20) / 1000.0
    n = min(len(rms), len(feats))
    width = max(1, round(0.2 / hop_s))
    sustain = max(width, round(0.4 / hop_s))
    dim = len(feats[0])
    prefix = [[0.0] for _ in range(dim)]
    rms_prefix = [0.0]
    for row, value in zip(feats, rms):
        rms_prefix.append(rms_prefix[-1] + value)
        for d in range(dim):
            prefix[d].append(prefix[d][-1] + row[d])
    def mean(values, lo, hi):
        return (values[hi] - values[lo]) / max(1, hi - lo)
    beats = analysis.get("beats") or []
    for index in range(1, len(zones)):
        left, right = zones[index - 1], zones[index]
        coarse = right["start_s"]
        lo_s = max(left["start_s"] + 0.4, coarse - 1.0)
        hi_s = min(right["end_s"] - 0.4, coarse + 1.0)
        best = None
        for at in range(max(sustain, math.ceil(lo_s / hop_s)), min(n - sustain, math.floor(hi_s / hop_s)) + 1):
            before = mean(rms_prefix, at - sustain, at)
            after = mean(rms_prefix, at, at + sustain)
            rising = right["rate"] > left["rate"]
            ratio = (after + 1e-6) / (before + 1e-6) if rising else (before + 1e-6) / (after + 1e-6)
            novelty = math.sqrt(sum((mean(v, at, at + width) - mean(v, at - width, at)) ** 2 for v in prefix))
            # Require a sustained change in the expected direction. A single
            # drum transient must not drag a section boundary onto itself.
            near_before = mean(rms_prefix, at - width, at)
            near_after = mean(rms_prefix, at, at + width)
            far_before = mean(rms_prefix, at - sustain, at - width)
            far_after = mean(rms_prefix, at + width, at + sustain)
            near_ratio = (near_after + 1e-6) / (near_before + 1e-6) if rising else (near_before + 1e-6) / (near_after + 1e-6)
            far_ratio = (far_after + 1e-6) / (far_before + 1e-6) if rising else (far_before + 1e-6) / (far_after + 1e-6)
            if ratio < 1.15 or min(near_ratio, far_ratio) < 1.10 or novelty < 0.35:
                continue
            score = novelty * min(3.0, ratio)
            if best is None or score > best[0]:
                best = (score, at * hop_s)
        detected = best[1] if best else coarse
        boundary = detected
        if beats:
            nearest = min(beats, key=lambda t: abs(t - detected))
            if abs(nearest - detected) <= 0.15 and lo_s <= nearest <= hi_s:
                boundary = nearest
        if not left["start_s"] < boundary < right["end_s"]:
            continue
        left["end_s"] = right["start_s"] = boundary
        right.update(detected_start_s=round(detected, 3), coarse_start_s=round(coarse, 3),
                     boundary_origin="spectral_change" if best else "density_window")
    return zones


def segment_tempo_zones(analysis: dict, duration_ms: int) -> list[dict]:
    """Detect variable-tempo zones (0.5x / 1.0x / 2.0x) from RMS, timbre novelty, and vocal band lift."""
    rms = analysis.get("rms_envelope") or []
    feats = analysis.get("timbre_features") or []
    hop_ms = int(analysis.get("analysis_hop_ms") or 20)
    dur_s = duration_ms / 1000.0
    if not rms or not feats:
        return [{"start_s": 0.0, "end_s": dur_s, "rate": 1.0, "reason": "fallback"}]

    pos_rms = [v for v in rms if v > 0.001]
    med_rms = max(1e-6, _median(pos_rms))
    dim = len(feats[0])
    vocal_idx = [i for i in (3, 4, 5) if i < dim]
    vocal_series = [sum(row[i] for i in vocal_idx) / max(1, len(vocal_idx)) for row in feats]
    med_vocal = max(1e-6, _median([v for v in vocal_series if v > 0.01]))

    # Use 1s windows with 0.5s overlap for faster reactivity
    win_s = 1.0
    hop_step = max(1, int(round(0.5 * 1000 / hop_ms)))  # 0.5s step (50% overlap)
    full_step = max(1, int(round(win_s * 1000 / hop_ms)))
    n = len(rms)
    windows = []
    for i_start in range(0, n, hop_step):
        i0 = i_start
        i1 = min(n, i0 + full_step)
        t0 = i0 * hop_ms / 1000.0
        t1 = min(dur_s, i1 * hop_ms / 1000.0)
        r_ratio = (sum(rms[i0:i1]) / max(1, i1 - i0)) / med_rms
        v_ratio = (sum(vocal_series[i0:i1]) / max(1, i1 - i0)) / med_vocal
        p0 = max(0, i0 - full_step)
        nov = 0.0
        if i0 > p0 and i1 > i0:
            m_prev = [sum(feats[k][d] for k in range(p0, i0)) / (i0 - p0) for d in range(dim)]
            m_cur = [sum(feats[k][d] for k in range(i0, i1)) / (i1 - i0) for d in range(dim)]
            nov = math.sqrt(sum((m_cur[d] - m_prev[d]) ** 2 for d in range(dim)))
        windows.append({"t0": t0, "t1": t1, "rms": r_ratio, "vocal": v_ratio, "nov": nov})

    # Classify each window with hysteresis & minimum dwell to prevent chatter
    raw_rates: list[tuple[float, float, float, str]] = []
    in_climax = False
    for idx, w in enumerate(windows):
        if w["t0"] >= max(0.0, dur_s - 3.0) or w["rms"] < 0.45:
            rate, reason = 0.5, "intro_or_outro"
            in_climax = False
        elif (w["rms"] >= 1.12 and (w["nov"] >= 0.85 or w["vocal"] >= 1.14)) or (in_climax and w["rms"] >= 1.04):
            rate, reason = 2.0, "vocal_climax_2x"
            in_climax = True
        elif w["rms"] < 0.94:
            rate, reason = 0.5, "verse_half_0.5x"
            in_climax = False
        else:
            rate, reason = 1.0, "groove_1x"
            in_climax = False
        raw_rates.append((w["t0"], w["t1"], rate, reason))

    # Each overlapping window labels its hop interval, not its full 1s
    # support. Using the previous window's end adds a spurious 0.5s delay.
    merged: list[dict] = []
    for index, (t0, _t1, rate, reason) in enumerate(raw_rates):
        end = raw_rates[index + 1][0] if index + 1 < len(raw_rates) else dur_s
        if merged and merged[-1]["rate"] == rate:
            merged[-1]["end_s"] = end
        else:
            merged.append({"start_s": t0, "end_s": end, "rate": rate, "reason": reason})

    # Remove brief classification chatter before locating precise boundaries.
    cleaned: list[dict] = []
    for z in merged:
        if cleaned and z["end_s"] - z["start_s"] < 1.5 and z["end_s"] < dur_s - 0.5:
            cleaned[-1]["end_s"] = z["end_s"]
        elif cleaned and cleaned[-1]["rate"] == z["rate"]:
            cleaned[-1]["end_s"] = z["end_s"]
        else:
            cleaned.append(dict(z))
    return _refine_boundaries(cleaned, analysis)


def _build_beat_events(beats: list[float], zones: list[dict], dur_s: float) -> list[tuple[float, float]]:
    """Keep every zone entrance, including changes on a skipped half-rate beat."""
    if len(beats) < 2:
        return []
    events: dict[float, float] = {}
    for zone in zones:
        start, end, rate = zone["start_s"], zone["end_s"], zone["rate"]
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


def generate_dynamic_tempo_motion(
    path: str | Path,
    duration_ms: int,
    style: dict,
    *,
    start_ms: int = 0,
    audio_code: int = NO_AUDIO_CODE,
    role: str = "buzz",
    _analysis: dict | None = None,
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

    analysis = _analysis if _analysis is not None else analyze_beats(path, duration_ms, include_features=True)
    zones = segment_tempo_zones(analysis, duration_ms)
    rig = _role_rig(norm_role)
    cat = rig["cat"]
    stand = rig["stand"]
    stand_full = rig["stand_full"]
    limits_4 = rig["limits"][:4]
    max_vels = tuple(min(220.0, max(1.0, v - 20.0)) for v in rig["max_vels"])

    strength = {"gentle": 0.70, "natural": 1.00, "intense": 1.15}[style["intensity"]] * style["amplitude"]
    lyrical_octave = analysis.get("tempo_prominence", 1.0) < 0.25 and analysis.get("bpm", 0.0) > 135
    if style.get("pace") == "half" or lyrical_octave:
        zones = [{**z, "rate": max(0.5, z["rate"] * 0.5)} for z in zones]
        if lyrical_octave:
            strength *= 0.85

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
    previous_rate = None
    beat_hits = []

    for idx, (t_sec, rate) in enumerate(events):
        requested_ms = (t_sec + offset_s) * 1000
        tk = int(round(requested_ms / TICK_MS))
        if tk > total_ticks - 4 or tk <= cur_tick + 3:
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
        if rate >= 1.99:
            # Switch hand combination every 10 fast beats (~4-5 cycles)
            pat = patterns_2x[(fast_step // 10) % len(patterns_2x)]
            raw_target = pat[(fast_step % 10) % len(pat)]
            fast_step += 1
            amp = min(1.15, strength) * eg
        elif rate <= 0.51:
            raw_target = sequence_half[half_step % len(sequence_half)]
            half_step += 1
            amp = min(1.10, strength) * eg
        else:
            pat = patterns_1x[(mid_step // 8) % len(patterns_1x)]
            raw_target = pat[(mid_step % 8) % len(pat)]
            mid_step += 1
            amp = min(1.12, strength) * eg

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
        audio_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        analysis_scope="whole_track",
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
