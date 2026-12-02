#!/usr/bin/env python3
"""Generate/preflight or publish three independent Buzz beat-dance works.

Uses the exact immutable source MP3. No TTS/model calls or edits to the source.
Run as the studio account against the deployed code; --publish is explicit.
"""
import argparse
import copy
import hashlib
import json
import shutil
import sqlite3
import time
import uuid
from pathlib import Path
from types import SimpleNamespace
from studio.beat_dance import analyze_beats, generate_beat_dance
from studio.custom import Custom
from studio.motion_library import normalize_style


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--data-dir',type=Path,required=True)
    ap.add_argument('--source-content-id',required=True)
    ap.add_argument('--output-dir',type=Path,required=True)
    ap.add_argument('--publish',action='store_true')
    args=ap.parse_args();args.output_dir.mkdir(parents=True,exist_ok=True)
    def connect():
        c=sqlite3.connect(args.data_dir/'studio.sqlite3',timeout=30);c.row_factory=sqlite3.Row;return c
    with connect() as c:
        r=c.execute('SELECT * FROM custom_free_contents WHERE content_id=? AND enabled=1',(args.source_content_id,)).fetchone()
        if not r or r['doll_id']!='MINI-BUZZ':raise ValueError('Source must be an enabled Buzz publication')
        source=dict(r);work=c.execute('SELECT * FROM custom_works WHERE id=?',(source['work_id'],)).fetchone()
    meta=json.loads(source['meta']);audio=Path(source['folder'])/'audio.mp3';audio_raw=audio.read_bytes()
    if len(audio_raw)!=meta['audio']['bytes'] or hashlib.sha256(audio_raw).hexdigest()!=meta['audio']['sha256']:raise ValueError('Source audio integrity mismatch')
    original=json.loads((args.data_dir/'publication-jobs'/meta['job_id']/'app-free/manifest.json').read_text())
    if original['audio']!=meta['audio'] or len(original['lines'])!=1:raise ValueError('Requires one immutable whole-track source')
    analysis=analyze_beats(audio,source['duration_ms'])
    if not analysis['reliable']:raise ValueError('Insufficient beat confidence: refusing to publish a claimed beat comparison')
    candidates=[]
    for variant,name in [('A','基础踩拍'),('B','踩拍＋大动作'),('C','分组编排')]:
        style=normalize_style({'type':'music','intensity':'intense','algorithm':'buzz_beat_'+variant.lower()},'buzz')
        raw,diag=generate_beat_dance(audio,source['duration_ms'],style,_analysis=analysis)
        action={'duration_ms':source['duration_ms'],'frames':len(raw)//59,'bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest(),'max_alignment_error_ms':0}
        data=copy.deepcopy(json.loads(work['data']));data.update(title=source['title']+' · '+variant+' '+name,motion_style=style)
        data['instructions']='Gravity_Unbound ABC音乐动作实机对比；原音频不变；可在动作风格中选择同一算法重新生成。'
        fp=hashlib.sha256(json.dumps({'source':args.source_content_id,'audio':meta['audio'],'action':action,'data':data},ensure_ascii=False,sort_keys=True).encode()).hexdigest()
        wid=str(uuid.uuid5(uuid.NAMESPACE_URL,'buzz-beat-abc-work:'+fp));job=str(uuid.uuid5(uuid.NAMESPACE_URL,'buzz-beat-abc-job:'+fp));cid='ab_'+hashlib.sha256(('buzz-beat-abc:'+fp).encode()).hexdigest()[:32]
        line=copy.deepcopy(original['lines'][0]);line.update(file='lines/01_buzz.mp3',action_diagnostics=diag)
        manifest={'schema_version':1,'channel':'app_free','content_id':cid,'work_id':wid,'prepared_revision':1,'doll_id':'MINI-BUZZ','title':data['title'],'duration_ms':source['duration_ms'],'audio':meta['audio'],'action':action,'lines':[line],'experiment':{'source_content_id':args.source_content_id,'variant':variant}}
        (args.output_dir/(variant+'.sh')).write_bytes(raw)
        (args.output_dir/(variant+'.diagnostics.json')).write_text(json.dumps(diag,ensure_ascii=False,indent=2))
        candidates.append({'variant':variant,'id':wid,'job':job,'fingerprint':fp,'data':data,'manifest':manifest})
    assert len({p['manifest']['action']['sha256'] for p in candidates})==3
    report={'source_content_id':args.source_content_id,'audio_sha256':meta['audio']['sha256'],'duration_ms':source['duration_ms'],'bpm':round(analysis['bpm'],2),'beat_confidence':analysis['confidence'],'beat_count':analysis['beat_count'],'candidates':[{'variant':p['variant'],'work_id':p['id'],'content_id':p['manifest']['content_id'],'title':p['data']['title'],'action':p['manifest']['action']} for p in candidates]}
    (args.output_dir/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
    if not args.publish:
        print(json.dumps({'preflight':'passed',**report},ensure_ascii=False,indent=2));return
    backup=args.output_dir/('before-publication-'+time.strftime('%Y%m%d-%H%M%S')+'.sqlite3')
    with connect() as src,sqlite3.connect(backup) as dst:src.backup(dst)
    publisher=object.__new__(Custom);publisher.studio=SimpleNamespace(data_dir=args.data_dir,connect=connect);publisher.free_dir=args.data_dir/'custom-free'
    for p in candidates:
        with connect() as c:
            existing=c.execute('SELECT status,job_id,data FROM custom_works WHERE id=?',(p['id'],)).fetchone()
            if existing:
                if existing['status']=='published' and existing['job_id']==p['job'] and json.loads(existing['data'])==p['data']:
                    if not c.execute('SELECT 1 FROM custom_free_contents WHERE content_id=? AND enabled=1',(p['manifest']['content_id'],)).fetchone():raise ValueError('Existing candidate was disabled or deleted; refusing to restore it implicitly')
                    continue
                raise ValueError('Candidate already exists with a different state; refusing to overwrite edits')
        folder=args.data_dir/'publication-jobs'/p['job']/'app-free'
        if folder.exists():raise ValueError('Staged candidate already exists; refusing to overwrite')
        (folder/'lines').mkdir(parents=True)
        shutil.copyfile(audio,folder/'audio.mp3');shutil.copyfile(audio,folder/'lines/01_buzz.mp3');shutil.copyfile(args.output_dir/(p['variant']+'.sh'),folder/'motion.sh')
        (folder/'manifest.json').write_text(json.dumps(p['manifest'],ensure_ascii=False,indent=2))
        now=time.time()
        with connect() as c:
            c.execute('BEGIN IMMEDIATE')
            current=c.execute('SELECT enabled,meta FROM custom_free_contents WHERE content_id=?',(args.source_content_id,)).fetchone()
            if not current or not current['enabled'] or current['meta']!=source['meta']:raise ValueError('Source changed while preparing candidates')
            c.execute('INSERT INTO custom_works VALUES(?,?,?,?,?,?,?,?,?)',(p['id'],1,json.dumps(p['data'],ensure_ascii=False),'ready','upload',1.,p['job'],None,now))
            c.execute('INSERT INTO publications VALUES(?,?,?,?,?,?,?,?)',(p['job'],'custom-'+p['id'],'',p['fingerprint'],'prepared',None,None,now))
        result=publisher._publish_app_free({'id':p['id'],'revision':1},p['job'])
        with connect() as c:
            c.execute('UPDATE custom_works SET status=?,error=NULL WHERE id=?',('published',p['id']))
            c.execute('UPDATE publications SET status=?,result=?,error=NULL WHERE id=?',('ready',json.dumps(result,ensure_ascii=False),p['job']))
    report.update(published=True,database_backup=str(backup));(args.output_dir/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
    print(json.dumps(report,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
