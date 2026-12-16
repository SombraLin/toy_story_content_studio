"""Sparse choreography: slow preparation, selected impacts, short groups, rest.

Timing/section decisions live in arrangement_plan; this Buzz renderer uses the
existing joint catalog and protocol. No continuous underlying nodding layer.
"""
from __future__ import annotations
import bisect
import hashlib
import math
from pathlib import Path
from .arrangement_plan import resolve_plan
from .beat_dance import analyze_beats, make_energy_gate, MAX_FRAMES
from .groove_motion import compress, ease, motion_rates
from .motion_library import algorithms
from .woody_speech_motion import load_speech_catalog, _serialize_frame, _validate

ENGINE='arranged_music_v1'
VELOCITY=(240.,240.,140.,140.)
ACCELERATION=1500.
COMPRESSION_TOLERANCE=3.5
MIN_STEP_DELTA=12
MAX_STEP_TICKS=180
JOINT_PHASE_LAGS=(0,1,-1,-2)


def _curve(kind:str,u:float)->float:
    """Select velocity profile by motion semantics instead of uniform ease()."""
    if kind=='impact':return 0.25*u+0.75*u*u
    if kind in ('intro_prepare','prepare'):return u*u*(1.5-0.5*u)
    if kind=='accompany':return 0.5-0.5*math.cos(math.pi*u)
    return ease(u)


def _curve_limits(kind:str)->tuple[float,float]:
    if kind=='impact':return (1.75,1.5)
    if kind in ('intro_prepare','prepare'):return (1.5,3.0)
    if kind=='accompany':return (math.pi*0.5,math.pi*math.pi*0.5)
    return (1.875,5.774)


def _enforce_velocity_limits(poses,limits,max_joint_velocities):
    n=len(poses)
    if n<=2:return poses
    max_step=[max(1.0,(max_joint_velocities[j]-25.0)*0.05) for j in range(4)]
    buf=[list(q) for q in poses]
    for t in range(1,n-1):
        for j in range(4):
            lo=max(float(limits[j][0]),buf[t-1][j]-max_step[j]);hi=min(float(limits[j][1]),buf[t-1][j]+max_step[j])
            buf[t][j]=max(lo,min(hi,buf[t][j]))
    for t in range(n-2,0,-1):
        for j in range(4):
            lo=max(float(limits[j][0]),buf[t+1][j]-max_step[j]);hi=min(float(limits[j][1]),buf[t+1][j]+max_step[j])
            buf[t][j]=max(lo,min(hi,buf[t][j]))
    return [tuple(q) for q in buf]


def apply_joint_phase_lag(poses,sync_ticks,limits,max_joint_velocities,lags=JOINT_PHASE_LAGS,ramp_ticks=6):
    n=len(poses)
    if n<=4:return poses
    anchors=sync_ticks|{0,n-1};out=list(poses)
    for t in range(1,n-1):
        nearest=min(abs(t-a) for a in anchors)
        blend=min(1.0,max(0.0,(nearest-1)/float(max(1,ramp_ticks))))
        if blend<=0.0:continue
        q=[]
        for j in range(4):
            src_t=min(n-1,max(0,t-lags[j]))
            v=poses[t][j]+blend*(poses[src_t][j]-poses[t][j])
            q.append(max(float(limits[j][0]),min(float(limits[j][1]),v)))
        out[t]=tuple(q)
    out[0]=poses[0];out[-1]=poses[-1]
    return _enforce_velocity_limits(out,limits,max_joint_velocities)


def _split_long_spans(indices,max_ticks=MAX_STEP_TICKS):
    if len(indices)<=1:return indices
    out=[indices[0]]
    for idx in indices[1:]:
        prev=out[-1];span=idx-prev
        if span>max_ticks:
            parts=math.ceil(span/max_ticks)
            for k in range(1,parts):out.append(prev+round(span*k/parts))
        out.append(idx)
    return out


def coalesce_steps(quantized,indices,hard_anchors,*,min_delta=MIN_STEP_DELTA,max_ticks=MAX_STEP_TICKS):
    if len(indices)<=2:return _split_long_spans(indices,max_ticks)
    kept=[indices[0]];last_pos=len(indices)-1
    for k in range(1,last_pos):
        idx=indices[k];prev=kept[-1];nxt=indices[k+1]
        if idx in hard_anchors or idx-prev>=max_ticks or nxt-prev>max_ticks:
            kept.append(idx);continue
        if max(abs(quantized[idx][j]-quantized[prev][j]) for j in range(4))<min_delta:continue
        kept.append(idx)
    if kept[-1]!=indices[-1]:kept.append(indices[-1])
    return _split_long_spans(kept,max_ticks)


