"""Opt-in V5 full-track planner. All times are absolute 50 ms arrival ticks."""
from dataclasses import dataclass, field, replace
import math
import random

from .speech_gesture import (DollRig, SpeechMotionState, _analyze_speech_audio, map_pose,
    match_signature_motif, min_transition_ticks, parse_text_phrases, plan_co_speech_targets, resolve_style)
from .motion_timing import append_wait
from .woody_speech_motion import _serialize_frame


@dataclass
class Track:
    rig: DollRig
    total: int
    steps: list = field(default_factory=list)
    recent: list = field(default_factory=list)
    tick: int = 0
    limited: int = 0
    reactions: int = 0

    @property
    def pose(self):
        return self.steps[-1][0] if self.steps else self.rig.stand

    def distance(self, a, b):
        return max(abs(a[j]-b[j])/max(1, hi-lo)
                   for j,(lo,hi) in enumerate(self.rig.limits[:4]))

    def choose(self, state, following):
        # Compare physically mapped poses (several dolls alias both hands).
        mirror = dict(state, L=state.get('R',0), R=state.get('L',0),
                      yaw=-state.get('yaw',0), tail=-state.get('tail',0))
        choices = [state, mirror]
        for base in (state, mirror):
            other = 'L' if base.get('R',0) > base.get('L',0) else 'R'
            choices.append(dict(base, **{other:.64}, head=-.35, yaw=.38 if other=='L' else -.38))
        def cost(p):
            dst = map_pose(self.rig,p)
            repeat = sum((3-i)*max(0,.45-self.distance(old,dst))
                         for i,old in enumerate(reversed(self.recent[-3:])))
            travel = self.distance(self.pose,dst)
            reverse = 0
            if following:
                nxt = map_pose(self.rig,following)
                travel += .5*self.distance(dst,nxt)
                reverse = sum((dst[j]-self.pose[j])*(nxt[j]-dst[j]) < -400 for j in range(4))
            return travel*.45 + reverse*.08 + repeat*2 + (.18 if p in choices[2:] else 0)
        return min(choices,key=cost)

    def move(self, tick, dst, duration, ease=False):
        gap = tick-self.tick
        if gap <= 0 or tick > self.total:
            return False
        old = self.pose
        required = min_transition_ticks(self.rig,old,dst)
        span = min(199,gap,max(duration,required))
        if required > span:
            self.limited += 1
            dst = tuple(a+math.trunc((b-a)*span/required) for a,b in zip(old,dst))
        append_wait(self.steps,old,gap-span)
        # Reserve slower entry and exit only if all submoves fit their deadlines.
        if ease and span >= 9:
            edge = span//3
            parts = [(tuple(round(a+(b-a)*f) for a,b in zip(old,dst)),n,0)
                     for f,n in ((.22,edge),(.78,span-2*edge),(1,edge))]
            if all(min_transition_ticks(self.rig,p,q)<=n for p,(q,n,_) in
                   zip([old,parts[0][0],parts[1][0]],parts)):
                self.steps.extend(parts)
            else:
                self.steps.append((dst,span,0))
        else:
            self.steps.append((dst,span,0))
        self.tick = tick
        return old != dst

    def finish(self):
        self.move(self.total,self.rig.stand,11,True)
        if self.pose != self.rig.stand or self.tick != self.total:
            raise ValueError('没有足够时间归位，请延长片段')
        prev = self.rig.stand
        for pose,sp,dl in self.steps:
            if not 1<=sp<=199 or not 0<=dl<=255 or min_transition_ticks(self.rig,prev,pose)>sp:
                raise ValueError('动作速度超出可用范围')
            if any(not lo<=v<=hi for v,(lo,hi) in zip(pose,self.rig.limits)):
                raise ValueError('关节超出范围')
            prev = pose
        if sum(s+2*d for _,s,d in self.steps)!=self.total or len(self.steps)*59>512*1024:
            raise ValueError('轨道长度或帧数超出预算')
        return b''.join(_serialize_frame(*row,0xfcfc) for row in self.steps)


