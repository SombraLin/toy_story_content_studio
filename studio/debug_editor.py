"""Audited, revisioned motion projects and independent device-command checks."""
import hashlib,json,math,re,secrets,shutil,time,threading
from pathlib import Path
from .core import Problem
from .ws_bridge import extract_peaks,pack_motion_frames


def profile(doll_id):
 from .dolls import SUPPORTED_ROLES, doll_id_for_role, role_for_doll_id
 from .doll_motion import load_doll_catalog
 from .woody_speech_motion import SPEECH_POSE_FILES, load_speech_catalog
 role=role_for_doll_id(str(doll_id))
 if role not in SUPPORTED_ROLES:raise Problem('不支持的玩偶型号')
 if role=='eve':
  from .dolls.eve import EVE_STAND,EVE_LIMITS,EVE_VELOCITIES
  stand=list(EVE_STAND);limits=[list(v) for v in EVE_LIMITS];vels=list(EVE_VELOCITIES)
 elif role in SPEECH_POSE_FILES:
  catalog=load_speech_catalog(role)
  stand=list(catalog.stand_joints[:4])
  limits=[list(v) for v in catalog.limits[:4]]
  vels=list(catalog.max_joint_velocities[:4])
 else:
  catalog=load_doll_catalog(role)
  stand=list(catalog.stand_joints[:4])
  pool=(catalog.stand_joints,)+catalog.poses_low+catalog.poses_mid+catalog.poses_high
  limits=[[min(p[j] for p in pool),max(p[j] for p in pool)] for j in range(4)]
  vels=list(catalog.max_joint_velocities[:4])
 out={'doll_id':doll_id_for_role(role),'stand':stand,'limits':limits,'velocities':vels}
 if role=='eve':out['has_s4']=True
 return out


def media(server,url):
 m=re.fullmatch(r'(?:.*/)?debug-media/([A-Za-z0-9_-]{20,64})/audio\.mp3',str(url or ''))
 path=server.debug_media.get(m[1],'audio.mp3') if m else None
 if not path or not path.is_file():raise Problem('音频资源已过期，请重新加载作品或上传音频',409)
 return path


def validate(project,frames,doll_id):
 cfg=profile(doll_id)
 if not isinstance(project,dict) or project.get('schema_version')!=1 or project.get('tick_ms')!=50 or project.get('doll_id')!=cfg['doll_id']:raise Problem('动作项目格式或玩偶型号不匹配')
 n=project.get('duration_ticks');source=project.get('source');anchors=project.get('anchors')
 if type(n)!=int or not 1<=n<=36000 or not isinstance(source,list) or len(source)!=n+1 or not isinstance(anchors,list) or len(anchors)>256:raise Problem('动作项目时长、轨迹或关键点数量无效')
 if not all(isinstance(p,list) and len(p)==4 and all(type(v) in (int,float) and math.isfinite(v) and 0<=v<=255 for v in p) for p in source):raise Problem('原始轨迹关节数据无效')
 project={**project,'profile':cfg}
 if project.get('group_plan') is not None:
  from .dynamic_tempo_motion import validate_segment_plan
  from .dolls import role_for_doll_id
  gp=project['group_plan']
  role=role_for_doll_id(cfg['doll_id'])
  if not isinstance(gp,dict) or type(gp.get('duration_ms')) is not int or abs(gp['duration_ms']-n*50)>50:
   raise Problem('组编排计划时长与音频时间轴不一致')
  try:validate_segment_plan(gp,gp['duration_ms'],role)
  except ValueError as exc:raise Problem(str(exc))
  # In group mode, any auto-analyzed anchors are visual markers, not frame-level locks.
  anchors=[]
  project={**project,'anchors':[]}
 end=0;origin=-1;ids=set()
 for a in anchors:
  if not isinstance(a,dict) or not isinstance(a.get('id'),str) or a['id'] in ids or a.get('locked') is not True or a.get('kind') not in ('beat','boundary','manual'):raise Problem('关键点标识、类型或锁定状态无效')
  ids.add(a['id'])
  if not all(type(a.get(k))==int for k in ('arrival','entry','hold','source_tick')) or a['entry']<1 or a['hold']<0 or a['arrival']-a['entry']<end or a['arrival']+a['hold']>n or not origin<=a['source_tick']<=n:raise Problem('关键动作重叠、越界或顺序无效')
  if not isinstance(a.get('joints'),list) or len(a['joints'])!=4 or not all(type(v)==int and lo<=v<=hi for v,(lo,hi) in zip(a['joints'],cfg['limits'])):raise Problem('关键姿态超出关节范围')
  end=a['arrival']+a['hold'];origin=a['source_tick']
 if not isinstance(frames,list) or not 1<=len(frames)<=4096:raise Problem('编译帧数量须为 1～4096')
 previous=cfg['stand'];clock=0;arrivals={0:previous};segments=[]
 for f in frames:
  if not isinstance(f,dict) or type(f.get('speed'))!=int or not 1<=f['speed']<=199 or type(f.get('delay',0))!=int or not 0<=f.get('delay',0)<=255 or f.get('loop',0)!=0:raise Problem('编译帧时长或循环标志无效')
  joints=f.get('joints')
  if not isinstance(joints,list) or len(joints)!=4 or not all(type(v)==int and lo<=v<=hi for v,(lo,hi) in zip(joints,cfg['limits'])):raise Problem('编译帧超出关节范围')
  if any(abs(a-b)*20/f['speed']>limit+.01 for a,b,limit in zip(joints,previous,cfg['velocities'])):raise Problem('编译帧运动速度超限，请延长时间或减小幅度')
  dl=f.get('delay',0)
  segments.append((clock,clock+f['speed'],previous,joints));clock+=f['speed'];arrivals[clock]=joints
  if dl:
   segments.append((clock,clock+2*dl,joints,joints));clock+=2*dl;arrivals[clock]=joints
  previous=joints
 if (clock!=n if anchors else abs(clock-n)>1):raise Problem('编译动作总时长与音频时间轴不一致')
 for a in anchors:
  if arrivals.get(a['arrival'])!=a['joints']:raise Problem('编译结果未在锁定时刻到达关键姿态')
  for start,stop,p0,p1 in segments:
   if a['hold'] and start<a['arrival']+a['hold'] and stop>a['arrival'] and (p0!=a['joints'] or p1!=a['joints']):raise Problem('编译结果改变了关键姿态的停留区间')
 return project,pack_motion_frames(frames)


