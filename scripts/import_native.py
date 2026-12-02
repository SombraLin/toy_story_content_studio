#!/usr/bin/env python3
"""Copy original files and known transcripts. No ASR, LLM or TTS requests."""
import argparse, hashlib, json, re, shutil, subprocess
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
FOLDERS={'buzz':'巴斯','woody':'胡迪','jessie':'翠丝','rex':'抱抱龙','alien':'三眼仔','lotso':'草莓熊'}
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def duration(raw):
 frames=[raw[i:i+59] for i in range(0,len(raw),59)];i=0;start=None;remaining=None;total=0;count=0
 while i<len(frames):
  f=frames[i];count+=1
  if count>4096:return None
  total+=f[55]*50+f[56]*100
  if f[0]>128:
   if start is None:start=i
  elif 1<f[0]<=128:
   if start is None:return None
   if remaining is None:remaining=f[0]-1
   if remaining:remaining-=1;i=start;continue
   start=remaining=None
  i+=1
 return total

def run(source):
 mapping=(source/'SPEACTION_AUDIO_MAPPING.md').read_text();texts={};role=None
 for line in mapping.splitlines():
  if line.startswith('## 二'):role='buzz'
  elif line.startswith('## 三'):role='woody'
  m=re.match(r'\| \*\*Action(\d+)\.sh',line)
  if m and role:texts[role,int(m[1])]=line.split('|')[-2].strip().strip('“”')
 entries=[]
 for role,folder in FOLDERS.items():
  files=sorted((source/folder/'SpeAction').glob('Action*.sh'),key=lambda p:int(p.stem[6:]))
  for p in files:
   raw=p.read_bytes();number=int(p.stem[6:]);key=f'{role}-action-{number:02}'
   row={'id':key,'role_id':role,'action_number':number,'action_name':p.name,'title':f'Action{number}',
        'factory_text':texts.get((role,number),''),'music_only':(role,number) in [('buzz',12),('woody',21)],
        'action_sha256':sha(p),'action_bytes':len(raw),'source':f'{folder}/SpeAction/{p.name}'}
   triggers=[i for i in range(0,len(raw),59) if len(raw[i:i+59])==59 and raw[i+57:i+59] not in (b'\xfc\xfc',b'\xfb\xfb')]
   codes={tuple(raw[i+57:i+59]) for i in triggers}
   if len(raw)%59 or len(codes)!=1:
    row['issue']='音频标记无法唯一绑定，待人工核对';entries.append(row);continue
   a,b=next(iter(codes));d=source/folder/f'{a:02}'
   audio=next((f for f in d.iterdir() if f.name.lower()==f'{b:03}.mp3'),None) if d.exists() else None
   if not audio:row['issue']='原音频文件缺失';entries.append(row);continue
   out=ROOT/'assets/native'/key;out.mkdir(parents=True,exist_ok=True)
   shutil.copy2(p,out/'action.sh');shutil.copy2(audio,out/'original.mp3')
   row.update(audio_file=f'{key}/original.mp3',action_file=f'{key}/action.sh',audio_sha256=sha(audio),audio_bytes=audio.stat().st_size,
    audio_duration_ms=round(float(subprocess.check_output(['ffprobe','-v','error','-show_entries','format=duration','-of','csv=p=0',str(audio)]))*1000),
    action_duration_ms=duration(raw),audio_trigger_frame=triggers[0]//59)
   if row['factory_text'] and not row['music_only']:row['title']=row['factory_text'][:18]+('…' if len(row['factory_text'])>18 else '')
   if key=='buzz-action-01':row['default_mainline']='巴斯呼叫总部失败，对方依据原作性格作出反应。巴斯始终是主角，坚持守护伙伴，不因总部暂时失联而放弃职责。友方可以调侃、鼓励或求助；草莓熊可以借失联试探和拉拢，巴斯必须拒绝控制。不得宣称总部已经回复，不凭空确认敌人出现。四句后由巴斯自然收场。'
   entries.append(row)
 data={'schema_version':1,'provenance':'local ACTION_LIB original SpeAction/audio; no generation','entries':entries}
 (ROOT/'data/native_catalog.json').write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')
 print(json.dumps({'entries':len(entries),'audio_available':sum('audio_file'in e for e in entries),'known_transcripts':sum(bool(e['factory_text']) and not e['music_only'] for e in entries),'network_model_calls':0},ensure_ascii=False))
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--source',type=Path,default=ROOT.parent/'minirobot_action_tools/ACTION_LIB');run(p.parse_args().source)
