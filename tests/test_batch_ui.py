"""Exercise the real batch import/render functions without calling TTS."""
import shutil
import subprocess
import unittest
from studio.core import ROOT


class BatchUITest(unittest.TestCase):
    def test_import_unlocks_generation_and_recovers_after_errors(self):
        if not shutil.which('node'):
            self.skipTest('node is required')
        source = (ROOT / 'web/app.js').read_text()
        functions = source[source.index('async function parseBatch()'):source.index('async function pollBatch(')]
        code = r'''
const assert = require('node:assert/strict');
class Element {
 constructor(){this.children=[];this.dataset={};this.value='';this.files=[];this.open=true;this.scrollTop=0;this.classList={toggle(){}};}
 append(...nodes){this.children.push(...nodes);}
 replaceChildren(...nodes){this.children=nodes;}
 querySelectorAll(){return [];}
 querySelector(){return element('body');}
 get options(){return this.children;}
}
const elements=new Map();
function element(id){if(!elements.has(id))elements.set(id,new Element());return elements.get(id);}
const $=element, el=()=>new Element();
const B={action:false,batch:null};
const S={catalog:{tts_models:[{id:'qwen-audio-3.1-tts-flash',name:'Qwen',role_ids:['woody','buzz']}]}};
const document={querySelectorAll:()=>[]};
const batchNames={}, uuid=()=> 'request-id', releasePair=()=>'', stopBatchPoll=()=>{};
let errorMessage='', requests=[];
function batchError(error){errorMessage=error.message;}
let failure=false;
async function api(path){
 requests.push(path);
 // While the network request is pending, repeated clicks must be blocked.
 assert.equal(B.action,true);assert.equal($('batchParse').disabled,true);
 if(failure)throw Error('网络失败');
 return {id:'batch-1',title:'woody_buzz.json',status:'parsed',audio_total:4,audio_ready:0,counts:{parsed:1},entries:[{id:'entry-1',source:'woody-action-01',partner:'buzz',status:'parsed',variant_id:'v1',data:{title:'测试',lines:[]},audio:[],motions:[]}]};
}
'''
        code += functions
        code += r'''
(async()=>{
 $('batchFiles').files=[{name:'woody_buzz.json',size:100,text:async()=>'{"entries":[]}'}];
 await parseBatch();
 assert.equal(B.action,false);assert.equal($('batchParse').disabled,false);
 assert.equal($('batchGenerate').hidden,false);assert.equal($('batchGenerate').disabled,false);
 assert.equal($('batchPublish').hidden,true);assert.equal($('batchModel').disabled,false);
 assert.equal($('batchModel').value,'qwen-audio-3.1-tts-flash');
 assert.deepEqual(requests,['api/batches/import']); // Import never starts synthesis.
 failure=true;await parseBatch();
 assert.equal(errorMessage,'网络失败');assert.equal(B.action,false);assert.equal($('batchParse').disabled,false);
 failure=false;await parseBatch();assert.equal($('batchGenerate').disabled,false);
 $('batchDialog').open=false;B.batch.status='generating';drawBatch();assert.equal($('batchGenerate').disabled,true);
})().catch(error=>{console.error(error);process.exitCode=1;});
'''
        subprocess.run(['node', '-e', code], check=True)
