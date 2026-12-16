"""Import approved chapter audio and multi-role timing. Never transcodes or publishes."""
import hashlib
import json
import math
import shutil
import subprocess
import tempfile
import zipfile
from functools import lru_cache
from pathlib import Path, PurePosixPath

SCHEMA = 'audiobook-performance-1.0'

MOTION_ALGORITHM = 'multi_role_speech_dance_listener_v5'

ROLE_SPECS = (
    {'roleId': 'woody', 'dollId': 'MINI-WOODY', 'name': '胡迪', 'aliases': ('胡迪', 'woody', 'mini-woody', 'hd-o-wjzdy5')},
    {'roleId': 'buzz', 'dollId': 'MINI-BUZZ', 'name': '巴斯光年', 'aliases': ('巴斯光年', '巴斯', 'buzz', 'mini-buzz', 'bsgn-o-wjzdy5')},
    {'roleId': 'jessie', 'dollId': 'MINI-JESSIE', 'name': '翠丝', 'aliases': ('翠丝', 'jessie', 'mini-jessie')},
    {'roleId': 'rex', 'dollId': 'MINI-REX', 'name': '抱抱龙', 'aliases': ('抱抱龙', 'rex', 'mini-rex')},
    {'roleId': 'alien', 'dollId': 'MINI-ALIEN', 'name': '三眼仔', 'aliases': ('三眼仔', 'alien', 'mini-alien')},
    {'roleId': 'lotso', 'dollId': 'MINI-LOTSO', 'name': '草莓熊', 'aliases': ('草莓熊', 'lotso', 'mini-lotso')},
    {'roleId': 'eve', 'dollId': 'MINI-EVE', 'name': '伊娃', 'aliases': ('伊娃', 'eve', 'mini-eve')},
    {'roleId': 'walle', 'dollId': 'MINI-WALLE', 'name': '瓦力', 'aliases': ('瓦力', 'walle', 'wall-e', 'mini-walle')},
    {'roleId': 'shin_a1', 'dollId': 'MINI-ROBOT-A1', 'name': '蜡笔小新·新高气傲', 'aliases': ('新高气傲', 'shin_a1', 'mini-robot-a1')},
    {'roleId': 'shin_a2', 'dollId': 'MINI-ROBOT-A2', 'name': '蜡笔小新·新生无奈', 'aliases': ('新生无奈', 'shin_a2', 'mini-robot-a2')},
    {'roleId': 'shin_a3', 'dollId': 'MINI-ROBOT-A3', 'name': '蜡笔小新·新驰神往', 'aliases': ('新驰神往', 'shin_a3', 'mini-robot-a3')},
    {'roleId': 'shin_a4', 'dollId': 'MINI-ROBOT-A4', 'name': '蜡笔小新·新花路放', 'aliases': ('新花路放', 'shin_a4', 'mini-robot-a4')},
    {'roleId': 'maruko_wlgz', 'dollId': 'XWZ-O-WLGZ', 'name': '樱桃小丸子·丸乐公主', 'aliases': ('丸乐公主', 'maruko_wlgz', 'xwz-o-wlgz')},
    {'roleId': 'maruko_wpjl', 'dollId': 'XWZ-O-WPJL', 'name': '樱桃小丸子·丸皮精灵', 'aliases': ('丸皮精灵', 'maruko_wpjl', 'xwz-o-wpjl')},
    {'roleId': 'maruko_wqgj', 'dollId': 'XWZ-O-WQGJ', 'name': '樱桃小丸子·丸趣歌姬', 'aliases': ('丸趣歌姬', 'maruko_wqgj', 'xwz-o-wqgj')},
    {'roleId': 'maruko_wqbh', 'dollId': 'XWZ-O-WQBH', 'name': '樱桃小丸子·丸全不会', 'aliases': ('丸全不会', 'maruko_wqbh', 'xwz-o-wqbh')},
    {'roleId': 'minion_james', 'dollId': 'ZMS-O-XHR3', 'name': '小黄人·导演', 'aliases': ('小黄人导演', '导演', 'james', 'minion_james', 'zms-o-xhr3')},
    {'roleId': 'minion_henry', 'dollId': 'HL-O-XHR3', 'name': '小黄人·摄影师', 'aliases': ('小黄人摄影师', '摄影师', 'henry', 'minion_henry', 'hl-o-xhr3')},
)
ROLE_BY_ID = {spec['roleId']: spec for spec in ROLE_SPECS}
ROLE_BY_DOLL = {spec['dollId']: spec for spec in ROLE_SPECS}
ALL_ROLES_ALIASES = {'全体', '全员', '所有角色', 'all'}
MIN_LISTENER_GAP_MS = 2000


