'use strict';
const $=id=>document.getElementById(id);
const S={catalog:null,role:'buzz',source:null,partner:'woody',card:null,draft:null,dirty:false,busy:false,tab:'dialogue'};
const emotionNames={"neutral":"自然","sad":"悲伤","amazed":"惊叹","deep and loud shouting":"低沉呐喊","trembling":"颤抖","angry":"愤怒","excited":"兴奋","sarcastic":"讥讽","curious":"好奇","like dracula":"吸血鬼腔调","bored":"无聊","tired":"疲倦","scornful":"轻蔑","shouting":"大喊","asmr":"ASMR 轻声","panicked":"惊慌","mischievously":"俏皮","empathetic":"共情","whispers":"耳语","reluctantly":"不情愿","crying":"哭泣","serious":"认真","very slowly":"非常缓慢","very fast":"非常快速"};
function emotionLabel(value){const label=S.catalog?.emotion_labels?.[value];return typeof label==='string'&&label.trim()?label:(emotionNames[value]||value||'自然');}
function el(tag,text,cls){const node=document.createElement(tag);if(text!==undefined)node.textContent=text;if(cls)node.className=cls;return node;}
function toast(message){$('toast').textContent=message;$('toast').hidden=false;clearTimeout(toast.timer);toast.timer=setTimeout(()=>$('toast').hidden=true,5500);}
async function api(path,body){const r=await fetch(path,{method:body===undefined?'GET':'POST',headers:body===undefined?{}:{'Content-Type':'application/json','X-Studio-Request':'1'},body:body===undefined?undefined:JSON.stringify(body)});const result=await r.json();if(!r.ok){if(r.status===401){if($('roleSettings').open)$('roleSettings').close();if($('audioPromptDialog').open)$('audioPromptDialog').close();if($('batchDialog')?.open)$('batchDialog').close();$('workspace').hidden=true;$('loginPanel').hidden=false;}const error=Error(result.error||'请求失败');error.details=result.errors||[];throw error;}return result;}
const role=id=>S.catalog.roles.find(r=>r.id===id);
const query=()=>new URLSearchParams({source:S.source,partner:S.partner});
function dirty(){S.generationError=null;S.publication=null;S.dirty=true;$('saveState').textContent='有未保存修改';publicationGate();}
function canLeave(){return !S.dirty||window.confirm('当前修改尚未保存，确定切换并放弃这些修改吗？');}
function setBusy(b,mode="dialogue"){S.busy=b;document.querySelectorAll('#workspace button,#workspace input,#workspace textarea,#workspace select').forEach(n=>n.disabled=b);$('generate').textContent=b&&mode==='dialogue'?'正在生成，请稍候…':'✦ 生成当前 CP 对白';if(!b)generationGate();}
function generationGate(){if(!S.card)return;const reason=S.card.issue|| (S.card.music_only?'纯音乐请手动编写或导入音乐结束后的续演':!S.card.transcript?'先录入并保存原厂台词':!S.catalog.qwen_configured?'Qwen 尚未配置':null);$('generate').disabled=S.busy||!!reason;$('generationHint').textContent=S.generationError||reason||'生成对白后，逐句合成音频再发布。';refreshSpeechButtons();publicationGate();}
function drawRoles(){const root=$('roles');root.replaceChildren();for(const r of S.catalog.roles){const b=el('button',undefined,'role-card'+(S.role===r.id?' selected':''));b.append(el('span',r.icon,'icon'),el('span',r.short_name));b.onclick=async()=>{if(S.busy||!canLeave())return;S.role=r.id;S.dirty=false;const first=S.catalog.sources.find(a=>a.role_id===r.id);S.source=first?.id||null;if(S.partner===r.id)S.partner=S.catalog.roles.find(p=>p.id!==r.id).id;await loadWorkspace();};root.append(b);}}
function drawList(){const list=$('nativeList');list.replaceChildren();const all=S.catalog.sources.filter(a=>a.role_id===S.role);const term=$('search').value.trim().toLowerCase();$('audioCount').textContent=`${all.length} 段原声`;
 for(const a of all.filter(a=>`${a.title} ${a.action_name} ${a.transcript}`.toLowerCase().includes(term))){const b=el('button',undefined,'native-item'+(a.id===S.source?' selected':''));const row=el('span',undefined,'row');row.append(el('strong',a.action_name),el('span',a.audio_duration_ms?`${(a.audio_duration_ms/1000).toFixed(1)}s`:'待核对','small'));b.append(row,el('span',a.music_only?'♫ 纯音乐 · 结束后续演':a.transcript||'待人工录入原声台词','snippet'));b.title=a.title;b.onclick=async()=>{if(S.busy||!canLeave())return;S.source=a.id;S.dirty=false;await loadWorkspace();};list.append(b);}
 if(!list.childNodes.length)list.append(el('p','没有匹配的原声','muted'));
}
function drawPartners(){const root=$('partners');root.replaceChildren();for(const r of S.catalog.roles.filter(r=>r.id!==S.role)){const b=el('button',`${r.icon} ${r.short_name}`,'partner-chip'+(r.id===S.partner?' selected':''));b.onclick=async()=>{if(S.busy||r.id===S.partner||!canLeave())return;S.partner=r.id;S.dirty=false;await loadWorkspace();};root.append(b);}const p=role(S.partner);$('pairLabel').textContent=`${role(S.role).short_name} × ${p.short_name}`;$('pairHint').textContent='';}
function drawDraft(){document.querySelectorAll('.speech-player audio').forEach(a=>a.pause());const d=S.draft;$('instructions').value=d.instructions;const root=$('lines');root.replaceChildren();d.lines.forEach((line,i)=>{const r=role(line.speaker_id);const box=el('div',undefined,'line-card');box.append(el('span',String(i+1).padStart(2,'0'),'line-index'));const body=el('div');const head=el('div',undefined,'line-heading');head.append(el('span',r.icon),el('span',r.short_name+(i===3?' · 主角收场':'')));const count=el('span',`${line.text.length}/140`,'count');head.append(count);const select=el('select');select.setAttribute('aria-label',`第${i+1}句语气`);for(const emotion of S.catalog.emotions){const option=el('option',emotionLabel(emotion));option.value=emotion;select.append(option);}select.value=line.emotion;select.onchange=()=>{if(tagged.value){const first=tagged.value.match(/^\[([^\]]+)\]/);if(first&&S.catalog.emotions.includes(first[1]))tagged.value=tagged.value.slice(first[0].length);if(select.value!=='neutral')tagged.value='['+select.value+']'+tagged.value;}dirty();body.querySelector('.speech-player')?.replaceChildren();};const area=el('textarea');area.rows=2;area.maxLength=140;area.value=line.text;area.placeholder=`${r.short_name}的第${i+1}句台词；可以手动编写，或点击下方生成`;area.setAttribute('aria-label',`第${i+1}句${r.short_name}台词`);area.oninput=()=>{count.textContent=`${area.value.length}/140`;dirty();body.querySelector('.speech-player')?.replaceChildren();refreshSpeechButtons();};head.append(select);body.append(head,area);const expression=el('details',undefined,'qwen-expression');expression.hidden=$('ttsModel').value!=='qwen-audio-3.1-tts-flash';expression.append(el('summary','Qwen 情绪与拟声标签'));const tagged=el('textarea');tagged.className='qwen-markup';tagged.rows=3;tagged.maxLength=1000;tagged.value=line.qwen_tts_text||'';tagged.placeholder='生成对白时自动填写；也可插入 [serious]、[giggles] 等标签。去除标签后需与上方台词一致。';tagged.setAttribute('aria-label',`第${i+1}句 Qwen 语音表现`);tagged.oninput=()=>{dirty();body.querySelector('.speech-player')?.replaceChildren();};const palette=el('select');palette.setAttribute('aria-label',`第${i+1}句插入语音标签`);const hint=el('option','插入情绪／拟声标签…');hint.value='';palette.append(hint);for(const [title,values,labels] of [['情绪与风格',S.catalog.emotions.filter(e=>e!=='neutral'),S.catalog.emotion_labels],['拟声',S.catalog.rich_tags||[],S.catalog.rich_labels]]){const group=el('optgroup');group.label=title;for(const value of values){const option=el('option',`${labels?.[value]||value} [${value}]`);option.value=value;group.append(option);}palette.append(group);}palette.onchange=()=>{if(!palette.value)return;if(!tagged.value){tagged.value=area.value;tagged.setSelectionRange(0,0);}tagged.setRangeText('['+palette.value+']',tagged.selectionStart,tagged.selectionStart,'end');palette.value='';tagged.dispatchEvent(new Event('input'));tagged.focus();};expression.append(tagged,palette,el('p','仅 Qwen 3.1 TTS 使用；行内标签优先于默认语气，修改台词后请重新编排。','micro'));body.append(expression);area.addEventListener('input',()=>{tagged.value='';});const actions=el('div',undefined,'line-actions');const synth=el('button','合成试听','button secondary speech-button');synth.dataset.index=i+1;synth.onclick=()=>synthesizeLine(i+1);const promptButton=el('button','音频 Prompt','button secondary audio-prompt-button');promptButton.dataset.index=i+1;promptButton.onclick=()=>openAudioPrompt(i+1);actions.append(synth,promptButton,el('span',`${r.short_name}专属音色`,'micro voice-label'));body.append(actions,el('div',undefined,'speech-player'));box.append(body);root.append(box);});timingEditor(root,d,()=>dirty(),()=>{if(S.dirty)throw Error('请先保存修改并确认音频就绪');return [...root.querySelectorAll('audio')].map(a=>a.src);});$('saveState').textContent=d.revision?`已保存 · 版本 ${d.revision}`:'尚未保存';}
function drawCard(){const c=S.card;$('sourceTitle').textContent=`${role(S.role).short_name} · ${c.action_name}`;$('sourceQuote').textContent=c.music_only?'这段素材为纯音乐，可手动编写或导入音乐结束后的四句续演。':c.transcript||'还没有这段原声的文字记录。请试听音频，在「角色设置 → 原声剧情卡」中人工录入后再生成。';$('sourceBadge').textContent=c.music_only?'原声舞曲':c.transcript?'原厂台词':'待录入台词';const url='media/'+c.id;if($('originalAudio').getAttribute('src')!==url){$('originalAudio').pause();$('originalAudio').src=url;}$('originalAudio').hidden=!c.audio_file;$('sourceMeta').textContent=`${c.audio_duration_ms?`原音频 ${(c.audio_duration_ms/1000).toFixed(2)} 秒`:'音频待核对'} · ${c.action_duration_ms?`原动作 ${(c.action_duration_ms/1000).toFixed(2)} 秒 · `:''}${c.cp_saved??S.catalog.sources.find(a=>a.id===S.source)?.cp_saved??0}/5 个 CP 已保存`;
 $('cardTitle').value=c.title;$('cardTranscript').value=c.transcript;$('cardTranscript').readOnly=c.transcript_locked;$('transcriptLabel').textContent=c.transcript_locked?'原厂台词 · 只读':'原厂台词 · 试听后人工录入';$('cardMainline').value=c.mainline;$('cardNotes').value=c.notes;
 const profiles=$('profiles');profiles.replaceChildren();for(const r of [role(S.role),role(S.partner)]){const box=el('div',undefined,'profile');box.append(el('strong',`${r.icon} ${r.short_name}`),el('span',r.profile));profiles.append(box);}$('systemPrompt').textContent=S.catalog.system_prompt;
}
function tab(name){S.tab=name;for(const n of ['dialogue','history'])$(n+'Tab').hidden=n!==name;document.querySelectorAll('[data-tab]').forEach(b=>b.classList.toggle('active',b.dataset.tab===name));if(name==='history')loadHistory().catch(e=>toast(e.message));}
async function loadWorkspace(){if(!S.source)return;try{const data=await api('api/workspace?'+query());S.publication=null;S.card=data.card;S.draft=data.draft;S.dirty=false;drawRoles();drawList();drawPartners();drawModels();drawCard();drawDraft();generationGate();await loadSpeech();if(S.tab==='history')await loadHistory();}catch(e){toast(e.message);}}
async function init(){const data=await api('api/catalog');S.catalog=data;S.source=data.sources.find(a=>a.role_id===S.role)?.id;$('modelStatus').textContent=`${data.model} · ${data.qwen_configured?'已配置':'待配置'}`;$('loginPanel').hidden=true;$('workspace').hidden=false;await loadWorkspace();initReleaseFilters();if(location.hash==='#custom'&&typeof openCustom==='function')await openCustom();else if(location.hash==='#releases')showStudioView(true);}
function collectDraft(){const rows=[...$('lines').querySelectorAll('.line-card')];return {title:S.draft.title||'',premise:S.draft.premise||'',instructions:$('instructions').value,...timingFields(S.draft),lines:rows.map((n,i)=>({speaker_id:S.draft.lines[i].speaker_id,...timingLine(S.draft,S.draft.lines[i]),emotion:n.querySelector('select').value,text:n.querySelector('textarea').value,...(n.querySelector('.qwen-markup')?.value?{qwen_tts_text:n.querySelector('.qwen-markup').value}:{})}))};}
async function save(){const card={title:$('cardTitle').value,transcript:$('cardTranscript').value,mainline:$('cardMainline').value,notes:$('cardNotes').value};const draft=collectDraft();const old={title:S.card.title,transcript:S.card.transcript,mainline:S.card.mainline,notes:S.card.notes};if(JSON.stringify(card)!==JSON.stringify(old)){S.card=(await api('api/card',{source:S.source,revision:S.card.revision,data:card})).card;Object.assign(S.catalog.sources.find(a=>a.id===S.source),S.card);}
 const data=await api('api/draft',{source:S.source,partner:S.partner,revision:S.draft.revision,data:draft});S.draft=data.draft;S.card=(await api('api/workspace?'+query())).card;Object.assign(S.catalog.sources.find(a=>a.id===S.source),S.card);S.dirty=false;timingEditor($('lines'),S.draft,()=>dirty(),()=>{if(S.dirty)throw Error('请先保存修改并确认音频就绪');return [...$('lines').querySelectorAll('audio')].map(a=>a.src);});$('saveState').textContent=`已保存 · 版本 ${S.draft.revision}`;drawCard();drawList();generationGate();return S.draft;}
