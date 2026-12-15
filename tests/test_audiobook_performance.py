import copy
import hashlib
import json
import subprocess
import tempfile
import unittest
import zipfile
from unittest.mock import patch
from pathlib import Path
from studio.audiobook_performance import import_package, read_package, validate, build_actions


class AudiobookPerformanceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        mp3 = self.root / 'source.mp3'
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i',
            'sine=duration=3:sample_rate=48000', '-c:a', 'libmp3lame', str(mp3)], check=True)
        self.audio = mp3.read_bytes()
        cue = {'cueId':'u/l','unitId':'u','lineId':'l','roleId':'woody','dollId':'MINI-WOODY',
            'character':'胡迪','text':'来吧，伙计！','startMs':500,'endMs':2500,'durationMs':2000,
            'needsReview':False,'timingSource':'original_decoded_audio'}
        self.data = {'schemaVersion':'audiobook-performance-1.0','kind':'single_role_audiobook',
            'roleId':'woody','dollId':'MINI-WOODY','clock':'chapter_audio_position_ms',
            'outsideCueBehavior':'idle','status':'ready','chapter':{'title':'测试','durationMs':3000},
            'audio':{'file':'chapter/chapter.mp3','format':'mp3','bytes':len(self.audio),
                'sha256':hashlib.sha256(self.audio).hexdigest()},'pending':[],'omitted':[],
            'cues':[cue],
            'dialogueTimeline':{
                'schemaVersion':'audiobook-dialogue-timeline-1.0','kind':'chapter_dialogue_timeline',
                'clock':'chapter_audio_position_ms','chapter':{'title':'测试','durationMs':3000},
                'audio':{'file':'chapter/chapter.mp3','format':'mp3','bytes':len(self.audio),
                    'sha256':hashlib.sha256(self.audio).hexdigest()},'status':'ready','pending':[],
                'cues':[dict(cue,roleType='character')],'omitted':[],
            }}

    def package(self, data=None):
        file = self.root / 'chapter.zip'
        with zipfile.ZipFile(file, 'w') as z:
            z.writestr('performance.json', json.dumps(data or self.data))
            z.writestr('chapter/chapter.mp3', self.audio)
        return file

    def test_import_preserves_mix_and_is_idempotent(self):
        file = self.package()
        target = import_package(file, self.root/'imports')
        self.assertEqual((target/'chapter.mp3').read_bytes(), self.audio)
        self.assertEqual(import_package(file, self.root/'imports'), target)
        self.assertTrue((target/'index.html').exists())
        self.assertEqual(json.loads((target/'performance.json').read_text())['audio']['file'], 'chapter.mp3')

    def test_all_roles_timestamps_preserved_and_validated(self):
        cue = self.data['cues'][0]
        self.data['dialogueTimeline'] = {
            'schemaVersion': 'audiobook-dialogue-timeline-1.0', 'kind': 'chapter_dialogue_timeline',
            'clock': 'chapter_audio_position_ms', 'chapter': copy.deepcopy(self.data['chapter']),
            'audio': copy.deepcopy(self.data['audio']), 'status': 'ready', 'pending': [],
            'cues': [dict(cue, character='旁白', roleType='narrator')], 'omitted': []}
        target = import_package(self.package(), self.root/'imports')
        saved = json.loads((target/'performance.json').read_text())
        self.assertEqual(saved['dialogueTimeline']['audio']['file'], 'chapter.mp3')
        self.assertEqual(saved['dialogueTimeline']['cues'][0]['text'], cue['text'])
        self.assertEqual(saved['dialogueTimeline']['cues'][0]['startMs'], 500)
        self.data['dialogueTimeline']['cues'][0]['endMs'] = 4000
        with self.assertRaisesRegex(ValueError, 'dialogue timestamp'):
            read_package(self.package())

    def test_integrity_role_bounds_and_review(self):
        for change in ('hash', 'role', 'bounds', 'overlap', 'review'):
            data = copy.deepcopy(self.data)
            if change == 'hash': data['audio']['sha256'] = '0'*64
            if change == 'role': data['cues'][0]['roleId'] = 'buzz'
            if change == 'bounds': data['cues'][0]['endMs'] = 4000
            if change == 'overlap': data['cues'].append({**data['cues'][0], 'cueId':'other'})
            if change == 'review': data['pending'] = [{'roleId':'woody','dollId':'MINI-WOODY'}]
            with self.subTest(change=change), self.assertRaises(ValueError):
                validate(data, self.audio)

    def test_traversal_rejected_without_extracting(self):
        self.data['audio']['file'] = '../source.mp3'
        with self.assertRaises(ValueError): read_package(self.package())

    def test_legacy_package_without_dialogue_timeline_is_rejected(self):
        legacy = copy.deepcopy(self.data)
        legacy.pop('dialogueTimeline')
        with self.assertRaisesRegex(ValueError, 'dialogueTimeline'):
            read_package(self.package(legacy))

    def test_motion_quantizes_inside_cue_and_reports_algorithm_failure(self):
        (self.root/'chapter.mp3').write_bytes(self.audio)
        self.data['cues'][0].update(startMs=513,endMs=2513,durationMs=2000)
        self.data['dialogueTimeline']['cues'][0].update(startMs=513,endMs=2513,durationMs=2000)
        build_actions(self.data,self.root)
        for action in self.data['motion']['actions']:
            self.assertGreaterEqual(action['startMs'],513)
            self.assertEqual(action['startMs']%50,0)
            self.assertLessEqual(action['endMs'],2513)
            self.assertEqual(action['diagnostics']['algorithm'],'co_speech_gesture_v4')
        with tempfile.TemporaryDirectory() as tmp,patch('studio.woody_speech_motion.generate_speech_action',side_effect=ValueError('engine failed')):
            with self.assertRaisesRegex(ValueError,'engine failed'):
                build_actions(self.data,Path(tmp))

    def test_motion_requires_review_and_does_not_publish(self):
        data = copy.deepcopy(self.data)
        data['status'] = 'needs_review'
        library = Path(__file__).resolve().parents[2]/'aliyun_realtime_mock/assets/action-library'
        with self.assertRaises(ValueError): build_actions(data, self.root, library)
        build_actions(self.data, self.root, library)
        motion = self.data['motion']
        self.assertFalse(motion['published'])
        self.assertEqual(len(motion['actions']), 1)
        action = motion['actions'][0]
        self.assertEqual(action['dollId'], 'MINI-WOODY')
        self.assertGreaterEqual(action['startMs'], 500)
        self.assertLessEqual(action['endMs'], 2500)
        raw=(self.root/action['file']).read_bytes()
        self.assertEqual(action['sha256'], hashlib.sha256(raw).hexdigest())
        self.assertTrue(all(raw[i+57:i+59]==b'\xfc\xfc' for i in range(0,len(raw),59)), '动作不能触发或切换整章音频')

    def test_music_dance_cue_validated_and_builds_dance_motion(self):
        dance_cue = {
            'cueId': 'music_01/music', 'unitId': 'music_01', 'lineId': 'music',
            'roleId': 'woody', 'dollId': 'MINI-WOODY', 'character': '胡迪',
            'text': 'dance.mp3', 'sourceType': 'music_overlay',
            'startMs': 0, 'endMs': 1500, 'durationMs': 1500,
            'needsReview': False, 'clipped': False,
            'timingSource': 'music_unit_segment', 'intent': 'dancing',
        }
        speech_cue = dict(self.data['cues'][0], startMs=1500, endMs=3000, durationMs=1500)
        self.data['cues'] = [dance_cue, speech_cue]
        self.data['dialogueTimeline'] = {
            'schemaVersion': 'audiobook-dialogue-timeline-1.0', 'kind': 'chapter_dialogue_timeline',
            'clock': 'chapter_audio_position_ms', 'chapter': copy.deepcopy(self.data['chapter']),
            'audio': copy.deepcopy(self.data['audio']), 'status': 'ready', 'pending': [],
            'cues': [
                {**dance_cue, 'roleType': 'character'},
                {**speech_cue, 'roleType': 'character'},
            ],
            'omitted': [],
        }
        target = import_package(self.package(), self.root/'imports')
        saved = json.loads((target/'performance.json').read_text())
        self.assertEqual(saved['cues'][0]['intent'], 'dancing')
        self.assertEqual(saved['dialogueTimeline']['cues'][0]['timingSource'], 'music_unit_segment')
        (self.root/'chapter.mp3').write_bytes(self.audio)
        build_actions(self.data, self.root)
        actions = self.data['motion']['actions']
        self.assertEqual(len(actions), 2)
        self.assertEqual(actions[0]['intent'], 'dancing')
        self.assertEqual(actions[0]['diagnostics']['motion_type'], 'music')
        self.assertEqual(actions[1]['diagnostics']['algorithm'], 'co_speech_gesture_v4')
        raw = (self.root/actions[0]['file']).read_bytes()
        self.assertTrue(all(raw[i+57:i+59]==b'\xfc\xfc' for i in range(0,len(raw),59)))
        bad = copy.deepcopy(self.data)
        bad['cues'][0]['intent'] = 'flying'
        with self.assertRaisesRegex(ValueError, 'intent'):
            validate(bad, self.audio)

    def test_multi_role_speech_dance_and_full_listener_motion(self):
        mp3 = self.root / 'long.mp3'
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i',
            'sine=duration=6:sample_rate=48000', '-c:a', 'libmp3lame', str(mp3)], check=True)
        audio = mp3.read_bytes()
        audio_meta = {'file':'chapter/chapter.mp3','format':'mp3','bytes':len(audio),
            'sha256':hashlib.sha256(audio).hexdigest()}
        woody_dance = {'cueId':'m/music','unitId':'m','lineId':'music','roleId':'woody','dollId':'MINI-WOODY',
            'character':'胡迪','roleType':'character','text':'dance.mp3','sourceType':'music_overlay',
            'startMs':0,'endMs':1500,'durationMs':1500,'needsReview':False,'clipped':False,
            'timingSource':'music_unit_segment','intent':'dancing'}
        buzz_line = {'cueId':'u/b','unitId':'u','lineId':'b','character':'巴斯光年','roleType':'character',
            'text':'飞向宇宙，浩瀚无垠！','startMs':4000,'endMs':6000,'durationMs':2000,
            'needsReview':False,'clipped':False,'timingSource':'original_decoded_audio','intent':'speaking'}
        data = {
            'schemaVersion':'audiobook-performance-1.0','kind':'single_role_audiobook',
            'roleId':'woody','dollId':'MINI-WOODY','clock':'chapter_audio_position_ms',
            'outsideCueBehavior':'idle','status':'ready','chapter':{'title':'多角色测试','durationMs':6000},
            'audio':audio_meta,'pending':[],'omitted':[],'cues':[woody_dance],
            'dialogueTimeline':{
                'schemaVersion':'audiobook-dialogue-timeline-1.0','kind':'chapter_dialogue_timeline',
                'clock':'chapter_audio_position_ms','chapter':{'title':'多角色测试','durationMs':6000},
                'audio':copy.deepcopy(audio_meta),'status':'ready','pending':[],
                'cues':[woody_dance, buzz_line],'omitted':[],
            },
        }
        (self.root/'chapter.mp3').write_bytes(audio)
        build_actions(data, self.root, target_roles=['woody', 'buzz', 'jessie'])
        roles = data['motion']['roles']
        self.assertEqual(set(roles.keys()), {'woody', 'buzz', 'jessie'})
        # 胡迪：舞蹈 1 段 + 聆听 1 段（1500..6000）
        self.assertEqual(roles['woody']['counts'], {'speech': 0, 'dance': 1, 'listening': 1})
        self.assertEqual([a['intent'] for a in roles['woody']['actions']], ['dancing', 'listening'])
        # 巴斯光年：聆听 1 段（0..4000） + 对白 1 段（4000..6000）
        self.assertEqual(roles['buzz']['counts'], {'speech': 1, 'dance': 0, 'listening': 1})
        self.assertEqual([a['intent'] for a in roles['buzz']['actions']], ['listening', 'speaking'])
        # 翠丝：无台词无舞蹈，全程聆听（0..6000）
        self.assertEqual(roles['jessie']['counts'], {'speech': 0, 'dance': 0, 'listening': 1})
        self.assertEqual([a['intent'] for a in roles['jessie']['actions']], ['listening'])
        self.assertEqual(roles['jessie']['actions'][0]['diagnostics']['engine'], 'audiobook_listener_v2')


if __name__ == '__main__': unittest.main()
