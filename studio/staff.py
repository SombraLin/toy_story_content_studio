"""Console employee identities and durable, append-only operation evidence.

Separate from App customer identities. Credentials and raw media never enter logs.
"""
import contextvars
from contextlib import contextmanager
import hashlib
import hmac
import json
import math
import re
import secrets
import sqlite3
import threading
import time
from pathlib import Path
from .core import Problem

SESSION_SECONDS = 8 * 3600
ROLES = {'admin': '管理员', 'staff': '内容员工'}
CURRENT = contextvars.ContextVar('staff_operation', default=None)
PRIVATE = re.compile(r'password|passwd|secret|token|authorization|cookie|access.?code|^code$|api.?key', re.I)


class AuditUnavailable(Exception):pass


def clean(value):
 if isinstance(value, dict):return {str(k): '[已隐藏]' if PRIVATE.search(str(k)) else clean(v) for k,v in value.items()}
 if isinstance(value, (list, tuple)):return [clean(v) for v in value]
 if isinstance(value, Path):return str(value)
 if isinstance(value,float) and not math.isfinite(value):return str(value)
 if isinstance(value, (str,int,float,bool)) or value is None:return value
 return str(value)


def evidence(value):
 value=clean(value);raw=json.dumps(value,ensure_ascii=False,sort_keys=True)
 if len(raw.encode())>1024*1024:
  keys=('task_id','worker','id','content_id','revision','status','job_id','error','http_status')
  summary={key:value[key] for key in keys if key in value} if isinstance(value,dict) else {}
  if isinstance(value,dict) and isinstance(value.get('result'),dict):summary['result']={key:value['result'][key] for key in keys if key in value['result']}
  return {**summary,'sha256':hashlib.sha256(raw.encode()).hexdigest(),'bytes':len(raw.encode()),'preview':raw[:16000],'truncated':True}
 return json.loads(raw)


def password_hash(password):
 if not isinstance(password,str) or not 12<=len(password)<=128:raise Problem('密码须为 12～128 个字符')
 salt=secrets.token_hex(16)
 digest=hashlib.scrypt(password.encode(),salt=bytes.fromhex(salt),n=32768,r=8,p=1,maxmem=64*1024*1024).hex()
 return 'scrypt$'+salt+'$'+digest


def password_matches(password,stored):
 if not isinstance(password,str) or len(password)>128:return False
 _,salt,digest=stored.split('$')
 return hmac.compare_digest(digest,hashlib.scrypt(password.encode(),salt=bytes.fromhex(salt),n=32768,r=8,p=1,maxmem=64*1024*1024).hex())


