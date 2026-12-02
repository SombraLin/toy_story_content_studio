"""Run the user page's real slogan labels, group locks and preview wiring."""
import subprocess,unittest
from studio.core import ROOT
class UserCreationUITests(unittest.TestCase):
 def test_slogan_group_lock_preview_and_solo_switch(self):
  source=(ROOT/'web/user-create.js').read_text().rsplit('boot();',1)[0]
  code=r'''
const assert=require('node:assert/strict'),nodes=new Map(),checks=Array.from({length:5},()=>({checked:false}));let stops=0,previews=[];
const document={getElementById(id){if(!nodes.has(id))nodes.set(id,{value:'',textContent:'',disabled:false,hidden:false});return nodes.get(id);},querySelectorAll(s){return s==='#lines .lock input'?checks:[];}};
const window={addEventListener(){}},confirm=()=>true;
function stopTimingPreview(){stops++;}async function previewTiming(data,urls){previews.push({data,urls});}
'''+source+r'''
(async()=>{
 U.catalog={roles:[{id:'buzz'},{id:'woody'}]};
 U.data={performance_mode:'pair',main_role:'buzz',partner:'woody',instructions:'一起喊生日快乐',title:'',timing_mode:'sync_groups_v1',lines:[1,2,3,4,4].map((g,i)=>({speaker_id:i===4?'woody':'buzz',sync_group:g,start_offset_ms:0,text:'生日快乐！'}))};
 U.work={status:'ready',audio:U.data.lines.map((_,i)=>({url:'audio/'+i})),motions:[]};U.dirty=false;
 assert(cueLabel(U.data.lines[3]).includes('两人同时开口'));assert(cueLabel(U.data.lines[0]).includes('本幕开始'));
 retainGroup(3,true);assert.equal(U.locked,5);assert(checks.every(c=>c.checked));retainGroup(4,false);assert.equal(U.locked,3);assert.deepEqual(checks.map(c=>c.checked),[true,true,true,false,false]);
 gate();assert.equal($('preview').disabled,false);assert.equal($('syncHint').hidden,false);
 await $('preview').onclick();assert.equal(previews.length,1);assert.deepEqual(previews[0].urls,['audio/0','audio/1','audio/2','audio/3','audio/4']);assert.equal(previews[0].data.timing_mode,'sync_groups_v1');
 dirty();assert(stops>0);assert.equal($('preview').disabled,true);await $('preview').onclick();assert.equal(previews.length,1);
 draw=()=>gate();$('mode').value='solo';$('main').value='buzz';$('partner').value='woody';$('mode').onchange();assert.equal(U.data.timing_mode,undefined);assert(U.data.lines.every(l=>l.sync_group===undefined && l.start_offset_ms===undefined));assert.equal($('syncHint').hidden,true);
 U.data.lines=[{speaker_id:'buzz',text:''}];U.data.performance_mode='pair';gate();assert.equal($('generate').textContent,'生成双机同播内容');
 U.dirty=false;fresh();assert.equal(U.data.performance_mode,'solo');assert.equal(U.data.partner,null);assert.equal(U.data.timing_mode,undefined);assert.equal($('generate').textContent,'生成内容');assert.equal($('syncHint').hidden,true);
})().catch(e=>{console.error(e);process.exitCode=1;});
'''
  subprocess.run(['node','-e',code],check=True)
