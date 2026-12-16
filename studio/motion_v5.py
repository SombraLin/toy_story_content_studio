"""Shared V5 trajectory pass for generated actions only, never imported user frames."""
from functools import lru_cache, wraps
from pathlib import Path
import hashlib
import math
import os

VERSION = 'v5'
MAX_FRAMES = 512 * 1024 // 59


@lru_cache(maxsize=1)
def motion_revision():
    """Fingerprint source and calibration changes independently of TTS caches."""
    base = Path(__file__).parent
    files = {*base.glob('*motion*.py'), *base.glob('*dance.py'), *base.glob('dolls/*.py'),
             *base.parent.glob('data/*poses*.json'), base/'speech_gesture.py',
             base/'performance_planner.py', base/'content_tracks.py', base/'music_sections.py',
             base/'creation_audio.py',base/'dialogue_creation.py',base/'debug_editor.py',
             base.parent/'scripts/publish_device_continuation.py',
             base/'music_analyzer.py', base/'segment_templates.py', base/'arrangement_plan.py',
             base.parent/'data/signature_motifs.json', base.parent/'data/motion_algorithms.json'}
    digest = hashlib.sha256()
    for path in sorted(files):
        digest.update(str(path.relative_to(base.parent)).encode())
        digest.update(path.read_bytes())
    library = Path(os.getenv('STUDIO_DEVICE_SERVICE_ROOT',base.parent.parent/'aliyun_realtime_mock'))
    catalog = library/'assets/action-library/current.json'
    if catalog.is_file():
        digest.update(catalog.read_bytes())
    return VERSION + '-' + digest.hexdigest()[:16]


def ease_parts(src, dst, ticks, velocities):
    """Ease into and out of a stop without shifting the arrival or the hold."""
    if ticks < 6 or max(abs(a-b) for a,b in zip(src,dst)) < 9:
        return None
    edge = ticks//3
    for fraction in (.22, .28):
        poses = [tuple(round(a+(b-a)*f) for a,b in zip(src,dst))
                 for f in (fraction,1-fraction)] + [tuple(dst)]
        parts = list(zip(poses,(edge,ticks-2*edge,edge)))
        if all(abs(b-a)*20 <= v*n + 1e-8
               for prev,(pose,n) in zip([src]+poses,parts)
               for a,b,v in zip(prev,pose,velocities)):
            return parts
    return None


