#!/usr/bin/env python3
"""Local-only privileged commit of validated, immutable studio device assets."""
import fcntl
import datetime,time,hashlib,importlib.util,json,os,pwd,shutil,socketserver,sqlite3,sys,tempfile,uuid
from pathlib import Path
PEER=Path('/opt/aliyun_realtime_dual');DATA=Path('/var/lib/toy_story_content_studio')
sys.path.append(str(PEER))
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from realtime_mock.peer_greetings import read_pack,resolve
from studio.native_registry import LEGACY,opener,lookup_key,script_id
from studio.release_library import inventory,update_pool,identity
def atomic(path,raw):
 with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:f.write(raw);temp=Path(f.name)
 temp.chmod(0o644);os.replace(temp,path)
def read_state(data,source,partner,job_id,batch_entry_id=None,custom_work_id=None):
 # SQLite may create WAL/SHM files even for a read connection. Open as the
 # studio user so a privileged publisher cannot make the web database unwritable.
 original=os.geteuid()
 if original==0:os.seteuid(pwd.getpwnam('toy-content').pw_uid)
 try:
  db=sqlite3.connect('file:'+str(data/'studio.sqlite3')+'?mode=ro',uri=True,timeout=15)
  try:
   db.execute('BEGIN')
   if custom_work_id:
    entry=db.execute('SELECT revision,data,status,job_id FROM custom_works WHERE id=?',(custom_work_id,)).fetchone()
    if not entry or entry[2]!='publishing' or entry[3]!=job_id or source!='custom-'+custom_work_id:raise ValueError('自定义作品未确认发布')
    current=entry[:2]
   elif batch_entry_id:
    if str(uuid.UUID(batch_entry_id))!=batch_entry_id:raise ValueError('无效批次条目标识')
    entry=db.execute('SELECT source,partner,data,status,publication_id FROM batch_entries WHERE id=?',(batch_entry_id,)).fetchone()
    if not entry or entry[0]!=source or entry[1]!=partner or entry[3]!='publishing' or entry[4]!=job_id:raise ValueError('批次条目尚未确认发布')
    current=(1,entry[2])
   else:current=db.execute('SELECT revision,data FROM drafts WHERE source=? AND partner=?',(source,partner)).fetchone()
   return current,db.execute('SELECT status,fingerprint FROM publications WHERE id=?',(job_id,)).fetchone()
  finally:db.close()
 finally:
  if original==0:os.seteuid(original)
