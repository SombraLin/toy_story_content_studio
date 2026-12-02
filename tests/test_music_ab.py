"""Offline candidate quality gates; no device or server mutation."""
import unittest
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

from scripts.generate_music_ab import compile_motion, trajectory


class MusicABTests(unittest.TestCase):
    def test_full_length_continuity_and_protocol(self):
        t = np.arange(1149) * .05
        phase = (t - .46) / .54
        outputs = []
        for variant in ('A', 'B'):
            pose = trajectory(t, phase, np.ones_like(t), variant)
            raw, track, diag = compile_motion(t, pose)
            outputs.append(raw)
            self.assertEqual(track['duration_ms'], 57400)
            self.assertEqual(track['frames'], 1148)
            self.assertLess(track['bytes'], 512 * 1024)
            self.assertLess(diag['body_unchanged_pose_ratio'], .03)
            # Original generator reset here because it split at 30 seconds.
            middle = np.rint(pose[574]).astype(int)
            self.assertFalse(np.array_equal(middle, [70, 70, 40, 80]))
            self.assertEqual(raw[-52:-48], bytes([70, 70, 40, 80]))
            for i in range(0, len(raw), 59):
                frame = raw[i:i+59]
                self.assertEqual(frame[:7], bytes(7))
                self.assertEqual(frame[55:], bytes([1, 0, 252, 252]))
        self.assertNotEqual(*outputs)

    def test_abrupt_jump_is_rejected(self):
        t = np.arange(201) * .05
        pose = trajectory(t, t / .54, np.ones_like(t), 'A')
        pose[50, 0] = 5
        with self.assertRaisesRegex(ValueError, 'velocity'):
            compile_motion(t, pose)

    def test_wide_candidates_have_visible_range_and_beat_reversals(self):
        t = np.arange(1149) * .05
        phase = (t - .46) / .54
        energy = np.ones_like(t)
        old = trajectory(t, phase, energy, 'A')
        a = trajectory(t, phase, energy, 'A', 'wide-v2')
        b = trajectory(t, phase, energy, 'B', 'wide-v2')
        body = (t > 3) & (t < 54)
        self.assertGreater(np.ptp(a[body, 0]), 1.5 * np.ptp(old[body, 0]))
        self.assertGreater(np.ptp(a[body, 3]), 2 * np.ptp(old[body, 3]))
        for pose in (a, b):
            _, track, checked = compile_motion(t, pose, 'wide-v2')
            self.assertEqual(track['duration_ms'], 57400)
            self.assertEqual(checked['engine'], 'woody_music_ab_wide_v2')
        # First full motif: A alternates hands; B moves both hands together.
        first = (phase >= 5) & (phase <= 14)
        self.assertLess(np.corrcoef(a[first, 0], a[first, 1])[0, 1], -.99)
        self.assertGreater(np.corrcoef(b[first, 0], b[first, 1])[0, 1], .99)
        # Every detected beat is a hand direction reversal, within sample error.
        velocity = np.diff(a[:, 0])
        indices = np.where(velocity[:-1] * velocity[1:] <= 0)[0] + 1
        reversals = t[indices]
        for beat in range(6, 95):
            when = .46 + beat * .54
            self.assertLessEqual(np.min(abs(reversals - when)), .026)

    def test_publication_preflight_integrity_and_independent_contents(self):
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)
            bundle = data / 'bundle'
            bundle.mkdir()
            source = data / 'custom-free/source'
            source.mkdir(parents=True)
            audio = b'existing normalized audio, copied byte for byte'
            (source / 'audio.mp3').write_bytes(audio)
            meta = {'audio': {'bytes': len(audio), 'sha256': hashlib.sha256(audio).hexdigest()}}
            t = np.arange(201) * .05
            report = {'audio_sha256': meta['audio']['sha256'], 'analysis': {}, 'variants': {}}
            for variant in ('A', 'B'):
                raw, track, diag = compile_motion(t, trajectory(t, t / .54, np.ones_like(t), variant))
                (bundle / f'{variant}.sh').write_bytes(raw)
                diag['source_action'] = 'test:' + variant
                report['variants'][variant] = {'action': track, 'diagnostics': diag}
            (bundle / 'report.json').write_text(json.dumps(report))
            job = data / 'publication-jobs/original/app-free'
            job.mkdir(parents=True)
            (job / 'manifest.json').write_text(json.dumps({'lines': [{'index': 1, 'speaker_id': 'woody'}]}))
            with sqlite3.connect(data / 'studio.sqlite3') as c:
                c.execute('CREATE TABLE custom_free_contents(content_id TEXT PRIMARY KEY,work_id TEXT,doll_id TEXT,title TEXT,duration_ms INTEGER,enabled INTEGER,folder TEXT,meta TEXT,created REAL,published_at REAL)')
                c.execute('CREATE TABLE custom_works(id TEXT PRIMARY KEY,revision INTEGER,data TEXT,status TEXT,model TEXT,rate REAL,job_id TEXT,error TEXT,created REAL)')
                c.execute('CREATE TABLE publications(id TEXT PRIMARY KEY,source TEXT,partner TEXT,fingerprint TEXT,status TEXT,result TEXT,error TEXT,created REAL)')
                c.execute('INSERT INTO custom_free_contents VALUES(?,?,?,?,?,?,?,?,?,?)', ('source', 'original', 'MINI-WOODY', 'Song', 10000, 1, str(source), json.dumps(meta), 0, 0))
                c.execute('INSERT INTO custom_works VALUES(?,?,?,?,?,?,?,?,?)', ('original', 1, json.dumps({'title': 'Song', 'main_role': 'woody'}), 'published', 'upload', 1., 'original', None, 0))
            cmd = [sys.executable, str(root / 'scripts/publish_music_ab.py'), '--data-dir', str(data), '--bundle', str(bundle), '--source-content-id', 'source']
            env = dict(os.environ, PYTHONPATH=str(root))
            preflight = subprocess.run(cmd, env=env, capture_output=True, text=True, check=True)
            self.assertEqual(json.loads(preflight.stdout)['preflight'], 'passed')
            self.assertFalse((bundle / 'backups').exists())
            # A corrupted B must prevent A from being published, too.
            good_b = (bundle / 'B.sh').read_bytes()
            (bundle / 'B.sh').write_bytes(good_b[:-1])
            rejected = subprocess.run(cmd + ['--publish'], env=env, capture_output=True)
            self.assertNotEqual(rejected.returncode, 0)
            self.assertFalse((bundle / 'backups').exists())
            (bundle / 'B.sh').write_bytes(good_b)
            published = subprocess.run(cmd + ['--publish'], env=env, capture_output=True, text=True, check=True)
            self.assertEqual(len(json.loads(published.stdout)['published']), 2)
            subprocess.run(cmd + ['--publish'], env=env, capture_output=True, check=True)
            with sqlite3.connect(data / 'studio.sqlite3') as c:
                rows = c.execute('SELECT content_id,enabled,folder FROM custom_free_contents').fetchall()
                self.assertEqual(len(rows), 3)
                self.assertTrue(all(r[1] == 1 for r in rows))
                for cid, _, folder in rows:
                    self.assertEqual((Path(folder) / 'audio.mp3').read_bytes(), audio)


if __name__ == '__main__':
    unittest.main()
