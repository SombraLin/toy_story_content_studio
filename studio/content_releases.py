"""Published App content management; immutable resources outlive catalog entries."""
import hashlib
import json
import re
import time
import uuid
from pathlib import Path
from .core import Problem


class ContentReleases:
 def __init__(self,studio):
  self.studio=studio
  with studio.connect() as c:
   c.execute('CREATE TABLE IF NOT EXISTS release_deletions(key TEXT PRIMARY KEY,channel TEXT,content_id TEXT,deleted REAL,metadata TEXT)')
 def _is_pair_cid(self,channel,cid):
  return channel=='app_free' and isinstance(cid,str) and cid.startswith('pd_')
 def _row(self,channel,cid,c):
  valid_id=bool(isinstance(cid,str) and (re.fullmatch(r'(?:ab|pd)_[a-f0-9]{32}',cid) if channel=='app_free' else re.fullmatch(r'ab_[a-f0-9]{32}',cid)))
  if channel not in ('app_free','audiobook') or not valid_id:raise Problem('无效发布内容',400)
  if c.execute('SELECT 1 FROM release_deletions WHERE key=?',(channel+':'+cid,)).fetchone():raise Problem('内容已删除',410)
  table='custom_pair_free_contents' if self._is_pair_cid(channel,cid) else ('custom_free_contents' if channel=='app_free' else 'audiobook_imports')
  if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(table,)).fetchone():raise Problem('发布内容不存在',404)
  column='content_id' if channel=='app_free' else 'id'
  row=c.execute(f'SELECT * FROM {table} WHERE {column}=?',(cid,)).fetchone()
  if not row:raise Problem('发布内容不存在',404)
  return dict(row)
 def _book(self):
  from .audiobooks import Audiobooks
  book=object.__new__(Audiobooks);book.studio=self.studio
  return book
 def _idle(self,row,channel,c):
  if channel=='app_free':
   w=c.execute('SELECT status FROM custom_works WHERE id=?',(row['work_id'],)).fetchone()
   if w and w['status'] in ('generating','publishing'):raise Problem('作品正在处理中，请完成后管理发布内容',409)
  elif row['status']=='preparing':raise Problem('章节正在处理中',409)
 def _manifest(self,row,jobs):
  meta=json.loads(row['meta']);job=meta.get('job_id') or jobs.get(row['content_id'])
  if not job:return {'lines':meta.get('lines',[])}
  try:
   m=json.loads((self.studio.data_dir/'publication-jobs'/job/'app-free/manifest.json').read_text())
   return m if m['audio']['sha256']==meta['audio']['sha256'] and m['action']['sha256']==meta['action']['sha256'] else {}
  except (OSError,ValueError,KeyError):return {}
 def inventory(self):
  contents=[]
  with self.studio.connect() as c:
   tables={r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
   deleted={r[0] for r in c.execute('SELECT key FROM release_deletions')}
   jobs={}
   if 'publications' in tables:
    for row in c.execute("SELECT id,result FROM publications WHERE status='ready' ORDER BY created"):
     try:
      result=json.loads(row['result'] or '{}')
      if result.get('channel')=='app_free':jobs[result['content_id']]=row['id']
     except (ValueError,KeyError):pass
   if 'custom_free_contents' in tables:
    from .free_content import parse_visible_sns
    for r in c.execute('SELECT * FROM custom_free_contents ORDER BY published_at DESC'):
     row=dict(r);cid=row['content_id']
     if 'app_free:'+cid in deleted:continue
     w=c.execute('SELECT revision,status,job_id FROM custom_works WHERE id=?',(row['work_id'],)).fetchone()
     m=self._manifest(row,jobs)
     row_sns=sorted(parse_visible_sns(row.get('visible_sns')))
     contents.append({'channel':'app_free','version':None,'script_id':None,'content_id':cid,'source':'custom-'+row['work_id'],'partner':'','title':row['title'],'enabled':bool(row['enabled']),'visibility':'beta' if row_sns else 'public','visible_sns':row_sns,'created':row['created'],'published_at':row['published_at'],'model':'已生成音频','motion_algorithm':next((l.get('action_diagnostics',{}).get('algorithm_name') for l in m.get('lines',[]) if l.get('action_diagnostics',{}).get('algorithm_name')),None),'lines':m.get('lines',[]),'custom_work_id':row['work_id'],'creation_mode':'custom','purpose':'content','performance_mode':'solo','main_role':row['doll_id'].removeprefix('MINI-').lower(),'duration_ms':row['duration_ms'],'audio_url':f'release-media/app_free/{cid}/audio.mp3','work_revision':w['revision'] if w else None,'work_status':w['status'] if w else None,'has_prepared_update':bool(w and w['status'] in ('ready','published') and w['job_id']!=(json.loads(row['meta']).get('job_id') or jobs.get(cid)))})
   if 'custom_pair_free_contents' in tables:
    from .free_content import parse_visible_sns
    for r in c.execute('SELECT * FROM custom_pair_free_contents ORDER BY published_at DESC'):
     row=dict(r);cid=row['content_id']
     if 'app_free:'+cid in deleted:continue
     w=c.execute('SELECT revision,status,job_id FROM custom_works WHERE id=?',(row['work_id'],)).fetchone()
     meta=json.loads(row['meta']) if row.get('meta') else {}
     row_sns=sorted(parse_visible_sns(row.get('visible_sns')))
     main_role=meta.get('main_role') or row['main_doll_id'].removeprefix('MINI-').lower()
     partner_role=meta.get('partner_role') or row['partner_doll_id'].removeprefix('MINI-').lower()
     contents.append({'channel':'app_free','version':None,'script_id':None,'content_id':cid,'source':'custom-'+row['work_id'],'partner':partner_role,'title':row['title'],'enabled':bool(row['enabled']),'visibility':'beta' if row_sns else 'public','visible_sns':row_sns,'created':row['created'],'published_at':row['published_at'],'model':meta.get('algorithm_name') or '双人伴舞','motion_algorithm':meta.get('algorithm_name') or '双人伴舞','lines':[],'custom_work_id':row['work_id'],'creation_mode':'custom','purpose':'content','performance_mode':'pair','main_role':main_role,'duration_ms':row['duration_ms'],'audio_url':f'release-media/app_free/{cid}/audio.mp3','work_revision':w['revision'] if w else None,'work_status':w['status'] if w else None,'has_prepared_update':bool(w and w['status'] in ('ready','published') and w['job_id']!=meta.get('job_id'))})
   if 'audiobook_imports' in tables:
    for r in c.execute('SELECT * FROM audiobook_imports WHERE published IS NOT NULL ORDER BY published DESC'):
     row=dict(r);cid=row['id']
     if 'audiobook:'+cid in deleted:continue
     data=json.loads(row['data'])
     roles=data.get('targetRoles') or []
     if row.get('prepared'):
      try:
       perf=json.loads((Path(row['prepared'])/'performance.json').read_text())
       roles=perf.get('motion',{}).get('targetRoles') or list((perf.get('motion',{}).get('roles') or {}).keys()) or roles
      except (OSError,ValueError,KeyError):pass
     if not roles:roles=['woody']
     contents.append({'channel':'audiobook','version':None,'script_id':None,'content_id':cid,'source':'audiobook-'+cid,'partner':'','title':data['chapter']['title'],'enabled':row['status']=='published','created':row['created'],'published_at':row['published'],'model':'有声读物','lines':[],'creation_mode':'audiobook','purpose':'content','performance_mode':'solo','main_role':roles[0],'target_roles':roles,'duration_ms':data['chapter']['durationMs'],'audio_url':f'release-media/audiobook/{cid}/audio.mp3'})
  return contents
 def asset(self,channel,cid,name):
  is_pair=self._is_pair_cid(channel,cid)
  allowed=('audio.mp3','silent.mp3','main_motion.sh','partner_motion.sh') if is_pair else ('audio.mp3','motion.sh')
  if name not in allowed:raise Problem('资源不存在',404)
  with self.studio.connect() as c:row=self._row(channel,cid,c)
  if channel=='audiobook':
   if name!='audio.mp3':raise Problem('资源不存在',404)
   return self._book().asset(cid,'chapter.mp3')
  meta=json.loads(row['meta'])
  key_map={'audio.mp3':'audio','silent.mp3':'silent','main_motion.sh':'main_action','partner_motion.sh':'partner_action','motion.sh':'action'}
  record=meta[key_map[name]];file=Path(row['folder'])/name
  if not any(file.resolve().is_relative_to((self.studio.data_dir/root).resolve()) for root in ('custom-free','free-content')):raise Problem('无效资源路径',403)
  try:raw=file.read_bytes()
  except OSError:raise Problem('发布资源不存在，请重新生成后发布',409) from None
  if len(raw)!=record['bytes'] or hashlib.sha256(raw).hexdigest()!=record['sha256']:raise Problem('发布资源校验失败',409)
  return file
 def state(self,channel,cid,enabled):
  if type(enabled) is not bool:raise Problem('无效上下架状态')
  is_pair=self._is_pair_cid(channel,cid)
  if enabled:
   self.asset(channel,cid,'audio.mp3')
   if is_pair:
    for fname in ('silent.mp3','main_motion.sh','partner_motion.sh'):self.asset(channel,cid,fname)
   elif channel=='app_free':self.asset(channel,cid,'motion.sh')
   else:
    with self.studio.connect() as c:row=self._row(channel,cid,c)
    if row['status'] not in ('ready','published'):raise Problem('请先生成章节动作',409)
    detail=self._book().detail(cid)
    if not detail['motion_current']:raise Problem('动作算法已更新，请先按最新算法生成动作后发布',409)
    if detail['roles_dirty']:raise Problem('适配玩偶已修改，请先重新生成动作后再发布',409)
    data=json.loads((Path(row['prepared'])/'performance.json').read_text())
    roles_map=data['motion'].get('roles')
    if roles_map:
     for rid in detail['target_roles']:
      for action in roles_map[rid]['actions']:self._book().asset(cid,action['file'])
    else:
     for action in data['motion']['actions']:self._book().asset(cid,action['file'])
  with self.studio.connect() as c:
   c.execute('BEGIN IMMEDIATE');row=self._row(channel,cid,c)
   self._idle(row,channel,c)
   if is_pair:
    if enabled:c.execute('UPDATE custom_pair_free_contents SET enabled=0 WHERE work_id=?',(row['work_id'],))
    c.execute('UPDATE custom_pair_free_contents SET enabled=? WHERE content_id=?',(int(enabled),cid))
   elif channel=='app_free':
    if enabled:c.execute('UPDATE custom_free_contents SET enabled=0 WHERE work_id=?',(row['work_id'],))
    c.execute('UPDATE custom_free_contents SET enabled=? WHERE content_id=?',(int(enabled),cid))
   else:c.execute('UPDATE audiobook_imports SET status=? WHERE id=?',('published' if enabled else 'ready',cid))
  return {'channel':channel,'content_id':cid,'enabled':enabled}
 def delete(self,channel,cid):
  is_pair=self._is_pair_cid(channel,cid)
  with self.studio.connect() as c:
   c.execute('BEGIN IMMEDIATE');row=self._row(channel,cid,c)
   self._idle(row,channel,c)
   if channel=='app_free':
    w=c.execute('SELECT status FROM custom_works WHERE id=?',(row['work_id'],)).fetchone()
    if w and w['status'] in ('generating','publishing'):raise Problem('作品正在处理中，请完成后删除',409)
    table='custom_pair_free_contents' if is_pair else 'custom_free_contents'
    c.execute(f'UPDATE {table} SET enabled=0 WHERE content_id=?',(cid,))
   else:
    if row['status']=='preparing':raise Problem('章节正在处理中',409)
    c.execute("UPDATE audiobook_imports SET status=CASE WHEN status='published' THEN 'ready' ELSE status END WHERE id=?",(cid,))
   c.execute('INSERT INTO release_deletions VALUES(?,?,?,?,?)',(channel+':'+cid,channel,cid,time.time(),json.dumps(row,ensure_ascii=False)))
  return {'channel':channel,'content_id':cid,'deleted':True}
 def republish(self,channel,cid):
  if channel=='audiobook':return self.state(channel,cid,True)
  is_pair=self._is_pair_cid(channel,cid)
  if is_pair:
   for fname in ('audio.mp3','silent.mp3','main_motion.sh','partner_motion.sh'):self.asset(channel,cid,fname)
   new_id='pd_'+uuid.uuid4().hex;now=time.time()
   with self.studio.connect() as c:
    c.execute('BEGIN IMMEDIATE');row=self._row(channel,cid,c)
    self._idle(row,channel,c)
    c.execute('INSERT INTO custom_pair_free_contents(content_id,work_id,main_doll_id,partner_doll_id,title,duration_ms,enabled,folder,meta,created,published_at,visible_sns) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',(new_id,row['work_id'],row['main_doll_id'],row['partner_doll_id'],row['title'],row['duration_ms'],0,row['folder'],row['meta'],now,now,row.get('visible_sns') or ''))
   return {'channel':channel,'content_id':new_id,'previous_content_id':cid,'enabled':False,'publication_target':'content_platform','republished':True}
  self.asset(channel,cid,'audio.mp3');self.asset(channel,cid,'motion.sh')
  lines=next((r['lines'] for r in self.inventory() if r['channel']==channel and r['content_id']==cid),[])
  new_id='ab_'+uuid.uuid4().hex;now=time.time()
  with self.studio.connect() as c:
   c.execute('BEGIN IMMEDIATE');row=self._row(channel,cid,c)
   self._idle(row,channel,c)
   meta=json.loads(row['meta']);meta['lines']=lines
   c.execute('INSERT INTO custom_free_contents(content_id,work_id,doll_id,title,duration_ms,enabled,folder,meta,created,published_at,visible_sns) VALUES(?,?,?,?,?,?,?,?,?,?,?)',(new_id,row['work_id'],row['doll_id'],row['title'],row['duration_ms'],0,row['folder'],json.dumps(meta,ensure_ascii=False),now,now,row.get('visible_sns') or ''))
  return {'channel':channel,'content_id':new_id,'previous_content_id':cid,'enabled':False,'publication_target':'content_platform','republished':True}
 def set_visibility(self,channel,cid,visibility,visible_sns=None):
  if channel!='app_free':raise Problem('仅 App 免费内容支持设置内测 SN 可见范围')
  is_pair=self._is_pair_cid(channel,cid)
  vis=str(visibility or 'public').strip().lower()
  if vis not in ('beta','public'):raise Problem('可见范围仅支持 beta 或 public')
  from .free_content import parse_visible_sns,serialize_visible_sns
  if vis=='beta':
   sns=sorted(parse_visible_sns(visible_sns))
   if not sns:raise Problem('设置内测可见时，请至少填写或绑定一个设备 SN')
   vis_str=serialize_visible_sns(sns)
  else:
   sns=[];vis_str=''
  with self.studio.connect() as c:
   c.execute('BEGIN IMMEDIATE');self._row(channel,cid,c)
   table='custom_pair_free_contents' if is_pair else 'custom_free_contents'
   c.execute(f'UPDATE {table} SET visible_sns=? WHERE content_id=?',(vis_str,cid))
  return {'channel':channel,'content_id':cid,'visibility':vis,'visible_sns':sns}
 def rename(self,channel,cid,title):
  title=str(title or '').strip()
  if not 1<=len(title)<=100:raise Problem('标题须为 1～100 个字符')
  is_pair=self._is_pair_cid(channel,cid)
  with self.studio.connect() as c:
   c.execute('BEGIN IMMEDIATE');row=self._row(channel,cid,c)
   if channel=='app_free':
    table='custom_pair_free_contents' if is_pair else 'custom_free_contents'
    c.execute(f'UPDATE {table} SET title=? WHERE content_id=?',(title,cid))
    wid=row.get('work_id')
    if wid:
     w=c.execute('SELECT data FROM custom_works WHERE id=?',(wid,)).fetchone()
     if w:
      wdata=json.loads(w['data']);wdata['title']=title
      c.execute('UPDATE custom_works SET data=? WHERE id=?',(json.dumps(wdata,ensure_ascii=False),wid))
   elif channel=='audiobook':
    raw_data=json.loads(row['data'])
    if isinstance(raw_data.get('chapter'),dict):raw_data['chapter']['title']=title
    c.execute('UPDATE audiobook_imports SET data=? WHERE id=?',(json.dumps(raw_data,ensure_ascii=False),cid))
    perf_path=Path(row['prepared'])/'performance.json' if row.get('prepared') else None
    if perf_path and perf_path.is_file():
     perf=json.loads(perf_path.read_text())
     if isinstance(perf.get('chapter'),dict):perf['chapter']['title']=title
     tmp=perf_path.with_suffix('.json.tmp');tmp.write_text(json.dumps(perf,ensure_ascii=False,indent=2));tmp.replace(perf_path)
  return {'channel':channel,'content_id':cid,'title':title}
