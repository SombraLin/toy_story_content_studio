#!/usr/bin/env python3
import hashlib,json,tarfile,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def package(destination):
 paths=[p for p in ROOT.rglob('*') if p.is_file() and not any(s in p.relative_to(ROOT).parts for s in ['.git','__pycache__','.runtime','.venv']) and not p.name.startswith('.') and not p.name.endswith(('.sqlite3','.sqlite3-wal','.sqlite3-shm','.pyc')) and p.name!='release-manifest.json']
 files={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(paths)}
 digest=hashlib.sha256(json.dumps(files,sort_keys=True).encode()).hexdigest()
 manifest={'release_id':'studio-'+digest[:16],'sha256':digest,'files':files}
 (ROOT/'release-manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
 with tarfile.open(destination,'w:gz') as tar:
  for p in paths+[ROOT/'release-manifest.json']:tar.add(p,arcname=str(p.relative_to(ROOT)),recursive=False)
 print(json.dumps({k:v for k,v in manifest.items() if k!='files'}))
if __name__=='__main__':package(sys.argv[1])