def match_role_id(character):
    base = str(character or '').split('（')[0].split('(')[0].strip()
    lowered = base.lower()
    for spec in ROLE_SPECS:
        if lowered in spec['aliases']:
            return spec['roleId']
    return None


def is_all_roles(character):
    base = str(character or '').split('（')[0].split('(')[0].strip().lower()
    return base in ALL_ROLES_ALIASES


def normalize_target_roles(roles):
    from .dolls import canonical_doll_id
    if not isinstance(roles, (list, tuple)):
        raise ValueError('适配玩偶列表无效')
    seen = set()
    ordered = []
    for item in roles:
        key = str(item or '').strip()
        canon = canonical_doll_id(key)
        role_id = key.lower() if key.lower() in ROLE_BY_ID else (ROLE_BY_DOLL[canon]['roleId'] if canon in ROLE_BY_DOLL else None)
        if not role_id:
            raise ValueError('不支持的玩偶角色：' + key)
        if role_id not in seen:
            seen.add(role_id)
            ordered.append(role_id)
    if not ordered:
        raise ValueError('请至少选择一个适配玩偶')
    order_index = {spec['roleId']: idx for idx, spec in enumerate(ROLE_SPECS)}
    ordered.sort(key=lambda r: order_index[r])
    return ordered


def role_cue_counts(data):
    counts = {spec['roleId']: {'speech': 0, 'dance': 0} for spec in ROLE_SPECS}
    timeline = data.get('dialogueTimeline') or {}
    for cue in timeline.get('cues', []):
        character = cue.get('character', '')
        intent = cue.get('intent') or 'speaking'
        if intent == 'dancing':
            if is_all_roles(character):
                for spec in ROLE_SPECS:
                    counts[spec['roleId']]['dance'] += 1
            else:
                role_id = match_role_id(character)
                if role_id:
                    counts[role_id]['dance'] += 1
        elif cue.get('roleType') == 'character':
            role_id = match_role_id(character)
            if role_id:
                counts[role_id]['speech'] += 1
    return counts


def detect_chapter_roles(data):
    counts = role_cue_counts(data)
    detected = [spec['roleId'] for spec in ROLE_SPECS if counts[spec['roleId']]['speech'] or counts[spec['roleId']]['dance']]
    return detected or ['woody']


@lru_cache(maxsize=1)
def speech_motion_revision():
    """Invalidate chapter motion when speech, dance or listener engines or poses change."""
    root = Path(__file__).resolve().parents[1]
    files = [
        'studio/audiobook_performance.py',
        'studio/speech_gesture.py',
        'studio/woody_speech_motion.py',
        'studio/human_choreo_motion.py',
        'studio/audiobook_listener_motion.py',
        'studio/tts_markup.py',
        'data/woody_speech_poses.json',
        'data/buzz_speech_poses.json',
        'data/jessie_speech_poses.json',
        'data/signature_motifs.json',
    ]
    from .motion_v5 import motion_revision
    digest = hashlib.sha256(motion_revision().encode())
    for name in files:
        digest.update(name.encode())
        digest.update((root / name).read_bytes())
    return digest.hexdigest()


