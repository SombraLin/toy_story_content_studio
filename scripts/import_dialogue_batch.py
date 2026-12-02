#!/usr/bin/env python3
"""Validate an offline batch; execute only with an explicit synthesis allowlist.

Run on the studio host as root for its existing access-code file. All production
writes/generation use authenticated studio APIs. Checkpoints prevent reimporting
changed drafts or repeating successful publication after a worker interruption.
"""
import argparse,concurrent.futures,fcntl,hashlib,http.cookiejar,json,os,pwd,sqlite3,sys,tempfile,time,urllib.error,urllib.request,uuid
from pathlib import Path
from urllib.parse import urlencode
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from studio.core import Studio
from studio.native_registry import original
MODEL='qwen-audio-3.1-tts-flash'

def digest(value):return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True).encode()).hexdigest()
def load_entries(paths):
 rows=[];seen=set()
 with tempfile.TemporaryDirectory() as tmp:
  studio=Studio(tmp)
  for path in paths:
   data=json.loads(path.read_text())
   if data.get('schema_version')!=1 or not isinstance(data.get('entries'),list):raise ValueError('Invalid batch schema')
   for item in data['entries']:
    source,partner=item['source'],item['partner'];original(source,partner)
    clean=studio.validate(item,source,partner,generated=False)
    if any(not l['text'] or len(l['text'])<6 for l in clean['lines']):raise ValueError('Incomplete dialogue')
    key=source+'/'+partner
    if key in seen:raise ValueError('Duplicate opener/partner in this import; split variants into separate batches')
    seen.add(key);rows.append({'key':key,'source':source,'partner':partner,'data':clean,'input_sha256':digest(item),'file':path.name,'variant_id':item.get('variant_id')})
 return rows

class Client:
 def __init__(self):
  jar=http.cookiejar.CookieJar();self.http=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
  self.call('/api/login',{'code':Path('/etc/toy_story_content_studio/access-code').read_text().strip()})
 def call(self,path,data=None):
  req=urllib.request.Request('http://127.0.0.1/toy-studio'+path,data=json.dumps(data,ensure_ascii=False).encode() if data is not None else None,headers={'Content-Type':'application/json','X-Studio-Request':'1'})
  try:
   with self.http.open(req,timeout=230) as response:return json.load(response)
  except urllib.error.HTTPError as exc:
   try:message=json.load(exc).get('error','Request failed')
   except Exception:message='Request failed'
   raise RuntimeError(f'HTTP {exc.code}: {message}') from None

def backup_database(folder):
 target=folder/'studio-before.sqlite3'
 if target.exists():return
 user=pwd.getpwnam('toy-content');os.chown(folder,user.pw_uid,user.pw_gid)
 uid=os.geteuid()
 try:
  os.seteuid(user.pw_uid)
  source=sqlite3.connect('file:/var/lib/toy_story_content_studio/studio.sqlite3?mode=ro',uri=True)
  try:
   with sqlite3.connect(target) as output:source.backup(output)
  finally:source.close()
 finally:os.seteuid(uid)
 target.chmod(0o600)

