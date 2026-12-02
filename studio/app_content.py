"""Account-owned private creations. Never publish into the shared recommendation pool."""
import hashlib,hmac,json,os,re,secrets,sys,threading,time,uuid
from datetime import datetime,timezone
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.error import URLError
from .core import Studio,Problem,ROOT
from .custom import Custom
from .publication import Publisher
from .user_creation import UserCreation

MODEL='qwen3.8-max';TTS='qwen-audio-3.1-tts-flash'
def timestamp(value):return datetime.fromtimestamp(value,timezone.utc).isoformat().replace('+00:00','Z')
def digest(value):return hashlib.sha256(value.encode()).hexdigest()
def fail(code,message,status=400):raise Problem(message,status,code=code)
def serial(value):
 if not isinstance(value,str):fail('INVALID_ARGUMENT','缺少设备 SN')
 value=re.sub(r'^(?:sn:|SN:)','',value.strip())
 if not re.fullmatch(r'[A-Za-z0-9_-]{4,60}',value):fail('INVALID_ARGUMENT','无效设备 SN')
 return value
class Accounts:
 def request(self,path,headers,data=None):
  h={k:headers.get(k,'') for k in ('apptoken','refreshtoken')}
  if not all(h.values()):fail('UNAUTHENTICATED','请先登录 App',401)
  if any(len(v)>8192 for v in h.values()):fail('UNAUTHENTICATED','无效账号凭据',401)
  if data is not None:h['Content-Type']='application/json'
  try:
   with urlopen(Request('https://mini.robosenhub.cn'+path,data=json.dumps(data).encode() if data is not None else None,headers=h),timeout=12) as r:body=json.load(r)
  except (OSError,ValueError,URLError):fail('ACCOUNT_UNAVAILABLE','账号服务暂不可用',503)
  if body.get('code')!=2000:fail('UNAUTHENTICATED','账号登录或设备归属校验失败',401)
  return body.get('data')
 def verify(self,headers):
  profile=self.request('/account/user/profile',headers)
  if not isinstance(profile,dict) or not profile.get('user_id'):fail('UNAUTHENTICATED','登录已失效',401)
  return str(profile['user_id'])
 def owns(self,headers,sns):
  data=self.request('/mini/binding/find/',headers,{})
  devices=data.get('data',[]) if isinstance(data,dict) else data
  if not isinstance(devices,list):fail('DEVICE_NOT_OWNED','无法确认设备归属',403)
  available={str(d.get('sn','')).strip() for d in devices if isinstance(d,dict)}
  if not set(sns)<=available:fail('DEVICE_NOT_OWNED','当前账号未绑定全部目标设备',403)

class PrivatePublisher(Publisher):
 def rpc(self,payload):
  if payload=={'operation':'status','reserve':True}:
   return {'peer_root':str(Path(os.getenv('STUDIO_DEVICE_SERVICE_ROOT',ROOT.parent/'aliyun_realtime_mock'))/'assets/peer-greetings'),'next_version':60000}
  fail('CONTENT_NOT_AUTHORIZED','私有作品禁止发布到公共推荐池',403)

from .app_creation_library import CreationLibrary

