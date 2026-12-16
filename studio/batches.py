"""Explicit, resumable batch import -> audio -> authored motion -> publication."""
from .staff import audited_target
from .motion_v5 import motion_revision
import concurrent.futures,copy,hashlib,json,re,threading,time,uuid
from pathlib import Path
from .core import Problem
from .native_registry import original

BUSY=('generating','publishing')

def frozen(studio,source,partner,data):
 view=copy.copy(studio)
 def draft(s,p,c=None):
  if (s,p)!=(source,partner):raise Problem('批次角色不匹配')
  return {**copy.deepcopy(data),'revision':1}
 view.draft=draft
 return view

class Batches:
 def __init__(self,studio,publisher):
  self.studio=studio;self.publisher=publisher;self.worker=threading.Lock()
  with studio.connect() as c:
   c.executescript('''CREATE TABLE IF NOT EXISTS batches(id TEXT PRIMARY KEY,fingerprint TEXT,title TEXT,status TEXT,model TEXT,rate REAL,created REAL,error TEXT);
   CREATE TABLE IF NOT EXISTS batch_entries(id TEXT PRIMARY KEY,batch_id TEXT,idx INTEGER,source TEXT,partner TEXT,variant_id TEXT,data TEXT,status TEXT,publication_id TEXT,audio TEXT,result TEXT,error TEXT,UNIQUE(batch_id,idx));''')
   c.execute("UPDATE batches SET status='interrupted',error='任务已中断，可点击重试' WHERE status IN ('generating','publishing')")
   c.execute("UPDATE batch_entries SET status='failed',error='任务已中断，可点击重试' WHERE status IN ('audio_generating','preparing')")
   c.execute("UPDATE batch_entries SET status='prepared',error='发布已中断，可重新点击发布确认结果' WHERE status='publishing'")
 def _batch(self,batch_id,c):
  row=c.execute('SELECT * FROM batches WHERE id=?',(batch_id,)).fetchone()
  if not row:raise Problem('批次不存在',404)
  return dict(row)
 def parse(self,files,request_id):
  try:
   if str(uuid.UUID(request_id))!=request_id:raise ValueError()
  except (ValueError,TypeError,AttributeError):raise Problem('无效导入标识') from None
  if not isinstance(files,list) or not 1<=len(files)<=20:raise Problem('请选择 1～20 个 JSON 文件')
  entries=[];errors=[];seen=set();names=[];total=0
  for file in files:
   if not isinstance(file,dict) or not isinstance(file.get('name'),str) or not 1<=len(file['name'])<=200:raise Problem('文件名无效')
   name=file['name'];names.append(name);payload=file.get('data')
   if not isinstance(payload,dict) or type(payload.get('schema_version')) is not int or payload['schema_version']!=1 or not isinstance(payload.get('entries'),list) or not payload['entries']:
    errors.append(f'{name}：需要 schema_version=1 和非空 entries 数组');continue
   total+=len(payload['entries'])
   if total>200:raise Problem('单批最多导入 200 组对白')
   for index,item in enumerate(payload['entries'],1):
    try:
     if not isinstance(item,dict):raise ValueError('条目须为对象')
     source=item.get('source');partner='solo' if item.get('partner') is None else item.get('partner');variant=item.get('variant_id','v01')
     if not isinstance(source,str) or not isinstance(partner,str):raise ValueError('缺少原声或伙伴 ID')
     if not isinstance(variant,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,40}',variant):raise ValueError('variant_id 需为 1～40 位字母、数字、下划线或横线')
     original(source,partner);clean=self.studio.validate(item,source,partner,generated=False);clean['variant_id']=variant
     if partner=='solo':clean.update(performance_mode='solo',main_role=self.studio.sources[source]['role_id'])
     if any(len(line['text'])<6 for line in clean['lines']):raise ValueError('每句台词至少 6 个字符')
     if (source,partner,variant) in seen:raise ValueError('同一原声和伙伴的 variant_id 重复，请为不同版本设置不同标记')
     seen.add((source,partner,variant));entries.append({'source':source,'partner':partner,'variant_id':variant,'data':clean})
    except (Problem,ValueError,TypeError,KeyError) as exc:errors.append(f'{name} 第 {index} 组：{exc}')
  if errors:raise Problem('解析失败，请修正后重新导入',errors=errors[:30])
  if not entries:raise Problem('没有可导入的对白')
  fp=hashlib.sha256(json.dumps(entries,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
  with self.studio.connect() as c:
   c.execute('BEGIN IMMEDIATE');old=c.execute('SELECT fingerprint FROM batches WHERE id=?',(request_id,)).fetchone()
   if old:
    if old['fingerprint']!=fp:raise Problem('导入标识已用于其他文件',409)
   else:
    title=names[0] if len(names)==1 else f'{names[0]} 等 {len(names)} 个文件'
    c.execute('INSERT INTO batches VALUES(?,?,?,?,?,?,?,?)',(request_id,fp,title,'parsed',None,None,time.time(),None))
    for index,item in enumerate(entries,1):c.execute('INSERT INTO batch_entries VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',(str(uuid.uuid4()),request_id,index,item['source'],item['partner'],item['variant_id'],json.dumps(item['data'],ensure_ascii=False),'parsed',None,None,None,None))
  return self.details(request_id)
 def list(self):
  with self.studio.connect() as c:
   rows=[dict(row) for row in c.execute('SELECT id,title,status,model,created,error FROM batches ORDER BY created DESC LIMIT 100')]
   for row in rows:row['counts']=dict(c.execute('SELECT status,COUNT(*) FROM batch_entries WHERE batch_id=? GROUP BY status',(row['id'],)).fetchall())
  return {'batches':rows}
 def details(self,batch_id):
  with self.studio.connect() as c:
   batch=self._batch(batch_id,c);entries=[dict(row) for row in c.execute('SELECT * FROM batch_entries WHERE batch_id=? ORDER BY idx',(batch_id,))]
  batch.pop('fingerprint',None)
  for entry in entries:
   entry['data']=json.loads(entry['data']);entry['audio']=json.loads(entry['audio'] or '[]');entry['result']=json.loads(entry['result'] or 'null')
   entry['motions']=[]
   if entry['publication_id']:
    manifest=self._manifest(entry['publication_id'])
    entry['motion_stale']=entry['status']=='prepared' and not self._current(manifest)
    if manifest:
     entry['motions']=[{'index':line['index'],'duration_ms':line['audio_duration_ms'],'source_action':line['action_diagnostics']['source_action'],'continuous':line['action_diagnostics']['continuous'],'url':f"batch-media/{entry['id']}/{line['index']}.mp3"} for line in manifest['scripts'][0]['lines']]
  batch['entries']=entries;batch['counts']=dict(__import__('collections').Counter(e['status'] for e in entries))
  batch['audio_total']=4*len(entries);batch['audio_ready']=sum(len(e['audio']) for e in entries);return batch
 @staticmethod
 def _current(manifest):
  return bool(manifest and manifest['scripts'][0]['lines']) and all(
   l.get('action_diagnostics',{}).get('motion_revision')==motion_revision()
   for l in manifest['scripts'][0]['lines'])
 def _manifest(self,job_id):
  if not job_id:return None
  if not re.fullmatch(r'[a-f0-9-]{36}',job_id):raise Problem('素材标识无效')
  paths=list((self.studio.data_dir/'publication-jobs'/job_id/'pack').glob('v*/manifest.json'))
  return json.loads(paths[0].read_text()) if len(paths)==1 else None
 def media(self,entry_id,index):
  with self.studio.connect() as c:entry=c.execute('SELECT publication_id FROM batch_entries WHERE id=?',(entry_id,)).fetchone()
  if not entry or type(index)!=int or not 1<=index<=4:raise Problem('音频不存在',404)
  manifest=self._manifest(entry['publication_id'])
  if not manifest:raise Problem('素材尚未生成',404)
  from .release_library import peer_api
  _,resolve,_=peer_api();root=self.studio.data_dir/'publication-jobs'/entry['publication_id']/'pack';line=manifest['scripts'][0]['lines'][index-1]
  try:_,path=resolve(root,f"v{manifest['version']}/"+line['file']);return path
  except (OSError,ValueError,KeyError):raise Problem('音频校验失败',404) from None
 def generate(self,batch_id,model,rate=1.,cache_only=False):
  if not self.worker.acquire(blocking=False):raise Problem('已有批次任务正在处理',409)
  started=False
  try:
   with self.studio.connect() as c:
    c.execute('BEGIN IMMEDIATE');batch=self._batch(batch_id,c)
    if batch['status'] in BUSY:raise Problem('批次正在处理中',409)
    profile=next((m for m in self.studio.tts_models if m['id']==model),None)
    rows=list(c.execute('SELECT * FROM batch_entries WHERE batch_id=?',(batch_id,)))
    roles={self.studio.sources[e['source']]['role_id'] for e in rows}|{e['partner'] for e in rows if e['partner']!='solo'}
    if not profile or not roles.issubset(profile['voices']):raise Problem('所选模型未绑定全部角色音色')
    if type(rate) not in (int,float) or rate not in (.8,1.,1.2) or type(cache_only)!=bool:raise Problem('生成参数无效')
    if batch['model'] and (batch['model']!=model or batch['rate']!=rate):raise Problem('此批次已选定音频模型和语速，请重新导入以更换',409)
    stale=[e['id'] for e in rows if e['status']=='prepared' and not self._current(self._manifest(e['publication_id']))]
    for entry_id in stale:
     c.execute("UPDATE batch_entries SET status='audio_ready' WHERE id=?",(entry_id,))
    if not stale and not any(e['status'] not in ('prepared','published') for e in rows):raise Problem('素材已生成，可直接发布',409)
    c.execute("UPDATE batches SET status='generating',model=?,rate=?,error=NULL WHERE id=?",(model,float(rate),batch_id))
   threading.Thread(target=audited_target(self._generate,lambda:self.details(batch_id)),args=(batch_id,model,float(rate),cache_only),daemon=True).start();started=True
   return self.details(batch_id)
  except Exception:
   if not started:self.worker.release()
   raise
 def _update(self,entry_id,**values):
  if not values:return
  allowed={'status','publication_id','audio','result','error'}
  if set(values)-allowed:raise ValueError('Invalid batch field')
  with self.studio.connect() as c:c.execute('UPDATE batch_entries SET '+','.join(k+'=?' for k in values)+' WHERE id=?',(*values.values(),entry_id))
 def _generate(self,batch_id,model,rate,cache_only):
  try:
   with self.studio.connect() as c:rows=[dict(r) for r in c.execute('SELECT * FROM batch_entries WHERE batch_id=? ORDER BY idx',(batch_id,))]
   # Finish audio before starting motion generation; a failed group does not
   # invalidate other groups and successful clips are reused on an explicit retry.
   with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
    for row in rows:
     if row['status'] in ('prepared','published','audio_ready'):continue
     self._update(row['id'],status='audio_generating',error=None)
     view=frozen(self.studio,row['source'],row['partner'],json.loads(row['data']));ready=[]
     try:
      def synth(index):
       if cache_only:
        fp,_=view.speech_input(row['source'],row['partner'],index,model,rate,1)
        if not view.speech_ready(fp):raise Problem('缓存不完整，已停止；未调用音频模型')
       return view.synthesize(row['source'],row['partner'],index,model,rate,1,str(uuid.uuid4()))
      for indices in ((1,2),(3,4)):
       futures=[pool.submit(synth,i) for i in indices];errors=[]
       for index,future in zip(indices,futures):
        try:
         audio=future.result()
         if audio['duration_ms']>30000:raise Problem('单句音频超过 30 秒，请调整台词后重新导入')
         ready.append({'index':index,**{k:audio.get(k) for k in ('speaker_id','fingerprint','duration_ms','url','cached')}})
        except Exception as exc:errors.append(str(exc))
       self._update(row['id'],audio=json.dumps(ready,ensure_ascii=False))
       if errors:raise Problem('；'.join(errors))
      self._update(row['id'],status='audio_ready')
     except Exception as exc:self._update(row['id'],status='failed',error=str(exc)[:400])
   with self.studio.connect() as c:rows=[dict(r) for r in c.execute("SELECT * FROM batch_entries WHERE batch_id=? AND status='audio_ready' ORDER BY idx",(batch_id,))]
   for row in rows:
    self._update(row['id'],status='preparing')
    try:
     view=frozen(self.studio,row['source'],row['partner'],json.loads(row['data']))
     job,_=self.publisher.prepare_batch(view,row['id'],row['source'],row['partner'],model,rate)
     self._update(row['id'],status='prepared',publication_id=job,error=None)
    except Exception as exc:self._update(row['id'],status='failed',error=str(exc)[:400])
   self._finish(batch_id)
  except Exception as exc:
   with self.studio.connect() as c:c.execute("UPDATE batches SET status='partial',error=? WHERE id=?",(str(exc)[:400],batch_id))
  finally:self.worker.release()
 def publish(self,batch_id):
  if not self.worker.acquire(blocking=False):raise Problem('已有批次任务正在处理',409)
  started=False
  try:
   with self.studio.connect() as c:
    c.execute('BEGIN IMMEDIATE');batch=self._batch(batch_id,c)
    if batch['status'] in BUSY:raise Problem('批次正在处理中',409)
    if not c.execute("SELECT 1 FROM batch_entries WHERE batch_id=? AND status='prepared'",(batch_id,)).fetchone():raise Problem('请先生成音频和动作',409)
    c.execute("UPDATE batches SET status='publishing',error=NULL WHERE id=?",(batch_id,))
   threading.Thread(target=audited_target(self._publish,lambda:self.details(batch_id)),args=(batch_id,),daemon=True).start();started=True;return self.details(batch_id)
  except Exception:
   if not started:self.worker.release()
   raise
 def _publish(self,batch_id):
  try:
   with self.studio.connect() as c:rows=[dict(r) for r in c.execute("SELECT * FROM batch_entries WHERE batch_id=? AND status='prepared' ORDER BY idx",(batch_id,))]
   for row in rows:
    self._update(row['id'],status='publishing',error=None)
    try:
     result=self.publisher.commit_batch(row['id'],row['publication_id']);self._update(row['id'],status='published',result=json.dumps(result,ensure_ascii=False),error=None)
    except Exception as exc:self._update(row['id'],status='prepared',error=str(exc)[:400])
   self._finish(batch_id)
  except Exception as exc:
   with self.studio.connect() as c:c.execute("UPDATE batches SET status='partial',error=? WHERE id=?",(str(exc)[:400],batch_id))
  finally:self.worker.release()
 def _finish(self,batch_id):
  with self.studio.connect() as c:
   rows=list(c.execute('SELECT status,error FROM batch_entries WHERE batch_id=?',(batch_id,)))
   status='published' if all(r['status']=='published' for r in rows) else 'ready' if all(r['status'] in ('prepared','published') and not r['error'] for r in rows) else 'partial'
   c.execute('UPDATE batches SET status=? WHERE id=?',(status,batch_id))
