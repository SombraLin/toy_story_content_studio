"""HTTP adapter kept outside browser cookie APIs."""
import json,re
from urllib.parse import urlsplit,parse_qs
from .core import Problem
from .app_content import fail

def handle(handler,post):
 manager=handler.server.app_content;url=urlsplit(handler.path);path=url.path;query=parse_qs(url.query)
 def send_asset(raw,kind):
  start,end,status=0,len(raw)-1,200;extra={'Accept-Ranges':'bytes'}
  requested=handler.headers.get('Range')
  if requested and kind=='audio/mpeg':
   try:
    if not requested.startswith('bytes=') or ',' in requested:raise ValueError()
    a,b=requested[6:].split('-')
    if not a:
     count=int(b)
     if count<=0:raise ValueError()
     start=max(0,len(raw)-count)
    else:
     start=int(a)
     if b:end=min(end,int(b))
    if not 0<=start<=end<len(raw):raise ValueError()
   except (ValueError,TypeError):fail('INVALID_ARGUMENT','无效音频范围',416)
   status=206;extra['Content-Range']=f'bytes {start}-{end}/{len(raw)}'
  handler.headers_out(status,kind,end-start+1,extra)
  if handler.command!='HEAD':handler.wfile.write(raw[start:end+1])
 def send_redirect(location):
  handler.send_response(302)
  handler.send_header('Location',location)
  handler.send_header('Cache-Control','no-store')
  handler.send_header('Content-Length','0')
  handler.end_headers()
 def body():
  if handler.headers.get('Content-Type','').split(';')[0]!='application/json':fail('INVALID_ARGUMENT','请求须为 JSON',415)
  try:size=int(handler.headers.get('Content-Length','0'));data=json.loads(handler.rfile.read(size)) if 0<size<=512*1024 else None
  except (ValueError,UnicodeError):data=None
  if not isinstance(data,dict):fail('INVALID_ARGUMENT','JSON 请求不合法')
  return data
 try:
  if path.startswith('/api/v1/device/role-tracks/') and not post:
   raw,kind=manager.public_track(path.removeprefix('/api/v1/device/role-tracks/'));handler.headers_out(200,kind,len(raw))
   if handler.command!='HEAD':handler.wfile.write(raw)
   return
  if path.startswith('/api/v1/device/user-playbacks/'):
   m=re.fullmatch(r'/api/v1/device/user-playbacks/(act_[0-9a-f]{32})/(events|assets/(.+))',path)
   if not m:fail('INVALID_ARGUMENT','无效播放地址',404)
   if m[2]=='events' and post:handler.send_json(manager.event(m[1],handler.headers,body()));return
   if not post and m[3]:
    raw,kind=manager.asset(m[1],handler.headers,m[3]);send_asset(raw,kind)
    return
   fail('INVALID_ARGUMENT','请求方法不支持',405)
  free_asset=re.fullmatch(r'/api/v1/free-playbacks/([A-Za-z0-9_-]{32})/(audio\.mp3|motion\.sh)',path)
  if free_asset and not post:
   file,kind=handler.server.free_content.asset(free_asset[1],free_asset[2]);send_asset(file.read_bytes(),kind);return
  creation_asset=re.fullmatch(r'/api/v1/creation-playbacks/([A-Za-z0-9_-]{32})/(audio\.mp3|motion\.sh)',path)
  if creation_asset and not post:
   file,kind=manager.creation_asset(*creation_asset.groups());send_asset(file.read_bytes(),kind);return
  analysis=re.fullmatch(r'/api/v1/dialogue-analysis/([A-Za-z0-9_-]{32})/audio\.mp3',path)
  if analysis and not post:
   send_asset(manager.dialogue_analysis_asset(analysis[1]).read_bytes(),'audio/mpeg');return
  owner=manager.accounts.verify(handler.headers)
  if path=='/api/v1/free-contents' and not post:
   handler.send_json(handler.server.free_content.listing(query.get('doll_id',[''])[0],device_sn=query.get('device_sn',[''])[0],headers=handler.headers,partner_doll_id=query.get('partner_doll_id',[''])[0]));return
  pair_act=re.fullmatch(r'/api/v1/free-contents/((?:pc_[0-9]{1,5}_[0-9]{1,2})|(?:pd_[a-f0-9]{32}))/activations(?:/(act_[0-9a-f]{32})(?:/(cancel))?)?',path)
  if pair_act:
   pid,aid,cancel=pair_act.groups()
   if aid:
    a=manager.activation(aid,owner)
    data=a.get('data') or {}
    actual_pid=(data.get('pair_source') or {}).get('public_content_id') or (data.get('pair_dance') or {}).get('content_id')
    if actual_pid!=pid:fail('CONTENT_NOT_AUTHORIZED','激活与内容不匹配',403)
    if (cancel and not post) or (not cancel and post):fail('INVALID_ARGUMENT','请求方法不支持',405)
    handler.send_json(manager.cancel(aid,owner) if cancel else manager.state(aid,owner));return
   if post:
    handler.send_json(handler.server.free_content.activate_pair(owner,handler.headers,pid,body(),handler.headers.get('Idempotency-Key')),201);return
   fail('INVALID_ARGUMENT','请求方法不支持',405)
  free_play=re.fullmatch(r'/api/v1/free-contents/((?:ab_[a-f0-9]{32})|(?:rc_[0-9]{1,5}_[0-9]{1,2}))/playback',path)
  if free_play and post:
   handler.send_json(handler.server.free_content.playback(owner,handler.headers,free_play[1],body()),201);return

  if path=='/api/v1/user-creations/playlist':
   if post:handler.send_json(manager.change_playlist(owner,handler.headers,body()))
   else:handler.send_json(manager.playlist(owner,handler.headers,{'sn':query.get('device_sn',[''])[0],'doll_id':query.get('doll_id',[''])[0]}))
   return
  if path=='/api/v1/user-creations/dialogue' and post:
   payload={'device':{'sn':query.get('device_sn',[''])[0],'doll_id':query.get('doll_id',[''])[0]},'title':query.get('title',[''])[0]}
   manager.accounts.owns(handler.headers,[m['sn'] for m in manager.participants(payload)])
   try:size=int(handler.headers.get('Content-Length','0'))
   except ValueError:size=0
   if not 0<size<=64*1024*1024:fail('INVALID_ARGUMENT','请选择 64 MB 以内的音频',413)
   raw=handler.rfile.read(size)
   if len(raw)!=size:fail('INVALID_ARGUMENT','音频未上传完整，请重试')
   handler.send_json(manager.create_dialogue(owner,handler.headers,payload,raw,handler.headers.get('Idempotency-Key')),202);return
  dialogue=re.fullmatch(r'/api/v1/user-creations/(uc_[0-9a-f]{32})/dialogue/(audio|draft|confirm)',path)
  if dialogue:
   id,action=dialogue.groups();row=manager.row(id,owner)
   if row['body'].get('creation_kind')!='dialogue_audio':fail('INVALID_ARGUMENT','不是对白作品',409)
   if action=='audio' and not post:
    local_audio=manager.dialogue_folder(id)/'audio.mp3'
    if local_audio.is_file():send_asset(local_audio.read_bytes(),'audio/mpeg')
    else:
     oss_url=manager.creation_audio_oss_url(id)
     if not oss_url:fail('CONTENT_NOT_READY','原声文件不存在',404)
     send_redirect(oss_url)
    return
   if action=='draft' and post:handler.send_json(manager.edit_dialogue(owner,handler.headers,id,body()));return
   if action=='confirm' and post:handler.send_json(manager.confirm_dialogue(owner,handler.headers,id,body(),handler.headers.get('Idempotency-Key')),202);return
   fail('INVALID_ARGUMENT','请求方法不支持',405)
  if path=='/api/v1/user-creations/music/styles' and not post:
   handler.send_json(manager.music_styles(query.get('doll_id',[''])[0],query.get('mode',['single'])[0],custom_presets=handler.server.custom_style_presets));return
  if path=='/api/v1/user-creations/music/library' and not post:
   filter_dolls=[d for d in (query.get('doll_id',[''])[0],query.get('partner_doll_id',[''])[0]) if str(d).strip()]
   handler.send_json(handler.server.music_library.app_list(filter_dolls or None));return
  lib_audio=re.fullmatch(r'/api/v1/user-creations/music/library/(ml_[0-9a-f]{16})/audio\.mp3',path)
  if lib_audio and not post:
   kind,target=handler.server.music_library.audio_response(lib_audio[1])
   if kind=='redirect':send_redirect(target)
   else:send_asset(target.read_bytes(),'audio/mpeg')
   return
  if path=='/api/v1/user-creations/music' and post:
   if handler.headers.get('Content-Type','').split(';')[0]=='application/json':
    handler.send_json(manager.create_music_from_library(owner,handler.headers,body(),handler.headers.get('Idempotency-Key'),handler.server.music_library,custom_presets=handler.server.custom_style_presets),202);return
   first={'sn':query.get('device_sn',[''])[0],'doll_id':query.get('doll_id',[''])[0]};peer_sn=query.get('partner_sn',[''])[0]
   payload={'device':first,'partner':{'sn':peer_sn,'doll_id':query.get('partner_doll_id',[''])[0]} if peer_sn else None,'title':query.get('title',[''])[0]}
   style_id=query.get('style',[''])[0].strip()
   if style_id:payload['style']=style_id
   raw_cp=query.get('custom_params',[''])[0].strip()
   if raw_cp:
    try:payload['custom_params']=json.loads(raw_cp)
    except ValueError:fail('INVALID_ARGUMENT','自定义动作参数格式错误')
   manager.accounts.owns(handler.headers,[m['sn'] for m in manager.participants(payload)])
   try:size=int(handler.headers.get('Content-Length','0'))
   except ValueError:size=0
   if not 0<size<=64*1024*1024:fail('INVALID_ARGUMENT','请选择 64 MB 以内的音乐',413)
   raw=handler.rfile.read(size)
   if len(raw)!=size:fail('INVALID_ARGUMENT','音乐未上传完整，请重试')
   handler.send_json(manager.create_music(owner,handler.headers,payload,raw,handler.headers.get('Idempotency-Key'),custom_presets=handler.server.custom_style_presets),202);return
  if path=='/api/v1/user-creations':
   if post:handler.send_json(manager.create(owner,handler.headers,body(),handler.headers.get('Idempotency-Key')),202)
   else:handler.send_json(manager.listing(owner,query.get('device_sn',[''])[0],query.get('cursor',[''])[0],query.get('limit',['20'])[0],query.get('doll_id',[''])[0],query.get('creation_kind',[''])[0]))
   return
  if path=='/api/v1/audiobooks' and not post:
   from .app_content import serial
   sn=query.get('device_sn',[''])[0];sn=serial(sn) if sn else ''
   handler.send_json({'contents':manager.audiobooks.app_listing(sn,query.get('doll_id',[''])[0])});return
  book=re.fullmatch(r'/api/v1/(?:user-creations|audiobooks)/((?:ab_[0-9a-f]{32})|(?:rc_[0-9]{1,5}_[0-9]{1,2}))(?:/(playback|activations)(?:/(act_[0-9a-f]{32})(?:/(cancel))?)?)?',path)
  if book:
   id,action,activation,cancel=book.groups()
   if activation:
    if manager.activation(activation,owner)['content_id']!=id:fail('CONTENT_NOT_AUTHORIZED','激活与章节不匹配',403)
    if (cancel and not post) or (not cancel and post):fail('INVALID_ARGUMENT','请求方法不支持',405)
    handler.send_json(manager.cancel(activation,owner) if cancel else manager.state(activation,owner));return
   if action=='playback' and post:
    data=body()
    if set(data)-{'device','partner'}:fail('INVALID_ARGUMENT','播放仅接受设备信息')
    if data.get('partner') is not None:fail('INVALID_ARGUMENT','当前内容仅支持单设备播放')
    res=handler.server.free_content.playback(owner,handler.headers,id,{'device':data.get('device')})
    handler.send_json({'content_id':id,'participants':[{'sn':res['device_sn'],'doll_id':res['doll_id'],'audio_url':res['audio_url'],'action_url':res['action_url'],'duration_ms':res['duration_ms']}]});return
   detail=manager.audiobooks.app_detail(id)
   if action=='activations' and post:
    data=body()
    if set(data)-{'device','partner'}:fail('INVALID_ARGUMENT','激活仅接受设备信息')
    members=manager.participants(data)
    if len(members)!=1 or members[0]['doll_id'] not in detail.get('target_doll_ids',['MINI-WOODY']):fail('DOLL_MISMATCH','当前章节未适配该玩偶',409)
    manager.accounts.owns(handler.headers,[members[0]['sn']])
    handler.send_json(manager.activate_members(owner,handler.headers,id,members,handler.headers.get('Idempotency-Key'),1),201);return
   if action is None and not post:handler.send_json(manager.audiobooks.app_detail(id,query.get('device_sn',[''])[0],query.get('doll_id',[''])[0]));return
   fail('INVALID_ARGUMENT','请求方法不支持',405)
  match=re.fullmatch(r'/api/v1/user-creations/(uc_[0-9a-f]{32})(?:/(retry|draft|refine|confirm|playback|delete|activations)(?:/(act_[0-9a-f]{32})(?:/(cancel))?)?)?',path)
  if not match:fail('INVALID_ARGUMENT','接口不存在',404)
  id,action,activation,cancel=match.groups();row=manager.row(id,owner)
  if activation:
   if manager.activation(activation,owner)['content_id']!=id:fail('CONTENT_NOT_AUTHORIZED','激活与内容不匹配',403)
   handler.send_json(manager.cancel(activation,owner) if cancel and post else manager.state(activation,owner));return
  if action=='delete' and post:handler.send_json(manager.delete(owner,handler.headers,id));return
  if action=='playback' and post:handler.send_json(manager.creation_playback(owner,handler.headers,id,body()));return
  if action=='draft' and post:handler.send_json(manager.edit(owner,handler.headers,id,body()));return
  if action=='refine' and post:handler.send_json(manager.refine(owner,handler.headers,id,body(),handler.headers.get('Idempotency-Key')),202);return
  if action=='confirm' and post:handler.send_json(manager.confirm(owner,handler.headers,id,body(),handler.headers.get('Idempotency-Key')),202);return
  if action=='retry' and post:
   manager.accounts.owns(handler.headers,[m['sn'] for m in manager.participants(row['body'])])
   def retry():
    if manager.row(id,owner)['status']!='failed':fail('CONTENT_NOT_READY','只有失败任务可重试',409)
    manager.update(id,'queued')
    import threading
    threading.Thread(target=manager.generate,args=(id,),daemon=True).start()
    return {'content_id':id,'status':'queued'}
   handler.send_json(manager.idem(owner,'retry/'+id,handler.headers.get('Idempotency-Key'),{},retry),202);return
  if action=='activations' and post:handler.send_json(manager.activate(owner,handler.headers,id,body(),handler.headers.get('Idempotency-Key')),201);return
  if action is None and not post:handler.send_json(manager.detail(id,owner));return
  fail('INVALID_ARGUMENT','请求方法不支持',405)
 except Problem as exc:handler.send_json({'error':{'code':exc.extra.get('code','INVALID_ARGUMENT'),'message':str(exc),'retryable':exc.status in (429,503),'request_id':handler.headers.get('X-Request-ID','')}},exc.status)
