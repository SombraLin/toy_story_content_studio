#!/usr/bin/env python3
"""Preflight or explicitly publish one arranged version of an existing track.

Independent work, exact original published audio, no model calls. Optional
--plan-file accepts the same reusable manual arrangement schema as the UI.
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
from studio.arranged_motion import generate_arranged_motion
from studio.custom import Custom
from studio.motion_library import normalize_style, algorithms


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--data-dir',type=Path,required=True)
    ap.add_argument('--source-content-id',required=True)
    ap.add_argument('--output-dir',type=Path,required=True)
    ap.add_argument('--plan-file',type=Path)
    ap.add_argument('--algorithm',choices=['buzz_arrangement_d','buzz_arrangement_d2'],default='buzz_arrangement_d')
    ap.add_argument('--publish',action='store_true')
    args=ap.parse_args();args.output_dir.mkdir(parents=True,exist_ok=True)
    def connect():
        c=sqlite3.connect(args.data_dir/'studio.sqlite3',timeout=30);c.row_factory=sqlite3.Row;return c
    with connect() as c:
        row=c.execute('SELECT * FROM custom_free_contents WHERE content_id=? AND enabled=1',(args.source_content_id,)).fetchone()
        if not row or row['doll_id']!='MINI-BUZZ':raise ValueError('Requires an enabled Buzz source')
        source=dict(row);work=dict(c.execute('SELECT * FROM custom_works WHERE id=?',(source['work_id'],)).fetchone())
    meta=json.loads(source['meta']);audio=Path(source['folder'])/'audio.mp3';audio_bytes=audio.read_bytes()
    if len(audio_bytes)!=meta['audio']['bytes'] or hashlib.sha256(audio_bytes).hexdigest()!=meta['audio']['sha256']:raise ValueError('Source audio integrity mismatch')
    original=json.loads((args.data_dir/'publication-jobs'/meta['job_id']/'app-free/manifest.json').read_text());data=json.loads(work['data'])
    if original['audio']!=meta['audio'] or len(original['lines'])!=1 or len(data['lines'])!=1:raise ValueError('Requires one complete immutable track')
    settings={'type':'music','intensity':'intense','algorithm':args.algorithm}
    if args.plan_file:settings['arrangement']=json.loads(args.plan_file.read_text())
    style=normalize_style(settings,'buzz');source_id=data['lines'][0].get('audio_asset_id')
    raw,diag=generate_arranged_motion(audio,source['duration_ms'],style,source_audio_id=source_id)
    if not diag['impact_times_ms']:raise ValueError('No convincing major accents; review a manual plan before publication')
    action={'duration_ms':source['duration_ms'],'frames':len(raw)//59,'bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest(),'max_alignment_error_ms':0}
    # Save the resolved plan, so later regeneration doesn't silently adopt a new proposal.
    name=next(a['name'] for a in algorithms() if a['id']==args.algorithm)
    data.update(title=source['title']+' · '+name,motion_style=normalize_style({**style,'arrangement':diag['arrangement_plan']},'buzz'))
    diag['settings']=data['motion_style'];data['instructions']='重点重音与伴舞留白编排；复用原音频；时间标记可在动作风格中编辑。'
    fingerprint=hashlib.sha256(json.dumps({'source':args.source_content_id,'data':data,'audio':meta['audio'],'action':action},ensure_ascii=False,sort_keys=True).encode()).hexdigest()
    wid=str(uuid.uuid5(uuid.NAMESPACE_URL,'arranged-work:'+fingerprint));job=str(uuid.uuid5(uuid.NAMESPACE_URL,'arranged-job:'+fingerprint));cid='ab_'+hashlib.sha256(('arranged-content:'+fingerprint).encode()).hexdigest()[:32]
    line=copy.deepcopy(original['lines'][0]);line.update(file='lines/01_buzz.mp3',action_diagnostics=diag)
    manifest={'schema_version':1,'channel':'app_free','content_id':cid,'work_id':wid,'prepared_revision':1,'doll_id':'MINI-BUZZ','title':data['title'],'duration_ms':source['duration_ms'],'audio':meta['audio'],'action':action,'lines':[line],'experiment':{'source_content_id':args.source_content_id,'arrangement_origin':diag['arrangement_origin']}}
    (args.output_dir/'motion.sh').write_bytes(raw);(args.output_dir/'diagnostics.json').write_text(json.dumps(diag,ensure_ascii=False,indent=2))
    report={'source_content_id':args.source_content_id,'work_id':wid,'content_id':cid,'title':data['title'],'audio_sha256':meta['audio']['sha256'],'action':action,'impact_times_ms':diag['impact_times_ms'],'arrangement_origin':diag['arrangement_origin'],'rest_duration_ms':diag['rest_duration_ms'],'accompaniment_duration_ms':diag['accompaniment_duration_ms'],'warnings':diag['warnings']}
    if not args.publish:
        report['preflight']='passed';(args.output_dir/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2));print(json.dumps(report,ensure_ascii=False,indent=2));return
    backup=args.output_dir/('before-publication-'+time.strftime('%Y%m%d-%H%M%S')+'.sqlite3')
    with connect() as src,sqlite3.connect(backup) as dst:src.backup(dst)
    with connect() as c:
        existing=c.execute('SELECT status,data,job_id FROM custom_works WHERE id=?',(wid,)).fetchone()
        if existing:
            visible=c.execute('SELECT enabled FROM custom_free_contents WHERE content_id=?',(cid,)).fetchone()
            if existing['status']!='published' or existing['job_id']!=job or json.loads(existing['data'])!=data or not visible or not visible['enabled']:raise ValueError('Existing arranged work changed; refusing to overwrite or restore it')
            report['published']=True;report['already_present']=True
            (args.output_dir/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2));print(json.dumps(report,ensure_ascii=False,indent=2));return
    folder=args.data_dir/'publication-jobs'/job/'app-free'
    if folder.exists():raise ValueError('Refusing to overwrite an existing immutable job')
    (folder/'lines').mkdir(parents=True);shutil.copyfile(audio,folder/'audio.mp3');shutil.copyfile(audio,folder/'lines/01_buzz.mp3');(folder/'motion.sh').write_bytes(raw);(folder/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2))
    now=time.time()
    with connect() as c:
        c.execute('BEGIN IMMEDIATE');current=c.execute('SELECT enabled,meta FROM custom_free_contents WHERE content_id=?',(args.source_content_id,)).fetchone()
        if not current or not current['enabled'] or current['meta']!=source['meta']:raise ValueError('Source changed during preparation')
        c.execute('INSERT INTO custom_works VALUES(?,?,?,?,?,?,?,?,?)',(wid,1,json.dumps(data,ensure_ascii=False),'ready','upload',1.,job,None,now))
        c.execute('INSERT INTO publications VALUES(?,?,?,?,?,?,?,?)',(job,'custom-'+wid,'',fingerprint,'prepared',None,None,now))
    custom=object.__new__(Custom);custom.studio=SimpleNamespace(data_dir=args.data_dir,connect=connect);custom.free_dir=args.data_dir/'custom-free'
    result=custom._publish_app_free({'id':wid,'revision':1},job)
    with connect() as c:
        c.execute('UPDATE custom_works SET status=?,error=NULL WHERE id=?',('published',wid));c.execute('UPDATE publications SET status=?,result=?,error=NULL WHERE id=?',('ready',json.dumps(result,ensure_ascii=False),job))
    report.update(published=True,database_backup=str(backup));(args.output_dir/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2));print(json.dumps(report,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