def main():
 parser=argparse.ArgumentParser();parser.add_argument('files',nargs='+',type=Path);parser.add_argument('--output',required=True,type=Path);parser.add_argument('--execute',action='store_true');parser.add_argument('--synthesize-partners',nargs='+',default=[]);args=parser.parse_args()
 rows=load_entries(args.files);plan_hash=digest(rows);allow=set(args.synthesize_partners)
 if not allow.issubset({'woody','jessie','rex','alien','lotso'}):raise ValueError('Invalid synthesis allowlist')
 print(json.dumps({'validated':len(rows),'synthesize_and_publish':sum(r['partner'] in allow for r in rows),'draft_only':sum(r['partner'] not in allow for r in rows),'model':MODEL},ensure_ascii=False),flush=True)
 if not args.execute:return
 folder=args.output;folder.mkdir(parents=True,exist_ok=True);lock=(folder/'worker.lock').open('w');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
 checkpoint=folder/'progress.json';state=json.loads(checkpoint.read_text()) if checkpoint.exists() else {'plan_sha256':plan_hash,'entries':{},'started':time.time(),'status':'running'}
 if state['plan_sha256']!=plan_hash:raise RuntimeError('Cannot resume with changed input files')
 state.update(status='running',allowlist=sorted(allow))
 def save():
  state['updated']=time.time();p=checkpoint.with_suffix('.pending');p.write_text(json.dumps(state,ensure_ascii=False,indent=2));p.chmod(0o600);p.replace(checkpoint)
 def log(row,message):print(row['key'],message,flush=True)
 save();backup_database(folder);client=Client()
 catalog=client.call('/api/catalog');profile=next(m for m in catalog['tts_models'] if m['id']==MODEL)
 if not ({'buzz'}|allow).issubset(set(profile['role_ids'])):raise RuntimeError('Qwen voices not bound for allowed roles')
 # Import every entry, including expressly paused partners. Never synthesize them.
 for row in rows:
  item=state['entries'].setdefault(row['key'],{'source':row['source'],'partner':row['partner'],'input_sha256':row['input_sha256']})
  if item.get('revision'):continue
  draft=client.call('/api/workspace?'+urlencode({'source':row['source'],'partner':row['partner']}))['draft']
  if {k:draft.get(k) for k in ('title','premise','instructions','lines')}==row['data']:result=draft
  else:result=client.call('/api/draft',{'source':row['source'],'partner':row['partner'],'revision':draft['revision'],'data':row['data']})['draft']
  item.update(revision=result['revision'],status='imported' if row['partner'] in allow else 'paused_by_user');save()
 with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
  for row in rows:
   item=state['entries'][row['key']]
   if row['partner'] not in allow or item.get('status')=='published':continue
   try:
    current=client.call('/api/workspace?'+urlencode({'source':row['source'],'partner':row['partner']}))['draft']
    if current['revision']!=item['revision']:raise RuntimeError('Draft changed after import; not overwritten')
    item.update(status='synthesizing',error=None);save();log(row,'synthesizing')
    def synthesize(index):
     return client.call('/api/tts',{'source':row['source'],'partner':row['partner'],'index':index,'model':MODEL,'rate':1.0,'revision':item['revision'],'request_id':str(uuid.uuid4())})
    audio=[]
    for indices in ((1,2),(3,4)):
     futures=[executor.submit(synthesize,index) for index in indices]
     results=[];errors=[]
     for future in futures:
      try:results.append(future.result())
      except Exception as exc:errors.append(str(exc))
     audio.extend(results)
     if errors:raise RuntimeError('; '.join(errors))
    item['audio']=[{k:a.get(k) for k in ('speaker_id','fingerprint','sha256','duration_ms','model','voice','cached')} for a in audio]
    if any(a['duration_ms']>30000 for a in audio):raise RuntimeError('Audio exceeds 30-second action budget; not published')
    item['status']='publishing';save();log(row,'publishing')
    request_id=item.setdefault('publication_request_id',str(uuid.uuid4()));save()
    publication=client.call('/api/publish',{'source':row['source'],'partner':row['partner'],'revision':item['revision'],'model':MODEL,'rate':1.0,'request_id':request_id})
    item.update(status='published',publication=publication,finished=time.time());log(row,'published v'+str(publication['version']))
   except Exception as exc:item.update(status='failed',error=str(exc));log(row,'FAILED: '+str(exc))
   save()
 state['status']='completed' if all(i['status'] in ('published','paused_by_user') for i in state['entries'].values()) else 'needs_attention';state['finished']=time.time();save()
 print(json.dumps({'status':state['status'],'published':sum(i['status']=='published' for i in state['entries'].values()),'paused':sum(i['status']=='paused_by_user' for i in state['entries'].values()),'failed':sum(i['status']=='failed' for i in state['entries'].values())}),flush=True)
if __name__=='__main__':main()