function uuid(){const bytes=crypto.getRandomValues(new Uint8Array(16));bytes[6]=(bytes[6]&15)|64;bytes[8]=(bytes[8]&63)|128;const h=[...bytes].map(v=>v.toString(16).padStart(2,'0')).join('');return `${h.slice(0,8)}-${h.slice(8,12)}-${h.slice(12,16)}-${h.slice(16,20)}-${h.slice(20)}`;}
async function generate(){
 if(S.busy)return;S.generationError=null;setBusy(true);let stage='保存创作要求与草稿';
 try{
  // A saved draft can be regenerated directly; audio readiness is only a publication condition.
  if(S.dirty||!S.draft.revision)await save();
  stage='生成对白';$('generationHint').textContent='正在请求对白模型，旧稿音频不会阻止生成…';
  const result=await api('api/generate',{source:S.source,partner:S.partner,revision:S.draft.revision,card_revision:S.card.revision,request_id:uuid(),model:$('llmModel').value,mode:'new'});
  if(result.detached){toast('稿件已变化，生成结果保留在历史记录，请手动载入。');tab('history');}
  else if(result.duplicate){toast('该请求已处理，请查看历史记录。');}
  else{
   S.draft=result.draft;S.dirty=false;S.publication=null;drawDraft();tab('dialogue');
   toast(result.creative_intent==='follow_design'?'已按你的设计生成并保存四句续演，可继续修改。':'当前 CP 的四句续演已生成并保存，可继续修改。');
   // Preview/publication checks must not turn a successful text generation into a failure.
   try{await loadSpeech();}catch(e){$('publicationStatus').textContent='对白已保存；音频状态暂不可用：'+e.message;}
  }
 }catch(e){S.generationError=stage+'失败：'+e.message;toast(S.generationError);}
 finally{setBusy(false);}
}
async function loadHistory(){const data=await api('api/history?'+query());const root=$('historyList');root.replaceChildren();if(!data.revisions.length&&!data.jobs.length){root.append(el('p','这里还没有历史。可以手动编写保存，或点击生成。','muted'));return;}for(const v of data.revisions){const box=el('div',undefined,'history-item');const text=el('div');text.append(el('strong',`版本 ${v.revision} · ${v.origin==='qwen'?'Qwen 生成':'手动保存'}`),el('small',`${new Date(v.created*1000).toLocaleString('zh-CN')} · ${v.data.title||'未命名对白'}`));const b=el('button','载入编辑','button secondary');b.onclick=()=>restore(v.data);box.append(text,b);root.append(box);}if(data.jobs.length)root.append(el('h3','生成请求记录（含未覆盖的结果）'));for(const j of data.jobs){const box=el('div',undefined,'history-item');const text=el('div');text.append(el('strong',(j.status==='completed'?'生成完成':j.status==='failed'?'生成失败':'正在生成')+' · '+(j.creative_intent==='follow_design'?'按用户设计改编':j.generation_mode==='new'?'另写一版':j.generation_mode==='polish'?'润色当前稿':'旧版生成')),el('small',`${new Date(j.created*1000).toLocaleString('zh-CN')} · ${j.model||''} · ${j.error||j.id.slice(0,8)}`));box.append(text);if(j.result){const b=el('button','载入结果','button secondary');b.onclick=()=>restore(j.result);box.append(b);}root.append(box);}}
function restore(data){if(!canLeave())return;S.draft={...data,revision:S.draft.revision};drawDraft();dirty();refreshSpeechButtons();tab('dialogue');toast('已载入到编辑区；点击保存后才会替换当前稿件。');}
$('loginForm').onsubmit=async event=>{event.preventDefault();$('loginError').textContent='';const b=event.target.querySelector('button');b.disabled=true;try{await window.StudioLogin.login();$('accessCode').value='';await init();}catch(e){$('loginError').textContent=e.message;}finally{b.disabled=false;}};
$('search').oninput=()=>{if(S.catalog)drawList();};
for(const id of ['instructions','cardTitle','cardTranscript','cardMainline','cardNotes'])$(id).oninput=dirty;
for(const b of document.querySelectorAll('[data-tab]'))b.onclick=()=>tab(b.dataset.tab);
$('save').onclick=async()=>{if(S.busy)return;setBusy(true);try{await save();await loadSpeech();toast('剧情卡和当前 CP 草稿已保存。');}catch(e){toast(e.message);}finally{setBusy(false);}};
$('generate').onclick=generate;
$('export').onclick=async()=>{try{if(S.dirty)await save();const q=query();q.set('model',$('ttsModel').value);q.set('rate',$('ttsRate').value);q.set('prompt_model',$('llmModel').value);const data=await api('api/export?'+q);const blob=new Blob([JSON.stringify(data,null,2)],{type:'application/json'});const url=URL.createObjectURL(blob);const a=el('a');a.href=url;a.download=`${S.source}-${S.partner}.json`;a.click();URL.revokeObjectURL(url);}catch(e){toast(e.message);}};
$('logout').onclick=async()=>{if(!canLeave())return;try{await api('api/logout',{});location.reload();}catch(e){toast(e.message);}};
window.addEventListener('beforeunload',e=>{if(S.dirty||S.busy){e.preventDefault();e.returnValue='';}});
init().catch(e=>{if(!e.message.includes('访问码'))$('loginError').textContent=e.message;});

