"""Revisioned single/pair release motion drafts and immutable edited editions."""
import hashlib
import json
import shutil
import tempfile
import time
import uuid
from pathlib import Path
from .core import Problem
from .content_releases import ContentReleases
from .debug_editor import profile, validate
from .ws_bridge import extract_peaks, parse_motion_frames


class ReleaseMotionEditor:
 def __init__(self, studio):
  self.studio=studio;self.releases=ContentReleases(studio)
  with studio.connect() as c:
   c.execute('CREATE TABLE IF NOT EXISTS release_motion_edits(content_id TEXT PRIMARY KEY,revision INTEGER,base_version TEXT,data TEXT,updated REAL,actor_id TEXT)')
   c.execute('CREATE TABLE IF NOT EXISTS release_motion_publications(content_id TEXT,revision INTEGER,new_content_id TEXT,PRIMARY KEY(content_id,revision))')
 def source(self,cid,c):
  row=self.releases._row('app_free',cid,c)
  pair=cid.startswith('pd_')
  tracks=[('main',row['main_doll_id'],'main_motion.sh'),('partner',row['partner_doll_id'],'partner_motion.sh')] if pair else [('main',row['doll_id'],'motion.sh')]
  version=hashlib.sha256(json.dumps([row['meta'],row['duration_ms'],tracks],sort_keys=True).encode()).hexdigest()
  return row,tracks,version
 def load(self,server,cid):
  with self.studio.connect() as c:
   row,tracks,version=self.source(cid,c)
   saved=c.execute('SELECT * FROM release_motion_edits WHERE content_id=?',(cid,)).fetchone()
  audio=self.releases.asset('app_free',cid,'audio.mp3');wave=extract_peaks(audio)
  tok,_=server.debug_media.register(audio_path=audio)
  draft=json.loads(saved['data']) if saved and saved['base_version']==version else None
  out=[]
  from .dolls import get_doll_module,role_for_doll_id
  for key,did,name in tracks:
   cfg=profile(did);labels=list(get_doll_module(role_for_doll_id(did)).JOINT_LABELS)
   frames=next((t['frames'] for t in draft if t['key']==key),None) if draft else None
   if frames is None:frames=parse_motion_frames(self.releases.asset('app_free',cid,name).read_bytes())
   out.append({'key':key,'doll_id':did,'labels':labels,'name':self.studio.role_map[role_for_doll_id(did)]['short_name'],'profile':cfg,'frames':frames})
  meta=json.loads(row['meta'])
  return {'content_id':cid,'title':row['title'],'performance_mode':'pair' if len(tracks)==2 else 'solo','duration_ms':row['duration_ms'],'audio_url':f'debug-media/{tok}/audio.mp3','peaks':wave['peaks'],'base_version':version,'revision':saved['revision'] if saved else 0,'restored':bool(draft),'algorithm':meta.get('dual_algorithm'),'algorithm_name':meta.get('algorithm_name'),'focus_segments':meta.get('focus_segments',[]),'tracks':out}
 def load_work(self,server,work_id):
  with self.studio.connect() as c:
   rows=[]
   for table in ('custom_free_contents','custom_pair_free_contents'):
    if c.execute("SELECT 1 FROM sqlite_master WHERE name=? AND type='table'",(table,)).fetchone():
     rows.extend(dict(r) for r in c.execute(f'SELECT content_id,enabled,published_at FROM {table} WHERE work_id=?',(work_id,)))
  if not rows:raise Problem('作品尚未发布，请先发布后编辑动作轨道',404)
  rows.sort(key=lambda r:(r['enabled'],r['published_at']),reverse=True)
  for row in rows:
   try:return self.load(server,row['content_id'])
   except Problem as exc:
    if exc.status!=410:raise
  raise Problem('作品的发布内容已删除',410)
 def checked(self,row,expected,tracks):
  if not isinstance(tracks,list) or len(tracks)!=len(expected):raise Problem('请同时保存全部角色动作轨道')
  result=[]
  ticks=(row['duration_ms']+49)//50
  for item,(key,did,name) in zip(tracks,expected):
   if not isinstance(item,dict) or item.get('key')!=key or item.get('doll_id')!=did:raise Problem('动作轨道角色或顺序不一致')
   cfg=profile(did);frames=item.get('frames')
   if not isinstance(frames,list):raise Problem('动作帧无效')
   for f in frames:
    if not isinstance(f,dict) or type(f.get('s4',0))!=int or f.get('s4',0) not in (0,1):raise Problem('胸灯状态须为 0 或 1')
    if not cfg.get('has_s4') and f.get('s4',0):raise Problem('当前玩偶不支持胸灯')
   project={'schema_version':1,'tick_ms':50,'doll_id':did,'duration_ticks':ticks,'source':[cfg['stand']]*(ticks+1),'anchors':[]}
   _,raw=validate(project,frames,did)
   # Pair tracks must end on exactly the same 50 ms tick.
   if sum(f['speed']+2*f.get('delay',0) for f in frames)!=ticks:raise Problem('动作轨道总长须与音频时间线一致')
   result.append((key,did,name,raw,parse_motion_frames(raw)))
  return result
 def save(self,d,actor):
  cid=d.get('content_id');now=time.time()
  with self.studio.connect() as c:
   c.execute('BEGIN IMMEDIATE');row,expected,version=self.source(cid,c);self.releases._idle(row,'app_free',c)
   if d.get('base_version')!=version:raise Problem('发布素材已变化，请重新打开轨道',409)
   current=c.execute('SELECT revision FROM release_motion_edits WHERE content_id=?',(cid,)).fetchone();revision=current['revision'] if current else 0
   if type(d.get('revision'))!=int or d['revision']!=revision:raise Problem('轨道已被其他窗口保存，请刷新后重试',409)
   checked=self.checked(row,expected,d.get('tracks'))
   tracks=[{'key':key,'doll_id':did,'frames':frames} for key,did,_,_,frames in checked]
   c.execute('INSERT OR REPLACE INTO release_motion_edits VALUES(?,?,?,?,?,?)',(cid,revision+1,version,json.dumps(tracks),now,actor['id']))
  return {'content_id':cid,'revision':revision+1,'base_version':version}
 def publish(self,d,actor):
  cid=d.get('content_id');target=None;now=time.time()
  try:
   with self.studio.connect() as c:
    c.execute('BEGIN IMMEDIATE');row,expected,version=self.source(cid,c);self.releases._idle(row,'app_free',c)
    saved=c.execute('SELECT * FROM release_motion_edits WHERE content_id=?',(cid,)).fetchone()
    if not saved or saved['revision']!=d.get('revision') or saved['base_version']!=version or d.get('base_version')!=version:raise Problem('请先保存当前轨道版本后再发布',409)
    done=c.execute('SELECT new_content_id FROM release_motion_publications WHERE content_id=? AND revision=?',(cid,saved['revision'])).fetchone()
    if done:return {'content_id':done['new_content_id'],'previous_content_id':cid,'title':row['title'],'performance_mode':'pair' if len(expected)==2 else 'solo'}
    checked=self.checked(row,expected,json.loads(saved['data']))
    meta=json.loads(row['meta']);pair=len(expected)==2;new_id=('pd_' if pair else 'ab_')+uuid.uuid4().hex
    root=self.studio.data_dir/'custom-free';root.mkdir(exist_ok=True)
    target=root/new_id
    with tempfile.TemporaryDirectory(prefix='.edited-',dir=root) as temp:
     stage=Path(temp)
     for name in (('audio.mp3','silent.mp3') if pair else ('audio.mp3',)):
      shutil.copyfile(self.releases.asset('app_free',cid,name),stage/name)
     for key,did,name,raw,frames in checked:
      (stage/name).write_bytes(raw)
      rec='main_action' if pair and key=='main' else 'partner_action' if pair else 'action'
      meta[rec]={'bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest(),'frames':len(frames),'duration_ms':row['duration_ms']}
     meta['content_id']=new_id;meta['motion_edit']={'source_content_id':cid,'revision':saved['revision'],'actor_id':actor['id'],'created':now}
     (stage/'track.json').write_text(json.dumps(meta,ensure_ascii=False))
     (stage/'release-motion-edit.json').write_text(saved['data'])
     stage.rename(target)
    table='custom_pair_free_contents' if pair else 'custom_free_contents'
    c.execute(f'UPDATE {table} SET enabled=0 WHERE work_id=?',(row['work_id'],))
    values={k:row[k] for k in row};values.update(content_id=new_id,folder=str(target),meta=json.dumps(meta,ensure_ascii=False),enabled=1,created=now,published_at=now)
    cols=list(values)
    c.execute(f'INSERT INTO {table} ({",".join(cols)}) VALUES ({",".join("?" for _ in cols)})',[values[k] for k in cols])
    c.execute('INSERT INTO release_motion_publications VALUES(?,?,?)',(cid,saved['revision'],new_id))
   return {'content_id':new_id,'previous_content_id':cid,'title':row['title'],'performance_mode':'pair' if pair else 'solo'}
  except Exception:
   if target and target.exists():shutil.rmtree(target)
   raise
