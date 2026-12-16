"""Bounded user scripts and offline soundtrack rendering; no inference or publication."""
import copy,hashlib,json,math,os,re,shutil,sqlite3,subprocess,tempfile
from pathlib import Path
from .core import ROOT,Problem
from .motion_v5 import motion_revision

MAX_CHARS=700
LEAD_MS=2500
TAIL_MS=3500
MAX_MS=300000
MUSIC={name:ROOT/'data/audio/background'/f'{name}.mp3' for name in ('开心','忧伤','温暖','节日')}
RATES={'woody':2.78,'buzz':3.21,'jessie':3.23,'rex':3.65,'alien':2.95,'lotso':2.85,'eve':3.05,'walle':2.75}


def _bgm_db_entries(data_dir=None):
 base=Path(data_dir or os.getenv('STUDIO_DATA_DIR',ROOT/'data'))
 db=base/'studio.sqlite3'
 bgm_dir=base/'bgm-library'
 entries=dict(MUSIC)
 if db.is_file():
  try:
   with sqlite3.connect(db,timeout=5) as c:
    c.row_factory=sqlite3.Row
    if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='bgm_library'").fetchone():
     for row in c.execute('SELECT id, name FROM bgm_library ORDER BY is_builtin DESC, created DESC, id DESC').fetchall():
      p=bgm_dir/f"{row['id']}.mp3"
      if p.is_file():
       entries[row['name']]=p
  except Exception:
   pass
 return entries


def music_catalog(data_dir=None):
 return list(_bgm_db_entries(data_dir).keys())


def resolve_music_path(value,data_dir=None):
 entries=_bgm_db_entries(data_dir)
 return entries.get(str(value or '').strip())


def choose_music(theme,data_dir=None):
 available=set(music_catalog(data_dir))
 t=str(theme or '')
 rules=[
  (('新闻','快讯','播报','天气','战报','简报'),'新闻快讯'),
  (('生日','节日','新年','春节','圣诞','庆祝','中秋','元宵','派对'),'节日'),
  (('脱口秀','吐槽','搞笑','笑话','相声','幽默','逗趣'),'轻快喜剧'),
  (('太空','星际','银河','飞船','激光','巴斯','宇宙'),'星际科幻'),
  (('牛仔','西部','胡迪','牧场','马刺','皮鞭'),'西部牛仔'),
  (('睡前','童话','故事','晚安','绘本','梦境'),'童话梦幻'),
  (('冒险','探险','拯救','出发','战斗','勇敢','闯关'),'热血冒险'),
  (('侦探','秘密','悬疑','潜行','恶作剧','揭秘'),'神秘悬疑'),
  (('表白','感恩','妈妈','爸爸','纪念日','浪漫','谢谢'),'浪漫温馨'),
  (('难过','忧伤','悲伤','失落','告别','想念'),'忧伤'),
  (('开心','游戏','快乐'),'开心'),
 ]
 for kws,name in rules:
  if name in available and any(w in t for w in kws):
   return name
 return '温暖' if '温暖' in available else (next(iter(available)) if available else '温暖')


def validate_music(value,data_dir=None):
 clean=str(value or '').strip()
 if clean not in _bgm_db_entries(data_dir):
  raise Problem('所选背景音乐不存在，请刷新后重试')
 return clean

def budget(data,*,enforce=False):
 rows=data['lines'];chars=sum(len(l['text'].strip()) for l in rows)
 estimate=LEAD_MS+TAIL_MS+sum(len(l['text'].strip())/RATES.get(l['speaker_id'],2.78)*1000+250 for l in rows)
 if enforce and any(len(l['text'].strip())>60 for l in rows):raise Problem('每段台词请控制在 60 字以内，可拆成多段，总计不超过 700 字')
 if enforce and (not chars or chars>MAX_CHARS or estimate>MAX_MS):raise Problem(f'文案含标点共 {chars} 字，请缩短至 {MAX_CHARS} 字以内，预留片头片尾并控制成品在 5 分钟内')
 return {'characters':chars,'max_characters':MAX_CHARS,'estimated_duration_ms':math.ceil(estimate),'max_duration_ms':MAX_MS,'lead_ms':LEAD_MS,'tail_ms':TAIL_MS}

