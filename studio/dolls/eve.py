"""EVE (MINI-EVE) isolated motion & s4 chest-light choreography module."""
from __future__ import annotations

import math
import struct
import subprocess
from pathlib import Path

from ._common import dispatch_music_algorithm

ROLE = "eve"
DOLL_ID = "MINI-EVE"
JOINT_LABELS = ("左臂", "右臂", "俯仰", "转体")
HAS_CHEST_LIGHT_S4 = True

EVE_STAND = (170, 170, 50, 95)
# Exact physical & catalog-validated limits and max angular velocities (deg/sec) for MINI-EVE
EVE_LIMITS = ((20, 170), (10, 170), (40, 140), (10, 160))
EVE_VELOCITIES = (640.0, 533.0, 533.0, 480.0)

# Quiet / calm floating poses: LARGE graceful amplitude, slow continuous glide (s4 = 0)
_CALM_POSES = (
    (38, 130, 120, 28),   # 左翼高展、左转仰望
    (130, 38, 120, 158),  # 右翼高展、右转仰望
    (30, 30, 132, 95),    # 双翼大开高举
    (155, 50, 48, 35),    # 左低右展、俯身左望
    (50, 155, 48, 155),   # 右低左展、俯身右望
    (45, 45, 55, 95),     # 双翼前舒展低伏
)

# Mid / groove_slow & buildup poses: expressive wide sweeps with clear rhythm (s4 = 0 or pulse)
_MID_POSES = (
    (28, 118, 124, 34),   # 左翼大展上扬
    (118, 28, 124, 154),  # 右翼大展上扬
    (36, 36, 128, 95),    # 双翼高抬蓄势
    (140, 40, 58, 42),    # 左侧俯倾回拉
    (40, 140, 58, 148),   # 右侧俯倾回拉
    (26, 26, 116, 95),    # 双臂展开定势
)

# High-impact contrast poses: huge amplitude within [20..170, 10..170, 40..140, 10..160] (s4 = 1)
_IMPACT_POSES = (
    (20, 14, 134, 95),    # 双臂爆举昂首
    (20, 72, 128, 20),    # 左旋展翅冲击
    (72, 14, 128, 158),   # 右旋展翅冲击
    (24, 18, 42, 156),    # 俯冲右压爆发
    (20, 14, 136, 30),    # 昂首左冲爆发
    (20, 132, 120, 24),   # 左拳强击
    (132, 14, 120, 158),  # 右拳强击
    (22, 20, 132, 95),    # 对称全开定格
)