class DebugEditor:
 def __init__(self,studio):
  self.analysis_lock=threading.Lock()
  self.studio=studio;self.root=studio.data_dir/'debug-editor-projects';self.root.mkdir(exist_ok=True)
  with studio.connect() as c:c.executescript('''
   CREATE TABLE IF NOT EXISTS debug_editor_projects(id TEXT PRIMARY KEY,title TEXT,doll_id TEXT,revision INTEGER,data TEXT,audio_path TEXT,created REAL,updated REAL);
   CREATE TABLE IF NOT EXISTS debug_editor_versions(project_id TEXT,revision INTEGER,data TEXT,title TEXT,audio_path TEXT,actor_id TEXT,created REAL,PRIMARY KEY(project_id,revision));
  ''')

 def listing(self):
  with self.studio.connect() as c:return {'projects':[dict(r) for r in c.execute('SELECT id,title,doll_id,revision,updated FROM debug_editor_projects ORDER BY updated DESC LIMIT 100')]}

 def detail(self,id):
  with self.studio.connect() as c:r=c.execute('SELECT * FROM debug_editor_projects WHERE id=?',(id,)).fetchone()
  if not r:raise Problem('编辑项目不存在',404)
  return dict(r)

 def response(self,server,row):
  data=json.loads(row['data']);project,raw=validate(data['project'],data['frames'],row['doll_id'])
  path=self.root/row['id']/('compiled-'+secrets.token_hex(8)+'.sh');path.write_bytes(raw)
  try:token,_=server.debug_media.register(audio_path=Path(row['audio_path']),action_path=path)
  finally:path.unlink(missing_ok=True)
  base=server.free_content.public_base;wf=extract_peaks(Path(row['audio_path']))
  extra={}
  if project.get('group_plan'):
   from .dynamic_tempo_motion import motif_catalog
   extra['motif_catalog']=motif_catalog()
  return {'id':row['id'],'revision':row['revision'],'title':row['title'],'doll_id':row['doll_id'],**data,'project':project,
   'duration':wf['duration'],'peaks':wf['peaks'],'audio_url':f'debug-media/{token}/audio.mp3','action_url':f'debug-media/{token}/motion.sh',
   'device_audio_url':f'{base}/debug-media/{token}/audio.mp3','device_action_url':f'{base}/debug-media/{token}/motion.sh',
   'alignment_ms':project['duration_ticks']*50-wf['duration']*1000,**extra}

 def save(self,server,d,actor):
  title=d.get('title','动作编辑项目')
  if not isinstance(title,str) or not 1<=len(title.strip())<=100:raise Problem('项目标题须为 1～100 字')
  project,raw=validate(d.get('project'),d.get('frames'),d.get('doll_id'))
  audio=media(server,d.get('audio_url'));duration=extract_peaks(audio)['duration']*1000
  if math.ceil(duration/50)!=project['duration_ticks']:raise Problem('项目时长与当前音频不一致，请重新加载')
  id=d.get('id');revision=d.get('revision')
  if type(revision)!=int or revision<0:raise Problem('缺少项目版本号')
  if id is not None and (not isinstance(id,str) or not re.fullmatch(r'me_[a-f0-9]{24}',id)):raise Problem('项目标识无效')
  digest=hashlib.sha256(audio.read_bytes()).hexdigest();now=time.time()
  encoded=json.dumps({'project':project,'frames':d['frames']},ensure_ascii=False)
  with self.studio.connect() as c:
   c.execute('BEGIN IMMEDIATE')
   old=c.execute('SELECT revision FROM debug_editor_projects WHERE id=?',(id,)).fetchone() if id else None
   if id and not old:raise Problem('项目不存在',404)
   if (old[0] if old else 0)!=revision:raise Problem('项目已被他人修改，请重新加载后再编辑',409)
   if not id:id='me_'+secrets.token_hex(12)
   folder=self.root/id;folder.mkdir(exist_ok=True);target=folder/(digest+'.mp3')
   if not target.exists():shutil.copyfile(audio,target)
   revision+=1
   c.execute('INSERT INTO debug_editor_projects VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET title=excluded.title,revision=excluded.revision,data=excluded.data,audio_path=excluded.audio_path,updated=excluded.updated',
    (id,title.strip(),project['doll_id'],revision,encoded,str(target),now,now))
   c.execute('INSERT INTO debug_editor_versions VALUES(?,?,?,?,?,?,?)',(id,revision,encoded,title.strip(),str(target),actor['id'],now))
  return self.response(server,{'id':id,'title':title.strip(),'doll_id':project['doll_id'],'revision':revision,'data':encoded,'audio_path':str(target),'created':now,'updated':now})

 def analysis(self,server,url):
  from .audio_sections import analyze_ranked_sections
  from .beat_dance import analyze_beats
  audio=media(server,url);duration=extract_peaks(audio)['duration']*1000
  if duration>600000:raise Problem('智能标记首版支持 10 分钟以内音频')
  digest=hashlib.sha256(audio.read_bytes()).hexdigest();cache=self.root/(digest+'.analysis-v2.json')
  if cache.exists():return json.loads(cache.read_text())
  if not self.analysis_lock.acquire(False):raise Problem('已有音乐正在分析，请稍候再试',429)
  try:
   a=analyze_beats(audio,round(duration),include_features=False)
   ranked=analyze_ranked_sections(audio,round(duration))
   beats=[round(t*1000) for t in a['beats']] if a['reliable'] else []
   sections=[
    {
     'index':s['index'],
     'start_tick':s['start_tick'],
     'end_tick':s['end_tick'],
     'start_ms':s['start_ms'],
     'end_ms':s['end_ms'],
     'rank':s['rank'],
     'rel_score':s['rel_score'],
     'rel_drive':s['rel_drive'],
     'amp_gain':s['amp_gain'],
     'tier':s['tier'],
     'tier_code':s['tier_code'],
     'tier_label':s['tier_label'],
     'template_id':s['template_id'],
     'template_name':s['template_name'],
     'breath_cuts':s['breath_cuts'],
    }
    for s in ranked['sections']
   ]
   markers=[]
   for s in sections[1:]:
    t=int(s['start_ms'])
    if 1000<t<duration-500 and all(abs(t-m['time_ms'])>=2000 for m in markers):
     markers.append({'time_ms':t,'kind':'boundary'})
   if not markers and beats:
    for t in beats:
     if len(markers)>=8:break
     if 1000<t<duration-500 and all(abs(t-m['time_ms'])>=3000 for m in markers):
      markers.append({'time_ms':t,'kind':'beat'})
   result={
    'beats_ms':beats,
    'markers':sorted(markers[:32],key=lambda m:m['time_ms']),
    'sections':sections,
    'breath_cuts':ranked['breath_cuts'],
    'confidence':a['confidence'],
    'reliable':a['reliable'],
    'duration_ms':duration,
    'basis':'多频段声学宏观分段与金字塔强度排序 + 微观急停气口检测',
   }
   tmp=cache.with_suffix('.tmp.'+secrets.token_hex(4));tmp.write_text(json.dumps(result,ensure_ascii=False));tmp.replace(cache)
   return result
  finally:self.analysis_lock.release()
