"""Derived immutable role tracks. No inference, publication or device commands."""
import hashlib,json,re,subprocess,tempfile,threading
from pathlib import Path
from .dolls import SUPPORTED_ROLES
ROLES=SUPPORTED_ROLES
RATE=16000
class RoleTracks:
 def __init__(self,directory):self.directory=Path(directory);self.lock=threading.Lock()
 def ensure(self,root,version,sid=1):
  root=Path(root);raw=(root/f'v{version}/manifest.json').read_bytes();manifest=json.loads(raw)
  script=next(s for s in manifest['scripts'] if s['id']==f'wb_greeting_{sid:02d}')
  if manifest.get('kind')!='custom_content' or script.get('performance_mode')!='pair' or script.get('timing_mode')!='sync_groups_v1':raise ValueError('Continuous role tracks require a custom sync pair')
  key=hashlib.sha256(b'mp3-role-track-v5\0'+str(sid).encode()+b'\0'+raw).hexdigest();target=self.directory/key
  with self.lock:
   if (target/'index.json').is_file():return target,json.loads((target/'index.json').read_text())
   decoded=[];groups={};roles=set();previous=0
   for i,line in enumerate(script['lines'],1):
    role=line['speaker_id'];group=line['sync_group'];offset=line['start_offset_ms']*16
    if role not in ROLES or line['index']!=i or group not in (previous,previous+1) or group<1 or not 0<=offset<=480000:raise ValueError('Invalid track cue')
    previous=group;roles.add(role);source=root/f'v{version}'/line['file']
    if line['file']!=f'wb_greeting_{sid:02d}/{i:02d}_{role}.mp3':raise ValueError('Invalid track source')
    payload=source.read_bytes()
    if len(payload)!=line['bytes'] or len(payload)>1024*1024 or hashlib.sha256(payload).hexdigest()!=line['sha256']:raise ValueError('Track source integrity failure')
    pcm=subprocess.run(['ffmpeg','-v','error','-nostdin','-i',str(source),'-t','30.1','-vn','-ac','1','-ar',str(RATE),'-f','s16le','pipe:1'],capture_output=True,check=True,timeout=35).stdout
    frames=len(pcm)//2
    if len(pcm)%2 or not 8000<=frames<=480000:raise ValueError('Invalid decoded track duration')
    members=groups.setdefault(group,[])
    if any(m[0]==role for m in members):raise ValueError('Repeated role in sync group')
    members.append((role,offset,frames));decoded.append((role,group,offset,pcm))
   if len(roles)!=2 or not 1<=len(decoded)<=16 or any(min(m[1] for m in members)!=0 for members in groups.values()):raise ValueError('Invalid pair layout')
   bases={};total=0
   for group,members in groups.items():bases[group]=total;total+=max(o+n for _,o,n in members)
   if total>300*RATE:raise ValueError('Role track exceeds 300 seconds')
   soundtrack=script.get('soundtrack');lead=0
   if soundtrack:
    from .creation_audio import LEAD_MS,TAIL_MS,MAX_MS
    lead=LEAD_MS*16;total+=lead+TAIL_MS*16
    if total>MAX_MS*16:raise ValueError('Mixed role track exceeds 300 seconds')
   starts=[lead+bases[g]+o for _,g,o,_ in decoded];lengths=[len(p)//2 for *_,p in decoded]
   layout=hashlib.sha256(json.dumps({'source':key,'starts':starts,'lengths':lengths,'frames':total},sort_keys=True).encode()).hexdigest()
   self.directory.mkdir(parents=True,exist_ok=True)
   with tempfile.TemporaryDirectory(prefix='.track-',dir=self.directory) as tmp:
    stage=Path(tmp);index={}
    for role in sorted(roles):
     output=bytearray(total*2)
     for at,(speaker,_,_,pcm) in zip(starts,decoded):
      if speaker==role:output[at*2:at*2+len(pcm)]=pcm
     encoded=subprocess.run(['ffmpeg','-v','error','-nostdin','-f','s16le','-ar',str(RATE),'-ac','1','-i','pipe:0','-c:a','libmp3lame','-b:a','64k','-write_xing','0','-id3v2_version','0','-f','mp3','pipe:1'],input=output,capture_output=True,check=True,timeout=35).stdout
     if soundtrack and role==soundtrack['main_role']:
      from .creation_audio import mix
      voice=stage/'voice.wav'
      subprocess.run(['ffmpeg','-v','error','-nostdin','-y','-f','s16le','-ar',str(RATE),'-ac','1','-i','pipe:0',str(voice)],input=output,capture_output=True,check=True,timeout=30)
      mix(voice,stage/'mixed.mp3',soundtrack['background_music'],(total+15)//16)
      encoded=(stage/'mixed.mp3').read_bytes();voice.unlink();(stage/'mixed.mp3').unlink()
     (stage/f'{role}.mp3').write_bytes(encoded)
     index[role]={'codec':'mp3','sample_rate':RATE,'channels':1,'frames':total,'bytes':len(encoded),'sha256':hashlib.sha256(encoded).hexdigest(),'layout_sha256':layout,'starts':starts,'lengths':lengths}
    (stage/'index.json').write_text(json.dumps(index));stage.rename(target)
   return target,index
 def asset(self,root,version,sid,role,audio):
  if role not in ROLES:raise FileNotFoundError('Unknown role')
  directory,index=self.ensure(root,version,sid)
  if role not in index:raise FileNotFoundError('Role not in content')
  return ((directory/f'{role}.mp3').read_bytes(),'audio/mpeg') if audio else (json.dumps(index[role]).encode(),'application/json')
