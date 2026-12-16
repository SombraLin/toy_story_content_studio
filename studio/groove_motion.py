"""Whole-track, dependency-free Woody music strategies, sharing the 59B protocol.

Templates use the established Woody channel mapping only. No claim of hardware
calibration or downbeat/semantic section recognition. MP3 analysis always uses
the final normalized audio which is sent to the device.
"""
from __future__ import annotations

import array
import bisect
import hashlib
import math
import subprocess
import sys
from pathlib import Path

from .motion_library import algorithms
from .woody_speech_motion import (
    NO_AUDIO_CODE, _moving_average, _percentile, _serialize_frame, _validate,
    load_woody_catalog,
)

ENGINE = 'groove_motion_v1'
MAX_FRAMES = (512 * 1024) // 59


def ease(x):
    x = min(1., max(0., x))
    return x**3 * (10 + x * (-15 + 6 * x))


def analyze_music(path, duration_ms, start_ms=0):
    cmd = ['ffmpeg', '-v', 'error', '-nostdin']
    if start_ms:
        cmd += ['-ss', str(start_ms / 1000)]
    cmd += ['-i', str(path), '-t', str(duration_ms / 1000), '-vn', '-ac', '1', '-ar', '8000', '-f', 's16le', 'pipe:1']
    raw = subprocess.run(cmd, capture_output=True, check=True, timeout=180).stdout
    samples = array.array('h')
    samples.frombytes(raw[:len(raw) // 2 * 2])
    if sys.byteorder != 'little':
        samples.byteswap()
    rms, high = [], []
    previous = 0
    for pos in range(0, len(samples), 160):
        chunk = samples[pos:pos + 160]
        energy = fast = 0.
        for sample in chunk:
            energy += sample * sample
            fast += (sample - previous)**2
            previous = sample
        rms.append(math.sqrt(energy / len(chunk)) / 32768)
        high.append(math.sqrt(fast / len(chunk)) / 32768)
    del samples, raw
    if not rms:
        rms, high = [0.], [0.]
    n = len(rms)
    p90 = _percentile(sorted(rms), 90)
    threshold = max(.0015, p90 * .045)
    onset = [0.]
    for i in range(1, n):
        # Log-energy differences avoid choosing only the loudest instruments.
        onset.append(max(0., math.log1p(80 * rms[i]) - math.log1p(80 * rms[i-1])) + .6 * max(0., math.log1p(80 * high[i]) - math.log1p(80 * high[i-1])))
    scale = max(1e-7, _percentile(sorted(onset), 95))
    onset = [min(3., x / scale) if rms[i] >= threshold else 0. for i, x in enumerate(onset)]
    # Normalized autocorrelation; a weak tempo prior only breaks near ties.
    candidates = []
    for lag in range(17, 61):
        count = max(1, n - lag)
        corr = sum(onset[i] * onset[i-lag] for i in range(lag, n)) / count
        bpm = 3000 / lag
        prior = math.exp(-.15 * math.log(bpm / 110)**2)
        candidates.append((corr * prior, lag))
    score, lag = max(candidates)
    confidence = min(1., score / max(.001, sum(x*x for x in onset) / n))
    # Dynamic programming tracks local onsets while penalizing tempo jumps.
    best, back = [0.] * n, [-1] * n
    intervals = [(d, 6 * math.log(d / lag)**2) for d in range(max(2, int(lag * .65)), int(lag * 1.5) + 1)]
    for i in range(n):
        previous_score, predecessor = 0., -1
        for d, penalty in intervals:
            if i >= d and best[i-d] - penalty > previous_score:
                previous_score, predecessor = best[i-d] - penalty, i-d
        best[i] = onset[i] + previous_score
        back[i] = predecessor
    beats = []
    if score > .001 and n > lag * 3:
        tail = range(max(0, n - lag * 2), n)
        at = max(tail, key=lambda i: best[i])
        while at >= 0:
            beats.append(at * .02 + .01)
            at = back[at]
        beats.reverse()
    reliable = len(beats) >= 4 and confidence >= .06
    if reliable:
        # Symmetric five-point smoothing removes tracker jitter without causal lag.
        times = _moving_average(beats, 5)
        times[0], times[-1] = beats[0], beats[-1]
        # Fit a constant grid only when all beat residuals support it.
        count = len(beats)
        mean_i = (count - 1) / 2
        mean_t = sum(beats) / count
        period = sum((i - mean_i) * (bt - mean_t) for i, bt in enumerate(beats)) / sum((i-mean_i)**2 for i in range(count))
        origin = mean_t - period * mean_i
        grid = [origin + i * period for i in range(count)]
        if max(abs(a-b) for a, b in zip(grid, beats)) <= .04:
            times = grid
        if any(b <= a for a, b in zip(times, times[1:])):
            times = beats
    else:
        # Explicit low-confidence fallback: do not claim rhythmic alignment.
        times = [0., .6]
    envelope = _moving_average(rms, 51)
    lo, hi = _percentile(sorted(envelope), 10), _percentile(sorted(envelope), 95)
    energy = [max(0., min(1., (v-lo) / max(1e-6, hi-lo))) for v in envelope]
    active = _moving_average([1. if v >= threshold else 0. for v in rms], 41)
    period = sorted(b-a for a, b in zip(times, times[1:]))[(len(times)-1)//2]
    return {'beats': times, 'energy': energy, 'active': active, 'bpm': 60 / period,
            'confidence': round(confidence, 3), 'beat_count': len(beats), 'reliable': reliable,
            'silence': max(rms) < .0015, 'analysis_hop_ms': 20}


def phase_at(t, beats):
    """Monotonic cubic Hermite phase, extrapolated linearly at track edges."""
    i = min(len(beats)-2, max(0, bisect.bisect_right(beats, t) - 1))
    h = beats[i+1] - beats[i]
    u = (t - beats[i]) / h
    if u < 0 or u > 1:
        return i + u
    d = 1 / h
    left = d if i == 0 else 2 / ((beats[i] - beats[i-1]) + h)
    right = d if i+2 == len(beats) else 2 / ((beats[i+2] - beats[i+1]) + h)
    return i + (-2*u**3 + 3*u**2) + (u**3 - 2*u*u + u) * h * left + (u**3 - u*u) * h * right


def arm_pose(phase, kind):
    c = math.cos(math.pi * phase)
    if kind == 0:
        return 38 - 31*c, 38 + 31*c
    if kind == 1:
        return 38 - 31*c, 38 - 31*c
    if kind == 2:
        return 38 - 31*c, 60 + 8*c
    return 60 + 8*c, 38 - 31*c


def synthesize(duration_ms, analysis, style, fold):
    stand = load_woody_catalog().stand_joints[:4]
    poses, phases = [], []
    duration = duration_ms / 1000
    strength = {'gentle': .55, 'natural': .85, 'intense': 1.}[style['intensity']] * style['amplitude']
    for tick in range(duration_ms // 50 + 1):
        t = tick * .05
        phase = phase_at(t - style['sync_offset_ms'] / 1000, analysis['beats']) / fold
        phases.append(phase)
        if style['algorithm'] == 'sway':
            arms = arm_pose(phase, 0)
            pitch = 40 + 10 * math.sin(math.pi * phase - .4)
        else:
            kind = 0
            if style['algorithm'] == 'performance':
                group = max(0, int(phase // 8))
                sequence = (1, 2, 3, 0)
                local = max(0., phase) - group * 8
                current = arm_pose(phase, sequence[group % 4])
                previous = arm_pose(phase, sequence[max(0, group-1) % 4])
                blend = ease(local / 3)
                arms = tuple(a*(1-blend) + b*blend for a, b in zip(previous, current))
            else:
                arms = arm_pose(phase, kind)
            pitch = 40 - 18 * math.cos(math.pi * phase)
        yaw = 80 + 30 * math.sin(math.pi * phase / 2 - .45)
        ei = min(len(analysis['energy']) - 1, max(0, round(t / .02)))
        gate = ease(min(t, duration-t) / min(2., duration/2))
        gate *= ease(analysis['active'][ei])
        gain = strength * (.8 + .2 * analysis['energy'][ei]) * gate
        if analysis['silence']:
            gain = 0.
        poses.append(tuple(s + gain * (q-s) for s, q in zip(stand, (*arms, pitch, yaw))))
    poses[0] = poses[-1] = tuple(stand)
    return poses, phases


def motion_rates(poses):
    velocities = [tuple((b[j]-a[j])/.05 for j in range(4)) for a, b in zip(poses, poses[1:])]
    vmax = [max((abs(v[j]) for v in velocities), default=0.) for j in range(4)]
    amax = [max((abs(b[j]-a[j])/.05 for a, b in zip(velocities, velocities[1:])), default=0.) for j in range(4)]
    return vmax, amax


def compress(poses, anchors, epsilon):
    """Four-channel time-domain RDP against the MCU linear segment model."""
    keep = set(anchors) | {0, len(poses)-1}
    ordered = sorted(keep)
    stack = list(zip(ordered, ordered[1:]))
    while stack:
        a, b = stack.pop()
        error, split = epsilon, None
        for i in range(a+1, b):
            f = (i-a)/(b-a)
            residual = max(abs(poses[i][j] - (poses[a][j] + f*(poses[b][j]-poses[a][j]))) for j in range(4))
            if residual > error:
                error, split = residual, i
        if split is not None:
            keep.add(split)
            stack.extend(((a, split), (split, b)))
    # Protocol speed field is limited to 199 ticks.
    ordered = sorted(keep)
    for a, b in zip(ordered, ordered[1:]):
        keep.update(range(a+199, b, 199))
    return sorted(keep)


from .motion_v5 import generated


@generated
def generate_groove_motion(audio_path, duration_ms, style, *, start_ms=0, audio_code=NO_AUDIO_CODE, _analysis=None, _budget_fold=1):
    if not 500 <= duration_ms <= 1800000 or not Path(audio_path).is_file():
        raise ValueError('音乐动作需要0.5秒～30分钟的有效音频')
    duration_ms = duration_ms // 50 * 50
    analysis = _analysis if _analysis is not None else analyze_music(audio_path, duration_ms, start_ms)
    definition = next(a for a in algorithms() if a['id'] == style['algorithm'])
    fold = definition['beat_divisor'] * (2 if style['pace'] == 'half' else 1) * _budget_fold
    if analysis['bpm'] / fold > 145:
        fold *= 2
    poses, phases = synthesize(duration_ms, analysis, style, fold)
    velocity_limits = (220., 220., 150., 150.)
    vmax, amax = motion_rates(poses)
    scale = min([1.] + [lim/max(v, 1e-9) for v, lim in zip(vmax, velocity_limits)] + [1500/max(a, 1e-9) for a in amax])
    if scale < .65:
        fold *= 2
        poses, phases = synthesize(duration_ms, analysis, style, fold)
        vmax, amax = motion_rates(poses)
        scale = min([1.] + [lim/max(v, 1e-9) for v, lim in zip(vmax, velocity_limits)] + [1500/max(a, 1e-9) for a in amax])
    catalog = load_woody_catalog()
    if scale < 1:
        poses = [tuple(catalog.stand_joints[j] + scale*(q[j]-catalog.stand_joints[j]) for j in range(4)) for q in poses]
    quantized = [tuple(round(v) for v in q) for q in poses]
    anchors = {0, len(poses)-1}
    for i in range(1, len(phases)):
        if math.floor(phases[i]) != math.floor(phases[i-1]):
            target = round(phases[i])
            anchors.add(i if abs(phases[i]-target) < abs(phases[i-1]-target) else i-1)
    epsilon = 1.
    if style['encoding'] == 'dense':
        indices = list(range(len(poses)))
    else:
        indices = compress(quantized, anchors, epsilon)
        while len(indices)-1 > MAX_FRAMES and epsilon < 4:
            epsilon = min(4., epsilon*1.4)
            indices = compress(quantized, anchors, epsilon)
    if len(indices)-1 > MAX_FRAMES:
        if style['encoding'] == 'keyframes' and _budget_fold < 8:
            # Keep the timing and large motion shape; use a slower subdivision
            # instead of discarding arbitrary beats or exceeding the error cap.
            return generate_groove_motion(audio_path, duration_ms, style, start_ms=start_ms, audio_code=audio_code, _analysis=analysis, _budget_fold=_budget_fold*2)
        raise ValueError('动作超过设备512KB预算，请选择长段插值、半速或缩短音频')
    steps = [(quantized[b] + catalog.stand_joints[4:], b-a, 0) for a, b in zip(indices, indices[1:])]
    checked = _validate(steps, catalog, duration_ms // 50)
    raw = b''.join(_serialize_frame(q, sp, dl, audio_code if i == 0 else NO_AUDIO_CODE) for i, (q, sp, dl) in enumerate(steps))
    source_hash = hashlib.sha256(Path(audio_path).read_bytes()).hexdigest()
    warnings = [] if analysis['reliable'] or analysis['silence'] else ['拍点置信度低，使用稳定律动；可切换舒展摇摆或调整速度']
    if _budget_fold > 1:
        warnings.append('为满足长音频动作容量，已自动降低动作速度；音乐拍点时间保持不变')
    checked.update(engine=ENGINE, source_action=f'{ENGINE}:{style["algorithm"]}@{definition["version"]}',
                   doll_id='MINI-WOODY', continuous=True, motion_type='music', intensity=style['intensity'],
                   algorithm=style['algorithm'], algorithm_name=definition['name'], algorithm_version=definition['version'],
                   settings=style, audio_sha256=source_hash, analysis_scope='whole_track', bpm=round(analysis['bpm'], 2),
                   beat_confidence=analysis['confidence'], beat_count=analysis['beat_count'],
                   beat_tracking='tracked' if analysis['reliable'] else 'low_confidence_fallback',
                   rhythm_fold=fold, amplitude_scale=round(scale, 4), encoding=style['encoding'],
                   compression_error_units=epsilon if style['encoding'] == 'keyframes' else 0,
                   frames=len(steps), bytes=len(raw), audio_duration_ms=duration_ms,
                   warnings=warnings)
    return raw, checked