def refine(raw, cfg, *, budget=MAX_FRAMES, start=None, keep_entry=False, closed=True, min_delta=0, extra=None):
    """Project targets onto velocity-feasible paths, then ease selected reversals.

    A backwards reachable interval reserves enough travel to return to stand.
    Original frame boundaries, trigger bytes, lamp states and hold durations survive.
    """
    if not raw or len(raw)%59 or len(raw)//59>budget:
        raise ValueError('动作帧长度或数量超出预算')
    rows = [bytearray(raw[i:i+59]) for i in range(0,len(raw),59)]
    stand = tuple(cfg['stand'][:4])
    vel = cfg['velocities'][:4]
    initial = tuple(start[:4]) if start is not None else stand
    if closed and tuple(rows[-1][7:11])!=stand:
        raise ValueError('动作没有回到角色待机位')
    distance = [0]*4
    changed = 0
    for row in reversed(rows):
        if row[0] or not 1<=row[55]<200:
            raise ValueError('无效动作帧或时间')
        for j,(lo,hi) in enumerate(cfg['limits'][:4]):
            if closed:
                lo=max(lo,stand[j]-distance[j])
                hi=min(hi,stand[j]+distance[j])
            value=max(lo,min(hi,row[7+j]))
            changed+=value!=row[7+j]
            row[7+j]=value
            distance[j]+=math.floor(vel[j]*row[55]/20+1e-9)
    prev=initial
    options=[]
    peak=0.
    for i,row in enumerate(rows):
        for j,v in enumerate(vel):
            cap=math.floor(v*row[55]/20+1e-9)
            value=max(prev[j]-cap,min(prev[j]+cap,row[7+j]))
            changed+=value!=row[7+j]
            row[7+j]=value
        dst=tuple(row[7:11])
        # A blink or mouth update is an atomic cue, not a body reversal.
        fixed_axis={'MINI-LOTSO':1,'MINI-REX':0}.get(cfg['doll_id']) if keep_entry else None
        if (not (keep_entry and i==0) and (fixed_axis is None or prev[fixed_axis]==dst[fixed_axis])
                and extra!=0):
            following=rows[i+1][7:11] if i+1<len(rows) else dst
            # Prioritize a hold, change of direction or final return over through-motion.
            reversal=sum((b-a)*(c-b)<0 for a,b,c in zip(prev,dst,following))
            if row[56] or reversal or i==len(rows)-1 or i==0 or tuple(following)==dst:
                parts=ease_parts(prev,dst,row[55],vel)
                if parts and all(max(abs(a-b) for a,b in zip(src,target))>=min_delta
                                 for src,(target,_) in zip([prev]+[p for p,_ in parts],parts)):
                    options.append((reversal+bool(row[56]),i,parts))
        prev=dst
    if closed and prev!=stand:
        raise ValueError('动作归位时间不足')
    if extra is not None:
        budget=min(budget,len(rows)+extra)
    chosen={i:parts for _,i,parts in sorted(options,key=lambda x:-x[0])[:(budget-len(rows))//2]}
    output=bytearray()
    prev=initial
    for i,row in enumerate(rows):
        parts=chosen.get(i,[(tuple(row[7:11]),row[55])])
        for k,(pose,ticks) in enumerate(parts):
            frame=row.copy()
            frame[7:11]=bytes(pose)
            frame[55]=ticks
            if k<len(parts)-1:
                frame[56]=0
            if k:
                frame[57:59]=b'\xfc\xfc'
            output.extend(frame)
            peak=max(peak,max(abs(a-b)*20/ticks for a,b in zip(prev,pose)))
            prev=pose
    return bytes(output),dict(eased_moves=len(chosen),limited_axes=changed,max_joint_velocity=round(peak,2))


def finalize(raw,diag,role,*,budget=MAX_FRAMES,speech=False):
    if diag.get('motion_revision')==motion_revision():
        return raw,diag
    from .debug_editor import profile
    from .dolls import doll_id_for_role
    did=doll_id_for_role(role)
    cfg=profile(did)
    # Protect the first speaking pose, its hold and the jaw cadence.
    if speech:
        cfg={**cfg,'velocities':[v*.92 for v in cfg['velocities']]}
    algo=diag.get('algorithm','')
    if algo=='dynamic_tempo_rhythm':
        cfg={**cfg,'velocities':[min(v,220.) for v in cfg['velocities']]}
    # Already fitted continuous curves must stay within their compression tolerance.
    extra=0 if 'compression_error_units' in diag else max(2,len(raw)//(59*4))
    raw,stats=refine(raw,cfg,budget=budget,keep_entry=speech,extra=extra,
                     min_delta=10 if algo=='custom_choreo' else 0)
    if 'chest_light' in diag:
        diag['chest_light'].update(total_frames=len(raw)//59,on_frames=sum(bool(v) for v in raw[11::59]))
    diag=dict(diag, motion_version=VERSION,motion_revision=motion_revision(),doll_id=did,
              trajectory=stats,frames=len(raw)//59,frame_count=len(raw)//59,bytes=len(raw),
              max_joint_velocity=stats['max_joint_velocity'])
    if 'unique_pose_count' in diag:
        diag['unique_pose_count']=len({raw[i+7:i+55] for i in range(0,len(raw),59)})
    if 'delay_frame_count' in diag:
        diag['delay_frame_count']=sum(bool(d) for d in raw[56::59])
    return raw,diag


def generated(fn):
    """Apply once, including when a generator recursively reduces its frame budget."""
    @wraps(fn)
    def run(*args,**kwargs):
        raw,diag=fn(*args,**kwargs)
        role=kwargs.get('role') or diag.get('role') or diag['doll_id']
        return finalize(raw,diag,role)
    return run


def connect_lines(rows, first, end, next_first, config):
    """Blend only generated speech tails, preserving every audio/gesture deadline."""
    stand = tuple(config['stand'])
    velocities = config['velocities']
    if end-first<2 or next_first>=len(rows):
        return False
    opening=tuple(rows[next_first][7:11])
    if opening==stand:
        return False
    # The last 550ms are reserved for release. Never alter a held accent or a pause.
    cursor=end
    ticks=0
    while cursor>first+1 and ticks+rows[cursor-1][55]<=11 and not rows[cursor-1][56]:
        cursor-=1
        ticks+=rows[cursor][55]
    source=tuple(rows[cursor-1][7:11])
    if not ticks or source==stand:
        return False
    ignore={'MINI-REX':0,'MINI-LOTSO':1}.get(config['doll_id'])
    for keep in (.64,.45,.25):
        rest=tuple(round(a+(b-a)*keep) if j!=ignore else a for j,(a,b) in enumerate(zip(stand,source)))
        if rest==stand:
            continue
        prev=source
        changes=[]
        passed=0
        for i in range(cursor,next_first+1):
            row=rows[i]
            passed+=row[55]
            u=min(1.,passed/ticks)
            dst=opening if i==next_first else tuple(round(a+(b-a)*u) for a,b in zip(source,rest))
            if any(abs(a-b)*20>v*row[55]*.92+1e-8 for a,b,v in zip(prev,dst,velocities)):
                break
            changes.append((row,dst))
            prev=dst
        else:
            for row,dst in changes:
                row[7:11]=bytes(dst)
            return True
    return False