def solo_layout(voice_frames,motion_ms):
 """Align each dialogue slot to 50ms and preserve both decoded voice and motion."""
 if len(voice_frames)!=len(motion_ms):raise ValueError('Incomplete solo motion layout')
 starts=[];slots=[];cursor=0
 for frames,length in zip(voice_frames,motion_ms):
  span=math.ceil(max(frames,length*16)/800)*800
  starts.append(cursor);slots.append(span);cursor+=span
 return starts,slots,cursor

def solo_spans(starts,lengths,lead,total):
 """Greedy sentence-boundary chunks <=45s; all PCM covered exactly once."""
 result=[];first=0;begin=0
 for i in range(len(starts)):
  stop=total if i==len(starts)-1 else lead+starts[i+1]
  if stop-begin>45000*16:
   if i==first:raise Problem('单段语音过长，请拆分台词')
   boundary=lead+starts[i];result.append((first,i,begin,boundary));first=i;begin=boundary
  if stop-begin>45000*16:raise Problem('单段语音过长，请拆分台词')
 result.append((first,len(starts),begin,total))
 return result

def decode(path,rate=16000):
 return subprocess.run(['ffmpeg','-v','error','-nostdin','-i',str(path),'-vn','-ac','1','-ar',str(rate),'-f','s16le','pipe:1'],capture_output=True,check=True,timeout=90).stdout

def mix(voice,destination,music,duration_ms,*,rate=16000,duck_guide=None):
 """Repeat the saved music at PCM level with smooth intro-duck / steady-bed / outro-swell envelope."""
 source=resolve_music_path(validate_music(music))
 if not source or not source.is_file():raise Problem('背景音乐素材不存在，请检查服务部署')
 if not 3000<duration_ms<=MAX_MS:raise Problem('合成后的音频超过五分钟，请缩短文案后重新确认')
 duration=duration_ms/1000
 # Smooth 3-phase BGM envelope (zero mid-speech pumping):
 # 1. Intro (0 -> LEAD_MS): loud warm bed (-17 LUFS), smoothly ducks down to -30 LUFS (0.22) over the last 0.8s before speech.
 # 2. Speech bed (LEAD_MS -> duration - TAIL_MS): rock-steady -30 LUFS (0.22) under all TTS & SFX.
 # 3. Outro (duration - TAIL_MS -> duration): smoothly swells back up to -17 LUFS (1.0) over 0.8s, then fades out cleanly over the last 1.2s.
 lead_s=min(LEAD_MS/1000,duration*0.3)
 tail_s=min(TAIL_MS/1000,duration*0.35)
 duck_dur=min(0.8,lead_s*0.5)
 swell_dur=min(0.8,tail_s*0.4)
 fade_in=min(0.4,max(0.15,lead_s-duck_dur))
 fade_out=min(1.2,max(0.4,tail_s-swell_dur))
 t_duck_start=max(0.0,lead_s-duck_dur)
 t_speech_start=lead_s
 t_speech_end=max(t_speech_start+0.1,duration-tail_s)
 t_swell_end=min(duration,t_speech_end+swell_dur)
 bed=0.22
 vol_expr=(
  f"if(lt(t,{t_duck_start:.3f}),1,"
  f"if(lt(t,{t_speech_start:.3f}),1-{(1-bed):.2f}*(t-{t_duck_start:.3f})/{max(0.05,duck_dur):.3f},"
  f"if(lt(t,{t_speech_end:.3f}),{bed:.2f},"
  f"if(lt(t,{t_swell_end:.3f}),{bed:.2f}+{(1-bed):.2f}*(t-{t_speech_end:.3f})/{max(0.05,swell_dur):.3f},1))))"
 )
 fmt=f'aresample={rate},aformat=sample_fmts=fltp:sample_rates={rate}:channel_layouts=mono'
 filt=(
  f'[0:a]{fmt},apad,atrim=duration={duration:.3f}[v];'
  f"[1:a]loudnorm=I=-17:TP=-1.5:LRA=7,{fmt},atrim=duration={duration:.3f},"
  f"volume=eval=frame:volume='{vol_expr}',"
  f"afade=t=in:st=0:d={fade_in:.3f},afade=t=out:st={max(0,duration-fade_out):.3f}:d={fade_out:.3f}[b];"
  f'[v][b]amix=inputs=2:normalize=0:duration=first,alimiter=limit=0.89:level=0:attack=0.1,atrim=duration={duration:.3f}[out]'
 )
 subprocess.run(['ffmpeg','-v','error','-nostdin','-y','-i',str(voice),'-stream_loop','-1','-i',str(source),'-filter_complex',filt,'-map','[out]','-ar',str(rate),'-ac','1','-c:a','libmp3lame','-b:a','96k',str(destination)],capture_output=True,check=True,timeout=300)
 return {'background_music':music,'music_sha256':hashlib.sha256(source.read_bytes()).hexdigest(),'music_lufs':-17,'bed_lufs':-30,'ducking':True,'envelope':'intro-duck-steady-bed-outro-swell','fade_in_ms':round(fade_in*1000),'fade_out_ms':round(fade_out*1000),'lead_ms':LEAD_MS,'tail_ms':TAIL_MS,'duration_ms':duration_ms,'loop':'decoded PCM repetition','algorithm':'user-soundtrack-v3-envelope'}