def relative_file(value):
    if not isinstance(value, str) or not value or '\\' in value:
        raise ValueError('Invalid relative audio file')
    path = PurePosixPath(value)
    if path.is_absolute() or '..' in path.parts or ':' in value:
        raise ValueError('Invalid relative audio file')
    return path


def validate(data, audio):
    if (data.get('schemaVersion') != SCHEMA or data.get('kind') != 'single_role_audiobook'
            or data.get('roleId') != 'woody' or data.get('dollId') != 'MINI-WOODY'
            or data.get('clock') != 'chapter_audio_position_ms' or data.get('outsideCueBehavior') != 'idle'):
        raise ValueError('Unsupported audiobook performance manifest')
    duration = data['chapter']['durationMs']
    if type(duration) is not int or duration <= 0:
        raise ValueError('Invalid chapter duration')
    if (data['audio'].get('format') != 'mp3' or len(audio) != data['audio'].get('bytes')
            or hashlib.sha256(audio).hexdigest() != data['audio'].get('sha256')):
        raise ValueError('Chapter MP3 integrity check failed')
    ids = set()
    previous_end = 0
    for cue in data['cues']:
        if (cue.get('roleId') != 'woody' or cue.get('dollId') != 'MINI-WOODY'
                or cue.get('character', '').split('（')[0].split('(')[0] != '胡迪'
                or not isinstance(cue.get('text'), str) or not cue['text'].strip()):
            raise ValueError('Timeline contains a non-Woody or empty cue')
        start, end = cue.get('startMs'), cue.get('endMs')
        if (type(start) is not int or type(end) is not int or not 0 <= start < end <= duration
                or cue.get('durationMs') != end - start or cue.get('cueId') in ids
                or not cue.get('cueId') or start < previous_end):
            raise ValueError('Invalid, duplicate or overlapping dialogue timestamps')
        if cue.get('timingSource') not in ('generated_subtitle', 'original_decoded_audio', 'music_unit_segment'):
            raise ValueError('Unverified timing source')
        if cue.get('intent') not in (None, 'speaking', 'dancing'):
            raise ValueError('Unsupported cue intent')
        ids.add(cue['cueId'])
        previous_end = end
    for cue in data.get('pending', []) + data.get('omitted', []):
        if cue.get('roleId') != 'woody' or cue.get('dollId') != 'MINI-WOODY':
            raise ValueError('Timeline contains another role')
    needs_review = bool(data.get('pending')) or any(c.get('needsReview') or c.get('clipped') for c in data['cues'])
    if data.get('status') != ('needs_review' if needs_review else 'ready'):
        raise ValueError('Timeline review status is inconsistent')
    if 'dialogueTimeline' not in data:
        raise ValueError('仅支持包含全角色时间线(dialogueTimeline)的新版发布平台导入包')
    validate_dialogue_timeline(data['dialogueTimeline'], data)
    return data


def validate_dialogue_timeline(timeline, performance):
    if (not isinstance(timeline, dict)
            or timeline.get('schemaVersion') != 'audiobook-dialogue-timeline-1.0'
            or timeline.get('kind') != 'chapter_dialogue_timeline'
            or timeline.get('clock') != 'chapter_audio_position_ms'
            or timeline.get('chapter') != performance['chapter']
            or timeline.get('audio') != performance['audio']
            or timeline.get('status') != 'ready' or timeline.get('pending')):
        raise ValueError('Incomplete or mismatched chapter dialogue timeline')
    ids, previous_end = set(), 0
    for cue in timeline['cues']:
        start, end = cue.get('startMs'), cue.get('endMs')
        if (not cue.get('cueId') or cue['cueId'] in ids
                or not isinstance(cue.get('text'), str) or not cue['text'].strip()
                or not isinstance(cue.get('character'), str) or not cue['character'].strip()
                or cue.get('roleType') not in ('character', 'narrator')
                or type(start) is not int or type(end) is not int
                or not previous_end <= start < end <= performance['chapter']['durationMs']
                or cue.get('durationMs') != end - start
                or cue.get('needsReview') or cue.get('clipped')
                or cue.get('intent') not in (None, 'speaking', 'dancing')
                or cue.get('timingSource') not in ('generated_subtitle', 'original_decoded_audio', 'music_unit_segment')):
            raise ValueError('Invalid chapter dialogue timestamp')
        ids.add(cue['cueId'])
        previous_end = end


