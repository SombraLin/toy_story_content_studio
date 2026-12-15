"""Cookie-authenticated chapter management, separate from account/device APIs."""
import json,tempfile,zipfile
from pathlib import Path
from urllib.parse import urlsplit,parse_qs
from .core import Problem


def handle(handler,post):
 url=urlsplit(handler.path);path=url.path;manager=handler.server.app_content.audiobooks
 if path=='/api/audiobooks' and not post:handler.send_json(manager.listing());return True
 if path=='/api/audiobooks/upload' and post:
  if handler.headers.get('X-Studio-Request')!='1' or handler.headers.get('Content-Type')!='application/octet-stream':raise Problem('无效上传请求',403)
  origin=handler.headers.get('Origin')
  if origin and urlsplit(origin).netloc!=handler.headers.get('Host'):raise Problem('跨站上传被拒绝',403)
  try:size=int(handler.headers.get('Content-Length','0'))
  except ValueError:raise Problem('无效上传长度')
  if not 128<=size<=256*1024*1024:raise Problem('章节 ZIP 最大256 MB',413)
  with tempfile.NamedTemporaryFile(suffix='.zip',dir=manager.directory) as f:
   remaining=size
   while remaining:
    raw=handler.rfile.read(min(1024*1024,remaining))
    if not raw:raise Problem('上传不完整')
    f.write(raw);remaining-=len(raw)
   f.flush()
   if not zipfile.is_zipfile(f.name):raise Problem('请上传章节 ZIP 包',422)
   try:result=manager.upload(f.name)
   except (ValueError,KeyError,OSError,zipfile.BadZipFile,TypeError) as e:raise Problem('章节包校验失败：'+str(e)[:200],422) from None
  handler.send_json(result,201);return True
 if path in ('/api/audiobooks/detail','/api/audiobooks/roles','/api/audiobooks/album','/api/audiobooks/chapter-meta','/api/audiobooks/prepare','/api/audiobooks/publish','/api/audiobooks/delete'):
  if post:
   data=handler.body();id=data.get('id')
   if path.endswith('/roles'):result=manager.set_roles(id,data.get('roles'))
   elif path.endswith('/album'):result=manager.save_album(data.get('album_id'),data.get('title'),data.get('description',''))
   elif path.endswith('/chapter-meta'):result=manager.set_chapter_meta(id,data.get('album_id'),data.get('chapter_order'))
   elif path.endswith('/prepare'):result=manager.prepare(id,data.get('roles'))
   elif path.endswith('/publish'):result=manager.publish(id,data.get('enabled',True))
   elif path.endswith('/delete'):result=manager.delete(id)
   else:raise Problem('请求方法不支持',405)
  elif path.endswith('/detail'):result=manager.detail(parse_qs(url.query).get('id',[''])[0])
  else:raise Problem('请求方法不支持',405)
  handler.send_json(result);return True
 return False
