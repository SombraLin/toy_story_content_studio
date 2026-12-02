"""Published single-role chapters. Approved mix stays immutable; no model calls."""
import hashlib,json,os,re,shutil,tempfile,threading,time
from pathlib import Path
from .core import ROOT,Problem
from .audiobook_performance import import_package,read_package

class Audiobooks:
 def __init__(self,studio):
  self.studio=studio;self.directory=studio.data_dir/'audiobooks';self.directory.mkdir(exist_ok=True)
  self.lock=threading.RLock();self.workers=set()
  with studio.connect() as c:
   c.execute('CREATE TABLE IF NOT EXISTS audiobook_imports(id TEXT PRIMARY KEY,data TEXT,status TEXT,source TEXT,prepared TEXT,error TEXT,created REAL,published REAL)')
   c.execute("UPDATE audiobook_imports SET status='failed',error='服务重启，请重新生成动作' WHERE status='preparing'")
 def row(self,id):
  if not isinstance(id,str) or not re.fullmatch(r'ab_[a-f0-9]{32}',id):raise Problem('无效章节标识',404)
  with self.studio.connect() as c:r=c.execute('SELECT * FROM audiobook_imports WHERE id=?',(id,)).fetchone()
  if not r:raise Problem('章节不存在',404)
  r=dict(r);r['data']=json.loads(r['data']);return r
 def detail(self,id):
  r=self.row(id);d=r['data'];motion={}
  if r['prepared']:
   d=json.loads((Path(r['prepared'])/'performance.json').read_text());motion=d.get('motion',{})
  return {'id':id,'title':d['chapter']['title'],'book':d.get('book',{}),'chapter':d['chapter'],'role_id':'woody','doll_id':'MINI-WOODY','status':r['status'],'error':r['error'],'created':r['created'],'published_at':r['published'],
   'timing_status':d['status'],'counts':d.get('counts',{}),'cues':d['cues'],'pending':d.get('pending',[]),'motion':motion,'audio_url':'audiobook-media/'+id+'/chapter.mp3'}
 def listing(self):
  with self.studio.connect() as c:ids=[r[0] for r in c.execute('SELECT id FROM audiobook_imports ORDER BY created DESC,id')]
  return {'chapters':[self.detail(id) for id in ids]}
 def upload(self,source):
  data,_=read_package(source)
  if data['chapter']['durationMs']>30*60*1000:raise Problem('首版章节最长30分钟',422)
  fp=hashlib.sha256((json.dumps(data,sort_keys=True,ensure_ascii=False)+':motion-only-v2').encode()).hexdigest();id='ab_'+fp[:32]
  with self.lock:
   with self.studio.connect() as c:
    if not c.execute('SELECT 1 FROM audiobook_imports WHERE id=?',(id,)).fetchone():
     folder=self.directory/id;folder.mkdir(exist_ok=True);dest=folder/'source.zip';shutil.copyfile(source,dest)
     # Probe codec/duration during import; never postpone validation until publish.
     imported=import_package(dest,folder/'imports')
     c.execute('INSERT INTO audiobook_imports VALUES(?,?,?,?,?,?,?,?)',(id,json.dumps(data,ensure_ascii=False),'imported',str(dest),str(imported),None,time.time(),None))
  return self.detail(id)
 def prepare(self,id):
  with self.lock:
   row=self.row(id)
   if row['status'] in ('preparing','ready','published'):return self.detail(id)
   if len(self.workers)>=2:raise Problem('已有动作生成任务，请稍后重试',429)
   if row['data']['status']!='ready':raise Problem('胡迪对白时间尚未全部校准，不能生成动作',409)
   with self.studio.connect() as c:c.execute("UPDATE audiobook_imports SET status='preparing',error=NULL WHERE id=?",(id,))
   self.workers.add(id);threading.Thread(target=self._prepare,args=(id,),daemon=True).start()
   return self.detail(id)
 def _prepare(self,id):
  try:
   row=self.row(id);peer=Path(os.getenv('STUDIO_DEVICE_SERVICE_ROOT',ROOT.parent/'aliyun_realtime_mock'))
   target=import_package(row['source'],self.directory/id/'imports',peer/'assets/action-library')
   with self.studio.connect() as c:c.execute("UPDATE audiobook_imports SET status='ready',prepared=?,error=NULL WHERE id=?",(str(target),id))
  except Exception as e:
   with self.studio.connect() as c:c.execute("UPDATE audiobook_imports SET status='failed',error=? WHERE id=?",(str(e)[:300],id))
  finally:
   with self.lock:self.workers.discard(id)
 def publish(self,id,enabled=True):
  if type(enabled) is not bool:raise Problem('上架状态须为布尔值')
  with self.lock:
   row=self.row(id)
   if row['status'] not in ('ready','published'):raise Problem('请先生成章节动作',409)
   if enabled:
    data=json.loads((Path(row['prepared'])/'performance.json').read_text())
    if data.get('status')!='ready' or 'motion' not in data:raise Problem('章节动作未准备完成',409)
    # Check all playback resources before making the chapter visible to accounts.
    self.asset(id,'chapter.mp3')
    for a in data['motion']['actions']:self.asset(id,a['file'])
   with self.studio.connect() as c:
    if enabled and c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='release_deletions'").fetchone():c.execute('DELETE FROM release_deletions WHERE key=?',('audiobook:'+id,))
    c.execute('UPDATE audiobook_imports SET status=?,published=CASE WHEN ? THEN COALESCE(published,?) ELSE published END WHERE id=?',('published' if enabled else 'ready',enabled,time.time(),id))
   return self.detail(id)
 def asset(self,id,relative):
  row=self.row(id);directory=Path(row['prepared']);data=json.loads((directory/'performance.json').read_text())
  if relative=='chapter.mp3':record=data['audio']
  else:record=next((a for a in data.get('motion',{}).get('actions',[]) if a['file']==relative),None)
  if record is None:raise Problem('章节资源不存在',404)
  file=directory/relative
  if not file.resolve().is_relative_to(directory.resolve()):raise Problem('无效资源路径',403)
  raw=file.read_bytes()
  if hashlib.sha256(raw).hexdigest()!=record['sha256'] or ('bytes' in record and len(raw)!=record['bytes']):raise Problem('章节资源完整性校验失败',409)
  return file
 def app_detail(self,id,sn=''):
  row=self.row(id)
  if row['status']!='published':raise Problem('章节未发布',404)
  d=row['data'];return {'content_id':id,'content_type':'audiobook','title':d['chapter']['title'],'creation_request':d['chapter']['title'],
   'device':{'sn':sn,'doll_id':'MINI-WOODY'},'partner':None,'status':'ready','error':None,'can_activate':True,
   'created_at':__import__('datetime').datetime.fromtimestamp(row['published'],__import__('datetime').timezone.utc).isoformat(),
   'duration_ms':d['chapter']['durationMs'],'timing_mode':'audiobook_timeline_v1','required_capabilities':['audiobook_timeline_v1'],
   'lines':[{'index':i,'speaker_id':'woody','text':c['text'],'start_ms':c['startMs'],'end_ms':c['endMs']} for i,c in enumerate(d['cues'],1)]}
 def app_listing(self,sn='',doll_id=''):
  if doll_id and doll_id!='MINI-WOODY':return []
  with self.studio.connect() as c:ids=[r[0] for r in c.execute("SELECT id FROM audiobook_imports WHERE status='published' ORDER BY published DESC,id")]
  return [self.app_detail(id,sn) for id in ids]
 def device_asset(self,id,relative):
  # Activations pin immutable materials even when the catalog is subsequently unlisted.
  row=self.row(id);data=json.loads((Path(row['prepared'])/'performance.json').read_text())
  if relative=='manifest':
   manifest={'schema_version':1,'kind':'audiobook','version':1,'script_id':1,'content_id':id,'performance_mode':'solo','main_role':'woody','doll_id':'MINI-WOODY','peer_doll_id':'','timing_mode':'audiobook_timeline_v1','required_capabilities':['audiobook_timeline_v1'],
    'duration_ms':data['chapter']['durationMs'],'clock':'chapter_audio_position_ms','outside_cue_behavior':'idle','audio':{**data['audio'],'file':'chapter.mp3'},
    'cues':data['cues'],'actions':data['motion']['actions'],'skipped_actions':data['motion']['skipped']}
   return json.dumps(manifest,ensure_ascii=False).encode(),'application/json'
  file=self.asset(id,relative);return file.read_bytes(),'audio/mpeg' if relative=='chapter.mp3' else 'application/octet-stream'
