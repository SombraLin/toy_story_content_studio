"""Published multi-doll chapters. Approved mix stays immutable; no model calls."""
from .staff import audited_target
import hashlib,json,os,re,shutil,tempfile,threading,time
from pathlib import Path
from .core import ROOT,Problem
from .audiobook_performance import (
    MOTION_ALGORITHM,
    ROLE_BY_DOLL,
    ROLE_BY_ID,
    ROLE_SPECS,
    detect_chapter_roles,
    import_package,
    normalize_target_roles,
    read_package,
    role_cue_counts,
    speech_motion_revision,
)
from .content_releases import ContentReleases


class Audiobooks:
 def __init__(self,studio):
  self.studio=studio;self.directory=studio.data_dir/'audiobooks';self.directory.mkdir(exist_ok=True)
  self.lock=threading.RLock();self.workers=set();self.releases=ContentReleases(studio)
  with studio.connect() as c:
   c.execute('CREATE TABLE IF NOT EXISTS audiobook_imports(id TEXT PRIMARY KEY,data TEXT,status TEXT,source TEXT,prepared TEXT,error TEXT,created REAL,published REAL)')
   c.execute('CREATE TABLE IF NOT EXISTS audiobook_albums(id TEXT PRIMARY KEY,title TEXT,description TEXT,updated REAL)')
   c.execute("UPDATE audiobook_imports SET status='failed',error='服务重启，请重新生成动作' WHERE status='preparing'")
 def _infer_chapter_order(self,data):
  raw=data.get('chapterOrder')
  if type(raw) is int and 1<=raw<=9999:return raw
  num=(data.get('chapter') or {}).get('chapterNumber')
  if type(num) is int and 1<=num<=9999:return num
  title=(data.get('chapter') or {}).get('title') or ''
  m=re.search(r'第\s*(\d{1,4})\s*[章回节集部话]',title)
  if m:return max(1,int(m.group(1)))
  return 1
 def _album_info(self,data,c=None):
  album_id=str(data.get('albumId') or (data.get('book') or {}).get('bookId') or 'album_default').strip() or 'album_default'
  default_title=str((data.get('book') or {}).get('title') or (data.get('chapter') or {}).get('title') or '未分类专辑').strip() or '未分类专辑'
  def fetch(conn):
   row=conn.execute('SELECT id,title,description FROM audiobook_albums WHERE id=?',(album_id,)).fetchone()
   if not row:
    conn.execute('INSERT OR IGNORE INTO audiobook_albums VALUES(?,?,?,?)',(album_id,default_title,'',time.time()))
    row=conn.execute('SELECT id,title,description FROM audiobook_albums WHERE id=?',(album_id,)).fetchone()
   return {'album_id':row['id'],'title':row['title'],'description':row['description'] or ''}
  if c is not None:return fetch(c)
  with self.studio.connect() as conn:return fetch(conn)
 def save_album(self,album_id,title,description=''):
  title=str(title or '').strip()
  description=str(description or '').strip()
  if not title or len(title)>100:raise Problem('专辑名称需为1～100个字符',422)
  if len(description)>500:raise Problem('专辑简介最多500个字符',422)
  aid=str(album_id or '').strip()
  if not aid:aid='alb_'+hashlib.sha256((title+':'+str(time.time())).encode()).hexdigest()[:12]
  if not re.fullmatch(r'[A-Za-z0-9._-]{1,80}',aid):raise Problem('无效专辑标识',422)
  with self.lock:
   with self.studio.connect() as c:
    c.execute('INSERT INTO audiobook_albums(id,title,description,updated) VALUES(?,?,?,?) ON CONFLICT(id) DO UPDATE SET title=excluded.title,description=excluded.description,updated=excluded.updated',(aid,title,description,time.time()))
  return {'album_id':aid,'title':title,'description':description}
 def set_chapter_meta(self,id,album_id=None,chapter_order=None):
  with self.lock:
   row=self.row(id);data=row['data']
   if album_id is not None:
    aid=str(album_id).strip()
    if not aid:raise Problem('请选择有效专辑',422)
    with self.studio.connect() as c:
     exists=c.execute('SELECT 1 FROM audiobook_albums WHERE id=?',(aid,)).fetchone()
    if not exists:raise Problem('目标专辑不存在',404)
    data['albumId']=aid
   if chapter_order is not None:
    try:order=int(chapter_order)
    except (TypeError,ValueError):raise Problem('章节序号需为正整数',422) from None
    if not 1<=order<=9999:raise Problem('章节序号范围 1～9999',422)
    data['chapterOrder']=order
   with self.studio.connect() as c:
    c.execute('UPDATE audiobook_imports SET data=? WHERE id=?',(json.dumps(data,ensure_ascii=False),id))
   return self.detail(id)
 def row(self,id):
  if not isinstance(id,str) or not re.fullmatch(r'ab_[a-f0-9]{32}',id):raise Problem('无效章节标识',404)
  with self.studio.connect() as c:r=c.execute('SELECT * FROM audiobook_imports WHERE id=?',(id,)).fetchone()
  if not r:raise Problem('章节不存在',404)
  r=dict(r);r['data']=json.loads(r['data']);return r
 def _target_roles(self,data):
  raw=data.get('targetRoles')
  if raw:
   try:return normalize_target_roles(raw)
   except ValueError:pass
  return detect_chapter_roles(data)
 def _generated_roles(self,motion):
  if not isinstance(motion,dict):return []
  if motion.get('targetRoles'):return list(motion['targetRoles'])
  if motion.get('roles'):return list(motion['roles'].keys())
  if motion.get('actions'):return ['woody']
  return []
 def detail(self,id):
  r=self.row(id);row_data=r['data'];d=row_data;motion={}
  if r['prepared']:
   d=json.loads((Path(r['prepared'])/'performance.json').read_text());motion=d.get('motion',{})
  target_roles=self._target_roles(row_data)
  generated_roles=self._generated_roles(motion)
  cue_counts=role_cue_counts(d)
  available_roles=[{
   'role_id':spec['roleId'],'doll_id':spec['dollId'],'name':spec['name'],
   'speech_count':cue_counts[spec['roleId']]['speech'],
   'dance_count':cue_counts[spec['roleId']]['dance'],
  } for spec in ROLE_SPECS]
  role_motions={rid:{
   'role_id':rid,'doll_id':info['dollId'],'name':info.get('name',ROLE_BY_ID[rid]['name']),
   'counts':info.get('counts',{}),'action_count':len(info.get('actions',[])),
   'skipped_count':len(info.get('skipped',[])),'status':info.get('status','ready'),
  } for rid,info in (motion.get('roles') or {}).items()}
  primary_role=target_roles[0] if target_roles else 'woody'
  motion_current=motion.get('revision')==speech_motion_revision()
  roles_dirty=bool(generated_roles) and set(generated_roles)!=set(target_roles)
  album=self._album_info(row_data)
  chapter_order=self._infer_chapter_order(row_data)
  return {
   'id':id,'title':d['chapter']['title'],'book':d.get('book',{}),'chapter':d['chapter'],
   'album_id':album['album_id'],'album_title':album['title'],'album_description':album['description'],'chapter_order':chapter_order,
   'role_id':primary_role,'doll_id':ROLE_BY_ID[primary_role]['dollId'],
   'target_roles':target_roles,'target_doll_ids':[ROLE_BY_ID[x]['dollId'] for x in target_roles],
   'generated_roles':generated_roles,'roles_dirty':roles_dirty,
   'available_roles':available_roles,'role_motions':role_motions,
   'status':r['status'],'error':r['error'],'created':r['created'],'published_at':r['published'],
   'motion_current':motion_current,'motion_algorithm':MOTION_ALGORITHM,
   'dialogue_timeline':d.get('dialogueTimeline'),'timing_status':d['status'],
   'counts':d.get('counts',{}),'cues':d['cues'],'pending':d.get('pending',[]),
   'motion':motion,'audio_url':'audiobook-media/'+id+'/chapter.mp3',
  }
 def listing(self):
  with self.studio.connect() as c:
   ids=[r[0] for r in c.execute("SELECT id FROM audiobook_imports WHERE NOT EXISTS (SELECT 1 FROM release_deletions WHERE key='audiobook:'||audiobook_imports.id) ORDER BY created DESC,id")]
   chapters=[self.detail(id) for id in ids]
   chapters.sort(key=lambda ch:(ch['album_id'],ch['chapter_order'],-ch['created']))
   rows=c.execute('SELECT id,title,description,updated FROM audiobook_albums ORDER BY updated DESC,id').fetchall()
  by_album={}
  for ch in chapters:
   by_album.setdefault(ch['album_id'],[]).append(ch)
  albums=[]
  for r in rows:
   items=by_album.get(r['id'],[])
   albums.append({'album_id':r['id'],'title':r['title'],'description':r['description'] or '','chapter_count':len(items),'total_duration_ms':sum(i['chapter']['durationMs'] for i in items)})
  return {'chapters':chapters,'albums':albums}
 def set_roles(self,id,roles):
  try:normalized=normalize_target_roles(roles)
  except ValueError as e:raise Problem(str(e),422) from None
  with self.lock:
   row=self.row(id)
   if row['status']=='preparing':raise Problem('正在生成动作，请等待完成后再修改适配玩偶',409)
   data=row['data'];data['targetRoles']=normalized
   with self.studio.connect() as c:
    c.execute('UPDATE audiobook_imports SET data=? WHERE id=?',(json.dumps(data,ensure_ascii=False),id))
   return self.detail(id)
 def upload(self,source,target_roles=None):
  data,_=read_package(source)
  if data['chapter']['durationMs']>30*60*1000:raise Problem('首版章节最长30分钟',422)
  roles=normalize_target_roles(target_roles) if target_roles is not None else detect_chapter_roles(data)
  data['targetRoles']=roles
  fp=hashlib.sha256((json.dumps(data,sort_keys=True,ensure_ascii=False)+':motion-only-v4:'+speech_motion_revision()).encode()).hexdigest();id='ab_'+fp[:32]
  with self.lock:
   with self.studio.connect() as c:
    if not c.execute('SELECT 1 FROM audiobook_imports WHERE id=?',(id,)).fetchone():
     folder=self.directory/id;folder.mkdir(exist_ok=True);dest=folder/'source.zip';shutil.copyfile(source,dest)
     # Probe codec/duration during import; never postpone validation until publish.
     imported=import_package(dest,folder/'imports',target_roles=roles)
     c.execute('INSERT INTO audiobook_imports VALUES(?,?,?,?,?,?,?,?)',(id,json.dumps(data,ensure_ascii=False),'imported',str(dest),str(imported),None,time.time(),None))
   with self.studio.connect() as c:c.execute('DELETE FROM release_deletions WHERE key=?',('audiobook:'+id,))
  return self.detail(id)
 def delete(self,id):
  with self.lock:
   return self.releases.delete('audiobook',id)
 def prepare(self,id,roles=None):
  with self.lock:
   if roles is not None:
    self.set_roles(id,roles)
   row=self.row(id)
   if row['status']=='preparing':return self.detail(id)
   info=self.detail(id)
   if row['status'] in ('ready','published'):
    if info['motion_current'] and not info['roles_dirty']:return info
    if not info['motion_current']:
     # Keep already issued playback resources pinned to their old chapter identity.
     current=self.upload(row['source'],target_roles=info['target_roles'])
     if current['id']!=id:return self.prepare(current['id'])
   if len(self.workers)>=2:raise Problem('已有动作生成任务，请稍后重试',429)
   if row['data']['status']!='ready':raise Problem('章节对白时间尚未全部校准，不能生成动作',409)
   target_roles=info['target_roles']
   with self.studio.connect() as c:c.execute("UPDATE audiobook_imports SET status='preparing',error=NULL WHERE id=?",(id,))
   self.workers.add(id);threading.Thread(target=audited_target(self._prepare,lambda:self.detail(id)),args=(id,target_roles),daemon=True).start()
   return self.detail(id)
 def _prepare(self,id,target_roles):
  try:
   row=self.row(id);peer=Path(os.getenv('STUDIO_DEVICE_SERVICE_ROOT',ROOT.parent/'aliyun_realtime_mock'))
   target=import_package(row['source'],self.directory/id/'imports',peer/'assets/action-library',target_roles=target_roles)
   with self.studio.connect() as c:c.execute("UPDATE audiobook_imports SET status='ready',prepared=?,error=NULL WHERE id=?",(str(target),id))
  except Exception as e:
   with self.studio.connect() as c:c.execute("UPDATE audiobook_imports SET status='failed',error=? WHERE id=?",(str(e)[:300],id))
  finally:
   with self.lock:self.workers.discard(id)
 def publish(self,id,enabled=True):
  if type(enabled) is not bool:raise Problem('上架状态须为布尔值')
  with self.lock:
   row=self.row(id)
   if row['status'] not in ('ready','published'):raise Problem('请先生成角色对白和舞蹈动作',409)
   if enabled:
    info=self.detail(id)
    if not info['motion_current']:raise Problem('动作算法已更新，请先按最新算法生成动作后发布',409)
    if info['roles_dirty']:raise Problem('适配玩偶已修改，请先重新生成角色对白和舞蹈动作后再发布',409)
    data=json.loads((Path(row['prepared'])/'performance.json').read_text())
    if data.get('status')!='ready' or 'motion' not in data:raise Problem('章节动作未准备完成',409)
    # Check all playback resources before making the chapter visible to accounts.
    self.asset(id,'chapter.mp3')
    roles_map=data['motion'].get('roles')
    if roles_map:
     for rid in info['target_roles']:
      if rid not in roles_map:raise Problem('缺少适配玩偶动作：'+rid,409)
      for a in roles_map[rid]['actions']:self.asset(id,a['file'])
    else:
     for a in data['motion']['actions']:self.asset(id,a['file'])
   with self.studio.connect() as c:
    if enabled and c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='release_deletions'").fetchone():c.execute('DELETE FROM release_deletions WHERE key=?',('audiobook:'+id,))
    c.execute('UPDATE audiobook_imports SET status=?,published=CASE WHEN ? THEN COALESCE(published,?) ELSE published END WHERE id=?',('published' if enabled else 'ready',enabled,time.time(),id))
   return self.detail(id)
 def asset(self,id,relative):
  row=self.row(id);directory=Path(row['prepared']);data=json.loads((directory/'performance.json').read_text())
  if relative=='chapter.mp3':record=data['audio']
  else:
   motion=data.get('motion',{})
   candidates=list(motion.get('actions',[]))
   for info in (motion.get('roles') or {}).values():candidates.extend(info.get('actions',[]))
   record=next((a for a in candidates if a['file']==relative),None)
  if record is None:raise Problem('章节资源不存在',404)
  file=directory/relative
  if not file.resolve().is_relative_to(directory.resolve()):raise Problem('无效资源路径',403)
  raw=file.read_bytes()
  if hashlib.sha256(raw).hexdigest()!=record['sha256'] or ('bytes' in record and len(raw)!=record['bytes']):raise Problem('章节资源完整性校验失败',409)
  return file
 def _published_roles(self,row):
  if row['prepared']:
   perf=Path(row['prepared'])/'performance.json'
   if perf.is_file():
    data=json.loads(perf.read_text())
    return self._generated_roles(data.get('motion',{}))
  return self._target_roles(row['data'])
 def app_detail(self,id,sn='',doll_id=''):
  from .dolls import canonical_doll_id
  doll_id=canonical_doll_id(doll_id) if doll_id else ''
  row=self.row(id)
  if row['status']!='published':raise Problem('章节未发布',404)
  d=row['data'];roles=self._published_roles(row)
  album=self._album_info(d);order=self._infer_chapter_order(d)
  chosen_doll=doll_id if doll_id in ROLE_BY_DOLL and ROLE_BY_DOLL[doll_id]['roleId'] in roles else ROLE_BY_ID[roles[0]]['dollId']
  chosen_role=ROLE_BY_DOLL[chosen_doll]['roleId']
  return {'content_id':id,'content_type':'audiobook','title':d['chapter']['title'],'creation_request':d['chapter']['title'],
   'album_id':album['album_id'],'album_title':album['title'],'album_description':album['description'],'chapter_order':order,
   'device':{'sn':sn,'doll_id':chosen_doll},'partner':None,'status':'ready','error':None,'can_activate':True,
   'target_roles':roles,'target_doll_ids':[ROLE_BY_ID[x]['dollId'] for x in roles],
   'created_at':__import__('datetime').datetime.fromtimestamp(row['published'],__import__('datetime').timezone.utc).isoformat(),
   'duration_ms':d['chapter']['durationMs'],'timing_mode':'audiobook_timeline_v1','required_capabilities':['audiobook_timeline_v1'],
   'lines':[{'index':i,'speaker_id':chosen_role,'text':c['text'],'start_ms':c['startMs'],'end_ms':c['endMs']} for i,c in enumerate(d['cues'],1)]}
 def app_listing(self,sn='',doll_id=''):
  from .dolls import canonical_doll_id
  doll_id=canonical_doll_id(doll_id) if doll_id else ''
  requested_role=ROLE_BY_DOLL[doll_id]['roleId'] if doll_id in ROLE_BY_DOLL else None
  if doll_id and not requested_role:return []
  with self.studio.connect() as c:ids=[r[0] for r in c.execute("SELECT id FROM audiobook_imports WHERE status='published' ORDER BY published DESC,id")]
  result=[]
  for id in ids:
   row=self.row(id);roles=self._published_roles(row)
   if requested_role and requested_role not in roles:continue
   result.append(self.app_detail(id,sn,doll_id))
  return result
 def device_asset(self,id,relative,doll_id=''):
  from .dolls import canonical_doll_id
  doll_id=canonical_doll_id(doll_id) if doll_id else ''
  # Activations pin immutable materials even when the catalog is subsequently unlisted.
  row=self.row(id);data=json.loads((Path(row['prepared'])/'performance.json').read_text())
  if relative=='manifest':
   roles_map=data['motion'].get('roles') or {}
   role_id=ROLE_BY_DOLL[doll_id]['roleId'] if doll_id in ROLE_BY_DOLL and ROLE_BY_DOLL[doll_id]['roleId'] in roles_map else ('woody' if 'woody' in roles_map else next(iter(roles_map),'woody'))
   role_info=roles_map.get(role_id)
   spec=ROLE_BY_ID.get(role_id,ROLE_BY_ID['woody'])
   actions=role_info['actions'] if role_info else data['motion']['actions']
   skipped=role_info['skipped'] if role_info else data['motion']['skipped']
   manifest={'schema_version':1,'kind':'audiobook','version':1,'script_id':1,'content_id':id,'performance_mode':'solo','main_role':spec['roleId'],'doll_id':spec['dollId'],'peer_doll_id':'','timing_mode':'audiobook_timeline_v1','required_capabilities':['audiobook_timeline_v1'],
    'duration_ms':data['chapter']['durationMs'],'clock':'chapter_audio_position_ms','outside_cue_behavior':data['motion'].get('outsideCueBehavior','listening'),'audio':{**data['audio'],'file':'chapter.mp3'},
    'cues':data['cues'],'actions':actions,'skipped_actions':skipped}
   return json.dumps(manifest,ensure_ascii=False).encode(),'application/json'
  file=self.asset(id,relative);return file.read_bytes(),'audio/mpeg' if relative=='chapter.mp3' else 'application/octet-stream'