def commit(job_id,peer=PEER,data=DATA):
 if str(uuid.UUID(job_id))!=job_id:raise ValueError('无效发布标识')
 root=peer/'assets/peer-greetings';job=data/'publication-jobs'/job_id
 if job.is_symlink() or job.resolve().parent!=(data/'publication-jobs').resolve():raise ValueError('无效发布路径')
 packs=list((job/'pack').glob('v*'))
 if len(packs)!=1 or packs[0].is_symlink():raise ValueError('发布素材包不完整')
 version=int(packs[0].name[1:])
 if not 50004<=version<=65535:raise ValueError('发布版本无效')
 raw=(packs[0]/'manifest.json').read_bytes()
 if len(raw)>65536:raise ValueError('发布清单超出预算')
 manifest=json.loads(raw);studio=manifest['studio'];custom=studio.get('custom_work_id');sid=1 if custom else script_id(studio['source'],studio['partner'])
 _,scripts=read_pack(job/'pack',version)
 if set(scripts)!={sid} or (not custom and len(scripts[sid]['lines'])!=4):raise ValueError('设备不支持此发布入口')
 expected=None if custom else opener(studio['source'],studio['partner']);script=manifest['scripts'][0]
 if not custom and script['opener']!=expected:
  # Existing immutable publications remain valid for their exact legacy identity.
  legacy=LEGACY.get((studio['source'],studio['partner']))
  before=json.loads((root/'v50001/manifest.json').read_text())
  old=next((s for s in before['scripts'] if s['id']==f'wb_greeting_{legacy:02d}'),None) if legacy else None
  if not old or script['opener']!=old['opener']:raise ValueError('原声触发身份发生变化')
 files={'manifest.json':raw}
 for line in script['lines']:
  if line['playback_type']!='generated_url' or not line.get('normalization') or not line.get('action_diagnostics',{}).get('continuous'):raise ValueError('缺少响度处理或连续动作')
  for asset in (line,line['action']):
   _,path=resolve(job/'pack',f"v{version}/"+asset['file']);files[asset['file']]=path.read_bytes()
 current,task=read_state(data,studio['source'],studio['partner'],job_id,studio.get('batch_entry_id'),custom)
 if not current or current[0]!=studio['draft_revision'] or [{k:line[k] for k in ('speaker_id','text','emotion')} for line in json.loads(current[1])['lines']]!=[{k:line[k] for k in ('speaker_id','text','emotion')} for line in script.get('source_lines',script['lines'])]:raise ValueError('当前对白已变化，请重新发布')
 from studio.timing import schedule
 if schedule(json.loads(current[1]))!=schedule(script):raise ValueError('当前播放时序已变化')
 if script.get('source_lines'):
  source_lines=script['source_lines']
  if not custom or script.get('performance_mode')!='solo' or not script['lines'] or not script.get('soundtrack') or any(l['speaker_id']!=script['main_role'] for l in source_lines) or ''.join(l['text'] for l in script['lines'])!=''.join(l['text'] for l in source_lines) or any(l['speaker_id']!=script['main_role'] for l in script['lines']):raise ValueError('混音文案身份不匹配')
 if custom:
  saved=json.loads(current[1])
  if manifest.get('kind')!='custom_content' or script.get('purpose','content')!=saved.get('purpose','content') or script.get('main_role')!=saved['main_role'] or script.get('performance_mode')!=saved['performance_mode'] or studio['partner']!=(saved.get('partner') or ''):raise ValueError('自定义作品身份变化')
 if not task or task[0]!=('prepared' if studio.get('batch_entry_id') or custom else 'building') or task[1]!=studio['publication_fingerprint']:raise ValueError('发布任务已失效')
 bindings=json.loads((root/'device-bindings.json').read_text());legacy=LEGACY.get((studio['source'],studio['partner']));key=f'50001:{legacy}'
 registry_path=root/'latest.json';registry=json.loads(registry_path.read_text()) if registry_path.exists() else {'schema_version':1,'entries':{}}
 entry_key=__import__('studio.release_library',fromlist=['identity']).identity(manifest,script)[3] if custom else lookup_key(studio['source'],studio['partner']);old_binding=registry['entries'].get(entry_key) or (bindings['bindings'].get(key) if legacy else None)
 candidates=[entry for key_,entry in registry['entries'].items() if key_==entry_key or key_.startswith(entry_key+'/')]
 if old_binding:candidates.append(old_binding)
 new_engines=[l.get('action_diagnostics',{}).get('engine') for l in script['lines']]
 for binding in candidates:
  active=json.loads((root/f"v{binding['version']}/manifest.json").read_text())
  active_script=next((s for s in active.get('scripts',[]) if s.get('id')==script['id']),None)
  active_engines=[l.get('action_diagnostics',{}).get('engine') for l in active_script['lines']] if active_script else []
  if active.get('studio',{}).get('publication_fingerprint')==studio['publication_fingerprint'] and not (any(e=='woody_speech_v1' for e in new_engines) and active_engines!=new_engines):
   return {'version':binding['version'],'script_id':sid,'reused':True,'trigger':f"{studio['source']} 原声完整结束后续演",'published_at':datetime.datetime.now(datetime.timezone.utc).isoformat()}
 spec=importlib.util.spec_from_file_location('release_bundle',peer/'scripts/release_bundle.py');helper=importlib.util.module_from_spec(spec);spec.loader.exec_module(helper);helper.verify(peer)
 target=root/f'v{version}'
 if target.exists():
  if (target/'manifest.json').read_bytes()!=raw:raise ValueError('发布版本已被占用，请重新点击')
  read_pack(root,version)
  return {'version':version,'script_id':sid,'content_id':identity(manifest,script)[2],
          'reused':True,'enabled':any((e['version'],e['script_id'])==(version,sid) for e in registry['entries'].values()),
          'publication_target':'content_platform'}
 backup=peer/'backups'/('studio-publish-'+job_id);backup.mkdir(mode=0o700,parents=True)
 for p in (root/'device-bindings.json',peer/'release-manifest.json',registry_path):
  if p.exists():shutil.copyfile(p,backup/p.name)
 created=False
 try:
  with tempfile.TemporaryDirectory(prefix='.publish-',dir=root) as tmp:
   stage=Path(tmp)
   for name,content in files.items():p=stage/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(content);p.chmod(0o644)
   for p in stage.rglob('*'):
    if p.is_dir():p.chmod(0o755)
   stage.chmod(0o755);stage.rename(target);created=True
  # Studio publication enters the platform library. Only an explicit
  # set_enabled operation may expose it to users or replace legacy bindings.
  stamp=time.time();registry.setdefault('publication_times',{})[f'{version}:{sid}']=stamp
  pool_result={'version':version,'script_id':sid,'content_id':identity(manifest,script)[2],
               'enabled':False,'published_at':stamp,'publication_target':'content_platform'}
  atomic(registry_path,(json.dumps(registry,indent=2)+'\n').encode())
  managed=helper.managed(peer);digest=helper.digest(managed);release=json.loads((peer/'release-manifest.json').read_text());release.update(files=managed,content_sha256=digest,release_id='realtime-19780-'+datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+digest[:12]);atomic(peer/'release-manifest.json',(json.dumps(release,indent=2)+'\n').encode());helper.verify(peer)
  result={**pool_result,'version':version,'script_id':sid,'release_id':release['release_id'],'reused':False,'trigger':f"{studio['source']} 原声完整结束后续演",'published_at':datetime.datetime.now(datetime.timezone.utc).isoformat(),'lines':len(script['lines'])}
  (backup/'result.json').write_text(json.dumps(result));return result
 except Exception:
  if created:shutil.rmtree(target)
  for p in (root/'device-bindings.json',peer/'release-manifest.json',registry_path):
   if (backup/p.name).exists():atomic(p,(backup/p.name).read_bytes())
   elif p==registry_path:p.unlink(missing_ok=True)
  raise

