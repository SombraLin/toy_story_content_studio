"""All-doll single-role audio-driven motion engine (dialogue & music × gentle/natural/intense).

Reuses hardware-safe 59-byte framing, PCM decoding, and Woody kinematics from
`studio.woody_speech_motion` while deriving verified joint poses and safe
velocities for every doll from `action-library`.
"""
from __future__ import annotations

import hashlib
import math
import os
import random
import sys
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from .core import ROOT
from .woody_speech_motion import (
    NO_AUDIO_CODE,
    TICK_MS,
    TICK_SEC,
    _Clause,
    _Peak,
    _analyze_pcm,
    _decode_pcm_16k,
    _min_safe_ticks,
    _percentile,
    _serialize_frame,
    generate_speech_action,
    generate_woody_speech_action,
    load_speech_catalog,
    load_woody_catalog,
)


MOTION_TYPES = ("dialogue", "music")
INTENSITIES = ("gentle", "natural", "intense")


@dataclass(frozen=True)
class MotionTier:
    name: str
    amp_scale: float
    speed_max: int
    min_gap_dialogue: float
    min_gap_music: float
    prefer_wide: bool


TIERS: dict[str, MotionTier] = {
    "gentle": MotionTier("gentle", amp_scale=0.38, speed_max=11, min_gap_dialogue=0.70, min_gap_music=0.68, prefer_wide=False),
    "natural": MotionTier("natural", amp_scale=0.72, speed_max=8, min_gap_dialogue=0.42, min_gap_music=0.38, prefer_wide=False),
    "intense": MotionTier("intense", amp_scale=1.00, speed_max=5, min_gap_dialogue=0.24, min_gap_music=0.22, prefer_wide=True),
}


@dataclass(frozen=True)
class DollMotionCatalog:
    role: str
    doll_id: str
    stand_joints: tuple[int, ...]
    max_joint_velocities: tuple[float, ...]
    poses_low: tuple[tuple[int, ...], ...]
    poses_mid: tuple[tuple[int, ...], ...]
    poses_high: tuple[tuple[int, ...], ...]


def _peer_root() -> Path:
    return Path(os.getenv("STUDIO_DEVICE_SERVICE_ROOT", str(ROOT.parent / "aliyun_realtime_mock")))