function preference(key,value){try{if(value!==undefined)localStorage.setItem(key,value);return localStorage.getItem(key);}catch{return null;}}
function drawModels(){
 const llm=$('llmModel');const selected=llm.value||preference('studio-llm')||S.catalog.model;llm.replaceChildren();
 for(const m of S.catalog.llm_models){const o=el('option',m.name);o.value=m.id;llm.append(o);}llm.value=[...llm.options].some(o=>o.value===selected)?selected:S.catalog.llm_models[0].id;
 const tts=$('ttsModel');const chosen=tts.value||preference('studio-tts')||'seed-audio-1.5';tts.replaceChildren();
 for(const m of S.catalog.tts_models){const supported=m.role_ids.includes(S.role)&&m.role_ids.includes(S.partner);const o=el('option',m.name+(supported?'':' · 当前 CP 音色未齐'));o.value=m.id;o.disabled=!supported;tts.append(o);}
 const valid=[...tts.options].filter(o=>!o.disabled);tts.value=valid.some(o=>o.value===chosen)?chosen:valid[0]?.value||'';
 $('voiceHint').textContent=isVolc()?`火山音频使用角色原声参考，默认加入贴合对白的氛围音效；Prompt 可通过每句旁的按钮修改。`:`语音自动绑定${role(S.role).short_name}和${role(S.partner).short_name}的专属音色。CosyVoice 使用角色音色；Qwen 3.1 还可使用台词语气。`;
 $('modelStatus').textContent=`${llm.value} · ${S.catalog.qwen_configured?'已配置':'待配置'}`;
}
function isVolc(){return ['seed-audio-1.0','seed-audio-1.5'].includes($('ttsModel').value);}
function refreshSpeechButtons(){for(const button of document.querySelectorAll('.speech-button,.audio-prompt-button')){const card=button.closest('.line-card');button.disabled=S.busy||!(isVolc()?S.catalog?.volc_configured:S.catalog?.qwen_configured)||!$('ttsModel').value||!card.querySelector('textarea').value.trim();if(button.classList.contains('audio-prompt-button'))button.hidden=!isVolc();}document.querySelectorAll('.qwen-expression').forEach(n=>n.hidden=$('ttsModel').value!=='qwen-audio-3.1-tts-flash');document.querySelectorAll('.voice-label').forEach((n,i)=>n.textContent=role(S.draft.lines[i].speaker_id).short_name+(isVolc()?'原声参考':'专属音色'));}
function showSpeech(index,info){const box=$('lines').children[index-1]?.querySelector('.speech-player');if(!box)return;box.replaceChildren();if(!info)return;const audio=el('audio');audio.controls=true;audio.preload='none';audio.src=info.url;const meta=el('div',undefined,'speech-meta');const link=el('a','下载 MP3');link.href=info.url;link.download=`${S.source}-${S.partner}-${index}.mp3`;meta.append(el('span',`${role(info.speaker_id).short_name} · ${(info.duration_ms/1000).toFixed(1)} 秒 · ${info.rate}×`),link);box.append(audio,meta);}
async function loadSpeech(){if(!S.source||!$('ttsModel').value)return;const identity=[S.source,S.partner,$('ttsModel').value,$('ttsRate').value,$('llmModel').value].join('|');const q=new URLSearchParams({source:S.source,partner:S.partner,model:$('ttsModel').value,rate:$('ttsRate').value,prompt_model:$('llmModel').value});const data=await api('api/tts?'+q);if(identity!==[S.source,S.partner,$('ttsModel').value,$('ttsRate').value,$('llmModel').value].join('|'))return;data.lines.forEach((info,i)=>showSpeech(i+1,info));await loadPublication();}
async function synthesizeLine(index){if(S.busy)return;setBusy(true,'tts');const button=$('lines').children[index-1].querySelector('.speech-button');button.textContent='正在合成…';try{await save();const result=await api('api/tts',{source:S.source,partner:S.partner,revision:S.draft.revision,index,model:$('ttsModel').value,rate:Number($('ttsRate').value),prompt_model:$('llmModel').value,request_id:uuid()});showSpeech(index,result);await loadPublication();toast(result.cached?'已复用这句台词的现有音频。':'语音已合成，点击播放器试听。');}catch(e){toast(e.message);}finally{button.textContent='合成试听';setBusy(false);}}
$('llmModel').onchange=()=>{preference('studio-llm',$('llmModel').value);$('modelStatus').textContent=$('llmModel').value+' · 已配置';if(isVolc())loadSpeech().catch(e=>toast(e.message));};
$('ttsModel').onchange=()=>{preference('studio-tts',$('ttsModel').value);$('voiceHint').textContent=isVolc()?'火山音频默认加入氛围音效，角色使用原声参考；可点击每句旁的音频 Prompt 修改。':'音色按角色绑定；Qwen 3.1 支持当前台词语气。';loadSpeech().catch(e=>toast(e.message));refreshSpeechButtons();};
$('ttsRate').onchange=()=>loadSpeech().catch(e=>toast(e.message));

