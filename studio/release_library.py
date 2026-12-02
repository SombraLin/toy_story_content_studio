"""Immutable content inventory and live recommendation pool, with legacy lookup."""
import json,re
from pathlib import Path

def peer_api():
 import os,sys
 sys.path.append(os.getenv('STUDIO_DEVICE_SERVICE_ROOT',str(Path(__file__).resolve().parents[2]/'aliyun_realtime_mock')))
 from realtime_mock.peer_greetings import read_pack,resolve,content_id
 return read_pack,resolve,content_id

def identity(manifest,script):
 _,_,legacy_id=peer_api();studio=manifest.get('studio',{})
 if manifest.get('kind')=='custom_content':
  main=script['main_role'];partner=studio.get('partner') or '';cid=studio['content_id']
  if not re.fullmatch(r'cp-[a-f0-9]{32}',cid):raise ValueError('Invalid content ID')
  return studio['source'],partner,cid,f"custom/{script['performance_mode']}/{main}/{partner or 'solo'}"+("/greeting" if script.get('purpose')=='greeting' else "")
 opener=script['opener']
 main,number=opener['performance'].split(':');partner=studio.get('partner') or next(r for r in script['roles'] if r!=main)
 source=f'{main}-action-{int(number):02d}';cid=studio.get('content_id') or legacy_id(opener,partner)
 if not re.fullmatch(r'cp-[a-f0-9]{32}',cid):raise ValueError('Invalid content ID')
 return source,partner,cid,f"{main}/{partner}/{opener['action_sha256']}"

def registry(root):
 path=root/'latest.json'
 return json.loads(path.read_text()) if path.exists() else {'schema_version':1,'entries':{}}

def inventory(root):
 read_pack,_,_=peer_api();pool=registry(root);active={(e['version'],e['script_id']) for e in pool['entries'].values()};result=[];errors=[]
 for path in sorted(root.glob('v*/manifest.json'),reverse=True):
  try:
   manifest=json.loads(path.read_text())
   if not manifest.get('studio'):continue
   version=manifest['version'];read_pack(root,version)
   for script in manifest['scripts']:
    if f"{version}:{int(script['id'][-2:])}" in pool.get('deleted',{}):continue
    sid=int(script['id'][-2:]);source,partner,cid,_=identity(manifest,script)
    lines=[{k:line.get(k) for k in ('index','speaker_id','emotion','text','audio_duration_ms','normalization','action_diagnostics','sync_group','start_offset_ms')} for line in script['lines']]
    result.append({'version':version,'script_id':sid,'content_id':cid,'source':source,'partner':partner,'title':script.get('title') or source+' × '+partner,'model':manifest.get('model'),'enabled':(version,sid) in active,'created':None,'published_at':pool.get('publication_times',{}).get(f'{version}:{sid}'),'fingerprint':manifest['studio'].get('publication_fingerprint'),'lines':lines,'custom_work_id':manifest.get('studio',{}).get('custom_work_id'),'purpose':script.get('purpose','content'),'creation_mode':script.get('creation_mode','native'),'variant_id':script.get('variant_id'),'premise':script.get('premise',''),'creative_intent':script.get('creative_intent',''),'performance_mode':script.get('performance_mode','pair'),'main_role':script.get('main_role',source.split('-')[0]),'timing_mode':script.get('timing_mode','serial'),'original_text':script.get('opener',{}).get('already_played_text','') or script.get('opener',{}).get('already_played_description','')})
  except (OSError,ValueError,KeyError,TypeError,StopIteration) as exc:errors.append({'version':path.parent.name,'error':str(exc)[:120]})
 return {'contents':sorted(result,key=lambda x:x['version'],reverse=True),'errors':errors}

def update_pool(root,version,sid,enabled,published_at=None,*,pool_override=None):
 if type(version)!=int or not 50002<=version<=65535 or type(sid)!=int or not 1<=sid<=32 or type(enabled)!=bool:raise ValueError('无效内容或上下架状态')
 read_pack,resolve,_=peer_api();_,scripts=read_pack(root,version)
 if enabled and f'{version}:{sid}' in registry(root).get('deleted',{}):raise ValueError('内容已删除，不能重新上架此版本')
 if sid not in scripts:raise ValueError('内容不存在')
 manifest=json.loads((root/f'v{version}/manifest.json').read_text());script=next(s for s in manifest['scripts'] if s['id']==f'wb_greeting_{sid:02d}')
 source,partner,cid,key=identity(manifest,script)
 if enabled:
  from realtime_mock.peer_greetings import full_script
  full_script(root,version,sid)
  for line in script['lines']:
   for asset in (line,line['action']):resolve(root,f"v{version}/"+asset['file'])
 pool=registry(root) if pool_override is None else pool_override;entries=pool['entries'];previous=entries.get(key)
 times=pool.setdefault('publication_times',{});time_key=f'{version}:{sid}'
 if published_at is not None:times.setdefault(time_key,float(published_at))
 stamp=times.get(time_key) or next((e.get('published_at') for e in entries.values() if e['version']==version and e['script_id']==sid and e.get('published_at')),None)
 if previous:
  old=json.loads((root/f"v{previous['version']}/manifest.json").read_text());oldscript=next(s for s in old['scripts'] if s['id']==f"wb_greeting_{previous['script_id']:02d}")
  _,_,oldcid,_=identity(old,oldscript);entries.setdefault(key+'/'+oldcid,dict(previous))
 for k,e in list(entries.items()):
  if (e['version'],e['script_id'])==(version,sid):del entries[k]
 if enabled:entries[key+'/'+cid]={**script.get('opener',{}),'source':source,'partner':partner,'version':version,'script_id':sid,'content_id':cid,**({'published_at':stamp} if stamp is not None else {})}
 candidates=[e for k,e in entries.items() if k.startswith(key+'/') and json.loads((root/f"v{e['version']}/manifest.json").read_text()).get('schema_version',1)==1]
 if candidates:entries[key]=max(candidates,key=lambda e:(e.get('published_at',0),e['version']))
 else:entries.pop(key,None)
 bindings_path=root/'device-bindings.json';bindings=json.loads(bindings_path.read_text()) if bindings_path.exists() else {'schema_version':1,'bindings':{}}
 from .native_registry import LEGACY
 legacy=LEGACY.get((source,partner))
 if legacy:
  alias=f'50001:{legacy}'
  if key in entries:bindings['bindings'][alias]={k:entries[key][k] for k in ('version','script_id')}
  else:bindings['bindings'].pop(alias,None)
 return pool,bindings,{'version':version,'script_id':sid,'content_id':cid,'enabled':enabled,'published_at':stamp}
