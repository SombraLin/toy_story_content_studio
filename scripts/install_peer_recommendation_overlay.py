#!/usr/bin/env python3
"""Use the existing production snapshot/apply/rollback workflow for one code file.

Build the complete release from the verified RUNNING files, preserving all
cloud-published immutable assets instead of replacing them with a local catalog.
Run on the authorized host: script PATCH EXPECTED_OLD_SHA256.
"""
import datetime,hashlib,importlib.util,io,json,subprocess,sys,tarfile,uuid
from pathlib import Path
root=Path('/opt/aliyun_realtime_dual');name='realtime_mock/peer_greetings.py'
raw=Path(sys.argv[1]).read_bytes();compile(raw,name,'exec')
if hashlib.sha256((root/name).read_bytes()).hexdigest()!=sys.argv[2]:raise RuntimeError('Runtime changed since inspection; abort')
spec=importlib.util.spec_from_file_location('release_bundle',root/'scripts/release_bundle.py');helper=importlib.util.module_from_spec(spec);spec.loader.exec_module(helper)
helper.verify(root)
if subprocess.check_output(['ss','-Hnt','state','established','sport','=',':19766'],text=True).strip():raise RuntimeError('Active device connections; retry after they drain')
backup=root/'backups'/('studio-recommendation-pool-'+str(uuid.uuid4()));helper.snapshot(root,backup)
files=helper.managed(root);files[name]=hashlib.sha256(raw).hexdigest();digest=helper.digest(files)
manifest=json.loads((root/'release-manifest.json').read_text());manifest.update(files=files,content_sha256=digest,release_id='realtime-19780-'+datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+digest[:12])
archive=backup/'overlay-release.tar.gz'
with tarfile.open(archive,'w:gz') as tar:
 for filename in files:
  if filename!=name:tar.add(root/filename,arcname=filename,recursive=False);continue
  item=tarfile.TarInfo(filename);item.size=len(raw);item.mode=0o644;tar.addfile(item,io.BytesIO(raw))
 encoded=(json.dumps(manifest,indent=2)+'\n').encode();item=tarfile.TarInfo('release-manifest.json');item.size=len(encoded);item.mode=0o644;tar.addfile(item,io.BytesIO(encoded))
try:helper.apply(root,archive,hashlib.sha256(archive.read_bytes()).hexdigest(),backup,'182.92.117.29')
except Exception:
 helper.rollback(root,backup);raise
print(json.dumps({'backup':str(backup),'changed_files':[name],'preserved_cloud_assets':True}))