def dialogue(path, tracks, cues, interaction=True):
    histories = [SpeechMotionState() for _ in tracks]
    for i,(start,end,who,text) in enumerate(cues):
        track = tracks[who]
        rig = track.rig
        length = end-start
        clauses,energy = _analyze_speech_audio(path,length*50,start*50,rig.lip_sync)
        if not clauses:
            for t in tracks:
                t.move(end,t.rig.stand,min(length,10))
            continue
        first = start + min(length-1,round(clauses[0].start_sec*20))
        question = text.rstrip().endswith(('?','？','吗','呢'))
        side = (1 if who==0 else -1) if len(tracks)>1 and interaction else 0
        if side:
            other = tracks[1-who]
            # Face the speaker, then react near the end of a question.
            at = min(end-5,first+12)
            if at-other.tick>=6 and at>first:
                pose = dict(yaw=-side*.44,head=.24,tail=-side*.2,L=.09,R=.09)
                if other.move(at,map_pose(other.rig,pose),8):
                    other.reactions+=1
                # Sparse listening beats follow voiced emphasis, never a fixed loop.
                last = at
                for clause in clauses:
                    for peak in clause.peaks:
                        tick = start+round(peak.time_sec*20)+5
                        if peak.is_strong and tick-last>=86 and end-tick>=30:
                            other.move(tick,map_pose(other.rig,dict(pose,head=-.34,tail=side*.24)),9,True)
                            other.move(tick+10,map_pose(other.rig,pose),8)
                            last=tick+10
                if end-at>=20:
                    pose.update(head=-.45 if question else -.18, yaw=-side*.28,
                                tail=side*.25, R=.3 if question else .12)
                    other.move(end-5,map_pose(other.rig,pose),9,True)
        if end-first < 30:
            # One readable, reduced gesture with time left for a hold and exit.
            span = end-first
            if span>=8:
                hand = 'L' if len(track.recent)%2 else 'R'
                pose = {hand:min(.78,.025*span),'head':.33,'yaw':side*.2,'tail':.25}
                track.move(first+min(7,span//3),map_pose(rig,pose),min(7,span//3))
                track.recent.append(track.pose)
        else:
            phrases = parse_text_phrases(text)
            targets,_ = plan_co_speech_targets(rig,clauses,phrases,
                resolve_style('neutral','conversational','natural'),'natural',length-11,
                random.Random(i),energy,motion_state=histories[who],timeline_start_ms=start*50)
            for k,target in enumerate(targets):
                pose = target.state
                at = max(first+4,start+target.tick)
                if at>end-10 or at<=track.tick:
                    continue
                if k==0:
                    # Only ordinary explanatory entries may swap hands.
                    if not match_signature_motif(rig.role,text) and not any(p.cues for p in phrases):
                        pose = track.choose(pose,targets[1].state if len(targets)>1 else None)
                        if side:
                            pose = dict(pose,yaw=side*(.52 if question else .25))
                track.move(at,map_pose(rig,pose),target.move_ticks,not rig.lip_sync)
                if k==0:
                    track.recent.append(track.pose)
        # Keep some of the previous gesture across adjacent lines. Release on real pauses.
        if (i+1<len(cues) and cues[i+1][0]-end<=12 and
                (cues[i+1][2]==who or interaction) and end-first>=8):
            keep = .62 if cues[i+1][2]==who else .26
            pose = list(rig.stand)
            for name,a in rig.axes:
                if name not in ('mouth','eye'):
                    pose[a.index] = round(a.rest+(track.pose[a.index]-a.rest)*keep)
            track.move(end,tuple(pose),min(9,length//3),True)
        else:
            track.move(end,rig.stand,min(11,length//3),True)


def dance(path, tracks, mode):
    from .dual_dance import (_semantic_rig, _build_shared_beat_events, _MIRROR_TOKEN,
                            _DUET_1X_PATTERNS, make_energy_gate)
    total = tracks[0].total
    rigs = [_semantic_rig(t.rig.role) for t in tracks]
    banks = [r['tokens'] for r in rigs]
    for t,r in zip(tracks,rigs):
        t.rig = replace(t.rig,max_vels=tuple(min(a,b) for a,b in zip(t.rig.max_vels,r['max_vels'])))
    reserve = max(12, max(min_transition_ticks(t.rig,t.rig.stand,
        [bounds[side] for bounds in t.rig.limits[:4]]) for t in tracks for side in (0,1)))
    events,analysis = _build_shared_beat_events(path,total*50)
    gate = make_energy_gate(analysis)
    # Use a common cadence. Never let just one dancer drop the fast subdivision.
    previous_token = 'ready'
    beat = 0
    last = 0
    for sec,rate in events:
        tick = round(sec*20)
        if tick>total-reserve or tick-last<5:
            continue
        pattern = _DUET_1X_PATTERNS[(beat//8)%len(_DUET_1X_PATTERNS)]
        energy = min(1,max(0,gate(sec))) if rate>0 else 0
        poses = []
        for n,t in enumerate(tracks):
            token = previous_token if n and mode=='echo' else pattern[beat%8]
            if n and mode=='mirror':
                token = _MIRROR_TOKEN.get(token,token)
            amp = energy*(.46 if mode=='relay' and len(tracks)>1 and n!=(beat//4)%2 else .96)
            pose = list(t.rig.stand)
            for j,v in enumerate(banks[n][token][:4]):
                lo,hi=t.rig.limits[j]
                pose[j]=max(lo,min(hi,round(pose[j]+(v-pose[j])*amp)))
            poses.append(tuple(pose))
        travel=max(min_transition_ticks(t.rig,t.pose,p) for t,p in zip(tracks,poses))
        if tick-last<7 and travel>tick-last and energy:
            continue
        # Match the fraction of travel across both dancers on simultaneous accents.
        for t,p in zip(tracks,poses):
            if mode=='mirror' and len(tracks)==2 and travel>tick-last:
                p=tuple(a+math.trunc((b-a)*(tick-last)/travel) for a,b in zip(t.pose,p))
                t.limited+=1
            t.move(tick,p, min(12,tick-last),True)
        last=tick
        previous_token=pattern[beat%8]
        beat+=1
    return beat