function settingsTab(name){for(const n of ['story','prompt'])$(n+'Tab').hidden=n!==name;document.querySelectorAll('[data-settings-tab]').forEach(b=>b.classList.toggle('active',b.dataset.settingsTab===name));}
$('roleSettingsOpen').onclick=()=>{if(S.busy)return;$('roleSettingsContext').textContent=`${role(S.role).short_name} · ${S.card.action_name} / ${role(S.partner).short_name}`;settingsTab('story');$('roleSettings').showModal();};
for(const id of ['roleSettingsClose','roleSettingsBack'])$(id).onclick=()=>$('roleSettings').close();
for(const button of document.querySelectorAll('[data-settings-tab]'))button.onclick=()=>settingsTab(button.dataset.settingsTab);
$('roleSettingsSave').onclick=async()=>{if(S.busy)return;setBusy(true,'save');try{await save();await loadSpeech();$('roleSettings').close();toast('设置与当前草稿已保存。');}catch(e){toast(e.message);}finally{setBusy(false);}};

async function openAudioPrompt(index){if(S.busy)return;setBusy(true,'save');try{await save();const q=new URLSearchParams({source:S.source,partner:S.partner,index,rate:$('ttsRate').value,prompt_model:$('llmModel').value});const state=await api('api/audio-prompt?'+q);S.audioPrompt={...state,index};$('audioPromptRole').textContent=`第 ${index} 句 · ${role(S.draft.lines[index-1].speaker_id).short_name}`;$('audioPromptText').textContent=S.draft.lines[index-1].text;$('audioPromptValue').value=state.prompt;$('audioPromptStatus').textContent=state.manual?'当前使用自定义 Prompt；保存后用于下一次合成。':'当前使用自动 Prompt；你可以保存修改，或直接返回合成。';$('audioPromptDialog').showModal();}catch(e){toast(e.message);}finally{setBusy(false);}}
$('audioPromptClose').onclick=()=>$('audioPromptDialog').close();
async function saveAudioPrompt(reset=false){if(S.busy||!S.audioPrompt)return;setBusy(true,'save');try{const state=S.audioPrompt;await api('api/audio-prompt',{source:S.source,partner:S.partner,index:state.index,revision:S.draft.revision,context_key:state.context_key,prompt_revision:state.revision,prompt:$('audioPromptValue').value,reset});$('audioPromptDialog').close();await loadSpeech();toast(reset?'已恢复根据对白自动生成 Prompt。':'音频 Prompt 已保存；点击合成试听使用。');}catch(e){toast(e.message);}finally{setBusy(false);}}
$('audioPromptSave').onclick=()=>saveAudioPrompt();$('audioPromptReset').onclick=()=>saveAudioPrompt(true);

