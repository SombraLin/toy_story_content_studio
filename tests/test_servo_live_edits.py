"""Exercise live input, history and asynchronous previews in the browser controller."""
import shutil
import subprocess
import unittest
from studio.core import ROOT


class ServoLiveEditTests(unittest.TestCase):
 def test_eve_lamp_survives_binary_compilation(self):
  from studio.ws_bridge import pack_motion_frames
  frames=[{'speed':8,'delay':0,'loop':0,'joints':[170,170,50,95],'s4':v} for v in (1,0,1)]
  raw=pack_motion_frames(frames)
  self.assertEqual([raw[i*59+11] for i in range(3)],[1,0,1])

 @unittest.skipUnless(shutil.which('node'), 'Node required')
 def test_live_sliders_history_curves_and_compile_race(self):
  script=r'''
const vm=require('node:vm'),fs=require('node:fs'),assert=require('node:assert/strict');
const M=require('./web/motion-editor.js');
function node(){const n={value:'',dataset:{},children:[],classList:{toggle(){}},append(...xs){this.children.push(...xs)},replaceChildren(){this.children=[]},querySelectorAll(){return this.children.flatMap(x=>x.children||[]).filter(x=>x.type==='range')},querySelector(){return null}};Object.defineProperty(n,'id',{set(id){els[id]=this}});return n;}
const els={};for(const id of ['sdSliders','sdDoll','sdSpeed','sdDelay','sdLoop','sdStatus','sdEditorStatus','sdUndo','sdRedo'])els[id]=node();
els.sdDoll.value='MINI-WOODY';els.sdSpeed.value='8';els.sdDelay.value='0';els.sdLoop.value='0';
let renders=0,requests=[],release;
const context={window:{MotionEditor:M,api:async(path,data)=>{requests.push(JSON.parse(JSON.stringify(data)));if(release){const wait=release;release=null;await wait;}return {action_url:'action-'+requests.length,device_action_url:'device-'+requests.length};}},
 requestAnimationFrame:()=>1,cancelAnimationFrame(){},confirm:()=>true,document:{querySelector(){return null},createTextNode:()=>node(),readyState:'loading',addEventListener(){},getElementById:id=>els[id]||null,createElement:node},
 localStorage:{setItem(){},getItem(){return null},removeItem(){}},performance:{now:()=>Date.now()},setTimeout,clearTimeout};
vm.createContext(context);
const exposed=`renderTimeline=()=>{globalThis.renders=(globalThis.renders||0)+1;};renderFrameTrack=()=>{};updateFrameInfo=()=>{};
globalThis.a={st,renderSliders,editorHistory,ensureCompiledAction,commitPoseEdit,finishPoseEdit,syncDeviceFrameAt,discardFineTuneEdits,startPlayback,stopPlayback};})();`;
vm.runInContext(fs.readFileSync('./web/servo-debug.js','utf8').replace(/\}\)\(\);\s*$/,exposed),context);
const a=context.a,s=a.st;
const frames=[{speed:8,delay:0,loop:0,joints:[70,70,40,80]},{speed:8,delay:0,loop:0,joints:[70,70,40,80]}];
const profile={doll_id:'MINI-WOODY',stand:[70,70,40,80],limits:[[5,70],[5,70],[5,70],[5,155]],velocities:[275,275,325,580]};
s.editor=M.create(frames,800,profile);s.editorCompiled={frames,poses:s.editor.source};s.frames=frames;s.selectedIdx=0;s.deviceActionUrl='old';
a.renderSliders(frames[0].joints);let slider=els.sdSliders.querySelectorAll()[0];
(async()=>{
// Inputs update the actual track before pointer release, without first enabling fine tune.
slider.value='60';slider.oninput();slider.value='50';slider.oninput();
assert.equal(s.frames[0].joints[0],50);assert.equal(s.framePreviewPoses[8][0],50);
assert.equal(frames[0].joints[0],70);assert.equal(s.fineTuneUndo.length,1);assert(context.renders>=2);
slider.onchange();assert.equal(s.fineTuneUndo.length,1);
await a.ensureCompiledAction();assert.equal(requests.at(-1).frames[0].joints[0],50);
// Undo to zero modified frames must invalidate the last compiled URL as well.
s.fineTuneMode=false;a.editorHistory(false);assert.equal(s.frames[0].joints[0],70);assert.equal(s.fineTuneModified.size,0);assert(s.actionDirty);assert.equal(s.deviceActionUrl,'');assert.equal(s.framePreviewPoses[8][0],70);
await a.ensureCompiledAction();assert.equal(requests.at(-1).frames[0].joints[0],70);
a.editorHistory(true);assert.equal(s.frames[0].joints[0],50);assert.equal(s.framePreviewPoses[8][0],50);
// Numeric input updates the following block's compensation and total clock immediately.
els.sdSpeed.value='10';a.commitPoseEdit('sdSpeed');a.finishPoseEdit();assert.equal(s.frames[0].speed,10);assert.equal(s.frames[1].speed+2*s.frames[1].delay,6);assert.equal(s.frames[1].end_tick,16);
a.editorHistory(false);assert.equal(s.frames[0].speed,8);assert.equal(els.sdSpeed.value,8);
// A late compile response cannot become the preview after a newer edit.
let done;release=new Promise(resolve=>done=resolve);const playing=a.ensureCompiledAction();
slider.value='40';slider.oninput();slider.onchange();done();await playing;
assert.equal(requests.at(-1).frames[0].joints[0],40);assert.equal(s.deviceActionUrl,'device-'+requests.length);
// Device preview streams the same edited frame, including after undo and redo.
const sent=[];els.sdSyncDevicePlay={checked:true};s.ws={readyState:1,send:text=>sent.push(JSON.parse(text))};
a.syncDeviceFrameAt(.1,true);assert.equal(sent.at(-1).joints[0],40);
a.editorHistory(false);a.syncDeviceFrameAt(.1,true);assert.equal(sent.at(-1).joints[0],50);
a.editorHistory(true);a.syncDeviceFrameAt(.1,true);assert.equal(sent.at(-1).joints[0],40);
// EVE checkbox changes the frame immediately; full-file preview carries s4.
a.stopPlayback(false);s.ws=null;els.sdDoll.value='MINI-EVE';els.sdS4Wrap=node();
const ef=[{speed:8,delay:0,loop:0,joints:[170,170,50,95],s4:0},{speed:8,delay:0,loop:0,joints:[170,170,50,95],s4:0}];
const ep={...profile,doll_id:'MINI-EVE',stand:[170,170,50,95]};
s.editor=M.create(ef,800,ep);s.editorCompiled={frames:ef,poses:s.editor.source};s.frames=ef;s.selectedIdx=0;s.fineTuneBaseline=null;s.fineTuneModified=new Set();s.fineTuneUndo=[];s.fineTuneRedo=[];s.fineTuneMode=false;
a.renderSliders(ef[0].joints,0);els.sdSpeed.value=8;els.sdDelay.value=0;
const lamp=els.sdS4Toggle;lamp.checked=true;lamp.onchange();assert.equal(s.frames[0].s4,1);
a.editorHistory(false);assert.equal(s.frames[0].s4,0);assert.equal(lamp.checked,false);
a.editorHistory(true);assert.equal(lamp.checked,true);assert.equal(s.frames[0].s4,1);
s.ws={readyState:1,send:text=>sent.push(JSON.parse(text))};s.currentTime=0;
await a.startPlayback();assert.equal(requests.at(-1).frames[0].s4,1);assert.equal(sent.at(-1).cmd,'action_play');assert(s.deviceFilePreview);
const count=sent.length;a.syncDeviceFrameAt(.1,true);assert.equal(sent.length,count); // Four-joint commands cannot override the file.
a.stopPlayback(false);assert.equal(sent.at(-1).cmd,'stop');
a.editorHistory(false);await a.startPlayback();assert.equal(requests.at(-1).frames[0].s4,0);a.stopPlayback(false);
})().catch(e=>{console.error(e);process.exitCode=1});
'''
  result=subprocess.run(['node','-e',script],cwd=ROOT,capture_output=True,text=True)
  self.assertEqual(result.returncode,0,result.stdout+result.stderr)
