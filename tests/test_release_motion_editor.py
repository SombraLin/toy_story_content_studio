"""Real HTTP/browser coverage for immutable single and dual motion edits."""
import copy
import hashlib
import importlib.util
import json
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from server import Server
from studio.core import Studio
from studio.debug_editor import profile
from studio.ws_bridge import pack_motion_frames,parse_motion_frames


class ReleaseMotionEditorTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.studio=Studio(self.tmp.name)
  self.server=Server(('127.0.0.1',0),self.studio,'test-access-code-123456')
  user=self.server.staff.create({'username':'editor','name':'编辑','password':'test-password-123456'},bootstrap=True)
  self.cookie=self.server.staff.session(user['id'])
  self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start();self.base='http://127.0.0.1:'+str(self.server.server_port)
  self.cid='pd_'+'a'*32;self.folder=self.studio.data_dir/'custom-free'/self.cid;self.folder.mkdir(parents=True)
  subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','sine=frequency=440:duration=2','-y',str(self.folder/'audio.mp3')],check=True)
  (self.folder/'silent.mp3').write_bytes((self.folder/'audio.mp3').read_bytes())
  meta={'dual_algorithm':'dual_accompaniment','algorithm_name':'双人伴奏','main_role':'woody','partner_role':'buzz','focus_segments':[{'start_ms':0,'end_ms':2000,'focus':'both','label':'合奏'}]}
  for did,name,key in [('MINI-WOODY','main_motion.sh','main_action'),('MINI-BUZZ','partner_motion.sh','partner_action')]:
   frames=[{'joints':profile(did)['stand'],'speed':20,'delay':0,'loop':0,'s4':0} for _ in range(2)]
   (self.folder/name).write_bytes(pack_motion_frames(frames));meta[key]=self.rec((self.folder/name).read_bytes())
  for name,key in [('audio.mp3','audio'),('silent.mp3','silent')]:meta[key]=self.rec((self.folder/name).read_bytes())
  self.meta=meta
  with self.studio.connect() as c:
   c.execute('INSERT INTO custom_pair_free_contents VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',(self.cid,'w-test','MINI-WOODY','MINI-BUZZ','双人测试',2000,1,str(self.folder),json.dumps(meta),1,2,'["DEVICE_SN"]'))
 def tearDown(self):
  self.server.shutdown();self.server.server_close();self.thread.join();self.tmp.cleanup()
 def rec(self,raw):return {'bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest()}
 def request(self,path,data=None,auth=True):
  headers={'Content-Type':'application/json','X-Studio-Request':'1'}
  if auth:headers['Cookie']='studio_session='+self.cookie
  try:
   with urlopen(Request(self.base+path,data=json.dumps(data).encode() if data is not None else None,headers=headers),timeout=15) as r:return r.status,json.load(r)
  except HTTPError as e:return e.code,json.load(e)
 def load(self,cid=None):
  status,data=self.request('/api/releases/motion?content_id='+(cid or self.cid));self.assertEqual(status,200,data);return data
 def payload(self,data):return {k:data[k] for k in ['content_id','base_version','revision','tracks']}
 def test_pair_save_reopen_concurrency_publish_preserves_both_tracks_and_algorithm(self):
  self.assertEqual(self.request('/api/releases/motion?content_id='+self.cid,auth=False)[0],401)
  d=self.load();self.assertEqual(len(d['tracks']),2);p=self.payload(d)
  p['tracks'][0]['frames'][0]['joints'][0]=60;p['tracks'][1]['frames'][0]['joints'][1]=160
  code,saved=self.request('/api/releases/motion/save',p);self.assertEqual(code,200,saved);self.assertEqual(saved['revision'],1)
  self.assertEqual(self.request('/api/releases/motion/save',p)[0],409)
  restored=self.load();self.assertTrue(restored['restored']);self.assertEqual(restored['tracks'][0]['frames'][0]['joints'][0],60);self.assertEqual(restored['tracks'][1]['frames'][0]['joints'][1],160)
  original=(self.folder/'main_motion.sh').read_bytes();publish={**p,'revision':1}
  code,result=self.request('/api/releases/motion/publish',publish);self.assertEqual(code,200,result);new=result['content_id'];self.assertNotEqual(new,self.cid)
  self.assertEqual(self.request('/api/releases/motion/publish',publish)[1]['content_id'],new)
  self.assertEqual((self.folder/'main_motion.sh').read_bytes(),original)
  with self.studio.connect() as c:
   old=c.execute('SELECT enabled FROM custom_pair_free_contents WHERE content_id=?',(self.cid,)).fetchone();row=dict(c.execute('SELECT * FROM custom_pair_free_contents WHERE content_id=?',(new,)).fetchone())
  self.assertEqual(old['enabled'],0);self.assertEqual(row['enabled'],1);self.assertEqual(row['visible_sns'],'["DEVICE_SN"]')
  meta=json.loads(row['meta']);self.assertEqual(meta['dual_algorithm'],'dual_accompaniment');self.assertEqual(meta['focus_segments'],self.meta['focus_segments'])
  newfolder=Path(row['folder']);self.assertEqual((newfolder/'audio.mp3').read_bytes(),(self.folder/'audio.mp3').read_bytes());self.assertEqual((newfolder/'silent.mp3').read_bytes(),(self.folder/'silent.mp3').read_bytes())
  self.assertEqual(parse_motion_frames((newfolder/'main_motion.sh').read_bytes())[0]['joints'][0],60)
  self.assertEqual(parse_motion_frames((newfolder/'partner_motion.sh').read_bytes())[0]['joints'][1],160)
  self.assertEqual(self.request('/api/releases/motion?work_id=w-test')[1]['content_id'],new)
 def test_rejects_role_mismatch_missing_track_clock_range_and_stale_source(self):
  d=self.load();base=self.payload(d)
  for mutate in [lambda p:p['tracks'].pop(),lambda p:p['tracks'][0].update(doll_id='MINI-BUZZ'),lambda p:p['tracks'][1]['frames'][0].update(speed=19),lambda p:p['tracks'][0]['frames'][0]['joints'].__setitem__(0,255),lambda p:p['tracks'][0]['frames'][0].update(s4=1)]:
   p=copy.deepcopy(base);mutate(p);self.assertEqual(self.request('/api/releases/motion/save',p)[0],400)
  self.assertEqual(self.load()['revision'],0)
  with self.studio.connect() as c:c.execute('UPDATE custom_pair_free_contents SET duration_ms=2050 WHERE content_id=?',(self.cid,))
  self.assertEqual(self.request('/api/releases/motion/save',base)[0],409)
 def add_eve(self):
  cid='ab_'+'b'*32;folder=self.studio.data_dir/'free-content'/cid;folder.mkdir();(folder/'audio.mp3').write_bytes((self.folder/'audio.mp3').read_bytes())
  frames=[{'joints':profile('MINI-EVE')['stand'],'speed':20,'delay':0,'loop':0,'s4':0} for _ in range(2)];raw=pack_motion_frames(frames);(folder/'motion.sh').write_bytes(raw)
  meta={'audio':self.rec((folder/'audio.mp3').read_bytes()),'action':self.rec(raw)}
  with self.studio.connect() as c:c.execute('INSERT INTO custom_free_contents VALUES(?,?,?,?,?,?,?,?,?,?,?)',(cid,'w-eve','MINI-EVE','EVE 测试',2000,1,str(folder),json.dumps(meta),1,2,''))
  return cid
 def test_long_pair_gateway_keeps_full_audio_and_bounded_groups(self):
  from unittest.mock import patch
  from studio.core import Problem
  manager=self.server.app_content
  a={'state':'playing','content_id':'uc_'+'c'*32,'data':{'pair_dance':{'content_id':self.cid,'starter_sn':'TEST'}}}
  meta={**self.meta,'main_doll_id':'MINI-WOODY','partner_doll_id':'MINI-BUZZ'}
  for duration in (175300,240000,240050):
   meta.update(duration_ms=duration,pcm_frames=duration*16)
   with self.studio.connect() as c:c.execute('UPDATE custom_pair_free_contents SET meta=? WHERE content_id=?',(json.dumps(meta),self.cid))
   for doll in ('MINI-WOODY','MINI-BUZZ'):
    with patch.object(manager,'authorize_device',return_value=(a,{'doll_id':doll,'sn':'TEST'})):
     if duration>240000:
      with self.assertRaises(Problem):manager.asset('test',{},'manifest')
      continue
     manifest=json.loads(manager.asset('test',{},'manifest')[0]);track=json.loads(manager.asset('test',{},'role-track.json')[0])
     self.assertLessEqual(len(manifest['lines']),16)
     self.assertEqual(sum(l['audio_duration_ms'] for l in manifest['lines'][::2]),duration)
     self.assertTrue(all(500<=l['audio_duration_ms']<=30000 for l in manifest['lines']))
     self.assertEqual(track['frames'],duration*16)
     self.assertEqual(max(a+b for a,b in zip(track['starts'],track['lengths'])),track['frames'])
 def test_both_real_dual_algorithms_can_be_saved_without_regeneration(self):
  from studio.dual_dance import generate_dual_dance_pair
  for algorithm in ('dual_dance','dual_accompaniment'):
   main,partner,_=generate_dual_dance_pair(self.folder/'audio.mp3',2000,'woody','buzz',algorithm=algorithm)
   p=self.payload(self.load())
   p['tracks'][0]['frames']=parse_motion_frames(main);p['tracks'][1]['frames']=parse_motion_frames(partner)
   code,result=self.request('/api/releases/motion/save',p);self.assertEqual(code,200,(algorithm,result))
 def test_single_eve_lamp_round_trip(self):
  cid=self.add_eve();d=self.load(cid);self.assertTrue(d['tracks'][0]['profile']['has_s4']);p=self.payload(d);p['tracks'][0]['frames'][0]['s4']=1
  self.assertEqual(self.request('/api/releases/motion/save',p)[0],200);p['revision']=1
  code,result=self.request('/api/releases/motion/publish',p);self.assertEqual(code,200,result)
  new=self.load(result['content_id']);self.assertEqual(new['tracks'][0]['frames'][0]['s4'],1)
 @unittest.skipUnless(importlib.util.find_spec('playwright') and Path('/usr/bin/google-chrome').exists(),'Browser required')
 def test_browser_two_visible_tracks_live_edits_independent_history_save_reload_and_lamp(self):
  from playwright.sync_api import sync_playwright,expect
  self.server.publisher.rpc=lambda q:{'contents':[],'errors':[]}
  with sync_playwright() as pw:
   browser=pw.chromium.launch(executable_path='/usr/bin/google-chrome',headless=True,args=['--no-sandbox']);ctx=browser.new_context(viewport={'width':1440,'height':1000});ctx.add_cookies([{'name':'studio_session','value':self.cookie,'url':self.base}]);page=ctx.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
   page.goto(self.base+'/index.html#releases');page.get_by_role('button',name='编辑双人动作轨道',exact=True).click();page.locator('#cmWorkspace').wait_for(state='visible')
   self.assertEqual(page.locator('#cmTrack option').count(),2);self.assertEqual(page.locator('#cmCanvas').get_attribute('height'),'525')
   slider=page.locator('#cmJoints input').first;slider.evaluate("n=>{n.value=60;n.dispatchEvent(new Event('input'));n.dispatchEvent(new Event('change'));}")
   self.assertEqual(page.locator('#cmValue0').inner_text(),'60')
   page.select_option('#cmTrack','1');page.locator('#cmJoints input').nth(1).evaluate("n=>{n.value=160;n.dispatchEvent(new Event('input'));n.dispatchEvent(new Event('change'));}")
   page.click('#cmUndo');self.assertEqual(page.locator('#cmValue1').inner_text(),'173');page.click('#cmRedo');self.assertEqual(page.locator('#cmValue1').inner_text(),'160')
   page.select_option('#cmTrack','0');self.assertEqual(page.locator('#cmValue0').inner_text(),'60');page.click('#cmUndo');self.assertEqual(page.locator('#cmValue0').inner_text(),'70');page.click('#cmRedo')
   page.click('#cmSave');expect(page.locator('#cmStatus')).to_contain_text('已保存')
   page.reload();page.locator('#cmWorkspace').wait_for(state='visible');self.assertEqual(page.locator('#cmValue0').inner_text(),'60')
   page.screenshot(path='/tmp/content-motion-dual-editor.png',full_page=True)
   eve=self.add_eve();page.goto(self.base+'/content-motion.html?content_id='+eve);page.locator('#cmLampWrap').wait_for(state='visible');page.check('#cmLamp');page.click('#cmUndo');self.assertFalse(page.is_checked('#cmLamp'));page.click('#cmRedo');self.assertTrue(page.is_checked('#cmLamp'))
   page.on('dialog',lambda dialog:dialog.dismiss());page.close();browser.close();self.assertFalse(errors,errors)
