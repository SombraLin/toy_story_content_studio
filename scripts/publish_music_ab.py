#!/usr/bin/env python3
"""Publish checked offline dance candidates through the existing App-free writer.

Run under the studio service account with PYTHONPATH pointing at the deployed
release. No service initialization, model calls, deployment or restart required.
Default is a preflight; --publish explicitly creates two independent works.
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

from studio.custom import Custom
from studio.woody_speech_motion import _validate, load_woody_catalog


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--data-dir', type=Path, required=True)
    ap.add_argument('--bundle', type=Path, required=True)
    ap.add_argument('--source-content-id', required=True)
    ap.add_argument('--publish', action='store_true')
    args = ap.parse_args()
    database = args.data_dir / 'studio.sqlite3'

    def connect():
        c = sqlite3.connect(database, timeout=30)
        c.row_factory = sqlite3.Row
        return c

    with connect() as c:
        source = c.execute('SELECT * FROM custom_free_contents WHERE content_id=? AND enabled=1', (args.source_content_id,)).fetchone()
        if not source or source['doll_id'] != 'MINI-WOODY':
            raise ValueError('Source must be enabled Woody content')
        work = c.execute('SELECT * FROM custom_works WHERE id=?', (source['work_id'],)).fetchone()
    source_meta = json.loads(source['meta'])
    source_dir = Path(source['folder'])
    audio = (source_dir / 'audio.mp3').read_bytes()
    if hashlib.sha256(audio).hexdigest() != source_meta['audio']['sha256']:
        raise ValueError('Source audio hash mismatch')
    report = json.loads((args.bundle / 'report.json').read_text())
    if report['audio_sha256'] != source_meta['audio']['sha256']:
        raise ValueError('Candidates analyzed a different audio')
    original_manifest = json.loads((args.data_dir / 'publication-jobs' / work['job_id'] / 'app-free/manifest.json').read_text())
    suffixes = {'A': 'A 连续律动版', 'B': 'B 乐句编排版'}
    if report.get('profile') == 'wide-v2':
        suffixes = {'A': 'A2 大幅踩点版', 'B': 'B2 大幅编排版'}
    candidates = []
    # Validate both complete files before writing either publication.
    for variant in ('A', 'B'):
        rec = report['variants'][variant]
        raw = (args.bundle / f'{variant}.sh').read_bytes()
        if len(raw) != rec['action']['bytes'] or hashlib.sha256(raw).hexdigest() != rec['action']['sha256']:
            raise ValueError('Candidate integrity mismatch')
        if not raw or len(raw) % 59 or len(raw) > 512 * 1024:
            raise ValueError('Invalid candidate file size')
        frames = [raw[i:i+59] for i in range(0, len(raw), 59)]
        if any(f[:7] != bytes(7) or f[55:] != bytes([1, 0, 252, 252]) for f in frames):
            raise ValueError('Candidates require absolute 50ms frames without audio triggers')
        _validate([(tuple(f[7:55]), f[55], f[56]) for f in frames], load_woody_catalog(), source['duration_ms'] // 50)
        if rec['action']['duration_ms'] != source['duration_ms']:
            raise ValueError('Candidate duration mismatch')
        data = json.loads(work['data'])
        data['title'] = source['title'] + ' · ' + suffixes[variant]
        engine = rec['diagnostics'].get('engine', 'woody_music_ab_v1')
        data['instructions'] = f"音乐动作对比测试 {variant}；引擎 {engine}。复用已发布音频；动作由离线脚本生成，工作台普通重新生成不会保留此实验轨迹。"
        fp = hashlib.sha256(json.dumps({'data': data, 'audio': report['audio_sha256'], 'action': rec['action']['sha256']}, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        wid = str(uuid.uuid5(uuid.NAMESPACE_URL, f'woody-music-ab:{source["content_id"]}:{variant}:{fp}'))
        job = str(uuid.uuid5(uuid.NAMESPACE_URL, 'woody-music-ab-job:' + wid))
        cid = 'ab_' + hashlib.sha256(f'custom-free:{wid}:{fp}'.encode()).hexdigest()[:32]
        line = copy.deepcopy(original_manifest['lines'][0])
        line.update(file='lines/01_woody.mp3', audio_duration_ms=source['duration_ms'], action_diagnostics=rec['diagnostics'])
        manifest = {'schema_version': 1, 'channel': 'app_free', 'content_id': cid, 'work_id': wid, 'doll_id': 'MINI-WOODY', 'title': data['title'], 'duration_ms': source['duration_ms'], 'audio': source_meta['audio'], 'action': rec['action'], 'lines': [line], 'experiment': {'variant': variant, 'source_content_id': source['content_id'], 'analysis': report['analysis']}}
        candidates.append({'variant': variant, 'id': wid, 'job': job, 'fingerprint': fp, 'data': data, 'manifest': manifest})
    summary = [{'variant': p['variant'], 'work_id': p['id'], 'content_id': p['manifest']['content_id'], 'title': p['data']['title']} for p in candidates]
    if not args.publish:
        print(json.dumps({'preflight': 'passed', 'candidates': summary}, ensure_ascii=False, indent=2))
        return
    backup = args.bundle / 'backups' / ('music-ab-before-' + time.strftime('%Y%m%d-%H%M%S') + '.sqlite3')
    backup.parent.mkdir(exist_ok=True)
    with connect() as src, sqlite3.connect(backup) as dst:
        src.backup(dst)
    # Avoid Custom.__init__: it marks in-flight jobs interrupted on service start.
    publisher = object.__new__(Custom)
    publisher.studio = SimpleNamespace(data_dir=args.data_dir, connect=connect)
    publisher.free_dir = args.data_dir / 'custom-free'
    for p in candidates:
        job_dir = args.data_dir / 'publication-jobs' / p['job'] / 'app-free'
        if job_dir.exists():
            existing = json.loads((job_dir / 'manifest.json').read_text())
            if existing != p['manifest']:
                raise ValueError('Refusing to overwrite different immutable candidate')
        else:
            (job_dir / 'lines').mkdir(parents=True)
            (job_dir / 'audio.mp3').write_bytes(audio)
            (job_dir / 'lines/01_woody.mp3').write_bytes(audio)
            shutil.copyfile(args.bundle / f'{p["variant"]}.sh', job_dir / 'motion.sh')
            (job_dir / 'manifest.json').write_text(json.dumps(p['manifest'], ensure_ascii=False, indent=2))
        now = time.time()
        with connect() as c:
            c.execute('BEGIN IMMEDIATE')
            c.execute('INSERT OR IGNORE INTO custom_works VALUES(?,?,?,?,?,?,?,?,?)', (p['id'], 1, json.dumps(p['data'], ensure_ascii=False), 'ready', 'upload', 1., p['job'], None, now))
            c.execute('INSERT OR IGNORE INTO publications VALUES(?,?,?,?,?,?,?,?)', (p['job'], 'custom-' + p['id'], '', p['fingerprint'], 'prepared', None, None, now))
        result = publisher._publish_app_free({'id': p['id']}, p['job'])
        with connect() as c:
            c.execute('UPDATE custom_works SET status=?,error=NULL WHERE id=?', ('published', p['id']))
            c.execute('UPDATE publications SET status=?,result=?,error=NULL WHERE id=?', ('ready', json.dumps(result, ensure_ascii=False), p['job']))
    print(json.dumps({'published': summary, 'database_backup': str(backup)}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
