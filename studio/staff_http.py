"""Employee console API and local content snapshots for operation history."""
import hmac
from urllib.parse import parse_qs,urlsplit
from .core import Problem
from .staff import SESSION_SECONDS,ROLES


def cookie(handler,token,seconds=SESSION_SECONDS):
 secure='; Secure' if handler.client_address[0] in ('127.0.0.1','::1') and handler.headers.get('X-Forwarded-Proto')=='https' else ''
 return {'Set-Cookie':f'studio_session={token}; HttpOnly; SameSite=Strict; Path={handler.server.cookie_path}; Max-Age={seconds}{secure}'}


def handle(handler,post):
 path=urlsplit(handler.path).path;staff=handler.server.staff
 if path=='/api/auth/status' and not post:
  handler.send_json({'setup_required':not staff.configured(),'user':handler.actor});return True
 if path in ('/api/login','/api/auth/setup') and post:
  d=handler.body();staff.throttle(handler.ip(),d.get('username',''))
  if path.endswith('/setup'):
   if staff.configured():raise Problem('管理员已创建，请使用员工账号登录',409)
   code=d.get('code')
   if not isinstance(code,str) or not hmac.compare_digest(code.encode(),handler.server.access_code.encode()):raise Problem('初始化访问码不正确',401)
   user=staff.create(d,bootstrap=True);token=staff.session(user['id'])
  else:token,user=staff.login(d.get('username'),d.get('password'))
  handler.actor=user
  if handler.operation:handler.operation['actor']=user
  handler.send_json({'ok':True,'user':user},extra=cookie(handler,token));return True
 if not path.startswith('/api/auth/') and not path.startswith('/api/staff/') and path!='/api/logout':return False
 if not handler.actor:raise Problem('请使用员工账号登录',401)
 if path=='/api/logout' and post:
  handler.body();staff.logout(handler.session_token());handler.send_json({'ok':True},extra=cookie(handler,'',0));return True
 if path=='/api/auth/me' and not post:handler.send_json({'user':handler.actor});return True
 if path=='/api/auth/password' and post:
  d=handler.body();staff.throttle(handler.ip(),handler.actor['username'])
  token,user=staff.change_password(handler.actor,d.get('old_password'),d.get('new_password'))
  handler.send_json({'ok':True,'user':user},extra=cookie(handler,token));return True
 if handler.actor['must_change_password']:raise Problem('首次登录或重置密码后，请先修改密码',403,password_change_required=True)
 if path=='/api/staff/audit' and not post:
  handler.send_json(staff.records(handler.actor,parse_qs(urlsplit(handler.path).query)));return True
 if handler.actor['role']!='admin':raise Problem('仅管理员可管理员工账号',403)
 if path=='/api/staff/users' and not post:handler.send_json({'users':staff.list_users(),'roles':ROLES});return True
 if path=='/api/staff/users/create' and post:handler.send_json({'user':staff.create(handler.body())},201);return True
 if path=='/api/staff/users/update' and post:handler.send_json({'user':staff.update(handler.body(),handler.actor)});return True
 if path=='/api/staff/users/reset-password' and post:
  d=handler.body()
  if d.get('id')==handler.actor['id']:raise Problem('请在“我的账号”中修改自己的密码')
  handler.send_json({'user':staff.reset_password(d.get('id'),d.get('password'))});return True
 raise Problem('账号接口不存在',404)


def snapshot(handler,data):
 """Read local state before writes. Never call a provider/device RPC for audit."""
 path=urlsplit(handler.path).path;s=handler.server.studio;id=data.get('id');result={}
 if path.startswith('/api/staff/users/') and id:
  try:return handler.server.staff.user(id)
  except Problem:return {}
 if path in ('/api/card','/api/draft','/api/generate','/api/tts','/api/audio-prompt','/api/publish') and data.get('source'):
  try:
   result['card']=s.card(data['source'])
   if data.get('partner'):result['draft']=s.draft(data['source'],data['partner'])
  except Problem:pass
  return result
 table=None
 for prefix,name in [('/api/debug/project/','debug_editor_projects'),('/api/custom/group/','custom_groups'),('/api/custom/','custom_works'),('/api/user-creation/','custom_works'),('/api/batches/','batches'),('/api/music-library/','music_library'),('/api/custom-styles/','custom_style_presets'),('/api/audiobooks/','audiobook_imports')]:
  if path.startswith(prefix):table=name;break
 if table and isinstance(id,str):
  db=s
  # Audiobooks may use the public Studio even when private App content is separate.
  if table=='audiobook_imports':db=handler.server.app_content.audiobooks.studio
  with db.connect() as c:
   row=c.execute('SELECT * FROM '+table+' WHERE id=?',(id,)).fetchone()
   if row:
    result=dict(row)
    for key,value in result.items():
     if isinstance(value,str) and value.startswith(('{','[')):
      try:
       import json
       result[key]=json.loads(value)
      except ValueError:pass
 return result
