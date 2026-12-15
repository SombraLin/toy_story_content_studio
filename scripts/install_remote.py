#!/usr/bin/env python3
"""Run as root on the authorized server. Does not call a model or touch robot services."""
import csv,grp,hashlib,json,os,pwd,shutil,sqlite3,subprocess,sys,tarfile,time,urllib.request
from pathlib import Path
archive=Path(sys.argv[1]);access=Path(sys.argv[2]);base=Path('/opt/toy_story_content_studio')
secrets_dir=None
if '--secrets-dir' in sys.argv:
 idx=sys.argv.index('--secrets-dir')
 if idx+1<len(sys.argv):secrets_dir=Path(sys.argv[idx+1])
def ensure_no_active_jobs():
 db=Path('/var/lib/toy_story_content_studio/studio.sqlite3')
 if db.exists():
  with sqlite3.connect('file:'+str(db)+'?mode=ro',uri=True) as c:
   tables={r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
   for table in ['jobs','speech','publications','batches','custom_works','custom_groups','audiobook_imports']:
    if table in tables and c.execute("SELECT COUNT(*) FROM "+table+" WHERE status IN ('generating','building','publishing','preparing')").fetchone()[0]:raise RuntimeError('Active content jobs; wait for completion before deploying')
def ensure_no_private_jobs():
 db=Path('/var/lib/toy_story_content_studio/app-private/studio.sqlite3')
 if not db.exists():return
 with sqlite3.connect('file:'+str(db)+'?mode=ro',uri=True) as c:
  tables={r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
  if 'app_contents' in tables and c.execute("SELECT COUNT(*) FROM app_contents WHERE status NOT IN ('ready','failed','draft')").fetchone()[0]:raise RuntimeError('Active private creation jobs; wait before deploying')
  if 'app_activations' in tables and c.execute("SELECT COUNT(*) FROM app_activations WHERE (state='pending_device' AND created>?) OR (state NOT IN ('pending_device','completed','failed','cancelled','expired') AND created+COALESCE(json_extract(data,'$.ttl_seconds'),900)>?)",(time.time()-60,time.time())).fetchone()[0]:raise RuntimeError('Active private playback; wait before deploying')
ensure_no_active_jobs()
ensure_no_private_jobs()
subprocess.run(['id','toy-content'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode==0 or subprocess.run(['useradd','--system','--no-create-home','--shell','/usr/sbin/nologin','toy-content'],check=True)
uid=pwd.getpwnam('toy-content').pw_uid;gid=grp.getgrnam('toy-content').gr_gid
secret=Path('/etc/toy_story_content_studio');secret.mkdir(mode=0o750,exist_ok=True);os.chmod(secret,0o750);os.chown(secret,0,gid)
data=Path('/var/lib/toy_story_content_studio');data.mkdir(mode=0o750,exist_ok=True);os.chmod(data,0o750);os.chown(data,uid,gid)
# Create runtime audio parents with the same identity as the systemd service.
for folder in (data/'app-private', data/'app-private/dialogue'):
 folder.mkdir(mode=0o700,exist_ok=True);os.chown(folder,uid,gid);os.chmod(folder,0o700)
def install_secret_file(src,dst):
 temp=dst.with_suffix('.pending');shutil.copyfile(src,temp);os.chmod(temp,0o640);os.chown(temp,0,gid);os.replace(temp,dst)
if secrets_dir and secrets_dir.is_dir():
 for fname in ('access-code','qwen.json','volc.json','oss.json'):
  src=secrets_dir/fname
  if src.is_file():install_secret_file(src,secret/fname)
code=secret/'access-code'
if not code.exists() and access.is_file():install_secret_file(access,code)
if code.exists():os.chmod(code,0o640);os.chown(code,0,gid)
config=secret/'qwen.json'
if not config.exists():
 with open('/opt/aliyun_realtime_dual/aliyun_apikey.csv',encoding='utf-8-sig',newline='') as f:rows=list(csv.reader(f))
 v={r[0].strip():r[1].strip() for r in rows[1:] if len(r)>=2}
 if not v.get('apiKey'):raise ValueError('Existing Qwen key is not configured')
 cfg={'api_key':v['apiKey'],'base_url':v.get('openAiCompatible') or 'https://dashscope.aliyuncs.com/compatible-mode/v1'}
 if not cfg['base_url'].startswith('https://'):raise ValueError('Qwen endpoint must use HTTPS')
 config.write_text(json.dumps(cfg));os.chmod(config,0o640);os.chown(config,0,gid)
# Backfill the existing workspace binding without replacing administrator keys/endpoints.
cfg=json.loads(config.read_text())
if not cfg.get('workspace_id') and Path('/opt/aliyun_realtime_dual/aliyun_apikey.csv').is_file():
 with open('/opt/aliyun_realtime_dual/aliyun_apikey.csv',encoding='utf-8-sig',newline='') as f:rows=list(csv.reader(f))
 v={r[0].strip():r[1].strip() for r in rows[1:] if len(r)>=2}
 if v.get('workspaceId'):
  cfg['workspace_id']=v['workspaceId']
  cfg.setdefault('ws_url','wss://'+v['workspaceId']+'.cn-beijing.maas.aliyuncs.com/api-ws/v1/inference')
  temporary=config.with_suffix('.pending');temporary.write_text(json.dumps(cfg));os.chmod(temporary,0o640);os.chown(temporary,0,gid);os.replace(temporary,config)
volc_config=secret/'volc.json'
if len(sys.argv)>3 and sys.argv[3]!='--secrets-dir' and Path(sys.argv[3]).is_file():
 incoming=json.loads(Path(sys.argv[3]).read_text())
 from urllib.parse import urlsplit
 if not incoming.get('api_key') or urlsplit(incoming.get('endpoint','')).hostname!='openspeech.bytedance.com':raise ValueError('Invalid authorized Volc configuration')
 if not volc_config.exists():
  temp=volc_config.with_suffix('.pending');temp.write_text(json.dumps(incoming));os.chmod(temp,0o640);os.chown(temp,0,gid);os.replace(temp,volc_config)
with tarfile.open(archive) as tar:
 manifest=json.load(tar.extractfile('release-manifest.json'));release=base/'releases'/manifest['release_id']
 if not release.exists():
  release.mkdir(parents=True)
  for m in tar.getmembers():
   if not m.isfile() or not (release/m.name).resolve().is_relative_to(release.resolve()):raise ValueError('Invalid release archive')
   tar.extract(m,release)
for name,digest in manifest['files'].items():
 if hashlib.sha256((release/name).read_bytes()).hexdigest()!=digest:raise ValueError('Release hash mismatch')
for p in release.rglob('*'):p.chmod(0o755 if p.is_dir() else 0o644)
base.chmod(0o755);(base/'releases').chmod(0o755);release.chmod(0o755)
old_umask=os.umask(0o022)
try:
 venv=base/'venv'
 if not (venv/'bin/pip').exists():
  if venv.exists():shutil.rmtree(venv)
  subprocess.run(['python3','-m','venv',str(venv)],check=True)
 subprocess.run([str(venv/'bin/pip'),'install','--disable-pip-version-check','--quiet','-r',str(release/'requirements.txt')],check=True,timeout=120)
 subprocess.run(['chmod','-R','a+rX',str(venv)],check=True)
finally:
 os.umask(old_umask)
if not shutil.which('ffprobe'):raise RuntimeError('ffprobe is required for TTS validation')
ensure_no_active_jobs()
ensure_no_private_jobs()
current=base/'current';old=current.resolve() if current.exists() else None
backup=base/'backups'/time.strftime('%Y%m%dT%H%M%SZ',time.gmtime());backup.mkdir(parents=True)
site=Path('/etc/nginx/sites-available/default');snippet=Path('/etc/nginx/snippets/toy-story-content-studio.conf');unit=Path('/etc/systemd/system/toy-story-content-studio.service');publisher_unit=Path('/etc/systemd/system/toy-story-content-publisher.service')
for p in [site,snippet,unit,publisher_unit]:
 if p.exists():shutil.copy2(p,backup/p.name)
try:
 tmp=base/'next';tmp.unlink(missing_ok=True);tmp.symlink_to(release);os.replace(tmp,current)
 shutil.copy2(release/'deploy/toy-story-content-studio.service',unit)
 shutil.copy2(release/'deploy/toy-story-content-publisher.service',publisher_unit)
 import re
 snippet.parent.mkdir(parents=True,exist_ok=True)
 shutil.copy2(release/'deploy/nginx.conf',snippet)
 include='include /etc/nginx/snippets/toy-story-content-studio.conf;'
 if site.exists():
  content=site.read_text()
  if include not in content:
   updated,replaced=re.subn(r'^([ \t]*server_name[ \t]+_;[ \t]*)$',lambda m:m.group(1)+'\n\t'+include,content,count=1,flags=re.M)
   if replaced!=1:
    updated,replaced=re.subn(r'^([ \t]*listen[ \t]+80[^;]*;[ \t]*)$',lambda m:m.group(1)+'\n\t'+include,content,count=1,flags=re.M)
   if replaced!=1:raise ValueError('Nginx configuration requires a reviewed insertion point')
   site.write_text(updated)
 else:
  site.parent.mkdir(parents=True,exist_ok=True)
  site.write_text(f'server {{\n\tlisten 80 default_server;\n\tserver_name _;\n\t{include}\n}}\n')
  enabled=Path('/etc/nginx/sites-enabled/default')
  if not enabled.exists():
   enabled.parent.mkdir(parents=True,exist_ok=True)
   enabled.symlink_to(site)
 subprocess.run(['nginx','-t'],check=True)
 subprocess.run(['systemctl','daemon-reload'],check=True);subprocess.run(['systemctl','enable','--now','toy-story-content-studio.service'],check=True)
 subprocess.run(['systemctl','enable','toy-story-content-publisher.service'],check=True)
 subprocess.run(['systemctl','restart','toy-story-content-publisher.service'],check=True)
 subprocess.run(['systemctl','restart','toy-story-content-studio.service'],check=True)
 for attempt in range(20):
  try:
   with urllib.request.urlopen('http://127.0.0.1:19790/api/health',timeout=2) as response:assert json.load(response)['ok']
   break
  except Exception:
   if attempt==19:raise
   time.sleep(.5)
 subprocess.run(['systemctl','reload','nginx'],check=True)
except Exception:
 for p in [site,snippet,unit,publisher_unit]:
  saved=backup/p.name
  if saved.exists():shutil.copy2(saved,p)
  elif p!=site:p.unlink(missing_ok=True)
 if old:
  tmp=base/'next';tmp.unlink(missing_ok=True);tmp.symlink_to(old);os.replace(tmp,current)
  subprocess.run(['systemctl','daemon-reload'])
  subprocess.run(['systemctl','restart' if (backup/publisher_unit.name).exists() else 'stop','toy-story-content-publisher.service'])
  subprocess.run(['systemctl','restart','toy-story-content-studio.service'])
 else:subprocess.run(['systemctl','stop','toy-story-content-studio.service'])
 raise
print(json.dumps({'release_id':manifest['release_id'],'verified_files':len(manifest['files']),'url':'http://182.92.117.29/toy-studio/','backup':str(backup),'automatic_generation':False}))
