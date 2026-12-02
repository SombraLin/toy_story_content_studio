#!/usr/bin/env python3
"""Serve the independent studio. Never generates content on startup or GET."""
import hashlib,hmac,json,os,re,secrets,shutil,tempfile,time
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs,urlsplit
from studio.core import Studio,Problem,ROOT,EMOTIONS,provider_config,available_models
from studio.tts_markup import EMOTION_LABELS,RICH_TAGS,RICH_LABELS

class Server(ThreadingHTTPServer):
 daemon_threads=True
 def __init__(self,address,studio,access_code,cookie_path='/'):
  if len(access_code)<16:raise ValueError('Access code must contain at least 16 characters')
  from studio.publication import Publisher
  self.publisher=Publisher(studio)
  from studio.batches import Batches
  self.batches=Batches(studio,self.publisher)
  from studio.custom import Custom
  self.custom=Custom(studio,self.publisher)
  from studio.user_creation import UserCreation
  self.user_creation=UserCreation(studio,self.custom)
  from studio.app_content import AppContent
  self.app_content=AppContent(studio)
  from studio.music_library import MusicLibrary
  self.music_library=MusicLibrary(studio)
  from studio.custom_style_presets import CustomStylePresets
  self.custom_style_presets=CustomStylePresets(studio)
  from studio.free_content import FreeContent
  self.free_content=FreeContent(studio,self.app_content)
  from studio.ws_bridge import DebugMediaStore,WsBridge
  self.ws_bridge=WsBridge()
  self.debug_media=DebugMediaStore(studio.data_dir/'debug-media')
  self.studio=studio;self.access_code=access_code;self.secret=secrets.token_bytes(32);self.cookie_path=cookie_path;self.login_attempts={}
  super().__init__(address,Handler)
 def token(self):
  expires=str(int(time.time())+8*3600);sig=hmac.new(self.secret,expires.encode(),hashlib.sha256).hexdigest();return expires+'.'+sig
 def valid(self,token):
  try:
   exp,sig=token.split('.');return int(exp)>time.time() and hmac.compare_digest(sig,hmac.new(self.secret,exp.encode(),hashlib.sha256).hexdigest())
  except (ValueError,AttributeError):return False

