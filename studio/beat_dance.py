"""Beat-anchored Buzz choreography. No inferred downbeats or semantic sections.

The beat clock never depends on intensity or motor feasibility. Individual joint
excursions shrink when necessary; musical anchors are never skipped or retimed.
"""
from __future__ import annotations
import array
import cmath
import hashlib
import math
import subprocess
import sys
from pathlib import Path
from .groove_motion import compress, ease, phase_at, motion_rates
from .motion_library import algorithms
from .woody_speech_motion import _moving_average, _percentile, _serialize_frame, _validate, load_speech_catalog

ENGINE = 'buzz_beat_dance_v1'
MAX_FRAMES = (512 * 1024) // 59


def analyze_beats(path, duration_ms, start_ms=0, *, include_features=False):
    # Centred 64ms FFT windows, 20ms hop: spectral flux distinguishes instrument
    # attacks even where the whole-track volume envelope is almost flat.
    cmd = ['ffmpeg', '-v', 'error', '-nostdin']
    if start_ms: cmd += ['-ss', str(start_ms/1000)]
    cmd += ['-i', str(path), '-t', str(duration_ms/1000), '-vn', '-ac', '1', '-ar', '8000', '-f', 's16le', 'pipe:1']
    raw = subprocess.run(cmd, capture_output=True, check=True, timeout=180).stdout
    pcm = array.array('h'); pcm.frombytes(raw[:len(raw)//2*2])
    if sys.byteorder != 'little': pcm.byteswap()
    del raw
    size=512
    reverse=[int(f'{i:09b}'[::-1],2) for i in range(size)]
    window=[.5-.5*math.cos(2*math.pi*i/(size-1)) for i in range(size)]
    stages=[(width,[cmath.exp(-2j*math.pi*j/width) for j in range(width//2)]) for width in (2,4,8,16,32,64,128,256,512)]
    previous=[0.]*257; flux=[]; flux_low=[]; flux_mid=[]; flux_high=[]; rms=[]; timbre=[]
    for center in range(0,len(pcm),160):
        values=[pcm[k]*window[i] if 0<=(k:=center+i-size//2)<len(pcm) else 0. for i in range(size)]
        spectrum=[complex(values[r]) for r in reverse]
        for width,twiddles in stages:
            half=width//2
            for at in range(0,size,width):
                for j,w in enumerate(twiddles):
                    u=spectrum[at+j];v=spectrum[at+j+half]*w
                    spectrum[at+j]=u+v;spectrum[at+j+half]=u-v
        magnitudes=[math.log1p(abs(v)/3000) for v in spectrum[:257]]
        diffs=[max(0.,magnitudes[i]-previous[i]) for i in range(241)]
        flux.append(sum(diffs[3:240]))
        flux_low.append(sum(diffs[3:13]))
        flux_mid.append(sum(diffs[13:96]))
        flux_high.append(sum(diffs[96:240]))
        if include_features:
            timbre.append([sum(magnitudes[a:b])/(b-a) for a,b in ((3,7),(7,13),(13,25),(25,49),(49,81),(81,121),(121,177),(177,241))])
        previous=magnitudes
        block=pcm[center:center+160]
        rms.append(math.sqrt(sum(v*v for v in block)/max(1,len(block)))/32768)
    del pcm
    if not rms: rms,flux,flux_low,flux_mid,flux_high=[0.],[0.],[0.],[0.],[0.]
    n=len(rms)
    baseline=_moving_average(flux,17)
    onset=[max(0.,v-.8*b) for v,b in zip(flux,baseline)]
    scale=max(1e-8,_percentile(sorted(onset),95))
    threshold=max(.0015,_percentile(sorted(rms),90)*.035)
    onset=[min(3.,v/scale) if rms[i]>=threshold else 0. for i,v in enumerate(onset)]
    power = sum(v*v for v in onset)/n
    raw_corr = {}
    candidates = []
    for lag in range(15, 53):
        raw_corr[lag] = sum(onset[i]*onset[i-lag] for i in range(lag, n))/max(1, n-lag)
    for lag in range(17, 51):
        prior = math.exp(-.2*math.log((3000/lag)/110)**2)
        candidates.append((raw_corr[lag]*prior, lag))
    peaks = [(s, l) for s, l in candidates if raw_corr[l] >= raw_corr[l-1] and raw_corr[l] >= raw_corr[l+1]]
    if peaks:
        score, lag = max(peaks)
    else:
        mid_candidates = [(s, l) for s, l in candidates if l >= 25]
        score, lag = max(mid_candidates) if mid_candidates else max(candidates)
    # Octave disambiguation: prefer fundamental beat in 60..120 BPM when 2*lag is strongly supported.
    if lag < 25 and 2*lag <= 50 and raw_corr[2*lag] >= 0.72 * raw_corr[lag]:
        lag = 2 * lag
        prior = math.exp(-.2*math.log((3000/lag)/110)**2)
        score = raw_corr[lag] * prior
    confidence = min(1.,score/max(1e-8,power))
    background=sorted(v for v,_ in candidates)[len(candidates)//2]
    prominence=max(0.,(score-background)/max(1e-8,score))
    onset_mean = sum(onset)/max(1, n)
    onset_p95 = _percentile(sorted(onset), 95)
    crest = onset_p95 / max(1e-6, onset_mean)
    tot_band = max(1e-6, sum(flux_low) + sum(flux_mid) + sum(flux_high))
    perc_band_ratio = (sum(flux_low) + sum(flux_high)) / tot_band
    percussiveness = round(min(1., max(0., 0.55 * min(1., max(0., (crest - 1.5) / 3.5)) + 0.45 * min(1., perc_band_ratio / 0.55))), 3)
    # DP chooses the musical phase from onsets, rather than a fixed start offset.
    best, back = [0.]*n, [-1]*n
    intervals = [(d, 30*math.log(d/lag)**2) for d in range(max(2,round(lag*.8)),round(lag*1.2)+1)]
    for i in range(n):
        value, previous = 0., -1
        for d,penalty in intervals:
            if i>=d and best[i-d]-penalty>value: value,previous=best[i-d]-penalty,i-d
        best[i]=onset[i]+value;back[i]=previous
    beats=[]
    if power>.0001 and n>lag*3:
        at=max(range(max(0,n-lag*2),n),key=lambda i:best[i])
        while at>=0: beats.append(at*.02);at=back[at]
        beats.reverse()
    reliable=len(beats)>=8 and confidence>=.12 and prominence>=.08
    # Preserve tracked local timing; don't smooth beat locations off the onsets.
    clock=beats if reliable else [0.,.5]
    periods=sorted(b-a for a,b in zip(clock,clock[1:]))
    energy=_moving_average(rms,51);lo=_percentile(sorted(energy),15);hi=_percentile(sorted(energy),90)
    energy=[max(0.,min(1.,(v-lo)/max(1e-8,hi-lo))) for v in energy]
    result = {'beats':clock,'bpm':60/periods[len(periods)//2], 'confidence':round(confidence,3),
            'beat_count':len(beats),'tempo_prominence':round(prominence,3),'percussiveness':percussiveness,'reliable':reliable,'energy':energy,
            'active':_moving_average([float(v>=threshold) for v in rms],101),
            'silence':max(rms)<.0015, 'analysis_hop_ms':20}
    if include_features:result.update(timbre_features=timbre,rms_envelope=rms,onset_envelope=onset)
    return result


def make_energy_gate(analysis: dict):
    """Return a callable(t_sec) -> float in [0.0, 1.0] for silence/quiet attenuation."""
    if analysis.get('silence'):
        return lambda _t: 0.0
    rms = analysis.get('rms_envelope') or []
    if not rms:
        return lambda _t: 1.0
    pos = sorted(v for v in rms if v > 0.0015)
    if not pos:
        return lambda _t: 0.0
    ref_rms = pos[int(0.75 * (len(pos) - 1))]
    silence_thresh = max(0.003, 0.06 * ref_rms)
    quiet_thresh = max(0.010, 0.25 * ref_rms)
    hop_s = (analysis.get('analysis_hop_ms') or 20) / 1000.0
    half_win = max(1, int(round(0.18 / hop_s)))
    n = len(rms)

    def _gain(t_sec: float) -> float:
        idx = int(round(t_sec / hop_s))
        i0 = max(0, idx - half_win)
        i1 = min(n, idx + half_win + 1)
        if i0 >= i1:
            return 0.0
        local = sum(rms[i0:i1]) / (i1 - i0)
        if local <= silence_thresh:
            return 0.0
        if local >= quiet_thresh:
            return 1.0
        return 0.20 + 0.80 * ((local - silence_thresh) / max(1e-6, quiet_thresh - silence_thresh))

    return _gain


def append_hold_move(steps: list, target: tuple[int, ...], gap: int, move_ticks: int = 12) -> None:
    """Move to target within move_ticks and hold target for any remaining silence/wait."""
    if gap <= 0:
        return
    if gap <= 16:
        steps.append((target, gap, 0))
        return
    mt = min(gap, max(4, min(198, move_ticks)))
    rem = gap - mt
    if rem % 2 == 1:
        if mt < 199 and rem >= 1:
            mt += 1
            rem -= 1
        elif mt > 1:
            mt -= 1
            rem += 1
    first_dl = min(255, rem // 2)
    steps.append((target, mt, first_dl))
    rem -= first_dl * 2
    while rem > 0:
        if rem > 199:
            hold_sp = 198 if (rem - 198) % 2 == 0 else 199
            hold_dl = min(255, (rem - hold_sp) // 2)
            steps.append((target, hold_sp, hold_dl))
            rem -= hold_sp + hold_dl * 2
        else:
            steps.append((target, rem, 0))
            rem = 0


def _arms(phase, kind):
    # Limits come from the existing Buzz catalog; these stay inside that envelope.
    c=math.cos(math.pi*phase/2)  # full cycle four beats; extrema on every second beat
    if kind==0:return (102-57*c,102+57*c)
    if kind==1:return (102-57*c,102-57*c)
    if kind==2:return (102-57*c,139+19*c)
    return (139+19*c,102-57*c)


def synthesize(duration_ms, analysis, style):
    stand=load_speech_catalog('buzz').stand_joints[:4]
    strength={'gentle':.55,'natural':.85,'intense':1.}[style['intensity']]*style['amplitude']
    poses=[]; phases=[]; sections=[]
    half=2 if style['pace']=='half' else 1
    duration=duration_ms/1000
    for tick in range(duration_ms//50+1):
        t=tick*.05; music_phase=phase_at(t-style['sync_offset_ms']/1000,analysis['beats'])
        p=music_phase/half;phases.append(p)
        ei=min(len(analysis['energy'])-1,max(0,round(t/.02)))
        energy=analysis['energy'][ei]
        # Small beat layer survives all large gestures, even when arms change motif.
        pitch=54-12*math.cos(2*math.pi*p)
        yaw=90+13*math.sin(math.pi*p/2)
        if style['algorithm']=='buzz_beat_a':
            c=math.cos(math.pi*p);arms=(139-23*c,139+23*c)
        elif style['algorithm']=='buzz_beat_b':arms=_arms(p,0)
        else:
            group=max(0,int(p//16));local=max(0.,p)-group*16
            if not sections or sections[-1]['group']!=group:
                sections.append({'group':group,'start_ms':round(t*1000),'energy':round(energy,3),
                                 'motif':(0,1,2,3)[group%4]})
            kind=group%4;current=_arms(p,kind);previous=_arms(p,max(0,group-1)%4)
            blend=ease(local/2)
            # Energy-based dynamics, not a claim of verse/chorus recognition.
            arms=tuple(139+(a*(1-blend)+b*blend-139)*(.72+.28*energy) for a,b in zip(previous,current))
            yaw=90+(18+8*energy)*math.sin(math.pi*p/4)
        gate=ease(min(t,duration-t)/min(2.,duration/2))*ease(analysis['active'][ei])
        gain=0. if analysis['silence'] else strength*gate
        poses.append(tuple(s+gain*(q-s) for s,q in zip(stand,(*arms,pitch,yaw))))
    poses[0]=poses[-1]=stand
    return poses,phases,sections


from .motion_v5 import generated


@generated
def generate_beat_dance(path,duration_ms,style,*,start_ms=0,audio_code=0xFCFC,_analysis=None):
    if not 500<=duration_ms<=1800000 or not Path(path).is_file():raise ValueError('音乐动作需要0.5秒～30分钟的有效音频')
    duration_ms=duration_ms//50*50
    analysis=_analysis if _analysis is not None else analyze_beats(path,duration_ms,start_ms)
    poses,phases,sections=synthesize(duration_ms,analysis,style)
    cat=load_speech_catalog('buzz');stand=cat.stand_joints
    vmax,amax=motion_rates(poses)
    # Shrink each joint about its resting position, so an expensive head accent
    # does not suppress the arms. Never fold the clock or drop individual beats.
    scales=[min(1.,min(limit,cat.max_joint_velocities[j]-20)/max(1e-9,vmax[j]),1500/max(1e-9,amax[j])) for j,limit in enumerate((240.,240.,140.,140.))]
    poses=[tuple(stand[j]+scales[j]*(q[j]-stand[j]) for j in range(4)) for q in poses]
    quantized=[tuple(round(v) for v in q) for q in poses]
    anchors={0,len(poses)-1}
    # Anchor both beat and half-beat to preserve accents after compression.
    for i in range(1,len(phases)):
        if math.floor(2*phases[i])!=math.floor(2*phases[i-1]):
            target=round(2*phases[i])/2
            anchors.add(i if abs(phases[i]-target)<abs(phases[i-1]-target) else i-1)
    epsilon=1.
    indices=list(range(len(poses))) if style['encoding']=='dense' else compress(quantized,anchors,epsilon)
    if len(indices)-1>MAX_FRAMES:raise ValueError('动作超过设备512KB预算，请缩短音频；不会自动跳过音乐拍点')
    steps=[(quantized[b]+stand[4:],b-a,0) for a,b in zip(indices,indices[1:])]
    checked=_validate(steps,cat,duration_ms//50)
    raw=b''.join(_serialize_frame(q,sp,dl,audio_code if i==0 else 0xFCFC) for i,(q,sp,dl) in enumerate(steps))
    definition=next((a for a in algorithms() if a['id']==style['algorithm']),{'id':style['algorithm'],'name':style['algorithm'],'version':'1.0.0'})
    warnings=[] if analysis['reliable'] or analysis['silence'] else ['拍点置信度低，当前使用120 BPM稳定律动，不能保证踩点']
    checked.update(engine=ENGINE,source_action=f'{ENGINE}:{style["algorithm"]}@{definition["version"]}',doll_id='MINI-BUZZ',
                   continuous=True,motion_type='music',intensity=style['intensity'],algorithm=style['algorithm'],
                   algorithm_name=definition['name'],algorithm_version=definition['version'],settings=style,
                   audio_sha256=hashlib.sha256(Path(path).read_bytes()).hexdigest(),analysis_scope='whole_track',
                   analysis_hop_ms=20,bpm=round(analysis['bpm'],2),beat_confidence=analysis['confidence'],
                   beat_count=analysis['beat_count'],tempo_prominence=analysis.get('tempo_prominence'),beat_times_ms=[round(t*1000) for t in analysis['beats']],
                   beat_tracking='tracked' if analysis['reliable'] else 'low_confidence_fallback',
                   rhythm_fold=2 if style['pace']=='half' else 1,skipped_beats=0,joint_amplitude_scales=[round(s,4) for s in scales],
                   phrase_groups=sections,phrase_basis='16 tracked beats; energy dynamics; no inferred downbeat or semantic sections',
                   encoding=style['encoding'],compression_error_units=epsilon if style['encoding']=='keyframes' else 0,
                   frames=len(steps),bytes=len(raw),warnings=warnings)
    return raw,checked
