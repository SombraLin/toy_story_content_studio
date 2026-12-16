"""Private uploaded original audio, reviewable ASR cues, fixed-clock motion export."""
from functools import lru_cache
from .motion_v5 import motion_revision
import hashlib
import json
import logging
import math
import os
import re
import secrets
import shutil
import tempfile
import threading
import time
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit
from .core import Problem, provider_config

OPTIONS = [
    {'id': 'static', 'label': '静止（固定姿态）'},
    {'id': 'auto_speech', 'label': '自动说话'},
    {'id': 'nod', 'label': '点头'},
    {'id': 'wave', 'label': '挥手'},
    {'id': 'emphasis', 'label': '强调'},
    {'id': 'look_left', 'label': '左看'},
    {'id': 'look_right', 'label': '右看'},
]


def problem(message, status=400):
    raise Problem(message, status, code='DIALOGUE_CREATION_ERROR')


def normalize_segments(rows, duration):
    if not isinstance(rows, list) or not 1 <= len(rows) <= 1000:
        problem('音频片段须为 1～1000 段')
    result, ids, previous_start, selected_end = [], set(), 0, 0
    for row in rows:
        if not isinstance(row, dict): problem('对白片段格式无效')
        sid, start, end = row.get('segment_id'), row.get('start_ms'), row.get('end_ms')
        mode = row.get('motion_mode', 'static')
        if not isinstance(sid, str) or not re.fullmatch(r'seg_[A-Za-z0-9_-]{1,60}', sid) or sid in ids:
            problem('对白片段标识无效或重复')
        selected = row.get('selected', mode != 'static')  # Legacy drafts retain their explicit actions.
        if type(selected) is not bool: problem('对白勾选状态须为布尔值')
        if type(start) is not int or type(end) is not int or not previous_start <= start < end <= duration:
            problem('对白时间须按开始时间排列且在音频范围内')
        if selected and start < selected_end: problem('勾选的对白区间不能重叠，请调整时间或取消其中一段')
        if mode not in {o['id'] for o in OPTIONS}: problem('请选择有效动作')
        if selected and mode != 'static' and end // 50 * 50 - math.ceil(start / 50) * 50 < 500:
            problem('动作区间至少需要 0.5 秒，请调整时间或选择静止')
        text, speaker = row.get('text', ''), row.get('speaker_id', 'unknown')
        if not isinstance(text, str) or len(text) > 2000 or not isinstance(speaker, str) or len(speaker) > 80:
            problem('对白文字或说话人无效')
        kind = row.get('kind', 'speech' if text.strip() or speaker.startswith('speaker_') else 'gap')
        if kind not in ('speech', 'gap', 'mixed'): problem('音频片段类型无效')
        result.append({'kind': kind, 'segment_id': sid, 'start_ms': start, 'end_ms': end, 'text': text,
                       'speaker_id': speaker, 'motion_mode': mode, 'selected': selected})
        ids.add(sid); previous_start = start
        if selected: selected_end = end
    return result


def full_timeline(rows, duration):
    """Keep every millisecond, including gaps; overlapping ASR becomes a reviewable mixed block."""
    source = normalize_segments(sorted(rows, key=lambda r: (r['start_ms'], r['end_ms'])), duration) if rows else []
    groups = []
    for row in source:
        if groups and row['start_ms'] < groups[-1]['end_ms']:
            group = groups[-1]
            group['end_ms'] = max(group['end_ms'], row['end_ms'])
            group['text'] = '\n'.join(t for t in (group['text'], row['text']) if t)
            group.update(kind='mixed', speaker_id='mixed', selected=False, motion_mode='auto_speech')
        else: groups.append(dict(row))
    result, cursor = [], 0
    def gap(start, end):
        return {'segment_id': f'seg_gap_{start}_{end}', 'start_ms': start, 'end_ms': end,
                'kind': 'gap', 'text': '', 'speaker_id': '', 'motion_mode': 'static', 'selected': False}
    for row in groups:
        if row['start_ms'] > cursor: result.append(gap(cursor, row['start_ms']))
        result.append(row); cursor = row['end_ms']
    if cursor < duration: result.append(gap(cursor, duration))
    return validate_timeline(result, duration)


def validate_timeline(rows, duration):
    result = normalize_segments(rows, duration)
    cursor = 0
    for row in result:
        if row['start_ms'] != cursor: problem('请保留完整时间线：片段须首尾相接，不能遗漏或重叠')
        cursor = row['end_ms']
    if cursor != duration: problem('请保留完整时间线至原声结束')
    return result


