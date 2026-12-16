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
  self.ws_bridge=WsBridge(studio)
  self.debug_media=DebugMediaStore(studio.data_dir/'debug-media')
  from studio.debug_editor import DebugEditor
  self.debug_editor=DebugEditor(studio)
  from studio.staff import Staff
  self.staff=Staff(studio.data_dir);self.staff.recover_interrupted()
  self.studio=studio;self.access_code=access_code;self.cookie_path=cookie_path
  super().__init__(address,Handler)

class Handler(BaseHTTPRequestHandler):
 server_version='ToyStudio/1'
 def log_message(self,format,*args):pass
 def session_token(self):
  try:
   c=SimpleCookie(self.headers.get('Cookie',''));return c['studio_session'].value if 'studio_session' in c else ''
  except Exception:return ''
 def ip(self):
  return self.headers.get('X-Real-IP',self.client_address[0])[:128] if self.client_address[0] in ('127.0.0.1','::1') else self.client_address[0]
 def authenticated(self):return bool(self.actor)
 def headers_out(self,status,kind,size,extra=None):
  self.send_response(status);self.send_header('Content-Type',kind);self.send_header('Content-Length',str(size))
  if self.operation:self.send_header('X-Studio-Operation',self.operation['id'])
  self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff');self.send_header('Referrer-Policy','same-origin')
  self.send_header('Content-Security-Policy',"default-src 'self'; connect-src 'self' ws: wss:; script-src 'self'; style-src 'self'; img-src 'self' data:; media-src 'self' https://*.aliyuncs.com; frame-ancestors 'none'; base-uri 'self'; form-action 'self'")
  for k,v in (extra or {}).items():self.send_header(k,v)
  self.end_headers()
 def send_json(self,data,status=200,extra=None):
  if self.operation and not self.audit_response:
   from studio.staff import AuditUnavailable
   try:self.server.staff.event(self.operation,'response','succeeded' if status<400 else 'failed',{'http_status':status,'result':data,'upload':{'bytes':self.upload.bytes,'sha256':self.upload.digest.hexdigest()} if self.upload else None})
   except AuditUnavailable:
    data={'error':'操作已接收，但结果日志写入失败；请核对内容状态后再重试。','operation_id':self.operation['id']};status=503;extra=None
   self.audit_response=True
  raw=json.dumps(data,ensure_ascii=False).encode();self.headers_out(status,'application/json; charset=utf-8',len(raw),extra)
  if self.command!='HEAD':self.wfile.write(raw)
 def body(self,limit=65536,require_csrf=True):
  if require_csrf and self.headers.get('X-Studio-Request')!='1':raise Problem('缺少同源请求标识',403)
  origin=self.headers.get('Origin')
  if origin and urlsplit(origin).netloc!=self.headers.get('Host'):raise Problem('跨站请求被拒绝',403)
  if self.headers.get('Content-Type','').split(';')[0]!='application/json':raise Problem('请求须为 JSON',415)
  try:n=int(self.headers.get('Content-Length','0'))
  except ValueError:raise Problem('无效的请求长度')
  if not 0<n<=limit:raise Problem('请求正文超过预算',413)
  def invalid_constant(value):raise ValueError('Non-finite JSON number')
  try:result=json.loads(self.rfile.read(n),parse_constant=invalid_constant)
  except (ValueError,UnicodeDecodeError):raise Problem('JSON 格式错误')
  if not isinstance(result,dict):raise Problem('JSON 须为对象')
  if self.operation:
   from studio.staff_http import snapshot
   self.server.staff.event(self.operation,'change','pending',{'request':result,'before':snapshot(self,result)})
  return result
 def do_HEAD(self):self.do_GET()
 def do_GET(self):self.handle_request(False)
 def do_POST(self):self.handle_request(True)
 def handle_request(self,post):
  from studio.staff import CURRENT,UploadReader,AuditUnavailable
  self.connection.settimeout(300);self.operation=None;self.audit_response=False;self.upload=None;self.actor=None
  context=None;original=self.rfile
  try:
   self.actor=self.server.staff.verify(self.session_token())
   path=urlsplit(self.path).path
   if post and path.startswith('/api/') and not path.startswith('/api/v1/'):
    self.operation={'id':secrets.token_hex(16),'actor':self.actor,'action':path,'ip':self.ip()}
    self.server.staff.event(self.operation,'request','pending',{'query':parse_qs(urlsplit(self.path).query)})
    context=CURRENT.set((self.server.staff,self.operation))
    if path not in ('/api/debug/pair-code','/api/debug/device-doll') and self.headers.get('X-Studio-Request')!='1':raise Problem('缺少同源请求标识',403)
    origin=self.headers.get('Origin')
    if origin and urlsplit(origin).netloc!=self.headers.get('Host'):raise Problem('跨站请求被拒绝',403)
    if self.headers.get('Content-Type')=='application/octet-stream':self.upload=UploadReader(self.rfile);self.rfile=self.upload
   self.route(post)
  except AuditUnavailable:
   self.audit_response=True
   self.send_json({'error':'操作日志暂不可写，已阻止新操作。若操作已经开始，请核对内容状态和关联记录后再重试。','operation_id':self.operation['id'] if self.operation else None},503)
  except Problem as e:self.send_json({'error':str(e),**e.extra},e.status)
  except (BrokenPipeError,ConnectionResetError):pass
  except Exception:
   import logging
   logging.exception('Studio request failed: %s',urlsplit(self.path).path)
   self.send_json({'error':'服务处理失败，请刷新或查看服务日志'},500)
  finally:
   self.rfile=original
   if context is not None:CURRENT.reset(context)
 def route(self,post):
  url=urlsplit(self.path);path=url.path;query=parse_qs(url.query);s=self.server.studio
  if path.startswith('/api/v1/'):
   from studio.app_content_http import handle
   handle(self,post);return
  from studio.staff_http import handle as staff_handle
  if staff_handle(self,post):return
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
  if path=='/api/debug/pair-code' and post:
   from studio.ws_bridge import DEFAULT_DEBUG_TOKEN
   d=self.body(16384,require_csrf=False)
   sn=str(d.get('sn') or '').strip();doll_id=str(d.get('doll_id') or '').strip()
   tok=str(d.get('token') or self.headers.get('X-Debug-Token') or '')
   if not re.fullmatch(r'[A-Za-z0-9_-]{4,60}',sn) or not hmac.compare_digest(tok,DEFAULT_DEBUG_TOKEN):raise Problem('设备调试鉴权失败',403)
   try:self.send_json(self.server.ws_bridge.issue_pair_code(sn,doll_id));return
   except ValueError as e:raise Problem(str(e))
  if path=='/api/debug/device-doll' and post:
   from studio.ws_bridge import DEFAULT_DEBUG_TOKEN
   d=self.body(16384,require_csrf=False)
   sn=str(d.get('sn') or '').strip();doll_id=str(d.get('doll_id') or '').strip()
   tok=str(d.get('token') or self.headers.get('X-Debug-Token') or '')
   if not re.fullmatch(r'[A-Za-z0-9_-]{4,60}',sn) or not hmac.compare_digest(tok,DEFAULT_DEBUG_TOKEN):raise Problem('设备调试鉴权失败',403)
   changed=self.server.ws_bridge.update_doll(sn,doll_id)
   self.send_json({'ok':True,'sn':sn,'doll_id':doll_id,'changed':changed});return
  if path in ('/','/index.html','/app.js','/timing.js','/custom.js','/motion-style.js','/motion-lab.html','/motion-lab.js','/motion-lab.css','/content-motion.html','/content-motion.js','/content-motion.css','/servo-debug.html','/servo-debug.js','/motion-editor.js','/group-editor.js','/style.css','/studio-shell.css','/studio-shell.js','/staff.html','/staff.js','/staff-login.js','/staff.css','/user-create.html','/user-create.js','/user-create.css','/audiobooks.html','/audiobooks.js','/audiobooks.css','/music-library.html','/music-library.js','/music-library.css','/sfx-library.js','/bgm-library.js','/sfx-autocomplete.js','/custom-styles.html','/custom-styles.js','/custom-styles.css') and not post:
   f=ROOT/'web'/('index.html' if path=='/' else path[1:]);raw=f.read_bytes();kind={'.html':'text/html; charset=utf-8','.js':'text/javascript; charset=utf-8','.css':'text/css; charset=utf-8'}[f.suffix]
   self.headers_out(200,kind,len(raw))
   if self.command!='HEAD':self.wfile.write(raw)
   return
  if not self.authenticated():raise Problem('请使用员工账号登录',401)
  if self.actor['must_change_password']:raise Problem('首次登录或重置密码后，请先修改密码',403,password_change_required=True)
  if path=='/api/debug/motion-lab' and not post:
   from studio.motion_lab import models
   from studio.motion_v5 import motion_revision
   self.send_json({'models':models(),'motion_revision':motion_revision()});return
  if path=='/api/debug/motion-lab' and post:
   from studio.motion_lab import render
   self.send_json(render(self.server,self.body()));return
  if path=='/api/debug/editor-profile' and not post:
   from studio.debug_editor import profile
   self.send_json(profile(query.get('doll_id',['MINI-WOODY'])[0]));return
  if path=='/api/debug/analyze' and post:
   self.send_json(self.server.debug_editor.analysis(self.server,self.body().get('audio_url')));return
  if path=='/api/debug/projects' and not post:self.send_json(self.server.debug_editor.listing());return
  if path=='/api/debug/project' and not post:
   self.send_json(self.server.debug_editor.response(self.server,self.server.debug_editor.detail(query.get('id',[''])[0])));return
  if path=='/api/debug/project/save' and post:
   self.send_json(self.server.debug_editor.save(self.server,self.body(4*1024*1024),self.actor));return
  if path=='/api/debug/devices' and not post:self.send_json({'devices':self.server.ws_bridge.list_devices(self.actor['id'])});return
  if path=='/api/debug/pair-bind' and post:
   d=self.body(4096)
   try:self.send_json(self.server.ws_bridge.bind_with_code(self.actor['id'],str(d.get('code') or '')));return
   except ValueError as e:raise Problem(str(e))
  if path=='/api/debug/pair-unbind' and post:
   d=self.body(4096);sn=str(d.get('sn') or '').strip()
   if not sn:raise Problem('缺少设备 SN')
   self.server.ws_bridge.unbind_device(self.actor['id'],sn)
   self.send_json({'ok':True,'sn':sn});return
  if path in ('/api/releases/motion','/api/releases/motion/save','/api/releases/motion/publish'):
   from studio.release_motion_editor import ReleaseMotionEditor
   editor=ReleaseMotionEditor(s)
   if path=='/api/releases/motion' and not post:self.send_json(editor.load_work(self.server,query['work_id'][0]) if query.get('work_id') else editor.load(self.server,query.get('content_id',[''])[0]));return
   if path=='/api/releases/motion/save' and post:self.send_json(editor.save(self.body(4*1024*1024),self.actor));return
   if path=='/api/releases/motion/publish' and post:self.send_json(editor.publish(self.body(),self.actor));return
   raise Problem('请求方式不支持',405)
  if path=='/api/debug/published' and not post:
   from studio.dolls import ROLE_TO_DOLL_ID
   from studio.motion_library import algorithms
   items=[]
   for did in ROLE_TO_DOLL_ID.values():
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
   extra={}
   ep=folder/'editor-project.json'
   if ep.is_file():
    try:
     saved=json.loads(ep.read_text())
     if isinstance(saved.get('project'),dict) and saved['project'].get('group_plan'):
      from studio.dynamic_tempo_motion import motif_catalog
      extra={'group_plan':saved['project']['group_plan'],'group_timeline':saved['project'].get('group_timeline'),'group_style':saved['project'].get('group_style'),'motif_catalog':motif_catalog()}
    except Exception:pass
   self.send_json({'title':item['title'],'doll_id':did,'content_id':cid,'audio_url':f'debug-media/{tok}/audio.mp3','action_url':f'debug-media/{tok}/motion.sh','device_audio_url':f'{base}/debug-media/{tok}/audio.mp3','device_action_url':f'{base}/debug-media/{tok}/motion.sh','duration':wf['duration'],'peaks':wf['peaks'],'frames':frames,**extra});return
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
   try:
    if d.get('project'):
     from studio.debug_editor import validate
     _,flat=validate(d['project'],d.get('frames'),d.get('doll_id'))
    else:flat=pack_motion_frames(d.get('frames') or [])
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
  if path=='/api/debug/render-group-plan' and post:
   from studio.debug_editor import media as debug_media_audio
   from studio.dynamic_tempo_motion import generate_dynamic_tempo_motion,validate_segment_plan
   from studio.motion_library import normalize_style
   from studio.ws_bridge import extract_peaks,parse_motion_frames
   d=self.body(512*1024)
   audio_p=debug_media_audio(self.server,d.get('audio_url'))
   did=str(d.get('doll_id') or 'MINI-WOODY').strip().upper()
   role=did[5:].lower() if did.startswith('MINI-') else did.lower()
   raw_style=dict(d.get('motion_style') or {})
   raw_style.setdefault('type','music')
   raw_style.setdefault('intensity','intense')
   raw_style['algorithm']='dynamic_tempo_rhythm'
   style=normalize_style(raw_style,role)
   plan=d.get('plan')
   dur_ms=max(500,int(round(extract_peaks(audio_p)['duration']*1000/50))*50)
   if not isinstance(plan,dict) or type(plan.get('duration_ms')) is not int or abs(plan['duration_ms']-dur_ms)>50:
    raise Problem('段落计划时长与当前音频不一致')
   try:
    validate_segment_plan(plan,plan['duration_ms'],role)
    raw,diag=generate_dynamic_tempo_motion(audio_p,plan['duration_ms'],style,role=role,plan=plan)
   except ValueError as exc:raise Problem(str(exc))
   frames=parse_motion_frames(raw)
   with tempfile.NamedTemporaryFile(suffix='.sh',delete=False) as tf:
    tf.write(raw);tp=Path(tf.name)
   try:tok,_=self.server.debug_media.register(action_path=tp)
   finally:tp.unlink(missing_ok=True)
   base=self.server.free_content.public_base
   self.send_json({'action_url':f'debug-media/{tok}/motion.sh','device_action_url':f'{base}/debug-media/{tok}/motion.sh','frames':frames,'group_plan':diag['group_plan'],'group_timeline':diag['group_timeline'],'motif_catalog':diag['motif_catalog'],'warnings':[],'diagnostics':diag});return
  if path=='/api/debug/segment-templates' and not post:
   from studio.segment_templates import template_catalog
   self.send_json({'templates':template_catalog()});return
  if path=='/api/debug/render-segment-template' and post:
   from studio.segment_templates import render_segment_template
   d=self.body(128*1024)
   try:
    res=render_segment_template(
     str(d.get('doll_id') or 'MINI-WOODY'),
     str(d.get('template_id') or ''),
     int(d.get('duration_ticks') or 0),
     amplitude=float(d.get('amplitude',1.0)),
     speed_scale=float(d.get('speed_scale',1.0)),
     s4_mode=str(d.get('s4_mode') or 'auto'),
     start_joints=d.get('start_joints'),
     end_joints=d.get('end_joints'),
    )
   except (ValueError,TypeError) as exc:raise Problem(str(exc))
   self.send_json(res);return
  if path=='/api/debug/slice-preview' and post:
   import subprocess
   from studio.debug_editor import media as debug_media_audio
   from studio.ws_bridge import pack_motion_frames
   d=self.body(4*1024*1024)
   frames=d.get('frames') or []
   if not isinstance(frames,list) or not frames:raise Problem('没有可预览的动作帧')
   start_ms=max(0,int(round(float(d.get('start_ms') or 0)/50))*50)
   end_ms=int(round(float(d.get('end_ms') or 0)/50))*50
   if end_ms-start_ms<200:raise Problem('预览区间至少为 0.2 秒')
   sliced=[];t=0
   for fr in frames:
    sp=max(1,min(199,int(fr.get('speed',8))))
    dl=max(0,min(255,int(fr.get('delay',0))))
    dur=sp*50+dl*100
    a,b=t,t+dur;t=b
    if b<=start_ms or a>=end_ms:continue
    lo=max(a,start_ms);hi=min(b,end_ms)
    ticks=max(1,(hi-lo)//50)
    if ticks<=199:
     nsp,ndl=ticks,0
    else:
     nsp=198 if (ticks-198)%2==0 else 199
     ndl=min(255,(ticks-nsp)//2)
    sliced.append({'joints':list(fr['joints'][:4]),'speed':nsp,'delay':ndl,'loop':0})
   if not sliced:raise Problem('所选区间内没有动作帧')
   raw=pack_motion_frames(sliced)
   audio_p=None
   if d.get('audio_url'):
    try:audio_p=debug_media_audio(self.server,d.get('audio_url'))
    except Problem:audio_p=None
   tmp_sh=tmp_mp3=None
   try:
    with tempfile.NamedTemporaryFile(suffix='.sh',delete=False) as tf:
     tf.write(raw);tmp_sh=Path(tf.name)
    if audio_p is not None:
     with tempfile.NamedTemporaryFile(suffix='.mp3',delete=False) as af:
      tmp_mp3=Path(af.name)
     dur_s=(end_ms-start_ms)/1000.0
     subprocess.run(['ffmpeg','-v','error','-nostdin','-ss',f'{start_ms/1000.0:.3f}','-t',f'{dur_s:.3f}','-i',str(audio_p),'-vn','-ac','1','-ar','24000','-b:a','64k','-f','mp3','-y',str(tmp_mp3)],check=True,timeout=30)
    tok,_=self.server.debug_media.register(audio_path=tmp_mp3,action_path=tmp_sh)
   finally:
    if tmp_sh:tmp_sh.unlink(missing_ok=True)
    if tmp_mp3:tmp_mp3.unlink(missing_ok=True)
   base=self.server.free_content.public_base
   self.send_json({
    'audio_url':f'debug-media/{tok}/audio.mp3' if tmp_mp3 else '',
    'action_url':f'debug-media/{tok}/motion.sh',
    'device_audio_url':f'{base}/debug-media/{tok}/audio.mp3' if tmp_mp3 else '',
    'device_action_url':f'{base}/debug-media/{tok}/motion.sh',
    'duration_ms':end_ms-start_ms,'frames':len(sliced)
   });return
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
   editor_snapshot=None
   if d.get('editor_project_id'):
    with s.connect() as c:version=c.execute('SELECT * FROM debug_editor_versions WHERE project_id=? AND revision=?',(d.get('editor_project_id'),d.get('editor_revision'))).fetchone()
    if not version:raise Problem('编辑项目版本不存在，请先保存',409)
    saved=json.loads(version['data'])
    from studio.debug_editor import validate as validate_editor
    _,expected=validate_editor(saved['project'],saved['frames'],did)
    if expected!=raw_act or hashlib.sha256(Path(version['audio_path']).read_bytes()).digest()!=hashlib.sha256(raw_aud).digest():raise Problem('发布素材与编辑项目版本不一致，请重新保存后发布',409)
    editor_snapshot=saved
   frames=parse_motion_frames(raw_act)
   dur_ms=sum(f['duration_ms'] for f in frames)
   cid=str(d.get('content_id') or '').strip()
   title=str(d.get('title') or '').strip() or f'调试作品_{did}'
   meta={'duration_ms':dur_ms,'audio':{'bytes':len(raw_aud),'sha256':hashlib.sha256(raw_aud).hexdigest()},'action':{'bytes':len(raw_act),'sha256':hashlib.sha256(raw_act).hexdigest(),'frames':len(frames)}}
   if editor_snapshot:meta['editor_project']={'id':d['editor_project_id'],'revision':d['editor_revision']}
   now=time.time();fc=self.server.free_content
   from studio.free_content import parse_visible_sns,serialize_visible_sns
   visibility=str(d.get('visibility') or 'public').strip().lower()
   if visibility not in ('beta','public'):raise Problem('无效发布可见范围，仅支持 beta 或 public')
   raw_sns=d.get('visible_sns')
   if visibility=='beta':
    sns_set=parse_visible_sns(raw_sns)
    if not sns_set:
     sns_set={str(dev['sn']).strip().upper() for dev in self.server.ws_bridge.list_devices(self.actor['id']) if str(dev.get('sn','')).strip()}
    if not sns_set:raise Problem('选择内测可见时，请先绑定设备或填写至少一个设备 SN')
    visible_sns_str=serialize_visible_sns(sns_set)
   else:
    sns_set=set()
    visible_sns_str=''
   updated=False
   with fc.studio.connect() as c:
    existing=c.execute('SELECT folder,title,work_id FROM custom_free_contents WHERE content_id=?',(cid,)).fetchone() if cid.startswith('ab_') else None
    if existing:
     folder=Path(existing['folder']);folder.mkdir(parents=True,exist_ok=True)
     shutil.copyfile(audio_p,folder/'audio.mp3');shutil.copyfile(action_p,folder/'motion.sh')
     (folder/'track.json').write_text(json.dumps(meta,ensure_ascii=False))
     if editor_snapshot:(folder/'editor-project.json').write_text(json.dumps(editor_snapshot,ensure_ascii=False))
     c.execute('UPDATE custom_free_contents SET doll_id=?,title=?,duration_ms=?,enabled=1,meta=?,published_at=?,visible_sns=? WHERE content_id=?',(did,title or existing['title'],dur_ms,json.dumps(meta),now,visible_sns_str,cid))
     c.execute('DELETE FROM free_oss_assets WHERE content_id=? AND doll_id=?',(cid,did))
     updated=True
    else:
     cid='ab_'+secrets.token_hex(16)
     folder=fc.directory/cid;folder.mkdir(parents=True,exist_ok=True)
     shutil.copyfile(audio_p,folder/'audio.mp3');shutil.copyfile(action_p,folder/'motion.sh')
     (folder/'track.json').write_text(json.dumps(meta,ensure_ascii=False))
     if editor_snapshot:(folder/'editor-project.json').write_text(json.dumps(editor_snapshot,ensure_ascii=False))
     c.execute('INSERT INTO custom_free_contents(content_id,work_id,doll_id,title,duration_ms,enabled,folder,meta,created,published_at,visible_sns) VALUES(?,?,?,?,?,?,?,?,?,?,?)',(cid,cid,did,title,dur_ms,1,str(folder),json.dumps(meta),now,now,visible_sns_str))
   self.send_json({'content_id':cid,'title':title,'doll_id':did,'duration_ms':dur_ms,'updated':updated,'visibility':visibility,'visible_sns':sorted(sns_set)});return
  if path=='/ws/console' and not post:
   from studio.ws_bridge import accept_key
   sn=query.get('sn',[''])[0].strip();key=self.headers.get('Sec-WebSocket-Key','')
   if self.headers.get('Upgrade','').lower()!='websocket' or not key:raise Problem('需要 WebSocket 升级请求',400)
   if not re.fullmatch(r'[A-Za-z0-9_-]{4,60}',sn):raise Problem('无效设备 SN',400)
   if not self.server.ws_bridge.is_bound(self.actor['id'],sn):raise Problem('该设备未绑定到当前员工账号，请先输入4位配对码绑定',403)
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
   raw_query=urlsplit(self.path).query
   doll_ids=query['doll_ids'][0] if 'doll_ids' in query else ('' if 'doll_ids=' in raw_query else None)
   self.send_json(self.server.music_library.add(raw,title=title,filename=filename,doll_ids=doll_ids),201);return
  if path=='/api/music-library/rename' and post:
   d=self.body();self.send_json(self.server.music_library.rename(d.get('id'),d.get('title')));return
  if path=='/api/music-library/dolls' and post:
   d=self.body();self.send_json(self.server.music_library.update_dolls(d.get('id'),d.get('doll_ids')));return
  if path=='/api/music-library/delete' and post:
   d=self.body();self.send_json(self.server.music_library.delete(d.get('id')));return
  if path=='/api/sfx-library' and not post:self.send_json(s.sfx_library.list());return
  if path=='/api/sfx-library/prompt-catalog' and not post:self.send_json(s.sfx_library.prompt_catalog());return
  if path=='/api/sfx-library/scene-packages' and not post:self.send_json({'scene_packages':s.sfx_library.scene_packages()});return
  if path=='/api/sfx-library/llm-prompt' and post:
   d=self.body();self.send_json(s.sfx_library.generate_prompt(d.get('description'),d.get('model')));return
  if path=='/api/sfx-library/generate' and post:
   d=self.body();self.send_json(s.sfx_library.generate_draft(d.get('prompt')),201);return
  if path=='/api/sfx-library/upload' and post:
   if self.headers.get('X-Studio-Request')!='1' or self.headers.get('Content-Type')!='application/octet-stream':raise Problem('无效上传请求',403)
   origin=self.headers.get('Origin')
   if origin and urlsplit(origin).netloc!=self.headers.get('Host'):raise Problem('跨站上传被拒绝',403)
   try:size=int(self.headers.get('Content-Length','0'))
   except ValueError:raise Problem('无效上传长度')
   if not 128<=size<=32*1024*1024:raise Problem('音效大小须在 128 B～32 MB 之间',413)
   raw=self.rfile.read(size)
   if len(raw)!=size:raise Problem('上传不完整')
   filename=query.get('filename',[''])[0]
   self.send_json(s.sfx_library.upload_draft(raw,filename=filename),201);return
  if path=='/api/sfx-library/waveform' and not post:
   tid=query.get('id',[''])[0];is_draft=query.get('draft',[''])[0]=='1'
   self.send_json(s.sfx_library.waveform(tid,is_draft));return
  if path=='/api/sfx-library/trim' and post:
   d=self.body()
   self.send_json(s.sfx_library.trim(d.get('id'),is_draft=bool(d.get('draft')),start_s=d.get('start_s',0),end_s=d.get('end_s'),gain_db=d.get('gain_db',0),fade_in_s=d.get('fade_in_s',0),fade_out_s=d.get('fade_out_s',0)));return
  if path=='/api/sfx-library/save' and post:
   d=self.body();self.send_json(s.sfx_library.save_draft(d.get('draft_id'),d.get('title'),d.get('tag'),d.get('prompt',''),d.get('doll_ids'),role=d.get('role','foley'),tier=d.get('tier','extended')),201);return
  if path=='/api/sfx-library/update' and post:
   d=self.body();self.send_json(s.sfx_library.update(d.get('id'),d.get('title'),d.get('tag'),d.get('doll_ids')));return
  if path=='/api/sfx-library/dolls' and post:
   d=self.body();self.send_json(s.sfx_library.update_dolls(d.get('id'),d.get('doll_ids')));return
  if path=='/api/sfx-library/approve' and post:
   d=self.body();self.send_json(s.sfx_library.approve(d.get('id')));return
  if path=='/api/sfx-library/delete' and post:
   d=self.body();self.send_json(s.sfx_library.delete(d.get('id')));return
  if path=='/api/bgm-library' and not post:self.send_json(s.bgm_library.list());return
  if path=='/api/bgm-library/llm-prompt' and post:
   d=self.body();self.send_json(s.bgm_library.generate_prompt(d.get('description'),d.get('model')));return
  if path=='/api/bgm-library/generate' and post:
   d=self.body();self.send_json(s.bgm_library.generate_draft(d.get('prompt')),201);return
  if path=='/api/bgm-library/upload' and post:
   if self.headers.get('X-Studio-Request')!='1' or self.headers.get('Content-Type')!='application/octet-stream':raise Problem('无效上传请求',403)
   origin=self.headers.get('Origin')
   if origin and urlsplit(origin).netloc!=self.headers.get('Host'):raise Problem('跨站上传被拒绝',403)
   try:size=int(self.headers.get('Content-Length','0'))
   except ValueError:raise Problem('无效上传长度')
   if not 128<=size<=32*1024*1024:raise Problem('背景音乐大小须在 128 B～32 MB 之间',413)
   raw=self.rfile.read(size)
   if len(raw)!=size:raise Problem('上传不完整')
   filename=query.get('filename',[''])[0]
   self.send_json(s.bgm_library.upload_draft(raw,filename=filename),201);return
  if path=='/api/bgm-library/save' and post:
   d=self.body();self.send_json(s.bgm_library.save_draft(d.get('draft_id'),d.get('name'),d.get('mood',''),d.get('prompt','')),201);return
  if path=='/api/bgm-library/update' and post:
   d=self.body();self.send_json(s.bgm_library.update(d.get('id'),d.get('name'),d.get('mood','')));return
  if path=='/api/bgm-library/delete' and post:
   d=self.body();self.send_json(s.bgm_library.delete(d.get('id')));return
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
   if path=='/api/custom/generate':self.send_json(manager.generate(d.get('id'),d.get('revision'),d.get('model'),mode=d.get('mode','generate'),feedback=d.get('feedback','')));return
   if path in ('/api/custom/prepare','/api/custom/publish'):
    vis_sns=None
    if path.endswith('/publish'):
     from studio.free_content import parse_visible_sns
     vis=str(d.get('visibility') or 'public').strip().lower()
     if vis=='beta':
      sns_set=parse_visible_sns(d.get('visible_sns'))
      if not sns_set:
       sns_set={str(dev['sn']).strip().upper() for dev in self.server.ws_bridge.list_devices(self.actor['id']) if str(dev.get('sn','')).strip()}
      if not sns_set:raise Problem('选择内测可见时，请先在舵机调试台绑定设备或填写至少一个设备 SN')
      vis_sns=sorted(sns_set)
     else:
      vis_sns=[]
    self.send_json(manager.start(d.get('id'),d.get('revision'),d.get('model'),d.get('rate',1.),path.endswith('/publish'),visible_sns=vis_sns));return
   if path=='/api/custom/preview-audio':self.send_json(manager.preview_audio_edit(d.get('asset'),d));return
   if path=='/api/custom/audio-edit':self.send_json(manager.apply_audio_edit(d.get('id'),d.get('revision'),d));return
   if path=='/api/custom/import':self.send_json(manager.import_files(d.get('files')));return
   if path=='/api/custom/import-music-library':
    music_ids=d.get('music_ids') or ([d.get('music_id')] if d.get('music_id') else [])
    if not isinstance(music_ids,list) or not 1<=len(music_ids)<=50:raise Problem('请选择 1～50 首音乐')
    mode=str(d.get('performance_mode') or 'solo').strip().lower()
    if mode not in ('solo','pair'):mode='solo'
    main_role=str(d.get('main_role') or 'woody').strip().lower()
    partner=str(d.get('partner') or '').strip().lower() if mode=='pair' else None
    if mode=='pair' and (not partner or partner==main_role):raise Problem('双角色创作请选择两位不同的玩偶')
    base_title=str(d.get('title') or '').strip()
    ms=d.get('motion_style') or {'type':'dialogue','intensity':'natural'}
    entries=[]
    for mid in music_ids:
     track=self.server.music_library.get(str(mid).strip())
     raw=self.server.music_library.read_bytes(track['id'])
     up=manager.upload(raw)
     stem=track['title']
     title=(base_title if len(music_ids)==1 and base_title else (f"{base_title}_{stem}" if base_title else stem))[:100]
     entry={'creation_mode':'custom','performance_mode':mode,'main_role':main_role,'partner':partner,'title':title,'lines':[{'speaker_id':main_role,'audio_source':'upload','audio_asset_id':up['fingerprint'],'emotion':'neutral','text':''}]}
     if mode=='solo':entry['motion_style']=ms
     entries.append(entry)
    self.send_json(manager.import_files([{'name':'music-library-import.json','data':{'schema_version':2,'entries':entries}}]));return
   if path=='/api/custom/dual-focus':
    wid=str(d.get('id') or '').strip();rev=int(d.get('revision') or 0)
    segs=d.get('focus_segments')
    alg=d.get('dual_algorithm')
    has_tl='timeline_text' in d
    if segs is None and alg is None and 'dual_instruments' not in d and not has_tl:raise Problem('请提供焦点分段、双角色算法、时间戳文本或乐器绑定')
    w=manager.get(wid)
    new_data={**w['data']}
    if has_tl:
     tl_text=str(d.get('timeline_text') or '')[:8000]
     new_data['dual_timeline_text']=tl_text
     if segs is None:new_data.pop('dual_focus_segments',None)
    if isinstance(segs,list) and segs:new_data['dual_focus_segments']=segs
    if alg is not None:
     from studio.dual_dance import normalize_dual_algorithm
     new_data['dual_algorithm']=normalize_dual_algorithm(alg)
    if 'dual_instruments' in d:new_data['dual_instruments']=d['dual_instruments']
    saved=manager.save(wid,rev,new_data)
    if d.get('auto_prepare',True):
     self.send_json(manager.start(saved['id'],saved['revision'],'upload',1.));return
    self.send_json(saved);return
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
  if path=='/api/releases/title' and post:
   d=self.body();self.send_json(self.server.publisher.rename(d.get('version'),d.get('script_id'),d.get('title'),d.get('channel','peer'),d.get('content_id')));return
  if path=='/api/releases/visibility' and post:
   from studio.content_releases import ContentReleases
   from studio.free_content import parse_visible_sns
   d=self.body()
   vis=str(d.get('visibility') or 'public').strip().lower()
   sns=d.get('visible_sns')
   if vis=='beta' and not parse_visible_sns(sns):
    sns=[str(dev['sn']).strip().upper() for dev in self.server.ws_bridge.list_devices(self.actor['id']) if str(dev.get('sn','')).strip()]
   self.send_json(ContentReleases(s).set_visibility(d.get('channel','app_free'),d.get('content_id'),vis,sns));return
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
  if (path.startswith('/media/') or path.startswith('/tts-media/') or path.startswith('/published-media/') or path.startswith('/release-media/') or path.startswith('/batch-media/') or path.startswith('/custom-media/') or path.startswith('/custom-preview/') or path.startswith('/audiobook-media/') or path.startswith('/user-mix-preview/') or path.startswith('/music-library-media/') or path.startswith('/sfx-library-media/') or path.startswith('/bgm-library-media/')) and not post:
   if path.startswith('/bgm-library-media/'):
    f=s.bgm_library.media_path(path[len('/bgm-library-media/'):])
   elif path.startswith('/sfx-library-media/'):
    f=s.sfx_library.media_path(path[len('/sfx-library-media/'):])
   elif path.startswith('/music-library-media/'):
    match=re.fullmatch(r'/music-library-media/(ml_[0-9a-f]{16})\.mp3',path)
    if not match:raise Problem('音乐不存在',404)
    kind,target=self.server.music_library.audio_response(match[1])
    if kind=='redirect':
     self.send_response(302)
     self.send_header('Location',target)
     self.send_header('Cache-Control','no-store')
     self.send_header('Content-Length','0')
     self.end_headers()
     return
    f=target
   elif path.startswith('/user-mix-preview/'):
    match=re.fullmatch(r'/user-mix-preview/([a-f0-9-]{36})\.mp3',path)
    if not match:raise Problem('混音不存在',404)
    w=self.server.user_creation.get(match[1])
    if not w['job_id']:raise Problem('混音尚未完成',404)
    f=s.data_dir/'publication-jobs'/w['job_id']/'pack/preview.mp3'
   elif path.startswith('/release-media/'):
    match=re.fullmatch(r'/release-media/(app_free|audiobook)/((?:ab|pd)_[a-f0-9]{32})/(audio\.mp3|motion\.sh|main_motion\.sh|partner_motion\.sh)',path)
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