def render_pack(pack_root,output_root,music):
 """Solo: one continuous MP3/action. Pair: retain cues and derive continuous role audio."""
 from .content_tracks import motion_track,milliseconds,frames
 from .release_library import peer_api
 peer_api()
 from realtime_mock.authored_actions import load,asset,expand
 pack_root=Path(pack_root);output_root=Path(output_root)
 paths=list(pack_root.glob('v*/manifest.json'))
 if len(paths)!=1:raise Problem('素材包尚未完成',409)
 manifest=json.loads(paths[0].read_text());script=manifest['scripts'][0];version=manifest['version'];source=paths[0].parent
 if output_root.exists():return json.loads((output_root/'mix.json').read_text())
 pcm=[];starts=[];groups={};cursor=0;motions=[];slots=[]
 for line in script['lines']:
  raw=decode(source/line['file']);length=len(raw)//2
  if script.get('timing_mode')=='sync_groups_v1':
   group=line['sync_group'];groups[group]=max(groups.get(group,0),line['start_offset_ms']*16+length)
  else:
   cursor+=length
   if math.ceil(cursor/16)+LEAD_MS+TAIL_MS>MAX_MS:raise Problem('实际语音加首尾留白超过 300 秒；请缩短文案，已保留 TTS 缓存')
   expanded,_=expand((source/line['action']['file']).read_bytes());motions.append(b''.join(expanded))
  pcm.append(raw)
 if not groups:
  starts,slots,cursor=solo_layout([len(raw)//2 for raw in pcm],[milliseconds(frames(raw)) for raw in motions])
 if groups:
  bases={};cursor=0
  for group,length in groups.items():bases[group]=cursor;cursor+=length
  starts=[bases[l['sync_group']]+l['start_offset_ms']*16 for l in script['lines']]
 duration_ms=math.ceil(cursor/16)+LEAD_MS+TAIL_MS
 if duration_ms>MAX_MS:raise Problem(f'实际语音加首尾留白为 {duration_ms/1000:.1f} 秒，超过 300 秒；请缩短文案后确认，已保留 TTS 缓存')
 output_root.parent.mkdir(parents=True,exist_ok=True)
 with tempfile.TemporaryDirectory(prefix='.mix-',dir=output_root.parent) as temp:
  stage=Path(temp);dest=stage/f'v{version}';shutil.copytree(source,dest)
  if script['performance_mode']=='solo':
   role=script['main_role'];total=math.ceil(duration_ms/50)*50
   samples=bytearray(total*32)
   for start,raw in zip(starts,pcm):at=(LEAD_MS*16+start)*2;samples[at:at+len(raw)]=raw
   voice=stage/'voice.wav';subprocess.run(['ffmpeg','-v','error','-nostdin','-y','-f','s16le','-ar','16000','-ac','1','-i','pipe:0',str(voice)],input=samples,capture_output=True,check=True,timeout=30)
   info=mix(voice,stage/'preview.mp3',music,total)
   info['dialogue_padding_ms']=sum(slots)/16-sum(len(raw) for raw in pcm)/32
   info['dialogue_slot_alignment_ms']=50
   library_root=Path(__import__('os').getenv('STUDIO_DEVICE_SERVICE_ROOT',ROOT.parent/'aliyun_realtime_mock'))/'assets/action-library'
   from .dolls import doll_id_for_role
   library,index=load(library_root);pose=asset(library,index,index['dolls'][doll_id_for_role(role)]['initial_file']).read_bytes()
   # Preserve device per-file budgets: split only between complete spoken lines.
   spans=solo_spans(starts,[len(raw)//2 for raw in pcm],LEAD_MS*16,total*16)
   mixed_pcm=decode(stage/'preview.mp3');compiled=[]
   for number,(first,last,begin,end) in enumerate(spans,1):
    filename=f'wb_greeting_01/{number:02d}_{role}.mp3'
    if len(spans)==1:shutil.copyfile(stage/'preview.mp3',dest/filename)
    else:
     subprocess.run(['ffmpeg','-v','error','-nostdin','-y','-f','s16le','-ar','16000','-ac','1','-i','pipe:0','-c:a','libmp3lame','-b:a','96k',str(dest/filename)],input=mixed_pcm[begin*2:end*2],capture_output=True,check=True,timeout=90)
    chunk_ms=math.ceil((end-begin)/800)*50;cues=[]
    for i in range(first,last):
     cues.append({'startMs':(LEAD_MS*16+starts[i]-begin)/16,'limitEndMs':(LEAD_MS*16+starts[i]+slots[i]-begin)/16,'raw':motions[i],'speech':script['lines'][i].get('action_diagnostics')})
    action,diagnostics=motion_track(chunk_ms,cues,pose)
    action=bytearray(action);action[57:59]=b'\x02\x01';action=bytes(action)
    diagnostics.update(continuous=True,source_action='user-dialogue-timeline',engine='user_dialogue_timeline_v5',motion_version='v5',motion_revision=motion_revision(),sha256=hashlib.sha256(action).hexdigest())
    action_file=filename.replace('.mp3','.bin');(dest/action_file).write_bytes(action)
    raw=(dest/filename).read_bytes();line={**script['lines'][first],'index':number,'file':filename,'bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest(),'text':''.join(l['text'] for l in script['lines'][first:last]),'audio_duration_ms':chunk_ms,'duration_ms':chunk_ms+10000,'action':{'file':action_file,'bytes':len(action),'sha256':hashlib.sha256(action).hexdigest()},'action_diagnostics':diagnostics}
    compiled.append(line)
   manifest['scripts'][0]={**script,'lines':compiled,'source_lines':script['lines'],'soundtrack':info}
  else:
   bgm_path=resolve_music_path(validate_music(music))
   bgm_sha=hashlib.sha256(bgm_path.read_bytes()).hexdigest()
   info={'background_music':music,'duration_ms':duration_ms,'lead_ms':LEAD_MS,'tail_ms':TAIL_MS,'fade_in_ms':400,'fade_out_ms':1200,'ducking':True,'envelope':'intro-duck-steady-bed-outro-swell','music_sha256':bgm_sha,'algorithm':'user-soundtrack-v3-envelope'}
   manifest['scripts'][0]['soundtrack']={**info,'main_role':script['main_role'],'music_sha256':bgm_sha}
  (dest/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2))
  if script['performance_mode']!='solo':
   from .role_tracks import RoleTracks
   directory,index=RoleTracks(stage/'role-cache').ensure(stage,version)
   files=[directory/(role+'.mp3') for role in sorted(index)]
   args=['ffmpeg','-v','error','-nostdin','-y']
   for file in files:args+=['-i',str(file)]
   subprocess.run(args+['-filter_complex',f'amix=inputs={len(files)}:normalize=0:duration=longest,alimiter=limit=0.89:level=0:attack=0.1','-ar','16000','-ac','1','-c:a','libmp3lame','-b:a','96k',str(stage/'preview.mp3')],capture_output=True,check=True,timeout=90)
   shutil.rmtree(stage/'role-cache')
  (stage/'mix.json').write_text(json.dumps(info,ensure_ascii=False));(stage/'voice.wav').unlink(missing_ok=True);stage.rename(output_root)
 return info
