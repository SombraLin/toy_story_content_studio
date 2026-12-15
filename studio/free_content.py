"""Published catalog and URL playback for the App free-content tab."""
import hashlib,json,os,re,secrets,shutil,tempfile,threading,time
from pathlib import Path
from .core import ROOT,Problem
from .app_content import serial,fail
from .release_library import inventory,peer_api
from .content_tracks import chapter_actions,compose_role_audio,frames,milliseconds,motion_track,pcm_duration

from .dolls import DOLL_ID_ALIASES as ALIASES, ROLE_TO_DOLL_ID, canonical_doll_id
ROLES={v:k for k,v in ROLE_TO_DOLL_ID.items()}
def doll(value):
 return canonical_doll_id(value)
def parse_visible_sns(raw):
 if not raw:return set()
 if isinstance(raw,(list,tuple,set)):items=raw
 elif isinstance(raw,str):
  s=raw.strip()
  if not s:return set()
  if s.startswith('['):
   try:items=json.loads(s)
   except ValueError:items=[]
  else:items=re.split(r'[,\s;]+',s)
 else:return set()
 return {str(x).strip().upper() for x in items if str(x or '').strip()}
def serialize_visible_sns(raw):
 sns=sorted(parse_visible_sns(raw))
 return json.dumps(sns,ensure_ascii=False) if sns else ''
def is_visible_to_sns(raw,viewer_sns=None):
 row_sns=parse_visible_sns(raw)
 if not row_sns or viewer_sns is None:return True
 norm_viewer={str(s).strip().upper() for s in viewer_sns if str(s or '').strip()}
 return bool(row_sns & norm_viewer)