def read_package(source):
    source = Path(source)
    if zipfile.is_zipfile(source):
        with zipfile.ZipFile(source) as archive:
            def read(name, limit):
                entries = [i for i in archive.infolist() if i.filename == name]
                if len(entries) != 1 or entries[0].file_size > limit:
                    raise ValueError('Missing, duplicate or oversized package entry: ' + name)
                return archive.read(entries[0])
            data = json.loads(read('performance.json', 4 * 1024 * 1024))
            name = str(relative_file(data['audio']['file']))
            audio = read(name, 128 * 1024 * 1024)
    else:
        if source.stat().st_size > 4 * 1024 * 1024:
            raise ValueError('Oversized timeline')
        data = json.loads(source.read_text())
        name = relative_file(data['audio']['file'])
        file = (source.parent / str(name)).resolve()
        if not file.is_relative_to(source.parent.resolve()) or file.stat().st_size > 128 * 1024 * 1024:
            raise ValueError('Audio must be inside the package')
        audio = file.read_bytes()
    return validate(data, audio), audio


def import_package(source, output, action_library=None, target_roles=None):
    data, audio = read_package(source)
    roles = normalize_target_roles(target_roles) if target_roles is not None else detect_chapter_roles(data)
    # Content-addressed, immutable imports. Keep the approved mix byte-for-byte.
    fingerprint = hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    if action_library:
        fingerprint = hashlib.sha256((
            fingerprint + ':' + speech_motion_revision() + ':' + ','.join(roles) + ':'
            + str(Path(action_library).resolve()) + (Path(action_library) / 'current.json').read_text()
        ).encode()).hexdigest()
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    target = output / fingerprint
    if target.exists():
        return target
    with tempfile.TemporaryDirectory(prefix='.audiobook-', dir=output) as temporary:
        stage = Path(temporary)
        (stage / 'chapter.mp3').write_bytes(audio)
        probe = json.loads(subprocess.check_output(['ffprobe', '-v', 'error', '-show_entries',
            'format=duration:stream=codec_name', '-of', 'json', str(stage / 'chapter.mp3')]))
        if (not probe['streams'] or any(s.get('codec_name') != 'mp3' for s in probe['streams'])
                or abs(float(probe['format']['duration']) * 1000 - data['chapter']['durationMs']) > 150):
            raise ValueError('Chapter MP3 duration or codec does not match timeline')
        data['audio']['file'] = 'chapter.mp3'
        data['dialogueTimeline']['audio']['file'] = 'chapter.mp3'
        data['targetRoles'] = roles
        if action_library:
            build_actions(data, stage, action_library, target_roles=roles)
        (stage / 'performance.json').write_text(json.dumps(data, ensure_ascii=False, indent=2))
        shutil.copyfile(Path(__file__).with_name('audiobook_preview.html'), stage / 'index.html')
        # JSON in a separate script assignment supports file:// previews without fetch/CORS.
        (stage / 'timeline.js').write_text('window.performanceData=' + json.dumps(data, ensure_ascii=False).replace('<', '\\u003c') + ';')
        stage.rename(target)
    return target


def _clear_audio_triggers(raw):
    # A chapter has one continuous audio player. Every motion frame must
    # suppress embedded audio triggers, including the authored endpoint.
    binary = bytearray(raw)
    for offset in range(0, len(binary), 59):
        binary[offset + 57:offset + 59] = b'\xfc\xfc'
    return bytes(binary)


