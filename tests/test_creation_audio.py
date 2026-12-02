import array,json,math,sqlite3,subprocess,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from studio.core import Studio,Problem
from studio.app_content import AppContent
from studio.creation_audio import budget,choose_music,mix,decode
from tests.test_app_content import Accounts

class CreationWorkflowTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.calls=[];self.tts=[]
  def provider(messages):
   self.calls.append(messages)
   return {'background_music':'温暖','lines':[{'speaker_id':'buzz','text':'祝你每天都开开心心，勇敢实现自己的小目标。','emotion':'neutral'}]},{}
  self.app=Studio(self.tmp.name,provider=provider,tts_provider=lambda *args:self.tts.append(args))
  self.manager=AppContent(self.app,Accounts());self.body={'device':{'sn':'TESTSN1','doll_id':'MINI-BUZZ'},'creation_request':'给孩子鼓励'}
  with patch('studio.app_content.threading.Thread'):self.id=self.manager.create('owner',{},self.body,'workflow-test-key')['content_id']
 def tearDown(self):self.tmp.cleanup()
 def test_explicit_confirmation_revision_and_restart(self):
  self.manager.generate(self.id);d=self.manager.detail(self.id,'owner')
  self.assertEqual(d['status'],'draft');self.assertEqual(self.tts,[]);self.assertEqual(len(self.calls),2)
  edit={'revision':d['revision'],'lines':[{'speaker_id':'buzz','text':'祝你今天开心，明天也有新的进步！','emotion':'neutral'}],'background_music':'开心'}
  saved=self.manager.edit('owner',{},self.id,edit);self.assertEqual(saved['background_music'],'开心');self.assertEqual(saved['lines'][0]['text'],edit['lines'][0]['text']);self.assertFalse(saved['can_activate'])
  with self.assertRaises(Problem):self.manager.edit('other',{},self.id,edit)
  with self.assertRaises(Problem):self.manager.confirm('owner',{},self.id,{'revision':d['revision']},'stale-confirm-key')
  restarted=AppContent(self.app,Accounts());self.assertEqual(restarted.detail(self.id,'owner')['status'],'draft')
  with patch('studio.app_content.threading.Thread') as worker:
   result=self.manager.confirm('owner',{},self.id,{'revision':saved['revision']},'valid-confirm-key')
   self.assertEqual(result,self.manager.confirm('owner',{},self.id,{'revision':saved['revision']},'valid-confirm-key'));self.assertEqual(worker.call_count,1)
  self.assertEqual(self.tts,[])
  with self.assertRaises(Problem):self.manager.edit('owner',{},self.id,{**edit,'revision':saved['revision']})
 def test_http_edit_confirm_owner_and_revision(self):
  import threading
  from urllib.request import Request,urlopen
  from urllib.error import HTTPError
  from server import Server
  self.manager.generate(self.id)
  server=Server(('127.0.0.1',0),self.app,'test-studio-access-code-long');server.app_content=self.manager
  thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
  base='http://127.0.0.1:'+str(server.server_address[1])+'/api/v1/user-creations/'+self.id
  def request(path,data=None,owner='owner'):
   headers={'Content-Type':'application/json','apptoken':owner,'Idempotency-Key':'http-confirm-key'}
   with urlopen(Request(base+path,headers=headers,data=json.dumps(data).encode() if data is not None else None),timeout=5) as response:return json.load(response)
  try:
   draft=request('');lines=[{k:v for k,v in l.items() if k!='index'} for l in draft['lines']]
   saved=request('/draft',{'revision':draft['revision'],'lines':lines,'background_music':'节日'})
   with self.assertRaises(HTTPError) as error:request('/confirm',{'revision':draft['revision']})
   self.assertEqual(error.exception.code,409)
   with self.assertRaises(HTTPError) as error:request('',owner='different-owner')
   self.assertEqual(error.exception.code,404)
   with patch.object(self.manager,'synthesize') as worker:
    first=request('/confirm',{'revision':saved['revision']});second=request('/confirm',{'revision':saved['revision']})
    self.assertEqual(first,second);self.assertEqual(first['status'],'queued_synthesis')
   self.assertEqual(self.tts,[])
  finally:server.shutdown();server.server_close();thread.join()
 def test_oversized_draft_can_be_saved_but_not_synthesized(self):
  self.manager.generate(self.id);d=self.manager.detail(self.id,'owner')
  edited=self.manager.edit('owner',{},self.id,{'revision':d['revision'],'lines':[{'speaker_id':'buzz','text':'这是需要缩短的台词。'*6,'emotion':'neutral'}]*16,'background_music':'节日'})
  with self.assertRaises(Problem):self.manager.confirm('owner',{},self.id,{'revision':edited['revision']},'too-long-confirm')
  self.assertEqual(self.manager.detail(self.id,'owner')['status'],'draft');self.assertEqual(self.tts,[])
 def test_theme_and_budget(self):
  self.assertEqual(choose_music('生日祝福'),'节日');self.assertEqual(choose_music('睡前陪伴'),'温暖')
  self.assertEqual(choose_music('失落想念'),'忧伤');self.assertEqual(choose_music('搞笑冒险'),'开心')
  self.assertLess(budget({'lines':[{'speaker_id':'woody','text':'好'*130}]})['estimated_duration_ms'],60000)

