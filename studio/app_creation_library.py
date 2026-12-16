"""Account-private music creations, fresh media grants and saved creation references."""
import hashlib,json,logging,os,re,secrets,shutil,sqlite3,subprocess,threading,time
from pathlib import Path
from .core import ROOT,Problem

def fail(message,status=400):raise Problem(message,status,code='CREATION_UNAVAILABLE')

def _silent_mp3_matching(audio_path:Path)->bytes:
 """Generate a 16kHz mono silent MP3 with the same sample count as audio_path."""
 pcm=subprocess.run(
  ['ffmpeg','-v','error','-nostdin','-i',str(audio_path),'-vn','-ac','1','-ar','16000','-f','s16le','pipe:1'],
  capture_output=True,check=True,timeout=90,
 ).stdout
 return subprocess.run(
  ['ffmpeg','-v','error','-nostdin','-f','s16le','-ar','16000','-ac','1','-i','pipe:0',
   '-c:a','libmp3lame','-b:a','64k','-write_xing','0','-id3v2_version','0','-f','mp3','pipe:1'],
  input=bytes(len(pcm)),capture_output=True,check=True,timeout=90,
 ).stdout

class CreationLibrary:
 def init_creation_library(self):
  with self.private.connect() as c:c.executescript('''
   CREATE TABLE IF NOT EXISTS creation_playlist(owner TEXT,sn TEXT,doll_id TEXT,content_id TEXT,created REAL,PRIMARY KEY(owner,sn,doll_id,content_id));
   CREATE TABLE IF NOT EXISTS creation_media_grants(token TEXT PRIMARY KEY,owner TEXT,content_id TEXT,sn TEXT,doll_id TEXT,folder TEXT,expires REAL);
   CREATE TABLE IF NOT EXISTS creation_oss_assets(content_id TEXT,sn TEXT,doll_id TEXT,audio_key TEXT,action_key TEXT,audio_oss_url TEXT,action_oss_url TEXT,duration_ms INTEGER,uploaded_at REAL,PRIMARY KEY(content_id,sn,doll_id));
  ''')
 def music_styles(self,doll_id='',mode='single',custom_presets=None):
  from .dolls import role_for_doll_id
  from .motion_library import algorithms
  role=role_for_doll_id(doll_id) if doll_id else ''
  styles=[{'id':'auto','label':'智能推荐','description':'','is_default':True}]
  if mode=='dual':
   from .dual_dance import DUAL_DANCE_STYLES
   for alg_id,alg_name in DUAL_DANCE_STYLES.items():
    styles.append({'id':alg_id,'label':alg_name,'description':'','is_default':False})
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
  from .dual_dance import DUAL_DANCE_STYLES
  if effective_style not in ('auto','legacy'):
   if mode_name=='pair':
    if effective_style not in DUAL_DANCE_STYLES:fail('所选动作风格不支持双角色舞蹈，请切换风格')
   else:
    from .dolls import role_for_doll_id
    for member in members:
     st={'type':'music','intensity':'intense','algorithm':effective_style}
     if custom_params is not None:st['custom_params']=custom_params
     normalize_style(st,role_for_doll_id(member['doll_id']),mode_name)
  identity={'device':members[0],'partner':members[1] if len(members)>1 else None,'title':title,'audio_sha256':hashlib.sha256(raw).hexdigest()}
  if style_id!='legacy':identity['style']=style_id
  if custom_params is not None:identity['custom_params']=custom_params
  def operation():
   from .dolls import role_for_doll_id
   with self.private.connect() as c:
    if c.execute("SELECT COUNT(*) FROM app_contents WHERE status NOT IN ('draft','ready','failed')").fetchone()[0]>=2:fail('正在制作其他作品，请稍后再试',429)
   upload=self.custom.upload(raw)
   if upload['duration_ms']>300000:fail('音乐最长支持 5 分钟，请先裁剪后再上传')
   resolved_style=effective_style
   if effective_style=='auto':
    resolved_style=recommend_music_style(self.custom.upload_dir/(upload['fingerprint']+'.mp3'),upload['duration_ms'],role_for_doll_id(members[0]['doll_id']),mode_name)
   cid='uc_'+hashlib.sha256((owner+'\0music\0'+key).encode()).hexdigest()[:32]
   if mode_name=='pair' and resolved_style in DUAL_DANCE_STYLES:
    clean={**identity,'creation_kind':'music_dance','creation_request':title,'dance_work_ids':[],'resolved_style':resolved_style,'dual_algorithm':resolved_style,'upload_fingerprint':upload['fingerprint'],'duration_ms':upload['duration_ms']}
    with self.private.connect() as c:c.execute('INSERT INTO app_contents VALUES(?,?,?,?,?,?,?)',(cid,owner,json.dumps(clean,ensure_ascii=False),'queued_dance',None,None,time.time()))
   else:
    motion_style={'type':'music','intensity':'intense' if resolved_style!='legacy' else 'natural'}
    if resolved_style!='legacy':motion_style['algorithm']=resolved_style
    if resolved_style=='custom_choreo' and custom_params is not None:motion_style['custom_params']=custom_params
    works=[]
    for member in members:
     role=role_for_doll_id(member['doll_id'])
     data={'purpose':'content','performance_mode':'solo','main_role':role,'title':title,'instructions':'用户上传音乐，生成匹配的音乐动作','motion_style':dict(motion_style),'lines':[{'speaker_id':role,'text':'','emotion':'neutral','audio_source':'upload','audio_asset_id':upload['fingerprint']}]}
     works.append(self.custom.save(None,0,data)['id'])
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
  if not isinstance(title,str) or not title.strip():title=track['title'][:12]
  payload={'device':body.get('device'),'partner':body.get('partner'),'title':title.strip()}
  members=self.participants(payload)
  supported=set(track.get('doll_ids') or [])
  if any(m['doll_id'] not in supported for m in members):
   fail('该音乐暂不支持所选玩偶')
  if body.get('style') is not None:payload['style']=body.get('style')
  if body.get('custom_params') is not None:payload['custom_params']=body.get('custom_params')
  raw=music_library.read_bytes(music_id.strip())
  return self.create_music(owner,headers,payload,raw,key,custom_presets=custom_presets)
 def generate_music(self,id):
  with self.worker_lock:
   try:
    row=self.row(id);self.update(id,'making_dance')
    body=row['body']
    if body.get('dual_algorithm'):
     from .dolls import role_for_doll_id
     from .dual_dance import generate_dual_dance_pair
     members=self.participants(body)
     main_role=role_for_doll_id(members[0]['doll_id'])
     partner_role=role_for_doll_id(members[1]['doll_id'])
     src=self.custom.upload_dir/(body['upload_fingerprint']+'.mp3')
     pcm=subprocess.run(
      ['ffmpeg','-v','error','-nostdin','-i',str(src),'-vn','-ac','1','-ar','16000','-f','s16le','pipe:1'],
      capture_output=True,check=True,timeout=90,
     ).stdout
     pcm_frames=len(pcm)//2
     dur_ms=max(500,((int(pcm_frames/16.0+.999)+49)//50)*50)
     audio_bytes=subprocess.run(
      ['ffmpeg','-v','error','-nostdin','-f','s16le','-ar','16000','-ac','1','-i','pipe:0',
       '-c:a','libmp3lame','-b:a','64k','-write_xing','0','-id3v2_version','0','-f','mp3','pipe:1'],
      input=pcm,capture_output=True,check=True,timeout=90,
     ).stdout
     silent_bytes=subprocess.run(
      ['ffmpeg','-v','error','-nostdin','-f','s16le','-ar','16000','-ac','1','-i','pipe:0',
       '-c:a','libmp3lame','-b:a','64k','-write_xing','0','-id3v2_version','0','-f','mp3','pipe:1'],
      input=bytes(len(pcm)),capture_output=True,check=True,timeout=90,
     ).stdout
     pair_root=self.private.data_dir/'creation-media'/id
     main_dir=pair_root/'0';partner_dir=pair_root/'1'
     main_dir.mkdir(parents=True,exist_ok=True);partner_dir.mkdir(parents=True,exist_ok=True)
     (main_dir/'audio.mp3').write_bytes(audio_bytes)
     (partner_dir/'audio.mp3').write_bytes(silent_bytes)
     main_raw,partner_raw,diag=generate_dual_dance_pair(main_dir/'audio.mp3',dur_ms,main_role,partner_role,algorithm=body['dual_algorithm'])
     (main_dir/'motion.sh').write_bytes(main_raw)
     (partner_dir/'motion.sh').write_bytes(partner_raw)
     for idx_dir,a_bytes,m_bytes,is_silent in ((main_dir,audio_bytes,main_raw,False),(partner_dir,silent_bytes,partner_raw,True)):
      meta={
       'duration_ms':diag['duration_ms'],
       'audio':{'bytes':len(a_bytes),'sha256':hashlib.sha256(a_bytes).hexdigest()},
       'action':{'bytes':len(m_bytes),'sha256':hashlib.sha256(m_bytes).hexdigest()},
       'motion_version':diag['motion_version'],'motion_revision':diag['motion_revision'],'algorithm':diag['algorithm'],
       'algorithm_name':diag['algorithm_name'],
       'silent_audio':is_silent,
      }
      (idx_dir/'manifest.json').write_text(json.dumps(meta,ensure_ascii=False))
    else:
     for wid in body['dance_work_ids']:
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
    self.sync_creation_to_oss(id)
    self.update(id,'ready')
   except Exception:
    logging.getLogger(__name__).exception('Music creation failed content=%s',id)
    self.update(id,'failed','这次没能完成舞蹈，请再试一次')
 def music_detail(self,row):
  body=row['body'];duration=0;revision=1;style_name=''
  if body.get('dual_algorithm'):
   from .dual_dance import DUAL_DANCE_STYLES
   resolved_style=body.get('resolved_style') or body['dual_algorithm']
   manifest=self.private.data_dir/'creation-media'/row['id']/'0'/'manifest.json'
   if manifest.is_file():
    mdata=json.loads(manifest.read_text())
    duration=mdata.get('duration_ms',0)
    style_name=mdata.get('algorithm_name') or ''
   if not duration:duration=int(body.get('duration_ms') or 0)
   if not style_name:style_name=DUAL_DANCE_STYLES.get(resolved_style,resolved_style)
  else:
   work=self.custom.get(row['work_id']);revision=work['revision']
   resolved_style=body.get('resolved_style') or (work['data'].get('motion_style') or {}).get('algorithm') or 'legacy'
   if work['job_id']:
    manifest=self.private.data_dir/'publication-jobs'/work['job_id']/'app-free/manifest.json'
    if manifest.is_file():
     mdata=json.loads(manifest.read_text())
     duration=mdata['duration_ms']
     diag=((mdata.get('lines') or [{}])[0].get('action_diagnostics') or {})
     if diag.get('algorithm'):resolved_style=diag['algorithm']
     style_name=diag.get('algorithm_name') or ''
   if not style_name:
    if resolved_style=='legacy':style_name='经典律动'
    else:
     from .motion_library import algorithms
     algo=next((a for a in algorithms() if a['id']==resolved_style),None)
     style_name=(algo['name'] if algo else resolved_style)
  return {'content_id':row['id'],'creation_kind':'music_dance','content_type':'music_dance','title':body['title'],'creation_request':body['title'],'device':body['device'],'partner':body.get('partner'),'status':row['status'],'error':row['error'],'duration_ms':duration,'can_activate':row['status']=='ready','lines':[],'revision':revision,'style_id':resolved_style,'style_name':style_name,'style_auto':body.get('style')=='auto'}
 def playlist(self,owner,headers,member):
  member=self.member(member);self.accounts.owns(headers,[member['sn']])
  with self.private.connect() as c:ids=[r[0] for r in c.execute('SELECT content_id FROM creation_playlist WHERE owner=? AND sn=? AND doll_id=? ORDER BY created',(owner,member['sn'],member['doll_id']))]
  fc=getattr(self,'free_content',None);result=[]
  for id in ids:
   try:
    if id.startswith('ab_'):
     try:
      detail=self.audiobooks.app_detail(id,member['sn'],member['doll_id'])
      if member['doll_id'] in detail.get('target_doll_ids',[]):result.append(detail)
     except Problem:
      role_detail=fc.playlist_item_detail(id,member['sn'],member['doll_id']) if fc else None
      if role_detail:result.append(role_detail)
    elif id.startswith('rc_'):
     role_detail=fc.playlist_item_detail(id,member['sn'],member['doll_id']) if fc else None
     if role_detail:result.append(role_detail)
    else:
     result.append(self.detail(id,owner))
   except Problem:continue
  return {'contents':result}
 def change_playlist(self,owner,headers,body):
  if set(body)-{'device','content_id','album_id','action'}:fail('播放列表信息无效')
  member=self.member(body.get('device'));self.accounts.owns(headers,[member['sn']]);id=body.get('content_id');album_id=body.get('album_id');action=body.get('action','add')
  if action not in ('add','remove'):fail('播放列表操作无效')
  if album_id and not id:
   aid=str(album_id).strip()
   chapters=[b for b in self.audiobooks.app_listing(member['sn'],member['doll_id']) if b.get('album_id')==aid]
   chapters.sort(key=lambda b:(b.get('chapter_order',1),b['content_id']))
   chapter_ids=[b['content_id'] for b in chapters]
   if action=='add' and not chapter_ids:fail('当前玩偶在该专辑下暂无可播放章节',404)
   with self.private.connect() as c:
    c.execute('BEGIN IMMEDIATE')
    if action=='remove':
     for cid in chapter_ids:c.execute('DELETE FROM creation_playlist WHERE owner=? AND sn=? AND doll_id=? AND content_id=?',(owner,member['sn'],member['doll_id'],cid))
    else:
     existing={r[0] for r in c.execute('SELECT content_id FROM creation_playlist WHERE owner=? AND sn=? AND doll_id=?',(owner,member['sn'],member['doll_id']))}
     new_ids=[cid for cid in chapter_ids if cid not in existing]
     if len(existing)+len(new_ids)>100:fail('播放列表已满，请先移除一些内容')
     now=time.time()
     for idx,cid in enumerate(new_ids):
      c.execute('INSERT OR IGNORE INTO creation_playlist VALUES(?,?,?,?,?)',(owner,member['sn'],member['doll_id'],cid,now+idx*1e-4))
   return {'ok':True,'album_id':aid,'content_ids':chapter_ids}
  if isinstance(id,str) and (id.startswith('ab_') or id.startswith('rc_')):
   fc=getattr(self,'free_content',None)
   with self.private.connect() as c:
    c.execute('BEGIN IMMEDIATE')
    if action=='remove':
     c.execute('DELETE FROM creation_playlist WHERE owner=? AND sn=? AND doll_id=? AND content_id=?',(owner,member['sn'],member['doll_id'],id))
    else:
     detail=None
     if id.startswith('ab_'):
      try:
       book_detail=self.audiobooks.app_detail(id,member['sn'],member['doll_id'])
       if member['doll_id'] in book_detail.get('target_doll_ids',[]):detail=book_detail
       else:fail('该章节暂未适配当前玩偶',409)
      except Problem as exc:
       if exc.status==409:raise
     if detail is None and fc:
      detail=fc.playlist_item_detail(id,member['sn'],member['doll_id'])
     if detail is None:fail('该内容暂未适配当前玩偶或已下架',404)
     exists=c.execute('SELECT 1 FROM creation_playlist WHERE owner=? AND sn=? AND doll_id=? AND content_id=?',(owner,member['sn'],member['doll_id'],id)).fetchone()
     if not exists and c.execute('SELECT COUNT(*) FROM creation_playlist WHERE owner=? AND sn=? AND doll_id=?',(owner,member['sn'],member['doll_id'])).fetchone()[0]>=100:fail('播放列表已满，请先移除一些内容')
     c.execute('INSERT OR IGNORE INTO creation_playlist VALUES(?,?,?,?,?)',(owner,member['sn'],member['doll_id'],id,time.time()))
   return {'ok':True}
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
  if row['body'].get('creation_kind')=='dialogue_audio':return self.dialogue_material(row)
  from .content_tracks import motion_track,compose_role_audio,frames,milliseconds
  from .creation_audio import decode,solo_layout
  from .release_library import peer_api
  peer_api()
  from realtime_mock.authored_actions import load,asset,expand
  if row['body'].get('creation_kind')=='music_dance':
   members=self.participants(row['body']);idx=members.index(member)
   if row['body'].get('dual_algorithm'):
    folder=self.private.data_dir/'creation-media'/row['id']/str(idx)
    meta=json.loads((folder/'manifest.json').read_text())
    return folder,meta
   wid=row['body']['dance_work_ids'][idx];work=self.custom.get(wid)
   folder=self.private.data_dir/'publication-jobs'/work['job_id']/'app-free'
   meta=json.loads((folder/'manifest.json').read_text())
   if idx==1 and not meta.get('silent_audio'):
    audio_path=folder/'audio.mp3'
    if audio_path.is_file():
     silent_bytes=_silent_mp3_matching(audio_path)
     audio_path.write_bytes(silent_bytes)
     meta['audio']={'bytes':len(silent_bytes),'sha256':hashlib.sha256(silent_bytes).hexdigest()}
     meta['silent_audio']=True
     (folder/'manifest.json').write_text(json.dumps(meta,ensure_ascii=False))
   return folder,meta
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
   cues=[{'startMs':s/16,'limitEndMs':(s+span)/16,'raw':raw,'speech':line.get('action_diagnostics')} for s,span,raw,line in zip(starts,slots,motions,script['lines'])]
   raw,diagnostics=motion_track(duration,cues,pose);(stage/'motion.sh').write_bytes(raw)
   if len(sounds)==1:shutil.copyfile(sounds[0],stage/'audio.mp3')
   else:compose_role_audio([{'file':p,'startMs':s/16} for p,s in zip(sounds,starts)],stage/'audio.mp3',duration)
   audio=(stage/'audio.mp3').read_bytes();meta={'duration_ms':duration,'audio':{'bytes':len(audio),'sha256':hashlib.sha256(audio).hexdigest()},'action':diagnostics}
   (stage/'track.json').write_text(json.dumps(meta))
   try:stage.rename(target)
   except FileExistsError:pass
  return target,meta
 def creation_audio_oss_url(self,id,expires_in=1800):
  from .oss_storage import OssStorage
  oss=OssStorage.load_optional()
  if oss is None:return None
  with self.private.connect() as c:
   r=c.execute('SELECT audio_key FROM creation_oss_assets WHERE content_id=? ORDER BY audio_key ASC LIMIT 1',(id,)).fetchone()
  if not r or not r['audio_key']:return None
  return str(oss.presign_get(r['audio_key'],expires_in=expires_in)['url'])
 def _cleanup_local_creation_media(self,row,material_folders):
  log=logging.getLogger(__name__)
  kind=row['body'].get('creation_kind','blessing')
  try:
   if kind=='music_dance':
    upload_ids=set()
    if row['body'].get('upload_fingerprint'):upload_ids.add(row['body']['upload_fingerprint'])
    for mf in material_folders:
     for fname in ('audio.mp3','motion.sh'):
      (mf/fname).unlink(missing_ok=True)
    for wid in row['body'].get('dance_work_ids',[]):
     try:w=self.custom.get(wid)
     except Exception:continue
     for line in (w['data'].get('lines') or []):
      if line.get('audio_asset_id'):upload_ids.add(line['audio_asset_id'])
     if w.get('job_id'):
      job_dir=self.private.data_dir/'publication-jobs'/w['job_id']
      if job_dir.is_dir():
       for p in list(job_dir.rglob('*')):
        if p.is_file() and p.suffix.lower() in ('.mp3','.wav','.sh','.bin','.pcm','.aac','.m4a'):
         p.unlink(missing_ok=True)
    # Remove upload files not referenced by any in-progress creation
    if upload_ids:
     active_uploads=set()
     with self.private.connect() as c:
      active_rows=c.execute("SELECT id,body FROM app_contents WHERE id!=? AND status NOT IN ('ready','failed','draft')",(row['id'],)).fetchall()
     for ar in active_rows:
      ab=json.loads(ar['body'])
      if ab.get('upload_fingerprint'):active_uploads.add(ab['upload_fingerprint'])
      for awid in ab.get('dance_work_ids',[]):
       try:
        aw=self.custom.get(awid)
        for l in (aw['data'].get('lines') or []):
         if l.get('audio_asset_id'):active_uploads.add(l['audio_asset_id'])
       except Exception:pass
     for uid in (upload_ids-active_uploads):
      for p in self.custom.upload_dir.glob(uid+'*'):
       p.unlink(missing_ok=True)
   elif kind=='blessing':
    if row.get('work_id'):
     try:
      w=self.custom.get(row['work_id'])
      if w.get('job_id'):
       # Keep publication-jobs/{job_id}/pack so post-TTS BGM remixing can run instantly without re-running TTS.
       mixed_dir=self.private.data_dir/'publication-jobs'/w['job_id']/'mixed-pack'
       if mixed_dir.is_dir():
        shutil.rmtree(mixed_dir,ignore_errors=True)
     except Exception:pass
    for mf in material_folders:
     for fname in ('audio.mp3','motion.sh'):
      (mf/fname).unlink(missing_ok=True)
   elif kind=='dialogue_audio':
    for mf in material_folders:
     for fname in ('audio.mp3','motion.sh'):
      (mf/fname).unlink(missing_ok=True)
    (self.dialogue_folder(row['id'])/'audio.mp3').unlink(missing_ok=True)
  except Exception:
   log.warning('Local creation media cleanup skipped/partial content=%s',row['id'],exc_info=True)
 def sync_creation_to_oss(self,id):
  from .oss_storage import OssStorage
  oss=OssStorage.load_optional()
  if oss is None:return
  row=self.row(id)
  if row['body'].get('creation_kind','blessing')=='blessing' and row['body'].get('partner'):return
  members=self.participants(row['body'])
  log=logging.getLogger(__name__)
  all_ok=True
  material_folders=[]
  for idx,member in enumerate(members):
   try:
    with self.lock:folder,meta=self.creation_material(row,member)
    material_folders.append(folder)
    audio_key=f'c/{id}/{idx}/a.mp3'
    action_key=f'c/{id}/{idx}/m.sh'
    last_err=None
    for attempt in range(2):
     try:
      audio_res=oss.put_file(audio_key,folder/'audio.mp3',content_type='audio/mpeg')
      action_res=oss.put_file(action_key,folder/'motion.sh',content_type='application/octet-stream')
      last_err=None
      break
     except Exception as exc:
      last_err=exc
      if attempt==0:time.sleep(1.0)
    if last_err is not None:raise last_err
    with self.private.connect() as c:
     c.execute(
      'INSERT OR REPLACE INTO creation_oss_assets(content_id,sn,doll_id,audio_key,action_key,audio_oss_url,action_oss_url,duration_ms,uploaded_at) VALUES(?,?,?,?,?,?,?,?,?)',
      (id,member['sn'],member['doll_id'],audio_key,action_key,str(audio_res['oss_url']),str(action_res['oss_url']),int(meta['duration_ms']),time.time())
     )
    log.info('Synced creation to OSS content=%s sn=%s doll=%s audio=%s action=%s',id,member['sn'],member['doll_id'],audio_res['oss_url'],action_res['oss_url'])
   except Exception:
    all_ok=False
    log.exception('Failed to sync creation to OSS content=%s sn=%s doll=%s',id,member['sn'],member['doll_id'])
  if all_ok and members:
   self._cleanup_local_creation_media(row,material_folders)
 def delete_creation_oss_assets(self,id):
  from .oss_storage import OssStorage
  with self.private.connect() as c:
   rows=c.execute('SELECT audio_key,action_key FROM creation_oss_assets WHERE content_id=?',(id,)).fetchall()
   c.execute('DELETE FROM creation_oss_assets WHERE content_id=?',(id,))
  if not rows:return
  oss=OssStorage.load_optional()
  if oss is None:return
  def _cleanup():
   for r in rows:
    for k in (r['audio_key'],r['action_key']):
     try:oss.delete_object(k)
     except Exception:logging.getLogger(__name__).warning('OSS cleanup failed key=%s',k)
  threading.Thread(target=_cleanup,daemon=True).start()
 def creation_playback(self,owner,headers,id,body):
  from .oss_storage import OssStorage
  row=self.row(id,owner)
  if row['status']!='ready':fail('作品还在制作中，请稍等',409)
  members=self.participants(body)
  if members!=self.participants(row['body']):fail('请接入创作时使用的玩偶后播放',409)
  self.accounts.owns(headers,[m['sn'] for m in members]);resources=[]
  oss=OssStorage.load_optional()
  for member in members:
   oss_row=None
   if oss is not None:
    with self.private.connect() as c:
     oss_row=c.execute('SELECT audio_key,action_key,duration_ms FROM creation_oss_assets WHERE content_id=? AND sn=? AND doll_id=?',(id,member['sn'],member['doll_id'])).fetchone()
   if oss is not None and oss_row is not None:
    ttl=max(900,int(oss_row['duration_ms'])//1000+600)
    audio_url=str(oss.presign_get(oss_row['audio_key'],expires_in=ttl)['url'])
    action_url=str(oss.presign_get(oss_row['action_key'],expires_in=ttl)['url'])
    if len(audio_url.encode('utf-8'))<256 and len(action_url.encode('utf-8'))<256:
     resources.append({**member,'audio_url':audio_url,'action_url':action_url,'duration_ms':int(oss_row['duration_ms']),'storage':'oss'})
     continue
   with self.lock:folder,meta=self.creation_material(row,member)
   token=secrets.token_urlsafe(24);expires=time.time()+max(900,meta['duration_ms']/1000+600)
   with self.private.connect() as c:
    c.execute('DELETE FROM creation_media_grants WHERE expires<?',(time.time(),));c.execute('INSERT INTO creation_media_grants VALUES(?,?,?,?,?,?,?)',(token,owner,id,member['sn'],member['doll_id'],str(folder),expires))
   base=os.getenv('STUDIO_PUBLIC_BASE_URL','http://182.92.117.29/toy-studio').rstrip('/')+'/api/v1/creation-playbacks/'+token
   resources.append({**member,'audio_url':base+'/audio.mp3','action_url':base+'/motion.sh','duration_ms':meta['duration_ms'],'storage':'local'})
  return {'content_id':id,'title':self.detail(id,owner)['title'],'participants':resources}
 def creation_asset(self,token,name):
  if not re.fullmatch(r'[A-Za-z0-9_-]{32}',token) or name not in ('audio.mp3','motion.sh'):fail('播放内容不存在',404)
  with self.private.connect() as c:row=c.execute('SELECT folder,expires FROM creation_media_grants WHERE token=?',(token,)).fetchone()
  if not row or row['expires']<time.time():fail('播放已结束，请重新点击播放',410)
  folder=Path(row['folder']);path=folder/name;meta_file=folder/('track.json' if (folder/'track.json').is_file() else 'manifest.json');meta=json.loads(meta_file.read_text());record=meta['audio' if name=='audio.mp3' else 'action']
  if hashlib.sha256(path.read_bytes()).hexdigest()!=record['sha256']:fail('作品暂时无法播放，请重新制作',409)
  return path,'audio/mpeg' if name=='audio.mp3' else 'application/octet-stream'