def _role_active_cues(data, role_id):
    timeline = data.get('dialogueTimeline')
    if not timeline:
        raise ValueError('缺少全角色时间线(dialogueTimeline)')
    result = []
    for cue in timeline['cues']:
        intent = cue.get('intent') or 'speaking'
        character = cue.get('character', '')
        if intent == 'dancing':
            if match_role_id(character) == role_id or is_all_roles(character):
                result.append(cue)
        elif cue.get('roleType') == 'character' and match_role_id(character) == role_id:
            result.append(cue)
    return result


def _build_role_actions(data, directory, chapter_audio, role_id):
    from .audiobook_listener_motion import generate_audiobook_listener_motion
    from .beat_dance import analyze_beats
    from .human_choreo_motion import generate_human_choreo_motion
    from .woody_speech_motion import generate_speech_action
    from .speech_gesture import SpeechMotionState

    spec = ROLE_BY_ID[role_id]
    doll_id = spec['dollId']
    folder = directory / 'actions' / role_id
    folder.mkdir(parents=True, exist_ok=True)
    duration_ms = data['chapter']['durationMs']
    grid_end_ms = (duration_ms // 50) * 50

    active_actions = []
    skipped = []
    counts = {'speech': 0, 'dance': 0, 'listening': 0}

    def save_action(binary, cue_id, intent, start_ms, diagnostics):
        cleaned = _clear_audio_triggers(binary)
        name = f'actions/{role_id}/{len(active_actions) + len(listener_actions) + 1:04d}.bin'
        (directory / name).write_bytes(cleaned)
        return {
            'cueId': cue_id,
            'roleId': role_id,
            'dollId': doll_id,
            'intent': intent,
            'startMs': start_ms,
            'endMs': start_ms + diagnostics['duration_ms'],
            'file': name,
            'sha256': hashlib.sha256(cleaned).hexdigest(),
            'diagnostics': diagnostics,
        }

    listener_actions = []
    speech_state = SpeechMotionState()
    for cue in _role_active_cues(data, role_id):
        if cue.get('intent') == 'dancing':
            quantized_start = math.ceil(cue['startMs'] / 50) * 50
            budget_ms = min(cue['endMs'], grid_end_ms) - quantized_start
            if budget_ms < 500:
                skipped.append({'cueId': cue['cueId'], 'reason': 'shorter_than_motion_budget'})
                continue
            try:
                analysis = analyze_beats(chapter_audio, budget_ms, start_ms=quantized_start, include_features=True)
                binary, diagnostics = generate_human_choreo_motion(
                    chapter_audio,
                    budget_ms,
                    {'algorithm': 'human_choreo_v2', 'intensity': 'natural', 'amplitude': 1.0, 'pace': 'normal', 'sync_offset_ms': 0},
                    audio_code=0xFCFC,
                    role=role_id,
                    _analysis=analysis,
                )
            except Exception as error:
                raise ValueError(f'{spec["name"]}舞蹈动作生成失败（{cue["cueId"]}）：{error}') from error
            active_actions.append(save_action(binary, cue['cueId'], 'dancing', quantized_start, diagnostics))
            counts['dance'] += 1
            continue

        length = cue['durationMs']
        count = 1  # Speech is planned once across the complete cue.
        for index in range(count):
            start = cue['startMs'] + length * index // count
            end = min(cue['startMs'] + length * (index + 1) // count, grid_end_ms)
            quantized_start = math.ceil(start / 50) * 50
            budget_ms = end - quantized_start
            if budget_ms < 500:
                skipped.append({'cueId': cue['cueId'], 'reason': 'shorter_than_motion_budget'})
                continue
            try:
                binary, diagnostics = generate_speech_action(
                    chapter_audio,
                    budget_ms,
                    role=role_id,
                    intensity='natural',
                    start_ms=quantized_start,
                    emotion=cue.get('emotion') or 'neutral',
                    text=cue.get('text', ''),
                    audio_code=0xFCFC,
                    seed_material=data['audio']['sha256'] + role_id + cue['cueId'] + str(index),
                    frame_limit=512 * 1024 // 59,
                    motion_state=speech_state,
                )
            except ValueError as error:
                raise ValueError(f'{spec["name"]}对白动作生成失败（{cue["cueId"]}）：{error}') from error
            active_actions.append(save_action(binary, cue['cueId'], 'speaking', quantized_start, diagnostics))
            counts['speech'] += 1

    active_actions.sort(key=lambda a: (a['startMs'], a['endMs']))

    # Fill all non-speaking / non-dancing intervals with natural listener companion motion.
    cursor = 0
    gaps = []
    for action in active_actions:
        if action['startMs'] > cursor:
            gaps.append((cursor, action['startMs']))
        cursor = max(cursor, action['endMs'])
    if cursor < grid_end_ms:
        gaps.append((cursor, grid_end_ms))

    for gap_index, (gap_start, gap_end) in enumerate(gaps, 1):
        budget_ms = ((gap_end - gap_start) // 50) * 50
        if budget_ms < MIN_LISTENER_GAP_MS:
            continue
        try:
            binary, diagnostics = generate_audiobook_listener_motion(
                chapter_audio,
                budget_ms,
                {'algorithm': 'audiobook_listener_v2', 'intensity': 'natural', 'amplitude': 1.0, 'pace': 'normal', 'sync_offset_ms': 0},
                start_ms=gap_start,
                audio_code=0xFCFC,
                role=role_id,
            )
        except Exception as error:
            raise ValueError(f'{spec["name"]}聆听动作生成失败（{gap_start}..{gap_end}ms）：{error}') from error
        listener_actions.append(save_action(binary, f'listen/{role_id}/{gap_index:04d}', 'listening', gap_start, diagnostics))
        counts['listening'] += 1

    combined = sorted(active_actions + listener_actions, key=lambda a: (a['startMs'], a['endMs']))
    return {
        'roleId': role_id,
        'dollId': doll_id,
        'name': spec['name'],
        'actions': combined,
        'skipped': skipped,
        'counts': counts,
        'status': 'partial' if skipped else 'ready',
    }


def build_actions(data, directory, library=None, target_roles=None):
    """Generate speech, dance, and listener motions for all selected doll roles."""
    if data['status'] != 'ready':
        raise ValueError('Resolve pending/clipped cues before building actions')
    if 'dialogueTimeline' not in data:
        raise ValueError('仅支持包含全角色时间线(dialogueTimeline)的新版发布平台导入包')
    roles = normalize_target_roles(target_roles) if target_roles is not None else (
        normalize_target_roles(data['targetRoles']) if data.get('targetRoles') else detect_chapter_roles(data)
    )
    directory = Path(directory)
    chapter_audio = directory / 'chapter.mp3'
    if not chapter_audio.is_file():
        candidate = directory / data['audio']['file']
        chapter_audio = candidate if candidate.is_file() else None
    role_motions = {}
    for role_id in roles:
        role_motions[role_id] = _build_role_actions(data, directory, chapter_audio, role_id)
    primary_role = 'woody' if 'woody' in role_motions else roles[0]
    primary = role_motions[primary_role]
    data['targetRoles'] = roles
    data['motion'] = {
        'mode': MOTION_ALGORITHM,
        'algorithm': MOTION_ALGORITHM,
        'motion_version': 'v5',
        'revision': speech_motion_revision(),
        'clock': data['clock'],
        'outsideCueBehavior': 'listening',
        'targetRoles': roles,
        'roles': role_motions,
        'actions': primary['actions'],
        'skipped': primary['skipped'],
        'status': 'partial' if any(r['status'] == 'partial' for r in role_motions.values()) else 'ready',
        'published': False,
    }