def motion_options(role):
    return [{**item, **({'label': '右看（回正）'} if role == 'rex' and item['id'] == 'look_right' else {})}
            for item in OPTIONS if role != 'lotso' or item['id'] not in ('look_left', 'look_right')]


LOOK_AMPLITUDE = .85
LOOK_AXES = {'woody': 3, 'buzz': 3, 'jessie': 1, 'alien': 0, 'rex': 3}


@lru_cache(maxsize=8)
def look_channel_limits(role):
    """Use observed factory endpoints, rather than the narrow co-speech pose envelope."""
    from .release_library import peer_api
    from .speech_gesture import get_doll_rig
    from .core import ROOT
    peer_api()
    from realtime_mock.authored_actions import load, asset, expand
    if role not in LOOK_AXES: problem('当前玩偶没有左右转头、转腰或眼珠自由度')
    library, index = load(Path(os.getenv('STUDIO_DEVICE_SERVICE_ROOT', ROOT.parent / 'aliyun_realtime_mock')) / 'assets/action-library')
    rig = get_doll_rig(role)
    values = [[rig.stand[j]] for j in range(4)]
    for action in index['dolls']['MINI-' + role.upper()]['actions']:
        frames, _ = expand(asset(library, index, action['normalized_file']).read_bytes())
        for frame in frames:
            for j in range(4): values[j].append(frame[7 + j])
    return tuple((min(v), max(v)) for v in values)


def look_pose(role, mode):
    from .speech_gesture import get_doll_rig
    if mode not in ('look_left', 'look_right'): problem('无效左右看动作')
    limits = look_channel_limits(role)
    rig = get_doll_rig(role); right = mode == 'look_right'; pose = list(rig.stand)
    # Round away from rest so integer quantization cannot reduce the requested percentage.
    for channel in ([LOOK_AXES[role], 1] if role == 'alien' else [LOOK_AXES[role]]):
        rest = rig.stand[channel]; endpoint = limits[channel][1 if right else 0]
        distance = math.ceil(abs(endpoint - rest) * LOOK_AMPLITUDE)
        pose[channel] = rest + (distance if endpoint >= rest else -distance)
    return tuple(pose)


def look_diagnostics(role, mode):
    from .speech_gesture import get_doll_rig
    axis = LOOK_AXES[role]; limits = look_channel_limits(role)[axis]
    rest = get_doll_rig(role).stand[axis]; target = look_pose(role, mode)[axis]
    available = abs(limits[1 if mode == 'look_right' else 0] - rest)
    return {'mode': mode, 'axis': axis, 'rest': rest, 'target': target,
            'factory_limits': list(limits), 'requested_amplitude': LOOK_AMPLITUDE,
            'actual_amplitude': abs(target - rest) / available if available else None,
            'rest_is_direction_endpoint': available == 0}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise Problem('语音识别服务返回了非预期跳转', 502)


def recognize(audio_url):
    """Only the ASR vendor supplies timestamps; never estimate them from text length."""
    cfg = provider_config()
    if not cfg['api_key']: problem('服务器尚未配置语音识别密钥', 503)
    workspace = cfg.get('workspace_id', '')
    if workspace and not re.fullmatch(r'[A-Za-z0-9_-]+', workspace): problem('语音识别空间配置无效', 503)
    base = 'https://' + (workspace + '.cn-beijing.maas.aliyuncs.com' if workspace else 'dashscope.aliyuncs.com') + '/api/v1'
    opener = urllib.request.build_opener(NoRedirect())
    def call(path, payload=None):
        headers = {'Authorization': 'Bearer ' + cfg['api_key'], 'Content-Type': 'application/json'}
        if payload is not None: headers['X-DashScope-Async'] = 'enable'
        request = urllib.request.Request(base + path, data=json.dumps(payload).encode() if payload is not None else None, headers=headers)
        try:
            with opener.open(request, timeout=45) as response: raw = response.read(2 * 1024 * 1024 + 1)
            if len(raw) > 2 * 1024 * 1024: problem('语音识别结果过大', 502)
            return json.loads(raw)['output']
        except Problem: raise
        except Exception: problem('语音识别请求失败，请稍后重试', 502)
    out = call('/services/audio/asr/transcription', {'model': 'paraformer-v2', 'input': {'file_urls': [audio_url]},
               'parameters': {'channel_id': [0], 'diarization_enabled': True, 'timestamp_alignment_enabled': True}})
    task = out.get('task_id', '')
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,100}', task): problem('语音识别未返回有效任务', 502)
    deadline = time.monotonic() + 900
    while time.monotonic() < deadline:
        out = call('/tasks/' + task)
        if out.get('task_status') == 'SUCCEEDED': break
        if out.get('task_status') not in ('PENDING', 'RUNNING'): problem('语音识别未完成，请重试', 502)
        time.sleep(3)
    else: problem('语音识别超时，请稍后重试', 504)
    results = out.get('results', [])
    if len(results) != 1 or results[0].get('subtask_status') != 'SUCCEEDED': problem('原声音频识别失败，请重试', 502)
    url = results[0].get('transcription_url', '')
    parsed = urlsplit(url)
    if parsed.scheme != 'https' or not (parsed.hostname or '').endswith('.aliyuncs.com') or parsed.username or parsed.port not in (None, 443):
        problem('识别结果地址无效', 502)
    try:
        with opener.open(url, timeout=45) as response: raw = response.read(2 * 1024 * 1024 + 1)
        if len(raw) > 2 * 1024 * 1024: problem('对白识别结果过大', 502)
        data = json.loads(raw)
        return [s for t in data['transcripts'] for s in t['sentences']]
    except Problem: raise
    except Exception: problem('无法读取对白识别结果', 502)


