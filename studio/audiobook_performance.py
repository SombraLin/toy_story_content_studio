"""Import approved chapter audio and Woody-only timing. Never transcodes or publishes."""
import hashlib
import json
import math
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

SCHEMA = 'audiobook-performance-1.0'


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
        raise ValueError('Only Woody single-role chapter timelines are supported')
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
        if cue.get('timingSource') not in ('generated_subtitle', 'original_decoded_audio'):
            raise ValueError('Unverified timing source')
        ids.add(cue['cueId'])
        previous_end = end
    for cue in data.get('pending', []) + data.get('omitted', []):
        if cue.get('roleId') != 'woody' or cue.get('dollId') != 'MINI-WOODY':
            raise ValueError('Timeline contains another role')
    needs_review = bool(data.get('pending')) or any(c.get('needsReview') or c.get('clipped') for c in data['cues'])
    if data.get('status') != ('needs_review' if needs_review else 'ready'):
        raise ValueError('Timeline review status is inconsistent')
    return data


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


def import_package(source, output, action_library=None):
    data, audio = read_package(source)
    # Content-addressed, immutable imports. Keep the approved mix byte-for-byte.
    fingerprint = hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    if action_library:
        fingerprint = hashlib.sha256((fingerprint + ':woody-speech-v1:' + str(Path(action_library).resolve()) +
            (Path(action_library) / 'current.json').read_text()).encode()).hexdigest()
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
        if action_library:
            build_actions(data, stage, action_library)
        (stage / 'performance.json').write_text(json.dumps(data, ensure_ascii=False, indent=2))
        shutil.copyfile(Path(__file__).with_name('audiobook_preview.html'), stage / 'index.html')
        # JSON in a separate script assignment supports file:// previews without fetch/CORS.
        (stage / 'timeline.js').write_text('window.performanceData=' + json.dumps(data, ensure_ascii=False).replace('<', '\\u003c') + ';')
        stage.rename(target)
    return target


def build_actions(data, directory, library=None):
    """Generate Woody speech-aligned motion for single-role audiobook cues."""
    from .woody_speech_motion import generate_woody_speech_action
    if data['status'] != 'ready':
        raise ValueError('Resolve pending/clipped cues before building actions')
    actions, skipped = [], []
    folder = directory / 'actions'
    folder.mkdir()
    chapter_audio = directory / 'chapter.mp3'
    if not chapter_audio.is_file():
        candidate = directory / data['audio']['file']
        chapter_audio = candidate if candidate.is_file() else None
    for cue in data['cues']:
        length = cue['durationMs']
        count = math.ceil(length / 30000)
        for index in range(count):
            start = cue['startMs'] + length * index // count
            end = cue['startMs'] + length * (index + 1) // count
            quantized_start = math.ceil(start / 50) * 50
            budget_ms = end - quantized_start
            if budget_ms < 500:
                skipped.append({'cueId': cue['cueId'], 'reason': 'shorter_than_motion_budget'})
                continue
            try:
                binary, diagnostics = generate_woody_speech_action(
                    chapter_audio,
                    budget_ms,
                    start_ms=start,
                    emotion='neutral',
                    text=cue.get('text', ''),
                    audio_code=0xFCFC,
                    seed_material=data['audio']['sha256'] + cue['cueId'] + str(index),
                )
            except ValueError as error:
                skipped.append({'cueId': cue['cueId'], 'reason': str(error)})
                continue
            # A chapter has one continuous audio player. Every motion frame must
            # suppress embedded audio triggers, including the authored endpoint.
            binary = bytearray(binary)
            for offset in range(0, len(binary), 59):
                binary[offset+57:offset+59] = b'\xfc\xfc'
            name = f'actions/{len(actions)+1:04d}.bin'
            (directory / name).write_bytes(binary)
            actions.append({'cueId': cue['cueId'], 'roleId': 'woody', 'dollId': 'MINI-WOODY',
                'startMs': start, 'endMs': start + diagnostics['duration_ms'], 'file': name,
                'sha256': hashlib.sha256(binary).hexdigest(), 'diagnostics': diagnostics})
    data['motion'] = {'mode': 'woody_speech_v1', 'clock': data['clock'],
        'outsideCueBehavior': 'idle', 'actions': actions, 'skipped': skipped,
        'status': 'partial' if skipped else 'ready', 'published': False}
