import concurrent.futures
import contextvars
import hashlib
import http.cookiejar
import json
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request,build_opener,HTTPCookieProcessor
from server import Server
from studio.core import Studio,Problem
from studio.staff import Staff,CURRENT,audited_target,AuditUnavailable

CODE='bootstrap-test-code-123456'
PASSWORD='initial-password-123456'


class StaffHTTPTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.studio=Studio(self.tmp.name)
  self.server=Server(('127.0.0.1',0),self.studio,CODE,cookie_path='/')
  self.worker=threading.Thread(target=self.server.serve_forever,daemon=True);self.worker.start()
  self.base='http://127.0.0.1:'+str(self.server.server_port);self.client=self.browser()

 def tearDown(self):
  self.server.shutdown();self.server.server_close();self.worker.join();self.tmp.cleanup()

 def browser(self):return build_opener(HTTPCookieProcessor(http.cookiejar.CookieJar()))

 def request(self,path,data=None,client=None,headers=None):
  headers={'X-Studio-Request':'1','Content-Type':'application/json',**(headers or {})}
  raw=data if isinstance(data,bytes) else json.dumps(data).encode() if data is not None else None
  try:
   with (client or self.client).open(Request(self.base+path,data=raw,headers=headers),timeout=10) as r:return r.status,json.load(r),r.headers
  except HTTPError as e:return e.code,json.load(e),e.headers

 def setup(self):
  status,data,headers=self.request('/api/auth/setup',{'code':CODE,'username':'owner','name':'管理员甲','password':PASSWORD})
  self.assertEqual(status,200,data);return data['user']

 def employee(self):
  status,data,_=self.request('/api/staff/users/create',{'username':'alice','name':'员工乙','password':PASSWORD})
  self.assertEqual(status,201,data);client=self.browser()
  status,data,_=self.request('/api/login',{'username':'alice','password':PASSWORD},client)
  self.assertEqual(status,200,data)
  self.assertTrue(data['user']['must_change_password'])
  status,data,_=self.request('/api/auth/password',{'old_password':PASSWORD,'new_password':'employee-password-987654'},client)
  self.assertEqual(status,200,data);return client,data['user']

 def test_setup_requires_code_then_disables_shared_code_and_signed_legacy_sessions(self):
  self.assertEqual(self.request('/api/catalog')[0],401)
  self.assertTrue(self.request('/api/auth/status')[1]['setup_required'])
  self.assertEqual(self.request('/api/auth/setup',{'code':'bad','username':'owner','name':'甲','password':PASSWORD})[0],401)
  self.setup();self.assertFalse(self.request('/api/auth/status')[1]['setup_required'])
  self.assertEqual(self.request('/api/auth/setup',{'code':CODE,'username':'another','name':'乙','password':PASSWORD})[0],409)
  self.assertEqual(self.request('/api/login',{'code':CODE},self.browser())[0],401)
  self.assertEqual(self.request('/api/catalog',client=self.browser(),headers={'Cookie':'studio_session=99999999999.legacy-signature'})[0],401)

 def test_employee_must_change_password_then_can_create_and_publish_but_not_manage_users(self):
  self.setup();status,data,_=self.request('/api/staff/users/create',{'username':'alice','name':'员工乙','password':PASSWORD})
  client=self.browser();self.request('/api/login',{'username':'alice','password':PASSWORD},client)
  status,data,_=self.request('/api/catalog',client=client);self.assertEqual(status,403);self.assertTrue(data['password_change_required'])
  self.request('/api/auth/password',{'old_password':PASSWORD,'new_password':'employee-password-987654'},client)
  self.assertEqual(self.request('/api/catalog',client=client)[0],200)
  self.assertEqual(self.request('/api/staff/users',client=client)[0],403)
  self.assertEqual(self.request('/api/staff/users/create',{'username':'evil','name':'伪造','password':PASSWORD,'role':'admin'},client)[0],403)
  with patch.object(self.server.publisher,'rpc',return_value={'enabled':True}) as rpc:
   self.assertEqual(self.request('/api/releases/state',{'version':50133,'script_id':1,'enabled':True},client)[0],200);rpc.assert_called_once()

 def test_upload_rename_and_delete_have_actor_before_after_and_file_hash(self):
  self.setup();client,user=self.employee();raw=b'not-real-audio'*100
  with patch.object(self.server.music_library,'add',return_value={'id':'ml_0123456789abcdef','title':'测试音乐'}) as add:
   self.assertEqual(self.request('/api/music-library/upload?title=%E6%B5%8B%E8%AF%95%E9%9F%B3%E4%B9%90&filename=test.wav',raw,client,{'Content-Type':'application/octet-stream'})[0],201)
   add.assert_called_once()
  with self.studio.connect() as c:
   c.execute("INSERT INTO music_library(id,title,duration_ms,bytes,sha256,filename,created) VALUES(?,?,?,?,?,?,?)",('ml_0123456789abcdef','修改前',1000,len(raw),hashlib.sha256(raw).hexdigest(),'file.mp3',1))
  (self.server.music_library.directory/'ml_0123456789abcdef.mp3').write_bytes(raw)
  status,after,_=self.request('/api/music-library/rename',{'id':'ml_0123456789abcdef','title':'修改后','actor_id':'forged'},client)
  self.assertEqual(status,200,after)
  records=self.request('/api/staff/audit',client=client)[1]['records']
  self.assertTrue(all(r['actor_id']==user['id'] for r in records))
  change=next(r for r in records if r['action'].endswith('/rename') and r['stage']=='change')
  self.assertEqual(change['details']['before']['title'],'修改前');self.assertEqual(change['details']['request']['title'],'修改后')
  response=next(r for r in records if r['action'].endswith('/upload') and r['stage']=='response')
  self.assertEqual(response['details']['upload'],{'bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest()})
  self.assertEqual(response['actor_name'],'员工乙')
  self.assertEqual(self.request('/api/music-library/delete',{'id':'ml_0123456789abcdef'},client)[0],200)

 def test_disabled_and_reset_accounts_revoke_sessions_immediately_and_keep_audit(self):
  self.setup();client,user=self.employee()
  self.assertEqual(self.request('/api/staff/users/update',{'id':user['id'],'enabled':False})[0],200)
  self.assertEqual(self.request('/api/catalog',client=client)[0],401)
  self.assertEqual(self.request('/api/login',{'username':'alice','password':'employee-password-987654'},client)[0],401)
  self.request('/api/staff/users/update',{'id':user['id'],'enabled':True})
  self.request('/api/login',{'username':'alice','password':'employee-password-987654'},client)
  self.assertEqual(self.request('/api/staff/users/reset-password',{'id':user['id'],'password':'temporary-password-654321'})[0],200)
  self.assertEqual(self.request('/api/catalog',client=client)[0],401)
  self.assertEqual(self.request('/api/login',{'username':'alice','password':'temporary-password-654321'},client)[0],200)
  self.assertEqual(self.request('/api/catalog',client=client)[0],403)
  self.assertTrue(self.request('/api/staff/audit?actor='+user['id'])[1]['records'])

 def test_employee_can_only_query_and_export_own_audit(self):
  owner=self.setup();client,user=self.employee()
  data=self.request('/api/staff/audit?actor='+owner['id'],client=client)[1]
  self.assertEqual(data['scope'],'self');self.assertTrue(data['records']);self.assertTrue(all(r['actor_id']==user['id'] for r in data['records']))
  self.assertEqual(self.request('/api/staff/audit?before=nope')[0],400)

 def test_passwords_redacted_and_no_plaintext_credentials_or_session_tokens_in_database(self):
  self.setup();client,user=self.employee()
  all_rows=self.request('/api/staff/audit')[1]['records'];encoded=json.dumps(all_rows,ensure_ascii=False)
  for secret in [CODE,PASSWORD,'employee-password-987654']:self.assertNotIn(secret,encoded)
  with self.server.staff.connect() as c:
   stored=c.execute('SELECT password_hash FROM staff_users WHERE id=?',(user['id'],)).fetchone()[0]
   self.assertTrue(stored.startswith('scrypt$'))
   with self.assertRaises(sqlite3.IntegrityError):c.execute('DELETE FROM staff_audit')
   with self.assertRaises(sqlite3.IntegrityError):c.execute("UPDATE staff_audit SET actor_name='forge'")

 def test_password_change_logout_and_role_changes_invalidate_old_sessions(self):
  owner=self.setup();other=self.browser();self.request('/api/login',{'username':'owner','password':PASSWORD},other)
  self.assertEqual(self.request('/api/auth/password',{'old_password':PASSWORD,'new_password':'new-owner-password-123456'})[0],200)
  self.assertEqual(self.request('/api/catalog',client=other)[0],401)
  self.assertEqual(self.request('/api/staff/users/update',{'id':owner['id'],'enabled':False})[0],409)
  self.assertEqual(self.request('/api/staff/users/update',{'id':owner['id'],'role':'staff'})[0],409)
  self.assertEqual(self.request('/api/logout',{})[0],200);self.assertEqual(self.request('/api/catalog')[0],401)

 def test_cross_site_and_missing_csrf_requests_are_audited_without_mutating_content(self):
  self.setup()
  for headers in [{'Origin':'https://attacker.invalid'},{'X-Studio-Request':'0'}]:
   with patch.object(self.server.music_library,'delete') as delete:
    self.assertEqual(self.request('/api/music-library/delete',{'id':'fake'},headers=headers)[0],403);delete.assert_not_called()
  records=self.request('/api/staff/audit?action=/api/music-library/delete&status=failed')[1]['records']
  self.assertEqual(len(records),2)

 def test_login_throttling_survives_new_staff_instance(self):
  self.setup()
  for i in range(7):self.assertEqual(self.request('/api/login',{'username':'owner','password':'incorrect'},self.browser())[0],401)
  self.assertEqual(self.request('/api/login',{'username':'owner','password':PASSWORD},self.browser())[0],429)
  staff=Staff(self.tmp.name)
  with self.assertRaises(Problem) as e:staff.throttle('127.0.0.1','owner')
  self.assertEqual(e.exception.status,429)

 def test_audit_storage_failure_blocks_content_mutation(self):
  self.setup()
  with patch.object(self.server.staff,'event',side_effect=AuditUnavailable()),patch.object(self.server.music_library,'delete') as delete:
   status,data,_=self.request('/api/music-library/delete',{'id':'fake'})
   self.assertEqual(status,503,data);delete.assert_not_called()

 def test_session_expiry_pagination_and_invalid_json_do_not_break_audit(self):
  owner=self.setup()
  self.assertEqual(self.request('/api/staff/audit?from=nan')[0],400)
  self.assertEqual(self.request('/api/music-library/rename',b'{"id":"fake","title":NaN}')[0],400)
  for i in range(55):self.server.staff.event({'id':str(i),'actor':owner,'action':'/api/draft'},'response','succeeded',{'data':i})
  first=self.request('/api/staff/audit')[1];self.assertEqual(len(first['records']),50);self.assertIsNotNone(first['next_before'])
  second=self.request('/api/staff/audit?before='+str(first['next_before']))[1];self.assertTrue(second['records'])
  self.assertLess(second['records'][0]['seq'],first['records'][-1]['seq'])
  with self.server.staff.connect() as c:c.execute('UPDATE staff_sessions SET expires=0')
  self.assertEqual(self.request('/api/catalog')[0],401)


class StaffWorkerTests(unittest.TestCase):
 def test_parallel_bootstrap_allows_exactly_one_admin(self):
  with tempfile.TemporaryDirectory() as folder:
   staff=Staff(folder)
   def create(i):
    try:staff.create({'username':'owner'+str(i),'name':'甲','password':PASSWORD},bootstrap=True);return True
    except Problem:return False
   with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:self.assertEqual(sum(pool.map(create,range(2))),1)
   self.assertEqual(len(staff.list_users()),1)

 def test_worker_retains_employee_context_and_records_caught_failures_and_restart(self):
  with tempfile.TemporaryDirectory() as folder:
   staff=Staff(folder);user=staff.create({'username':'owner','name':'甲','password':PASSWORD},bootstrap=True)
   operation={'id':'trace-1','actor':user,'action':'/api/custom/prepare','ip':'127.0.0.1'}
   ctx=CURRENT.set((staff,operation));seen=[]
   def worker():seen.append(CURRENT.get()[1]['actor']['id'])
   target=audited_target(worker,lambda:{'status':'failed','error':'素材不完整'})
   CURRENT.reset(ctx);thread=threading.Thread(target=target);thread.start();thread.join()
   records=staff.records(user,{})['records'];self.assertEqual(seen,[user['id']]);self.assertEqual(records[0]['status'],'failed');self.assertEqual(records[0]['stage'],'task_finished')
   staff.event(operation,'request','pending');staff.event(operation,'task_queued','pending',{'task_id':'unfinished'})
   restored=Staff(folder);restored.recover_interrupted();restored.recover_interrupted()
   records=restored.records(user,{})['records'];self.assertEqual(len([r for r in records if r['status']=='interrupted']),2)

 def test_worker_result_after_http_response_shares_same_operation_id(self):
  with tempfile.TemporaryDirectory() as folder:
   staff=Staff(folder);user=staff.create({'username':'owner','name':'甲','password':PASSWORD},bootstrap=True)
   operation={'id':'trace-2','actor':user,'action':'/api/batches/publish'}
   ctx=CURRENT.set((staff,operation));target=audited_target(lambda:None,lambda:{'id':'work-123','status':'published','revision':4});CURRENT.reset(ctx)
   staff.event(operation,'response','succeeded',{'http_status':200});thread=threading.Thread(target=target);thread.start();thread.join()
   records=staff.records(user,{})['records'];self.assertTrue(all(r['operation_id']=='trace-2' for r in records));self.assertEqual(records[0]['details']['result']['revision'],4)

 def test_large_task_result_preserves_identity_and_does_not_create_false_interruption(self):
  with tempfile.TemporaryDirectory() as folder:
   staff=Staff(folder);user=staff.create({'username':'owner','name':'甲','password':PASSWORD},bootstrap=True)
   operation={'id':'trace-large','actor':user,'action':'/api/custom/prepare'}
   ctx=CURRENT.set((staff,operation));target=audited_target(lambda:None,lambda:{'id':'large-work','status':'published','data':'a'*(1024*1024+1)})
   CURRENT.reset(ctx);thread=threading.Thread(target=target);thread.start();thread.join();staff.recover_interrupted()
   records=staff.records(user,{})['records'];self.assertTrue(records[0]['details']['truncated'])
   self.assertEqual(records[0]['details']['result']['status'],'published');self.assertFalse(any(r['status']=='interrupted' for r in records))
