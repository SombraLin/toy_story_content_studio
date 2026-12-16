"""Explicit publication only. Build as the studio user; commit via a narrow broker."""
from .motion_v5 import motion_revision
import hashlib,json,os,shutil,socket,subprocess,threading,time,uuid
from pathlib import Path
from .core import ROOT,Problem
from .native_registry import original
from .timing import schedule
class Publisher:
 def __init__(self,studio):
  self.studio=studio;self.lock=threading.Lock()
  from .content_releases import ContentReleases
  self.content_releases=ContentReleases(studio)
  with studio.connect() as c:
   c.execute('CREATE TABLE IF NOT EXISTS publications(id TEXT PRIMARY KEY,source TEXT,partner TEXT,fingerprint TEXT,status TEXT,result TEXT,error TEXT,created REAL)')
   c.execute('CREATE TABLE IF NOT EXISTS batch_publications(job_id TEXT PRIMARY KEY,entry_id TEXT)')
   c.execute("UPDATE publications SET status='failed',error='服务重启，请重新点击发布' WHERE status='building'")
 def rpc(self,payload):
  try:
   with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as sock:
    sock.settimeout(90);sock.connect(os.getenv('STUDIO_PUBLISH_SOCKET','/run/toy-studio-publisher/publish.sock'));sock.sendall(json.dumps(payload).encode()+b'\n')
    with sock.makefile('rb') as stream:result=json.loads(stream.readline(4*1024*1024))
   if 'error' in result:raise Problem(result['error'],409)
   return result
  except (OSError,ValueError):raise Problem('设备发布服务不可用，请检查服务器发布配置',503) from None
 def library(self):
  try:remote=self.rpc({'operation':'library'})
  except Problem:remote={'contents':[],'errors':[],'warnings':['设备素材库暂不可用，仍可管理 App 内容']}
  with self.studio.connect() as c:
   drafts=[dict(row) for row in c.execute('SELECT source,partner,revision,data FROM drafts')]
   completed=[dict(row) for row in c.execute("SELECT created,result FROM publications WHERE status='ready' ORDER BY created DESC")]
   attempts=[dict(row) for row in c.execute('SELECT id,source,partner,status,error,created,result FROM publications WHERE id NOT IN (SELECT job_id FROM batch_publications) ORDER BY created DESC LIMIT 100')]
   tables={r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
   custom_drafts=[dict(row) for row in c.execute('SELECT id,revision,data,status FROM custom_works')] if 'custom_works' in tables else []
  times={}
  for row in completed:
   result=json.loads(row['result'] or '{}')
   if result.get('version'):times.setdefault(result['version'],row['created'])
  for attempt in attempts:
   attempt.pop('result',None)
   if attempt['source'].startswith('custom-'):attempt['custom_work_id']=attempt['source'][7:]
  for row in remote['contents']:
   row['created']=times.get(row['version']);row['channel']='peer'
  for row in drafts:
   row['data']=json.loads(row['data']);row['complete']=len(row['data'].get('lines',[]))==4 and all(l.get('text','').strip() for l in row['data'].get('lines',[]))
  for row in custom_drafts:
   d=json.loads(row['data']);drafts.append({'source':'custom-'+row['id'],'partner':d.get('partner') or '', 'custom_work_id':row['id'],'revision':row['revision'],'data':d,'creation_mode':'custom','main_role':d['main_role'],'performance_mode':d['performance_mode'],'purpose':d.get('purpose','content'),'complete':bool(d['lines']) and all(l.get('text') or l.get('audio_source')=='upload' for l in d['lines'])})
  contents=remote['contents']+self.content_releases.inventory()
  contents.sort(key=lambda r:r.get('published_at') or r.get('created') or 0,reverse=True)
  return {**remote,'contents':contents,'drafts':drafts,'attempts':attempts}
 def set_enabled(self,version,sid,enabled,channel='peer',content_id=None):
  if not self.lock.acquire(blocking=False):raise Problem('正在发布，请稍后再管理上下架',409)
  try:
   if channel!='peer':return self.content_releases.state(channel,content_id,enabled)
   return self.rpc({'operation':'set_enabled','version':version,'script_id':sid,'enabled':enabled})
  finally:self.lock.release()
 def republish(self,version,sid,channel='peer',content_id=None):
  if not self.lock.acquire(blocking=False):raise Problem('正在发布，请稍后再重新发布',409)
  try:
   if channel!='peer':return self.content_releases.republish(channel,content_id)
   return self.rpc({'operation':'republish','version':version,'script_id':sid})
  finally:self.lock.release()
 def delete(self,version,sid,channel='peer',content_id=None):
  if not self.lock.acquire(blocking=False):raise Problem('正在发布，请稍后再删除',409)
  try:
   if channel!='peer':return self.content_releases.delete(channel,content_id)
   return self.rpc({'operation':'delete','version':version,'script_id':sid})
  finally:self.lock.release()
 def rename(self,version,sid,title,channel='peer',content_id=None):
  title=str(title or '').strip()
  if not 1<=len(title)<=100:raise Problem('标题须为 1～100 个字符')
  if not self.lock.acquire(blocking=False):raise Problem('正在发布，请稍后再修改标题',409)
  try:
   if channel!='peer':return self.content_releases.rename(channel,content_id,title)
   return self.rpc({'operation':'rename','version':version,'script_id':sid,'title':title})
  finally:self.lock.release()
 def input(self,source,partner,model,rate,prompt_model,view=None):
  s=view or self.studio;s.pair(source,partner)
  try:original(source,partner)
  except ValueError as e:raise Problem(str(e)) from None
  draft=s.draft(source,partner);speech=s.speech_status(source,partner,model,rate,prompt_model)
  missing=[i+1 for i,row in enumerate(speech) if not row]
  if missing:raise Problem('请先合成当前所选音频模型的第 '+ '、'.join(map(str,missing))+' 句音频')
  fp=hashlib.sha256(json.dumps({'motion_revision':motion_revision(),'source':source,'partner':partner,'lines':[{k:r[k] for k in ('speaker_id','emotion','text')} for r in draft['lines']],'audio':[r['fingerprint'] for r in speech],**schedule(draft),**({'variant_id':draft.get('variant_id','v01'),'context':{k:draft.get(k,'') for k in ('title','premise','instructions','creative_intent')}} if partner=='solo' else {})},sort_keys=True,ensure_ascii=False).encode()).hexdigest()
  return draft,speech,fp
 def status(self,source,partner,model,rate,prompt_model=None):
  reason=None;fp=None
  try:_,_,fp=self.input(source,partner,model,rate,prompt_model)
  except Problem as e:reason=str(e)
  with self.studio.connect() as c:row=c.execute('SELECT * FROM publications WHERE source=? AND partner=? AND id NOT IN (SELECT job_id FROM batch_publications) ORDER BY created DESC LIMIT 1',(source,partner)).fetchone()
  latest=dict(row) if row else None
  if latest:latest['result']=json.loads(latest['result']) if latest['result'] else None
  live=None;library_error=None
  try:
   if fp:live=next((r for r in self.rpc({'operation':'library'})['contents'] if r['source']==source and r['partner']==partner and r.get('fingerprint')==fp),None)
  except Problem as e:library_error=str(e)
  return {'eligible':reason is None,'reason':reason,'latest':latest,'current_published':bool(live),'published':live,'library_error':library_error}
 def publish(self,source,partner,revision,model,rate,prompt_model,request_id):
  try:uuid.UUID(request_id)
  except (ValueError,TypeError,AttributeError):raise Problem('无效的发布请求标识')
  if not self.lock.acquire(blocking=False):raise Problem('已有发布任务，请等待完成',409)
  job=None
  try:
   draft,speech,fp=self.input(source,partner,model,rate,prompt_model)
   if draft['revision']!=revision:raise Problem('稿件已变化，请刷新后重新发布',409)
   with self.studio.connect() as c:
    old=c.execute('SELECT * FROM publications WHERE id=?',(request_id,)).fetchone()
    if old:
     if old['fingerprint']!=fp:raise Problem('发布请求标识不能用于其他内容',409)
     if old['status']=='ready':return json.loads(old['result'])
     raise Problem('该发布请求未成功，请检查结果后重新点击',409)
    c.execute('INSERT INTO publications VALUES(?,?,?,?,?,?,?,?)',(request_id,source,partner,fp,'building',None,None,time.time()));job=request_id
   info=self.rpc({'operation':'status','reserve':True})
   folder=self.studio.data_dir/'publication-jobs'/request_id;folder.mkdir(parents=True)
   rows=[]
   for i,audio in enumerate(speech,1):
    name=f"{i:02d}_{audio['speaker_id']}.mp3";raw=(self.studio.audio_dir/(audio['fingerprint']+'.mp3')).read_bytes()
    if hashlib.sha256(raw).hexdigest()!=audio['sha256']:raise Problem('试听音频校验失败，请重新合成')
    (folder/name).write_bytes(raw);rows.append({**audio,'index':i,'file':name})
   (folder/'snapshot.json').write_text(json.dumps({'draft':{'source':source,'partner':partner,'revision':revision,'data':draft},'speech':rows,'publication_fingerprint':fp},ensure_ascii=False))
   command=[os.sys.executable,str(ROOT/'scripts/publish_device_continuation.py'),'--snapshot',str(folder/'snapshot.json'),'--peer-root',info['peer_root'],'--version',str(info['next_version']),'--output-root',str(folder/'pack')]
   result=subprocess.run(command,capture_output=True,text=True,timeout=180)
   if result.returncode:raise Problem('发布素材处理失败：'+result.stderr.strip().splitlines()[-1][:180],422)
   # A second editor or changed voice prompt must not silently publish a stale draft.
   current,_,current_fp=self.input(source,partner,model,rate,prompt_model)
   if current['revision']!=revision or current_fp!=fp:raise Problem('处理期间稿件或音频已变化，未更新设备',409)
   result=self.rpc({'operation':'publish','job_id':request_id})
   with self.studio.connect() as c:c.execute("UPDATE publications SET status='ready',result=? WHERE id=?",(json.dumps(result,ensure_ascii=False),request_id))
   return result
  except Exception as e:
   message=str(e) if isinstance(e,Problem) else '发布处理失败，设备绑定未确认，请检查发布记录'
   if job:
    with self.studio.connect() as c:c.execute("UPDATE publications SET status='failed',error=? WHERE id=?",(message,job))
   if isinstance(e,Problem):raise
   raise Problem(message,500) from None
  finally:self.lock.release()

 def prepare_batch(self,view,entry_id,source,partner,model,rate,prompt_model=None):
  """Build immutable materials without changing the live recommendation pool."""
  if not self.lock.acquire(blocking=False):raise Problem('已有素材处理任务，请稍后重试',409)
  job_id=str(uuid.uuid4())
  try:
   draft,speech,fp=self.input(source,partner,model,rate,prompt_model,view=view)
   with self.studio.connect() as c:
    c.execute('INSERT INTO publications VALUES(?,?,?,?,?,?,?,?)',(job_id,source,partner,fp,'building',None,None,time.time()))
    c.execute('INSERT INTO batch_publications VALUES(?,?)',(job_id,entry_id))
   info=self.rpc({'operation':'status','reserve':True})
   folder=self.studio.data_dir/'publication-jobs'/job_id;folder.mkdir(parents=True)
   rows=[]
   for i,audio in enumerate(speech,1):
    name=f"{i:02d}_{audio['speaker_id']}.mp3";raw=(self.studio.audio_dir/(audio['fingerprint']+'.mp3')).read_bytes()
    if hashlib.sha256(raw).hexdigest()!=audio['sha256']:raise Problem('音频校验失败，请重新合成')
    (folder/name).write_bytes(raw);rows.append({**audio,'index':i,'file':name})
   snapshot={'draft':{'source':source,'partner':partner,'revision':1,'data':draft},'speech':rows,'publication_fingerprint':fp,'batch_entry_id':entry_id}
   (folder/'snapshot.json').write_text(json.dumps(snapshot,ensure_ascii=False))
   existing=next((r for r in self.rpc({'operation':'library'})['contents'] if r['source']==source and r['partner']==partner and r.get('fingerprint')==fp),None)
   manifest=None
   if existing:
    from .release_library import peer_api
    _,resolve,_=peer_api();root=Path(info['peer_root'])
    before=json.loads((root/f"v{existing['version']}"/'manifest.json').read_text())
    script=next(r for r in before['scripts'] if r['id']==f"wb_greeting_{existing['script_id']:02d}")
    needs_woody_speech=script.get('performance_mode')=='solo' and script.get('main_role')=='woody'
    if all(r.get('normalization') and r.get('action_diagnostics',{}).get('motion_revision')==motion_revision() and r.get('action_diagnostics',{}).get('continuous') and (not needs_woody_speech or r.get('action_diagnostics',{}).get('engine')=='woody_speech_v1') for r in script['lines']):
     pack=folder/'pack'/f"v{info['next_version']}";pack.mkdir(parents=True)
     for line in script['lines']:
      for asset in (line,line['action']):
       _,path=resolve(root,f"v{existing['version']}/"+asset['file']);target=pack/asset['file'];target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(path,target)
     script['title']=draft.get('title','')
     for line,data in zip(script['lines'],draft['lines']):line.update(data)
     before.update(version=info['next_version'],scripts=[script]);before['studio'].update(batch_entry_id=entry_id,draft_revision=1,content_id=existing['content_id'])
     (pack/'manifest.json').write_text(json.dumps(before,ensure_ascii=False,indent=2));manifest=before
   if manifest is None:
    result=subprocess.run([os.sys.executable,str(ROOT/'scripts/publish_device_continuation.py'),'--snapshot',str(folder/'snapshot.json'),'--peer-root',info['peer_root'],'--version',str(info['next_version']),'--output-root',str(folder/'pack')],capture_output=True,text=True,timeout=180)
    if result.returncode:raise Problem('动作素材处理失败：'+(result.stderr.strip().splitlines() or ['未知错误'])[-1][:180],422)
    manifest=json.loads((folder/'pack'/f"v{info['next_version']}"/'manifest.json').read_text())
   with self.studio.connect() as c:c.execute("UPDATE publications SET status='prepared' WHERE id=?",(job_id,))
   return job_id,manifest
  except Exception as exc:
   message=str(exc) if isinstance(exc,Problem) else '素材生成失败，请重试'
   with self.studio.connect() as c:c.execute("UPDATE publications SET status='failed',error=? WHERE id=?",(message,job_id))
   if isinstance(exc,Problem):raise
   raise Problem(message,500) from None
  finally:self.lock.release()

 def commit_batch(self,entry_id,job_id):
  if not self.lock.acquire(blocking=False):raise Problem('已有发布任务，请稍后重试',409)
  try:
   with self.studio.connect() as c:
    row=c.execute('SELECT * FROM publications WHERE id=?',(job_id,)).fetchone()
    entry=c.execute('SELECT publication_id,status FROM batch_entries WHERE id=?',(entry_id,)).fetchone()
   if not row or not entry or entry['publication_id']!=job_id or entry['status']!='publishing':raise Problem('批次发布状态已变化',409)
   if row['status']=='ready':return json.loads(row['result'])
   if row['status']!='prepared':raise Problem('请先生成完整音频和动作',409)
   result=self.rpc({'operation':'publish','job_id':job_id})
   with self.studio.connect() as c:c.execute("UPDATE publications SET status='ready',result=?,error=NULL WHERE id=?",(json.dumps(result,ensure_ascii=False),job_id))
   return result
  finally:self.lock.release()
