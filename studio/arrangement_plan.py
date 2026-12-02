"""Reusable music arrangement decisions, separate from robot joint rendering."""
from __future__ import annotations
import copy
import hashlib
import json
import math
import re
from functools import lru_cache
from .core import ROOT, Problem

ALGORITHM='buzz_arrangement_d'
MAX_MS=1800000


def normalize_arrangement(value):
    if value is None:value={}
    if not isinstance(value,dict):raise Problem('音乐编排须为对象')
    if set(value)-{'mode','density','accents_ms','quiet_ranges','audio_id','duration_ms','outro_start_ms'}:raise Problem('音乐编排包含未知字段')
    mode=value.get('mode','auto');density=value.get('density','spacious')
    if mode not in ('auto','manual') or density not in ('spacious','balanced','continuous'):raise Problem('无效音乐编排模式或伴舞密度')
    result={'mode':mode,'density':density}
    if mode=='auto':
        if any(k in value for k in ('accents_ms','quiet_ranges','audio_id','duration_ms','outro_start_ms')):raise Problem('自动编排不能混入手动时间标记')
        return result
    accents=value.get('accents_ms',[])
    if not isinstance(accents,list) or len(accents)>128 or any(type(t) is not int or not 750<=t<MAX_MS for t in accents):raise Problem('重点重音须为0.75秒～30分钟内的毫秒整数，最多128个')
    if any(b-a<4000 for a,b in zip(accents,accents[1:])):raise Problem('重点重音须递增，相邻至少间隔4秒')
    ranges=value.get('quiet_ranges',[])
    if not isinstance(ranges,list) or len(ranges)>64:raise Problem('减幅区间最多64个')
    clean=[]
    for item in ranges:
        if not isinstance(item,dict) or set(item)-{'start_ms','end_ms','gain'}:raise Problem('无效减幅区间')
        a=item.get('start_ms');b=item.get('end_ms');gain=item.get('gain',.35)
        if type(a) is not int or type(b) is not int or not 0<=a<b<=MAX_MS or type(gain) not in (int,float) or not math.isfinite(gain) or not .1<=gain<=.7:raise Problem('减幅区间须为有效毫秒范围，幅度为10%～70%')
        if clean and a<clean[-1]['end_ms']:raise Problem('减幅区间须递增且不能重叠')
        if any(a<=t<b for t in accents):raise Problem('重点重音不能位于减幅区间内，请调整标记')
        clean.append({'start_ms':a,'end_ms':b,'gain':float(gain)})
    result.update(accents_ms=list(accents),quiet_ranges=clean)
    if 'outro_start_ms' in value:
        t=value['outro_start_ms']
        if type(t) is not int or not 0<=t<MAX_MS or (accents and t<accents[-1]):raise Problem('收势开始须晚于最后一个重点重音')
        result['outro_start_ms']=t
    if 'audio_id' in value:
        if not isinstance(value['audio_id'],str) or not re.fullmatch('[a-f0-9]{64}',value['audio_id']):raise Problem('无效编排音频身份')
        result['audio_id']=value['audio_id']
    if 'duration_ms' in value:
        if type(value['duration_ms']) is not int or not 500<=value['duration_ms']<=MAX_MS:raise Problem('无效编排音频时长')
        result['duration_ms']=value['duration_ms']
    return result


@lru_cache(maxsize=1)
def reviewed_plans():
    rows=json.loads((ROOT/'data/music_arrangements.json').read_text())['arrangements']
    for row in rows:normalize_arrangement(row['plan'])
    return rows


def validate_duration(plan,duration_ms,source_audio_id=None):
    if not plan['accents_ms']:raise Problem('请先填写至少一个重点重音，或切换自动分析')
    if plan['accents_ms'][-1]>duration_ms-1000:raise Problem('最后重音后至少预留1秒收势时间')
    if plan.get('outro_start_ms',0)>duration_ms-1000:raise Problem('收势开始后至少预留1秒')
    if any(r['end_ms']>duration_ms for r in plan['quiet_ranges']):raise Problem('减幅区间超出当前音频')
    if plan.get('audio_id') and plan['audio_id']!=source_audio_id:raise Problem('音频已改变，请重新确认或重新分析编排标记')
    if plan.get('duration_ms') and abs(plan['duration_ms']-duration_ms)>100:raise Problem('音频时长已改变，请重新确认编排标记')


def _mean(values,a,b):
    a=max(0,a);b=min(len(values),b)
    return sum(values[a:b])/max(1,b-a)


