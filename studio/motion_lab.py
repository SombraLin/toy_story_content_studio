"""Staff-only preview of continuous tracks, without publication or device writes."""
import json
import subprocess
import tempfile
from pathlib import Path
from threading import BoundedSemaphore

from .core import ROOT, Problem
from .debug_editor import media
from .dolls import doll_id_for_role, SUPPORTED_ROLES
from .content_tracks import motion_track, pcm_duration
from .performance_planner import Track, dialogue, dance
from .speech_gesture import get_doll_rig, generate_co_speech_motion, SpeechMotionState, min_transition_ticks
from .ws_bridge import parse_motion_frames

ROLES = {'woody':'胡迪','buzz':'巴斯','jessie':'翠丝','rex':'抱抱龙','alien':'三眼仔','lotso':'草莓熊'}
ALL_ROLES = {r['id']: r['short_name'] for r in json.loads((ROOT/'data/roles.json').read_text())
             if r['id'] in SUPPORTED_ROLES}
slots = BoundedSemaphore(2)


def models():
    result=[]
    for role,name in ALL_ROLES.items():
        try:
            get_doll_rig(role)
        except (ValueError,FileNotFoundError):
            continue
        result.append(dict(role=role,name=name,doll_id=doll_id_for_role(role),native=role in ROLES))
    return result


