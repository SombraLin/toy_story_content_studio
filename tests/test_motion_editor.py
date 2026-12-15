"""Shared JS timing model invariants and the real audited project HTTP API."""
import json,subprocess,tempfile,threading,unittest,shutil
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from unittest.mock import patch
from server import Server
from studio.core import Studio,ROOT
from studio.debug_editor import profile
from studio.ws_bridge import DebugMediaStore


def compile_project(cfg,duration=2040):
 # Frozen real compiler output: HTTP tests have no Node runtime dependency.
 data=json.loads((Path(__file__).parent/'fixtures/motion_editor_stand.json').read_text())
 assert duration==2040
 assert data['project']['profile']==cfg
 return data


class MotionModelTests(unittest.TestCase):
 @unittest.skipUnless(shutil.which('node'),'Node is required only for the shared JS model test')
 def test_smart_mark_fits_new_preparation_and_rejects_only_unsafe_suggestion(self):
  script=r'''
const assert=require('node:assert/strict'),M=require('./web/motion-editor.js');
const fixture=require('./tests/fixtures/motion_editor_smart_mark.json');
const p=M.create(fixture.frames,fixture.duration_ms,fixture.profile),base=M.compile(p);
const old=M.copy(p);old.anchors=[M.anchor(old,fixture.marker_tick,'beat')];
assert.throws(()=>M.compile(old),/过渡过急/); // Old smart-mark workflow rejected the whole operation.
const saved=JSON.stringify(p),fit=M.suggestAnchor(p,fixture.marker_tick,'beat',base);
assert(!fit.error);assert.equal(JSON.stringify(p),saved);assert.equal(fit.compiled.duration_ms,12000);
assert.deepEqual(fit.project.anchors[0].joints,base.poses[fixture.marker_tick]);
const existing=JSON.stringify(fit.project.anchors),next=M.suggestAnchor(fit.project,130,'boundary',fit.compiled);
assert(!next.error);assert.equal(JSON.stringify(next.project.anchors.slice(0,1)),existing);
const standing=M.create([{speed:199,delay:0,joints:fixture.profile.stand}],10000,fixture.profile);
standing.source[12]=[5,5,40,80];
const extended=M.suggestAnchor(standing,12,'beat');assert(!extended.error);assert(extended.extended);
assert(extended.project.anchors[0].entry>6);assert.equal(extended.project.anchors[0].arrival,12);
const impossible=M.copy(standing);impossible.source[1]=[5,5,40,80];const snapshot=JSON.stringify(impossible);
assert(M.suggestAnchor(impossible,1,'beat').error);assert.equal(JSON.stringify(impossible),snapshot);
'''
  subprocess.run(['node','-e',script],cwd=ROOT,check=True,capture_output=True)

 @unittest.skipUnless(shutil.which('node'),'Node is required only for the shared JS model test')
 def test_imported_joint_reversal_is_repaired_without_changing_clock(self):
  script=r'''
const assert=require('node:assert/strict'),M=require('./web/motion-editor.js');
const profile={doll_id:'MINI-WOODY',stand:[50,50,40,80],limits:[[5,70],[5,70],[5,68],[25,138]],velocities:[275,275,325,580]};
const frames=[{speed:199,delay:0,joints:profile.stand},{speed:190,delay:0,joints:profile.stand},
 {speed:2,delay:0,joints:[50,10,40,80]},{speed:2,delay:0,joints:[50,70,40,80]},
 {speed:199,delay:0,joints:profile.stand},{speed:199,delay:0,joints:profile.stand}];
// Previously rejected at 19.55 s, joint 2, leaving the ordinary track empty.
const p=M.create(frames,40000,profile),source=JSON.stringify(p.source),c=M.compile(p);
assert(c.smoothed_samples>0&&c.smoothed_samples<40);assert(c.maxAcceleration<=1500.01);
assert(c.maxVelocity<=275);assert.equal(c.duration_ms,40000);
assert.equal(c.frames.reduce((n,f)=>n+f.speed*50,0),40000);assert.equal(JSON.stringify(p.source),source);
const locked=M.copy(p);locked.anchors=[M.anchor(locked,100),M.anchor(locked,650)];
const keys=JSON.stringify(locked.anchors),d=M.compile(locked);
assert.equal(JSON.stringify(locked.anchors),keys);
for(const a of locked.anchors)assert.deepEqual(d.poses[a.arrival],a.joints);
// Physically impossible locked movement is still rejected, never silently relaxed.
const impossible=M.create([{speed:20,delay:0,joints:profile.stand}],1000,profile);
impossible.anchors=[M.anchor(impossible,1,'manual',[5,5,40,80])];
assert.throws(()=>M.compile(impossible),/速度|过渡/);
'''
  subprocess.run(['node','-e',script],cwd=ROOT,check=True,capture_output=True)

 @unittest.skipUnless(shutil.which('node'),'Node is required only for the shared JS model test')
 def test_locked_anchors_locality_frame_encoding_hold_and_conflicts(self):
  script=r'''
const assert=require('node:assert/strict'),M=require('./web/motion-editor.js');
const profile={doll_id:'MINI-WOODY',stand:[70,70,40,80],limits:[[5,70],[5,70],[5,68],[25,138]],velocities:[275,275,325,580]};
const frames=[{speed:100,delay:0,loop:0,joints:[40,50,35,65]},{speed:100,delay:0,loop:0,joints:[70,70,40,80]}];
const original=M.create(frames,9993,profile);original.anchors=[M.anchor(original,60,'beat'),M.anchor(original,130,'boundary'),M.anchor(original,180,'manual')];
const source=JSON.stringify(original.source),before=M.compile(original),edited=M.copy(original);
edited.anchors[0].arrival+=8;edited.anchors[0].entry+=2;edited.anchors[0].hold=4;
const result=M.compile(edited);
assert.equal(result.duration_ms,10000);assert.equal(result.frames.reduce((n,f)=>n+f.duration_ms,0),10000);
assert.deepEqual(edited.anchors.slice(1),original.anchors.slice(1));assert.equal(JSON.stringify(edited.source),source);
for(const a of edited.anchors){assert.deepEqual(result.poses[a.arrival],a.joints);for(let t=a.arrival;t<=a.arrival+a.hold;t++)assert.deepEqual(result.poses[t],a.joints);}
assert.deepEqual(result.poses.slice(130),before.poses.slice(130));
for(const a of edited.anchors)assert(result.frames.some(f=>f.end_tick===a.arrival&&JSON.stringify(f.joints)===JSON.stringify(a.joints)));
const invalid=M.copy(edited);invalid.anchors[0].arrival=131;assert.throws(()=>M.compile(invalid),/重叠/);assert.deepEqual(edited.anchors.slice(1),original.anchors.slice(1));
const outside=M.copy(edited);outside.anchors.at(-1).hold=100;assert.throws(()=>M.compile(outside),/结尾/);
const range=M.copy(edited);range.anchors[0].joints[0]=255;assert.throws(()=>M.compile(range),/范围/);
const terminal=M.copy(original);terminal.anchors=[M.anchor(terminal,200,'manual',[60,60,40,80])];assert.deepEqual(M.compile(terminal).poses[200],[60,60,40,80]);
const fast=M.create([{speed:20,delay:0,loop:0,joints:[70,70,40,80]}],1000,profile);fast.anchors=[M.anchor(fast,1,'manual',[5,5,40,80])];assert.throws(()=>M.compile(fast),/速度|过渡/);
const silence=M.create([{speed:199,delay:0,loop:0,joints:profile.stand}],300000,profile);silence.anchors=[M.anchor(silence,100,'manual')];silence.anchors[0].hold=5000;assert(M.compile(silence).frames.length<100);
console.log('timing, exact arrivals, immutable locks, local transitions, hold, quantization, velocity, terminal key, long holds passed');
'''
  subprocess.run(['node','-e',script],cwd=ROOT,check=True,capture_output=True)


class MotionProjectHTTPTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.studio=Studio(self.tmp.name);self.server=Server(('127.0.0.1',0),self.studio,'test-access-code-123456')
  user=self.server.staff.create({'username':'editor','name':'编辑员工','password':'test-password-123456'},bootstrap=True);self.actor=user['id'];self.cookie=self.server.staff.session(user['id'])
  self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start();self.base='http://127.0.0.1:'+str(self.server.server_port)
  wav=Path(self.tmp.name)/'source.wav';subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','sine=frequency=440:duration=2.04','-y',str(wav)],check=True)
  token,_=self.server.debug_media.register(audio_path=wav);self.audio_url=f'debug-media/{token}/audio.mp3'
  self.payload={**compile_project(profile('MINI-WOODY'),2040),'audio_url':self.audio_url,'doll_id':'MINI-WOODY','title':'关键动作测试','revision':0}

 def tearDown(self):self.server.shutdown();self.server.server_close();self.thread.join();self.tmp.cleanup()

 def request(self,path,data=None,authenticated=True):
  headers={'Content-Type':'application/json','X-Studio-Request':'1'}
  if authenticated:headers['Cookie']='studio_session='+self.cookie
  try:
   with urlopen(Request(self.base+path,data=json.dumps(data).encode() if data is not None else None,headers=headers),timeout=10) as r:return r.status,json.load(r)
  except HTTPError as e:return e.code,json.load(e)

 def test_save_revision_conflict_audit_and_reopen_after_media_restart(self):
  self.assertEqual(self.request('/api/debug/project/save',self.payload,False)[0],401)
  with patch.object(self.server.debug_editor,'detail',side_effect=AssertionError('Save response must use its committed snapshot')):
   status,result=self.request('/api/debug/project/save',self.payload)
  self.assertEqual(status,200,result);self.assertEqual(result['revision'],1);self.assertAlmostEqual(result['alignment_ms'],10,places=3)
  update={**self.payload,'id':result['id'],'revision':1};self.assertEqual(self.request('/api/debug/project/save',update)[1]['revision'],2)
  self.assertEqual(self.request('/api/debug/project/save',update)[0],409)
  with self.studio.connect() as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM debug_editor_versions').fetchone()[0],2)
  self.server.debug_media=DebugMediaStore(self.studio.data_dir/'debug-media')
  status,opened=self.request('/api/debug/project?id='+result['id']);self.assertEqual(status,200,opened);self.assertEqual(opened['project']['anchors'],self.payload['project']['anchors'])
  records=self.request('/api/staff/audit?action=/api/debug/project/save')[1]['records'];self.assertTrue(any(r['actor_id']==self.actor and r['status']=='succeeded' for r in records))

 def test_server_independently_rejects_wrong_duration_pose_lock_and_speed(self):
  for kind in ['duration','pose','lock','speed']:
   data=json.loads(json.dumps(self.payload))
   if kind=='duration':data['frames'][-1]['speed']+=1
   elif kind=='pose':data['project']['anchors'][0]['joints'][0]-=1
   elif kind=='lock':data['project']['anchors'][0]['locked']=False
   else:data['frames'][0]['joints'][0]=5;data['frames'][0]['speed']=1
   status,error=self.request('/api/debug/project/save',data);self.assertEqual(status,400,(kind,error))

 def test_publication_pins_saved_project_and_rejects_mismatched_version(self):
  _,saved=self.request('/api/debug/project/save',self.payload)
  publish={'audio_url':saved['audio_url'],'action_url':saved['action_url'],'doll_id':'MINI-WOODY','title':'带锁定关键点发布','editor_project_id':saved['id'],'editor_revision':77}
  self.assertEqual(self.request('/api/debug/publish',publish)[0],409)
  publish['editor_revision']=1;status,result=self.request('/api/debug/publish',publish);self.assertEqual(status,200,result)
  with self.studio.connect() as c:row=c.execute('SELECT folder,meta FROM custom_free_contents WHERE content_id=?',(result['content_id'],)).fetchone()
  self.assertTrue((Path(row['folder'])/'editor-project.json').is_file());self.assertEqual(json.loads(row['meta'])['editor_project']['revision'],1)

 def test_analysis_uses_real_features_cache_and_never_invents_fallback_beats(self):
  analysis={'reliable':False,'beats':[0,.5],'confidence':.01,'onset_envelope':[],'analysis_hop_ms':20}
  zones=[{'start_s':0,'end_s':2.04,'rate':1}]
  with patch('studio.beat_dance.analyze_beats',return_value=analysis) as analyze,patch('studio.music_sections.segment_tempo_zones',return_value=zones):
   for _ in range(2):
    status,data=self.request('/api/debug/analyze',{'audio_url':self.audio_url});self.assertEqual(status,200,data);self.assertEqual(data['beats_ms'],[]);self.assertEqual(data['markers'],[])
   analyze.assert_called_once()

 def test_real_audio_analysis_and_busy_guard(self):
  self.server.debug_editor.analysis_lock.acquire()
  try:self.assertEqual(self.request('/api/debug/analyze',{'audio_url':self.audio_url})[0],429)
  finally:self.server.debug_editor.analysis_lock.release()
  wav=Path(self.tmp.name)/'pulse.wav'
  subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i',r'aevalsrc=0.6*sin(2*PI*120*t)*lt(mod(t\,0.5)\,0.09):s=8000:d=8','-y',str(wav)],check=True)
  token,_=self.server.debug_media.register(audio_path=wav)
  status,data=self.request('/api/debug/analyze',{'audio_url':f'debug-media/{token}/audio.mp3'})
  self.assertEqual(status,200,data);self.assertTrue(data['reliable']);self.assertGreater(len(data['beats_ms']),8)
  self.assertTrue(data['markers']);self.assertTrue(all(1000<m['time_ms']<7500 for m in data['markers']))