class AppContent(CreationLibrary):
 def __init__(self,studio,accounts=None):
  self.studio=studio;self.accounts=accounts or Accounts();self.lock=threading.RLock();self.worker_lock=threading.Lock()
  # Private work database/cache/pack files are never visible through web custom endpoints.
  self.private=Studio(studio.data_dir/'app-private',provider=studio.provider,tts_provider=studio.tts_provider)
  self.custom=Custom(self.private,PrivatePublisher(self.private));self.writer=UserCreation(self.private,self.custom)
  from .role_tracks import RoleTracks
  self.role_tracks=RoleTracks(studio.data_dir/"role-tracks")
  from .audiobooks import Audiobooks
  self.audiobooks=Audiobooks(studio)
  with self.private.connect() as c:
   c.executescript('''CREATE TABLE IF NOT EXISTS app_contents(id TEXT PRIMARY KEY,owner TEXT,body TEXT,status TEXT,work_id TEXT,error TEXT,created REAL);
   CREATE TABLE IF NOT EXISTS app_activations(id TEXT PRIMARY KEY,owner TEXT,content_id TEXT,data TEXT,state TEXT,created REAL);
   CREATE TABLE IF NOT EXISTS app_idempotency(owner TEXT,path TEXT,key TEXT,hash TEXT,response TEXT,PRIMARY KEY(owner,path,key));''')
   c.execute("UPDATE app_contents SET status='failed',error='服务重启，请显式重试' WHERE status NOT IN ('ready','failed','draft')")
   c.execute("UPDATE app_activations SET state='expired' WHERE state NOT IN ('completed','failed','cancelled','expired')")
  self.init_creation_library()
 def member(self,data):
  if not isinstance(data,dict) or set(data)!={'sn','doll_id'}:fail('INVALID_ARGUMENT','设备字段须为 sn、doll_id')
  sn=serial(data['sn']);doll=data['doll_id']
  if doll not in {r['doll_id'] for r in self.studio.roles}:fail('INVALID_ARGUMENT','不支持的玩偶')
  return {'sn':sn,'doll_id':doll}
 def participants(self,body):
  first=self.member(body.get('device'));second=self.member(body['partner']) if body.get('partner') is not None else None
  if second and (second['sn']==first['sn'] or second['doll_id']==first['doll_id']):fail('INVALID_ARGUMENT','请选择两台不同 SN、不同角色的玩偶')
  return [first]+([second] if second else [])
 def idem(self,owner,path,key,body,operation):
  if not isinstance(key,str) or not re.fullmatch(r'[A-Za-z0-9_-]{8,80}',key):fail('INVALID_ARGUMENT','缺少有效 Idempotency-Key')
  fingerprint=digest(json.dumps(body,sort_keys=True,ensure_ascii=False))
  with self.lock:
   with self.private.connect() as c:r=c.execute('SELECT * FROM app_idempotency WHERE owner=? AND path=? AND key=?',(owner,path,key)).fetchone()
   if r:
    if r['hash']!=fingerprint:fail('IDEMPOTENCY_CONFLICT','幂等键已用于不同请求',409)
    return json.loads(r['response'])
   result=operation()
   with self.private.connect() as c:c.execute('INSERT INTO app_idempotency VALUES(?,?,?,?,?)',(owner,path,key,fingerprint,json.dumps(result)))
   return result
 def row(self,id,owner=None):
  with self.private.connect() as c:r=c.execute('SELECT * FROM app_contents WHERE id=?',(id,)).fetchone()
  if not r or (owner is not None and r['owner']!=owner):fail('CONTENT_NOT_FOUND','内容不存在',404)
  out=dict(r);out['body']=json.loads(r['body']);return out
 def update(self,id,status,error=None,work_id=None):
  with self.private.connect() as c:c.execute('UPDATE app_contents SET status=?,error=?,work_id=COALESCE(?,work_id) WHERE id=?',(status,error,work_id,id))
 def delete(self,owner,headers,id):
  with self.lock:
   row=self.row(id,owner)
   if row['status'] not in ('draft','ready','failed'):fail('CONTENT_BUSY','作品正在制作中，请完成后再删除',409)
   with self.private.connect() as c:
    c.execute('DELETE FROM creation_playlist WHERE owner=? AND content_id=?',(owner,id))
    c.execute('DELETE FROM app_contents WHERE id=? AND owner=?',(id,owner))
  return {'ok':True,'content_id':id}
 def create(self,owner,headers,body,key):
  if set(body)-{'device','partner','creation_request'}:fail('FIXED_MODEL_OVERRIDE','首版仅接受设备、伙伴和创作需求')
  members=self.participants(body);request=body.get('creation_request')
  if not isinstance(request,str) or not 1<=len(request.strip())<=2000:fail('INVALID_ARGUMENT','创作需求须为 1～2000 字符')
  self.accounts.owns(headers,[m['sn'] for m in members])
  def operation():
   id='uc_'+digest(owner+'\0create\0'+key)[:32];clean={'device':members[0],'partner':members[1] if len(members)>1 else None,'creation_request':request.strip()}
   with self.private.connect() as c:
    existing=c.execute('SELECT body,status FROM app_contents WHERE id=?',(id,)).fetchone()
    if existing:
     if json.loads(existing['body'])!=clean:fail('IDEMPOTENCY_CONFLICT','幂等键已用于不同请求',409)
     return {'content_id':id,'status':existing['status'],'status_url':'/toy-studio/api/v1/user-creations/'+id}
    if c.execute("SELECT COUNT(*) FROM app_contents WHERE status NOT IN ('ready','failed','draft')").fetchone()[0]>=2:fail('GENERATION_LIMIT','已有生成任务，请稍后重试',429)
    c.execute('INSERT INTO app_contents VALUES(?,?,?,?,?,?,?)',(id,owner,json.dumps(clean,ensure_ascii=False),'queued',None,None,time.time()))
   threading.Thread(target=self.generate,args=(id,),daemon=True).start()
   return {'content_id':id,'status':'queued','status_url':'/toy-studio/api/v1/user-creations/'+id}
  return self.idem(owner,'create',key,body,operation)
 def generate(self,id):
  if self.row(id)['body'].get('creation_kind')=='music_dance':return self.generate_music(id)
  # Serialize reuse of the existing material builder; no broker publish operation.
  with self.worker_lock:
   try:
    row=self.row(id);body=row['body'];main=body['device']['doll_id'][5:].lower();partner=body['partner']['doll_id'][5:].lower() if body['partner'] else None
    self.update(id,'writing')
    data={'main_role':main,'partner':partner,'performance_mode':'pair' if partner else 'solo','instructions':body['creation_request'],'lines':[{'speaker_id':main,'text':'','emotion':'neutral'}]}
    if row['work_id']:w=self.custom.get(row['work_id'])
    else:w=self.writer.save(None,0,data);self.update(id,'writing',work_id=w['id'])
    if not any(l['text'] for l in w['data']['lines']):
     w=self.writer.generate(w['id'],w['revision'],MODEL,fixed_model=True,stage_callback=lambda:self.update(id,'reviewing'))
    self.update(id,'draft')
   except Exception as exc:self.update(id,'failed',str(exc)[:300])
 def edit(self,owner,headers,id,body):
  from .creation_audio import validate_music
  if not {'revision','lines','background_music'}<=set(body) or set(body)-{'revision','lines','background_music','title'}:fail('INVALID_ARGUMENT','保存需要文案和背景音乐')
  if 'title' in body and (not isinstance(body['title'],str) or not 1<=len(body['title'].strip())<=60):fail('INVALID_ARGUMENT','作品名称请控制在 60 字以内')
  with self.lock:
   row=self.row(id,owner)
   if row['body'].get('creation_kind')=='music_dance':fail('CONTENT_NOT_READY','音乐舞蹈无需编辑祝福文案',409)
   if row['status'] not in ('draft','failed') or not row['work_id']:fail('CONTENT_NOT_READY','当前状态不能编辑文案',409)
   self.accounts.owns(headers,[m['sn'] for m in self.participants(row['body'])])
   work=self.custom.get(row['work_id'])
   # Client edits text/emotion/timing, never device identity or private assets.
   if type(body['revision'])!=int or body['revision']!=work['revision']:fail('REVISION_CONFLICT','文案已变化，请重新打开',409)
   rows=body['lines']
   allowed={'speaker_id','text','emotion','sync_group','start_offset_ms'}
   if not isinstance(rows,list) or not 1<=len(rows)<=16 or any(not isinstance(l,dict) or set(l)-allowed for l in rows):fail('INVALID_ARGUMENT','台词格式无效')
   normalized=[{**l,'audio_source':'tts'} for l in rows]
   for index,line in enumerate(normalized):
    original=work['data']['lines'][index] if index<len(work['data']['lines']) else {}
    if original.get('qwen_tts_text') and all(line.get(k)==original.get(k) for k in ('speaker_id','text','emotion')):line['qwen_tts_text']=original['qwen_tts_text']
   data={**work['data'],'lines':normalized,'background_music':validate_music(body['background_music'])}
   if 'title' in body:data['title']=body['title'].strip()
   self.custom.save(work['id'],body['revision'],data);self.update(id,'draft')
   return self.detail(id,owner)
 def confirm(self,owner,headers,id,body,key):
  from .creation_audio import budget
  if set(body)!={'revision'}:fail('INVALID_ARGUMENT','确认需要文案 revision')
  def operation():
   row=self.row(id,owner)
   if row['body'].get('creation_kind')=='music_dance':fail('CONTENT_NOT_READY','音乐舞蹈无需确认祝福文案',409)
   if row['status']!='draft' or not row['work_id']:fail('CONTENT_NOT_READY','请先生成并保存文案，再确认生成音频',409)
   self.accounts.owns(headers,[m['sn'] for m in self.participants(row['body'])])
   work=self.custom.get(row['work_id'])
   if type(body['revision'])!=int or work['revision']!=body['revision']:fail('REVISION_CONFLICT','文案已变化，请重新打开确认',409)
   budget(work['data'],enforce=True)
   from .custom import validate
   validate(self.private,work['data'],True)
   with self.private.connect() as c:
    if c.execute("SELECT COUNT(*) FROM app_contents WHERE status NOT IN ('ready','failed','draft')").fetchone()[0]>=2:fail('GENERATION_LIMIT','已有生成任务，请稍后确认',429)
   self.update(id,'queued_synthesis')
   threading.Thread(target=self.synthesize,args=(id,),daemon=True).start()
   return {'content_id':id,'status':'queued_synthesis'}
  return self.idem(owner,'confirm/'+id,key,body,operation)
 def synthesize(self,id):
  with self.worker_lock:
   try:
    row=self.row(id)
    if row['status']!='queued_synthesis':return
    w=self.custom.get(row['work_id']);self.update(id,'synthesizing')
    self.custom.start(w['id'],w['revision'],TTS,1.)
    deadline=time.time()+900
    while time.time()<deadline:
     w=self.custom.get(w['id'])
     if w['status']=='ready':break
     if w['status']=='failed':raise Problem(w['error'] or '素材处理失败')
     time.sleep(.25)
    else:raise Problem('素材生成超时')
    if not w['job_id']:raise Problem('素材包不存在')
    from .creation_audio import render_pack,choose_music
    self.update(id,'mixing')
    folder=self.private.data_dir/'publication-jobs'/w['job_id']
    if not (folder/'pack/mix.json').is_file():render_pack(folder/'pack',folder/'mixed-pack',w['data'].get('background_music') or choose_music(row['body']['creation_request']))
    if row['body']['partner']:self.prepare_tracks(self.row(id))
    self.update(id,'ready')
   except Exception as exc:self.update(id,'failed',str(exc)[:300])
 def pack(self,work):
  folder=self.private.data_dir/'publication-jobs'/work['job_id']
  return folder/('mixed-pack' if (folder/'mixed-pack/mix.json').is_file() else 'pack')
 def detail(self,id,owner):
  row=self.row(id,owner)
  if row['body'].get('creation_kind')=='music_dance':return self.music_detail(row)
  body=row['body'];w=self.custom.get(row['work_id']) if row['work_id'] else None
  mode=w['data'].get('timing_mode','serial') if w else 'serial';duration=0
  if w:
   groups={}
   for line,motion in zip(w['data']['lines'],w.get('motions',[])):
    if mode=='sync_groups_v1':
     group=line['sync_group'];groups[group]=max(groups.get(group,0),line['start_offset_ms']+motion['duration_ms'])
    else:duration+=motion['duration_ms']
   duration+=sum(groups.values())
  from .creation_audio import budget,music_catalog
  mix_info={}
  if w and w['job_id']:
   path=self.pack(w)/'mix.json'
   if path.is_file():mix_info=json.loads(path.read_text());duration=mix_info['duration_ms']
  return {'creation_kind':'blessing','content_type':'blessing','revision':w['revision'] if w else 0,'audio_budget':budget(w['data']) if w else None,'background_music':w['data'].get('background_music','温暖') if w else '温暖','background_music_choices':music_catalog(),'mix':mix_info,'content_id':id,**body,'status':row['status'],'error':row['error'],'title':w['data'].get('title','') if w else '',
   'timing_mode':mode,'lines':[{'index':i,**{k:l[k] for k in ('speaker_id','text','emotion','sync_group','start_offset_ms') if k in l}} for i,l in enumerate(w['data']['lines'],1)] if w else [],'can_activate':row['status']=='ready','created_at':timestamp(row['created']),'duration_ms':duration}
 def listing(self,owner,sn='',cursor='',limit=20,doll_id='',creation_kind=''):
  try:limit=max(1,min(50,int(limit)))
  except (ValueError,TypeError):fail('INVALID_ARGUMENT','无效分页数量')
  sn=serial(sn) if sn else ''
  with self.private.connect() as c:rows=c.execute('SELECT id,body FROM app_contents WHERE owner=? ORDER BY created DESC,id DESC',(owner,)).fetchall()
  if creation_kind and creation_kind not in ('blessing','music_dance'):fail('INVALID_ARGUMENT','无效创作分类')
  ids=[]
  for r in rows:
   body=json.loads(r['body'])
   if creation_kind and body.get('creation_kind','blessing')!=creation_kind:continue
   if (sn or doll_id) and not any((not sn or m['sn']==sn) and (not doll_id or m['doll_id']==doll_id) for m in self.participants(body)):continue
   ids.append(r['id'])
  books={b['content_id']:b for b in self.audiobooks.app_listing(sn,doll_id)} if sn and not creation_kind else {}
  ids=list(books)+ids
  if cursor:
   if cursor not in ids:fail('INVALID_ARGUMENT','无效分页游标')
   ids=ids[ids.index(cursor)+1:]
  return {'contents':[books[i] if i in books else self.detail(i,owner) for i in ids[:limit]],'next_cursor':ids[limit-1] if len(ids)>limit else None}
 def activate(self,owner,headers,id,body,key):
  if set(body)-{'device','partner'}:fail('INVALID_ARGUMENT','激活仅接受设备和伙伴信息')
  row=self.row(id,owner)
  if row['status']!='ready':fail('CONTENT_NOT_READY','素材尚未完成',409)
  members=self.participants(body)
  if members!=self.participants(row['body']):fail('DOLL_MISMATCH','目标 SN 或玩偶与作品不一致',409)
  self.accounts.owns(headers,[m['sn'] for m in members])
  if len(members)==2:self.prepare_tracks(row)
  return self.activate_members(owner,headers,id,members,key,self.version(id,owner))
 def activate_members(self,owner,headers,id,members,key,version):
  body={'device':members[0],'partner':members[1] if len(members)>1 else None}
  def operation():
   aid='act_'+digest(owner+'\0activate\0'+id+'\0'+key)[:32]
   with self.private.connect() as c:existing=c.execute('SELECT data FROM app_activations WHERE id=?',(aid,)).fetchone()
   if existing:return json.loads(existing['data'])['response']
   nonce=secrets.randbelow(0x7ffffffe)+1
   participants=[{**m,'credential':secrets.token_hex(32),'ticket':secrets.token_hex(32),'state':'pending_device','sequence':0} for m in members]
   payload={'playback_id':aid,'nonce':nonce,'participants':participants,'events':[],'ttl_seconds':max(900,(self.audiobooks.row(id)['data']['chapter']['durationMs']+999)//1000+300) if id.startswith('ab_') else 900}
   stages=[]
   for m in participants:
    stages.append({'sn':m['sn'],'command':'user_content_stage','arguments':{'sn':m['sn'],'activation_id':aid,'content_id':id,'nonce':nonce,'version':version,'doll_id':m['doll_id'],'peer_sn':members[1]['sn'] if len(members)>1 and m==participants[0] else members[0]['sn'] if len(members)>1 else '',
     'credential':m['credential'],'ticket':m['ticket'],'main_doll_id':members[0]['doll_id'],'peer_doll_id':members[1]['doll_id'] if len(members)>1 else '',**({'content_type':'audiobook','timing_mode':'audiobook_timeline_v1','required_capabilities':['audiobook_timeline_v1']} if id.startswith('ab_') else {})}})
   response={'activation_id':aid,'content_id':id,'playback_id':aid,'status':'pending_device','expires_at':timestamp(time.time()+60),'staging_commands':stages,'device_command':{'sn':members[0]['sn'],'command':'user_content_play','arguments':{'activation_id':aid,'content_id':id}}}
   payload['response']=response
   with self.private.connect() as c:
    c.execute("UPDATE app_activations SET state='expired' WHERE (state='pending_device' AND created<?) OR (state NOT IN ('pending_device','completed','failed','cancelled','expired') AND created+COALESCE(json_extract(data,'$.ttl_seconds'),900)<?)",(time.time()-60,time.time()))
    for a in c.execute("SELECT data FROM app_activations WHERE state NOT IN ('completed','failed','cancelled','expired')"):
     if set(m['sn'] for m in members)&{p['sn'] for p in json.loads(a['data'])['participants']}:fail('DEVICE_BUSY','设备有待完成的播放会话',409)
    c.execute('INSERT INTO app_activations VALUES(?,?,?,?,?,?)',(aid,owner,id,json.dumps(payload),'pending_device',time.time()))
   return response
  return self.idem(owner,'activate/'+id,key,body,operation)
 def activation(self,id,owner=None):
  with self.private.connect() as c:r=c.execute('SELECT * FROM app_activations WHERE id=?',(id,)).fetchone()
  if not r or (owner is not None and r['owner']!=owner):fail('CONTENT_NOT_AUTHORIZED','播放会话不存在',403)
  a=dict(r);a['data']=json.loads(a['data'])
  if a['state'] not in ('completed','failed','cancelled','expired') and time.time()-a['created']>(60 if a['state']=='pending_device' else a['data'].get('ttl_seconds',900)):
   with self.private.connect() as c:c.execute("UPDATE app_activations SET state='expired' WHERE id=?",(id,))
   a['state']='expired'
  return a
 def state(self,id,owner):
  a=self.activation(id,owner)
  return {'activation_id':id,'content_id':a['content_id'],'status':a['state'],'participants':[{k:p[k] for k in ('sn','doll_id','state')} for p in a['data']['participants']]}
 def cancel(self,id,owner):
  with self.lock:
   a=self.activation(id,owner)
   if a['state'] not in ('completed','failed','cancelled','expired'):
    with self.private.connect() as c:c.execute("UPDATE app_activations SET state='cancelled' WHERE id=?",(id,))
  return self.state(id,owner)
 def authorize_device(self,id,headers):
  a=self.activation(id)
  if a['state'] in ('cancelled','failed','expired'):fail('PLAYBACK_EXPIRED','播放授权不可用',410)
  credential=headers.get('Authorization','').removeprefix('Bearer ');ticket=headers.get('X-Playback-Ticket','')
  member=next((p for p in a['data']['participants'] if hmac.compare_digest(p['credential'],credential) and hmac.compare_digest(p['ticket'],ticket)),None)
  if member and headers.get('X-Device-SN')!=member['sn']:member=None
  if not member:fail('CONTENT_NOT_AUTHORIZED','设备播放凭据无效',403)
  return a,member
 def event(self,id,headers,body):
  with self.lock:
   a,m=self.authorize_device(id,headers)
   if body.get('sn')!=m['sn']:fail('CONTENT_NOT_AUTHORIZED','设备身份不符',403)
   state=body.get('state');seq=body.get('sequence')
   if state not in ('fetching','preparing','playing','completed','failed','cancelled') or type(seq)!=int:fail('INVALID_ARGUMENT','无效播放事件')
   if a['state']=='completed' or seq<=m['sequence']:return {'ok':True}
   if m['state'] in ('completed','failed','cancelled'):return {'ok':True}
   order={'pending_device':0,'fetching':1,'preparing':2,'playing':3,'completed':4,'failed':4,'cancelled':4}
   if order[state]<order[m['state']]:return {'ok':True}
   m['sequence']=seq;m['state']=state
   states=[p['state'] for p in a['data']['participants']]
   overall='failed' if 'failed' in states else 'cancelled' if 'cancelled' in states else 'completed' if all(s=='completed' for s in states) else 'playing' if any(s in ('playing','completed') for s in states) else 'preparing'
   with self.private.connect() as c:c.execute('UPDATE app_activations SET data=?,state=? WHERE id=?',(json.dumps(a['data']),overall,id))
   return {'ok':True}
 def prepare_tracks(self,row):
  w=self.custom.get(row['work_id']);packs=list(self.pack(w).glob('v*/manifest.json'))
  if len(packs)!=1:fail('CONTENT_NOT_READY','私有素材不存在',409)
  manifest=json.loads(packs[0].read_text())
  if manifest['scripts'][0].get('timing_mode')=='sync_groups_v1':self.role_tracks.ensure(packs[0].parent.parent,int(packs[0].parent.name[1:]))
 def public_track(self,relative):
  m=re.fullmatch(r'v([1-9][0-9]{0,4})/wb_greeting_([0-9]{2})\.MINI-(WOODY|BUZZ|JESSIE|REX|ALIEN|LOTSO)\.(json|mp3)',relative)
  if not m:fail('INVALID_ARGUMENT','无效角色音轨地址',404)
  peer=Path(os.getenv('STUDIO_DEVICE_SERVICE_ROOT',ROOT.parent/'aliyun_realtime_mock'))
  try:return self.role_tracks.asset(peer/'assets/peer-greetings',int(m[1]),int(m[2]),m[3].lower(),m[4]=='mp3')
  except (FileNotFoundError,ValueError,StopIteration):fail('CONTENT_NOT_READY','角色音轨不可用',404)
 def asset(self,id,headers,relative):
  with self.lock:
   a,m=self.authorize_device(id,headers)
   if a['state']=='completed':fail('PLAYBACK_EXPIRED','本次播放已完成',410)
   if a['content_id'].startswith('ab_'):
    raw,kind=self.audiobooks.device_asset(a['content_id'],relative)
    if relative=='manifest':raw=json.dumps({**json.loads(raw),'private_content_id':a['content_id'],'playback_id':id}).encode()
    if a['state']=='pending_device':
     with self.private.connect() as c:c.execute("UPDATE app_activations SET state='fetching' WHERE id=?",(id,))
    return raw,kind
   row=self.row(a['content_id']);w=self.custom.get(row['work_id']);packs=list(self.pack(w).glob('v*/manifest.json'))
   if len(packs)!=1:fail('CONTENT_NOT_READY','私有素材不存在',409)
   root=packs[0].parent.parent
   version=int(packs[0].parent.name[1:]);role=m['doll_id'][5:].lower()
   if relative in ('role-track.json','role-track.mp3'):
    try:return self.role_tracks.asset(root,version,1,role,relative.endswith('.mp3'))
    except (FileNotFoundError,ValueError,StopIteration):fail('CONTENT_NOT_READY','角色音轨不可用',409)
   # Only the current participant's generated full view and assets may be read.
   expected=f'v{version}/full/wb_greeting_01.{m["doll_id"]}.json'
   sync=relative=='manifest' or relative.startswith('sync-v1/')
   if relative.startswith('sync-v1/'):
    relative=relative[len('sync-v1/'):]
    if relative!=expected:fail('CONTENT_NOT_AUTHORIZED','同步清单不属于当前设备角色',403)
   if relative=='manifest':relative=expected
   if relative!=expected and not re.fullmatch(rf'v{version}/full/wb_greeting_01/(?:0[1-9]|1[0-6])_{role}\.(?:mp3|bin)',relative):fail('CONTENT_NOT_AUTHORIZED','素材不属于当前设备角色',403)
   peer=Path(os.getenv('STUDIO_DEVICE_SERVICE_ROOT',ROOT.parent/'aliyun_realtime_mock'));sys.path.insert(0,str(peer)) if str(peer) not in sys.path else None
   from realtime_mock.peer_greetings import resolve
   data,path=resolve(root,('sync-v1/' if sync else '')+relative)
   if a['state']=='pending_device':
    with self.private.connect() as c:c.execute("UPDATE app_activations SET state='fetching' WHERE id=?",(id,))
   if path:return path.read_bytes(),('audio/mpeg' if path.suffix=='.mp3' else 'application/octet-stream')
   return json.dumps({**data,'private_content_id':a['content_id'],'playback_id':id,'version':version}).encode(),'application/json'
 def version(self,id,owner):
  row=self.row(id,owner);w=self.custom.get(row['work_id']);packs=list(self.pack(w).glob('v*/manifest.json'))
  if len(packs)!=1:fail('CONTENT_NOT_READY','素材包尚未完成',409)
  return int(packs[0].parent.name[1:])