function publicationGate(){
 const state=S.publication;const button=$('publish');if(!button)return;
 button.disabled=S.busy||S.dirty||!state?.eligible||state?.latest?.status==='building'||state?.current_published;
 if(S.busy)return;
 button.textContent=state?.current_published?'此稿已入库':'发布到内容平台';
 $('publicationStatus').textContent=S.dirty?'尚未发布：当前修改未保存。可直接点击“生成当前 CP 对白”；发布前再保存并合成音频。':!state?'正在检查发布条件…':state.latest?.status==='building'?'正在发布，请等待完成后刷新查看。':state.current_published?`已发布 · v${(state.published?.version||state.latest?.result?.version)} · 已进入平台内容库，用户端可用状态请在内容发布中心管理`:state.reason|| (state.latest?.status==='failed'?`上次发布失败：${state.latest.error}`:'四句音频已齐全，可发布为独立内容；已有内容继续保留。');
}
async function loadPublication(){
 const identity=[S.source,S.partner,$('ttsModel').value,$('ttsRate').value,$('llmModel').value].join('|');
 const q=new URLSearchParams({source:S.source,partner:S.partner,model:$('ttsModel').value,rate:$('ttsRate').value,prompt_model:$('llmModel').value});
 const state=await api('api/publication?'+q);
 if(identity!==[S.source,S.partner,$('ttsModel').value,$('ttsRate').value,$('llmModel').value].join('|'))return;
 S.publication=state;publicationGate();
}
$('publish').onclick=async()=>{
 if(S.busy)return;setBusy(true,'publish');$('publish').textContent='正在处理音频和动作…';$('publicationStatus').textContent='正在归一化响度、匹配人工动作并发布，请稍候…';
 try{await save();const result=await api('api/publish',{source:S.source,partner:S.partner,revision:S.draft.revision,model:$('ttsModel').value,rate:Number($('ttsRate').value),prompt_model:$('llmModel').value,request_id:uuid()});await loadPublication();toast(`发布成功 · v${result.version}，已进入平台内容库，请在内容发布中心单独上架。`);}
 catch(e){toast(e.message);$('publicationStatus').textContent=e.message;try{await loadPublication();}catch(ignore){}}
 finally{setBusy(false);}
};