def _tick(t):return int(round(t/50))


def _time_at_phase(phase,beats):
    i=min(len(beats)-2,max(0,math.floor(phase)))
    return (beats[i]+(phase-i)*(beats[i+1]-beats[i]))*1000


def quiet_gain(t,ranges):
    gain=1.
    for r in ranges:
        a,b,q=r['start_ms'],r['end_ms'],r['gain']
        if a-1000<=t<a:gain*=1-(1-q)*ease((t-a+1000)/1000)
        elif a<=t<=b:gain*=q
        elif b<t<b+1000:gain*=q+(1-q)*ease((t-b)/1000)
    return gain


def _role_rig(role: str):
    """Return calibrated or catalog-derived joint rig (limits, velocities, poses) for any role."""
    r = (role or 'buzz').strip().lower()
    if r == 'eve':
        from .doll_motion import load_doll_catalog
        from .woody_speech_motion import WoodyCatalog, PoseDef
        dcat = load_doll_catalog('eve')
        pool_all = (dcat.stand_joints,) + dcat.poses_low + dcat.poses_mid + dcat.poses_high
        limits = tuple((min(p[j] for p in pool_all), max(p[j] for p in pool_all)) for j in range(48))
        stand_4 = tuple(float(v) for v in dcat.stand_joints[:4])
        cat_shim = WoodyCatalog(
            stand_pose_id='stand',
            max_joint_velocities=dcat.max_joint_velocities,
            poses={'stand': PoseDef('stand', dcat.stand_joints, 'stand', 'center', 'mid', 0.0, ('stand',))},
            limits=limits,
        )
        # EVE [s0=L_arm(10..170,stand=170), s1=R_arm(10..170,stand=170), s2=pitch(40..140,stand=50), s3=yaw(10..160,stand=95), s4=chest_light(0/1)]
        return {
            'cat': cat_shim, 'limits': limits, 'max_vels': dcat.max_joint_velocities,
            'stand_full': dcat.stand_joints, 'stand': stand_4,
            'vel_table': (360., 360., 220., 280.), 'accel': 2200.,
            'base': (155., 155., 55., 95.), 'ready': (25., 25., 115., 95.),
            'hits': ((155., 155., 120., 95.), (155., 45., 95., 50.), (45., 155., 95., 140.), (155., 155., 115., 95.), (25., 25., 130., 95.)),
            'motifs': (
                ((35., 35., 120., 95.), (155., 155., 45., 95.)),
                ((30., 155., 105., 40.), (145., 160., 50., 70.)),
                ((155., 30., 105., 150.), (160., 145., 50., 120.)),
            ),
            'intro': ((120., 155., 70., 75.), (85., 125., 90., 115.), (120., 75., 100., 75.), (25., 25., 115., 95.)),
            'arm_indices': (0, 1),
        }
    if r == 'walle':
        from .doll_motion import load_doll_catalog
        from .woody_speech_motion import WoodyCatalog, PoseDef
        dcat = load_doll_catalog('walle')
        pool_all = (dcat.stand_joints,) + dcat.poses_low + dcat.poses_mid + dcat.poses_high
        limits = tuple((min(p[j] for p in pool_all), max(p[j] for p in pool_all)) for j in range(48))
        stand_4 = tuple(float(v) for v in dcat.stand_joints[:4])
        cat_shim = WoodyCatalog(
            stand_pose_id='stand',
            max_joint_velocities=dcat.max_joint_velocities,
            poses={'stand': PoseDef('stand', dcat.stand_joints, 'stand', 'center', 'mid', 0.0, ('stand',))},
            limits=limits,
        )
        # WALL-E [s0=L_arm(10..155,stand=155), s1=R_arm(10..155,stand=155), s2=head_pitch(10..140,stand=70), s3=head_yaw(10..150,stand=90)]
        return {
            'cat': cat_shim, 'limits': limits, 'max_vels': dcat.max_joint_velocities,
            'stand_full': dcat.stand_joints, 'stand': stand_4,
            'vel_table': (320., 320., 220., 260.), 'accel': 2000.,
            'base': (145., 145., 70., 90.), 'ready': (25., 25., 115., 90.),
            'hits': ((145., 145., 25., 90.), (145., 45., 40., 45.), (45., 145., 40., 135.), (145., 145., 25., 90.), (25., 25., 125., 90.)),
            'motifs': (
                ((35., 35., 115., 90.), (145., 145., 30., 90.)),
                ((30., 145., 105., 40.), (135., 150., 40., 68.)),
                ((145., 30., 105., 140.), (150., 135., 40., 112.)),
            ),
            'intro': ((115., 145., 55., 70.), (80., 115., 95., 110.), (115., 70., 85., 70.), (25., 25., 115., 90.)),
            'arm_indices': (0, 1),
        }
    if r == 'lotso':
        from .doll_motion import load_doll_catalog
        from .woody_speech_motion import WoodyCatalog, PoseDef
        dcat = load_doll_catalog('lotso')
        pool_all = (dcat.stand_joints,) + dcat.poses_low + dcat.poses_mid + dcat.poses_high
        limits = tuple((min(p[j] for p in pool_all), max(p[j] for p in pool_all)) for j in range(48))
        stand_4 = tuple(float(v) for v in dcat.stand_joints[:4])
        cat_shim = WoodyCatalog(
            stand_pose_id='stand',
            max_joint_velocities=dcat.max_joint_velocities,
            poses={'stand': PoseDef('stand', dcat.stand_joints, 'stand', 'center', 'mid', 0.0, ('stand',))},
            limits=limits,
        )
        # Lotso [s0=brow/ear(10..70), s1=eye(110..180,180=open), s2=R_arm(30..180), s3=L_arm(10..180)]
        # Hands-first rhythm with brow lift & brief blink accents (never hold eyes closed)
        return {
            'cat': cat_shim, 'limits': limits, 'max_vels': dcat.max_joint_velocities,
            'stand_full': dcat.stand_joints, 'stand': stand_4,
            'vel_table': (200., 200., 350., 400.), 'accel': 2000.,
            'base': (10., 180., 162., 162.), 'ready': (65., 180., 42., 42.),
            'hits': ((10., 180., 168., 168.), (55., 130., 168., 70.), (55., 130., 70., 168.), (10., 180., 168., 168.), (65., 180., 172., 172.)),
            'motifs': (
                ((60., 180., 48., 48.), (10., 180., 164., 164.)),
                ((50., 180., 164., 38.), (10., 130., 168., 152.)),
                ((50., 180., 38., 164.), (10., 130., 152., 168.)),
            ),
            'intro': ((30., 180., 140., 140.), (45., 180., 100., 110.), (55., 180., 70., 70.), (65., 180., 42., 42.)),
            'arm_indices': (2, 3),
        }
    if r in ('woody', 'buzz', 'jessie'):
        cat = load_speech_catalog(r)
        stand = tuple(float(v) for v in cat.stand_joints[:4])
        if r == 'woody':
            return {
                'cat': cat, 'limits': cat.limits, 'max_vels': cat.max_joint_velocities,
                'stand_full': cat.stand_joints, 'stand': stand,
                'vel_table': (260., 260., 260., 360.), 'accel': 1800.,
                'base': (64., 64., 42., 80.), 'ready': (8., 8., 66., 80.),
                'hits': ((64., 64., 14., 80.), (64., 34., 18., 62.), (34., 64., 18., 98.), (64., 64., 14., 80.), (66., 66., 10., 80.)),
                'motifs': (
                    ((16., 16., 62., 80.), (64., 64., 22., 80.)),
                    ((12., 64., 58., 48.), (60., 66., 24., 68.)),
                    ((64., 12., 58., 112.), (66., 60., 24., 92.)),
                ),
                'intro': ((44., 62., 48., 68.), (28., 48., 56., 94.), (46., 26., 54., 68.), (8., 8., 66., 80.)),
                'arm_indices': (0, 1),
            }
        if r == 'jessie':
            return {
                'cat': cat, 'limits': cat.limits, 'max_vels': cat.max_joint_velocities,
                'stand_full': cat.stand_joints, 'stand': stand,
                'vel_table': (250., 280., 245., 340.), 'accel': 1800.,
                'base': (24., 60., 24., 58.), 'ready': (96., 60., 96., 60.),
                'hits': ((24., 60., 24., 14.), (24., 42., 62., 18.), (62., 78., 24., 18.), (24., 60., 24., 14.), (22., 60., 22., 10.)),
                'motifs': (
                    ((88., 60., 88., 58.), (26., 60., 26., 24.)),
                    ((92., 34., 24., 56.), (28., 50., 22., 26.)),
                    ((24., 86., 92., 56.), (22., 70., 28., 26.)),
                ),
                'intro': ((42., 46., 26., 56.), (62., 74., 46., 58.), (44., 48., 70., 58.), (96., 60., 96., 60.)),
                'arm_indices': (0, 2),
            }
        # buzz
        return {
            'cat': cat, 'limits': cat.limits, 'max_vels': cat.max_joint_velocities,
            'stand_full': cat.stand_joints, 'stand': stand,
            'vel_table': (460., 446., 230., 280.), 'accel': 2600.,
            'base': (158., 158., 60., 90.), 'ready': (32., 32., 80., 90.),
            'hits': ((154., 154., 28., 90.), (158., 92., 30., 68.), (92., 158., 30., 112.), (154., 154., 28., 90.), (158., 158., 24., 90.)),
            'motifs': (
                ((52., 52., 80., 90.), (154., 154., 36., 90.)),
                ((48., 154., 80., 46.), (148., 160., 38., 72.)),
                ((154., 48., 80., 134.), (160., 148., 38., 108.)),
            ),
            'intro': ((118., 154., 68., 78.), (82., 126., 76., 104.), (122., 78., 72., 78.), (32., 32., 80., 90.)),
            'arm_indices': (0, 1),
        }

    # rex / alien / lotso: derive safe bounds and poses from factory action-library catalog
    from .doll_motion import load_doll_catalog
    from .woody_speech_motion import WoodyCatalog, PoseDef
    dcat = load_doll_catalog(r)
    pool_all = (dcat.stand_joints,) + dcat.poses_low + dcat.poses_mid + dcat.poses_high
    limits = tuple((min(p[j] for p in pool_all), max(p[j] for p in pool_all)) for j in range(48))
    stand_4 = tuple(float(v) for v in dcat.stand_joints[:4])
    cat_shim = WoodyCatalog(
        stand_pose_id='stand',
        max_joint_velocities=dcat.max_joint_velocities,
        poses={'stand': PoseDef('stand', dcat.stand_joints, 'stand', 'center', 'mid', 0.0, ('stand',))},
        limits=limits,
    )
    lo = [tuple(float(v) for v in p[:4]) for p in dcat.poses_low]
    mid = [tuple(float(v) for v in p[:4]) for p in dcat.poses_mid]
    hi = [tuple(float(v) for v in p[:4]) for p in dcat.poses_high]
    base = lo[0]
    ready = hi[-1]
    hits = tuple((mid[k % len(mid)] if k % 2 == 0 else lo[k % len(lo)]) for k in range(5))
    motifs = (
        (hi[0 % len(hi)], lo[0 % len(lo)]),
        (mid[0 % len(mid)], lo[1 % len(lo)]),
        (hi[1 % len(hi)], mid[1 % len(mid)]),
    )
    intro = (lo[0], mid[0], hi[0], ready)
    vel_table = tuple(max(60., v - 25.) for v in dcat.max_joint_velocities[:4])
    return {
        'cat': cat_shim, 'limits': limits, 'max_vels': dcat.max_joint_velocities,
        'stand_full': dcat.stand_joints, 'stand': stand_4,
        'vel_table': vel_table, 'accel': 1800.,
        'base': base, 'ready': ready, 'hits': hits, 'motifs': motifs, 'intro': intro,
        'arm_indices': (),
    }