class OfflineMixTests(unittest.TestCase):
 def test_short_music_repeats_fades_and_voice_starts_after_lead(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);music=root/'music.wav';voice=root/'voice.wav';output=root/'out.mp3'
   subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','sine=frequency=440:duration=0.6','-y',str(music)],check=True)
   subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','sine=frequency=900:duration=1','-af','adelay=1500,apad=pad_dur=1.5','-y',str(voice)],check=True)
   with patch.dict('studio.creation_audio.MUSIC',{'温暖':music}):info=mix(voice,output,'温暖',4000)
   samples=array.array('h',decode(output));self.assertAlmostEqual(len(samples)/16000,4,delta=.08)
   def rms(start,end):
    part=samples[int(start*16000):int(end*16000)];return math.sqrt(sum(x*x for x in part)/len(part))
   self.assertLess(rms(.02,.12),rms(.8,1.0));self.assertLess(rms(3.88,3.98),rms(3,3.2))
   self.assertGreater(rms(1.7,2),rms(.8,1));self.assertGreater(rms(3,3.2),1)
   self.assertLess(max(abs(x) for x in samples),32767);self.assertEqual(info['loop'],'decoded PCM repetition')

 def test_actual_over_five_minutes_is_rejected_before_cutting(self):
  from studio.creation_audio import render_pack
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);pack=root/'pack/v60000';(pack/'wb_greeting_01').mkdir(parents=True)
   audio=pack/'wb_greeting_01/01_buzz.mp3'
   subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','sine=frequency=900:duration=298','-y',str(audio)],check=True)
   manifest={'version':60000,'scripts':[{'performance_mode':'solo','main_role':'buzz','lines':[{'speaker_id':'buzz','file':'wb_greeting_01/01_buzz.mp3'}]}]}
   (pack/'manifest.json').write_text(json.dumps(manifest))
   with self.assertRaisesRegex(Problem,'超过 300 秒'):render_pack(root/'pack',root/'mixed','温暖')
   self.assertTrue(audio.is_file());self.assertFalse((root/'mixed').exists())

 def test_five_minute_budget_and_contiguous_device_spans(self):
  from studio.creation_audio import solo_spans,MAX_MS,MAX_CHARS
  self.assertEqual(MAX_MS,300000);self.assertEqual(MAX_CHARS,700)
  data={'lines':[{'speaker_id':'woody','text':'好'*50} for _ in range(14)]}
  self.assertLess(budget(data,enforce=True)['estimated_duration_ms'],300000)
  lengths=[18*16000]*16;starts=[i*18*16000 for i in range(16)];lead=1500*16;total=291000*16
  spans=solo_spans(starts,lengths,lead,total)
  self.assertEqual(spans[0][2],0);self.assertEqual(spans[-1][3],total)
  self.assertTrue(all(end-begin<=45000*16 for _,_,begin,end in spans))
  self.assertTrue(all(a[3]==b[2] and a[1]==b[0] for a,b in zip(spans,spans[1:])))
  with self.assertRaises(Problem):mix(Path('/not-used'),Path('/not-written'),'温暖',300001)

 def test_exactly_five_minute_mix_is_accepted(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);voice=root/'voice.wav';output=root/'five-minutes.mp3'
   subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','sine=frequency=900:duration=1','-y',str(voice)],check=True)
   info=mix(voice,output,'温暖',300000)
   self.assertEqual(info['duration_ms'],300000)
   self.assertAlmostEqual(len(decode(output))/32000,300,delta=.05)

 def test_woody_mp3_padding_and_grid_alignment_preserve_complete_actions(self):
  from studio.creation_audio import solo_layout
  from studio.content_tracks import motion_track,frames,milliseconds
  voice_ms=[6984,9312,7320,9960]
  motion_ms=[7000,9350,7350,10000]
  starts,slots,total=solo_layout([int(n*16) for n in voice_ms],motion_ms)
  self.assertEqual([s//16 for s in starts],[0,7000,16350,23700])
  self.assertEqual([s//16 for s in slots],[7000,9350,7350,10000])
  self.assertEqual(total//16,33700)
  pose=bytes([90]*48);cues=[]
  for start,span,length in zip(starts,slots,motion_ms):
   # Each action ends at rest, including the frame longer than decoded speech.
   raw=bytes(7)+pose+bytes([length//50,0,252,252]) if length//50<200 else (bytes(7)+pose+bytes([100,0,252,252]))*2
   cues.append({'startMs':1500+start/16,'limitEndMs':1500+(start+span)/16,'raw':raw})
  raw,info=motion_track(total//16+3000,cues,pose)
  self.assertEqual(milliseconds(frames(raw)),36700)
  self.assertEqual(info['duration_ms'],36700)