def _clamp_eve_pose(pose: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    return tuple(
        max(lo, min(hi, int(round(v))))
        for v, (lo, hi) in zip(pose, EVE_LIMITS)
    )  # type: ignore[return-value]


def _pack_eve_frame(
    pose: tuple[int, int, int, int],
    s4: int,
    speed: int,
    delay: int = 0,
    audio_code: int = 0xFCFC,
) -> bytes:
    row = bytearray(59)
    p = _clamp_eve_pose(pose)
    row[7], row[8], row[9], row[10] = p[0], p[1], p[2], p[3]
    row[11] = 1 if s4 else 0
    row[55] = max(1, min(199, int(speed)))
    row[56] = max(0, min(255, int(delay)))
    row[57:59] = int(audio_code & 0xFFFF).to_bytes(2, "little")
    return bytes(row)


def _emit_ticks(
    frames: list[bytes],
    pose: tuple[int, int, int, int],
    s4: int,
    ticks: int,
    *,
    prefer_hold: bool = False,
    audio_code: int = 0xFCFC,
) -> None:
    """Emit one or more valid 59-byte frames summing to exactly `ticks` (50ms each)."""
    rem = max(1, int(ticks))
    while rem > 0:
        if prefer_hold and rem > 36:
            sp = min(32, rem)
            left = rem - sp
            dl = min(255, left // 2)
            consumed = sp + 2 * dl
            frames.append(_pack_eve_frame(pose, s4, sp, dl, audio_code))
            rem -= consumed
        else:
            sp = min(199, rem)
            frames.append(_pack_eve_frame(pose, s4, sp, 0, audio_code))
            rem -= sp


def _rms_50ms_envelope(audio_path: str | Path | None, total_ticks: int) -> list[float]:
    if not audio_path or not Path(audio_path).is_file():
        return [0.1] * total_ticks
    raw = subprocess.run(
        [
            "ffmpeg", "-v", "error", "-nostdin",
            "-i", str(audio_path),
            "-ac", "1", "-ar", "16000", "-f", "s16le", "-",
        ],
        capture_output=True,
        check=True,
        timeout=90,
    ).stdout
    n_samples = len(raw) // 2
    if n_samples <= 0:
        return [0.1] * total_ticks
    samples = struct.unpack(f"<{n_samples}h", raw[: n_samples * 2])
    hop = 800  # 50ms at 16kHz
    env: list[float] = []
    for t in range(total_ticks):
        lo = t * hop
        hi = min(n_samples, lo + hop)
        if lo >= hi:
            env.append(0.0)
            continue
        acc = 0.0
        for s in samples[lo:hi]:
            v = s / 32768.0
            acc += v * v
        env.append(math.sqrt(acc / (hi - lo)))
    return env


def _percentile(sorted_vals: list[float], q: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = min(len(sorted_vals) - 1, max(0, int(round((len(sorted_vals) - 1) * q))))
    return sorted_vals[idx]


from ..motion_v5 import generated


@generated
def generate_eve_impact_contrast(
    audio_path: str | Path | None,
    duration_ms: int,
    style: dict,
    *,
    start_ms: int = 0,
    audio_code: int = 0xFCFC,
) -> tuple[bytes, dict]:
    """EVE-exclusive Pyramid Single-Peak + Breath-Cut Freeze/Slam algorithm.

    1. Amplitude & speed decoupled: loud low-freq pads stay wide (95-100% amplitude) & slow.
    2. Strict 5-tier Pyramid (Scheme A):
       - Tier 1 (静谧呼吸): 2.8s~3.5s ultra-slow glide, s4=0
       - Tier 2 (大气慢滑): 1.9s~2.4s wide majestic slow glide, s4=0
       - Tier 3 (稳健推进): 1.2s~1.6s steady propulsion, s4=0
       - Tier 4 (次高潮/蓄力递进): 70% restrained wave (0.75s~1.0s) or progressive ramp (1.3s->0.55s)
       - Tier 5 (终极高潮): single true final climax -> 0.20s~0.35s explosive strikes + s4 strobe
    3. Micro Breath-Cut (Expression A):
       - During short silence cuts, freeze motionless in current pose with s4=0;
       - On exact re-entry downbeat tick, snap in 200-250ms to full-contrast pose with s4=1!
    """
    from ..audio_sections import analyze_ranked_sections

    total_ticks = max(10, int(round(max(500, int(duration_ms)) / 50.0)))
    amp = max(0.4, min(1.2, float(style.get("amplitude", 1.0))))
    ac = audio_code if audio_code else 0xFCFC

    analysis = analyze_ranked_sections(audio_path, duration_ms)
    sections = analysis["sections"]
    breath_cuts = analysis["breath_cuts"]
    env = analysis["rms"]
    mh_flux = analysis["mh_flux"]
    s_flux = sorted(mh_flux)
    s_env = sorted(env)
    flux_trigger = max(_percentile(s_flux, 0.84), _percentile(s_env, 0.90) * 0.14, 0.012)

    def scale_pose(pose: tuple[int, int, int, int], gain: float) -> tuple[int, int, int, int]:
        return _clamp_eve_pose(tuple(
            EVE_STAND[idx] + (pose[idx] - EVE_STAND[idx]) * gain
            for idx in range(4)
        ))  # type: ignore[arg-type]

    frames: list[bytes] = []
    last_pose: tuple[int, int, int, int] = EVE_STAND
    calm_idx = 0
    mid_idx = 0
    impact_idx = 0
    tier_counts = {1: 0, 2: 0, 3: 0, 4: 0, 5: 0}
    executed_freezes = 0

    def emit_pose(pose: tuple[int, int, int, int], s4: int, ticks: int, *, prefer_hold: bool = False) -> None:
        nonlocal last_pose
        if ticks <= 0:
            return
        p = _clamp_eve_pose(pose)
        # Ensure joint angular velocity never exceeds physical/editor limit even on fastest 4-5 tick strikes
        req_ticks = max(
            1,
            max(math.ceil(abs(p[j] - last_pose[j]) * 20.0 / (EVE_VELOCITIES[j] - 0.5)) for j in range(4)),
        )
        if req_ticks > ticks:
            # Blend target along direction from last_pose so it hits maximum physical speed within `ticks`!
            ratio = max(0.15, (ticks - 0.05) / req_ticks)
            p = _clamp_eve_pose(tuple(
                last_pose[j] + (p[j] - last_pose[j]) * ratio
                for j in range(4)
            ))  # type: ignore[arg-type]
        _emit_ticks(frames, p, s4, ticks, prefer_hold=prefer_hold, audio_code=ac)
        last_pose = p

    def pick_contrast_impact(gain: float) -> tuple[int, int, int, int]:
        """Pick an impact pose guaranteed to contrast strongly against `last_pose`."""
        nonlocal impact_idx
        best_p = scale_pose(_IMPACT_POSES[impact_idx % len(_IMPACT_POSES)], gain)
        best_dist = -1
        for offset in range(min(4, len(_IMPACT_POSES))):
            cand = scale_pose(_IMPACT_POSES[(impact_idx + offset) % len(_IMPACT_POSES)], gain)
            dist = sum(abs(cand[j] - last_pose[j]) for j in range(4))
            if dist > best_dist:
                best_dist = dist
                best_p = cand
                best_off = offset
        impact_idx += best_off + 1
        return best_p

    # Reserve final 12 ticks (0.6s) to return smoothly to standing pose
    tail_ticks = min(12, max(4, total_ticks // 10))
    body_limit = max(1, total_ticks - tail_ticks)

    # Filter valid breath cuts within body_limit (only active outside quiet Tier 1 intros/outros)
    tier_at_tick = [1] * total_ticks
    for sec in sections:
        for t in range(max(0, int(sec["start_tick"])), min(total_ticks, int(sec["end_tick"]))):
            tier_at_tick[t] = int(sec["tier"])

    active_cuts = [
        c for c in breath_cuts
        if 10 <= int(c["start_tick"]) < int(c["attack_tick"]) <= body_limit - 5
        and (tier_at_tick[int(c["start_tick"])] >= 3 or tier_at_tick[min(total_ticks - 1, int(c["attack_tick"]))] >= 4)
    ]

    def next_cut_in_window(pos: int, win_end: int) -> dict | None:
        for c in active_cuts:
            st_t = int(c["start_tick"])
            at_t = int(c["attack_tick"])
            if pos <= st_t < win_end and at_t <= body_limit:
                return c
        return None

    cursor = 0
    for sec_i, sec in enumerate(sections):
        if cursor >= body_limit:
            break
        s0 = max(cursor, int(sec["start_tick"]))
        s1 = min(body_limit, int(sec["end_tick"]))
        if s1 <= s0:
            continue

        tier = int(sec["tier"])
        next_tier = int(sections[sec_i + 1]["tier"]) if sec_i + 1 < len(sections) else tier
        tier_counts[tier] = tier_counts.get(tier, 0) + 1
        sec_amp = min(1.10, amp * float(sec.get("amp_gain", 1.0)))
        span_total = max(1, s1 - s0)

        if tier in (1, 2):
            # === TIER 1 (静谧呼吸 2.8-3.4s) & TIER 2 (大气慢滑 1.9-2.4s): wide & slow, s4=0 ===
            pos = s0
            while pos < s1:
                # Check if a pre-drop breath cut starts near the end of this section (leading into Tier 4/5)
                cut = next_cut_in_window(pos, s1)
                seg_goal = int(cut["start_tick"]) if cut else s1
                rem = seg_goal - pos
                while rem > 0:
                    base_a, base_b = (58, 68) if tier == 1 else (38, 46)
                    step = base_a if calm_idx % 2 == 0 else base_b
                    if rem <= int(step * 1.35):
                        step = rem
                    pose_pool = _CALM_POSES if tier == 1 else (_CALM_POSES if calm_idx % 2 == 0 else _MID_POSES)
                    pose = scale_pose(pose_pool[calm_idx % len(pose_pool)], min(1.0, sec_amp))
                    emit_pose(pose, 0, step, prefer_hold=False)
                    calm_idx += 1
                    rem -= step
                pos = seg_goal
                if cut:
                    # Expression A: Freeze motionless + s4=0 during breath valley, then slam at attack_tick!
                    freeze_len = int(cut["attack_tick"]) - pos
                    emit_pose(last_pose, 0, freeze_len, prefer_hold=True)
                    executed_freezes += 1
                    pos = int(cut["attack_tick"])
                    slam_ticks = min(5, max(1, body_limit - pos))
                    if slam_ticks > 0:
                        emit_pose(pick_contrast_impact(sec_amp), 1, slam_ticks, prefer_hold=False)
                        pos += slam_ticks
                    if pos >= s1:
                        break
            cursor = pos

        elif tier == 3:
            # === TIER 3 (稳健推进): measured 1.2s~1.6s steady propulsion, s4=0 ===
            pos = s0
            while pos < s1:
                cut = next_cut_in_window(pos, s1)
                seg_goal = int(cut["start_tick"]) if cut else s1
                while pos < seg_goal:
                    rem = seg_goal - pos
                    u = (pos - s0) / span_total
                    base_step = 30 if mid_idx % 2 == 0 else 26  # 1.3s ~ 1.5s
                    if next_tier >= 4:
                        base_step = int(round(base_step * (1.0 - 0.18 * u)))
                    step = rem if rem <= int(base_step * 1.35) else max(20, min(rem, base_step))
                    pose = scale_pose(_MID_POSES[mid_idx % len(_MID_POSES)], min(1.0, sec_amp))
                    emit_pose(pose, 0, step, prefer_hold=False)
                    mid_idx += 1
                    pos += step
                if cut:
                    freeze_len = int(cut["attack_tick"]) - pos
                    emit_pose(last_pose, 0, freeze_len, prefer_hold=True)
                    executed_freezes += 1
                    pos = int(cut["attack_tick"])
                    slam_ticks = min(5, max(1, body_limit - pos))
                    if slam_ticks > 0:
                        emit_pose(pick_contrast_impact(sec_amp), 1, slam_ticks, prefer_hold=False)
                        pos += slam_ticks
                    if pos >= s1:
                        break
            cursor = pos

        elif tier == 4:
            # === TIER 4 (次高潮/蓄力递进): 70% restrained wave OR progressive ramp into Tier 5 ===
            is_pre_climax_ramp = (next_tier == 5)
            pos = s0
            step_n = 0
            while pos < s1:
                cut = next_cut_in_window(pos, s1)
                seg_goal = int(cut["start_tick"]) if cut else s1
                while pos < seg_goal:
                    rem = seg_goal - pos
                    u = (pos - s0) / span_total
                    if is_pre_climax_ramp:
                        # Step-by-step pyramid buildup: 1.25s (25 ticks) -> 0.55s (11 ticks)
                        target = int(round(25 - 14 * u))
                        s4_val = 1 if (u >= 0.48 and step_n % 2 == 1) else 0
                    else:
                        # First-wave sub-climax: dignified 0.80s~1.05s wide power groove (~70% speed cap)
                        target = 16 if step_n % 2 == 0 else 20
                        s4_val = 1 if (step_n % 3 == 0) else 0
                    step = rem if rem <= target + 6 else max(10, min(rem, target))
                    use_imp = (step_n % 2 == 0) if not is_pre_climax_ramp else (u >= 0.50 and step_n % 2 == 1)
                    pose_src = _IMPACT_POSES[impact_idx % len(_IMPACT_POSES)] if use_imp else _MID_POSES[mid_idx % len(_MID_POSES)]
                    pose = scale_pose(pose_src, sec_amp)
                    emit_pose(pose, s4_val, step, prefer_hold=False)
                    if use_imp:
                        impact_idx += 1
                    else:
                        mid_idx += 1
                    step_n += 1
                    pos += step
                if cut:
                    # Expression A: Sudden breath freeze (s4=0) -> Explosive downbeat slam (s4=1)!
                    freeze_len = int(cut["attack_tick"]) - pos
                    emit_pose(last_pose, 0, freeze_len, prefer_hold=True)
                    executed_freezes += 1
                    pos = int(cut["attack_tick"])
                    slam_ticks = min(5, max(1, body_limit - pos))
                    if slam_ticks > 0:
                        emit_pose(pick_contrast_impact(min(1.12, sec_amp * 1.04)), 1, slam_ticks, prefer_hold=False)
                        pos += slam_ticks
                    if pos >= s1:
                        break
            cursor = pos

        else:
            # === TIER 5 (终极高潮): 100% full-speed explosive strikes + breath-cut freezes + s4 strobe ===
            pos = s0
            while pos < s1:
                cut = next_cut_in_window(pos, s1)
                seg_goal = int(cut["start_tick"]) if cut else s1
                if seg_goal > pos:
                    # Detect sharpest local hits inside [pos, seg_goal)
                    hits: list[int] = [pos]
                    for k in range(pos + 5, seg_goal - 2):
                        score = mh_flux[k] * 1.5 + env[k] * 0.4
                        prev_sc = mh_flux[k - 1] * 1.5 + env[k - 1] * 0.4
                        next_sc = mh_flux[k + 1] * 1.5 + env[k + 1] * 0.4
                        if score >= prev_sc and score >= next_sc and (k - hits[-1]) >= 6:
                            if mh_flux[k] >= flux_trigger * 0.60:
                                hits.append(k)
                    cur = pos
                    for h_i, _ht in enumerate(hits):
                        nxt = hits[h_i + 1] if h_i + 1 < len(hits) else seg_goal
                        span = nxt - cur
                        if span <= 0:
                            continue
                        strike_pose = pick_contrast_impact(sec_amp)
                        if span <= 8:
                            emit_pose(strike_pose, 1, span, prefer_hold=False)
                        else:
                            st_ticks = 5 if span >= 11 else 4  # 200-250ms explosive snap
                            emit_pose(strike_pose, 1, st_ticks, prefer_hold=False)
                            rest = span - st_ticks
                            while rest > 0:
                                chunk = rest if rest <= 8 else (6 if rest >= 12 else rest // 2)
                                sub_pose = pick_contrast_impact(sec_amp * 0.96)
                                s4_v = 1 if (rest >= 5 and impact_idx % 2 == 1) else 0
                                emit_pose(sub_pose, s4_v, chunk, prefer_hold=False)
                                rest -= chunk
                        cur = nxt
                    pos = seg_goal

                if cut:
                    # Expression A in Ultimate Climax (e.g. 134s, 140s, 146s, 152s 1-second silence cuts!):
                    # Instant motionless freeze + chest light OFF -> 200ms explosive slam + chest light ON!
                    freeze_len = int(cut["attack_tick"]) - pos
                    emit_pose(last_pose, 0, freeze_len, prefer_hold=True)
                    executed_freezes += 1
                    pos = int(cut["attack_tick"])
                    slam_ticks = min(4 if (body_limit - pos) >= 8 else 5, max(1, body_limit - pos))
                    if slam_ticks > 0:
                        emit_pose(pick_contrast_impact(min(1.15, sec_amp * 1.06)), 1, slam_ticks, prefer_hold=False)
                        pos += slam_ticks
                    if pos >= s1:
                        break
            cursor = pos

    # Smooth return to EVE standing pose with chest light off
    final_rem = max(1, total_ticks - cursor)
    emit_pose(EVE_STAND, 0, final_rem, prefer_hold=False)

    raw = b"".join(frames)
    n_frames = len(frames)
    transitions = 0
    prev_l = 0
    actual_on = 0
    for f in frames:
        l = f[11]
        if l:
            actual_on += 1
        if l != prev_l:
            transitions += 1
            prev_l = l

    return raw, {
        "algorithm": "eve_impact_contrast",
        "algorithm_name": "冲击反差",
        "source_action": "eve_impact_contrast",
        "continuous": True,
        "role": ROLE,
        "frames": n_frames,
        "duration_ms": total_ticks * 50,
        "calm_segments": tier_counts[1] + tier_counts[2] + tier_counts[3],
        "buildup_segments": tier_counts[4],
        "impact_segments": tier_counts[5],
        "breath_freezes": executed_freezes,
        "sections": [
            {
                "index": s["index"],
                "start_tick": s["start_tick"],
                "end_tick": s["end_tick"],
                "start_ms": s["start_ms"],
                "end_ms": s["end_ms"],
                "rank": s["rank"],
                "rel_score": s["rel_score"],
                "rel_drive": s["rel_drive"],
                "amp_gain": s["amp_gain"],
                "tier": s["tier"],
                "tier_code": s["tier_code"],
                "tier_label": s["tier_label"],
                "template_id": s["template_id"],
                "template_name": s["template_name"],
                "breath_cuts": s["breath_cuts"],
            }
            for s in sections
        ],
        "breath_cuts": breath_cuts,
        "chest_light": {
            "enabled": True,
            "channel": "s4",
            "on_frames": actual_on,
            "total_frames": n_frames,
            "transitions": transitions,
        },
    }


def apply_chest_light_s4(
    raw: bytes,
    audio_path: str | Path | None,
    duration_ms: int,
    *,
    algorithm: str = "",
) -> tuple[bytes, dict]:
    """Modulate EVE's s4 chest light (0=off, 1=on) in musical sync with beats, energy & arm accents."""
    frame_size = 59
    if not raw or len(raw) % frame_size != 0:
        return raw, {"enabled": False, "reason": "invalid_frame_stream"}
    n = len(raw) // frame_size
    if n <= 2:
        return raw, {"enabled": True, "on_frames": 0, "total_frames": n, "transitions": 0}

    beat_times_ms: list[float] = []
    rms_env: list[float] = []
    env_step_ms = 50.0
    if audio_path:
        try:
            from ..beat_dance import analyze_beats
            analysis = analyze_beats(Path(audio_path), duration_ms, include_features=True)
            beat_times_ms = [float(b) * 1000.0 for b in (analysis.get("beats") or [])]
            raw_env = analysis.get("rms") or analysis.get("energy") or []
            if raw_env:
                rms_env = [float(x) for x in raw_env]
                env_step_ms = max(10.0, duration_ms / float(len(rms_env)))
        except Exception:
            pass

    rms_peak = max(rms_env) if rms_env else 0.0
    rms_med = sorted(rms_env)[len(rms_env) // 2] if rms_env else 0.0

    buf = bytearray(raw)
    t_ms = 0.0
    prev_s4 = 0
    on_frames = 0
    transitions = 0
    beat_idx = 0
    prev_pose = tuple(buf[7:11])

    for i in range(n):
        off = i * frame_size
        s0, s1, s2, s3 = buf[off + 7], buf[off + 8], buf[off + 9], buf[off + 10]
        frame_dur_ms = buf[off + 55] * 50.0 + buf[off + 56] * 100.0

        if i == 0 or i == n - 1:
            s4 = 0
        else:
            while beat_idx + 1 < len(beat_times_ms) and beat_times_ms[beat_idx + 1] <= t_ms + 40.0:
                beat_idx += 1
            on_strong_beat = (beat_idx % 2 == 0) if beat_times_ms else (i % 2 == 1)

            energy_high = False
            energy_mid = True
            if rms_env and rms_peak > 1e-6:
                ei = min(len(rms_env) - 1, max(0, int(t_ms / env_step_ms)))
                e_val = rms_env[ei]
                energy_high = e_val >= max(rms_med * 1.15, rms_peak * 0.45)
                energy_mid = e_val >= rms_med * 0.72

            arms_raised = (s0 <= 125) or (s1 <= 125)
            both_raised = (s0 <= 95) and (s1 <= 95)
            motion_delta = max(
                abs(s0 - prev_pose[0]),
                abs(s1 - prev_pose[1]),
                abs(s2 - prev_pose[2]),
                abs(s3 - prev_pose[3]),
            )

            if algorithm in ("audiobook_listener", "lyrical_sway", "jazz_chill"):
                s4 = 1 if (both_raised or (arms_raised and energy_mid) or (energy_high and on_strong_beat)) else 0
            else:
                if both_raised:
                    s4 = 1
                elif energy_high:
                    s4 = 1 if (on_strong_beat or arms_raised) else 0
                elif arms_raised or motion_delta >= 32:
                    s4 = 1 if (i % 2 == 1) else 0
                else:
                    s4 = 0

        buf[off + 11] = s4
        if s4:
            on_frames += 1
        if s4 != prev_s4:
            transitions += 1
            prev_s4 = s4
        prev_pose = (s0, s1, s2, s3)
        t_ms += frame_dur_ms

    return bytes(buf), {
        "enabled": True,
        "channel": "s4",
        "on_frames": on_frames,
        "total_frames": n,
        "transitions": transitions,
    }


def generate_music(
    audio_path: str | Path | None,
    duration_ms: int,
    style: dict,
    *,
    start_ms: int = 0,
    audio_code: int = 0,
    source_audio_id: str | None = None,
) -> tuple[bytes, dict]:
    if style.get("algorithm") == "eve_impact_contrast":
        return generate_eve_impact_contrast(
            audio_path,
            duration_ms,
            style,
            start_ms=start_ms,
            audio_code=audio_code,
        )
    raw, diag = dispatch_music_algorithm(
        ROLE,
        audio_path,
        duration_ms,
        style,
        start_ms=start_ms,
        audio_code=audio_code,
        source_audio_id=source_audio_id,
    )
    lit_raw, light_diag = apply_chest_light_s4(
        raw, audio_path, duration_ms, algorithm=style.get("algorithm", "")
    )
    return lit_raw, {**diag, "chest_light": light_diag}
