"""Execute real release-card actions for active/disabled records and failures."""
import subprocess,unittest
from studio.core import ROOT

class ReleaseActionsUITests(unittest.TestCase):
 def test_republish_active_disabled_and_busy_failure(self):
  source=(ROOT/'web/app.js').read_text()
  actions=source[source.index('function releaseActions('):source.index('function drawReleases(')]
  code=r'''
const assert=require('node:assert/strict');
function el(tag,text,cls){return {tag,textContent:text,className:cls,disabled:false,children:[],append(...nodes){this.children.push(...nodes);}};}
const confirm=()=>true;const S={publication:{}},requests=[],notices=[];let refreshes=0,fail=false,pending=null;
async function api(path,body){requests.push({path,body});if(pending)await pending;if(fail)throw Error('服务不可用');return {version:50134,content_id:'cp-new'};}
function toast(message){notices.push(message);}
async function refreshReleases(){refreshes++;}
function editRelease(){}async function openCustomWork(){}
'''+actions+r'''
(async()=>{
 const item={version:50133,script_id:1,enabled:true,creation_mode:'custom',custom_work_id:'work'};
 let card=releaseActions(item);assert.deepEqual(card.children.map(n=>n.textContent),['重新发布','下架内容','打开自定义草稿','删除内容']);
 let unblock;pending=new Promise(resolve=>unblock=resolve);
 const submitted=card.children[0].onclick();assert(card.children[0].disabled && card.children[1].disabled);
 unblock();await submitted;pending=null;
 assert.deepEqual(requests[0],{path:'api/releases/republish',body:{version:50133,script_id:1}});assert.equal(refreshes,1);assert.equal(S.publication,null);assert(notices.at(-1).includes('v50134'));
 await card.children[1].onclick();assert.equal(requests[1].body.enabled,false);
 item.enabled=false;card=releaseActions(item);assert.deepEqual(card.children.map(n=>n.textContent),['重新发布','上架内容','打开自定义草稿','删除内容']);
 await card.children[0].onclick();assert.equal(requests[2].path,'api/releases/republish');
 fail=true;const before=refreshes;await card.children[0].onclick();assert.equal(refreshes,before);assert.equal(card.children[0].disabled,false);assert.equal(notices.at(-1),'服务不可用');
})().catch(e=>{console.error(e);process.exitCode=1;});
'''
  subprocess.run(['node','-e',code],check=True)
