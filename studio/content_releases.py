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
 def _row(self,channel,cid,c):
  if channel not in ('app_free','audiobook') or not isinstance(cid,str) or not re.fullmatch(r'ab_[a-f0-9]{32}',cid):raise Problem('无效发布内容',400)
  if c.execute('SELECT 1 FROM release_deletions WHERE key=?',(channel+':'+cid,)).fetchone():raise Problem('内容已删除',410)
  table='custom_free_contents' if channel=='app_free' else 'audiobook_imports'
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
    for r in c.execute('SELECT * FROM custom_free_contents ORDER BY published_at DESC'):
     row=dict(r);cid=row['content_id']
     if 'app_free:'+cid in deleted:continue
     w=c.execute('SELECT revision,status,job_id FROM custom_works WHERE id=?',(row['work_id'],)).fetchone()
     m=self._manifest(row,jobs)
     contents.append({'channel':'app_free','version':None,'script_id':None,'content_id':cid,'source':'custom-'+row['work_id'],'partner':'','title':row['title'],'enabled':bool(row['enabled']),'created':row['created'],'published_at':row['published_at'],'model':'已生成音频','motion_algorithm':next((l.get('action_diagnostics',{}).get('algorithm_name') for l in m.get('lines',[]) if l.get('action_diagnostics',{}).get('algorithm_name')),None),'lines':m.get('lines',[]),'custom_work_id':row['work_id'],'creation_mode':'custom','purpose':'content','performance_mode':'solo','main_role':row['doll_id'].removeprefix('MINI-').lower(),'duration_ms':row['duration_ms'],'audio_url':f'release-media/app_free/{cid}/audio.mp3','work_revision':w['revision'] if w else None,'work_status':w['status'] if w else None,'has_prepared_update':bool(w and w['status'] in ('ready','published') and w['job_id']!=(json.loads(row['meta']).get('job_id') or jobs.get(cid)))})
   if 'audiobook_imports' in tables:
    for r in c.execute('SELECT * FROM audiobook_imports WHERE published IS NOT NULL ORDER BY published DESC'):
     row=dict(r);cid=row['id']
     if 'audiobook:'+cid in deleted:continue
     data=json.loads(row['data'])
     contents.append({'channel':'audiobook','version':None,'script_id':None,'content_id':cid,'source':'audiobook-'+cid,'partner':'','title':data['chapter']['title'],'enabled':row['status']=='published','created':row['created'],'published_at':row['published'],'model':'有声读物','lines':[],'creation_mode':'audiobook','purpose':'content','performance_mode':'solo','main_role':'woody','duration_ms':data['chapter']['durationMs'],'audio_url':f'release-media/audiobook/{cid}/audio.mp3'})
  return contents
 def asset(self,channel,cid,name):
  if name not in ('audio.mp3','motion.sh'):raise Problem('资源不存在',404)
  with self.studio.connect() as c:row=self._row(channel,cid,c)
  if channel=='audiobook':
   if name!='audio.mp3':raise Problem('资源不存在',404)
   return self._book().asset(cid,'chapter.mp3')
  meta=json.loads(row['meta']);record=meta['audio' if name=='audio.mp3' else 'action'];file=Path(row['folder'])/name
  if not file.resolve().is_relative_to((self.studio.data_dir/'custom-free').resolve()):raise Problem('无效资源路径',403)
  try:raw=file.read_bytes()
  except OSError:raise Problem('发布资源不存在，请重新生成后发布',409) from None
  if len(raw)!=record['bytes'] or hashlib.sha256(raw).hexdigest()!=record['sha256']:raise Problem('发布资源校验失败',409)
  return file
 def state(self,channel,cid,enabled):
  if type(enabled) is not bool:raise Problem('无效上下架状态')
  if enabled:
   self.asset(channel,cid,'audio.mp3')
   if channel=='app_free':self.asset(channel,cid,'motion.sh')
   else:
    with self.studio.connect() as c:row=self._row(channel,cid,c)
    if row['status'] not in ('ready','published'):raise Problem('请先生成章节动作',409)
    data=json.loads((Path(row['prepared'])/'performance.json').read_text())
    for action in data['motion']['actions']:self._book().asset(cid,action['file'])
  with self.studio.connect() as c:
   c.execute('BEGIN IMMEDIATE');row=self._row(channel,cid,c)
   self._idle(row,channel,c)
   if channel=='app_free':
    if enabled:c.execute('UPDATE custom_free_contents SET enabled=0 WHERE work_id=?',(row['work_id'],))
    c.execute('UPDATE custom_free_contents SET enabled=? WHERE content_id=?',(int(enabled),cid))
   else:c.execute('UPDATE audiobook_imports SET status=? WHERE id=?',('published' if enabled else 'ready',cid))
  return {'channel':channel,'content_id':cid,'enabled':enabled}
 def delete(self,channel,cid):
  with self.studio.connect() as c:
   c.execute('BEGIN IMMEDIATE');row=self._row(channel,cid,c)
   self._idle(row,channel,c)
   if channel=='app_free':
    w=c.execute('SELECT status FROM custom_works WHERE id=?',(row['work_id'],)).fetchone()
    if w and w['status'] in ('generating','publishing'):raise Problem('作品正在处理中，请完成后删除',409)
    c.execute('UPDATE custom_free_contents SET enabled=0 WHERE content_id=?',(cid,))
   else:
    if row['status']=='preparing':raise Problem('章节正在处理中',409)
    c.execute("UPDATE audiobook_imports SET status='ready' WHERE id=?",(cid,))
   c.execute('INSERT INTO release_deletions VALUES(?,?,?,?,?)',(channel+':'+cid,channel,cid,time.time(),json.dumps(row,ensure_ascii=False)))
  return {'channel':channel,'content_id':cid,'deleted':True}
 def republish(self,channel,cid):
  if channel=='audiobook':return self.state(channel,cid,True)
  self.asset(channel,cid,'audio.mp3');self.asset(channel,cid,'motion.sh')
  lines=next((r['lines'] for r in self.inventory() if r['channel']==channel and r['content_id']==cid),[])
  new_id='ab_'+uuid.uuid4().hex;now=time.time()
  with self.studio.connect() as c:
   c.execute('BEGIN IMMEDIATE');row=self._row(channel,cid,c)
   self._idle(row,channel,c)
   meta=json.loads(row['meta']);meta['lines']=lines
   c.execute('UPDATE custom_free_contents SET enabled=0 WHERE work_id=?',(row['work_id'],))
   c.execute('INSERT INTO custom_free_contents VALUES(?,?,?,?,?,?,?,?,?,?)',(new_id,row['work_id'],row['doll_id'],row['title'],row['duration_ms'],1,row['folder'],json.dumps(meta,ensure_ascii=False),now,now))
  return {'channel':channel,'content_id':new_id,'previous_content_id':cid,'enabled':True,'republished':True}