// Publishing center reads immutable cloud snapshots; editing stays in the writer.
function initReleaseFilters(){for(const id of ['releaseRole','releasePartner']){const select=$(id);select.replaceChildren(el('option',id==='releaseRole'?'全部角色':'全部伙伴'));select.firstChild.value='';for(const r of S.catalog.roles){const option=el('option',r.short_name);option.value=r.id;select.append(option);}}}
function showStudioView(releases){if(!S.catalog||S.busy)return;$('customStudio').hidden=true;$('customNav').classList.remove('nav-current');$('releaseCenter').hidden=!releases;document.querySelector('.workspace-grid').hidden=releases;document.querySelector('.intro').hidden=releases;$('editorNav').classList.toggle('nav-current',!releases);$('releasesNav').classList.toggle('nav-current',releases);document.querySelectorAll('audio').forEach(a=>a.pause());if(releases){if(location.hash!=='#releases')history.replaceState(null,'','#releases');refreshReleases();}else{if(location.hash==='#releases'||location.hash==='#custom')history.replaceState(null,'','#editor');loadPublication().catch(e=>toast(e.message));}}
async function refreshReleases(){const button=$('releasesRefresh');button.disabled=true;$('releaseNotice').textContent='正在读取服务器内容…';try{S.releases=await api('api/releases');drawReleases();}catch(e){$('releaseNotice').textContent=e.message;toast(e.message);}finally{button.disabled=false;}}
function releasePair(item){if(item.channel==='audiobook'){const names=(item.target_roles&&item.target_roles.length?item.target_roles:[item.main_role||'woody']).map(r=>role(r)?.short_name||r).join('、');return `${names} · 有声读物`;}if(item.partner==='solo')return `${role(item.main_role||item.source.split('-')[0])?.short_name||'单角色'} · ${item.source} · 原声单人续演`;if(item.creation_mode==='custom')return `${role(item.main_role)?.short_name||item.main_role}${item.partner?' × '+(role(item.partner)?.short_name||item.partner):' · 单角色'} · ${item.purpose==='greeting'?'伙伴打招呼':'自定义'}`;const main=item.source.split('-')[0];return `${role(main)?.short_name||main} · ${item.source.match(/action-(\d+)/)?.[1]?'Action'+Number(item.source.match(/action-(\d+)/)[1]):item.source} × ${role(item.partner)?.short_name||item.partner}`;}
async function editRelease(item){if(S.busy||!canLeave())return;S.source=item.source;S.role=item.source.split('-')[0];S.partner=item.partner;S.dirty=false;showStudioView(false);await loadWorkspace();window.scrollTo({top:0,behavior:'smooth'});}
function releaseActions(item){
 const actions=el('div',undefined,'release-actions'),buttons=[];
 const channel=item.channel||'peer';
 const identity=()=>channel==='peer'?{version:item.version,script_id:item.script_id}:{channel,content_id:item.content_id};
 const button=(text,run,primary=false)=>{const n=el('button',text,'button '+(primary?'primary':'secondary'));n.type='button';n.onclick=run;buttons.push(n);actions.append(n);return n;};
 async function submit(operation){
  if(operation==='delete'&&!confirm(`删除“${item.title||item.content_id}”？删除后将从发布中心和 App 列表移除；正在播放的内容可正常完成。`))return;
  buttons.forEach(n=>n.disabled=true);
  try{
   const body={...identity(),...(operation==='state'?{enabled:!item.enabled}:{})};
   const result=await api('api/releases/'+operation,body);S.publication=null;
   toast(operation==='delete'?'内容已删除':operation==='state'?(item.enabled?'已下架；正在播放的内容可正常完成。':'已上架'):result.version?`已重新发布为 v${result.version}，内容 ID 已更新，音频与动作已复用。`:'已重新发布，音频与动作已复用。');
   await refreshReleases();
  }catch(e){toast(e.message);}finally{buttons.forEach(n=>n.disabled=false);}
 }
 button(channel==='peer'?'重新发布':'重新发布此版本',()=>submit('republish'),true);
 button(item.enabled?'下架内容':'上架内容',()=>submit('state'));
 button('修改标题',async()=>{
  const next=prompt('请输入新的内容标题（1～100 字）：',item.title||'');
  if(next===null)return;
  const trimmed=next.trim();
  if(!trimmed||trimmed.length>100){toast('标题须为 1～100 个字符');return;}
  if(trimmed===(item.title||'').trim())return;
  buttons.forEach(n=>n.disabled=true);
  try{
   await api('api/releases/title',{...identity(),title:trimmed});
   toast('标题已更新');
   await refreshReleases();
  }catch(e){toast(e.message);}finally{buttons.forEach(n=>n.disabled=false);}
 });
 if(channel==='app_free'){
  const isBeta=item.visibility==='beta';
  async function changeVisibility(targetVis){
   let visibleSns=[];
   if(targetVis==='beta'){
    let defSn=(item.visible_sns||[]).join(',');
    if(!defSn){
     try{const dev=await api('api/debug/devices');defSn=(dev.devices||[]).map(d=>d.sn).filter(Boolean).join(',');}catch(_){}
    }
    const input=prompt('请输入允许内测可见的设备 SN（多个用逗号分隔；留空将自动使用当前账号已绑定的调试设备 SN）：',defSn);
    if(input===null)return;
    visibleSns=input.split(/[,\s;]+/).map(s=>s.trim().toUpperCase()).filter(Boolean);
   }else{
    if(!confirm(`确认将“${item.title||item.content_id}”切换为【全网发布】？切换后所有用户均可在 App 中看到此内容。`))return;
   }
   buttons.forEach(n=>n.disabled=true);
   try{
    const res=await api('api/releases/visibility',{channel:'app_free',content_id:item.content_id,visibility:targetVis,visible_sns:visibleSns});
    toast(res.visibility==='beta'?`已设为 SN 隔离（仅 ${(res.visible_sns||[]).join(',')} 可见）`:'已切换为全网发布（所有用户可见）');
    await refreshReleases();
   }catch(e){toast(e.message);}finally{buttons.forEach(n=>n.disabled=false);}
  }
  if(isBeta){
   button('改为全网发布',()=>changeVisibility('public'));
   button('修改隔离 SN',()=>changeVisibility('beta'));
  }else{
   button('设为 SN 隔离',()=>changeVisibility('beta'));
  }
 }
 if(item.has_prepared_update){
  button('发布最新动作',async()=>{
   buttons.forEach(n=>n.disabled=true);
   try{
    let w=await api('api/custom/publish',{id:item.custom_work_id,revision:item.work_revision});
    for(let i=0;i<90&&w.status==='publishing';i++){await new Promise(resolve=>setTimeout(resolve,1000));w=await api('api/custom/detail?id='+encodeURIComponent(item.custom_work_id));}
    if(w.error||w.status!=='published')throw Error(w.error||'发布仍在处理中，请稍后刷新');
    toast('最新动作已发布，旧版本已下架');await refreshReleases();
   }catch(e){toast(e.message);}finally{buttons.forEach(n=>n.disabled=false);}
  },true);
 }
 if(item.creation_mode!=='custom'&&channel==='peer'&&item.partner!=='solo')button('编辑此 CP 新稿',()=>editRelease(item));
 else if(item.custom_work_id)button('打开自定义草稿',()=>openCustomWork(item.custom_work_id).catch(e=>toast(e.message)));
 if(channel==='app_free'&&/^(ab|pd)_[a-f0-9]{32}$/.test(item.content_id)){
  button(item.performance_mode==='pair'?'编辑双人动作轨道':'编辑动作轨道',()=>{location.href='content-motion.html?content_id='+encodeURIComponent(item.content_id);});
 }
 if((channel==='peer'&&item.performance_mode==='solo')||channel==='audiobook'){
  button('编辑动作轨道',()=>{location.href='servo-debug.html?content_id='+encodeURIComponent(item.content_id)+'&doll_id='+encodeURIComponent(role(item.main_role)?.doll_id||'');});
 }
 button('删除内容',()=>submit('delete'));
 return actions;
}
function drawReleases(){
 const data=S.releases;if(!data)return;const contents=data.contents||[];const drafts=data.drafts||[];const ready=drafts.filter(d=>d.complete).length;const active=contents.filter(c=>c.enabled).length;
 const stats=$('releaseStats');stats.replaceChildren();for(const [n,label] of [[active,'已上架内容'],[contents.length,'已发布版本'],[ready,'当前完整草稿']]){const box=el('div');box.append(el('strong',String(n)),el('span',label));stats.append(box);}
 const state=$('releaseState').value,main=$('releaseRole').value,partner=$('releasePartner').value,term=$('releaseSearch').value.trim().toLowerCase();
 let items=state==='drafts'?drafts:state==='failed'?(data.attempts||[]).filter(a=>a.status==='failed'):contents.filter(c=>state==='all'||(state==='enabled'?c.enabled:!c.enabled));
 items=items.filter(c=>(!$('releaseMode').value||($('releaseMode').value==='audiobook'?c.channel==='audiobook':$('releaseMode').value==='app_free'?c.channel==='app_free':$('releaseMode').value==='native-solo'?(c.channel||'peer')==='peer'&&c.creation_mode!=='custom'&&c.performance_mode==='solo':$('releaseMode').value==='native'?(c.channel||'peer')==='peer'&&c.creation_mode!=='custom':c.creation_mode==='custom'&&($('releaseMode').value==='greeting'?c.purpose==='greeting':c.purpose!=='greeting'&&c.performance_mode===$('releaseMode').value)))&&(!main||c.main_role===main||c.source.startsWith(main+'-')||(Array.isArray(c.target_roles)&&c.target_roles.includes(main)))&&(!partner||c.partner===partner)&&(!term||JSON.stringify([c.source,c.title,c.lines,c.data,c.error]).toLowerCase().includes(term)));
 $('releaseNotice').textContent=`共 ${items.length} 条`+(data.errors?.length?` ${data.errors.length} 个异常素材包未列入，请联系维护人员检查。`:'');
 if(data.warnings?.length)$('releaseNotice').textContent+=' · '+data.warnings.join('；');
 const list=$('releaseList');list.replaceChildren();if(!items.length){list.append(el('p',state==='drafts'?'还没有符合条件的草稿。返回对白创作保存或生成即可。':'暂无符合条件的内容。','release-empty'));return;}
 for(const item of items){const box=el('article',undefined,'release-card');const head=el('div',undefined,'release-card-head');const heading=el('div');heading.append(el('h3',item.title||item.data?.title||releasePair(item)),el('p',releasePair(item),'micro'));
 const badgeWrap=el('div',undefined,'release-actions');
 const badge=el('span',state==='drafts'?(item.complete?'文案完整 · 待合成发布':'草稿待完善'):state==='failed'?'发布失败':item.enabled?((item.channel||'peer')==='peer'?'已上架推荐':'已上架'):'未上架／已下架','badge'+(item.enabled?' release-live':''));
 badgeWrap.append(badge);
 if(state!=='drafts'&&state!=='failed'&&item.channel==='app_free'){
  const isBeta=item.visibility==='beta';
  const visBadge=el('span',isBeta?`🔒 SN 隔离 (${(item.visible_sns||[]).join(',')})`:'🌐 全网发布','badge');
  if(isBeta){visBadge.style.background='#fef3c7';visBadge.style.color='#92400e';visBadge.style.borderColor='#f59e0b';}
  badgeWrap.append(visBadge);
 }
 head.append(heading,badgeWrap);box.append(head);
 if(state==='drafts'){box.append(el('p',item.data.lines?.find(l=>l.text)?.text||'暂无台词','release-summary'));const b=el('button','打开草稿','button secondary');b.onclick=()=>item.custom_work_id?openCustomWork(item.custom_work_id).catch(e=>toast(e.message)):editRelease(item);box.append(b);}
 else if(state==='failed'){box.append(el('p',item.error||'发布未完成','error'));const b=el('button','返回编辑','button secondary');b.onclick=()=>item.custom_work_id?openCustomWork(item.custom_work_id).catch(e=>toast(e.message)):editRelease(item);box.append(b);}
 else{
  const meta=el('div',undefined,'release-meta');meta.append(el('p',`${item.channel==='app_free'?'App 免费内容':item.channel==='audiobook'?'有声读物':'v'+item.version} · ${item.motion_algorithm||item.model||'历史音频'} · ${(item.published_at||item.created)?new Date((item.published_at||item.created)*1000).toLocaleString('zh-CN'):'历史发布时间未记录'}`,'micro'),el('p',item.content_id,'content-identity'));box.append(meta);
  const details=el('details');details.append(el('summary','查看台词、试听与动作'));if((item.channel||'peer')==='peer'&&item.creation_mode!=='custom')details.append(el('blockquote',item.original_text||'原声台词未记录'));
  const original=el('audio');original.controls=true;original.preload='none';original.src='media/'+item.source;original.setAttribute('aria-label','原声试听');if((item.channel||'peer')==='peer'&&item.creation_mode!=='custom')details.append(original);
  if(item.audio_url){const audio=el('audio');audio.controls=true;audio.preload='none';audio.src=item.audio_url;details.append(audio);}
  for(const line of item.lines||[]){const section=el('div',undefined,'release-line');section.append(el('strong',`${line.index}. ${role(line.speaker_id)?.short_name||line.speaker_id} · ${emotionLabel(line.emotion)}`),el('p',line.text));const audio=el('audio');audio.controls=true;audio.preload='none';audio.src=`published-media/v${item.version}/wb_greeting_${String(item.script_id).padStart(2,'0')}/${String(line.index).padStart(2,'0')}_${line.speaker_id}.mp3`;if((item.channel||'peer')==='peer')section.append(audio);const action=line.action_diagnostics;section.append(el('p',`${((line.audio_duration_ms||0)/1000).toFixed(1)} 秒 · ${line.normalization?'音量已处理':'旧版音量记录'} · ${action?.continuous?'连续动作':'动作待核验'}${action?.source_action?' · '+action.source_action:''}`,'micro'));details.append(section);}
  box.append(details,releaseActions(item));
 }
 list.append(box);}
}
function setReleaseLayout(layout){
 const view=layout==='cards'?'cards':'list';$('releaseList').dataset.layout=view;
 $('releaseListView').setAttribute('aria-pressed',String(view==='list'));
 $('releaseCardView').setAttribute('aria-pressed',String(view==='cards'));
}
$('releaseListView').onclick=()=>setReleaseLayout('list');$('releaseCardView').onclick=()=>setReleaseLayout('cards');
$('editorNav').onclick=()=>showStudioView(false);$('releasesNav').onclick=()=>showStudioView(true);$('releasesRefresh').onclick=refreshReleases;for(const id of ['releaseRole','releasePartner','releaseState','releaseMode'])$(id).onchange=drawReleases;$('releaseSearch').oninput=drawReleases;
window.addEventListener('hashchange',()=>{if(location.hash==='#custom'&&typeof openCustom==='function')openCustom();else if(location.hash==='#releases')showStudioView(true);else if(location.hash===''||location.hash==='#editor')showStudioView(false);});