def preset_motion(role, mode, duration_ms):
    from .motion_v5 import finalize
    raw = _preset_frames(role, mode, duration_ms)
    if mode in ('look_left','look_right'):
        # Dedicated gaze presets use the factory range, including values outside
        # the smaller subset of poses sampled for generic dialogue.
        from .motion_v5 import refine
        from .speech_gesture import get_doll_rig
        from .dolls import doll_id_for_role
        rig=get_doll_rig(role)
        cfg=dict(stand=rig.stand,limits=look_channel_limits(role),
                 velocities=rig.max_vels,doll_id=doll_id_for_role(role))
        return refine(raw,cfg,keep_entry=True)[0]
    return finalize(raw, {'algorithm': mode}, role)[0]


def _preset_frames(role, mode, duration_ms):
    from .speech_gesture import get_doll_rig, map_pose, min_transition_ticks
    from .woody_speech_motion import _serialize_frame
    rig = get_doll_rig(role)
    if mode in ('look_left', 'look_right'):
        target = look_pose(role, mode); budget = duration_ms // 50
        move = max(3, min_transition_ticks(rig, rig.stand, target))
        back = max(3, min_transition_ticks(rig, target, rig.stand))
        if move + back > budget: problem('片段太短，无法安全完成左右看，请延长区间')
        raw = _serialize_frame(target, move, 0, 0xFCFC)
        remain = budget - move - back
        while remain:
            ticks = min(199, remain); raw += _serialize_frame(target, ticks, 0, 0xFCFC); remain -= ticks
        return raw + _serialize_frame(rig.stand, back, 0, 0xFCFC)
    targets = {'nod': [{'head': -.22}, {'head': .12}],
               'wave': [{'R': .4}, {'R': .28, 'yaw': .08}, {'R': .4}],
               'emphasis': [{'L': .22, 'R': .22, 'head': .1}]}[mode]
    poses = [map_pose(rig, t) for t in targets] + [rig.stand]
    prev, steps = rig.stand, []
    for pose in poses:
        ticks = max(2, min_transition_ticks(rig, prev, pose)); steps.append((pose, ticks)); prev = pose
    budget = duration_ms // 50
    if sum(t for _, t in steps) > budget: problem('该片段太短，无法安全完成所选动作，请改选静止或延长区间')
    # Explicit return to the same fixed pose before the next interval begins.
    raw = b''.join(_serialize_frame(p, ticks, 0, 0xFCFC) for p, ticks in steps)
    remain = budget - sum(t for _, t in steps)
    while remain:
        ticks = min(199, remain); raw += _serialize_frame(rig.stand, ticks, 0, 0xFCFC); remain -= ticks
    return raw