class Staff:
 def __init__(self,data_dir):
  self.path=Path(data_dir)/'staff.sqlite3';self.lock=threading.RLock()
  with self.connect() as c:
   c.executescript('''
    PRAGMA journal_mode=WAL;
    CREATE TABLE IF NOT EXISTS staff_users(
     id TEXT PRIMARY KEY,username TEXT NOT NULL UNIQUE,name TEXT NOT NULL,role TEXT NOT NULL,
     password_hash TEXT NOT NULL,enabled INTEGER NOT NULL,must_change_password INTEGER NOT NULL,
     created REAL NOT NULL,updated REAL NOT NULL,last_login REAL);
    CREATE TABLE IF NOT EXISTS staff_sessions(
     digest TEXT PRIMARY KEY,user_id TEXT NOT NULL REFERENCES staff_users(id),expires REAL NOT NULL);
    CREATE TABLE IF NOT EXISTS staff_login_attempts(key TEXT NOT NULL,created REAL NOT NULL);
    CREATE INDEX IF NOT EXISTS staff_attempts_key ON staff_login_attempts(key,created);
    CREATE TABLE IF NOT EXISTS staff_audit(
     seq INTEGER PRIMARY KEY AUTOINCREMENT,operation_id TEXT NOT NULL,stage TEXT NOT NULL,
     created REAL NOT NULL,actor_id TEXT,actor_name TEXT,username TEXT,role TEXT,
     action TEXT NOT NULL,status TEXT NOT NULL,ip TEXT,details TEXT NOT NULL);
    CREATE INDEX IF NOT EXISTS staff_audit_operation ON staff_audit(operation_id,seq);
    CREATE INDEX IF NOT EXISTS staff_audit_actor ON staff_audit(actor_id,seq);
    CREATE TRIGGER IF NOT EXISTS staff_audit_no_update BEFORE UPDATE ON staff_audit
     BEGIN SELECT RAISE(ABORT,'Audit records are append-only'); END;
    CREATE TRIGGER IF NOT EXISTS staff_audit_no_delete BEFORE DELETE ON staff_audit
     BEGIN SELECT RAISE(ABORT,'Audit records are append-only'); END;
   ''')
  self.path.chmod(0o600)
  self.dummy=password_hash(secrets.token_urlsafe(24))

 @contextmanager
 def connect(self):
  c=sqlite3.connect(self.path,timeout=20);c.row_factory=sqlite3.Row;c.execute('PRAGMA foreign_keys=ON')
  try:
   with c:yield c
  finally:c.close()

 def configured(self):
  with self.connect() as c:return bool(c.execute('SELECT 1 FROM staff_users LIMIT 1').fetchone())

 @staticmethod
 def public(row):return {k:row[k] for k in ('id','username','name','role','enabled','must_change_password','created','updated','last_login')}

 def user(self,id):
  with self.connect() as c:row=c.execute('SELECT * FROM staff_users WHERE id=?',(id,)).fetchone()
  if not row:raise Problem('员工不存在',404)
  return self.public(row)

 def throttle(self,ip,username):
  now=time.time();keys=['ip:'+ip,'user:'+str(username).strip().lower()[:64]]
  with self.connect() as c:
   c.execute('BEGIN IMMEDIATE');c.execute('DELETE FROM staff_login_attempts WHERE created<?',(now-900,))
   if any(c.execute('SELECT COUNT(*) FROM staff_login_attempts WHERE key=? AND created>?',(key,now-60)).fetchone()[0]>=limit for key,limit in zip(keys,(60,8))):raise Problem('登录尝试过于频繁，请一分钟后重试',429)
   c.executemany('INSERT INTO staff_login_attempts VALUES(?,?)',[(key,now) for key in keys])

 def create(self,data,bootstrap=False):
  username=str(data.get('username','')).strip().lower();name=data.get('name','');role='admin' if bootstrap else data.get('role','staff')
  if not re.fullmatch(r'[a-z0-9][a-z0-9_.-]{2,39}',username):raise Problem('账号须为 3～40 位小写字母、数字、点、横线或下划线')
  if not isinstance(name,str) or not 1<=len(name.strip())<=40:raise Problem('姓名须为 1～40 个字符')
  if role not in ROLES:raise Problem('无效员工权限')
  hashed=password_hash(data.get('password'));now=time.time();id='staff_'+secrets.token_hex(12)
  try:
   with self.connect() as c:
    c.execute('BEGIN IMMEDIATE')
    if bootstrap and c.execute('SELECT 1 FROM staff_users LIMIT 1').fetchone():raise Problem('管理员已创建，请使用员工账号登录',409)
    c.execute('INSERT INTO staff_users VALUES(?,?,?,?,?,?,?,?,?,NULL)',(id,username,name.strip(),role,hashed,1,0 if bootstrap else 1,now,now))
  except sqlite3.IntegrityError:raise Problem('该员工账号已存在',409) from None
  return self.user(id)

 def login(self,username,password):
  username=username.strip().lower() if isinstance(username,str) else ''
  with self.connect() as c:row=c.execute('SELECT * FROM staff_users WHERE username=?',(username,)).fetchone()
  valid=password_matches(password,row['password_hash'] if row else self.dummy)
  if not valid or not row or not row['enabled']:raise Problem('账号或密码不正确，或账号已停用',401)
  token=self.session(row['id'])
  with self.connect() as c:c.execute('UPDATE staff_users SET last_login=? WHERE id=?',(time.time(),row['id']))
  return token,self.user(row['id'])

 def session(self,id):
  token=secrets.token_urlsafe(32)
  with self.connect() as c:
   c.execute('DELETE FROM staff_sessions WHERE expires<?',(time.time(),))
   c.execute('INSERT INTO staff_sessions VALUES(?,?,?)',(hashlib.sha256(token.encode()).hexdigest(),id,time.time()+SESSION_SECONDS))
  return token

 def verify(self,token):
  if not token or len(token)>128:return None
  with self.connect() as c:
   row=c.execute('SELECT u.* FROM staff_sessions s JOIN staff_users u ON u.id=s.user_id WHERE s.digest=? AND s.expires>? AND u.enabled=1',(hashlib.sha256(token.encode()).hexdigest(),time.time())).fetchone()
  return self.public(row) if row else None

 def logout(self,token):
  with self.connect() as c:c.execute('DELETE FROM staff_sessions WHERE digest=?',(hashlib.sha256(token.encode()).hexdigest(),))

 def list_users(self):
  with self.connect() as c:return [self.public(r) for r in c.execute('SELECT * FROM staff_users ORDER BY created,id')]

 def update(self,data,actor):
  id=data.get('id');now=time.time()
  with self.connect() as c:
   c.execute('BEGIN IMMEDIATE');row=c.execute('SELECT * FROM staff_users WHERE id=?',(id,)).fetchone()
   if not row:raise Problem('员工不存在',404)
   name=data.get('name',row['name']);role=data.get('role',row['role']);enabled=data.get('enabled',bool(row['enabled']))
   if not isinstance(name,str) or not 1<=len(name.strip())<=40 or role not in ROLES or type(enabled)!=bool:raise Problem('姓名、权限或账号状态无效')
   if id==actor['id'] and (not enabled or role!='admin'):raise Problem('不能停用自己或移除自己的管理员权限',409)
   if row['role']=='admin' and row['enabled'] and (not enabled or role!='admin'):
    if c.execute("SELECT COUNT(*) FROM staff_users WHERE enabled=1 AND role='admin'").fetchone()[0]<=1:raise Problem('至少保留一名可用管理员',409)
   c.execute('UPDATE staff_users SET name=?,role=?,enabled=?,updated=? WHERE id=?',(name.strip(),role,enabled,now,id))
   c.execute('DELETE FROM staff_sessions WHERE user_id=?',(id,))
  return self.user(id)

 def reset_password(self,id,password):
  hashed=password_hash(password)
  with self.connect() as c:
   if not c.execute('UPDATE staff_users SET password_hash=?,must_change_password=1,updated=? WHERE id=?',(hashed,time.time(),id)).rowcount:raise Problem('员工不存在',404)
   c.execute('DELETE FROM staff_sessions WHERE user_id=?',(id,))
  return self.user(id)

 def change_password(self,user,old_password,new_password):
  hashed=password_hash(new_password)
  if old_password==new_password:raise Problem('新密码须与原密码不同')
  with self.connect() as c:
   c.execute('BEGIN IMMEDIATE');row=c.execute('SELECT password_hash FROM staff_users WHERE id=?',(user['id'],)).fetchone()
   if not password_matches(old_password,row[0]):raise Problem('原密码不正确',403)
   c.execute('UPDATE staff_users SET password_hash=?,must_change_password=0,updated=? WHERE id=?',(hashed,time.time(),user['id']))
   c.execute('DELETE FROM staff_sessions WHERE user_id=?',(user['id'],))
  return self.session(user['id']),self.user(user['id'])

 def event(self,operation,stage,status,details=None):
  actor=operation.get('actor') or {}
  try:
   with self.connect() as c:
    c.execute('INSERT INTO staff_audit(operation_id,stage,created,actor_id,actor_name,username,role,action,status,ip,details) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
     (operation['id'],stage,time.time(),actor.get('id'),actor.get('name'),actor.get('username'),actor.get('role'),operation['action'],status,operation.get('ip'),json.dumps(evidence(details or {}),ensure_ascii=False)))
  except (sqlite3.Error,OSError) as exc:raise AuditUnavailable() from exc

 def records(self,user,query):
  clauses=[];args=[]
  def val(key):return query.get(key,[''])[0]
  if user['role']!='admin':clauses.append('actor_id=?');args.append(user['id'])
  elif val('actor'):clauses.append('actor_id=?');args.append(val('actor'))
  for field,key in [('action','action'),('status','status'),('operation_id','operation_id')]:
   if val(key):clauses.append(field+'=?');args.append(val(key))
  for field,sign,key in [('created','>=','from'),('created','<=','to'),('seq','<','before')]:
   if val(key):
    try:number=float(val(key))
    except ValueError:raise Problem('日志筛选参数无效') from None
    if not math.isfinite(number):raise Problem('日志筛选参数无效')
    clauses.append(field+sign+'?');args.append(number)
  where=' WHERE '+' AND '.join(clauses) if clauses else ''
  with self.connect() as c:rows=[dict(r) for r in c.execute('SELECT * FROM staff_audit'+where+' ORDER BY seq DESC LIMIT 51',args)]
  more=len(rows)>50;rows=rows[:50]
  for row in rows:row['details']=json.loads(row['details'])
  return {'records':rows,'next_before':rows[-1]['seq'] if more else None,'scope':'all' if user['role']=='admin' else 'self'}

 def recover_interrupted(self):
  with self.connect() as c:
   rows=list(c.execute("SELECT * FROM staff_audit a WHERE stage IN ('request','task_queued') AND NOT EXISTS (SELECT 1 FROM staff_audit b WHERE b.operation_id=a.operation_id AND (b.stage='response' AND a.stage='request' OR b.stage='task_finished' AND a.stage='task_queued' AND json_extract(b.details,'$.task_id')=json_extract(a.details,'$.task_id')) )"))
  for r in rows:
   operation={'id':r['operation_id'],'actor':{'id':r['actor_id'],'name':r['actor_name'],'username':r['username'],'role':r['role']},'action':r['action'],'ip':r['ip']}
   self.event(operation,'response' if r['stage']=='request' else 'task_finished','interrupted',{'reason':'服务重启，操作结果须核对后重试',**json.loads(r['details'])})


def audited_target(target,state):
 """Capture identity before starting a worker; do not lose it at HTTP completion."""
 current=CURRENT.get()
 if current is None:return target
 staff,operation=current;context=contextvars.copy_context();task_id=secrets.token_hex(12)
 staff.event(operation,'task_queued','pending',{'task_id':task_id,'worker':target.__name__})
 def run(*args,**kwargs):
  error=None
  try:return target(*args,**kwargs)
  except BaseException as exc:error=type(exc).__name__;raise
  finally:
   try:result=state()
   except Exception:result={'status':'unknown'}
   status='failed' if error or result.get('error') or result.get('status') in ('failed','partial','unknown') else 'succeeded'
   staff.event(operation,'task_finished',status,{'task_id':task_id,'worker':target.__name__,'result':result,'exception':error})
 return lambda *args,**kwargs:context.run(run,*args,**kwargs)


class UploadReader:
 """Hash streaming uploads without buffering a second copy or recording raw media."""
 def __init__(self,stream):self.stream=stream;self.digest=hashlib.sha256();self.bytes=0
 def read(self,*args):
  raw=self.stream.read(*args);self.digest.update(raw);self.bytes+=len(raw);return raw
 def __getattr__(self,key):return getattr(self.stream,key)
