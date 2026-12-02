"""Account-private music creations, fresh media grants and saved creation references."""
import hashlib,json,logging,os,re,secrets,shutil,sqlite3,threading,time
from pathlib import Path
from .core import ROOT,Problem

def fail(message,status=400):raise Problem(message,status,code='CREATION_UNAVAILABLE')

class CreationLibrary:
 def init_creation_library(self):
  with self.private.connect() as c:c.executescript('''
   CREATE TABLE IF NOT EXISTS creation_playlist(owner TEXT,sn TEXT,doll_id TEXT,content_id TEXT,created REAL,PRIMARY KEY(owner,sn,doll_id,content_id));
   CREATE TABLE IF NOT EXISTS creation_media_grants(token TEXT PRIMARY KEY,owner TEXT,content_id TEXT,sn TEXT,doll_id TEXT,folder TEXT,expires REAL);
  ''')
 def music_styles(self,doll_id='',mode='single',custom_presets=None):
  from .motion_library import algorithms
  role=doll_id[5:].lower() if doll_id.startswith('MINI-') else ''
  styles=[{'id':'auto','label':'智能推荐','description':'','is_default':True}]
  if mode=='dual':
   styles.append({'id':'legacy','label':'经典律动','description':'','is_default':False})
   return {'styles':styles}
  custom_entry=None
  for item in algorithms():
   if item.get('type')!='music':continue
   if role and role not in item.get('roles',[]):continue
   label=re.sub(r'[（(].*?[）)]','',item['name']).strip() or item['name']
   if item.get('custom_params_editor'):
    from .custom_choreo_motion import joint_labels_for_role
    custom_entry={'id':item['id'],'label':label,'description':'滑动调节幅度、重复、节奏、质感与参与自由度','is_default':False,'is_custom':True,'joint_labels':joint_labels_for_role(role)}
   else:
    styles.append({'id':item['id'],'label':label,'description':'','is_default':False})
  if custom_presets is not None:
   for preset in custom_presets.list().get('presets',[]):
    styles.append({'id':preset['id'],'label':preset['name'],'description':preset.get('description',''),'is_default':False})
  if custom_entry is not None:
   styles.append(custom_entry)
  return {'styles':styles}
 def create_music(self,owner,headers,body,raw,key,custom_presets=None):
  from .motion_library import normalize_style,recommend_music_style
  from .custom_choreo_motion import normalize_custom_params
  members=self.participants(body);self.accounts.owns(headers,[m['sn'] for m in members])
  if set(body)-{'device','partner','title','style','custom_params'} or not isinstance(body.get('title'),str):fail('音乐信息无效')
  title=body['title'].strip()
  if not title or len(title)>100:fail('请为音乐起一个名字，最多 100 字')
  if not raw or len(raw)>64*1024*1024:fail('请选择 64 MB 以内的音乐')
  style_id=body.get('style') or 'auto'
  if not isinstance(style_id,str):fail('编舞风格无效')
  style_id=style_id.strip() or 'auto'
  mode_name='pair' if len(members)>1 else 'solo'
  effective_style=style_id
  custom_params=None
  if style_id.startswith('cp_'):
   if custom_presets is None:fail('自定义风格预设不可用')
   preset=custom_presets.get(style_id)
   effective_style='custom_choreo'
   custom_params=normalize_custom_params(preset['params'])
  elif style_id=='custom_choreo':
   custom_params=normalize_custom_params(body.get('custom_params'))
  if effective_style not in ('auto','legacy'):
   for member in members:
    st={'type':'music','intensity':'intense','algorithm':effective_style}
    if custom_params is not None:st['custom_params']=custom_params
    normalize_style(st,member['doll_id'][5:].lower(),mode_name)
  identity={'device':members[0],'partner':members[1] if len(members)>1 else None,'title':title,'audio_sha256':hashlib.sha256(raw).hexdigest()}
  if style_id!='legacy':identity['style']=style_id
  if custom_params is not None:identity['custom_params']=custom_params
  def operation():
   with self.private.connect() as c:
    if c.execute("SELECT COUNT(*) FROM app_contents WHERE status NOT IN ('draft','ready','failed')").fetchone()[0]>=2:fail('正在制作其他作品，请稍后再试',429)
   upload=self.custom.upload(raw)
   if upload['duration_ms']>300000:fail('音乐最长支持 5 分钟，请先裁剪后再上传')
   resolved_style=effective_style
   if effective_style=='auto':
    resolved_style=recommend_music_style(self.custom.upload_dir/(upload['fingerprint']+'.mp3'),upload['duration_ms'],members[0]['doll_id'][5:].lower(),mode_name)
   motion_style={'type':'music','intensity':'intense' if resolved_style!='legacy' else 'natural'}
   if resolved_style!='legacy':motion_style['algorithm']=resolved_style
   if resolved_style=='custom_choreo' and custom_params is not None:motion_style['custom_params']=custom_params
   works=[]
   for member in members:
    role=member['doll_id'][5:].lower()
    data={'purpose':'content','performance_mode':'solo','main_role':role,'title':title,'instructions':'用户上传音乐，生成匹配的音乐动作','motion_style':dict(motion_style),'lines':[{'speaker_id':role,'text':'','emotion':'neutral','audio_source':'upload','audio_asset_id':upload['fingerprint']}]}
    works.append(self.custom.save(None,0,data)['id'])
   cid='uc_'+hashlib.sha256((owner+'\0music\0'+key).encode()).hexdigest()[:32]
   clean={**identity,'creation_kind':'music_dance','creation_request':title,'dance_work_ids':works,'resolved_style':resolved_style}
   with self.private.connect() as c:c.execute('INSERT INTO app_contents VALUES(?,?,?,?,?,?,?)',(cid,owner,json.dumps(clean,ensure_ascii=False),'queued_dance',works[0],None,time.time()))
   threading.Thread(target=self.generate_music,args=(cid,),daemon=True).start()
   return {'content_id':cid,'status':'queued_dance'}
  return self.idem(owner,'music',key,identity,operation)
 def create_music_from_library(self,owner,headers,body,key,music_library,custom_presets=None):
  if not isinstance(body,dict) or set(body)-{'device','partner','title','style','library_music_id','custom_params'}:fail('音乐信息无效')
  music_id=body.get('library_music_id')
  if not isinstance(music_id,str) or not music_id.strip():fail('请选择音乐库中的音乐')
  track=music_library.get(music_id.strip())
  title=body.get('title')
  if not isinstance(title,str) or not title.strip():title=track['title']
  payload={'device':body.get('device'),'partner':body.get('partner'),'title':title.strip()}
  if body.get('style') is not None:payload['style']=body.get('style')
  if body.get('custom_params') is not None:payload['custom_params']=body.get('custom_params')
  raw=track['path'].read_bytes()
  return self.create_music(owner,headers,payload,raw,key,custom_presets=custom_presets)
 def generate_music(self,id):
  with self.worker_lock:
   try:
    row=self.row(id);self.update(id,'making_dance')
    for wid in row['body']['dance_work_ids']:
     work=self.custom.get(wid)
     if work['status']=='ready':continue
     self.custom.start(wid,work['revision'],'upload',1.)
     deadline=time.time()+1200
     while time.time()<deadline:
      work=self.custom.get(wid)
      if work['status']=='ready':break
      if work['status']=='failed':fail('这首音乐暂时没能编好舞，请再试一次')
      time.sleep(.25)
     else:fail('制作时间较长，请稍后重试')
    self.update(id,'ready')
   except Exception:
    logging.getLogger(__name__).exception('Music creation failed content=%s',id)
    self.update(id,'failed','这次没能完成舞蹈，请再试一次')
 def music_detail(self,row):
  body=row['body'];work=self.custom.get(row['work_id']);duration=0
  if work['job_id']:
   manifest=self.private.data_dir/'publication-jobs'/work['job_id']/'app-free/manifest.json'
   if manifest.is_file():duration=json.loads(manifest.read_text())['duration_ms']
  return {'content_id':row['id'],'creation_kind':'music_dance','content_type':'music_dance','title':body['title'],'creation_request':body['title'],'device':body['device'],'partner':body.get('partner'),'status':row['status'],'error':row['error'],'duration_ms':duration,'can_activate':row['status']=='ready','lines':[],'revision':work['revision']}
 def playlist(self,owner,headers,member):
  member=self.member(member);self.accounts.owns(headers,[member['sn']])
  with self.private.connect() as c:ids=[r[0] for r in c.execute('SELECT content_id FROM creation_playlist WHERE owner=? AND sn=? AND doll_id=? ORDER BY created',(owner,member['sn'],member['doll_id']))]
  result=[]
  for id in ids:
   try:result.append(self.detail(id,owner))
   except Problem:continue
  return {'contents':result}
 def change_playlist(self,owner,headers,body):
  if set(body)-{'device','content_id','action'}:fail('播放列表信息无效')
  member=self.member(body.get('device'));self.accounts.owns(headers,[member['sn']]);id=body.get('content_id');action=body.get('action','add')
  if action not in ('add','remove'):fail('播放列表操作无效')
  row=self.row(id,owner)
  if member not in self.participants(row['body']):fail('这份作品属于其他玩偶，请切换后再添加',409)
  with self.private.connect() as c:
   c.execute('BEGIN IMMEDIATE')
   if action=='remove':c.execute('DELETE FROM creation_playlist WHERE owner=? AND sn=? AND doll_id=? AND content_id=?',(owner,member['sn'],member['doll_id'],id))
   else:
    if row['status']!='ready':fail('作品完成后就可以加入播放列表',409)
    exists=c.execute('SELECT 1 FROM creation_playlist WHERE owner=? AND sn=? AND doll_id=? AND content_id=?',(owner,member['sn'],member['doll_id'],id)).fetchone()
    if not exists and c.execute('SELECT COUNT(*) FROM creation_playlist WHERE owner=? AND sn=? AND doll_id=?',(owner,member['sn'],member['doll_id'])).fetchone()[0]>=100:fail('播放列表已满，请先移除一些内容')
    c.execute('INSERT OR IGNORE INTO creation_playlist VALUES(?,?,?,?,?)',(owner,member['sn'],member['doll_id'],id,time.time()))
  return {'ok':True}
 def creation_material(self,row,member):
  from .content_tracks import motion_track,compose_role_audio,frames,milliseconds
  from .creation_audio import decode,solo_layout
  from .release_library import peer_api
  peer_api()
  from realtime_mock.authored_actions import load,asset,expand
  if row['body'].get('creation_kind')=='music_dance':
   members=self.participants(row['body']);wid=row['body']['dance_work_ids'][members.index(member)];work=self.custom.get(wid)
   folder=self.private.data_dir/'publication-jobs'/work['job_id']/'app-free'
   meta=json.loads((folder/'manifest.json').read_text());return folder,meta
  if row['body'].get('partner'):fail('请让两位伙伴一起播放这份祝福',409)
  work=self.custom.get(row['work_id']);source=self.pack(work);manifest=json.loads(next(source.glob('v*/manifest.json')).read_text());script=manifest['scripts'][0];version=manifest['version'];source=source/f'v{version}'
  key=hashlib.sha256(json.dumps(manifest,sort_keys=True).encode()).hexdigest();target=self.private.data_dir/'creation-media'/key
  if (target/'track.json').is_file():return target,json.loads((target/'track.json').read_text())
  import tempfile
  target.parent.mkdir(parents=True,exist_ok=True)
  with tempfile.TemporaryDirectory(prefix='.media-',dir=target.parent) as temporary:
   stage=Path(temporary);sounds=[];motions=[]
   def verified(record):
    path=(source/record['file']).resolve()
    if not path.is_relative_to(source.resolve()) or not path.is_file():fail('作品文件不存在',409)
    raw=path.read_bytes()
    if len(raw)!=record['bytes'] or hashlib.sha256(raw).hexdigest()!=record['sha256']:fail('作品文件已损坏，请重新制作',409)
    return path
   for line in script['lines']:
    sound=verified(line);sounds.append(sound);expanded,_=expand(verified(line['action']).read_bytes());motions.append(b''.join(expanded))
   starts,slots,total=solo_layout([len(decode(p))//2 for p in sounds],[milliseconds(frames(raw)) for raw in motions]);duration=total//16
   library_root=Path(os.getenv('STUDIO_DEVICE_SERVICE_ROOT',ROOT.parent/'aliyun_realtime_mock'))/'assets/action-library';lib,index=load(library_root);pose=asset(lib,index,index['dolls'][member['doll_id']]['initial_file']).read_bytes()
   cues=[{'startMs':s/16,'limitEndMs':(s+span)/16,'raw':raw} for s,span,raw in zip(starts,slots,motions)]
   raw,diagnostics=motion_track(duration,cues,pose);(stage/'motion.sh').write_bytes(raw)
   if len(sounds)==1:shutil.copyfile(sounds[0],stage/'audio.mp3')
   else:compose_role_audio([{'file':p,'startMs':s/16} for p,s in zip(sounds,starts)],stage/'audio.mp3',duration)
   audio=(stage/'audio.mp3').read_bytes();meta={'duration_ms':duration,'audio':{'bytes':len(audio),'sha256':hashlib.sha256(audio).hexdigest()},'action':diagnostics}
   (stage/'track.json').write_text(json.dumps(meta))
   try:stage.rename(target)
   except FileExistsError:pass
  return target,meta
 def creation_playback(self,owner,headers,id,body):
  row=self.row(id,owner)
  if row['status']!='ready':fail('作品还在制作中，请稍等',409)
  members=self.participants(body)
  if members!=self.participants(row['body']):fail('请接入创作时使用的玩偶后播放',409)
  self.accounts.owns(headers,[m['sn'] for m in members]);resources=[]
  for member in members:
   with self.lock:folder,meta=self.creation_material(row,member)
   token=secrets.token_urlsafe(24);expires=time.time()+max(900,meta['duration_ms']/1000+600)
   with self.private.connect() as c:
    c.execute('DELETE FROM creation_media_grants WHERE expires<?',(time.time(),));c.execute('INSERT INTO creation_media_grants VALUES(?,?,?,?,?,?,?)',(token,owner,id,member['sn'],member['doll_id'],str(folder),expires))
   base=os.getenv('STUDIO_PUBLIC_BASE_URL','http://182.92.117.29/toy-studio').rstrip('/')+'/api/v1/creation-playbacks/'+token
   resources.append({**member,'audio_url':base+'/audio.mp3','action_url':base+'/motion.sh','duration_ms':meta['duration_ms']})
  return {'content_id':id,'title':self.detail(id,owner)['title'],'participants':resources}
 def creation_asset(self,token,name):
  if not re.fullmatch(r'[A-Za-z0-9_-]{32}',token) or name not in ('audio.mp3','motion.sh'):fail('播放内容不存在',404)
  with self.private.connect() as c:row=c.execute('SELECT folder,expires FROM creation_media_grants WHERE token=?',(token,)).fetchone()
  if not row or row['expires']<time.time():fail('播放已结束，请重新点击播放',410)
  folder=Path(row['folder']);path=folder/name;meta_file=folder/('track.json' if (folder/'track.json').is_file() else 'manifest.json');meta=json.loads(meta_file.read_text());record=meta['audio' if name=='audio.mp3' else 'action']
  if hashlib.sha256(path.read_bytes()).hexdigest()!=record['sha256']:fail('作品暂时无法播放，请重新制作',409)
  return path,'audio/mpeg' if name=='audio.mp3' else 'application/octet-stream'
