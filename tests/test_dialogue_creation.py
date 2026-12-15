"""Uploaded-original preservation, review edits, private audition and fixed-clock motion."""
import hashlib
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from studio.app_content import AppContent
from studio.core import ROOT, Studio, Problem
from studio.dialogue_creation import normalize_segments, preset_motion, full_timeline, validate_timeline, motion_options, look_pose, look_channel_limits, LOOK_AXES, look_diagnostics
from studio.content_tracks import frames, milliseconds
from tests.test_app_content import Accounts


class DialogueTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.app = AppContent(Studio(self.tmp.name, provider=lambda *a: ({}, {})), Accounts())
        self.body = {'device': {'sn': 'TESTSN1', 'doll_id': 'MINI-BUZZ'}, 'title': '原声对白'}
        self.raw = (ROOT.parent/'aliyun_realtime_mock/assets/peer-greetings/v50003/wb_greeting_01/01_woody.mp3').read_bytes()

    def create(self):
        with patch('studio.dialogue_creation.threading.Thread'):
            return self.app.create_dialogue('owner', {}, self.body, self.raw, 'dialogue-test-key')['content_id']

    def draft(self):
        id = self.create()
        sentences = [{'begin_time': 100, 'end_time': 1500, 'text': '你好，伙伴', 'speaker_id': 0},
                     {'begin_time': 1700, 'end_time': 2400, 'text': '你好', 'speaker_id': 1}]
        with patch('studio.dialogue_creation.recognize', return_value=sentences): self.app.analyze_dialogue(id)
        self.assertEqual(self.app.row(id)['status'], 'draft', self.app.row(id))
        return id

    def test_original_timeline_edit_and_static_holds(self):
        id = self.draft(); detail = self.app.detail(id, 'owner')
        self.assertEqual(self.create(), id)
        self.assertEqual([s['start_ms'] for s in detail['segments'] if s['kind']=='speech'], [100, 1700])
        self.assertEqual(detail['segments'][0]['start_ms'],0)
        self.assertEqual(detail['segments'][-1]['end_ms'],detail['duration_ms'])
        with self.assertRaises(Problem): self.app.detail(id, 'other')
        for segment in detail['segments']: segment['motion_mode'] = 'static'; segment['selected'] = True
        data = {k: detail[k] for k in ('revision', 'title', 'segments')}
        saved = self.app.edit_dialogue('owner', {}, id, data)
        with self.assertRaises(Problem): self.app.edit_dialogue('owner', {}, id, data)
        self.app.generate_dialogue(id); self.assertEqual(self.app.row(id)['status'], 'ready')
        folder, meta = self.app.dialogue_material(self.app.row(id))
        self.assertEqual((folder/'audio.mp3').read_bytes(), (self.app.dialogue_folder(id)/'audio.mp3').read_bytes())
        motion = frames((folder/'motion.sh').read_bytes())
        self.assertEqual(len({bytes(f[7:55]) for f in motion}), 1)
        self.assertEqual(milliseconds(motion), meta['duration_ms'])
        self.assertLess(meta['duration_ms'] - detail['duration_ms'], 50)
        self.assertEqual(len(self.app.listing('owner', creation_kind='dialogue_audio')['contents']), 1)
        pb = self.app.creation_playback('owner', {}, id, {'device': self.body['device']})
        token = pb['participants'][0]['audio_url'].split('/')[-2]
        path, _ = self.app.creation_asset(token, 'audio.mp3'); self.assertEqual(path.read_bytes(), (folder/'audio.mp3').read_bytes())
        # Updating a draft leaves the old export immutable and available.
        edited = self.app.edit_dialogue('owner', {}, id, {k: saved[k] for k in ('revision', 'title', 'segments')})
        self.assertEqual(edited['status'], 'ready'); self.assertNotEqual(edited['revision'], edited['export_revision'])
        self.assertEqual(self.app.creation_asset(token, 'audio.mp3')[0].read_bytes(), path.read_bytes())

    def test_speech_and_presets_obey_total_clock_and_return_to_static(self):
        id = self.draft()
        detail=self.app.detail(id,'owner')
        next(s for s in detail['segments'] if s['kind']=='speech')['selected']=True
        self.app.edit_dialogue('owner',{},id,{k:detail[k] for k in ('revision','title','segments')})
        self.app.generate_dialogue(id)
        self.assertEqual(self.app.row(id)['status'], 'ready', self.app.row(id))
        folder, meta = self.app.dialogue_material(self.app.row(id))
        motion = frames((folder/'motion.sh').read_bytes())
        self.assertGreater(len({bytes(f[7:55]) for f in motion}), 1)
        self.assertEqual(milliseconds(motion), meta['duration_ms'])
        for role in ('woody','buzz','jessie','rex','alien','lotso'):
            from studio.speech_gesture import get_doll_rig
            rig = get_doll_rig(role)
            for mode in ('nod','wave','emphasis'):
                rows = frames(preset_motion(role, mode, 2000))
                self.assertEqual(milliseconds(rows), 2000)
                self.assertEqual(bytes(rows[-1][7:55]), bytes(rig.stand))
                prev = rig.stand
                for frame in rows:
                    for j in range(4): self.assertLessEqual(abs(frame[7+j]-prev[j])/(frame[55]*.05), rig.max_vels[j]+1e-6)
                    prev = frame[7:55]

    def test_selection_required_and_unselected_intervals_stay_fixed(self):
        id=self.draft(); detail=self.app.detail(id,'owner')
        self.assertTrue(all(not s['selected'] for s in detail['segments']))
        with self.assertRaises(Problem): self.app.confirm_dialogue('owner',{},id,{'revision':detail['revision']},'empty-select-key')
        next(s for s in detail['segments'] if s['kind']=='speech')['selected']=True
        saved=self.app.edit_dialogue('owner',{},id,{k:detail[k] for k in ('revision','title','segments')})
        self.app.generate_dialogue(id)
        folder,meta=self.app.dialogue_material(self.app.row(id))
        rows=frames((folder/'motion.sh').read_bytes());cursor=0
        from studio.speech_gesture import get_doll_rig
        rest=bytes(get_doll_rig('buzz').stand)
        for frame in rows:
            stop=cursor+milliseconds([frame])
            if cursor>=1500: self.assertEqual(bytes(frame[7:55]),rest)
            cursor=stop
        self.assertEqual((folder/'audio.mp3').read_bytes(),(self.app.dialogue_folder(id)/'audio.mp3').read_bytes())
        self.assertEqual(len(saved['segments']),5)
        # An unchecked overlapping speaker doesn't prevent the selected role from acting.
        a={**next(s for s in saved['segments'] if s['kind']=='speech'),'selected':True}
        b={**next(s for s in saved['segments'] if s['start_ms']==1700),'start_ms':1000,'selected':False}
        self.assertEqual(len(normalize_segments([a,b],saved['duration_ms'])),2)
        with self.assertRaises(Problem): normalize_segments([a,{**b,'selected':True}],saved['duration_ms'])

    def test_full_coverage_split_save_and_gap_motion(self):
        id=self.draft(); detail=self.app.detail(id,'owner'); rows=detail['segments']
        self.assertEqual([s['kind'] for s in rows],['gap','speech','gap','speech','gap'])
        self.assertEqual(sum(s['end_ms']-s['start_ms'] for s in rows),detail['duration_ms'])
        source=rows[1]; cut=800
        a={**source,'segment_id':'seg_split_a','end_ms':cut,'text':'你好','selected':True}
        b={**source,'segment_id':'seg_split_b','start_ms':cut,'text':'伙伴','selected':False}
        edited=[rows[0],a,b,*rows[2:]]
        edited[-1]={**edited[-1],'selected':True,'motion_mode':'look_left'}
        saved=self.app.edit_dialogue('owner',{},id,{'revision':detail['revision'],'title':detail['title'],'segments':edited})
        self.assertEqual(len(saved['segments']),6)
        with self.assertRaises(Problem):validate_timeline(edited[1:],detail['duration_ms'])
        with self.assertRaises(Problem):validate_timeline([{**edited[0],'end_ms':99},*edited[1:]],detail['duration_ms'])
        self.app.generate_dialogue(id);self.assertEqual(self.app.row(id)['status'],'ready',self.app.row(id))
        folder,meta=self.app.dialogue_material(self.app.row(id));self.assertEqual((folder/'audio.mp3').read_bytes(),(self.app.dialogue_folder(id)/'audio.mp3').read_bytes())
        self.assertGreaterEqual(meta['look_motion'][0]['actual_amplitude'],.85)
        self.assertEqual(milliseconds(frames((folder/'motion.sh').read_bytes())),meta['duration_ms'])

    def test_overlap_block_and_legacy_detail_retain_full_audio(self):
        source=[{'segment_id':'seg_a','start_ms':100,'end_ms':1000,'text':'甲乙','speaker_id':'speaker_0','motion_mode':'auto_speech','selected':False},
                {'segment_id':'seg_b','start_ms':700,'end_ms':1500,'text':'丙丁','speaker_id':'speaker_1','motion_mode':'auto_speech','selected':False}]
        rows=full_timeline(source,2000)
        self.assertEqual([(s['start_ms'],s['end_ms']) for s in rows],[(0,100),(100,1500),(1500,2000)])
        self.assertEqual(rows[1]['kind'],'mixed');self.assertIn('甲乙',rows[1]['text']);self.assertIn('丙丁',rows[1]['text'])
        id=self.draft(); row=self.app.row(id);body=row['body'];body.pop('timeline_version');body['segments']=source;body['duration_ms']=2000
        self.app.dialogue_body(id,body);detail=self.app.detail(id,'owner')
        self.assertEqual(detail['timeline_version'],2);self.assertEqual(len(detail['segments']),3)
        self.assertNotIn('timeline_version',self.app.row(id)['body'])  # Read migration doesn't mutate a saved export.

    def test_look_directions_hold_target_and_respect_hardware(self):
        from studio.speech_gesture import get_doll_rig
        for role in ('woody','buzz','jessie','rex','alien'):
            rig=get_doll_rig(role)
            left,right=look_pose(role,'look_left'),look_pose(role,'look_right')
            self.assertNotEqual(left,right)
            for mode in ('look_left','look_right'):
                rows=frames(preset_motion(role,mode,12000));self.assertEqual(milliseconds(rows),12000)
                self.assertEqual(bytes(rows[-1][7:55]),bytes(rig.stand))
                previous=rig.stand
                for frame in rows:
                    for j in range(4):
                        limits=look_channel_limits(role)[j] if j==LOOK_AXES[role] or (role=='alien' and j==1) else rig.limits[j]
                        self.assertTrue(limits[0]<=frame[7+j]<=limits[1])
                        self.assertLessEqual(abs(frame[7+j]-previous[j])/(frame[55]*.05),rig.max_vels[j]+1e-6)
                    previous=frame[7:55]
                diag=look_diagnostics(role,mode)
                if not diag['rest_is_direction_endpoint']:
                    self.assertGreaterEqual(diag['actual_amplitude'],.85)
                    self.assertEqual(rows[0][7+LOOK_AXES[role]],diag['target'])
                if mode=='look_left':self.assertNotEqual(bytes(rows[1][7:55]),bytes(rig.stand))
        self.assertFalse(any(o['id'].startswith('look_') for o in motion_options('lotso')))
        with self.assertRaises(Problem):preset_motion('lotso','look_left',2000)
        with self.assertRaises(Problem):preset_motion('rex','look_left',500)
        left,right=look_pose('alien','look_left'),look_pose('alien','look_right')
        self.assertLess(left[0],right[0]);self.assertLess(left[1],right[1])

    def test_vendor_async_header_only_on_submit_and_diarized_timestamps(self):
        from studio.dialogue_creation import recognize
        from unittest.mock import MagicMock
        responses = [
            {'output': {'task_id': 'test-task', 'task_status': 'PENDING'}},
            {'output': {'task_status': 'SUCCEEDED', 'results': [{'subtask_status': 'SUCCEEDED', 'transcription_url': 'https://dashscope-result-bj.oss-cn-beijing.aliyuncs.com/result.json'}]}},
            {'transcripts': [{'sentences': [{'begin_time': 100, 'end_time': 1000, 'text': '你好', 'speaker_id': 0}]}]}
        ]
        opener = MagicMock()
        def opened(request, **kwargs):
            if not isinstance(request, str):
                if request.data is not None:
                    self.assertEqual(request.get_header('X-dashscope-async'), 'enable')
                    self.assertTrue(json.loads(request.data)['parameters']['diarization_enabled'])
                else:
                    self.assertIsNone(request.get_header('X-dashscope-async'))
            response = MagicMock(); response.__enter__.return_value.read.return_value = json.dumps(responses.pop(0)).encode()
            return response
        opener.open.side_effect = opened
        with patch('studio.dialogue_creation.provider_config', return_value={'api_key':'fixture-key', 'workspace_id':'fixture-workspace'}), patch('studio.dialogue_creation.urllib.request.build_opener', return_value=opener):
            rows = recognize('https://example.com/fixture.mp3')
        self.assertEqual(rows[0]['begin_time'], 100)
        self.assertEqual(rows[0]['speaker_id'], 0)
        self.assertEqual(opener.open.call_count, 3)

    def test_invalid_boundaries_modes_no_speech_and_failed_analysis(self):
        id = self.draft(); row = next(s for s in self.app.detail(id, 'owner')['segments'] if s['kind']=='speech'); row['selected'] = True
        for change in ({'start_ms': -1}, {'end_ms': 999999}, {'motion_mode': 'bad'}, {'start_ms': True}, {'end_ms': 120}):
            with self.assertRaises(Problem): normalize_segments([{**row, **change}], 5000)
        with self.assertRaises(Problem): normalize_segments([row, row], 5000)
        with patch('studio.dialogue_creation.recognize', return_value=[]): self.app.analyze_dialogue(id)
        self.assertEqual(self.app.row(id)['status'], 'draft')
        segments=self.app.detail(id,'owner')['segments'];self.assertEqual(len(segments),1)
        self.assertEqual(segments[0]['kind'],'gap');self.assertEqual(segments[0]['start_ms'],0)

    def test_http_upload_auth_audition_ranges_and_grant_expiry(self):
        from server import Server
        server = Server(('127.0.0.1',0), self.app.studio, 'long-test-access-code'); server.app_content = self.app
        thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
        self.addCleanup(lambda: (server.shutdown(), server.server_close(), thread.join()))
        base = 'http://127.0.0.1:' + str(server.server_port)
        query = urlencode({'device_sn': 'TESTSN1','doll_id':'MINI-BUZZ','title':'原声'})
        def call(path, data=None, headers=None): return urlopen(Request(base+path, data=data, headers=headers or {}), timeout=30)
        with self.assertRaises(HTTPError) as e: call('/api/v1/user-creations/dialogue?'+query, self.raw)
        self.assertEqual(e.exception.code, 401)
        with patch.object(self.app, 'analyze_dialogue'):
            with call('/api/v1/user-creations/dialogue?'+query, self.raw, {'apptoken':'owner','Idempotency-Key':'http-dialogue-key'}) as r:
                self.assertEqual(r.status,202); id=json.load(r)['content_id']
        path=f'/api/v1/user-creations/{id}/dialogue/audio'
        with self.assertRaises(HTTPError): call(path, headers={'apptoken':'other'})
        with call(path, headers={'apptoken':'owner','Range':'bytes=0-31'}) as r:
            self.assertEqual(r.status,206); self.assertEqual(len(r.read()),32)
        grant=urlsplit(self.app.dialogue_audio_grant(id)).path.removeprefix('/toy-studio')
        with call(grant) as r: self.assertGreater(len(r.read()),32)
        with self.app.private.connect() as c: c.execute('UPDATE dialogue_audio_grants SET expires=0')
        with self.assertRaises(HTTPError) as e: call(grant)
        self.assertEqual(e.exception.code,410)

if __name__ == '__main__': unittest.main()