def build_trajectory(duration_ms,analysis,style,plan,role='buzz'):
    rig=_role_rig(role)
    cat=rig['cat'];stand=rig['stand']
    strength={'gentle':.55,'natural':.85,'intense':1.}[style['intensity']]*style['amplitude']
    transform=lambda q:tuple(s+strength*(v-s) for s,v in zip(stand,q))
    ready=transform((146,146,74,90));base=transform((144,144,64,90))
    hits=[transform(q) for q in ((43,43,32,90),(44,140,34,78),(140,44,34,102),(43,43,32,90),(52,52,28,90))]
    is_d3=style['algorithm']=='buzz_arrangement_d3'
    multistage_intro=style['algorithm'] in ('buzz_arrangement_d2','buzz_arrangement_d3')
    vel_table=rig['vel_table'] if multistage_intro else VELOCITY
    accel_val=rig['accel'] if multistage_intro else ACCELERATION
    if multistage_intro:
        base=transform(rig['base'])
        ready=transform(rig['ready'])
        hits=[transform(q) for q in rig['hits']]
    # Offset moves the complete schedule, not just the decorative beat layer.
    offset=style['sync_offset_ms']
    total_ticks=duration_ms//50
    accents=[max(1,min(total_ticks-1,_tick(t+offset))) for t in plan['accents_ms']]
    segments=[];cursor=0;current=stand;anchors={0,total_ticks};motif_serial=0
    def append(end,target,kind,*,speed_ratio=1.,**metadata):
        nonlocal cursor,current
        end=min(total_ticks,int(end))
        if end<=cursor:return
        dt=(end-cursor)*.05
        v_coeff,a_coeff=_curve_limits(kind) if is_d3 else (1.875,5.774)
        scale=[];safe=[]
        for j,(a,b) in enumerate(zip(current,target)):
            distance=abs(b-a)
            limit=min(vel_table[j],cat.max_joint_velocities[j]-20)*speed_ratio
            capacity=min(limit*dt/v_coeff,accel_val*speed_ratio*speed_ratio*dt*dt/a_coeff)
            s=min(1.,capacity/max(distance,1e-9));scale.append(s);safe.append(a+s*(b-a))
        target=tuple(safe)
        segments.append({'start_tick':cursor,'end_tick':end,'from':current,'to':target,'kind':kind,'joint_scales':scale,'speed_ratio':speed_ratio,**metadata})
        anchors.add(cursor);anchors.add(end);cursor=end;current=target
    def accompany(until):
        nonlocal motif_serial
        if until<=cursor:return
        if not analysis['reliable']:
            append(until,base,'slow_connect');return
        beats=analysis['beats'];begin_ms=cursor*50-offset
        phase=bisect.bisect_left(beats,begin_ms/1000)
        pace=2 if style['pace']=='half' else 1
        is_continuous=plan['density']=='continuous'
        reps=4 if is_continuous else 2
        cycle=(8 if is_continuous else (12 if plan['density']=='spacious' else 8))*pace
        group=0
        while cursor<until:
            at=lambda p:_tick(_time_at_phase(p,beats)+offset)
            need=(reps*2 if is_continuous else 6)*pace
            if at(phase+need)>until:break
            if not is_continuous:
                append(at(phase),base,'rest')
            if multistage_intro:
                motif=motif_serial%3
                up,down=rig['motifs'][motif]
                for r in range(reps):
                    for beat,pose,part in ((r*2+1,up,'lift'),(r*2+2,down,'pulse')):
                        append(at(phase+beat*pace),transform(pose),'accompany',group=group,motif=('double_pulse','left_pulse','right_pulse')[motif],part=part)
                motif_serial+=1
            else:
                left,right=((114,154,57,82),(154,114,60,98)) if group%2==0 else ((154,114,57,98),(114,154,60,82))
                for r in range(1 if not is_continuous else 2):
                    append(at(phase+(r*4+2)*pace),transform(left),'accompany',group=group)
                    append(at(phase+(r*4+4)*pace),transform(right),'accompany',group=group)
            if not is_continuous:
                append(at(phase+6*pace),base,'accompany',group=group)
                rest_end=min(until,at(phase+cycle))
                if is_d3 and rest_end-cursor>=18:
                    mid=cursor+(rest_end-cursor)//2
                    sway_dir=1.0 if group%2==0 else -1.0
                    breath=(
                        base[0],base[1],
                        max(float(cat.limits[2][0]),min(float(cat.limits[2][1]),base[2]+6.0*strength)),
                        max(float(cat.limits[3][0]),min(float(cat.limits[3][1]),base[3]+sway_dir*10.0*strength)),
                    )
                    append(mid,breath,'rest',speed_ratio=.45,group=group)
                    append(rest_end,base,'rest',speed_ratio=.45,group=group)
                else:
                    append(rest_end,base,'rest',group=group)
            phase+=cycle;group+=1
        if not multistage_intro:
            append(until,base,'slow_connect')
    if analysis['silence']:
        append(duration_ms//50,stand,'silence')
    elif not accents:
        append(duration_ms//100,ready,'slow_connect');append(duration_ms//50,stand,'outro')
    else:
        for i,impact in enumerate(accents):
            if is_d3:
                attack_start=max(cursor,impact-(11 if i==0 else 10))
                prepare_start=max(cursor,impact-(90 if i==0 else 30))
            elif multistage_intro:
                attack_start=max(cursor,impact-(16 if i==0 else 14))
                prepare_start=max(cursor,impact-(90 if i==0 else 34))
            else:
                attack_start=max(cursor,impact-20)
                prepare_start=max(cursor,impact-40)
            if i:accompany(prepare_start)
            if i==0 and multistage_intro:
                if is_d3 and attack_start-cursor>180:
                    # Cap D3 intro buildup to ~6s before first impact; accompany earlier bars instead of freezing
                    accompany(attack_start-120)
                elif is_d3 and attack_start-cursor>=60:
                    append(cursor+10,stand,'rest',speed_ratio=.35,accent_index=i)
                available=attack_start-cursor
                iw=rig['intro']
                if available>=240:
                    waypoints=iw
                elif available>=100:
                    waypoints=(iw[0],iw[2],iw[-1])
                elif available>=40:
                    waypoints=(iw[1],iw[-1])
                else:waypoints=(iw[-1],)
                start=cursor
                for k,pose in enumerate(waypoints,1):
                    end=start+round(available*k/len(waypoints))
                    append(end,transform(pose),'intro_prepare',speed_ratio=.35,accent_index=i,intro_stage=k)
            else:
                append(attack_start,ready,'intro_prepare' if i==0 else 'prepare',accent_index=i,speed_ratio=.35 if (i==0 and multistage_intro) else (.75 if multistage_intro else 1.))
            pre_impact=current
            hit=hits[i%len(hits)];outro_scales=[1.]*4
            if multistage_intro:
                nominal=hit
                # Keep strike moving from ready toward stand/hit without reversing direction
                arm_set=set(rig['arm_indices'])
                hit=tuple(
                    (min(stand[j],max(nominal[j],current[j])) if stand[j]>=ready[j] else max(stand[j],min(nominal[j],current[j])))
                    if j in arm_set else nominal[j]
                    for j in range(4)
                )
            if i==len(accents)-1 and plan.get('outro_start_ms',impact*50-offset)<=impact*50+250-offset:
                dt=max(.05,(total_ticks-impact-5)*.05)
                outro_scales=[min(1.,min(VELOCITY[j]*dt/1.875,ACCELERATION*dt*dt/5.774)/max(1e-9,abs(v-stand[j]))) for j,v in enumerate(hit)]
                hit=tuple(stand[j]+outro_scales[j]*(v-stand[j]) for j,v in enumerate(hit))
            append(impact,hit,'impact',accent_index=i,requested_ms=plan['accents_ms'][i],outro_hit_scales=outro_scales)
            hold_end=min(total_ticks,impact+5)
            if is_d3 and hold_end<total_ticks:
                rebound_cap=8.0*strength
                rebound=tuple(
                    max(float(cat.limits[j][0]),min(float(cat.limits[j][1]),current[j]+max(-rebound_cap,min(rebound_cap,0.12*(pre_impact[j]-current[j])))))
                    for j in range(4)
                )
            else:
                rebound=current
            append(hold_end,rebound,'impact_hold',accent_index=i)
            if i==len(accents)-1:
                outro_start=_tick(plan.get('outro_start_ms',cursor*50-offset)+offset)
                if outro_start>cursor:
                    append(min(outro_start,impact+25),base,'recover',accent_index=i)
                    accompany(outro_start)
                append(total_ticks,stand,'outro')
            else:
                next_prepare=max(cursor,accents[i+1]-(30 if is_d3 else 40))
                append(min(next_prepare,impact+25),base,'recover',accent_index=i)
    poses=[stand]*(total_ticks+1)
    intro_segs=[s for s in segments if s['kind']=='intro_prepare']
    energy_gate=make_energy_gate(analysis)
    for seg in segments:
        a,b=seg['start_tick'],seg['end_tick']
        seg_from=poses[a] if seg['kind']!='accompany' else seg['from']
        span=max(1,b-a)
        for tick in range(a+1,b+1):
            f=_curve(seg['kind'],(tick-a)/span) if is_d3 else ease((tick-a)/span)
            q=tuple(x+(y-x)*f for x,y in zip(seg_from,seg['to']))
            if seg['kind']=='accompany':
                gain=quiet_gain(tick*50-offset,plan['quiet_ranges'])*energy_gate(tick*0.05)
                q=tuple(c+gain*(v-c) for c,v in zip(base,q))
            poses[tick]=q
    if multistage_intro and len(intro_segs)>1:
        ia,ib=intro_segs[0]['start_tick'],intro_segs[-1]['end_tick']
        p0,p1=intro_segs[0]['from'],intro_segs[-1]['to']
        span=max(1,ib-ia)
        for tick in range(ia+1,ib+1):
            u=(tick-ia)/span
            if is_d3:
                g=_curve('intro_prepare',u)
                arc=math.sin(math.pi*u)
                s0=max(cat.limits[0][0],min(cat.limits[0][1],p0[0]+(p1[0]-p0[0])*g+8.*strength*arc))
                s1=max(cat.limits[1][0],min(cat.limits[1][1],p0[1]+(p1[1]-p0[1])*g-8.*strength*arc))
                s2=max(cat.limits[2][0],min(cat.limits[2][1],p0[2]+(p1[2]-p0[2])*g))
                s3=max(cat.limits[3][0],min(cat.limits[3][1],p0[3]+(p1[3]-p0[3])*g+14.*strength*arc))
            else:
                g=ease(u)
                env=math.sin(math.pi*u)
                s0=max(cat.limits[0][0],min(cat.limits[0][1],p0[0]+(p1[0]-p0[0])*g+14.*strength*math.sin(3.*math.pi*u)*env))
                s1=max(cat.limits[1][0],min(cat.limits[1][1],p0[1]+(p1[1]-p0[1])*g-14.*strength*math.sin(3.*math.pi*u)*env))
                s2=max(cat.limits[2][0],min(cat.limits[2][1],p0[2]+(p1[2]-p0[2])*g))
                s3=max(cat.limits[3][0],min(cat.limits[3][1],p0[3]+(p1[3]-p0[3])*g+18.*strength*math.sin(2.*math.pi*u)*env))
            poses[tick]=(s0,s1,s2,s3)
    if is_d3:
        impact_sync_ticks={s['end_tick'] for s in segments if s['kind']=='impact'}
        poses=apply_joint_phase_lag(poses,impact_sync_ticks,cat.limits,cat.max_joint_velocities)
    if analysis.get('rms_envelope'):
        max_steps=tuple((v-20.)*.05 for v in cat.max_joint_velocities[:4])
        for tick in range(1,len(poses)-1):
            eg=energy_gate(tick*0.05)
            target=tuple(s+eg*(v-s) for s,v in zip(stand,poses[tick])) if eg<1.0 else poses[tick]
            prev=poses[tick-1]
            poses[tick]=tuple(max(prev[j]-max_steps[j],min(prev[j]+max_steps[j],target[j])) for j in range(4))
    poses[0]=poses[-1]=stand
    return poses,segments,anchors


from .motion_v5 import generated


@generated
def generate_arranged_motion(path,duration_ms,style,*,start_ms=0,audio_code=0xFCFC,source_audio_id=None,_analysis=None,role='buzz'):
    if not 500<=duration_ms<=1800000 or not Path(path).is_file():raise ValueError('音乐编排需要0.5秒～30分钟的有效音频')
    if start_ms:raise ValueError('音乐编排必须对完整音轨生成，不能分段重置时间线')
    norm_role=(role or 'buzz').strip().lower()
    duration_ms=duration_ms//50*50;path=Path(path)
    analysis=_analysis if _analysis is not None else analyze_beats(path,duration_ms,include_features=True)
    plan,origin,candidates=resolve_plan(path,duration_ms,style['arrangement'],analysis,source_audio_id)
    poses,segments,anchors=build_trajectory(duration_ms,analysis,style,plan,role=norm_role)
    is_d3=style['algorithm']=='buzz_arrangement_d3'
    rig=_role_rig(norm_role)
    cat=rig['cat'];stand_full=rig['stand_full'];quantized=[tuple(round(v) for v in q) for q in poses]
    if style['encoding']=='dense':
        indices=list(range(len(poses)))
    elif is_d3:
        hard_anchors={0,duration_ms//50}
        for seg in segments:
            if seg['kind']=='impact':
                hard_anchors.add(seg['start_tick']);hard_anchors.add(seg['end_tick'])
            elif seg['kind']=='impact_hold':
                hard_anchors.add(seg['end_tick'])
        compressed=compress(quantized,hard_anchors,COMPRESSION_TOLERANCE)
        indices=coalesce_steps(quantized,compressed,hard_anchors)
    else:
        indices=compress(quantized,anchors,1.)
    if len(indices)-1>MAX_FRAMES:raise ValueError('编排动作超过512KB，请缩短音轨或选择长段插值')
    steps=[(quantized[b]+stand_full[4:],b-a,0) for a,b in zip(indices,indices[1:])]
    checked=_validate(steps,cat,duration_ms//50)
    raw=b''.join(_serialize_frame(q,sp,dl,audio_code if i==0 else 0xFCFC) for i,(q,sp,dl) in enumerate(steps))
    definition=next((a for a in algorithms() if a['id']==style['algorithm']),{'id':style['algorithm'],'name':style['algorithm'],'version':'1.0.0'})
    warnings=[]
    if origin=='automatic_candidates':warnings.append('自动重音仅为候选，请试听后调整；不自动标注主副歌')
    if not plan['accents_ms']:warnings.append('没有明确结构重音，使用缓慢舒展与收势；请手动添加重点重音')
    if not analysis['reliable']:warnings.append('节拍不明确，已关闭节奏伴舞，仅保留缓慢过渡及明确指定的重点重音')
    reduced=[i for i,s in enumerate(segments) if min(s['joint_scales'])<.99 or min(s.get('outro_hit_scales',[1.]))<.99]
    if reduced:warnings.append('部分过渡因时间或速度限制局部缩幅，未移动重点重音时间')
    vmax,amax=motion_rates(poses)
    timeline=[{'start_ms':s['start_tick']*50,'end_ms':s['end_tick']*50,'kind':s['kind'],**({'accent_index':s['accent_index']} if 'accent_index' in s else {}),**({'intro_stage':s['intro_stage'],'speed_ratio':s['speed_ratio']} if 'intro_stage' in s else {}),**({'motif':s['motif'],'part':s['part']} if 'motif' in s else {})} for s in segments]
    output_plan={**plan,'duration_ms':duration_ms}
    if source_audio_id:output_plan['audio_id']=source_audio_id
    engine='arranged_music_v3' if is_d3 else ('arranged_music_v2' if style['algorithm']=='buzz_arrangement_d2' else ENGINE)
    checked.update(engine=engine,source_action=f'{engine}:{style["algorithm"]}@{definition["version"]}',doll_id=f'MINI-{norm_role.upper()}',continuous=True,
                   motion_type='music',intensity=style['intensity'],algorithm=style['algorithm'],algorithm_name=definition['name'],
                   algorithm_version=definition['version'],settings=style,audio_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                   analysis_scope='whole_track',bpm=round(analysis['bpm'],2),beat_confidence=analysis['confidence'],
                   beat_tracking='tracked' if analysis['reliable'] else 'slow_without_beats',beat_count=analysis['beat_count'],
                   arrangement_origin=origin,arrangement_plan=output_plan,accent_candidates=candidates,timeline=timeline,
                   impact_times_ms=[s['end_tick']*50 for s in segments if s['kind']=='impact'],
                   rest_duration_ms=sum((s['end_tick']-s['start_tick'])*50 for s in segments if s['kind']=='rest'),
                   accompaniment_duration_ms=sum((s['end_tick']-s['start_tick'])*50 for s in segments if s['kind']=='accompany'),
                   local_reduced_segments=reduced,design_max_velocities=[round(v,2) for v in vmax],design_max_accelerations=[round(a,2) for a in amax],
                   rhythm_fold=2 if style['pace']=='half' else 1,frames=len(steps),bytes=len(raw),encoding=style['encoding'],
                   compression_error_units=(COMPRESSION_TOLERANCE if is_d3 else 1) if style['encoding']=='keyframes' else 0,warnings=warnings)
    if style['algorithm'] in ('buzz_arrangement_d2','buzz_arrangement_d3'):
        intro=[s for s in segments if s['kind']=='intro_prepare']
        first=next((s for s in segments if s['kind']=='impact'),None)
        intro_end=intro[-1]['end_tick'] if intro else 0
        intro_v,_=motion_rates(poses[:intro_end+1])
        checked['intro_motion']={'stages':len(intro),'end_ms':intro_end*50,'design_peak_velocities':intro_v,
                                'first_impact_arm_from':list(first['from'][:2]) if first else [],
                                'first_impact_arm_to':list(first['to'][:2]) if first else [],
                                'first_impact_direction':'downstroke' if first and all(b>a+1 for a,b in zip(first['from'][:2],first['to'][:2])) else 'limited'}
        checked['impact_motion']=[{'time_ms':s['end_tick']*50,'arm_from':list(s['from'][:2]),'arm_to':list(s['to'][:2]),
                                  'direction':'downstroke' if all(b>a+1 for a,b in zip(s['from'][:2],s['to'][:2])) else 'limited'} for s in segments if s['kind']=='impact']
        if any(s['direction']=='limited' for s in checked['impact_motion']):
            checked['warnings'].append('部分重音前的抬臂蓄力时间不足，下砸幅度受限；请将重音标记后移或使用其他风格')
    return raw,checked
