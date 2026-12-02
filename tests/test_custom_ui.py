import shutil,subprocess,unittest
from studio.core import ROOT
class CustomUITest(unittest.TestCase):
 def test_prepare_unlocks_publish_without_automatic_publication(self):
  if not shutil.which('node'):self.skipTest('node required')
  code=r'''
const assert=require('node:assert/strict');
const nodes=new Map();function $(id){if(!nodes.has(id))nodes.set(id,{value:'',disabled:false,hidden:false,click(){}});return nodes.get(id);}
const document={querySelectorAll:()=>[]},S={catalog:{roles:[{id:'woody',short_name:'胡迪'},{id:'buzz',short_name:'巴斯'}],emotions:['neutral'],emotion_labels:{},rich_tags:[],rich_labels:{},llm_models:[],tts_models:[]}},toast=()=>{},requests=[],role=id=>S.catalog.roles.find(r=>r.id===id)||{short_name:id};
let uploadCalls=0;async function fetch(url,opts){uploadCalls+=1;return {ok:true,json:async()=>({fingerprint:'a'.repeat(64),duration_ms:12000})};}
const sample={creation_mode:'custom',performance_mode:'solo',main_role:'buzz',partner:null,title:'',instructions:'',lines:[{speaker_id:'buzz',text:'报告，这块橡皮擦掉了作战计划！',emotion:'serious',audio_source:'tts'}]};
async function api(path,body){requests.push(path);if(path==='api/custom/import')return {works:body.files[0].data.entries.map((e,idx)=>({id:'w'+idx,data:e})),group_id:'grp-1'};if(path==='api/custom')return {groups:[],works:[]};return {id:'work',revision:path.endsWith('/save')?2:3,status:path.endsWith('/save')?'draft':'ready',data:structuredClone(sample),audio:[],motions:[]};}
'''
  code+=(ROOT/'web/timing.js').read_text()
  code+=(ROOT/'web/custom.js').read_text()
  code+=r'''
(async()=>{
customDraw=()=>customGate();
$('customMode').value='solo';$('customMain').value='buzz';$('customTTS').value='qwen-audio-3.1-tts-flash';$('customRate').value='1';
C.data=structuredClone(sample);C.dirty=true;C.work={id:'work',revision:1,status:'draft',data:sample};
customGate();assert.equal($('customPublish').disabled,true);
await customAction('prepare');
assert.equal(C.busy,false);assert.equal(C.dirty,false);assert.equal($('customPublish').disabled,false);
assert.deepEqual(requests,['api/custom/save','api/custom/prepare']);
C.work.status='generating';customGate();assert.equal($('customPublish').disabled,true);assert.equal($('customPrepare').disabled,true);
C.work.status='ready';C.dirty=true;customGate();assert.equal($('customPublish').disabled,true);
C.data.lines=[{speaker_id:'buzz',audio_source:'upload',audio_asset_id:'a'.repeat(64),text:'',emotion:'neutral'}];C.dirty=false;customGate();
assert.equal($('customGenerate').hidden,true);assert.equal($('customTTSLabel').hidden,true);assert.equal($('customLLMLabel').hidden,true);assert.equal($('customPrepare').textContent,'匹配动作');assert.equal($('customPublish').disabled,false);
C.data.lines.push({speaker_id:'buzz',audio_source:'tts',text:'测试台词'});customGate();assert.equal($('customTTSLabel').hidden,false);assert.equal($('customPrepare').textContent,'生成音频与动作');
C.dirty=false;customNew();assert.equal(C.data.performance_mode,'solo');assert.equal(C.data.timing_mode,undefined);assert.deepEqual(C.data.lines.map(l=>l.speaker_id),['woody']);assert.equal($('customGenerativePanel').hidden,true);assert.equal($('customPartnerLabel').hidden,true);assert($('customStatus').textContent.includes('向导：'));
$('customModeGenerative').onclick();assert.equal($('customGenerativePanel').hidden,false);
$('customMode').value='pair';$('customMain').value='woody';$('customPartner').value='buzz';$('customMode').onchange();assert.equal($('customPartnerLabel').hidden,false);assert($('customGenerate').textContent.includes('根据背景'));assert.equal($('customGenerationHint').hidden,false);
$('customMode').value='solo';$('customMain').value='woody';$('customPurpose').value='content';$('customMode').onchange();assert.equal($('customPartnerLabel').hidden,true);assert.equal(C.data.timing_mode,undefined);assert(C.data.lines.every(l=>l.sync_group===undefined && l.start_offset_ms===undefined));assert.equal($('customGenerationHint').hidden,false);assert($('customGenerationHint').textContent.includes('单角色'));
$('customImportAudio').onclick();assert.equal($('customGenerativePanel').hidden,true);
$('customTitle').value='自定义系列';$('customImportAudioFiles').files=[{name:'01_胡迪测试.mp3',size:1024},{name:'02_胡迪测试2.mp3',size:2048}];await $('customImportAudioFiles').onchange();assert.equal(uploadCalls,2);assert.equal(C.group,'grp-1');assert.equal(C.importedWorks.length,2);assert(!requests.includes('api/custom'));assert.equal($('customGenerativePanel').hidden,true);assert.equal($('customBatchBar').hidden,false);assert.equal($('customBatchPrepare').hidden,false);assert.equal($('customBatchPublish').hidden,false);
$('customImport').onclick();assert.equal($('customGenerativePanel').hidden,true);
const importedButton={disabled:true};const importedRow={dataset:{workId:'check-unlock'},querySelectorAll:()=>[importedButton]};
const originalQuery=document.querySelectorAll;document.querySelectorAll=selector=>selector==='#customWorks [data-work-id]'?[importedRow]:[];
C.importedWorks=[{id:'check-unlock',status:'draft'}];syncImportedControls(false);assert.equal(importedButton.disabled,false);
C.importedWorks[0].status='publishing';syncImportedControls(false);assert.equal(importedButton.disabled,true);
C.importedWorks[0].status='ready';syncImportedControls(false);assert.equal(importedButton.disabled,false);
syncImportedControls(true);assert.equal(importedButton.disabled,true);document.querySelectorAll=originalQuery;

})().catch(e=>{console.error(e);process.exitCode=1;});
'''
  subprocess.run(['node','-e',code],check=True)
