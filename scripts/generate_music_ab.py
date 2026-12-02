#!/usr/bin/env python3
"""Offline Woody dance comparison. Requires numpy, scipy and librosa locally.

Does not replace the production music engine. Both candidates share the same
beat phase, audio and conservative motion envelope; B adds eight-beat motifs.
Joint values are protocol units, not calibrated physical degrees.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

import numpy as np
from scipy.interpolate import CubicSpline
from scipy.ndimage import gaussian_filter1d
from scipy.signal import savgol_filter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from studio.content_tracks import motion_track
from studio.woody_speech_motion import NO_AUDIO_CODE, _serialize_frame, _validate, load_woody_catalog


def ease(x):
    x = np.clip(x, 0, 1)
    return x**3 * (10 + x * (-15 + 6 * x))


def analyze(audio: Path, duration_ms: int):
    import librosa

    y, sr = librosa.load(audio, sr=16000)
    if abs(len(y) / sr * 1000 - duration_ms) > 75:
        raise ValueError('Audio and requested motion duration differ by more than 75ms')
    onset = librosa.onset.onset_strength(y=y, sr=sr, hop_length=320)
    tempo, frames = librosa.beat.beat_track(onset_envelope=onset, sr=sr, hop_length=320)
    beats = librosa.frames_to_time(frames, sr=sr, hop_length=320)
    if len(beats) < 8:
        raise ValueError('Insufficient reliable beats for dance comparison')
    # Remove local detector jitter without forcing a drifting constant BPM grid.
    window = min(11, len(beats) if len(beats) % 2 else len(beats) - 1)
    smooth = savgol_filter(beats, window, 2)
    phase_curve = CubicSpline(smooth, np.arange(len(smooth)), bc_type='natural')
    t = np.arange(duration_ms // 50 + 1) * .05
    beat_phase = phase_curve(t)
    if not np.all(np.diff(beat_phase) > 0):
        raise ValueError('Non-monotonic beat phase')
    rms = librosa.feature.rms(y=y, frame_length=1024, hop_length=320)[0]
    energy = np.interp(t, np.arange(len(rms)) * .02, gaussian_filter1d(rms, 35))
    lo, hi = np.percentile(energy, [10, 90])
    energy = .78 + .22 * np.clip((energy - lo) / max(hi - lo, 1e-6), 0, 1)
    return t, beat_phase, energy, {
        'bpm': round(float(np.asarray(tempo).reshape(-1)[0]), 3),
        'beat_count': len(beats), 'detected_beats_sec': beats.tolist(),
        'beat_phase_fit_max_error_ms': round(float(np.max(np.abs(smooth - beats))) * 1000, 2),
        'phrase_grid': 'eight beats from first tracked beat; no claimed downbeat detection',
    }


def motif(phase, kind, profile='v1'):
    if profile == 'wide-v2':
        # One full traverse per beat, with direction changes on integer beats.
        wave = np.cos(np.pi * phase)
        if kind == 0:
            left, right = 38 - 31 * wave, 38 + 31 * wave
        elif kind == 1:
            left = right = 38 - 31 * wave
        elif kind == 2:
            left, right = 38 - 31 * wave, 60 + 8 * wave
        else:
            left, right = 60 + 8 * wave, 38 - 31 * wave
        return np.column_stack((left, right))
    p = np.pi * phase / 2  # four beats per complete arm cycle
    wave = np.cos(p)
    if kind == 0:  # alternating arms
        left, right = 45 - 20 * wave, 45 + 20 * wave
    elif kind == 1:  # open and recover, with a small phase offset
        left, right = 43 - 22 * wave, 43 - 22 * np.cos(p - .40)
    elif kind == 2:  # left leads, right keeps the smaller underlying groove
        left, right = 42 - 25 * wave, 57 + 9 * np.cos(p - .55)
    else:  # mirror of the preceding motif
        left, right = 57 + 9 * np.cos(p - .55), 42 - 25 * wave
    return np.column_stack((left, right))


def trajectory(t, phase, energy, variant, profile='v1'):
    cat = load_woody_catalog()
    stand = np.array(cat.stand_joints[:4], dtype=float)
    p = np.pi * phase / 2
    if variant == 'A':
        arms = motif(phase, 0, profile)
    elif variant == 'B':
        # Repeat each eight-beat motif once. Smoothly enter the next motif over
        # 3 beats, preserving movement through every transition.
        sequence = [0, 0, 1, 1, 2, 2, 3, 3, 0, 0, 1, 1, 3, 2]
        if profile == 'wide-v2':
            # B starts with two arms together, clearly distinct from A at once.
            sequence = [1, 1, 2, 2, 3, 3, 0, 0, 1, 1, 3, 2, 1, 0]
        group = np.floor(np.maximum(phase, 0) / 8).astype(int)
        local = np.maximum(phase, 0) - group * 8
        arms = np.empty((len(t), 2))
        for g in np.unique(group):
            mask = group == g
            current = motif(phase[mask], sequence[g % len(sequence)], profile)
            previous = motif(phase[mask], sequence[max(0, g - 1) % len(sequence)], profile)
            w = ease(local[mask] / 3.0)[:, None]
            arms[mask] = previous * (1 - w) + current * w
    else:
        raise ValueError('Variant must be A or B')
    # Head phase offsets keep the whole figure moving when the arms turn.
    pitch = 40 + 8 * np.sin(2 * p - .65) + 3 * np.sin(p + .30)
    yaw = 80 + 13 * np.sin(p - .45)
    if profile == 'wide-v2':
        pitch = 40 - 18 * np.cos(np.pi * phase)
        yaw = 80 + 30 * np.sin(p - .45)
    pose = np.column_stack((arms, pitch, yaw))
    # Two-second quintic entry/exit, with no mid-song reset or explicit hold.
    gain = .92 + .08 * np.clip((energy - .78) / .22, 0, 1) if profile == 'wide-v2' else energy
    envelope = ease(t / 2) * ease((t[-1] - t) / 2) * gain
    pose = stand + (pose - stand) * envelope[:, None]
    pose[0] = pose[-1] = stand
    return pose


def compile_motion(t, pose, profile='v1'):
    cat = load_woody_catalog()
    velocity = np.diff(pose, axis=0) / .05
    acceleration = np.diff(velocity, axis=0) / .05
    # Conservative offline limits, distinct from the source library's maxima.
    velocity_budget = [220, 220, 150, 150] if profile == 'wide-v2' else [100, 100, 85, 85]
    acceleration_budget = 1500 if profile == 'wide-v2' else 450
    if np.any(np.max(np.abs(velocity), axis=0) > velocity_budget):
        raise ValueError('Dance velocity budget exceeded')
    if np.max(np.abs(acceleration)) > acceleration_budget:
        raise ValueError('Dance acceleration budget exceeded')
    quantized = np.rint(pose).astype(int)
    steps = [(tuple(row) + cat.stand_joints[4:], 1, 0) for row in quantized[1:]]
    checked = _validate(steps, cat, len(t) - 1)
    raw = b''.join(_serialize_frame(q, sp, dl, NO_AUDIO_CODE) for q, sp, dl in steps)
    duration_ms = (len(t) - 1) * 50
    raw, track = motion_track(duration_ms, [{'startMs': 0, 'limitEndMs': duration_ms, 'raw': raw}], bytes(cat.stand_joints))
    holds = np.all(np.diff(quantized, axis=0) == 0, axis=1)
    longest = current = 0
    for h in holds:
        current = current + 1 if h else 0
        longest = max(longest, current)
    body = (t[1:] >= 2) & (t[1:] <= t[-1] - 2)
    if holds[body].mean() > .03:
        raise ValueError('Unexpected stationary body trajectory')
    checked.update({
        'continuous': True, 'engine': 'woody_music_ab_wide_v2' if profile == 'wide-v2' else 'woody_music_ab_v1', 'motion_type': 'music',
        'velocity_budget': velocity_budget, 'acceleration_budget': acceleration_budget,
        'sample_ms': 50, 'explicit_hold_ms': 0,
        'unchanged_pose_ms': int(holds.sum()) * 50,
        'body_unchanged_pose_ratio': round(float(holds[body].mean()), 5),
        'longest_unchanged_pose_ms': longest * 50,
        'float_max_velocity_by_joint': np.max(np.abs(velocity), axis=0).round(3).tolist(),
        'float_max_acceleration_by_joint': np.max(np.abs(acceleration), axis=0).round(3).tolist(),
        'joint_min': quantized.min(axis=0).tolist(), 'joint_max': quantized.max(axis=0).tolist(),
    })
    return raw, track, checked


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--audio', type=Path, required=True)
    ap.add_argument('--duration-ms', type=int, required=True)
    ap.add_argument('--output', type=Path, required=True)
    ap.add_argument('--profile', choices=('v1', 'wide-v2'), default='v1')
    args = ap.parse_args()
    if args.duration_ms < 5000 or args.duration_ms % 50:
        raise ValueError('Require >=5s and a 50ms duration grid')
    args.output.mkdir(parents=True, exist_ok=True)
    t, phase, energy, analysis = analyze(args.audio, args.duration_ms)
    results = {}
    for variant in ('A', 'B'):
        pose = trajectory(t, phase, energy, variant, args.profile)
        raw, track, checked = compile_motion(t, pose, args.profile)
        checked.update(variant=variant, source_action=f'{checked["engine"]}:{variant}')
        (args.output / f'{variant}.sh').write_bytes(raw)
        np.savetxt(args.output / f'{variant}-trajectory.csv', np.column_stack((t, phase, pose)), delimiter=',', header='seconds,beat_phase,left_arm,right_arm,head_pitch,head_yaw', comments='')
        results[variant] = {'action': track, 'diagnostics': checked}
    report = {'profile': args.profile, 'audio_sha256': hashlib.sha256(args.audio.read_bytes()).hexdigest(), 'analysis': analysis, 'variants': results}
    (args.output / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