class FreeContent:
 def __init__(self,studio,app):
  self.studio=studio;self.app=app;self.app.free_content=self;self.directory=studio.data_dir/'free-content';self.directory.mkdir(exist_ok=True);self.lock=threading.RLock()
  self.peer=Path(os.getenv('STUDIO_DEVICE_SERVICE_ROOT',ROOT.parent/'aliyun_realtime_mock'))
  self.public_base=os.getenv('STUDIO_PUBLIC_BASE_URL','http://182.92.117.29/toy-studio/').rstrip('/')
  with studio.connect() as c:
   c.execute('CREATE TABLE IF NOT EXISTS free_playbacks(token TEXT PRIMARY KEY,owner TEXT,sn TEXT,content_id TEXT,folder TEXT,expires REAL)')
   c.execute("CREATE TABLE IF NOT EXISTS custom_free_contents(content_id TEXT PRIMARY KEY,work_id TEXT,doll_id TEXT,title TEXT,duration_ms INTEGER,enabled INTEGER,folder TEXT,meta TEXT,created REAL,published_at REAL,visible_sns TEXT NOT NULL DEFAULT '')")
   cols={r['name'] for r in c.execute('PRAGMA table_info(custom_free_contents)').fetchall()}
   if 'visible_sns' not in cols:
    c.execute("ALTER TABLE custom_free_contents ADD COLUMN visible_sns TEXT NOT NULL DEFAULT ''")
   c.execute('CREATE TABLE IF NOT EXISTS free_oss_assets(content_id TEXT,doll_id TEXT,fingerprint TEXT,audio_key TEXT,action_key TEXT,audio_oss_url TEXT,action_oss_url TEXT,duration_ms INTEGER,uploaded_at REAL,PRIMARY KEY(content_id,doll_id))')
 def catalog(self,doll_id,viewer_sns=None):
  doll_id=doll(doll_id);role=ROLES.get(doll_id)
  if not role:return []
  books=[{
   'content_id':b['content_id'],'title':b['title'],'content_type':'audiobook','doll_id':doll_id,'duration_ms':b['duration_ms'],
   'album_id':b.get('album_id'),'album_title':b.get('album_title'),'album_description':b.get('album_description',''),'chapter_order':b.get('chapter_order',1),
  } for b in self.app.audiobooks.app_listing('',doll_id)]
  books.sort(key=lambda b:(b.get('album_id') or '',b.get('chapter_order',1),b['content_id']))
  norm_viewer={str(s).strip().upper() for s in viewer_sns if str(s or '').strip()} if viewer_sns is not None else None
  custom_rows=[]
  with self.studio.connect() as c:
   for r in c.execute('SELECT content_id,title,duration_ms,visible_sns FROM custom_free_contents WHERE doll_id=? AND enabled=1 ORDER BY published_at DESC,content_id',(doll_id,)):
    row_sns=parse_visible_sns(r['visible_sns'])
    if norm_viewer is not None and row_sns and not (row_sns & norm_viewer):
     continue
    custom_rows.append({
     'content_id':r['content_id'],'title':r['title'],'content_type':'role_content','doll_id':doll_id,'duration_ms':r['duration_ms'],
     'visibility':'beta' if row_sns else 'public','visible_sns':sorted(row_sns),
    })
  try:releases=inventory(self.peer/'assets/peer-greetings')['contents']
  except (OSError,ValueError,KeyError):raise Problem('已发布内容目录暂不可用',503) from None
  seen={r['content_id'] for r in books+custom_rows};rows=[]
  for r in releases:
   if not r['enabled'] or r['performance_mode']!='solo' or r['main_role']!=role or r['purpose']!='content' or r['content_id'] in seen:continue
   seen.add(r['content_id']);id=f'rc_{r["version"]}_{r["script_id"]}'
   rows.append({'content_id':id,'title':r['title'],'content_type':'role_content','doll_id':doll_id,'duration_ms':None,'version':r['version'],'script_id':r['script_id']})
  return books+custom_rows+rows
 def playlist_item_detail(self,content_id,sn,doll_id):
  doll_id=doll(doll_id)
  item=next((r for r in self.catalog(doll_id,viewer_sns={sn} if sn else None) if r['content_id']==content_id and r['content_type']=='role_content'),None)
  if not item:return None
  return {
   'content_id':item['content_id'],'creation_kind':'role_content','content_type':'role_content',
   'title':item['title'],'creation_request':item['title'],
   'device':{'sn':sn,'doll_id':doll_id},'partner':None,'status':'ready',
   'duration_ms':item.get('duration_ms') or 0,'can_activate':False,'target_doll_ids':[doll_id],'lines':[],'revision':1,
  }
 def pair_catalog(self,doll_id,partner_doll_id,viewer_sns=None):
  doll_id=doll(doll_id);partner_doll_id=doll(partner_doll_id)
  role=ROLES.get(doll_id);partner_role=ROLES.get(partner_doll_id)
  if not role or not partner_role or role==partner_role:return []
  target_dolls={doll_id,partner_doll_id}
  custom_pairs=[]
  with self.studio.connect() as c:
   if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='custom_pair_free_contents'").fetchone():
    for r in c.execute('SELECT content_id,main_doll_id,partner_doll_id,title,duration_ms,visible_sns FROM custom_pair_free_contents WHERE enabled=1 ORDER BY published_at DESC'):
     if {doll(r['main_doll_id']),doll(r['partner_doll_id'])}!=target_dolls:continue
     if not is_visible_to_sns(r['visible_sns'],viewer_sns):continue
     row_sns=parse_visible_sns(r['visible_sns'])
     custom_pairs.append({
      'content_id':r['content_id'],'title':r['title'],'content_type':'pair_content',
      'doll_id':doll_id,'partner_doll_id':partner_doll_id,
      'main_doll_id':doll(r['main_doll_id']),'peer_doll_id':doll(r['partner_doll_id']),
      'duration_ms':r['duration_ms'],'timing_mode':'sync_groups_v1',
      'version':55000,'script_id':1,
      'visibility':'beta' if row_sns else 'public','visible_sns':sorted(row_sns),
     })
  try:releases=inventory(self.peer/'assets/peer-greetings')['contents']
  except (OSError,ValueError,KeyError):releases=[]
  target_pair={role,partner_role};seen=set();rows=[]
  for r in releases:
   if not r['enabled'] or r['performance_mode']!='pair' or r['purpose']!='content':continue
   if {r['main_role'],r['partner']}!=target_pair:continue
   if r['content_id'] in seen:continue
   seen.add(r['content_id'])
   cid=f'pc_{r["version"]}_{r["script_id"]}'
   rows.append({
    'content_id':cid,'title':r['title'],'content_type':'pair_content',
    'doll_id':doll_id,'partner_doll_id':partner_doll_id,
    'main_doll_id':ROLE_TO_DOLL_ID[r['main_role']],'peer_doll_id':ROLE_TO_DOLL_ID[r['partner']],
    'duration_ms':None,'timing_mode':r.get('timing_mode') or 'serial',
    'version':r['version'],'script_id':r['script_id'],
   })
  return custom_pairs+rows
 def listing(self,doll_id,device_sn='',headers=None,partner_doll_id=''):
  canonical=doll(doll_id)
  canonical_partner=doll(partner_doll_id) if str(partner_doll_id or '').strip() else ''
  viewer_sns=None;pair_viewer_sns=None
  if headers is not None:
   owned=self.app.accounts.bound_sns(headers)
   req_sn=str(device_sn or '').strip().upper()
   viewer_sns=({req_sn} & owned) if req_sn else owned
   pair_viewer_sns=owned
  items=self.catalog(canonical,viewer_sns=viewer_sns)
  pair_items=self.pair_catalog(canonical,canonical_partner,viewer_sns=pair_viewer_sns) if canonical_partner else []
  album_map={}
  for item in items:
   if item['content_type']!='audiobook':continue
   aid=item.get('album_id') or 'album_default'
   entry=album_map.setdefault(aid,{
    'album_id':aid,'title':item.get('album_title') or item['title'],
    'description':item.get('album_description') or '','doll_id':canonical,
    'chapter_count':0,'total_duration_ms':0,'chapters':[],
   })
   entry['chapters'].append(item);entry['chapter_count']+=1;entry['total_duration_ms']+=item.get('duration_ms') or 0
  return {'contents':items,'albums':list(album_map.values()),'pair_contents':pair_items,'doll_id':canonical,'partner_doll_id':canonical_partner}
 def activate_pair(self,owner,headers,id,body,key):
  if set(body)!={'device','partner'}:fail('INVALID_ARGUMENT','双角色点播仅接受 device 和 partner')
  if not isinstance(body.get('device'),dict) or not isinstance(body.get('partner'),dict):fail('INVALID_ARGUMENT','device 和 partner 须为对象')
  m1=self.app.member({**body['device'],'doll_id':doll(body['device'].get('doll_id'))})
  m2=self.app.member({**body['partner'],'doll_id':doll(body['partner'].get('doll_id'))})
  if m1['sn']==m2['sn'] or m1['doll_id']==m2['doll_id']:fail('INVALID_ARGUMENT','双角色点播需要两台不同玩偶的设备')
  self.app.accounts.owns(headers,[m1['sn'],m2['sn']])
  item=next((r for r in self.pair_catalog(m1['doll_id'],m2['doll_id'],viewer_sns={m1['sn'],m2['sn']}) if r['content_id']==id),None)
  if item is None:fail('CONTENT_NOT_FOUND','当前玩偶组合没有这项已发布多角色内容',404)
  if id.startswith('pd_'):
   # Keep m1 (the device clicked by user) as starter so audio plays ONLY on the clicked device!
   wire_id='uc_'+hashlib.sha256(f"pair-dance:{id}".encode()).hexdigest()[:32]
   extra={'pair_dance':{'content_id':id,'starter_sn':m1['sn'],'starter_doll_id':m1['doll_id'],'main_doll_id':item['main_doll_id'],'peer_doll_id':item['peer_doll_id']}}
   return self.app.activate_members(owner,headers,wire_id,[m1,m2],key,55000,extra_payload=extra)
  ordered=[m1,m2] if m1['doll_id']==item['main_doll_id'] else [m2,m1]
  if item.get('timing_mode')=='sync_groups_v1':
   self.app.role_tracks.ensure(self.peer/'assets/peer-greetings',item['version'])
  wire_id='uc_'+hashlib.sha256(f"pair:{item['version']}:{item['script_id']}".encode()).hexdigest()[:32]
  extra={'pair_source':{'version':item['version'],'script_id':item['script_id'],'public_content_id':id,'timing_mode':item.get('timing_mode') or 'serial'}}
  return self.app.activate_members(owner,headers,wire_id,ordered,key,item['version'],extra_payload=extra)
 def material(self,item):
  if item['content_type']=='role_content' and item['content_id'].startswith('ab_'):
   with self.studio.connect() as c:
    row=c.execute('SELECT folder,meta FROM custom_free_contents WHERE content_id=? AND enabled=1',(item['content_id'],)).fetchone()
   if not row:raise ValueError('已发布自制内容不存在')
   folder=Path(row['folder']);meta=json.loads(row['meta'])
   for fname,rec in (('audio.mp3',meta['audio']),('motion.sh',meta['action'])):
    raw=(folder/fname).read_bytes()
    if len(raw)!=rec['bytes'] or hashlib.sha256(raw).hexdigest()!=rec['sha256']:raise ValueError('自制内容资源校验失败')
   return folder,meta
  if item['content_type']=='audiobook':
   row=self.app.audiobooks.row(item['content_id']);source=Path(row['prepared']);data=json.loads((source/'performance.json').read_text());identity=data
  else:
   source=self.peer/'assets/peer-greetings';identity=json.loads((source/f'v{item["version"]}/manifest.json').read_text())
  peer_api()
  from realtime_mock.authored_actions import load,asset,expand
  library,index=load(self.peer/'assets/action-library');definition=index['dolls'][item['doll_id']]
  pose=asset(library,index,definition['initial_file']).read_bytes()
  key=hashlib.sha256((json.dumps({'identity':identity,'item':item,'resting_pose':hashlib.sha256(pose).hexdigest()},sort_keys=True)+':url-track-v3').encode()).hexdigest();target=self.directory/key
  with self.lock:
   if (target/'track.json').exists():return target,json.loads((target/'track.json').read_text())
   with tempfile.TemporaryDirectory(prefix='.track-',dir=self.directory) as temporary:
    stage=Path(temporary)
    if item['content_type']=='audiobook':
     original=self.app.audiobooks.asset(item['content_id'],'chapter.mp3');shutil.copyfile(original,stage/'audio.mp3');duration=data['chapter']['durationMs'];raw,diagnostics=chapter_actions(data,source,pose,role_id=ROLES.get(item['doll_id']))
    else:
     from realtime_mock.peer_greetings import full_script,resolve
     script,_=full_script(source,item['version'],item['script_id']);clips=[];cues=[];cursor=0
     for line in script['lines']:
      if line['role']!=list(ROLES).index(item['doll_id'])+1:raise ValueError('Published content contains another role')
      _,audio=resolve(source,f'v{item["version"]}/'+line['file']);_,action=resolve(source,f'v{item["version"]}/'+line['action']['file'])
      expanded,_=expand(action.read_bytes());motion=b''.join(expanded);length=milliseconds(frames(motion));audio_length=pcm_duration(audio);trigger=0
      if line.get('playback_type')=='native':
       manifest=identity;entry=next(s for s in manifest['scripts'] if s['id']==f'wb_greeting_{item["script_id"]:02d}')
       library_native=json.loads((source.parent/'native-performances/v50000/index.json').read_text());native=library_native['performances'][entry['opener']['performance']];trigger=native['audio_trigger_ms']
      # Authored originals may start/end differently; use the source endpoints for
      # each separate segment rather than inventing inter-role or reset movement.
      if frames(motion)[-1][7:55]!=pose:raise ValueError('原声动作端点与当前角色待机姿态不一致，暂不支持链接合并')
      span=max(length,int(audio_length+.999)+trigger);span=((span+49)//50)*50
      start=((cursor+49)//50)*50
      clips.append({'file':audio,'startMs':start+trigger});cues.append({'startMs':start,'limitEndMs':start+span,'raw':motion});cursor=start+span+script.get('gap_ms',280)
     duration=cursor-script.get('gap_ms',280);compose_role_audio(clips,stage/'audio.mp3',duration);raw,diagnostics=motion_track(duration,cues,pose)
    (stage/'motion.sh').write_bytes(raw);audio=(stage/'audio.mp3').read_bytes();meta={'duration_ms':duration,'audio':{'bytes':len(audio),'sha256':hashlib.sha256(audio).hexdigest()},'action':diagnostics}
    (stage/'track.json').write_text(json.dumps(meta));stage.rename(target)
   return target,meta
 def sync_item_to_oss(self,item):
  from .oss_storage import OssStorage
  oss=OssStorage.load_optional()
  if oss is None:return None
  folder,meta=self.material(item)
  role=ROLES.get(item['doll_id'],'doll')
  audio_key=f"f/{item['content_id']}/{role}/a.mp3"
  action_key=f"f/{item['content_id']}/{role}/m.sh"
  fp=f"{(meta.get('audio') or {}).get('sha256','')}:{(meta.get('action') or {}).get('sha256','')}"
  dur_ms=int(meta.get('duration_ms') or item.get('duration_ms') or 0)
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
  now=time.time()
  with self.studio.connect() as c:
   c.execute(
    'INSERT OR REPLACE INTO free_oss_assets(content_id,doll_id,fingerprint,audio_key,action_key,audio_oss_url,action_oss_url,duration_ms,uploaded_at) VALUES(?,?,?,?,?,?,?,?,?)',
    (item['content_id'],item['doll_id'],fp,audio_key,action_key,str(audio_res['oss_url']),str(action_res['oss_url']),dur_ms,now)
   )
  try:
   if folder.resolve().is_relative_to(self.directory.resolve()):
    for fname in ('audio.mp3','motion.sh'):
     (folder/fname).unlink(missing_ok=True)
  except Exception:pass
  return {'content_id':item['content_id'],'doll_id':item['doll_id'],'audio_key':audio_key,'action_key':action_key,'duration_ms':dur_ms}
 def migrate_all_to_oss(self):
  from .oss_storage import OssStorage
  oss=OssStorage.load_optional()
  if oss is None:return {'migrated':0,'skipped':0,'failed':[]}
  migrated=0;skipped=0;failed=[]
  for doll_id in ROLES:
   try:items=self.catalog(doll_id)
   except Exception as exc:failed.append({'doll_id':doll_id,'error':str(exc)});continue
   for item in items:
    with self.studio.connect() as c:
     existing=c.execute('SELECT 1 FROM free_oss_assets WHERE content_id=? AND doll_id=?',(item['content_id'],doll_id)).fetchone()
    if existing:skipped+=1;continue
    try:self.sync_item_to_oss(item);migrated+=1
    except Exception as exc:failed.append({'content_id':item['content_id'],'doll_id':doll_id,'error':str(exc)})
  return {'migrated':migrated,'skipped':skipped,'failed':failed}
 def playback(self,owner,headers,id,body):
  from .oss_storage import OssStorage
  if set(body)!={'device'}:fail('INVALID_ARGUMENT','播放仅接受 device')
  device=body['device']
  if not isinstance(device,dict):fail('INVALID_ARGUMENT','device 须为对象')
  member=self.app.member({**device,'doll_id':doll(device.get('doll_id'))});self.app.accounts.owns(headers,[member['sn']])
  item=next((r for r in self.catalog(member['doll_id'],viewer_sns={member['sn'].strip().upper()}) if r['content_id']==id),None)
  if item is None:fail('CONTENT_NOT_FOUND','当前玩偶没有这项已发布内容',404)
  oss=OssStorage.load_optional()
  if oss is not None:
   with self.studio.connect() as c:
    oss_row=c.execute('SELECT audio_key,action_key,duration_ms FROM free_oss_assets WHERE content_id=? AND doll_id=?',(id,member['doll_id'])).fetchone()
   if oss_row is None:
    try:oss_row=self.sync_item_to_oss(item)
    except (ValueError,KeyError,OSError,RuntimeError) as e:raise Problem('播放资源准备失败：'+str(e)[:180],422) from None
   if oss_row is not None:
    dur_ms=int(oss_row['duration_ms'] or item.get('duration_ms') or 0)
    ttl=max(900,dur_ms//1000+600)
    expires=time.time()+ttl
    arguments={
     'audio_url':str(oss.presign_get(oss_row['audio_key'],expires_in=ttl)['url']),
     'action_url':str(oss.presign_get(oss_row['action_key'],expires_in=ttl)['url']),
    }
    if all(len(url.encode())<256 for url in arguments.values()):
     return {'content_id':id,'title':item['title'],'duration_ms':dur_ms,'doll_id':member['doll_id'],'device_sn':member['sn'],**arguments,'storage':'oss','expires_at':expires,'tool':{'name':'action_play','arguments':arguments}}
  try:folder,meta=self.material(item)
  except (ValueError,KeyError,OSError) as e:raise Problem('播放资源准备失败：'+str(e)[:180],422) from None
  dur_ms=meta.get('duration_ms') or item.get('duration_ms') or 0
  token=secrets.token_urlsafe(24);expires=time.time()+max(900,dur_ms/1000+600)
  with self.studio.connect() as c:
   c.execute('DELETE FROM free_playbacks WHERE expires<?',(time.time(),));c.execute('INSERT INTO free_playbacks VALUES(?,?,?,?,?,?)',(token,owner,member['sn'],id,str(folder),expires))
  base=self.public_base+'/api/v1/free-playbacks/'+token
  arguments={'audio_url':base+'/audio.mp3','action_url':base+'/motion.sh'}
  if any(len(url.encode())>=256 for url in arguments.values()):raise Problem('播放链接超过设备地址预算',422)
  return {'content_id':id,'title':item['title'],'duration_ms':dur_ms,'doll_id':member['doll_id'],'device_sn':member['sn'],**arguments,'storage':'local','expires_at':expires,'tool':{'name':'action_play','arguments':arguments}}
 def asset(self,token,name):
  if not re.fullmatch(r'[A-Za-z0-9_-]{32}',token) or name not in ('audio.mp3','motion.sh'):raise Problem('播放资源不存在',404)
  with self.studio.connect() as c:r=c.execute('SELECT folder,expires,content_id FROM free_playbacks WHERE token=?',(token,)).fetchone()
  if not r or r['expires']<time.time():raise Problem('播放链接已过期，请重新点击播放',410)
  folder=Path(r['folder']);file=folder/name
  if not file.is_file():raise Problem('播放资源不存在',404)
  track_file=folder/'track.json'
  if track_file.is_file():
   meta=json.loads(track_file.read_text())
  else:
   with self.studio.connect() as c:row=c.execute('SELECT meta FROM custom_free_contents WHERE content_id=?',(r['content_id'],)).fetchone()
   meta=json.loads(row['meta']) if row and row['meta'] else {}
  record=meta.get('audio' if name=='audio.mp3' else 'action')
  if record and record.get('sha256') and hashlib.sha256(file.read_bytes()).hexdigest()!=record['sha256']:raise Problem('播放资源校验失败',409)
  return file,'audio/mpeg' if name=='audio.mp3' else 'application/octet-stream'