def sample(folder, roles, music):
    dest = folder/'demo.mp3'
    turns = []
    if music:
        # A short synthetic 120 BPM practice loop.
        src = "aevalsrc='0.36*sin(2*PI*80*t)*exp(-14*mod(t,0.5))+0.16*sin(2*PI*(220+55*mod(floor(t*2),4))*t)*exp(-5*mod(t,0.5))+0.075*sin(2*PI*2200*t)*exp(-60*mod(t,0.25))':s=24000:d=20"
        args = ['-f','lavfi','-i',src]
    else:
        pcm = bytearray()
        clips={'woody':[13,20,16,7], 'buzz':[7,4,11,6], 'alien':[10,8,6,5],
               'rex':[10,5,7,9], 'jessie':[6,7,2,9], 'lotso':[8,11,10,4]}
        for i,who in enumerate([0,0,len(roles)-1,len(roles)-1,0]):
            voice=roles[who] if roles[who] in clips else ('buzz' if who else 'woody')
            path = ROOT/'assets/native'/f'{voice}-action-{clips[voice][i%4]:02d}'/'original.mp3'
            if not path.is_file():
                path=ROOT/'assets/native'/f'{roles[who]}-action-01'/'original.mp3'
            data = subprocess.check_output(['ffmpeg','-v','error','-i',str(path),'-ar','24000',
                '-ac','1','-f','s16le','-'],timeout=20)
            turns.append((len(pcm)//2400,who,''))
            pcm.extend(data)
            pcm.extend(bytes((-len(pcm))%2400+2400*4))
        (folder/'audio.pcm').write_bytes(pcm)
        args=['-f','s16le','-ar','24000','-ac','1','-i',str(folder/'audio.pcm')]
    subprocess.run(['ffmpeg','-v','error',*args,'-b:a','96k',str(dest)],check=True,timeout=30)
    return dest,turns


def parse_turns(text, count, total):
    turns = []
    for line in text.strip().splitlines():
        if not line.strip():
            continue
        parts = line.split(maxsplit=2)
        if len(parts)<2 or parts[1] not in ('A','B')[:count]:
            raise ValueError('每行填写开始秒数、角色 A 或 B 和可选台词')
        try:
            tick = round(float(parts[0])*20)
        except (ValueError,OverflowError):
            raise ValueError('开始时间须为有效秒数') from None
        turns.append((tick,int(parts[1]=='B'),parts[2] if len(parts)>2 else ''))
    if not turns and count==2:
        raise ValueError('双人音频请按说话顺序填写分句时间')
    turns = turns or [(0,0,'')]
    if len(turns)>48 or turns[0][0]<0 or any(b-a<10 for a,b in zip(
            [t[0] for t in turns],[t[0] for t in turns[1:]]+[total])):
        raise ValueError('最多 48 句，请按时间递增，每句至少 0.5 秒且不超过音频长度')
    return turns


def baseline(path,total,roles,cues,music):
    if music:
        if len(roles)==2:
            from .dual_dance import generate_dual_dance_pair
            return generate_dual_dance_pair(path,total*50,*roles)[:2]
        from .dynamic_tempo_motion import generate_dynamic_tempo_motion
        from .motion_library import normalize_style
        style = normalize_style(dict(type='music',algorithm='dynamic_tempo_rhythm',intensity='intense'),roles[0])
        return [generate_dynamic_tempo_motion(path,total*50,style,role=roles[0])[0]]
    result=[]
    for n,role in enumerate(roles):
        state=SpeechMotionState()
        clips=[]
        for a,b,who,text in cues:
            if n==who:
                raw,_=generate_co_speech_motion(path,(b-a)*50,start_ms=a*50,role=role,
                    text=text,motion_state=state,frame_limit=8886)
                clips.append(dict(startMs=a*50,limitEndMs=b*50,raw=raw))
        result.append(motion_track(total*50,clips,bytes(get_doll_rig(role).stand))[0])
    return result


def describe(raw,track):
    frames = parse_motion_frames(raw)
    rig=track.rig
    prev=rig.stand
    resets=0
    ticks=0
    safe=True
    for f in frames:
        p=f['joints']
        ticks+=f['speed']+2*f['delay']
        if (not 1<=f['speed']<200 or min_transition_ticks(rig,prev,p)>f['speed']
            or any(not lo<=v<=hi for v,(lo,hi) in zip(p,rig.limits))):
            safe=False
        resets+=tuple(p)==rig.stand[:4] and tuple(prev[:4])!=rig.stand[:4]
        prev=p
    safe = safe and ticks==track.total and tuple(prev)==rig.stand[:4] and len(raw)<=512*1024
    return dict(frames=frames,safe=safe,resets=resets)


def render(server,data):
    roles=data.get('roles')
    mode=data.get('mode')
    if (not isinstance(roles,list) or len(roles) not in (1,2)
        or any(type(r)!=str or r not in ALL_ROLES for r in roles) or len(set(roles))!=len(roles)
        or mode not in ('dialogue','mirror','relay','echo') or type(data.get('turns',''))!=str):
        raise Problem('请选择不同的支持角色和表演方式')
    if not slots.acquire(False):
        raise Problem('已有两个体验任务运行中，请稍后重试',429)
    try:
        with tempfile.TemporaryDirectory() as work:
            folder=Path(work)
            music=mode!='dialogue'
            if data.get('audio_url'):
                path=media(server,data['audio_url'])
                turns=[]
            else:
                path,turns=sample(folder,roles,music)
            total=round(pcm_duration(path)/50)
            if not 10<=total<=3600:
                raise ValueError('体验音频需在 0.5 秒至 3 分钟之间')
            if not music and not turns:
                turns=parse_turns(data.get('turns',''),len(roles),total)
            cues=[(a,turns[i+1][0] if i+1<len(turns) else total,n,text)
                  for i,(a,n,text) in enumerate(turns)]
            tracks=[Track(get_doll_rig(r),total) for r in roles]
            beats=0
            if music:
                beats=dance(path,tracks,mode)
            else:
                dialogue(path,tracks,cues,data.get('interaction') is not False)
            versions={'v5':[t.finish() for t in tracks]}
            warning=''
            try:
                versions['original']=baseline(path,total,roles,cues,music)
            except ValueError:
                warning='V5 标准版未能生成此片段，可单独体验连贯版'
            tok,_=server.debug_media.register(audio_path=path)
            from .motion_v5 import motion_revision
            result=dict(motion_version='v5',motion_revision=motion_revision(),audio_url=f'debug-media/{tok}/audio.mp3',base=server.free_content.public_base,
                duration=total*.05,beats=beats,versions={},warning=warning,
                turns='\n'.join(f'{a/20:g} {"AB"[n]} {text}'.rstrip() for a,n,text in turns))
            for key,raws in versions.items():
                rows=[]
                for t,raw in zip(tracks,raws):
                    # The extra V5 dance pacing limit belongs to that planner only.
                    # Both editions must independently pass calibrated rig checks.
                    check = Track(get_doll_rig(t.rig.role),total) if key=='original' else t
                    row=describe(raw,check)
                    if not row['safe'] and key=='v5':
                        raise ValueError('新版轨道未通过动作校验')
                    action=folder/'motion.sh'
                    action.write_bytes(raw)
                    token,_=server.debug_media.register(action_path=action)
                    role=t.rig.role
                    rows.append(dict(row,role=role,name=ALL_ROLES[role],doll_id=doll_id_for_role(role),
                        stand=t.rig.stand[:4],limits=t.rig.limits[:4],action_url=f'debug-media/{token}/motion.sh',
                        reactions=t.reactions if key=='v5' else 0,limited=t.limited if key=='v5' else 0))
                result['versions'][key]=rows
            return result
    except ValueError as exc:
        raise Problem(str(exc)) from exc
    finally:
        slots.release()