def set_enabled(version,sid,enabled,peer=PEER,*,republish=False,data=DATA,delete=False):
 if type(delete) is not bool or (delete and (enabled is not False or republish)):raise ValueError('无效删除操作')
 if type(republish)!=bool or (republish and enabled is not True):raise ValueError('无效的重新发布操作')
 if republish:return republish_content(version,sid,peer,data)
 root=peer/'assets/peer-greetings'
 spec=importlib.util.spec_from_file_location('release_pool',peer/'scripts/release_bundle.py');helper=importlib.util.module_from_spec(spec);spec.loader.exec_module(helper);helper.verify(peer)
 pool,bindings,result=update_pool(root,version,sid,enabled)
 if delete:
  pool.setdefault('deleted',{})[f'{version}:{sid}']={'content_id':result['content_id'],'deleted_at':time.time()}
  result['deleted']=True
 paths=[root/'latest.json',root/'device-bindings.json',peer/'release-manifest.json'];saved={p:p.read_bytes() if p.exists() else None for p in paths}
 backup=peer/'backups'/('studio-pool-'+str(uuid.uuid4()));backup.mkdir(mode=0o700,parents=True)
 for p,raw in saved.items():
  if raw is not None:(backup/p.name).write_bytes(raw)
 try:
  atomic(paths[0],(json.dumps(pool,indent=2)+'\n').encode());atomic(paths[1],(json.dumps(bindings,indent=2)+'\n').encode())
  managed=helper.managed(peer);digest=helper.digest(managed);release=json.loads(saved[paths[2]])
  release.update(files=managed,content_sha256=digest,release_id='realtime-19780-'+datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+digest[:12])
  atomic(paths[2],(json.dumps(release,indent=2)+'\n').encode());helper.verify(peer)
  return result
 except Exception:
  for p,raw in saved.items():
   if raw is None:p.unlink(missing_ok=True)
   else:atomic(p,raw)
  raise

def version_status(peer=PEER,data=DATA,reserve=False):
 root=peer/'assets/peer-greetings';versions=[int(p.name[1:]) for p in root.glob('v*') if p.is_dir() and p.name[1:].isdigit()]
 counter=data/'reserved-publication-version.json'
 latest=max(versions+[50003]+([json.loads(counter.read_text())['last']] if counter.exists() else []))
 version=latest+1
 if version>65535:raise ValueError('发布版本预算已用完，请联系维护人员')
 if reserve:
  with tempfile.NamedTemporaryFile(dir=data,delete=False) as f:f.write(json.dumps({'last':version}).encode());temporary=Path(f.name)
  temporary.chmod(0o600);os.replace(temporary,counter)
 return {'peer_root':str(root),'next_version':version}

