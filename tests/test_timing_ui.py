"""Check the actual Web Audio preview uses a shared clock and bounded groups."""
import subprocess,unittest
from studio.core import ROOT
class TimingPreviewTests(unittest.TestCase):
 def test_shared_clock_offsets_and_invalid_role_overlap(self):
  code=r'''
const assert=require('node:assert/strict');
const document={};let starts=[],stops=0,closes=0;
class AudioContext{
 constructor(){this.currentTime=100;this.destination={};}
 async resume(){} async close(){closes++;}
 async decodeAudioData(raw){return {duration:raw.duration};}
 createGain(){return {gain:{value:1},connect(){}};}
 createBufferSource(){return {connect(){},start(t){starts.push(t)},stop(){stops++;}};}
}
const durations=[3,2.5,1.2,1.5];
async function fetch(url){return {ok:true,arrayBuffer:async()=>({duration:durations[Number(url)]})};}
'''+(ROOT/'web/timing.js').read_text()+r'''
(async()=>{
 const data={timing_mode:'sync_groups_v1',lines:[{speaker_id:'buzz',sync_group:1,start_offset_ms:0},{speaker_id:'woody',sync_group:1,start_offset_ms:1800},{speaker_id:'buzz',sync_group:2,start_offset_ms:0},{speaker_id:'woody',sync_group:2,start_offset_ms:0}]};
 await previewTiming(data,['0','1','2','3']);
 assert.deepEqual(starts.map(x=>Math.round(x*1000)),[100100,101900,104480,104480]);
 stopTimingPreview();assert.equal(stops,4);assert.equal(closes,1);
 data.lines[1].speaker_id='buzz';await assert.rejects(previewTiming(data,['0','1','2','3']),/每角色最多一句/);assert.equal(closes,2);
 assert.deepEqual(timingFields({}),{});assert.deepEqual(timingLine({},{}),{});
})().catch(e=>{console.error(e);process.exitCode=1});
'''
  subprocess.run(['node','-e',code],check=True)
