"""Published catalog and URL playback for the App free-content tab."""
import hashlib,json,os,re,secrets,shutil,tempfile,threading,time
from pathlib import Path
from .core import ROOT,Problem
from .app_content import serial,fail
from .release_library import inventory,peer_api
from .content_tracks import chapter_actions,compose_role_audio,frames,milliseconds,motion_track,pcm_duration

ALIASES={'HD-O-WJZDY5':'MINI-WOODY','BSGN-O-WJZDY5':'MINI-BUZZ'}
ROLES={'MINI-'+r.upper():r for r in ('woody','buzz','jessie','rex','alien','lotso')}
def doll(value):
 value=str(value or '').strip().upper();return ALIASES.get(value,value)

class FreeContent:
 def __init__(self,studio,app):
  self.studio=studio;self.app=app;self.directory=studio.data_dir/'free-content';self.directory.mkdir(exist_ok=True);self.lock=threading.RLock()
  self.peer=Path(os.getenv('STUDIO_DEVICE_SERVICE_ROOT',ROOT.parent/'aliyun_realtime_mock'))
  self.public_base=os.getenv('STUDIO_PUBLIC_BASE_URL','http://182.92.117.29/toy-studio/').rstrip('/')
  with studio.connect() as c:
   c.execute('CREATE TABLE IF NOT EXISTS free_playbacks(token TEXT PRIMARY KEY,owner TEXT,sn TEXT,content_id TEXT,folder TEXT,expires REAL)')
   c.execute('CREATE TABLE IF NOT EXISTS custom_free_contents(content_id TEXT PRIMARY KEY,work_id TEXT,doll_id TEXT,title TEXT,duration_ms INTEGER,enabled INTEGER,folder TEXT,meta TEXT,created REAL,published_at REAL)')
 def catalog(self,doll_id):
  doll_id=doll(doll_id);role=ROLES.get(doll_id)
  if not role:return []
  books=[{'content_id':b['content_id'],'title':b['title'],'content_type':'audiobook','doll_id':doll_id,'duration_ms':b['duration_ms']} for b in self.app.audiobooks.app_listing('',doll_id)]
  with self.studio.connect() as c:
   custom_rows=[{'content_id':r['content_id'],'title':r['title'],'content_type':'role_content','doll_id':doll_id,'duration_ms':r['duration_ms']} for r in c.execute('SELECT content_id,title,duration_ms FROM custom_free_contents WHERE doll_id=? AND enabled=1 ORDER BY published_at DESC,content_id',(doll_id,))]
  try:releases=inventory(self.peer/'assets/peer-greetings')['contents']
  except (OSError,ValueError,KeyError):raise Problem('已发布内容目录暂不可用',503) from None
  seen={r['content_id'] for r in books+custom_rows};rows=[]
  for r in releases:
   if not r['enabled'] or r['performance_mode']!='solo' or r['main_role']!=role or r['purpose']!='content' or r['content_id'] in seen:continue
   seen.add(r['content_id']);id=f'rc_{r["version"]}_{r["script_id"]}'
   rows.append({'content_id':id,'title':r['title'],'content_type':'role_content','doll_id':doll_id,'duration_ms':None,'version':r['version'],'script_id':r['script_id']})
  return books+custom_rows+rows
 def listing(self,doll_id):return {'contents':self.catalog(doll_id),'doll_id':doll(doll_id)}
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
     original=self.app.audiobooks.asset(item['content_id'],'chapter.mp3');shutil.copyfile(original,stage/'audio.mp3');duration=data['chapter']['durationMs'];raw,diagnostics=chapter_actions(data,source,pose)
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
 def playback(self,owner,headers,id,body):
  if set(body)!={'device'}:fail('INVALID_ARGUMENT','播放仅接受 device')
  device=body['device']
  if not isinstance(device,dict):fail('INVALID_ARGUMENT','device 须为对象')
  member=self.app.member({**device,'doll_id':doll(device.get('doll_id'))});self.app.accounts.owns(headers,[member['sn']])
  item=next((r for r in self.catalog(member['doll_id']) if r['content_id']==id),None)
  if item is None:fail('CONTENT_NOT_FOUND','当前玩偶没有这项已发布内容',404)
  try:folder,meta=self.material(item)
  except (ValueError,KeyError,OSError) as e:raise Problem('播放资源准备失败：'+str(e)[:180],422) from None
  token=secrets.token_urlsafe(24);expires=time.time()+max(900,meta['duration_ms']/1000+600)
  with self.studio.connect() as c:
   c.execute('DELETE FROM free_playbacks WHERE expires<?',(time.time(),));c.execute('INSERT INTO free_playbacks VALUES(?,?,?,?,?,?)',(token,owner,member['sn'],id,str(folder),expires))
  base=self.public_base+'/api/v1/free-playbacks/'+token
  arguments={'audio_url':base+'/audio.mp3','action_url':base+'/motion.sh'}
  if any(len(url.encode())>=256 for url in arguments.values()):raise Problem('播放链接超过设备地址预算',422)
  return {'content_id':id,'title':item['title'],'duration_ms':meta['duration_ms'],'doll_id':member['doll_id'],'device_sn':member['sn'],**arguments,'expires_at':expires,'tool':{'name':'action_play','arguments':arguments}}
 def asset(self,token,name):
  if not re.fullmatch(r'[A-Za-z0-9_-]{32}',token) or name not in ('audio.mp3','motion.sh'):raise Problem('播放资源不存在',404)
  with self.studio.connect() as c:r=c.execute('SELECT folder,expires FROM free_playbacks WHERE token=?',(token,)).fetchone()
  if not r or r['expires']<time.time():raise Problem('播放链接已过期，请重新点击播放',410)
  folder=Path(r['folder']);meta=json.loads((folder/'track.json').read_text());record=meta['audio' if name=='audio.mp3' else 'action'];file=folder/name
  if hashlib.sha256(file.read_bytes()).hexdigest()!=record['sha256']:raise Problem('播放资源校验失败',409)
  return file,'audio/mpeg' if name=='audio.mp3' else 'application/octet-stream'
