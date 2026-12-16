"""Compile timed motion into one legacy .sh track; never split chapter audio."""
import hashlib,json,math,subprocess,tempfile
from pathlib import Path

TICK=50
FRAME=59
MAX_ACTION=512*1024


def frames(raw):
 if not raw or len(raw)%FRAME:raise ValueError('Invalid motion frame stream')
 result=[bytearray(raw[i:i+FRAME]) for i in range(0,len(raw),FRAME)]
 if any(any(f[1:7]) or not 1<=f[55]<200 or f[0] for f in result):raise ValueError('Motion track requires expanded absolute frames')
 for f in result:f[57:59]=b'\xfc\xfc'
 return result


def milliseconds(rows):return sum(f[55]*50+f[56]*100 for f in rows)


def motion_track(duration_ms,cues,pose):
 """Quantize starts to the next 50 ms slot, keeping all source motion frames."""
 if type(duration_ms)!=int or not 0<duration_ms<=1800000 or len(pose)!=48:raise ValueError('Invalid motion timeline')
 result=[];cursor=0;last=None;joined=0
 def hold(length):
  nonlocal cursor
  while length:
   ticks=min(199,length//50)
   if not ticks:raise ValueError('Timeline is not on frame grid')
   result.append(bytearray(bytes(7)+bytes(pose)+bytes([ticks,0,252,252])));cursor+=ticks*50;length-=ticks*50
 for cue in cues:
  start=math.ceil(cue['startMs']/50)*50;rows=frames(cue['raw']);length=milliseconds(rows)
  if start<cursor or start+length>cue['limitEndMs']:raise ValueError('Action exceeds its dialogue interval')
  if rows[-1][7:55]!=bytes(pose):raise ValueError('Action must return to the role resting pose')
  gap=start-cursor
  hold(gap);first=len(result);result.extend(rows);cursor+=length
  speech=cue.get('speech') or {}
  role=speech.get('doll_id') if speech.get('algorithm')=='co_speech_gesture_v5' else None
  if role and last and last[0]==role and gap<=600:
   from .motion_v5 import connect_lines
   from .debug_editor import profile
   joined+=int(connect_lines(result,last[1],last[2],first,profile(role)))
  last=(role,first,len(result)) if role else None
 end=math.ceil(duration_ms/50)*50
 if cursor>end:raise ValueError('Motion exceeds chapter')
 hold(end-cursor);raw=b''.join(result)
 if len(raw)>MAX_ACTION:raise ValueError('Motion exceeds existing 512 KB device download budget')
 return raw,{'joined_speech_lines':joined,'duration_ms':end,'max_alignment_error_ms':49,'frames':len(result),'bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest()}


def pcm_duration(file):
 raw=subprocess.run(['ffmpeg','-v','error','-nostdin','-i',str(file),'-vn','-ac','1','-ar','48000','-f','s16le','pipe:1'],capture_output=True,check=True,timeout=90).stdout
 if len(raw)>1800*48000*2:raise ValueError('Audio exceeds 30 minutes')
 return len(raw)/96


def chapter_actions(data,directory,resting_pose,role_id=None):
 roles=data.get('motion',{}).get('roles')
 if roles:
  key=role_id or ('woody' if 'woody' in roles else next(iter(roles)))
  if key not in roles:raise ValueError('当前章节未生成该玩偶动作：'+str(key))
  action_list=roles[key]['actions']
 else:
  action_list=data['motion']['actions']
 targets={c['cueId']:c for c in (data.get('dialogueTimeline',{}).get('cues',[]) or data['cues'])}
 cues=[]
 for action in action_list:
  raw=(directory/action['file']).read_bytes()
  if hashlib.sha256(raw).hexdigest()!=action['sha256']:raise ValueError('Action integrity check failed')
  limit=targets[action['cueId']]['endMs'] if action['cueId'] in targets else action['endMs']
  cues.append({'startMs':action['startMs'],'limitEndMs':limit,'raw':raw,'speech':action.get('diagnostics')})
 return motion_track(data['chapter']['durationMs'],cues,resting_pose)


def compose_role_audio(clips,destination,duration_ms):
 """Place each saved voice at its actual performance position; no loudness processing."""
 args=['ffmpeg','-v','error','-nostdin','-y'];filters=[]
 for i,c in enumerate(clips):
  args+=['-i',str(c['file'])]
  filters.append(f'[{i}:a]aresample=48000,aformat=channel_layouts=stereo,adelay={c["startMs"]}|{c["startMs"]}[a{i}]')
 filters.append(''.join(f'[a{i}]' for i in range(len(clips)))+f'amix=inputs={len(clips)}:normalize=0:duration=longest,apad,atrim=duration={duration_ms/1000}[out]')
 subprocess.run(args+['-filter_complex',';'.join(filters),'-map','[out]','-c:a','libmp3lame','-b:a','192k',str(destination)],check=True,capture_output=True,timeout=300)
