import copy
import hashlib
import json
import subprocess
import tempfile
import unittest
import zipfile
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
        self.data = {'schemaVersion':'audiobook-performance-1.0','kind':'single_role_audiobook',
            'roleId':'woody','dollId':'MINI-WOODY','clock':'chapter_audio_position_ms',
            'outsideCueBehavior':'idle','status':'ready','chapter':{'title':'测试','durationMs':3000},
            'audio':{'file':'chapter/chapter.mp3','format':'mp3','bytes':len(self.audio),
                'sha256':hashlib.sha256(self.audio).hexdigest()},'pending':[],'omitted':[],
            'cues':[{'cueId':'u/l','unitId':'u','lineId':'l','roleId':'woody','dollId':'MINI-WOODY',
                'character':'胡迪','text':'来吧，伙计！','startMs':500,'endMs':2500,'durationMs':2000,
                'needsReview':False,'timingSource':'original_decoded_audio'}]}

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


if __name__ == '__main__': unittest.main()