class DialogueCreation:
    def init_dialogue(self):
        (self.private.data_dir / 'dialogue').mkdir(mode=0o700, parents=True, exist_ok=True)
        with self.private.connect() as c:
            c.execute('CREATE TABLE IF NOT EXISTS dialogue_audio_grants(token TEXT PRIMARY KEY, content_id TEXT, expires REAL)')

    def dialogue_folder(self, id):
        if not re.fullmatch(r'uc_[0-9a-f]{32}', id): problem('无效作品标识')
        return self.private.data_dir / 'dialogue' / id

    def dialogue_body(self, id, body):
        with self.private.connect() as c:
            c.execute('UPDATE app_contents SET body=? WHERE id=?', (json.dumps(body, ensure_ascii=False), id))

    def create_dialogue(self, owner, headers, body, raw, key):
        if set(body) - {'device', 'partner', 'title'} or body.get('partner') is not None: problem('对白创作目前支持单玩偶')
        members = self.participants(body); self.accounts.owns(headers, [m['sn'] for m in members])
        title = body.get('title')
        if not isinstance(title, str) or not 1 <= len(title.strip()) <= 60: problem('作品名称须为 1～60 字')
        if not 0 < len(raw) <= 64 * 1024 * 1024: problem('请选择 64 MB 以内的音频')
        identity = {'device': members[0], 'partner': None, 'title': title.strip(), 'audio_sha256': hashlib.sha256(raw).hexdigest()}
        def operation():
            with self.private.connect() as c:
                if c.execute("SELECT COUNT(*) FROM app_contents WHERE status NOT IN ('draft','ready','failed')").fetchone()[0] >= 2:
                    problem('正在处理其他作品，请稍后再试', 429)
            upload = self.custom.upload(raw)
            from .content_tracks import pcm_duration
            source = self.custom.upload_dir / (upload['fingerprint'] + '.mp3')
            duration = round(pcm_duration(source))
            if not 500 <= duration <= 300000: problem('裁剪后的音频须在 0.5 秒～5 分钟之间')
            id = 'uc_' + hashlib.sha256((owner + '\0dialogue\0' + key).encode()).hexdigest()[:32]
            folder = self.dialogue_folder(id)
            try: folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            except PermissionError: problem('服务器音频目录无法写入，请联系维护人员', 503)
            shutil.copyfile(source, folder / 'audio.mp3')
            clean = {**identity, 'creation_kind': 'dialogue_audio', 'creation_request': title.strip(),
                     'duration_ms': duration, 'revision': 0, 'segments': []}
            with self.private.connect() as c:
                c.execute('INSERT INTO app_contents VALUES(?,?,?,?,?,?,?)', (id, owner, json.dumps(clean, ensure_ascii=False), 'analyzing_dialogue', None, None, time.time()))
            threading.Thread(target=self.analyze_dialogue, args=(id,), daemon=True).start()
            return {'content_id': id, 'status': 'analyzing_dialogue'}
        return self.idem(owner, 'dialogue', key, identity, operation)

    def dialogue_audio_grant(self, id):
        token = secrets.token_urlsafe(24)
        with self.private.connect() as c:
            c.execute('DELETE FROM dialogue_audio_grants WHERE expires<?', (time.time(),))
            c.execute('INSERT INTO dialogue_audio_grants VALUES(?,?,?)', (token, id, time.time() + 1800))
        base = os.getenv('STUDIO_PUBLIC_BASE_URL', 'http://182.92.117.29/toy-studio').rstrip('/')
        return base + '/api/v1/dialogue-analysis/' + token + '/audio.mp3'

    def dialogue_analysis_asset(self, token):
        if not re.fullmatch(r'[A-Za-z0-9_-]{32}', token): problem('音频不存在', 404)
        with self.private.connect() as c:
            row = c.execute('SELECT content_id,expires FROM dialogue_audio_grants WHERE token=?', (token,)).fetchone()
        if not row or row['expires'] < time.time(): problem('音频链接已过期', 410)
        self.row(row['content_id'])
        return self.dialogue_folder(row['content_id']) / 'audio.mp3'

    def analyze_dialogue(self, id):
        with self.worker_lock:
            try:
                row = self.row(id); body = row['body']; self.update(id, 'analyzing_dialogue')
                sentences = recognize(self.dialogue_audio_grant(id)); segments = []
                for s in sentences:
                    start, end = s.get('begin_time'), s.get('end_time')
                    if type(start) is not int or type(end) is not int: problem('识别结果缺少有效时间戳', 502)
                    end = min(end, body['duration_ms'])
                    if end <= start: continue
                    segments.append({'segment_id': 'seg_' + str(len(segments) + 1), 'start_ms': start, 'end_ms': end,
                                     'text': s.get('text', ''), 'speaker_id': 'speaker_' + str(s.get('speaker_id', 'unknown')),
                                     'selected': False, 'motion_mode': 'auto_speech' if end // 50 * 50 - math.ceil(start / 50) * 50 >= 500 else 'static'})
                segments.sort(key=lambda r: (r['start_ms'], r['end_ms']))
                # Preserve vendor timestamps even for overlapping speakers. The editor
                # exposes every segment and requires corrected non-overlapping intervals
                # before export; never silently move a recognized sentence boundary.
                overlap = any(a['end_ms'] > b['start_ms'] for a, b in zip(segments, segments[1:]))
                segments = full_timeline(segments, body['duration_ms'])
                body.update(segments=segments, revision=1, timeline_version=2, needs_timing_review=overlap)
                self.dialogue_body(id, body); self.update(id, 'draft')
            except Exception as exc:
                logging.getLogger(__name__).warning('Dialogue analysis failed content=%s type=%s', id, type(exc).__name__)
                self.update(id, 'failed', str(exc) if isinstance(exc, Problem) else '对白分析失败，请重试')

    def dialogue_detail(self, row):
        body = dict(row['body'])
        if body.get('segments') and body.get('timeline_version') != 2:
            body['segments'] = full_timeline(body['segments'], body['duration_ms']); body['timeline_version'] = 2
        return {**body, 'content_id': row['id'], 'status': row['status'], 'error': row['error'], 'lines': [],
                'motion_options': motion_options(__import__('studio.dolls', fromlist=['role_for_doll_id']).role_for_doll_id(body['device']['doll_id'])), 'can_activate': row['status'] == 'ready', 'created_at': __import__('datetime').datetime.fromtimestamp(row['created'], __import__('datetime').timezone.utc).isoformat()}

    def edit_dialogue(self, owner, headers, id, data):
        with self.lock:
            row = self.row(id, owner); body = row['body']
            if body.get('creation_kind') != 'dialogue_audio' or row['status'] not in ('draft', 'ready', 'failed'): problem('当前不能编辑对白', 409)
            self.accounts.owns(headers, [body['device']['sn']])
            if set(data) != {'revision', 'title', 'segments'} or type(data['revision']) is not int or data['revision'] != body['revision']:
                problem('草稿已变化，请重新打开', 409)
            title = data['title']
            if not isinstance(title, str) or not 1 <= len(title.strip()) <= 60: problem('作品名称须为 1～60 字')
            segments = validate_timeline(data['segments'], body['duration_ms'])
            from .dolls import role_for_doll_id
            allowed = {o['id'] for o in motion_options(role_for_doll_id(body['device']['doll_id']))}
            if any(s['motion_mode'] not in allowed for s in segments): problem('所选动作不支持当前玩偶')
            body.update(title=title.strip(), segments=segments, revision=body['revision'] + 1, timeline_version=2, needs_timing_review=False)
            self.dialogue_body(id, body)
            # Keep the previous completed export usable until a new export succeeds.
            self.update(id, 'ready' if body.get('export_revision') else 'draft')
            return self.detail(id, owner)

    def confirm_dialogue(self, owner, headers, id, data, key):
        with self.lock:
            row = self.row(id, owner); body = row['body']
            if set(data) != {'revision'} or type(data['revision']) is not int or data['revision'] != body['revision']: problem('草稿已变化，请重新确认', 409)
            self.accounts.owns(headers, [body['device']['sn']])
            if not body.get('segments'): problem('请先完成对白分析', 409)
            selected = normalize_segments(body['segments'], body['duration_ms'])
            if not any(s['selected'] for s in selected): problem('请至少勾选一段需要玩偶表演的对白')
            def operation():
                if row['status'] not in ('draft', 'ready', 'failed'): problem('作品正在处理，请稍等', 409)
                with self.private.connect() as c:
                    if c.execute("SELECT COUNT(*) FROM app_contents WHERE status NOT IN ('draft','ready','failed')").fetchone()[0] >= 2: problem('正在处理其他作品，请稍后再试', 429)
                self.update(id, 'making_dialogue')
                threading.Thread(target=self.generate_dialogue, args=(id,), daemon=True).start()
                return {'content_id': id, 'status': 'making_dialogue'}
            return self.idem(owner, 'dialogue-confirm/' + id, key, data, operation)

    def generate_dialogue(self, id):
        with self.worker_lock:
            row = self.row(id); body = row['body']
            try:
                from .speech_gesture import generate_co_speech_motion, get_doll_rig, SpeechMotionState
                from .content_tracks import motion_track
                from .dolls import role_for_doll_id
                source = self.dialogue_folder(id) / 'audio.mp3'; role = role_for_doll_id(body['device']['doll_id'])
                if not source.is_file():
                    from .oss_storage import OssStorage
                    oss = OssStorage.load_optional()
                    if oss is not None:
                        with self.private.connect() as c:
                            oss_row = c.execute('SELECT audio_key FROM creation_oss_assets WHERE content_id=? LIMIT 1', (id,)).fetchone()
                        if oss_row and oss_row['audio_key']:
                            source.parent.mkdir(parents=True, exist_ok=True)
                            source.write_bytes(oss.get_bytes(oss_row['audio_key']))
                if not source.is_file(): problem('原声文件不存在，请重新上传', 404)
                rig = get_doll_rig(role); cues = []; looks = []; speech_diagnostics = []
                speech_state = SpeechMotionState()
                segments = normalize_segments(body['segments'], body['duration_ms'])
                if not any(s['selected'] for s in segments): problem('请至少勾选一段需要玩偶表演的对白')
                for segment in segments:
                    if not segment['selected']: continue
                    mode = segment['motion_mode']
                    if mode == 'static': continue
                    start = math.ceil(segment['start_ms'] / 50) * 50; end = segment['end_ms'] // 50 * 50
                    if mode in ('look_left', 'look_right'): looks.append({**look_diagnostics(role, mode), 'start_ms': start, 'end_ms': end})
                    if mode == 'auto_speech':
                        raw, speech_diag = generate_co_speech_motion(
                            source, end - start, role=role, start_ms=start,
                            text=segment['text'], seed_material=f'{id}:{segment["segment_id"]}',
                            frame_limit=512 * 1024 // 59, motion_state=speech_state,
                        )
                        speech_diagnostics.append({'segment_id': segment['segment_id'], **speech_diag})
                        cues.append({'startMs': start, 'limitEndMs': end, 'raw': raw, 'speech': speech_diag})
                        continue
                    # Explicit presets retain their own interval behavior.
                    cursor = start
                    while cursor < end:
                        stop = end if mode in ('look_left', 'look_right') else min(end, cursor + 10000)
                        if 0 < end - stop < 500: stop = end
                        raw = preset_motion(role, mode, stop - cursor)
                        cues.append({'startMs': cursor, 'limitEndMs': stop, 'raw': raw}); cursor = stop
                raw, diag = motion_track(body['duration_ms'], cues, bytes(rig.stand))
                folder = self.dialogue_folder(id); target = folder / ('export-' + str(body['revision']) + '-' + motion_revision())
                with tempfile.TemporaryDirectory(prefix='.export-', dir=folder) as temp:
                    stage = Path(temp); shutil.copyfile(source, stage / 'audio.mp3'); (stage / 'motion.sh').write_bytes(raw)
                    audio = (stage / 'audio.mp3').read_bytes()
                    meta = {'motion_revision': motion_revision(), 'motion_version':'v5', 'duration_ms': diag['duration_ms'], 'source_duration_ms': body['duration_ms'],
                            'audio': {'bytes': len(audio), 'sha256': hashlib.sha256(audio).hexdigest()}, 'action': diag, 'look_motion': looks,
                            'speech_motion': speech_diagnostics}
                    (stage / 'track.json').write_text(json.dumps(meta))
                    if not target.exists(): stage.rename(target)
                body['export_revision'] = body['revision']; body['export_engine'] = motion_revision(); self.dialogue_body(id, body); self.sync_creation_to_oss(id); self.update(id, 'ready')
            except Exception as exc:
                logging.getLogger(__name__).exception('Dialogue export failed content=%s', id)
                self.update(id, 'ready' if body.get('export_revision') else 'failed', str(exc) if isinstance(exc, Problem) else '动作生成失败，请调整片段后重试')

    def dialogue_material(self, row):
        engine = row['body'].get('export_engine', '')
        suffix = '-' + engine if re.fullmatch(r'v[0-9]+-[0-9a-f]{16}', engine) else ''
        folder = self.dialogue_folder(row['id']) / ('export-' + str(row['body'].get('export_revision', 0)) + suffix)
        if not (folder / 'track.json').is_file(): problem('作品尚未生成', 409)
        return folder, json.loads((folder / 'track.json').read_text())