def automatic_plan(analysis,duration_ms,density):
    """Sparse proposals from texture changes + positive energy change.

    This deliberately does not label verse/chorus or promote every drum attack.
    Stationary/noisy music may have no convincing proposals and stays slow.
    """
    features=analysis.get('timbre_features',[]);rms=analysis.get('rms_envelope',[])
    onset=analysis.get('onset_envelope',[]);hop=analysis.get('analysis_hop_ms',20)
    if not features or not rms:return {'mode':'manual','density':density,'accents_ms':[],'quiet_ranges':[]},[]
    n=len(rms);dim=len(features[0]);width=round(2000/hop)
    prefixes=[[0.] for _ in range(dim)]
    for row in features:
        for j,v in enumerate(row):prefixes[j].append(prefixes[j][-1]+v)
    positive=sorted(v for v in rms if v>.0015)
    reference=positive[int(.6*(len(positive)-1))] if positive else .0015
    # Long low-energy passages reduce amplitude; short inter-beat valleys don't.
    smooth=[_mean(rms,i-25,i+26) for i in range(n)]
    quiet=[];start=None
    for i,v in enumerate(smooth+[reference]):
        if i<n and v<reference*.72 and i*hop>2000:
            if start is None:start=i
        elif start is not None:
            if (i-start)*hop>=4000:quiet.append({'start_ms':start*hop,'end_ms':min(duration_ms,i*hop),'gain':.35})
            start=None
    candidates=[]
    for i in range(width,n-width,5):
        t=i*hop
        if t<2500 or t>duration_ms-max(2500,round(duration_ms*.06)):continue
        before=_mean(rms,i-width,i);after=_mean(rms,i,i+width)
        if after<max(.003,reference*.7) or after<before*.92:continue
        novelty=math.sqrt(sum(((p[i+width]-p[i]) /width-(p[i]-p[i-width])/width)**2 for p in prefixes)/dim)
        rise=max(0.,math.log(max(1e-8,after)/max(1e-8,before)))
        score=novelty*(1+2*rise)+rise
        if (novelty<.12 and rise<.35) or score<.18:continue
        if any(r['start_ms']<=t<r['end_ms'] for r in quiet):continue
        # Prefer a strong nearby onset without moving the boundary by seconds.
        a=max(0,i-15);b=min(n,i+16)
        at=max(range(a,b),key=lambda k:onset[k]) if onset else i
        candidates.append({'time_ms':at*hop,'score':round(score,4),'novelty':round(novelty,4),'energy_ratio':round(after/max(before,1e-8),3)})
    chosen=[];spacing=max(8000,round(8*60000/max(60,analysis['bpm'])))
    limit=min(128,max(1,duration_ms//16000))
    for row in sorted(candidates,key=lambda r:r['score'],reverse=True):
        t=row['time_ms']
        if t<2500 or t>duration_ms-2500 or any(abs(t-r['time_ms'])<spacing for r in chosen):continue
        if any(r['start_ms']<=t<r['end_ms'] for r in quiet):continue
        chosen.append(row)
        if len(chosen)>=limit:break
    chosen.sort(key=lambda r:r['time_ms'])
    accents=[r['time_ms'] for r in chosen]
    quiet=[r for r in quiet if accents and r['end_ms']>accents[0]]
    result={'mode':'manual','density':density,'accents_ms':accents,'quiet_ranges':quiet}
    if accents:
        # The final detected accent is not necessarily the end of the song.
        outro=duration_ms-min(8000,max(2500,round(duration_ms*.08)))
        for i in range(max(round(n*.7),round((accents[-1]+1250)/hop)),n):
            if smooth[i]<reference*.45 and _mean(smooth,i,min(n,i+100))<reference*.5:
                outro=i*hop;break
        result['outro_start_ms']=min(duration_ms-1000,max(accents[-1]+1250,outro))
    return result,chosen


def resolve_plan(path,duration_ms,settings,analysis,source_audio_id=None):
    settings=normalize_arrangement(settings)
    if settings['mode']=='manual':
        validate_duration(settings,duration_ms,source_audio_id)
        return copy.deepcopy(settings),'manual',[]
    audio_hash=hashlib.sha256(path.read_bytes()).hexdigest()
    for row in reviewed_plans():
        if audio_hash not in row.get('audio_sha256',[]) and source_audio_id not in row.get('input_audio_ids',[]):continue
        if abs(row['duration_ms']-duration_ms)>100:continue
        plan=copy.deepcopy(row['plan']);plan['density']=settings['density']
        validate_duration(plan,duration_ms)
        return plan,'reviewed_audio:'+row['id'],[]
    plan,candidates=automatic_plan(analysis,duration_ms,settings['density'])
    if plan['accents_ms']:validate_duration(plan,duration_ms)
    return plan,'automatic_candidates',candidates