class Handler(BaseHTTPRequestHandler):
 server_version='ToyStudio/1'
 def log_message(self,format,*args):pass
 def authenticated(self):
  try:c=SimpleCookie(self.headers.get('Cookie',''));return self.server.valid(c['studio_session'].value) if 'studio_session'in c else False
  except Exception:return False
 def headers_out(self,status,kind,size,extra=None):
  self.send_response(status);self.send_header('Content-Type',kind);self.send_header('Content-Length',str(size))
  self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff');self.send_header('Referrer-Policy','same-origin')
  self.send_header('Content-Security-Policy',"default-src 'self'; connect-src 'self' ws: wss:; script-src 'self'; style-src 'self'; img-src 'self' data:; media-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'")
  for k,v in (extra or {}).items():self.send_header(k,v)
  self.end_headers()
 def send_json(self,data,status=200,extra=None):
  raw=json.dumps(data,ensure_ascii=False).encode();self.headers_out(status,'application/json; charset=utf-8',len(raw),extra)
  if self.command!='HEAD':self.wfile.write(raw)
 def body(self,limit=65536):
  if self.headers.get('X-Studio-Request')!='1':raise Problem('缺少同源请求标识',403)
  origin=self.headers.get('Origin')
  if origin and urlsplit(origin).netloc!=self.headers.get('Host'):raise Problem('跨站请求被拒绝',403)
  if self.headers.get('Content-Type','').split(';')[0]!='application/json':raise Problem('请求须为 JSON',415)
  try:n=int(self.headers.get('Content-Length','0'))
  except ValueError:raise Problem('无效的请求长度')
  if not 0<n<=limit:raise Problem('请求正文超过预算',413)
  try:result=json.loads(self.rfile.read(n))
  except (ValueError,UnicodeDecodeError):raise Problem('JSON 格式错误')
  if not isinstance(result,dict):raise Problem('JSON 须为对象')
  return result
 def do_HEAD(self):self.do_GET()
 def do_GET(self):self.handle_request(False)
 def do_POST(self):self.handle_request(True)
 def handle_request(self,post):
  self.connection.settimeout(300)
  try:self.route(post)
  except Problem as e:self.send_json({'error':str(e),**e.extra},e.status)
  except (BrokenPipeError,ConnectionResetError):pass
  except Exception:self.send_json({'error':'服务处理失败，请刷新或查看服务日志'},500)
 def route(self,post):
  url=urlsplit(self.path);path=url.path;query=parse_qs(url.query);s=self.server.studio
  if path.startswith('/api/v1/'):
   from studio.app_content_http import handle
   handle(self,post);return
  if path=='/api/login' and post:
   data=self.body();ip=self.headers.get('X-Real-IP',self.client_address[0]);now=time.time()
   attempts=[t for t in self.server.login_attempts.get(ip,[]) if now-t<60]
   if len(attempts)>=8:raise Problem('登录尝试过于频繁，请稍后再试',429)
   if not isinstance(data.get('code'),str) or not hmac.compare_digest(data['code'],self.server.access_code):
    self.server.login_attempts[ip]=attempts+[now];raise Problem('访问码不正确',401)
   self.server.login_attempts.pop(ip,None)
   self.send_json({'ok':True},extra={'Set-Cookie':f'studio_session={self.server.token()}; HttpOnly; SameSite=Strict; Path={self.server.cookie_path}; Max-Age=28800'});return
  if path=='/api/health' and not post:self.send_json({'ok':True,'service':'toy-story-content-studio','automatic_generation':False});return
  if path.startswith('/debug-media/') and not post:
   m=re.fullmatch(r'/debug-media/([A-Za-z0-9_-]{20,64})/(audio\.mp3|motion\.sh)',path)
   if not m:raise Problem('调试资源不存在',404)
   f=self.server.debug_media.get(m[1],m[2])
   if not f or not f.is_file():raise Problem('调试资源已过期',404)
   kind='audio/mpeg' if m[2]=='audio.mp3' else 'application/octet-stream'
   size=f.stat().st_size;self.headers_out(200,kind,size,{'Accept-Ranges':'bytes'})
   if self.command!='HEAD':self.wfile.write(f.read_bytes())
   return
  if path=='/ws/device' and not post:
   from studio.ws_bridge import DEFAULT_DEBUG_TOKEN,accept_key
   sn=query.get('sn',[''])[0].strip();doll_id=query.get('doll_id',[''])[0].strip();tok=query.get('token',[''])[0]
   key=self.headers.get('Sec-WebSocket-Key','')
   if self.headers.get('Upgrade','').lower()!='websocket' or not key:raise Problem('需要 WebSocket 升级请求',400)
   if not re.fullmatch(r'[A-Za-z0-9_-]{4,60}',sn) or not hmac.compare_digest(tok,DEFAULT_DEBUG_TOKEN):raise Problem('设备调试鉴权失败',403)
   self.send_response(101,'Switching Protocols');self.send_header('Upgrade','websocket');self.send_header('Connection','Upgrade');self.send_header('Sec-WebSocket-Accept',accept_key(key));self.end_headers();self.wfile.flush()
   self.close_connection=True;self.server.ws_bridge.handle_device(self.connection,sn,doll_id);return
  if path in ('/','/index.html','/app.js','/timing.js','/custom.js','/motion-style.js','/servo-debug.html','/servo-debug.js','/style.css','/studio-shell.css','/studio-shell.js','/user-create.html','/user-create.js','/user-create.css','/audiobooks.html','/audiobooks.js','/audiobooks.css','/music-library.html','/music-library.js','/music-library.css','/custom-styles.html','/custom-styles.js','/custom-styles.css') and not post:
   f=ROOT/'web'/('index.html' if path=='/' else path[1:]);raw=f.read_bytes();kind={'.html':'text/html; charset=utf-8','.js':'text/javascript; charset=utf-8','.css':'text/css; charset=utf-8'}[f.suffix]
   self.headers_out(200,kind,len(raw))
   if self.command!='HEAD':self.wfile.write(raw)
   return
  if not self.authenticated():raise Problem('请先输入平台访问码',401)
  if path=='/api/debug/devices' and not post:self.send_json({'devices':self.server.ws_bridge.list_devices()});return
  if path=='/api/debug/published' and not post:
   from studio.motion_library import algorithms
   items=[]
   for did in ('MINI-WOODY','MINI-BUZZ','MINI-JESSIE','MINI-REX','MINI-ALIEN','MINI-LOTSO'):
    items.extend(self.server.free_content.catalog(did))
   self.send_json({'contents':items,'algorithms':algorithms()});return
  if path=='/api/debug/published-tracks' and not post:
   from studio.ws_bridge import extract_peaks,parse_motion_frames
   cid=query.get('content_id',[''])[0];did=query.get('doll_id',[''])[0]
   item=next((r for r in self.server.free_content.catalog(did) if r['content_id']==cid),None)
   if not item:raise Problem('未找到已发布内容',404)
   folder,meta=self.server.free_content.material(item)
   audio_p=folder/'audio.mp3';motion_p=folder/'motion.sh'
   tok,_=self.server.debug_media.register(audio_path=audio_p,action_path=motion_p)
   base=self.server.free_content.public_base
   wf=extract_peaks(audio_p);frames=parse_motion_frames(motion_p.read_bytes())
   self.send_json({'title':item['title'],'doll_id':did,'content_id':cid,'audio_url':f'debug-media/{tok}/audio.mp3','action_url':f'debug-media/{tok}/motion.sh','device_audio_url':f'{base}/debug-media/{tok}/audio.mp3','device_action_url':f'{base}/debug-media/{tok}/motion.sh','duration':wf['duration'],'peaks':wf['peaks'],'frames':frames});return
  if path=='/api/debug/upload-audio' and post:
   from studio.ws_bridge import extract_peaks
   if self.headers.get('X-Studio-Request')!='1' or self.headers.get('Content-Type')!='application/octet-stream':raise Problem('无效上传请求',403)
   size=int(self.headers.get('Content-Length','0'))
   if not 128<=size<=64*1024*1024:raise Problem('音频最大 64 MB',413)
   info=self.server.custom.upload(self.rfile.read(size))
   mp3=self.server.custom.upload_dir/(info['fingerprint']+'.mp3')
   tok,_=self.server.debug_media.register(audio_path=mp3)
   base=self.server.free_content.public_base;wf=extract_peaks(mp3)
   self.send_json({'audio_url':f'debug-media/{tok}/audio.mp3','device_audio_url':f'{base}/debug-media/{tok}/audio.mp3','duration':wf['duration'],'peaks':wf['peaks']});return
  if path=='/api/debug/upload-action' and post:
   from studio.ws_bridge import parse_motion_frames
   from studio.release_library import peer_api
   if self.headers.get('X-Studio-Request')!='1' or self.headers.get('Content-Type')!='application/octet-stream':raise Problem('无效上传请求',403)
   size=int(self.headers.get('Content-Length','0'))
   if not 59<=size<=2*1024*1024:raise Problem('动作文件须为 59B～2MB',413)
   raw=self.rfile.read(size)
   peer_api()
   from realtime_mock.authored_actions import expand
   try:expanded,_=expand(raw);flat=b''.join(expanded)
   except ValueError:flat=raw
   frames=parse_motion_frames(flat)
   with tempfile.NamedTemporaryFile(suffix='.sh',delete=False) as tf:
    tf.write(flat);tp=Path(tf.name)
   try:tok,_=self.server.debug_media.register(action_path=tp)
   finally:tp.unlink(missing_ok=True)
   base=self.server.free_content.public_base
   self.send_json({'action_url':f'debug-media/{tok}/motion.sh','device_action_url':f'{base}/debug-media/{tok}/motion.sh','frames':frames});return
  if path=='/api/debug/compile-frames' and post:
   from studio.ws_bridge import pack_motion_frames
   d=self.body(4*1024*1024)
   try:flat=pack_motion_frames(d.get('frames') or [])
   except (ValueError,KeyError,TypeError) as e:raise Problem(str(e))
   with tempfile.NamedTemporaryFile(suffix='.sh',delete=False) as tf:
    tf.write(flat);tp=Path(tf.name)
   try:tok,_=self.server.debug_media.register(action_path=tp)
   finally:tp.unlink(missing_ok=True)
   base=self.server.free_content.public_base
   self.send_json({'action_url':f'debug-media/{tok}/motion.sh','device_action_url':f'{base}/debug-media/{tok}/motion.sh','bytes':len(flat)});return
  if path=='/api/debug/regenerate-motion' and post:
   from studio.doll_motion import generate_doll_motion
   from studio.motion_library import normalize_style
   from studio.release_library import peer_api
   from studio.ws_bridge import extract_peaks,parse_motion_frames
   d=self.body(256*1024)
   au=str(d.get('audio_url') or '')
   m=re.search(r'debug-media/([^/]+)/audio\.mp3',au)
   audio_p=self.server.debug_media.get(m.group(1),'audio.mp3') if m else None
   if not audio_p or not audio_p.is_file():raise Problem('请先加载已发布内容或上传本地音频')
   did=str(d.get('doll_id') or 'MINI-WOODY').strip().upper()
   role=did[5:].lower() if did.startswith('MINI-') else did.lower()
   style=normalize_style(d.get('motion_style'),role)
   dur_ms=int(round(extract_peaks(audio_p)['duration']*1000/50))*50
   dur_ms=max(500,dur_ms)
   raw,diag=generate_doll_motion(audio_p,dur_ms,role=role,motion_type=style['type'],intensity=style['intensity'],motion_style=style)
   peer_api()
   from realtime_mock.authored_actions import expand
   try:expanded,_=expand(raw);flat=b''.join(expanded)
   except ValueError:flat=raw
   frames=parse_motion_frames(flat)
   with tempfile.NamedTemporaryFile(suffix='.sh',delete=False) as tf:
    tf.write(flat);tp=Path(tf.name)
   try:tok,_=self.server.debug_media.register(action_path=tp)
   finally:tp.unlink(missing_ok=True)
   base=self.server.free_content.public_base
   self.send_json({'action_url':f'debug-media/{tok}/motion.sh','device_action_url':f'{base}/debug-media/{tok}/motion.sh','frames':frames,'diagnostics':diag});return
  if path=='/api/debug/publish' and post:
   from studio.ws_bridge import parse_motion_frames
   d=self.body(65536)
   au=str(d.get('audio_url') or '');acu=str(d.get('action_url') or '')
   ma=re.search(r'debug-media/([^/]+)/audio\.mp3',au);mc=re.search(r'debug-media/([^/]+)/motion\.sh',acu)
   audio_p=self.server.debug_media.get(ma.group(1),'audio.mp3') if ma else None
   action_p=self.server.debug_media.get(mc.group(1),'motion.sh') if mc else None
   if not audio_p or not audio_p.is_file() or not action_p or not action_p.is_file():raise Problem('请先加载音频和动作后再发布')
   did=str(d.get('doll_id') or 'MINI-WOODY').strip().upper()
   raw_act=action_p.read_bytes();raw_aud=audio_p.read_bytes()
   frames=parse_motion_frames(raw_act)
   dur_ms=sum(f['duration_ms'] for f in frames)
   cid=str(d.get('content_id') or '').strip()
   title=str(d.get('title') or '').strip() or f'调试作品_{did}'
   meta={'audio':{'bytes':len(raw_aud),'sha256':hashlib.sha256(raw_aud).hexdigest()},'action':{'bytes':len(raw_act),'sha256':hashlib.sha256(raw_act).hexdigest(),'frames':len(frames)}}
   now=time.time();fc=self.server.free_content
   updated=False
   with fc.studio.connect() as c:
    existing=c.execute('SELECT folder,title,work_id FROM custom_free_contents WHERE content_id=?',(cid,)).fetchone() if cid.startswith('ab_') else None
    if existing:
     folder=Path(existing['folder']);folder.mkdir(parents=True,exist_ok=True)
     shutil.copyfile(audio_p,folder/'audio.mp3');shutil.copyfile(action_p,folder/'motion.sh')
     c.execute('UPDATE custom_free_contents SET doll_id=?,title=?,duration_ms=?,enabled=1,meta=?,published_at=? WHERE content_id=?',(did,title or existing['title'],dur_ms,json.dumps(meta),now,cid))
     updated=True
    else:
     cid='ab_'+secrets.token_hex(16)
     folder=fc.directory/cid;folder.mkdir(parents=True,exist_ok=True)
     shutil.copyfile(audio_p,folder/'audio.mp3');shutil.copyfile(action_p,folder/'motion.sh')
     c.execute('INSERT INTO custom_free_contents VALUES(?,?,?,?,?,?,?,?,?,?)',(cid,cid,did,title,dur_ms,1,str(folder),json.dumps(meta),now,now))
   self.send_json({'content_id':cid,'title':title,'doll_id':did,'duration_ms':dur_ms,'updated':updated});return
  if path=='/ws/console' and not post:
   from studio.ws_bridge import accept_key
   sn=query.get('sn',[''])[0].strip();key=self.headers.get('Sec-WebSocket-Key','')
   if self.headers.get('Upgrade','').lower()!='websocket' or not key:raise Problem('需要 WebSocket 升级请求',400)
   if not re.fullmatch(r'[A-Za-z0-9_-]{4,60}',sn):raise Problem('无效设备 SN',400)
   self.send_response(101,'Switching Protocols');self.send_header('Upgrade','websocket');self.send_header('Connection','Upgrade');self.send_header('Sec-WebSocket-Accept',accept_key(key));self.end_headers();self.wfile.flush()
   self.close_connection=True;self.server.ws_bridge.handle_console(self.connection,sn);return
  if path.startswith('/api/audiobooks'):
   from studio.audiobook_http import handle
   if handle(self,post):return
  if path=='/api/music-library' and not post:self.send_json(self.server.music_library.list());return
  if path=='/api/music-library/upload' and post:
   if self.headers.get('X-Studio-Request')!='1' or self.headers.get('Content-Type')!='application/octet-stream':raise Problem('无效上传请求',403)
   origin=self.headers.get('Origin')
   if origin and urlsplit(origin).netloc!=self.headers.get('Host'):raise Problem('跨站上传被拒绝',403)
   try:size=int(self.headers.get('Content-Length','0'))
   except ValueError:raise Problem('无效上传长度')
   if not 128<=size<=64*1024*1024:raise Problem('音乐大小须在 128 B～64 MB 之间',413)
   raw=self.rfile.read(size)
   if len(raw)!=size:raise Problem('上传不完整')
   title=query.get('title',[''])[0];filename=query.get('filename',[''])[0]
   self.send_json(self.server.music_library.add(raw,title=title,filename=filename),201);return
  if path=='/api/music-library/rename' and post:
   d=self.body();self.send_json(self.server.music_library.rename(d.get('id'),d.get('title')));return
  if path=='/api/music-library/delete' and post:
   d=self.body();self.send_json(self.server.music_library.delete(d.get('id')));return
  if path=='/api/custom-styles' and not post:self.send_json(self.server.custom_style_presets.list());return
  if path=='/api/custom-styles/create' and post:
   d=self.body();self.send_json(self.server.custom_style_presets.create(d.get('name'),d.get('params'),d.get('description','')),201);return
  if path=='/api/custom-styles/delete' and post:
   d=self.body();self.send_json(self.server.custom_style_presets.delete(d.get('id')));return
  if path=='/api/custom-styles/preview' and post:
   from studio.doll_motion import generate_doll_motion
   from studio.motion_library import normalize_style
   from studio.ws_bridge import extract_peaks,parse_motion_frames
   d=self.body(65536)
   mid=str(d.get('music_id') or '').strip()
   track=self.server.music_library.get(mid)
   audio_p=track['path']
   did=str(d.get('doll_id') or 'MINI-WOODY').strip().upper()
   role=did[5:].lower() if did.startswith('MINI-') else did.lower()
   style=normalize_style({'type':'music','intensity':'intense','algorithm':'custom_choreo','custom_params':d.get('params')},role)
   wf=extract_peaks(audio_p)
   dur_ms=max(500,int(round(wf['duration']*1000/50))*50)
   raw,diag=generate_doll_motion(audio_p,dur_ms,role=role,motion_type='music',intensity='intense',motion_style=style)
   frames=parse_motion_frames(raw)
   with tempfile.NamedTemporaryFile(suffix='.sh',delete=False) as tf:
    tf.write(raw);tp=Path(tf.name)
   try:tok,_=self.server.debug_media.register(audio_path=audio_p,action_path=tp)
   finally:tp.unlink(missing_ok=True)
   base=self.server.free_content.public_base
   self.send_json({'audio_url':f'debug-media/{tok}/audio.mp3','action_url':f'debug-media/{tok}/motion.sh','device_audio_url':f'{base}/debug-media/{tok}/audio.mp3','device_action_url':f'{base}/debug-media/{tok}/motion.sh','duration':wf['duration'],'frames':frames,'diagnostics':diag});return
  if path=='/api/logout' and post:
   self.body();self.send_json({'ok':True},extra={'Set-Cookie':f'studio_session=; HttpOnly; SameSite=Strict; Path={self.server.cookie_path}; Max-Age=0'});return
  if path=='/api/catalog' and not post:
   from studio.motion_library import algorithms
   with s.connect() as c:
    saved={(r['source'],r['partner']):r['revision'] for r in c.execute('SELECT source,partner,revision FROM drafts')}
   sources=[{**s.card(row['id']),'audio_url':'media/'+row['id'] if row.get('audio_file') else None,'cp_saved':sum((row['id'],r['id'])in saved for r in s.roles)} for row in s.catalog]
   self.send_json({'roles':s.roles,'sources':sources,'motion_algorithms':algorithms(),'system_prompt':s.system_prompt,'emotions':EMOTIONS,'emotion_labels':EMOTION_LABELS,'rich_tags':RICH_TAGS,'rich_labels':RICH_LABELS,'model':provider_config()['model'],'qwen_configured':bool(provider_config()['api_key']),'volc_configured':bool(__import__('studio.volc',fromlist=['config']).config().get('api_key')),'llm_models':available_models(),'tts_models':[{k:v for k,v in m.items() if k!='voices'}|{'role_ids':list(m['voices'])} for m in s.tts_models]});return
  source=query.get('source',[''])[0];partner=query.get('partner',[''])[0]
  if path=='/api/batches' and not post:self.send_json(self.server.batches.list());return
  if path=='/api/batches/import' and post:
   d=self.body(4*1024*1024);self.send_json(self.server.batches.parse(d.get('files'),d.get('request_id')));return
  if path=='/api/batches/detail' and not post:self.send_json(self.server.batches.details(query.get('id',[''])[0]));return
  if path in ('/api/batches/generate','/api/batches/publish') and post:
   d=self.body();manager=self.server.batches
   self.send_json(manager.generate(d.get('id'),d.get('model'),d.get('rate',1.),d.get('cache_only',False)) if path.endswith('/generate') else manager.publish(d.get('id')));return
  if path=='/api/user-creation' and not post:self.send_json(self.server.user_creation.list());return
  if path=='/api/user-creation/detail' and not post:self.send_json(self.server.user_creation.get(query.get('id',[''])[0]));return
  if path.startswith('/api/user-creation/') and post:
   d=self.body();manager=self.server.user_creation
   if path.endswith('/save'):self.send_json(manager.save(d.get('id'),d.get('revision'),d.get('data')));return
   if path.endswith('/generate'):self.send_json(manager.generate(d.get('id'),d.get('revision'),d.get('model'),d.get('action','rewrite'),d.get('locked_count',0)));return
   if path in ('/api/user-creation/prepare','/api/user-creation/publish'):
    work=manager.get(d.get('id'))
    if path.endswith('/prepare'):
     from studio.creation_audio import budget
     budget(work['data'],enforce=True)
    self.send_json(manager.custom.start(d.get('id'),d.get('revision'),d.get('model'),d.get('rate',1.),path.endswith('/publish')));return
   raise Problem('接口不存在',404)
  if path=='/api/custom' and not post:self.send_json(self.server.custom.list());return
  if path=='/api/custom/detail' and not post:self.send_json(self.server.custom.get(query.get('id',[''])[0]));return
  if path=='/api/custom/motion-preview' and not post:
   try:index=int(query.get('index',['1'])[0])
   except ValueError:raise Problem('无效动作序号') from None
   self.send_json(self.server.custom.motion_preview(query.get('id',[''])[0],index));return
  if path=='/api/custom/group' and not post:self.send_json(self.server.custom.group(query.get('id',[''])[0]));return
  if path=='/api/custom/waveform' and not post:self.send_json(self.server.custom.waveform(query.get('asset',[''])[0]));return
  if path.startswith('/api/custom/') and post:
   manager=self.server.custom
   if path=='/api/custom/upload':
    if self.headers.get('X-Studio-Request')!='1' or self.headers.get('Content-Type')!='application/octet-stream':raise Problem('无效上传请求',403)
    origin=self.headers.get('Origin')
    if origin and urlsplit(origin).netloc!=self.headers.get('Host'):raise Problem('跨站上传被拒绝',403)
    try:size=int(self.headers.get('Content-Length','0'))
    except ValueError:raise Problem('无效上传长度')
    if not 128<=size<=64*1024*1024:raise Problem('音频最大 64 MB',413)
    raw=self.rfile.read(size)
    if len(raw)!=size:raise Problem('上传不完整')
    self.send_json(manager.upload(raw));return
   d=self.body(4*1024*1024 if path.endswith('/import') else 65536)
   if path=='/api/custom/group/start':self.send_json(manager.group_start(d.get('id'),d.get('action'),d.get('model'),d.get('rate',1.)));return
   if path=='/api/custom/parse-text':self.send_json({'data':manager.parse_text(d.get('data',{}),d.get('text'))});return
   if path=='/api/custom/save':self.send_json(manager.save(d.get('id'),d.get('revision'),d.get('data')));return
   if path=='/api/custom/generate':self.send_json(manager.generate(d.get('id'),d.get('revision'),d.get('model')));return
   if path in ('/api/custom/prepare','/api/custom/publish'):self.send_json(manager.start(d.get('id'),d.get('revision'),d.get('model'),d.get('rate',1.),path.endswith('/publish')));return
   if path=='/api/custom/preview-audio':self.send_json(manager.preview_audio_edit(d.get('asset'),d));return
   if path=='/api/custom/audio-edit':self.send_json(manager.apply_audio_edit(d.get('id'),d.get('revision'),d));return
   if path=='/api/custom/import':self.send_json(manager.import_files(d.get('files')));return
   if path=='/api/custom/debug-tracks':
    from studio.release_library import peer_api
    w=manager.get(d.get('id'))
    if not w.get('job_id') or w.get('status') not in ('ready','published'):raise Problem('请先生成动作后再实机播放')
    job_dir=manager.studio.data_dir/'publication-jobs'/w['job_id']
    app_manifest=job_dir/'app-free/manifest.json'
    if app_manifest.exists():
     audio_p=job_dir/'app-free/audio.mp3';action_p=job_dir/'app-free/motion.sh'
     tok,_=self.server.debug_media.register(audio_path=audio_p,action_path=action_p)
    else:
     paths=list((job_dir/'pack').glob('v*/manifest.json'))
     if not paths:raise Problem('未找到可播放的动作资源')
     vdir=paths[0].parent;m=json.loads(paths[0].read_text());line=m['scripts'][0]['lines'][0]
     audio_p=vdir/line['file'];raw_bin=(vdir/line['action']['file']).read_bytes()
     peer_api()
     from realtime_mock.authored_actions import expand
     try:expanded,_=expand(raw_bin);flat=b''.join(expanded)
     except ValueError:flat=raw_bin
     with tempfile.NamedTemporaryFile(suffix='.sh',delete=False) as tf:
      tf.write(flat);tp=Path(tf.name)
     try:tok,_=self.server.debug_media.register(audio_path=audio_p,action_path=tp)
     finally:tp.unlink(missing_ok=True)
    base=self.server.free_content.public_base
    self.send_json({'audio_url':f'debug-media/{tok}/audio.mp3','action_url':f'debug-media/{tok}/motion.sh','device_audio_url':f'{base}/debug-media/{tok}/audio.mp3','device_action_url':f'{base}/debug-media/{tok}/motion.sh'});return
   raise Problem('接口不存在',404)
  if path=='/api/releases' and not post:self.send_json(self.server.publisher.library());return
  if path=='/api/releases/republish' and post:
   d=self.body();self.send_json(self.server.publisher.republish(d.get('version'),d.get('script_id'),d.get('channel','peer'),d.get('content_id')));return
  if path=='/api/releases/state' and post:
   d=self.body();self.send_json(self.server.publisher.set_enabled(d.get('version'),d.get('script_id'),d.get('enabled'),d.get('channel','peer'),d.get('content_id')));return
  if path=='/api/releases/delete' and post:
   d=self.body();self.send_json(self.server.publisher.delete(d.get('version'),d.get('script_id'),d.get('channel','peer'),d.get('content_id')));return
  if path=='/api/workspace' and not post:
   self.send_json({'card':s.card(source),'draft':s.draft(source,partner)});return
  if path=='/api/audio-prompt' and not post:
   try:index=int(query.get('index',['0'])[0]);rate=float(query.get('rate',['1'])[0])
   except ValueError:raise Problem('无效的句序或语速')
   state=s.audio_prompt_state(source,partner,index)
   if not state['manual']:
    try:
     fp,_=s.speech_input(source,partner,index,'seed-audio-1.0',rate,prompt_model=query.get('prompt_model',[None])[0]);ready=s.speech_ready(fp)
     if ready:state['prompt']=ready.get('provider',{}).get('prompt',state['prompt'])
    except Problem:pass
   self.send_json(state);return
  if path=='/api/tts' and not post:
   model=query.get('model',['cosyvoice-v3.5-plus'])[0]
   try:rate=float(query.get('rate',['1'])[0])
   except ValueError:raise Problem('无效的语速')
   self.send_json({'lines':s.speech_status(source,partner,model,rate,query.get('prompt_model',[None])[0])});return
  if path=='/api/publication' and not post:
   try:rate=float(query.get('rate',['1'])[0])
   except ValueError:raise Problem('无效的语速')
   self.send_json(self.server.publisher.status(source,partner,query.get('model',['seed-audio-1.0'])[0],rate,query.get('prompt_model',[None])[0]));return
  if path=='/api/history' and not post:self.send_json(s.history(source,partner));return
  if path=='/api/export' and not post:
   try:rate=float(query.get('rate',['1'])[0])
   except ValueError:raise Problem('无效的语速')
   speech=s.speech_status(source,partner,query.get('model',['cosyvoice-v3.5-plus'])[0],rate,query.get('prompt_model',[None])[0])
   self.send_json({'schema_version':1,'kind':'cp_dialogue_draft','speech_previews':speech,'source':s.card(source),'protagonist':s.role_map[s.sources[source]['role_id']],'partner':s.role_map[partner],'draft':s.draft(source,partner)},extra={'Content-Disposition':f'attachment; filename="{source}-{partner}.json"'});return
  if path in ('/api/card','/api/draft','/api/generate','/api/tts','/api/audio-prompt','/api/publish') and post:
   d=self.body();source=d.get('source');partner=d.get('partner');revision=d.get('revision')
   if type(revision)!=int or revision<0:raise Problem('缺少有效版本号')
   if path=='/api/publish':self.send_json(self.server.publisher.publish(source,partner,revision,d.get('model'),d.get('rate',1.),d.get('prompt_model'),d.get('request_id')));return
   if path=='/api/card':self.send_json({'card':s.save_card(source,d.get('data',{}),revision)});return
   if path=='/api/draft':self.send_json({'draft':s.save_draft(source,partner,d.get('data',{}),revision)});return
   if path=='/api/audio-prompt':self.send_json(s.save_audio_prompt(source,partner,d.get('index'),revision,d.get('context_key'),d.get('prompt_revision'),d.get('prompt',''),d.get('reset') is True));return
   if path=='/api/tts':self.send_json(s.synthesize(source,partner,d.get('index'),d.get('model'),d.get('rate',1.),revision,d.get('request_id'),d.get('prompt_model')));return
   self.send_json(s.generate(source,partner,revision,d.get('card_revision'),d.get('request_id'),d.get('model'),'new'));return
  if (path.startswith('/media/') or path.startswith('/tts-media/') or path.startswith('/published-media/') or path.startswith('/release-media/') or path.startswith('/batch-media/') or path.startswith('/custom-media/') or path.startswith('/custom-preview/') or path.startswith('/audiobook-media/') or path.startswith('/user-mix-preview/') or path.startswith('/music-library-media/')) and not post:
   if path.startswith('/music-library-media/'):
    match=re.fullmatch(r'/music-library-media/(ml_[0-9a-f]{16})\.mp3',path)
    if not match:raise Problem('音乐不存在',404)
    f=self.server.music_library.get(match[1])['path']
   elif path.startswith('/user-mix-preview/'):
    match=re.fullmatch(r'/user-mix-preview/([a-f0-9-]{36})\.mp3',path)
    if not match:raise Problem('混音不存在',404)
    w=self.server.user_creation.get(match[1])
    if not w['job_id']:raise Problem('混音尚未完成',404)
    f=s.data_dir/'publication-jobs'/w['job_id']/'pack/preview.mp3'
   elif path.startswith('/release-media/'):
    match=re.fullmatch(r'/release-media/(app_free|audiobook)/(ab_[a-f0-9]{32})/(audio\.mp3|motion\.sh)',path)
    if not match:raise Problem('发布资源不存在',404)
    f=self.server.publisher.content_releases.asset(*match.groups())
   elif path.startswith('/custom-preview/'):
    match=re.fullmatch(r'/custom-preview/([a-f0-9-]{36})/([1-9]|1[0-6])\.mp3',path)
    if not match:raise Problem('成品音频不存在',404)
    f=self.server.custom.media(match[1],int(match[2]))
   elif path.startswith('/custom-media/'):
    asset=path.removeprefix('/custom-media/').removesuffix('.mp3');self.server.custom.upload_info(asset);f=self.server.custom.upload_dir/(asset+'.mp3')
   elif path.startswith('/batch-media/'):
    match=re.fullmatch(r'/batch-media/([a-f0-9-]{36})/([1-4])\.mp3',path)
    if not match:raise Problem('音频不存在',404)
    f=self.server.batches.media(match[1],int(match[2]))
   elif path.startswith('/audiobook-media/'):
    match=re.fullmatch(r'/audiobook-media/(ab_[0-9a-f]{32})/(chapter\.mp3)',path)
    if not match:raise Problem('章节音频不存在',404)
    f=self.server.app_content.audiobooks.asset(match[1],match[2])
   elif path.startswith('/published-media/'):
    match=re.fullmatch(r'/published-media/(v[1-9][0-9]{0,4}/wb_greeting_[0-9]{2}/(?:0[1-9]|1[0-6])_(?:buzz|woody|jessie|rex|alien|lotso)\.mp3)',path)
    if not match:raise Problem('发布音频不存在',404)
    from studio.release_library import peer_api
    _,resolve,_=peer_api()
    try:_,f=resolve(Path(os.getenv('STUDIO_DEVICE_SERVICE_ROOT',ROOT.parent/'aliyun_realtime_mock'))/'assets/peer-greetings',match[1])
    except (OSError,ValueError,KeyError,StopIteration):raise Problem('发布音频不存在或校验失败',404) from None
   elif path.startswith('/media/'):
    row=s.sources.get(path.removeprefix('/media/'))
    if not row or 'audio_file'not in row:raise Problem('音频不存在',404)
    f=ROOT/'assets/native'/row['audio_file']
   else:
    name=path.removeprefix('/tts-media/');fp=name.removesuffix('.mp3')
    if len(fp)!=64 or any(c not in '0123456789abcdef' for c in fp) or name!=fp+'.mp3' or not s.speech_ready(fp):raise Problem('试听音频不存在',404)
    f=s.audio_dir/name
   size=f.stat().st_size;start=0;end=size-1;status=200;extra={'Accept-Ranges':'bytes'}
   requested=self.headers.get('Range')
   if requested:
    try:
     if not requested.startswith('bytes=') or ','in requested:raise ValueError()
     a,b=requested[6:].split('-')
     if not a:start=max(0,size-int(b))
     else:start=int(a)
     if a and b:end=min(end,int(b))
     if start<0 or end<start or start>=size:raise ValueError()
    except (ValueError,TypeError):raise Problem('无效的音频范围',416)
    status=206;extra['Content-Range']=f'bytes {start}-{end}/{size}'
   self.headers_out(status,'application/octet-stream' if f.suffix=='.sh' else 'audio/mpeg',end-start+1,extra)
   if self.command!='HEAD':
    with f.open('rb') as stream:
     stream.seek(start);remaining=end-start+1
     while remaining:
      chunk=stream.read(min(65536,remaining))
      if not chunk:break
      self.wfile.write(chunk);remaining-=len(chunk)
   return
  raise Problem('接口不存在',404)

def main():
 code=os.getenv('STUDIO_ACCESS_CODE')
 if not code:code=Path(os.getenv('STUDIO_ACCESS_CODE_FILE',ROOT/'.access-code')).read_text().strip()
 app=Studio();server=Server((os.getenv('STUDIO_BIND','127.0.0.1'),int(os.getenv('STUDIO_PORT','19790'))),app,code,os.getenv('STUDIO_COOKIE_PATH','/'))
 print(f'Toy Story content studio on {server.server_address}; manual generation only',flush=True);server.serve_forever()
if __name__=='__main__':main()
