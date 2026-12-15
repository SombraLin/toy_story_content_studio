"""Virtual-clock tests of the real browser controller; no device commands."""
import shutil
import subprocess
import unittest
from studio.core import ROOT


class ServoTimingTests(unittest.TestCase):
 @unittest.skipUnless(shutil.which('node'), 'Node required for browser controller timing')
 def test_stop_only_debounce_and_fast_realtime_frame_interval(self):
  script=r'''
const vm=require('node:vm'),fs=require('node:fs'),assert=require('node:assert/strict');
let now=0,id=0,joints=[70,70,40,80];const timers=new Map(),sent=[];
const context={window:{},document:{readyState:'loading',addEventListener(){},getElementById(id){if(id==='sdSpeed')return {value:'12'};return {querySelectorAll(){return joints.map(value=>({value}));}};}},
 performance:{now:()=>now},setTimeout(fn,delay){timers.set(++id,{fn,at:now+delay});return id;},clearTimeout(key){timers.delete(key);}};
vm.createContext(context);
const source=fs.readFileSync('./web/servo-debug.js','utf8').replace(/\}\)\(\);\s*$/, 'globalThis.api={st,scheduleSend,sendPose,finishPoseDrag,clearPendingPose};})();');
vm.runInContext(source,context);const a=context.api;
a.st.ws={readyState:1,send(text){sent.push({at:now,...JSON.parse(text)});}};
function tick(ms){const end=now+ms;while(true){const next=[...timers].filter(([,v])=>v.at<=end).sort((x,y)=>x[1].at-y[1].at)[0];if(!next)break;now=next[1].at;timers.delete(next[0]);next[1].fn();}now=end;}
function input(value){joints=[value,70,40,80];a.scheduleSend();}
input(18);tick(100);input(24);tick(149);assert.equal(sent.length,0);tick(1);
assert.equal(sent.length,1);assert.equal(sent[0].at,250);assert.equal(sent[0].joints[0],24);
// Holding the pointer stationary is still a drag: do not send until release, then send immediately.
a.st.poseDragging=true;input(30);tick(500);assert.equal(sent.length,1);
a.finishPoseDrag();assert.equal(sent.length,2);assert.equal(sent[1].joints[0],30);
// Buttons share the same minimum gap and replace intermediate queued targets.
a.sendPose([31,70,40,80]);tick(50);a.sendPose([32,70,40,80]);tick(99);assert.equal(sent.length,2);tick(1);
assert.equal(sent.length,3);assert.equal(sent[2].joints[0],32);
input(40);a.clearPendingPose();tick(300);assert.equal(sent.length,3);
a.sendPose([50,70,40,80]);assert.equal(sent.length,4);
a.st.ws.readyState=3;assert.equal(a.sendPose([60,70,40,80]),false);input(61);tick(300);assert.equal(sent.length,4);
for(let i=1;i<sent.length;i++)assert(sent[i].at-sent[i-1].at>=150);
for(const command of sent){assert.equal(command.mode,'frame');assert.equal(command.speed,1);}
'''
  subprocess.run(['node','-e',script],cwd=ROOT,check=True,capture_output=True)