def republish_content(version,sid,peer=PEER,data=DATA):
 root=peer/'assets/peer-greetings'
 spec=importlib.util.spec_from_file_location('republish_bundle',peer/'scripts/release_bundle.py');helper=importlib.util.module_from_spec(spec);spec.loader.exec_module(helper);helper.verify(peer)
 # Validate the source and every referenced asset without changing its listing.
 update_pool(root,version,sid,True)
 source=root/f'v{version}';manifest=json.loads((source/'manifest.json').read_text())
 if len(manifest['scripts'])!=1:raise ValueError('重新发布仅支持工作台单作品素材包')
 script=manifest['scripts'][0];_,_,old_cid,_=identity(manifest,script)
 new_version=version_status(peer,data,reserve=True)['next_version'];target=root/f'v{new_version}'
 if target.exists():raise ValueError('发布版本已被占用，请重试')
 manifest['version']=new_version
 manifest['studio'].update(content_id='cp-'+uuid.uuid4().hex,republished_from={'version':version,'script_id':sid,'content_id':old_cid})
 paths=[root/'latest.json',root/'device-bindings.json',peer/'release-manifest.json'];saved={p:p.read_bytes() if p.exists() else None for p in paths}
 backup=peer/'backups'/('studio-republish-'+str(uuid.uuid4()));backup.mkdir(mode=0o700,parents=True)
 for p,raw in saved.items():
  if raw is not None:(backup/p.name).write_bytes(raw)
 created=False
 try:
  with tempfile.TemporaryDirectory(prefix='.republish-',dir=root) as tmp:
   stage=Path(tmp)/'pack';shutil.copytree(source,stage)
   (stage/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
   for p in stage.rglob('*'):p.chmod(0o755 if p.is_dir() else 0o644)
   stage.chmod(0o755);stage.rename(target);created=True
  pool=json.loads(saved[paths[0]])
  stamp=time.time();pool.setdefault('publication_times',{})[f'{new_version}:{sid}']=stamp
  result={'version':new_version,'script_id':sid,'content_id':identity(manifest,script)[2],
          'enabled':False,'published_at':stamp,'publication_target':'content_platform'}
  atomic(paths[0],(json.dumps(pool,indent=2)+'\n').encode())
  managed=helper.managed(peer);digest=helper.digest(managed);release=json.loads(saved[paths[2]])
  release.update(files=managed,content_sha256=digest,release_id='realtime-19780-'+datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+digest[:12])
  atomic(paths[2],(json.dumps(release,indent=2)+'\n').encode());helper.verify(peer)
  result.update(republished=True,previous_version=version,previous_content_id=old_cid)
  (backup/'result.json').write_text(json.dumps(result));return result
 except Exception:
  if created:shutil.rmtree(target)
  for p,raw in saved.items():
   if raw is None:p.unlink(missing_ok=True)
   else:atomic(p,raw)
  raise

def rename_release(version,sid,title,peer=PEER):
 title=str(title or '').strip()
 if not 1<=len(title)<=100:raise ValueError('标题须为 1～100 个字符')
 if type(version)!=int or not 50002<=version<=65535 or type(sid)!=int or not 1<=sid<=32:raise ValueError('无效内容标识')
 root=peer/'assets/peer-greetings';mpath=root/f'v{version}/manifest.json';rpath=peer/'release-manifest.json'
 if not mpath.is_file():raise ValueError('内容不存在')
 saved={p:p.read_bytes() if p.exists() else None for p in (mpath,rpath)}
 helper=None
 if saved[rpath] is not None:
  spec=importlib.util.spec_from_file_location('rename_bundle',peer/'scripts/release_bundle.py');helper=importlib.util.module_from_spec(spec);spec.loader.exec_module(helper);helper.verify(peer)
 try:
  manifest=json.loads(saved[mpath])
  script=next((s for s in manifest.get('scripts',[]) if s.get('id')==f'wb_greeting_{sid:02d}'),None)
  if not script:raise ValueError('内容不存在')
  script['title']=title
  atomic(mpath,(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n').encode())
  if helper is not None:
   managed=helper.managed(peer);digest=helper.digest(managed);release=json.loads(saved[rpath])
   release.update(files=managed,content_sha256=digest,release_id='realtime-19780-'+datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+digest[:12])
   atomic(rpath,(json.dumps(release,indent=2)+'\n').encode());helper.verify(peer)
  return {'channel':'peer','version':version,'script_id':sid,'content_id':identity(manifest,script)[2],'title':title}
 except Exception:
  for p,raw in saved.items():
   if raw is None:p.unlink(missing_ok=True)
   else:atomic(p,raw)
  raise

class Handler(socketserver.StreamRequestHandler):
 def handle(self):
  try:
   self.connection.settimeout(90);request=json.loads(self.rfile.readline(4096))
   with (PEER/'.content-release.lock').open('a') as guard:
    fcntl.flock(guard,fcntl.LOCK_EX)
    if request['operation']=='status':
     result=version_status(reserve=request.get('reserve') is True)
    elif request['operation']=='library':result=inventory(PEER/'assets/peer-greetings')
    elif request['operation']=='set_enabled':result=set_enabled(request['version'],request['script_id'],request['enabled'])
    elif request['operation']=='republish':result=set_enabled(request['version'],request['script_id'],True,republish=True)
    elif request['operation']=='delete':result=set_enabled(request['version'],request['script_id'],False,delete=True)
    elif request['operation']=='rename':result=rename_release(request['version'],request['script_id'],request['title'])
    elif request['operation']=='publish':result=commit(request['job_id'])
    else:raise ValueError('无效发布操作')
  except Exception as e:result={'error':str(e)[:220]}
  self.wfile.write(json.dumps(result,ensure_ascii=False).encode()+b'\n')
if __name__=='__main__':
 path=Path('/run/toy-studio-publisher/publish.sock');path.unlink(missing_ok=True)
 with socketserver.UnixStreamServer(str(path),Handler) as server:
  os.chmod(path,0o660);server.serve_forever()