const B={batch:null,timer:null,loading:false,action:false};
const batchNames={parsed:'已解析',audio_generating:'音频生成中',audio_ready:'音频已完成',preparing:'动作生成中',prepared:'待发布',publishing:'发布中',published:'已发布',failed:'失败',partial:'部分未完成',interrupted:'已中断',generating:'生成中',ready:'待发布'};
function stopBatchPoll(){clearTimeout(B.timer);B.timer=null;}
function batchError(error){$('batchMessage').textContent=error.message;const list=$('batchErrors');list.replaceChildren();for(const line of error.details||[])list.append(el('li',line));}
function resetBatch(){stopBatchPoll();B.batch=null;$('batchImportForm').hidden=false;$('batchHistory').hidden=true;$('batchContent').hidden=true;$('batchGenerate').hidden=true;$('batchPublish').hidden=true;$('batchMessage').textContent='';$('batchErrors').replaceChildren();$('batchBackground').textContent='';$('batchFiles').value='';$('batchFiles').disabled=false;$('batchParse').disabled=false;$('batchDialogTitle').textContent='批量导入';}
function openBatchImport(){if(!S.catalog||S.busy||B.action)return;resetBatch();$('batchDialog').showModal();}
async function showBatchHistory(){if(!S.catalog||S.busy||B.action)return;resetBatch();$('batchImportForm').hidden=true;$('batchHistory').hidden=false;$('batchDialogTitle').textContent='批次记录';if(!$('batchDialog').open)$('batchDialog').showModal();try{const data=await api('api/batches');const root=$('batchHistory');root.replaceChildren();if(!data.batches.length)root.append(el('p','暂无导入记录','muted'));for(const item of data.batches){const row=el('div',undefined,'batch-history-row');const text=el('div');text.append(el('strong',item.title),el('p',`${new Date(item.created*1000).toLocaleString('zh-CN')} · ${batchNames[item.status]||item.status} · ${Object.values(item.counts).reduce((a,b)=>a+b,0)} 组`,'micro'));const button=el('button','打开','button secondary');button.onclick=()=>loadBatch(item.id);row.append(text,button);root.append(row);}}catch(error){batchError(error);}}
async function parseBatch(){if(B.action)return;const files=[...$('batchFiles').files];if(!files.length){batchError(Error('请选择 JSON 文件'));return;}if(files.length>20||files.reduce((n,f)=>n+f.size,0)>4*1024*1024-16384){batchError(Error('最多 20 个文件，总大小不超过 4 MB'));return;}B.action=true;$('batchParse').disabled=true;$('batchErrors').replaceChildren();$('batchMessage').textContent='正在解析…';try{const payload=[];for(const file of files){let data;try{data=JSON.parse(await file.text());}catch{throw Error(file.name+'：JSON 格式错误');}payload.push({name:file.name,data});}B.batch=await api('api/batches/import',{files:payload,request_id:uuid()});B.action=false;$('batchMessage').textContent=`解析成功 · ${B.batch.entries.length} 组对白，${B.batch.audio_total} 句`;drawBatch();}catch(error){batchError(error);}finally{B.action=false;$('batchParse').disabled=false;}}
async function loadBatch(id){stopBatchPoll();try{B.batch=await api('api/batches/detail?id='+encodeURIComponent(id));$('batchMessage').textContent='';$('batchErrors').replaceChildren();drawBatch();}catch(error){batchError(error);}}
function drawBatch(){
 const batch=B.batch;if(!batch)return;const busy=['generating','publishing'].includes(batch.status);$('batchDialogTitle').textContent=batch.title;$('batchImportForm').hidden=true;$('batchHistory').hidden=true;$('batchContent').hidden=false;
 const models=$('batchModel');const selected=batch.model||models.value||'qwen-audio-3.1-tts-flash';models.replaceChildren();const needed=new Set(batch.entries.flatMap(e=>[e.source.split('-')[0],...(e.partner&&e.partner!=='solo'?[e.partner]:[])]));for(const model of S.catalog.tts_models){const option=el('option',model.name);option.value=model.id;option.disabled=[...needed].some(r=>!model.role_ids.includes(r));models.append(option);}models.value=[...models.options].some(o=>o.value===selected&&!o.disabled)?selected:([...models.options].find(o=>!o.disabled)?.value||'');models.disabled=!!batch.model||busy;$('batchRate').value=String(batch.rate||1);$('batchRate').disabled=!!batch.model||busy;$('batchNew').disabled=busy;
 const counts=batch.counts;const ready=counts.prepared||0,published=counts.published||0,failed=counts.failed||0;
 $('batchProgress').replaceChildren();for(const [text,n] of [['音频',`${batch.audio_ready}/${batch.audio_total}`],['动作',`${ready+published}/${batch.entries.length}`],['已发布',published],['失败',failed]]){const card=el('div');card.append(el('span',text),el('strong',String(n)));$('batchProgress').append(card);}
 const stage=published===batch.entries.length||batch.status==='publishing'?3:batch.entries.some(e=>['preparing','prepared','published'].includes(e.status))?2:batch.model?1:0;document.querySelectorAll('.batch-steps span').forEach((n,i)=>n.classList.toggle('active',i<=stage));
 const root=$('batchEntries');const previous=new Set([...root.querySelectorAll('details[open]')].map(n=>n.dataset.entry));const oldScroll=$('batchDialog').querySelector('.batch-body').scrollTop;const oldEntries=new Map([...root.querySelectorAll('.batch-entry')].map(n=>[n.dataset.entry,n]));
 for(const entry of batch.entries){const signature=JSON.stringify([entry.status,entry.error,entry.audio,entry.motions,entry.result]);const oldNode=oldEntries.get(entry.id);if(oldNode?.dataset.render===signature)continue;const details=el('details',undefined,'batch-entry');details.dataset.entry=entry.id;details.dataset.render=signature;details.open=previous.has(entry.id);const summary=el('summary');summary.append(el('strong',entry.data.title||releasePair(entry)),el('span',releasePair(entry)+' · '+entry.variant_id,'micro'),el('span',batchNames[entry.status]||entry.status,entry.status==='failed'?'error':'batch-state'));details.append(summary);
  if(entry.error)details.append(el('p',entry.error,'error'));
  for(let i=0;i<entry.data.lines.length;i++){const line=entry.data.lines[i],audio=entry.audio.find(a=>a.index===i+1),motion=entry.motions.find(a=>a.index===i+1);const section=el('div',undefined,'batch-line');section.append(el('strong',`${i+1}. ${role(line.speaker_id)?.short_name||line.speaker_id} · ${emotionLabel(line.emotion)}`),el('p',line.text));if(motion||audio){const player=el('audio');player.controls=true;player.preload='none';player.src=motion?.url||audio.url;player.setAttribute('aria-label',`第${i+1}句试听`);section.append(player);}if(motion)section.append(el('p',`${(motion.duration_ms/1000).toFixed(1)} 秒 · ${motion.source_action} · ${motion.continuous?'动作已生成':'动作待核验'}`,'micro'));details.append(section);}
  if(entry.result)details.append(el('p','已发布 · v'+entry.result.version,'micro'));if(oldNode)oldNode.replaceWith(details);else root.append(details);
 }
 const keep=new Set(batch.entries.map(e=>e.id));for(const [id,node] of oldEntries)if(!keep.has(id))node.remove();
 $('batchDialog').querySelector('.batch-body').scrollTop=oldScroll;
 const stale=batch.entries.some(e=>e.motion_stale),pending=stale||batch.entries.some(e=>!['prepared','published'].includes(e.status));$('batchGenerate').hidden=!pending;$('batchGenerate').textContent=stale?'更新至 V5 动作':failed?'重试失败项':'生成音频';$('batchGenerate').disabled=busy||B.action;
 $('batchPublish').hidden=!ready;$('batchPublish').textContent=`一键发布（${ready}）`;$('batchPublish').disabled=busy||B.action;
 $('batchBackground').textContent=busy?'任务在后台执行，关闭后可从批次记录继续查看。':batch.status==='published'?'全部发布完成':ready?'音频和动作已生成，等待发布。':batch.error||'';
 if(!busy&&batch.error)$('batchMessage').textContent=batch.error;
 stopBatchPoll();if(busy&&$('batchDialog').open)B.timer=setTimeout(()=>pollBatch(batch.id),1800);
}
async function pollBatch(id){if(!$('batchDialog').open||B.batch?.id!==id)return;try{const result=await api('api/batches/detail?id='+encodeURIComponent(id));if(B.batch?.id!==id)return;B.batch=result;drawBatch();if(result.status==='published'){refreshReleases();}}catch(error){batchError(error);if($('batchDialog').open)B.timer=setTimeout(()=>pollBatch(id),4000);}}
async function runBatch(action){if(B.action||!B.batch)return;B.action=true;$('batchGenerate').disabled=true;$('batchPublish').disabled=true;$('batchNew').disabled=true;$('batchModel').disabled=true;$('batchRate').disabled=true;$('batchErrors').replaceChildren();$('batchMessage').textContent='';try{const data={id:B.batch.id};if(action==='generate'){data.model=$('batchModel').value;data.rate=Number($('batchRate').value);}B.batch=await api('api/batches/'+action,data);B.action=false;drawBatch();}catch(error){B.action=false;batchError(error);drawBatch();}}
$('batchImportOpen').onclick=openBatchImport;$('batchHistoryOpen').onclick=showBatchHistory;$('batchParse').onclick=parseBatch;$('batchNew').onclick=resetBatch;$('batchClose').onclick=()=>$('batchDialog').close();$('batchDialog').addEventListener('close',stopBatchPoll);$('batchGenerate').onclick=()=>runBatch('generate');$('batchPublish').onclick=()=>runBatch('publish');