@lru_cache(maxsize=8)
def load_doll_catalog(role: str) -> DollMotionCatalog:
    """Build hardware-safe pose & velocity catalog for any doll from action-library."""
    role = role.lower().strip()
    doll_id = f"MINI-{role.upper()}"
    if role == "woody":
        wc = load_woody_catalog()
        poses = [p.joints for pid, p in wc.poses.items() if pid != "stand"]
        scored = sorted(
            set(poses),
            key=lambda j: sum(abs(j[k] - wc.stand_joints[k]) for k in range(4)),
        )
        n = max(1, len(scored))
        return DollMotionCatalog(
            role=role,
            doll_id=doll_id,
            stand_joints=wc.stand_joints,
            max_joint_velocities=wc.max_joint_velocities,
            poses_low=tuple(scored[: max(1, n // 3)]),
            poses_mid=tuple(scored[max(0, n // 3) : max(1, (2 * n) // 3)] or scored),
            poses_high=tuple(scored[max(0, (2 * n) // 3) :] or scored),
        )

    peer = _peer_root()
    if str(peer) not in sys.path:
        sys.path.append(str(peer))
    from realtime_mock.authored_actions import asset, expand, load

    lib_dir, index = load(peer / "assets/action-library")
    if doll_id not in index["dolls"]:
        raise ValueError(f"Unsupported doll_id: {doll_id}")
    info = index["dolls"][doll_id]
    stand = tuple(asset(lib_dir, index, info["initial_file"]).read_bytes())

    max_vel = [220.0, 220.0, 260.0, 420.0]
    unique_poses: set[tuple[int, ...]] = set()
    for act in info["actions"]:
        raw = asset(lib_dir, index, act["normalized_file"]).read_bytes()
        frames, _ = expand(raw)
        prev = stand
        for f in frames:
            cur = tuple(f[7:55])
            dt_sec = max(0.05, (f[55] * 50 + f[56] * 100) / 1000.0)
            for j in range(4):
                v = abs(cur[j] - prev[j]) / dt_sec
                if v > max_vel[j]:
                    max_vel[j] = min(650.0, v)
            prev = cur
            if any(cur[k] != stand[k] for k in range(4)):
                # Normalize extra LED/aux channels to resting state so playback stays clean.
                unique_poses.add(cur[:4] + stand[4:])

    if not unique_poses:
        unique_poses.add(stand)

    # Sort by L1 displacement from stand on primary 4 joints and bucket into low/mid/high.
    scored = sorted(
        unique_poses,
        key=lambda j: sum(abs(j[k] - stand[k]) for k in range(4)),
    )
    # Subsample up to 24 evenly distributed poses if huge
    if len(scored) > 24:
        step = len(scored) / 24.0
        scored = [scored[int(i * step)] for i in range(24)]
    n = len(scored)
    low = tuple(scored[: max(1, n // 3)])
    mid = tuple(scored[max(0, n // 3) : max(1, (2 * n) // 3)] or scored)
    high = tuple(scored[max(0, (2 * n) // 3) :] or scored)
    return DollMotionCatalog(
        role=role,
        doll_id=doll_id,
        stand_joints=stand,
        max_joint_velocities=tuple(max_vel),
        poses_low=low,
        poses_mid=mid,
        poses_high=high,
    )


def _scale_pose(stand: tuple[int, ...], target: tuple[int, ...], amp: float) -> tuple[int, ...]:
    if amp >= 0.99:
        return target
    out = list(stand)
    for k in range(4):
        out[k] = max(0, min(255, round(stand[k] + (target[k] - stand[k]) * amp)))
    return tuple(out)


def _min_ticks(src: tuple[int, ...], dst: tuple[int, ...], max_vel: tuple[float, ...]) -> int:
    ticks = 2
    for j in range(4):
        diff = abs(dst[j] - src[j])
        if diff > 0:
            ticks = max(ticks, math.ceil((diff / max(1.0, max_vel[j])) / TICK_SEC))
    return ticks


def _analyze_music_pcm(samples, duration_sec: float, min_gap_sec: float) -> tuple[_Clause, ...]:
    """Detect rhythmic beat / onset anchors for musical audio using pure stdlib."""
    hop = 320  # 20ms
    win = 640
    dt = 0.02
    n_samples = len(samples)
    if n_samples < hop:
        return ()

    sq_pref = [0.0] * (n_samples + 1)
    hp_pref = [0.0] * (n_samples + 1)
    prev_x = 0.0
    for idx, s in enumerate(samples):
        x = s / 32768.0
        hp = x - 0.92 * prev_x
        prev_x = x
        sq_pref[idx + 1] = sq_pref[idx] + x * x
        hp_pref[idx + 1] = hp_pref[idx] + hp * hp

    rms: list[float] = []
    hp_rms: list[float] = []
    for center in range(0, n_samples, hop):
        a = max(0, center - win // 2)
        b = min(n_samples, center + win // 2)
        cnt = max(1, b - a)
        rms.append(math.sqrt((sq_pref[b] - sq_pref[a]) / cnt))
        hp_rms.append(math.sqrt((hp_pref[b] - hp_pref[a]) / cnt))

    p10 = _percentile(sorted(rms), 10.0)
    p90 = _percentile(sorted(rms), 90.0)
    if p90 <= 1e-6:
        return ()
    span = max(1e-6, p90 - p10)

    onset = [0.0] * len(rms)
    for i in range(1, len(rms)):
        onset[i] = max(0.0, hp_rms[i] - hp_rms[i - 1]) + 0.6 * max(0.0, rms[i] - rms[i - 1])
    o_p95 = max(1e-6, _percentile(sorted(onset), 95.0))
    norm_onset = [min(1.5, v / o_p95) for v in onset]

    # Estimate beat period in [17, 50] frames (0.34s..1.0s => 60..176 BPM)
    best_lag = 25
    best_corr = -1.0
    if len(norm_onset) > 60:
        for lag in range(17, 51):
            c = sum(norm_onset[i] * norm_onset[i - lag] for i in range(lag, len(norm_onset)))
            if c > best_corr:
                best_corr = c
                best_lag = lag

    beat_sec = max(min_gap_sec, best_lag * dt)
    thr = max(p10 + 0.08 * span, p90 * 0.07)

    peaks: list[_Peak] = []
    t = 0.08
    last_t = -10.0
    while t < max(0.2, duration_sec - 0.15):
        # Snap beat to strongest nearby onset within +/- 0.12s window
        c_idx = int(round(t / dt))
        w = 6
        lo = max(0, c_idx - w)
        hi = min(len(norm_onset) - 1, c_idx + w)
        best_i = max(range(lo, hi + 1), key=lambda k: norm_onset[k] + 0.3 * (rms[k] / p90))
        if rms[best_i] >= thr:
            bt = best_i * dt
            if bt - last_t >= min_gap_sec:
                strength = min(1.2, max(0.25, (rms[best_i] - p10) / span * 0.6 + norm_onset[best_i] * 0.4))
                peaks.append(_Peak(time_sec=min(duration_sec - 0.05, bt), strength=strength, is_strong=strength > 0.72))
                last_t = bt
        t += beat_sec

    if not peaks:
        return ()
    return (_Clause(start_sec=0.04, end_sec=max(0.2, duration_sec - 0.08), mean_energy=0.65, peak_energy=0.9, end_ratio=0.7, peaks=tuple(peaks)),)


def generate_doll_motion(
    audio_path: str | Path | None,
    duration_ms: int,
    *,
    role: str = "woody",
    motion_type: str = "dialogue",
    intensity: str = "natural",
    start_ms: int = 0,
    emotion: str = "neutral",
    text: str = "",
    audio_code: int = NO_AUDIO_CODE,
    seed_material: str = "",
    motion_style: dict | None = None,
    source_audio_id: str | None = None,
) -> tuple[bytes, dict]:
    """Generate a 59-byte hardware-safe motion stream for any single-role doll."""
    role = (role or "woody").strip().lower()
    mtype = (motion_type or "dialogue").strip().lower()
    mint = (intensity or "natural").strip().lower()
    if mtype not in MOTION_TYPES:
        raise ValueError(f"Unsupported motion_type: {mtype}")
    if mint not in INTENSITIES:
        raise ValueError(f"Unsupported intensity: {mint}")
    if type(duration_ms) is not int or duration_ms < 500:
        raise ValueError("Invalid motion budget (< 500ms)")

    if motion_style and motion_style.get('algorithm', 'legacy') != 'legacy':
        from .motion_library import normalize_style
        from .groove_motion import generate_groove_motion
        style = normalize_style({**motion_style, 'type': mtype, 'intensity': mint}, role)
        if style['algorithm'] == 'custom_choreo':
            from .custom_choreo_motion import generate_custom_choreo_motion
            return generate_custom_choreo_motion(audio_path, duration_ms, style, start_ms=start_ms, audio_code=audio_code, role=role)
        if style['algorithm'] == 'rock_anthem':
            from .rock_anthem_motion import generate_rock_anthem_motion
            return generate_rock_anthem_motion(audio_path, duration_ms, style, start_ms=start_ms, audio_code=audio_code, role=role)
        if style['algorithm'] == 'audiobook_listener':
            from .audiobook_listener_motion import generate_audiobook_listener_motion
            return generate_audiobook_listener_motion(audio_path, duration_ms, style, start_ms=start_ms, audio_code=audio_code, role=role)
        if style['algorithm'] == 'kids_playful':
            from .kids_playful_motion import generate_kids_playful_motion
            return generate_kids_playful_motion(audio_path, duration_ms, style, start_ms=start_ms, audio_code=audio_code, role=role)
        if style['algorithm'] == 'jazz_chill':
            from .jazz_chill_motion import generate_jazz_chill_motion
            return generate_jazz_chill_motion(audio_path, duration_ms, style, start_ms=start_ms, audio_code=audio_code, role=role)
        if style['algorithm'] == 'hiphop_groove':
            from .hiphop_groove_motion import generate_hiphop_groove_motion
            return generate_hiphop_groove_motion(audio_path, duration_ms, style, start_ms=start_ms, audio_code=audio_code, role=role)
        if style['algorithm'] == 'lyrical_sway':
            from .lyrical_sway_motion import generate_lyrical_sway_motion
            return generate_lyrical_sway_motion(audio_path, duration_ms, style, start_ms=start_ms, audio_code=audio_code, role=role)
        if style['algorithm'] == 'human_choreo_rhythm':
            from .human_choreo_motion import generate_human_choreo_motion
            return generate_human_choreo_motion(audio_path, duration_ms, style, start_ms=start_ms, audio_code=audio_code, role=role)
        if style['algorithm'] == 'dynamic_tempo_rhythm':
            from .dynamic_tempo_motion import generate_dynamic_tempo_motion
            return generate_dynamic_tempo_motion(audio_path, duration_ms, style, start_ms=start_ms, audio_code=audio_code, role=role)
        if style['algorithm'] in ('buzz_arrangement_d','buzz_arrangement_d2','buzz_arrangement_d3'):
            from .arranged_motion import generate_arranged_motion
            return generate_arranged_motion(audio_path,duration_ms,style,start_ms=start_ms,audio_code=audio_code,source_audio_id=source_audio_id,role=role)
        if style['algorithm'].startswith('buzz_beat_'):
            from .beat_dance import generate_beat_dance
            return generate_beat_dance(audio_path, duration_ms, style, start_ms=start_ms, audio_code=audio_code)
        return generate_groove_motion(audio_path, duration_ms, style, start_ms=start_ms, audio_code=audio_code)

    # Route all 6 dolls' dialogue motions through the dynamic 8-emotion motif speech engine
    if mtype == "dialogue" and role in ("woody", "buzz", "jessie", "lotso", "rex", "alien"):
        from .emotion_speech_motion import generate_emotion_speech_motion
        return generate_emotion_speech_motion(
            audio_path,
            duration_ms,
            role=role,
            intensity=mint,
            start_ms=start_ms,
            emotion=emotion,
            text=text,
            audio_code=audio_code,
            seed_material=seed_material,
        )

    tier = TIERS[mint]
    use_semantic_dance = role in ("woody", "buzz", "jessie") and mtype == "music"
    speech_cat = load_speech_catalog(role) if use_semantic_dance else None
    catalog = load_doll_catalog(role) if speech_cat is None else None
    stand_joints = speech_cat.stand_joints if speech_cat is not None else catalog.stand_joints
    max_vels = speech_cat.max_joint_velocities if speech_cat is not None else catalog.max_joint_velocities
    duration_tick = duration_ms // TICK_MS
    duration_sec = duration_tick * TICK_SEC
    min_gap = tier.min_gap_music if mtype == "music" else tier.min_gap_dialogue

    path_obj = Path(audio_path) if audio_path is not None else None
    if path_obj is not None and path_obj.is_file():
        samples = _decode_pcm_16k(path_obj, start_ms=start_ms, span_ms=duration_tick * TICK_MS)
        if mtype == "music":
            clauses = _analyze_music_pcm(samples, duration_sec, min_gap)
        else:
            clauses, _ = _analyze_pcm(samples, duration_sec, min_gap)
    else:
        clauses = (
            _Clause(0.05, max(0.2, duration_sec - 0.1), 0.5, 0.7, 0.8, (_Peak(min(duration_sec * 0.45, max(0.25, duration_sec - 0.3)), 0.65, False),)),
        )

    dance_phrases = {
        "low": ("listen_tilt_l", "point_left_mild", "listen_tilt_r", "point_right_mild", "open_mild", "open_mild_nod", "settle_left", "settle_right"),
        "mid": ("point_left_mild", "point_right_mild", "open_mild", "open_mild_nod", "alt_lr_high", "alt_rl_high", "open_strong", "open_mild_nod"),
        "high": ("point_left_high", "point_right_high", "open_strong", "intense_bow", "alt_lr_high", "alt_rl_high", "scan_left_up", "scan_right_up"),
    }
    dance_scale = {"gentle": 0.48, "natural": 0.88, "intense": 1.0}[mint]

    body_end_tick = max(1, duration_tick - (10 if duration_tick >= 20 else max(4, duration_tick // 2)))
    anchors: list[tuple[int, tuple[int, ...], int]] = []
    beat_idx = 0
    for clause in clauses:
        for pk in clause.peaks:
            tick = max(2, min(body_end_tick, int(round(pk.time_sec / TICK_SEC))))
            if speech_cat is not None:
                if mint == "gentle" or (mint == "natural" and pk.strength < 0.46):
                    level = "low"
                elif mint == "intense" or pk.is_strong:
                    level = "high"
                else:
                    level = "mid"
                pose_id = dance_phrases[level][beat_idx % 8]
                target = _scale_pose(stand_joints, speech_cat.poses[pose_id].joints, dance_scale)
            else:
                if pk.is_strong or tier.prefer_wide:
                    pool = catalog.poses_high
                elif pk.strength >= 0.48:
                    pool = catalog.poses_mid
                else:
                    pool = catalog.poses_low
                raw_pose = pool[beat_idx % len(pool)]
                target = _scale_pose(stand_joints, raw_pose, tier.amp_scale)
            beat_idx += 1
            speed = max(4, min(tier.speed_max, round(tier.speed_max - pk.strength * 2)))
            anchors.append((tick, target, speed))

    # Build direct-keyframe trajectory with steady opening and clean stand return
    raw_steps: list[tuple[tuple[int, ...], int, int]] = []
    steady_ticks = 10 if (mtype == "music" and duration_tick >= 24) else 0
    if steady_ticks > 0:
        raw_steps.append((stand_joints, steady_ticks, 0))
    cur_tick = steady_ticks
    cur_pose = stand_joints
    sway_idx = 0
    for tick, target, desired_speed in anchors:
        if tick <= cur_tick + 3 or tick > body_end_tick or target == cur_pose:
            continue
        gap = tick - cur_tick
        if mtype == "music" and gap > 24 and speech_cat is not None:
            mid_tick = cur_tick + gap // 2
            sway_id = "settle_left" if sway_idx % 2 == 0 else "settle_right"
            sway_idx += 1
            sway_pose = _scale_pose(stand_joints, speech_cat.poses[sway_id].joints, dance_scale)
            if sway_pose != cur_pose:
                half_gap = mid_tick - cur_tick
                min_s1 = _min_ticks(cur_pose, sway_pose, max_vels)
                if half_gap >= max(4, min_s1):
                    mt1 = min(199, max(min_s1, half_gap))
                    raw_steps.append((sway_pose, mt1, 0))
                    cur_tick += mt1
                    cur_pose = sway_pose
                    gap = tick - cur_tick

        min_safe = _min_ticks(cur_pose, target, max_vels)
        if gap < max(4, min_safe):
            continue
        if mtype == "music":
            # Direct beat keyframe: let firmware interpolate smoothly without micro-step slicing
            if gap > 16 and gap >= min_safe + 4:
                dl = min(255, (gap - max(min_safe, 12)) // 2)
                sp = gap - dl * 2
                while sp > 199:
                    raw_steps.append((cur_pose, 199, 0))
                    sp -= 199
                raw_steps.append((target, sp, dl))
            else:
                raw_steps.append((target, min(199, gap), 0))
        else:
            move_ticks = max(4, min_safe, min(desired_speed, gap))
            hold_ticks = gap - move_ticks
            while hold_ticks > 0:
                c = min(199, hold_ticks)
                raw_steps.append((cur_pose, c, 0))
                hold_ticks -= c
            raw_steps.append((target, move_ticks, 0))
        cur_tick = tick
        cur_pose = target

    rem_body = body_end_tick - cur_tick
    while rem_body > 0:
        c = min(199, rem_body)
        raw_steps.append((cur_pose, c, 0))
        rem_body -= c
        cur_tick = body_end_tick

    rem_end = duration_tick - cur_tick
    min_s = _min_ticks(cur_pose, stand_joints, max_vels)
    if rem_end < min_s and raw_steps:
        rem_end = max(rem_end, 1)
    while rem_end > 199:
        raw_steps.append((stand_joints, 199, 0))
        rem_end -= 199
    raw_steps.append((stand_joints, max(1, rem_end), 0))

    # Reconcile exact tick sum
    total_ticks = sum(sp + dl * 2 for _, sp, dl in raw_steps)
    if total_ticks != duration_tick:
        diff = duration_tick - total_ticks
        if diff > 0:
            while diff > 0:
                c = min(199, diff)
                raw_steps.append((stand_joints, c, 0))
                diff -= c
        else:
            # Trim excess hold ticks from tail
            need = -diff
            while need > 0 and raw_steps:
                lp, ls, ld = raw_steps.pop()
                step_ticks = ls + ld * 2
                if step_ticks <= need:
                    need -= step_ticks
                else:
                    rem_t = step_ticks - need
                    raw_steps.append((lp, rem_t, 0))
                    need = 0
            if not raw_steps:
                raw_steps.append((stand_joints, max(1, duration_tick), 0))

    binary = b"".join(
        _serialize_frame(p, sp, dl, audio_code if i == 0 else NO_AUDIO_CODE)
        for i, (p, sp, dl) in enumerate(raw_steps)
    )
    engine_tag = f"{role}_dance_v1" if speech_cat is not None else "doll_motion_v1"
    diagnostics = {
        "engine": engine_tag,
        "doll_id": f"MINI-{role.upper()}",
        "continuous": True,
        "source_action": f"{engine_tag}:{mtype}_{mint}",
        "motion_type": mtype,
        "intensity": mint,
        "duration_ticks": sum(sp + dl * 2 for _, sp, dl in raw_steps),
        "duration_ms": duration_tick * TICK_MS,
        "audio_duration_ms": duration_ms,
        "frames": len(raw_steps),
        "bytes": len(binary),
        "clauses_count": len(clauses),
        "peaks_count": sum(len(c.peaks) for c in clauses),
    }
    return binary, diagnostics
