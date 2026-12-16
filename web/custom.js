'use strict';
const C={work:null,data:null,dirty:false,busy:false,timer:null,imported:[],importedWorks:[],group:null,groupTimer:null,creationKind:null,batchStyle:null,batchMotionControl:null,scenePackages:null,sfxMap:{}};
async function loadCustomScenePackages(){
 if(C.scenePackages!==null)return C.scenePackages;
 try{
  const r=await api('api/sfx-library');
  C.scenePackages=r.scene_packages||[];
  C.sfxMap=Object.fromEntries((r.items||[]).map(it=>[it.tag,it]));
 }catch(_){C.scenePackages=[];C.sfxMap={};}
 syncCustomScenePackageSelect(C.data?.scene_package||'');
 if(C.data)customDraw();
 return C.scenePackages;
}
function sfxTagLabel(tag){
 const item=C.sfxMap?.[tag];
 return item?`${item.title} [sfx:${tag}]`:`[sfx:${tag}]`;
}
function extractSfxTags(text){
 const out=[];
 const re=/\[sfx:([A-Za-z0-9_\-\u4e00-\u9fff]{1,40})\]/g;
 let m;
 while((m=re.exec(String(text||'')))!==null){if(!out.includes(m[1]))out.push(m[1]);}
 return out;
}
function syncCustomScenePackageSelect(selected){
 const sel=$('customScenePackage');
 if(!sel)return;
 sel.replaceChildren();
 const noneOpt=el('option','无（不自动加开幕/落幕）');noneOpt.value='';sel.append(noneOpt);
 for(const sp of (C.scenePackages||[])){
  const status=sp.ready?'':(!sp.intro_ready&&!sp.outro_ready?' [待生成]':' [缺配对]');
  const o=el('option',`${sp.name}（${sp.intro_tag} → ${sp.outro_tag}）${status}`);
  o.value=sp.id;
  sel.append(o);
 }
 sel.value=[...sel.options].some(o=>o.value===selected)?selected:'';
}
function dualConfigFields(){
 if($('customMode').value!=='pair')return {};
 const fields=Object.fromEntries(['dual_algorithm','dual_focus_segments'].filter(k=>C.data[k]!==undefined).map(k=>[k,C.data[k]]));
 if(C.data.dual_instruments)fields.dual_instruments=Object.fromEntries(Object.entries(C.data.dual_instruments).filter(([r])=>[$('customMain').value,$('customPartner').value].includes(r)));
 return fields;
}
function customData(){const sp=$('customScenePackage')?.value||'';return {creation_mode:'custom',purpose:$('customPurpose').value||'content',performance_mode:$('customMode').value||'solo',main_role:$('customMain').value||'woody',partner:$('customMode').value==='pair'?$('customPartner').value:null,title:$('customTitle').value||'',instructions:$('customInstructions').value||'',...(sp?{scene_package:sp}:{scene_package:''}),lines:C.data.lines,...(C.data.motion_style?{motion_style:C.data.motion_style}:{}),...(C.data.audio_edit?{audio_edit:C.data.audio_edit}:{}),...timingFields(C.data),...dualConfigFields()};}
function customDirty(){C.dirty=true;customGate();}
function setCreationKind(kind){C.creationKind=kind;$('customGenerativePanel').hidden=kind!=='generative';const map=[['customImportAudio',kind==='audio','aria-pressed'],['customImportLibrary',kind==='library','aria-pressed'],['customImport',kind==='json','aria-pressed'],['customModeGenerative',kind==='generative','aria-expanded']];for(const [id,on,attr] of map){const n=$(id);n?.classList?.toggle('is-active',on);n?.setAttribute?.(attr,on?'true':'false');}}
function customGate(){$('customGenerativePanel').hidden=C.creationKind!=='generative';$('customPartnerLabel').hidden=C.data?.performance_mode!=='pair';const uploadOnly=!!C.data?.lines?.length&&C.data.lines.every(l=>l.audio_source==='upload');for(const id of ['customLLMLabel','customTTSLabel','customRateLabel','customInstructionsLabel','customScriptPanel','customGenerate'])$(id).hidden=uploadOnly;$('customPrepare').textContent=uploadOnly?'匹配动作':'③ 生成音频与动作';$('customPublish').textContent=C.work?.status==='published'?'再次发布到内容平台':'④ 发布到内容平台';const pair=C.data?.performance_mode==='pair';const hasTtsLines=!!C.data?.lines?.some(l=>l.audio_source!=='upload'&&(l.text||'').trim());$('customGenerate').textContent=hasTtsLines?(pair?'① 续写双机对白':'① 续写更多对白'):(pair?'① 生成双机对白与音效':'① 生成对白与音效');$('customGenerate').classList.toggle('primary',!hasTtsLines);$('customGenerate').classList.toggle('secondary',hasTtsLines);$('customGenerationHint').hidden=uploadOnly||C.data?.purpose==='greeting';$('customGenerationHint').textContent=pair?'选好主角和伙伴，填写背景，点击下方「① 生成双机对白与音效」先生成台词与音效标注；不满意可直接用自然语言继续优化，满意后再生成音频与动作。':'选择一位主角，填写创作需求，点击下方「① 生成对白与音效」先生成台词与音效标注；不满意可直接用自然语言继续优化，满意后再生成音频与动作。';$('customInstructions').placeholder=pair?'例如：胡迪鼓励巴斯冒险，最后两人齐声喊出发！':'例如：胡迪为小朋友送上生日祝福，先夸他勇敢，再鼓励他快乐成长。也可直接粘贴单角色剧本。';const busy=C.busy||['generating','publishing'].includes(C.work?.status);if($('customRefineBox'))$('customRefineBox').hidden=uploadOnly||C.data?.purpose==='greeting';for(const id of ['customSave','customGenerate','customPrepare','customNew','customAdd','customImport','customImportAudio','customImportLibrary','customModeGenerative','customHistory','customBatchPrepare','customBatchPublish','customBatchApplyStyle','customParseText'])if($(id))$(id).disabled=busy;if($('customRefineBtn'))$('customRefineBtn').disabled=busy||!hasTtsLines;if($('customRefineInput')){$('customRefineInput').disabled=busy||!hasTtsLines;$('customRefineInput').placeholder=hasTtsLines?'例如：把胡迪的吐槽改得更犀利一点；第3句换个冷场乌鸦音效；改成新闻播报风格…':'请先点击「① 生成对白与音效」生成初稿后，即可在此输入自然语言继续优化…';}$('customPublish').disabled=busy||C.dirty||!['ready','published'].includes(C.work?.status);if($('customDevicePlay'))$('customDevicePlay').disabled=busy||C.dirty||!['ready','published'].includes(C.work?.status);const guide={audio:'向导：当前为「音频导入」（支持单人 / 双角色伴舞），单人支持 0.5 秒～30 分钟、双角色伴舞支持 0.5 秒～5 分钟音频；导入后在下方批次中生成动作并一键发布到内容平台。',library:'向导：当前为「从音乐库选择」（支持单人 / 双角色伴舞），可勾选音乐库曲目快速导入，支持主从角色伴舞编排并发布到内容平台。',json:'向导：当前为「JSON 导入」，请选择 schema_version=2 的自定义作品 JSON 文件（最多 20 个、共 4 MB），导入后生成音频与动作并发布。',generative:'向导：当前为「生成式创作」，可填写背景并生成／续写台词，或粘贴剧本、逐段上传音频，完成后保存并生成音频与动作。'}[C.creationKind]||'向导：先在上方确认表演人数（单人或双角色）、主角/伙伴与标题（选填），再选择创作方式——「音频导入」「从音乐库选择」用于直传音频发布，「JSON 导入」用于批量导入，「生成式创作」可展开编写背景与对白。';$('customStatus').textContent=C.work||C.dirty?(C.dirty?'有未保存修改 · ':'')+(C.work?.error||({draft:'草稿 · 修改设置后请先生成动作，再发布',generating:uploadOnly?'正在匹配动作':'音频与动作正在后台处理',ready:'音频与动作已就绪，可发布',publishing:'发布中',published:'已发布到内容平台',failed:'处理失败，可重试'}[C.work?.status]||guide)):guide;document.querySelectorAll('#customStudio input,#customStudio select,#customStudio textarea,#customLines button,#customStudio .motion-style-editor button').forEach(n=>n.disabled=busy);syncImportedControls(busy);if(C.data?.purpose==='greeting'){$('customMode').disabled=true;$('customAdd').disabled=true;$('customGenerate').hidden=true;for(const id of ['customLLMLabel','customInstructionsLabel','customScriptPanel'])$(id).hidden=true;}}
function syncImportedControls(busy){for(const row of document.querySelectorAll('#customWorks [data-work-id]')){const w=C.importedWorks.find(w=>w.id===row.dataset.workId);const locked=busy||['generating','publishing'].includes(w?.status);row.querySelectorAll('button,input,select,textarea').forEach(n=>n.disabled=locked);}}
function customOptions(id,roles,selected){const s=$(id);s.replaceChildren();for(const r of roles){const o=el('option',r.short_name);o.value=r.id;s.append(o);}s.value=selected;}
async function openCustom(){if(!S.catalog||S.busy||!canLeave())return false;document.querySelector('.workspace-grid').hidden=true;document.querySelector('.intro').hidden=true;$('releaseCenter').hidden=true;$('customStudio').hidden=false;for(const id of ['editorNav','releasesNav'])$(id).classList.remove('nav-current');$('customNav').classList.add('nav-current');if(location.hash!=='#custom')history.replaceState(null,'','#custom');loadCustomScenePackages();if(!C.data)customNew();return true;}
function customNew(){if(C.dirty&&!confirm('放弃未保存修改？'))return;clearTimeout(C.timer);C.work=null;C.dirty=false;C.creationKind=null;C.data={purpose:'content',performance_mode:'solo',main_role:'woody',partner:null,title:'',instructions:'',scene_package:'',lines:[{speaker_id:'woody',emotion:'neutral',text:'',audio_source:'tts'}]};customDraw();}
function customDraw(){const d=C.data;drawCustomMotionSettings();setCreationKind(C.creationKind);$('customPurpose').value=d.purpose||'content';syncCustomScenePackageSelect(d.scene_package||'');$('customMode').value=d.performance_mode||'solo';customOptions('customMain',S.catalog.roles,d.main_role);customOptions('customPartner',S.catalog.roles.filter(r=>r.id!==d.main_role),d.partner||S.catalog.roles.find(r=>r.id!==d.main_role).id);$('customPartnerLabel').hidden=d.performance_mode!=='pair';$('customTitle').value=d.title;$('customInstructions').value=d.instructions||'';
 for(const [id,items,defaultId] of [['customLLM',S.catalog.llm_models,S.catalog.model],['customTTS',S.catalog.tts_models,'qwen-audio-3.1-tts-flash']]){const select=$(id),selected=C.work?.[id==='customTTS'?'model':'llm_model']||select.value||defaultId;select.replaceChildren();for(const m of items){const option=el('option',m.name||m.id||m);option.value=m.id||m;select.append(option);}select.value=[...select.options].some(o=>o.value===selected)?selected:defaultId;}
 const root=$('customLines');root.replaceChildren();d.lines.forEach((line,i)=>{const box=el('div',undefined,'line-card');const head=el('div',undefined,'line-heading');head.append(el('strong',`第 ${i+1} 段`));const speaker=el('select');for(const r of S.catalog.roles.filter(r=>[d.main_role,d.partner].includes(r.id))){const o=el('option',r.short_name);o.value=r.id;speaker.append(o);}speaker.value=line.speaker_id;speaker.onchange=()=>{line.speaker_id=speaker.value;customDirty();};const emotion=el('select');for(const e of S.catalog.emotions){const o=el('option',emotionLabel(e));o.value=e;emotion.append(o);}emotion.value=line.emotion;emotion.onchange=()=>{line.emotion=emotion.value;delete line.qwen_tts_text;customDirty();};head.append(speaker);if(line.audio_source!=='upload')head.append(emotion);
 const up=el('button','上移','button secondary');up.disabled=i===0;up.onclick=()=>{if(i){[d.lines[i-1],d.lines[i]]=[d.lines[i],d.lines[i-1]];customDirty();customDraw();}};const remove=el('button','删除','button secondary');remove.onclick=()=>{if(d.lines.length>1){d.lines.splice(i,1);customDirty();customDraw();}};if(d.purpose!=='greeting')head.append(up,remove);box.append(head);
 const area=el('textarea');area.rows=3;area.maxLength=140;area.value=line.text;area.placeholder='输入确定的台词；上传音频可补充转写，修改文字不会改变录音';area.oninput=()=>{line.text=area.value;delete line.qwen_tts_text;customDirty();};if(line.audio_source==='upload'){const notes=el('details');notes.append(el('summary','备注（选填，不影响音频）'),area);area.placeholder='可留空，不需要填写台词';box.append(notes);}else box.append(area);
 if(line.audio_source!=='upload'){
  const spObj=(C.scenePackages||[]).find(sp=>sp.id===d.scene_package);
  const citedTags=extractSfxTags(line.qwen_tts_text||'');
  const sfxBar=el('div',undefined,'custom-line-sfx-bar');
  if(i===0&&spObj?.intro_tag){
   sfxBar.append(el('span',`🎬 开幕：${sfxTagLabel(spObj.intro_tag)}`,'custom-sfx-pill is-scene'));
  }
  for(const tag of citedTags){
   sfxBar.append(el('span',`🔊 引用音效：${sfxTagLabel(tag)}`,'custom-sfx-pill'));
  }
  if(i===d.lines.length-1&&spObj?.outro_tag){
   sfxBar.append(el('span',`🎬 落幕：${sfxTagLabel(spObj.outro_tag)}`,'custom-sfx-pill is-scene'));
  }
  if(sfxBar.children.length)box.append(sfxBar);
 }
 const details=el('details');details.append(el('summary','情绪与拟声标签（支持 @ / / 插入音效）'));const markup=el('textarea');markup.value=line.qwen_tts_text||'';markup.rows=2;markup.maxLength=1000;markup.oninput=()=>{line.qwen_tts_text=markup.value;customDirty();};const palette=el('select');const hint=el('option','插入标签…');hint.value='';palette.append(hint);for(const tag of [...S.catalog.emotions.filter(e=>e!=='neutral'),...(S.catalog.rich_tags||[])]){const o=el('option',`${S.catalog.emotion_labels?.[tag]||S.catalog.rich_labels?.[tag]||tag} [${tag}]`);o.value=tag;palette.append(o);}palette.onchange=()=>{if(palette.value){markup.value=(markup.value||line.text)+'['+palette.value+']';line.qwen_tts_text=markup.value;palette.value='';customDirty();}};details.append(markup,palette);if(line.audio_source!=='upload')box.append(details);
 const actions=el('div',undefined,'release-actions');const file=el('input');file.type='file';file.accept='.mp3,.wav,.m4a,audio/mpeg,audio/wav,audio/mp4';file.hidden=true;const upload=el('button',line.audio_source==='upload'?'替换上传音频':'上传音频','button secondary');upload.onclick=()=>file.click();file.onchange=async()=>{if(!file.files.length)return;C.busy=true;customGate();try{const f=file.files[0];if(f.size>64*1024*1024)throw Error('音频最大 64 MB');const response=await fetch('api/custom/upload',{method:'POST',headers:{'X-Studio-Request':'1','Content-Type':'application/octet-stream'},body:f});const a=await response.json();if(!response.ok)throw Error(a.error);line.audio_source='upload';line.audio_asset_id=a.fingerprint;line.emotion='neutral';delete line.qwen_tts_text;C.dirty=true;customDraw();}catch(e){toast(e.message);}finally{C.busy=false;customGate();}};actions.append(upload,file);if(line.audio_source==='upload'){const tts=el('button','改为 TTS','button secondary');tts.onclick=()=>{line.audio_source='tts';delete line.audio_asset_id;customDirty();customDraw();};actions.append(tts,el('span','使用上传原声，不重新配音','micro'));}box.append(actions);
 const ready=C.work?.audio?.[i],url=!C.dirty&&C.work?.motions?.[i]?.url?C.work.motions[i].url:line.audio_source==='upload'?'custom-media/'+line.audio_asset_id+'.mp3':!C.dirty?ready?.url:null;if(url){const audio=el('audio');audio.controls=true;audio.preload='none';audio.src=url;box.append(audio);}const motion=!C.dirty?C.work?.motions?.[i]:null;if(motion)box.append(el('p',typeof motionResultText==='function'?motionResultText(motion):motion.source_action,'micro'));if(typeof appendMotionPreview==='function'&&!C.dirty)appendMotionPreview(box,C.work,motion,i+1);root.append(box);});timingEditor(root,d,customDirty,()=>{if(C.dirty)throw Error('请先保存修改并确认音频就绪');return d.lines.map((l,i)=>{const a=C.work?.audio?.[i];return l.audio_source==='upload'?'custom-media/'+l.audio_asset_id+'.mp3':a?.url;});});customGate();}
async function customSave(){const data=customData();if(C.work&&!C.dirty&&JSON.stringify(data)===JSON.stringify(C.work.data))return C.work;C.work=await api('api/custom/save',{id:C.work?.id,revision:C.work?.revision||0,data});C.data=structuredClone(C.work.data);C.dirty=false;customDraw();return C.work;}
async function customAction(action){
 if(C.busy)return;
 const isRefine=action==='refine';
 const feedback=isRefine?($('customRefineInput')?.value||'').trim():'';
 if(isRefine&&!feedback)return toast('请先输入自然语言优化要求');
 C.busy=true;customGate();
 try{
  if(action!=='publish')await customSave();
  const endpoint=isRefine?'api/custom/generate':'api/custom/'+action;
  const extra=isRefine?{mode:'refine',feedback}:{};
  const w=await api(endpoint,{id:C.work.id,revision:C.work.revision,model:$((action==='generate'||isRefine)?'customLLM':'customTTS').value,rate:Number($('customRate').value),...extra});
  C.work=w;C.data=structuredClone(w.data);C.dirty=false;
  if(isRefine&&$('customRefineInput'))$('customRefineInput').value='';
  customDraw();
  if(isRefine)toast('已按你的要求优化对白与音效标注，可继续调整或生成音频与动作。');
  else if(action==='generate')toast('对白与音效标注已生成！如需微调可在下方输入自然语言继续优化。');
  if(['generating','publishing'].includes(w.status))customPoll(w.id);
 }catch(e){toast(e.message);}finally{C.busy=false;customGate();}
}
if($('customPubVisibility')){const syncCustomVis=()=>{if($('customPubBetaSnWrap'))$('customPubBetaSnWrap').hidden=$('customPubVisibility').value!=='beta';};$('customPubVisibility').onchange=syncCustomVis;syncCustomVis();}
async function customPoll(id){clearTimeout(C.timer);C.timer=setTimeout(async()=>{if(C.work?.id!==id)return;try{C.work=await api('api/custom/detail?id='+encodeURIComponent(id));if(['generating','publishing'].includes(C.work.status)){customGate();customPoll(id);}else{C.data=structuredClone(C.work.data);customDraw();}}catch(e){toast(e.message);}},1800);}
function drawCustomMotionSettings(){
 if(typeof renderMotionStyle!=='function'||!C.data)return;
 const d=C.data;
 $('customMotionSettings').hidden=d.performance_mode!=='solo';
 if(d.motion_style)d.motion_style=motionStyleForContext(d.motion_style,d.main_role,d.performance_mode);
 renderMotionStyle($('customMotionSettings'),d.motion_style,d.main_role,d.performance_mode,ms=>{C.data.motion_style=ms;customDirty();},!C.dirty?C.work?.motions?.[0]?.diagnostics?.arrangement_plan:null);
}
function readBatchMotionStyle(){
 return C.batchMotionControl?.getValue()||C.batchStyle||C.data?.motion_style||{type:'dialogue',intensity:'natural'};
}
function drawBatchMotionSettings(){
 if(typeof renderMotionStyle!=='function'||!$('customBatchMotionSettings'))return;
 const roleId=$('customMain').value||C.data?.main_role||'woody';
 C.batchMotionControl=renderMotionStyle($('customBatchMotionSettings'),C.batchStyle||C.data?.motion_style,roleId,'solo',ms=>C.batchStyle=ms);
}
function renderDualFocusEditor(row,w,busy){
 const mainName=role(w.data.main_role).short_name;
 const partnerName=role(w.data.partner).short_name;
 const box=el('div',undefined,'dual-focus-box');
 const curAlg=w.data.dual_algorithm||w.pair_manifest?.dual_algorithm||'dual_dance';
 const algRow=el('div',undefined,'release-actions');
 const algLabel=el('label','双角色算法 · V5 ');
 const algSel=document.createElement('select');
 algSel.disabled=busy;
 for(const [val,txt] of [
  ['dual_dance','流行齐舞（主伴轮换 + 副歌左右镜像齐舞）'],
  ['dual_hiphop_battle','街舞对飙（8拍轮流 Solo + 高潮齐卡点）'],
  ['dual_lyrical_sway','抒情双摇（柔和呼应 + 副歌对称轻摇）'],
  ['dual_kids_playful','童趣接力（可爱招手 + 1拍卡农波浪接力）'],
  ['dual_rock_anthem','摇滚双炸（分工扫弦/重拍 + 副歌齐甩头挥拳）'],
  ['dual_accompaniment','双人伴奏（选择角色乐器，合奏各司其职）'],
  ['dual_duet_singing','双人合唱（独唱互动 + 副歌对称齐唱）'],
 ]){
  const opt=document.createElement('option');opt.value=val;opt.textContent=txt;if(val===curAlg)opt.selected=true;algSel.append(opt);
 }
 algLabel.append(algSel);
 algRow.append(algLabel);
 const instrumentBox=el('div',undefined,'release-actions');
 const bindings={...(w.pair_manifest?.instruments||{}),...(w.data.dual_instruments||{})};
 const instrumentSelects={};
 for(const r of [w.data.main_role,w.data.partner]){
  const label=el('label',role(r).short_name+' · 演奏乐器 '),select=document.createElement('select');
  select.dataset.instrumentRole=r;select.disabled=busy;
  const options=w.dual_instrument_options?.[r]||[];
  for(const option of options){const node=document.createElement('option');node.value=option.id;node.textContent=option.name;node.title=option.description;select.append(node);}
  if(!options.length){const node=document.createElement('option');node.textContent='当前自由度尚无演奏映射';node.value='';select.append(node);select.disabled=true;}
  select.value=bindings[r]||w.dual_instrument_defaults?.[r]||'';
  instrumentSelects[r]=select;label.append(select);instrumentBox.append(label);
 }
 const canPlay=Object.values(instrumentSelects).every(n=>!!n.value);
 for(const opt of algSel.options)if(opt.value==='dual_accompaniment')opt.disabled=!canPlay;
 const readInstruments=()=>Object.fromEntries(Object.entries(instrumentSelects).map(([r,n])=>[r,n.value]));
 const descP=el('p','','micro');
 const timelineBox=el('div',undefined,'dual-timeline-box');
 const tlLabel=el('label','合唱分段时间戳（选填，支持直接粘贴；留空则自动分析）');
 const tlArea=document.createElement('textarea');
 tlArea.rows=6;
 tlArea.style.width='100%';
 tlArea.style.marginTop='6px';
 tlArea.style.fontFamily='monospace';
 tlArea.disabled=busy;
 tlArea.value=w.data.dual_timeline_text||'';
 tlArea.placeholder=`示例（直接粘贴即可）：\n0:00 – 0:04：纯器乐前奏\n0:04 – 0:10：开场念白与笑声\n0:13 – 0:41：${mainName} 独唱\n0:41 – 0:55：${partnerName} 独唱\n0:56 – 1:07：双人合声（导歌段）\n1:07 – 1:35：双人合声（副歌段，1:26–1:27 穿插呼喊）`;
 const tlBtn=el('button','解析时间戳并生成双角色动作','button primary');
 tlBtn.type='button';tlBtn.disabled=busy;tlBtn.style.marginTop='6px';
 tlBtn.onclick=async()=>{
  tlBtn.disabled=true;algSel.disabled=true;tlArea.disabled=true;
  try{
   const next=await api('api/custom/dual-focus',{id:w.id,revision:w.revision,dual_algorithm:'dual_duet_singing',timeline_text:tlArea.value,auto_prepare:true});
   replaceImportedWork(next);pollSingleImported(w.id);toast('已解析合唱时间戳并开始生成双角色动作');
  }catch(e){toast(e.message);tlBtn.disabled=busy;algSel.disabled=busy;tlArea.disabled=busy;}
 };
 timelineBox.append(tlLabel,tlArea,tlBtn);
 const dualLabels={
  dual_dance:'流行齐舞',
  dual_hiphop_battle:'街舞对飙',
  dual_lyrical_sway:'抒情双摇',
  dual_kids_playful:'童趣接力',
  dual_rock_anthem:'摇滚双炸',
  dual_accompaniment:'双人伴奏',
  dual_duet_singing:'双人合唱',
 };
 const updateDesc=a=>{
  instrumentBox.hidden=a!=='dual_accompaniment';
  timelineBox.hidden=a!=='dual_duet_singing';
  descP.textContent=a==='dual_accompaniment'
   ? `${mainName}（${instrumentSelects[w.data.main_role].selectedOptions[0]?.textContent||''}） × ${partnerName}（${instrumentSelects[w.data.partner].selectedOptions[0]?.textContent||''}）。乐器选择会保存到作品，点击下方生成按钮后生效；合奏段各自演奏。`
   : a==='dual_duet_singing'
   ? `🎤 双人合唱：${mainName} × ${partnerName} · 独唱抒情表达 + 旁听互动点头 + 导歌渐强 + 副歌左右呼应对称齐唱（支持识别呼喊重音定格）。`
   : a==='dual_hiphop_battle'
   ? `街舞对飙：${mainName} 与 ${partnerName} 每 8 拍 1v1 轮流 Solo 斗舞，另一方点头助威，副歌同步卡点炸场。`
   : a==='dual_lyrical_sway'
   ? `抒情双摇：${mainName} 与 ${partnerName} 慢速柔和呼应，副歌左右镜像对称摇摆，克制不突兀。`
   : a==='dual_kids_playful'
   ? `童趣接力：${mainName} 与 ${partnerName} 可爱招手轻点头，合舞段加入 1 拍卡农波浪接力。`
   : a==='dual_rock_anthem'
   ? `摇滚双炸：${mainName} 与 ${partnerName} 主歌错位扫弦/重拍点头，副歌同步甩头高举挥拳。`
   : `流行齐舞：${mainName}主舞，${partnerName}活跃伴舞，副歌左右镜像齐舞。`;
 };
 updateDesc(curAlg);
 box.append(algRow,instrumentBox,descP,timelineBox);
 const saveInstruments=async()=>{
  Object.values(instrumentSelects).forEach(n=>n.disabled=true);algSel.disabled=true;
  try{
   const next=await api('api/custom/dual-focus',{id:w.id,revision:w.revision,dual_algorithm:algSel.value,dual_instruments:readInstruments(),auto_prepare:false});
   replaceImportedWork(next);toast('角色乐器已保存，点击生成按钮按新乐器生成动作');
  }catch(e){toast(e.message);Object.values(instrumentSelects).forEach(n=>n.disabled=busy);algSel.disabled=busy;}
 };
 Object.values(instrumentSelects).forEach(n=>n.onchange=saveInstruments);
 const segs=structuredClone(w.dual_focus_segments||w.pair_manifest?.focus_segments||w.data.dual_focus_segments||[]);
 algSel.onchange=async()=>{
  const nextAlg=algSel.value;
  updateDesc(nextAlg);
  algSel.disabled=true;
  try{
   const payload={id:w.id,revision:w.revision,dual_algorithm:nextAlg,...(canPlay?{dual_instruments:readInstruments()}:{}),auto_prepare:false};
   if(segs.length&&nextAlg!=='dual_duet_singing')payload.focus_segments=segs;
   const next=await api('api/custom/dual-focus',payload);
   replaceImportedWork(next);
   const label=dualLabels[nextAlg]||'流行齐舞';
   toast(`已选择「${label}」，${nextAlg==='dual_duet_singing'?'可粘贴时间戳或直接点击生成按钮':'确认配置后点击生成按钮'}`);
  }catch(e){toast(e.message);algSel.disabled=false;}
 };
 if(!segs.length){
  box.append(el('p','点击「匹配动作」后，系统将自动分析分段并显性展示主从焦点分段条（支持点击任意段落切换归属）。','micro'));
  row.append(box);
  return;
 }
 const isSinging=algSel.value==='dual_duet_singing';
 const cycle=isSinging?['solo_a','solo_b','duet_build','duet_chorus','spoken','instrumental','duet_hum','outro']:['lead_a','lead_b','both','outro'];
 const focusText=f=>({
  lead_a:`${mainName}主奏`,lead_b:`${partnerName}主奏`,
  both:algSel.value==='dual_accompaniment'?'双人合奏':'双人合舞',
  solo_a:`${mainName}独唱`,solo_b:`${partnerName}独唱`,
  duet_build:'导歌合声',duet_chorus:'副歌合声',duet_hum:'柔和哼唱',
  spoken:'念白笑声',instrumental:'纯器乐',outro:'尾声归位',
 }[f]||f);
 const totalMs=Math.max(1,...segs.map(s=>Number(s.end_ms||0)));
 const bar=el('div',undefined,'dual-focus-bar');
 const chips=el('div',undefined,'dual-focus-chips');
 let edited=false;
 const applyBtn=el('button','按修改后的焦点重生成双份动作','button primary');
 applyBtn.hidden=true;
 applyBtn.disabled=busy;
 const redraw=()=>{
  bar.replaceChildren();chips.replaceChildren();
  segs.forEach((s,idx)=>{
   const pct=Math.max(4,((s.end_ms-s.start_ms)/totalMs)*100);
   const segBar=el('div',focusText(s.focus),`dual-focus-seg focus-${s.focus}`);
   segBar.style.flex=`0 0 ${pct}%`;
   segBar.title=`${(s.start_ms/1000).toFixed(1)}s–${(s.end_ms/1000).toFixed(1)}s · ${focusText(s.focus)}（点击切换主从归属）`;
   const toggle=()=>{if(busy)return;const ni=(cycle.indexOf(s.focus)+1)%cycle.length;s.focus=cycle[ni];s.label=focusText(s.focus);edited=true;applyBtn.hidden=false;redraw();};
   segBar.onclick=toggle;
   bar.append(segBar);
   const chip=el('button',`${(s.start_ms/1000).toFixed(1)}–${(s.end_ms/1000).toFixed(1)}s · ${focusText(s.focus)}`,`dual-focus-chip focus-${s.focus}`);
   chip.type='button';chip.disabled=busy;chip.onclick=toggle;
   chips.append(chip);
  });
 };
 applyBtn.onclick=async()=>{
  applyBtn.disabled=true;
  try{
   const next=await api('api/custom/dual-focus',{id:w.id,revision:w.revision,focus_segments:segs,dual_algorithm:algSel.value,...(canPlay?{dual_instruments:readInstruments()}:{}),auto_prepare:true});
   replaceImportedWork(next);pollSingleImported(w.id);toast('已按新焦点分段重新生成双角色动作');
  }catch(e){toast(e.message);applyBtn.disabled=false;}
 };
 redraw();
 box.append(bar,chips,applyBtn);
 row.append(box);
}
function renderCurrentImportWorks(){
 if(typeof el!=='function')return;
 drawBatchMotionSettings();
 const root=$('customWorks');root.replaceChildren();
 const statusMap={draft:'待确认生成动作',generating:'正在生成匹配动作…',ready:'动作已生成，可发布',publishing:'正在发布…',published:'已发布到内容平台',failed:'处理失败，可重试'};
 for(const w of C.importedWorks){
  const row=el('div',undefined,'release-card');row.dataset.workId=w.id;
  const isPair=w.data.performance_mode==='pair';
  const info=w.audio?.[0],dur=info?.duration_ms?(info.duration_ms/1000).toFixed(1)+' 秒':'';
  const roleTag=isPair?`${role(w.data.main_role).short_name} × ${role(w.data.partner).short_name}`:role(w.data.main_role).short_name;
  row.append(el('strong',`${w.data.title||roleTag}（${roleTag}）${dur?' · '+dur:''}`),el('p',w.error||(isPair&&w.status==='published'?'已发布到内容平台，用户端上架请到内容发布中心操作':statusMap[w.status]||w.status)));
  const busy=C.busy||['generating','publishing'].includes(w.status);
  if(isPair){
   renderDualFocusEditor(row,w,busy);
  }else if(w.data.performance_mode==='solo'){
   const editor=el('div');
   if(typeof renderMotionStyle==='function')renderMotionStyle(editor,w.data.motion_style,w.data.main_role,'solo',async ms=>{
    editor.querySelectorAll('button,input,select').forEach(n=>n.disabled=true);
    try{const updated=await api('api/custom/save',{id:w.id,revision:w.revision,data:{...structuredClone(w.data),motion_style:ms}});replaceImportedWork(updated);}catch(e){toast(e.message);renderCurrentImportWorks();}
   },w.motions?.[0]?.diagnostics?.arrangement_plan);
   editor.querySelectorAll?.('button,input,select').forEach(n=>n.disabled=busy);row.append(editor);
  }
  const ctrls=el('div',undefined,'custom-work-controls');
  if(!isPair&&w.data.performance_mode==='solo'&&w.data.lines?.[0]?.audio_source==='upload'){
   const editBtn=el('button','编辑音轨','button secondary');editBtn.disabled=busy;editBtn.onclick=()=>openAudioEditDialog(w);ctrls.append(editBtn);
  }
  const generate=el('button',isPair?(w.data.dual_algorithm==='dual_accompaniment'?'按角色乐器生成双人伴奏':'生成双角色伴舞动作'):'生成此风格动作','button secondary');generate.disabled=busy;
  generate.onclick=async()=>{generate.disabled=true;try{const next=await api('api/custom/prepare',{id:w.id,revision:w.revision,model:$('customTTS').value,rate:Number($('customRate').value)||1});replaceImportedWork(next);pollSingleImported(w.id);}catch(e){toast(e.message);generate.disabled=false;}};ctrls.append(generate);
  if(['ready','published'].includes(w.status)){const pubLabel=w.status==='published'?'再次发布到内容平台':'发布到内容平台';const pubBtn=el('button',pubLabel,'button primary');pubBtn.disabled=busy;pubBtn.onclick=async()=>{pubBtn.disabled=true;try{const next=await api('api/custom/publish',{id:w.id,revision:w.revision,model:w.model,rate:w.rate});replaceImportedWork(next);pollSingleImported(w.id);}catch(e){toast(e.message);pubBtn.disabled=false;}};ctrls.append(pubBtn);if(!isPair){const playBtn=el('button','实机播放','button secondary');playBtn.disabled=busy;playBtn.onclick=()=>openCustomDevicePlay(w.id);ctrls.append(playBtn);}}
  if(w.status==='published'&&['app_free','pair_app_free'].includes(w.publish_channel)){
   const motionEdit=el('a',isPair?'编辑双人动作轨道':'编辑动作轨道','button secondary');motionEdit.href='content-motion.html?work_id='+encodeURIComponent(w.id);ctrls.append(motionEdit);
  }
  row.append(ctrls);
  const url=w.motions?.[0]?.url||(w.data.lines?.[0]?.audio_source==='upload'?'custom-media/'+w.data.lines[0].audio_asset_id+'.mp3':null);
  if(url){const audio=el('audio');audio.controls=true;audio.preload='none';audio.src=url;row.append(audio);}
  if(w.motions?.[0]&&!isPair)row.append(el('p',typeof motionResultText==='function'?motionResultText(w.motions[0]):w.motions[0].source_action,'micro'));
  if(typeof appendMotionPreview==='function'&&!isPair)appendMotionPreview(row,w,w.motions?.[0]);root.append(row);
 }
}
function replaceImportedWork(w){const idx=C.importedWorks.findIndex(x=>x.id===w.id);if(idx>=0)C.importedWorks[idx]=w;else C.importedWorks.push(w);renderCurrentImportWorks();}
async function pollSingleImported(id){
 clearTimeout(C.timer);
 C.timer=setTimeout(async()=>{
  try{
   const w=await api('api/custom/detail?id='+encodeURIComponent(id));replaceImportedWork(w);
   if(['generating','publishing'].includes(w.status))pollSingleImported(id);
   else toast(w.error||'音轨编辑与动作生成完成，可试听或发布');
  }catch(e){toast(e.message);}
 },1500);
}
async function openAudioEditDialog(w){
 const d=$('customAudioEditDialog');if(!d||typeof d.showModal!=='function')return;
 const line=w.data.lines[0],ae=w.data.audio_edit||{},ms=w.data.motion_style||{type:'dialogue',intensity:'natural'};
 const srcAsset=ae.source_asset_id||line.audio_asset_id;
 let total=0,peaks=[],gains=structuredClone(ae.gains||[]),gainMode=false,drag=null,gainAnchor=0,raf=0,closed=false,selEnd=0,playingSel=false;
 const player=$('cePlayer'),canvas=$('ceCanvas'),scroll=$('ceScroll'),status=$('ceStatus');
 $('ceGainDb').value=ae.gainDb??0;$('ceFadeIn').value=ae.fadeIn??0;$('ceFadeOut').value=ae.fadeOut??0;
 const motionControl=renderMotionStyle($('ceMotionSettings'),ms,w.data.main_role,'solo',null,w.motions?.[0]?.diagnostics?.arrangement_plan);
 $('ceGainMode').setAttribute('aria-pressed','false');$('ceGainMode').textContent='在波形上框选增益区';
 const renderGains=()=>{const list=$('ceGainList');list.replaceChildren();gains.forEach((g,i)=>{const r=el('div',undefined,'ce-toolbar');r.append(el('span',`${g.start.toFixed(2)}~${g.end.toFixed(2)}s · ${g.db>0?'+':''}${g.db} dB`));const rm=el('button','移除','button secondary');rm.type='button';rm.onclick=()=>{gains.splice(i,1);renderGains();draw();};r.append(rm);list.append(r);});};
 const draw=()=>{
  const width=canvas.width=Math.round(Math.max(300,scroll.clientWidth||600)*Number($('ceZoom').value||1)),h=canvas.height=160,ctx=canvas.getContext('2d');
  canvas.style.width=width+'px';ctx.fillStyle='#0f172a';ctx.fillRect(0,0,width,h);if(!total)return;
  const s=+$('ceStart').value||0,e=+$('ceEnd').value||total,left=s/total*width,right=e/total*width;
  ctx.fillStyle='#164e63';ctx.fillRect(left,20,Math.max(0,right-left),h-20);
  for(const g of gains){ctx.fillStyle='#22c55e33';ctx.fillRect(g.start/total*width,20,(g.end-g.start)/total*width,h-20);ctx.fillStyle='#86efac';ctx.fillText(`${g.db>0?'+':''}${g.db}dB`,g.start/total*width+3,34);}
  if(gainMode){ctx.strokeStyle='#c084fc';ctx.lineWidth=2;ctx.strokeRect((+$('ceGainStart').value||0)/total*width,20,((+$('ceGainEnd').value||0)-(+$('ceGainStart').value||0))/total*width,h-20);ctx.lineWidth=1;}
  const maxPeak=Math.max(.001,...peaks.map(p=>Math.max(Math.abs(p[0]),Math.abs(p[1]))));ctx.strokeStyle='#38bdf8';ctx.beginPath();
  peaks.forEach((v,i)=>{const x=i/peaks.length*width;ctx.moveTo(x,90-v[1]/maxPeak*60);ctx.lineTo(x,90-v[0]/maxPeak*60);});ctx.stroke();
  ctx.fillStyle='#fbbf24';for(const x of [left,right]){ctx.fillRect(Math.min(width-2,Math.max(0,x-1)),20,2,h-20);ctx.fillRect(Math.min(width-12,Math.max(0,x-6)),20,12,16);}
  ctx.strokeStyle='#f8fafc';ctx.beginPath();const px=(player.currentTime||0)/total*width;ctx.moveTo(px,16);ctx.lineTo(px,h);ctx.stroke();
 };
 const syncInfo=()=>{if(!total)return;const s=+$('ceStart').value||0,e=+$('ceEnd').value||total;$('ceStartRange').value=s;$('ceEndRange').value=e;status.textContent=`完整 ${total.toFixed(2)} 秒 · 保留 ${Math.max(0,e-s).toFixed(2)} 秒`;draw();};
 const pos=ev=>Math.max(0,Math.min(total,(ev.clientX-canvas.getBoundingClientRect().left)/canvas.getBoundingClientRect().width*total));
 const loop=()=>{if(closed)return;if(playingSel&&player.currentTime>=selEnd){player.pause();playingSel=false;}draw();if(!player.paused)raf=requestAnimationFrame(loop);};
 player.onplay=()=>{cancelAnimationFrame(raf);loop();};player.ontimeupdate=()=>{if(playingSel&&player.currentTime>=selEnd){player.pause();playingSel=false;}draw();};
 $('ceZoom').onchange=draw;
 canvas.onpointerdown=ev=>{if(!total)return;const t=pos(ev);if(gainMode){gainAnchor=t;$('ceGainStart').value=t.toFixed(2);$('ceGainEnd').value=Math.min(total,t+.1).toFixed(2);drag='gain';canvas.setPointerCapture(ev.pointerId);player.pause();draw();return;}const tol=14/canvas.getBoundingClientRect().width*total;drag=Math.abs(t-+$('ceStart').value)<tol?'start':Math.abs(t-+$('ceEnd').value)<tol?'end':null;if(drag){canvas.setPointerCapture(ev.pointerId);player.pause();}else player.currentTime=t;draw();};
 canvas.onpointermove=ev=>{if(!drag)return;const t=pos(ev);if(drag==='gain'){$('ceGainStart').value=Math.min(gainAnchor,t).toFixed(2);$('ceGainEnd').value=Math.max(gainAnchor,t).toFixed(2);draw();return;}if(drag==='start')$('ceStart').value=Math.max(0,Math.min(t,+$('ceEnd').value-.5)).toFixed(2);else $('ceEnd').value=Math.min(total,Math.max(t,+$('ceStart').value+.5)).toFixed(2);syncInfo();};
 canvas.onpointerup=canvas.onpointercancel=()=>drag=null;
 $('ceStart').oninput=$('ceEnd').oninput=syncInfo;$('ceStartRange').oninput=()=>{$('ceStart').value=$('ceStartRange').value;syncInfo();};$('ceEndRange').oninput=()=>{$('ceEnd').value=$('ceEndRange').value;syncInfo();};
 $('ceMarkStart').onclick=()=>{$('ceStart').value=(player.currentTime||0).toFixed(2);syncInfo();};$('ceMarkEnd').onclick=()=>{$('ceEnd').value=(player.currentTime||0).toFixed(2);syncInfo();};
 $('ceGainMode').onclick=()=>{gainMode=!gainMode;$('ceGainMode').setAttribute('aria-pressed',String(gainMode));$('ceGainMode').textContent=gainMode?'拖动波形框选增益区':'在波形上框选增益区';draw();};
 $('ceGainAdd').onclick=()=>{const g={start:+$('ceGainStart').value,end:+$('ceGainEnd').value,db:+$('ceGainRegionDb').value};if(![g.start,g.end,g.db].every(Number.isFinite)||g.end-g.start<.05||g.db<-24||g.db>18||g.db===0)return toast('选区需>=0.05秒，增益-24~+18dB且非0');if(gains.some(a=>g.start<a.end&&g.end>a.start))return toast('增益选区不能重叠');gains.push(g);gains.sort((a,b)=>a.start-b.start);gainMode=false;$('ceGainMode').setAttribute('aria-pressed','false');$('ceGainMode').textContent='在波形上框选增益区';renderGains();draw();};
 $('cePreview').onclick=async()=>{
  try{status.textContent='正在合成编辑预览…';const res=await api('api/custom/preview-audio',{asset:srcAsset,start:+$('ceStart').value,end:+$('ceEnd').value,gainDb:+$('ceGainDb').value,fadeIn:+$('ceFadeIn').value,fadeOut:+$('ceFadeOut').value,gains});
   player.src=res.upload.url;player.load();playingSel=false;await player.play();status.textContent=`预览就绪（${(res.upload.duration_ms/1000).toFixed(2)} 秒）`;
  }catch(e){status.textContent=e.message;}
 };
 $('ceConfirm').onclick=async()=>{
  try{$('ceConfirm').disabled=true;status.textContent='正在应用编辑并自动生成动作…';
   const updated=await api('api/custom/audio-edit',{id:w.id,revision:w.revision,source_asset_id:srcAsset,start:+$('ceStart').value,end:+$('ceEnd').value,gainDb:+$('ceGainDb').value,fadeIn:+$('ceFadeIn').value,fadeOut:+$('ceFadeOut').value,gains,motion_style:motionControl.getValue(),auto_prepare:true});
   replaceImportedWork(updated);d.close();if(['generating','publishing'].includes(updated.status))pollSingleImported(updated.id);
  }catch(e){status.textContent=e.message;}finally{$('ceConfirm').disabled=false;}
 };
 $('ceClose').onclick=()=>d.close();d.addEventListener('close',()=>{closed=true;cancelAnimationFrame(raf);player.pause();player.removeAttribute('src');},{once:true});
 d.showModal();
 try{
  const wf=await api('api/custom/waveform?asset='+encodeURIComponent(srcAsset));total=wf.duration;peaks=wf.peaks;
  $('ceStart').max=total;$('ceEnd').max=total;$('ceStartRange').max=total;$('ceEndRange').max=total;
  $('ceStart').value=ae.start??0;$('ceEnd').value=ae.end??total;$('ceGainEnd').value=total;
  player.src='custom-media/'+srcAsset+'.mp3';renderGains();syncInfo();
 }catch(e){status.textContent='波形加载失败：'+e.message;}
}
async function customHistory(){const data=await api('api/custom');const root=$('customWorks');root.replaceChildren();for(const group of data.groups||[]){const row=el('div',undefined,'release-card');row.append(el('strong','导入批次 · '+new Date(group.created*1000).toLocaleString('zh-CN')),el('p',group.error||group.status));const choose=el('button','选择此批次','button secondary');choose.onclick=async()=>{C.group=group.id;const detail=await api('api/custom/group?id='+encodeURIComponent(group.id));C.importedWorks=await Promise.all(detail.work_ids.map(id=>api('api/custom/detail?id='+encodeURIComponent(id))));C.batchStyle=structuredClone(C.importedWorks[0]?.data.motion_style||{type:'dialogue',intensity:'natural'});renderCurrentImportWorks();if(['generating','publishing'].includes(group.status))customGroupPoll(group.id);toast('已选择批次，可生成或发布');};row.append(choose);root.append(row);}for(const w of data.works){const row=el('div',undefined,'release-card');row.append(el('strong',w.data.title||role(w.data.main_role).short_name),el('p',`${w.data.purpose==='greeting'?'伙伴打招呼':w.data.performance_mode==='solo'?'单角色':'双角色'} · ${w.data.lines.length} 段 · ${w.status}`));const open=el('button','打开','button secondary');open.onclick=async()=>{if(C.dirty&&!confirm('放弃未保存修改？'))return;C.work=await api('api/custom/detail?id='+w.id);C.data=structuredClone(C.work.data);C.dirty=false;C.creationKind='generative';customDraw();if(['generating','publishing'].includes(C.work.status))customPoll(w.id);};row.append(open);root.append(row);}}
$('customNav').onclick=openCustom;$('customNew').onclick=customNew;$('customHistory').onclick=()=>customHistory().catch(e=>toast(e.message));$('customSave').onclick=()=>customSave().catch(e=>toast(e.message));$('customGenerate').onclick=()=>customAction('generate');if($('customRefineBtn'))$('customRefineBtn').onclick=()=>customAction('refine');if($('customRefineInput'))$('customRefineInput').onkeydown=e=>{if(e.key==='Enter'){e.preventDefault();customAction('refine');}};$('customPrepare').onclick=()=>customAction('prepare');$('customPublish').onclick=()=>customAction('publish');if($('customDevicePlay'))$('customDevicePlay').onclick=()=>openCustomDevicePlay(C.work?.id);
$('customModeGenerative').onclick=()=>{setCreationKind(C.creationKind==='generative'?null:'generative');customGate();};
$('customAdd').onclick=()=>{if(C.data.lines.length>=16)return toast('最多 16 段');C.data.lines.push({speaker_id:C.data.performance_mode==='pair'&&C.data.lines.at(-1)?.speaker_id===C.data.main_role?C.data.partner:C.data.main_role,text:'',emotion:'neutral',audio_source:'tts'});customDirty();customDraw();};for(const id of ['customTitle','customInstructions'])$(id).oninput=()=>{C.data=customData();customDirty();};for(const id of ['customMode','customMain','customPartner'])$(id).onchange=()=>{C.data=customData();if(C.data.performance_mode==='solo'){delete C.data.timing_mode;for(const l of C.data.lines){delete l.sync_group;delete l.start_offset_ms;}}if(C.data.performance_mode==='pair'&&C.data.partner===C.data.main_role)C.data.partner=S.catalog.roles.find(r=>r.id!==C.data.main_role).id;for(const l of C.data.lines)if(![C.data.main_role,C.data.partner].includes(l.speaker_id))l.speaker_id=C.data.main_role;if(C.data.purpose==='greeting'){const roles=[C.data.main_role,C.data.partner];C.data.lines=roles.map(r=>C.data.lines.find(l=>l.speaker_id===r)||{speaker_id:r,text:'',emotion:'neutral',audio_source:'tts'});}customDirty();customDraw();};for(const id of ['customTTS','customRate'])$(id).onchange=()=>{C.dirty=true;customGate();};
$('customImport').onclick=()=>{setCreationKind('json');customGate();$('customImportFiles').click();};$('customImportFiles').onchange=async()=>{try{const files=[...$('customImportFiles').files];if(files.length>20||files.reduce((n,f)=>n+f.size,0)>4*1024*1024)throw Error('最多 20 个文件、总计 4 MB');const payload=[];for(const f of files)payload.push({name:f.name,data:JSON.parse(await f.text())});const result=await api('api/custom/import',{files:payload});C.batchStyle=structuredClone(C.data?.motion_style||{type:'dialogue',intensity:'natural'});C.importedWorks=result.works;C.imported=result.works.map(w=>w.id);C.group=result.group_id;setCreationKind('json');customGate();renderCurrentImportWorks();toast(`解析成功：${result.works.length} 组自定义作品。请确认动作设置并生成。`);}catch(e){toast(e.message);}finally{$('customImportFiles').value='';}};
$('customImportAudio').onclick=()=>{if($('customMode').value==='pair'&&(!$('customPartner').value||$('customPartner').value===$('customMain').value))return toast('双角色创作请先选择两位不同的玩偶');setCreationKind('audio');customGate();$('customImportAudioFiles').click();};
if($('customImportLibrary'))$('customImportLibrary').onclick=()=>{if($('customMode').value==='pair'&&(!$('customPartner').value||$('customPartner').value===$('customMain').value))return toast('双角色创作请先选择两位不同的玩偶');openCustomMusicLibrary().catch(e=>toast(e.message));};
let CML_TRACKS=[],CML_SELECTED=new Set();
function renderCmlList(){
 const list=$('cmlList');if(!list)return;
 list.replaceChildren();
 const mainRole=$('customMain').value||C.data?.main_role||'woody';
 const targetDoll=role(mainRole)?.doll_id||'';
 const q=($('cmlSearch')?.value||'').trim().toLowerCase();
 const onlyRole=$('cmlFilterRole')?.checked;
 const filtered=CML_TRACKS.filter(t=>{
  if(onlyRole&&targetDoll&&Array.isArray(t.doll_ids)&&!t.doll_ids.includes(targetDoll))return false;
  if(q&&!(t.title||'').toLowerCase().includes(q))return false;
  return true;
 });
 $('cmlStatus').textContent=`共 ${filtered.length} 首可选曲目，已选 ${CML_SELECTED.size} 首`;
 if(!filtered.length){list.append(el('p','暂无匹配的音乐库曲目，可取消「仅显示适配当前角色」或先到音乐库上传。','micro'));return;}
 for(const t of filtered){
  const card=el('div',undefined,'release-card');
  const row=el('div',undefined,'ce-toolbar');
  const chk=document.createElement('input');chk.type='checkbox';chk.checked=CML_SELECTED.has(t.id);
  chk.onchange=()=>{if(chk.checked)CML_SELECTED.add(t.id);else CML_SELECTED.delete(t.id);$('cmlStatus').textContent=`共 ${filtered.length} 首可选曲目，已选 ${CML_SELECTED.size} 首`;};
  const dur=t.duration_ms?`${(t.duration_ms/1000).toFixed(1)}s`:'';
  const lbl=el('strong',`${t.title} ${dur?'('+dur+')':''}`);lbl.style.cursor='pointer';lbl.onclick=()=>{chk.checked=!chk.checked;chk.onchange();};
  row.append(chk,lbl);
  const audio=el('audio');audio.controls=true;audio.preload='none';audio.src=t.audio_url||('music-library-media/'+t.id+'.mp3');
  card.append(row,audio);list.append(card);
 }
}
async function openCustomMusicLibrary(){
 setCreationKind('library');customGate();
 CML_SELECTED=new Set();
 const d=$('customMusicLibraryDialog');
 $('cmlStatus').textContent='正在加载音乐库…';
 if(d&&!d.open)d.showModal();
 const data=await api('api/music-library');
 CML_TRACKS=data.tracks||[];
 renderCmlList();
}
if($('cmlSearch'))$('cmlSearch').oninput=renderCmlList;
if($('cmlFilterRole'))$('cmlFilterRole').onchange=renderCmlList;
if($('cmlClose'))$('cmlClose').onclick=()=>$('customMusicLibraryDialog').close();
if($('cmlConfirm'))$('cmlConfirm').onclick=async()=>{
 const ids=[...CML_SELECTED];
 if(!ids.length)return toast('请至少选择一首音乐');
 $('cmlConfirm').disabled=true;
 try{
  const mode=$('customMode').value==='pair'?'pair':'solo';
  const mainRole=$('customMain').value||C.data?.main_role||'woody';
  const partnerRole=mode==='pair'?($('customPartner').value||C.data?.partner||null):null;
  if(mode==='pair'&&(!partnerRole||partnerRole===mainRole))throw Error('双角色创作请选择两位不同的玩偶');
  const title=($('customTitle').value||'').trim();
  const ms=C.data?.motion_style||{type:'music',intensity:'intense'};
  const result=await api('api/custom/import-music-library',{music_ids:ids,performance_mode:mode,main_role:mainRole,partner:partnerRole,title,motion_style:ms});
  C.batchStyle=structuredClone(ms);
  C.importedWorks=result.works;
  C.imported=result.works.map(w=>w.id);
  C.group=result.group_id;
  $('customMusicLibraryDialog').close();
  renderCurrentImportWorks();
  const who=mode==='pair'?`${role(mainRole).short_name} × ${role(partnerRole).short_name}双角色`:role(mainRole).short_name;
  toast(`已从音乐库导入 ${result.works.length} 首音乐（${who}），点击生成动作即可查看主从焦点分段。`);
 }catch(e){toast(e.message);}
 finally{$('cmlConfirm').disabled=false;}
};$('customImportAudioFiles').onchange=async()=>{const files=[...$('customImportAudioFiles').files];if(!files.length)return;const mode=$('customMode').value==='pair'?'pair':'solo';const mainRole=$('customMain').value||C.data?.main_role||'woody';const partnerRole=mode==='pair'?($('customPartner').value||C.data?.partner||null):null;if(mode==='pair'&&(!partnerRole||partnerRole===mainRole))return toast('双角色创作请选择两位不同的玩偶');if(files.length>200)return toast('单批最多导入 200 个音频');if(files.some(f=>f.size>64*1024*1024))return toast('单个音频最大 64 MB');setCreationKind('audio');C.busy=true;customGate();try{const baseTitle=($('customTitle').value||'').trim();const ms=C.data?.motion_style||{type:'dialogue',intensity:'natural'};const entries=[];for(let i=0;i<files.length;i++){const f=files[i];$('customStatus').textContent=`正在上传音频 (${i+1}/${files.length})：${f.name}`;const response=await fetch('api/custom/upload',{method:'POST',headers:{'X-Studio-Request':'1','Content-Type':'application/octet-stream'},body:f});const a=await response.json();if(!response.ok)throw Error(`${f.name}：${a.error}`);const stem=f.name.replace(/\.[^.]+$/,'');const title=(files.length===1&&baseTitle?baseTitle:baseTitle?`${baseTitle}_${stem}`:stem).slice(0,100);const entry={creation_mode:'custom',performance_mode:mode,main_role:mainRole,partner:partnerRole,title,lines:[{speaker_id:mainRole,audio_source:'upload',audio_asset_id:a.fingerprint,emotion:'neutral',text:''}]};if(mode==='solo')entry.motion_style=ms;entries.push(entry);}const result=await api('api/custom/import',{files:[{name:'audio-import.json',data:{schema_version:2,entries}}]});C.batchStyle=structuredClone(C.data?.motion_style||{type:'dialogue',intensity:'natural'});C.importedWorks=result.works;C.imported=result.works.map(w=>w.id);C.group=result.group_id;renderCurrentImportWorks();const who=mode==='pair'?`${role(mainRole).short_name} × ${role(partnerRole).short_name}双角色`:`${role(mainRole).short_name}单角色`;toast(`已导入 ${result.works.length} 条音频（${who}），可确认生成动作。`);}catch(e){toast(e.message);}finally{$('customImportAudioFiles').value='';C.busy=false;customGate();}};
async function customBatch(action){if(C.busy||!C.group)return;C.busy=true;customGate();try{const group=await api('api/custom/group/start',{id:C.group,action,model:$('customTTS').value,rate:Number($('customRate').value)});customGroupPoll(group.id);toast('批次任务已在后台启动，关闭页面后仍会继续。');}catch(e){toast(e.message);}finally{C.busy=false;customGate();}}
async function customGroupPoll(id){clearTimeout(C.groupTimer);C.groupTimer=setTimeout(async()=>{try{const group=await api('api/custom/group?id='+id);if(C.importedWorks.length){for(let i=0;i<C.importedWorks.length;i++){C.importedWorks[i]=await api('api/custom/detail?id='+encodeURIComponent(C.importedWorks[i].id));}renderCurrentImportWorks();}else await customHistory();if(['generating','publishing'].includes(group.status))customGroupPoll(id);else toast(group.error||'批次处理完成，可试听或发布');}catch(e){toast(e.message);}},2000);}
if($('customBatchPrepare'))$('customBatchPrepare').onclick=()=>customBatch('prepare');if($('customBatchPublish'))$('customBatchPublish').onclick=()=>customBatch('publish');

async function openCustomWork(id){if(C.dirty&&!confirm('放弃未保存修改？'))return;if(!await openCustom())return;C.work=await api('api/custom/detail?id='+encodeURIComponent(id));C.data=structuredClone(C.work.data);C.dirty=false;C.creationKind='generative';customDraw();if(['generating','publishing'].includes(C.work.status))customPoll(id);}

$('customParseText').onclick=async()=>{try{const result=await api('api/custom/parse-text',{data:customData(),text:$('customScript').value});C.data=result.data;customDirty();customDraw();toast('已按角色编排，未调用模型；请检查后保存');}catch(e){toast(e.message);}};

$('customPurpose').onchange=()=>{C.data=customData();if(C.data.purpose==='greeting'){C.data.performance_mode='pair';C.data.partner=C.data.partner||$('customPartner').value;const roles=[C.data.main_role,C.data.partner];C.data.lines=roles.map(r=>C.data.lines.find(l=>l.speaker_id===r)||{speaker_id:r,text:'',emotion:'neutral',audio_source:'tts'});}customDirty();customDraw();};
if($('customScenePackage'))$('customScenePackage').onchange=()=>{C.data=customData();customDirty();customDraw();};

if($('customBatchApplyStyle'))$('customBatchApplyStyle').onclick=async()=>{
 if(C.busy)return;C.busy=true;customGate();let count=0,skipped=0;
 try{const ms=readBatchMotionStyle();for(const w of [...C.importedWorks]){
  if(w.status==='published'||['generating','publishing'].includes(w.status)){skipped++;continue;}
  const matched=motionStyleForContext(ms,w.data.main_role,w.data.performance_mode);
  if(matched.algorithm!==ms.algorithm){skipped++;continue;}
  const updated=await api('api/custom/save',{id:w.id,revision:w.revision,data:{...structuredClone(w.data),motion_style:ms}});replaceImportedWork(updated);count++;
 }toast(`已应用到 ${count} 条作品${skipped?'，跳过 '+skipped+' 条已发布或不适配作品':''}，请生成动作。`);
 }catch(e){toast(e.message);}finally{C.busy=false;customGate();renderCurrentImportWorks();}
};

const CDP={workId:null,ws:null,sn:null};
function cdpCloseWs(){if(CDP.ws){try{CDP.ws.close();}catch{}CDP.ws=null;CDP.sn=null;}}
async function cdpRefreshDevices(){
 const res=await api('api/debug/devices');
 const devices=res.devices||[];
 const sel=$('cdpDevice');
 const prev=sel.value;
 sel.replaceChildren();
 if(!devices.length){
  sel.append(el('option','未检测到在线设备',''));
  sel.disabled=true;
  $('cdpPlay').disabled=true;
  $('cdpStop').disabled=true;
  $('cdpStatus').textContent='当前没有在线设备。请在手机 App 中开启「实机舵机调试 (WS)」并连接玩偶后，点击「刷新设备」。';
  cdpCloseWs();
  return [];
 }
 sel.disabled=false;
 for(const d of devices){
  const opt=document.createElement('option');
  opt.value=d.sn;
  opt.textContent=d.doll_id?`${d.sn} (${d.doll_id})`:d.sn;
  sel.append(opt);
 }
 if(devices.some(d=>d.sn===prev))sel.value=prev;
 $('cdpPlay').disabled=false;
 $('cdpStop').disabled=false;
 $('cdpStatus').textContent=`已连接在线设备：${sel.value}`;
 return devices;
}
function cdpEnsureWs(sn){
 if(CDP.ws&&CDP.ws.readyState===1&&CDP.sn===sn)return Promise.resolve(CDP.ws);
 cdpCloseWs();
 const proto=location.protocol==='https:'?'wss:':'ws:';
 const base=location.pathname.replace(/\/[^/]*$/,'');
 const url=`${proto}//${location.host}${base}/ws/console?sn=${encodeURIComponent(sn)}`;
 return new Promise((resolve,reject)=>{
  const ws=new WebSocket(url);
  CDP.ws=ws;CDP.sn=sn;
  ws.onopen=()=>resolve(ws);
  ws.onerror=()=>reject(new Error('控制台 WebSocket 连接失败'));
  ws.onclose=()=>{if(CDP.ws===ws){CDP.ws=null;CDP.sn=null;}};
  ws.onmessage=ev=>{
   try{
    const m=JSON.parse(ev.data);
    if(m.type==='state')$('cdpStatus').textContent=m.online?`设备 ${m.sn||sn} 在线`:'设备已离线';
    else if(m.type==='ack')$('cdpStatus').textContent=`设备响应：${m.cmd||''} ${m.ok===false?'失败':(m.msg||'成功')}`;
    else if(m.type==='error')$('cdpStatus').textContent=`错误：${m.msg||m.error||'未知错误'}`;
   }catch{}
  };
 });
}
async function cdpPlayAction(){
 const sn=$('cdpDevice').value;
 if(!sn)throw Error('请先连接设备');
 $('cdpStatus').textContent='正在准备音轨与动作并下发到设备…';
 const tracks=await api('api/custom/debug-tracks',{id:CDP.workId});
 const ws=await cdpEnsureWs(sn);
 ws.send(JSON.stringify({cmd:'action_play',audio_url:tracks.device_audio_url||tracks.audio_url,action_url:tracks.device_action_url||tracks.action_url}));
 $('cdpStatus').textContent=`已向 ${sn} 下发实机播放指令`;
}
async function openCustomDevicePlay(workId){
 if(!workId)return toast('请先保存并生成作品');
 CDP.workId=workId;
 try{
  const devices=await cdpRefreshDevices();
  if(!$('customDevicePlayDialog').open)$('customDevicePlayDialog').showModal();
  if(devices.length)await cdpPlayAction();
 }catch(e){
  $('cdpStatus').textContent=e.message;
  if(!$('customDevicePlayDialog').open)$('customDevicePlayDialog').showModal();
 }
}
if($('cdpClose'))$('cdpClose').onclick=()=>{cdpCloseWs();$('customDevicePlayDialog').close();};
if($('customDevicePlayDialog'))$('customDevicePlayDialog').onclose=()=>cdpCloseWs();
if($('cdpRefresh'))$('cdpRefresh').onclick=()=>cdpRefreshDevices().catch(e=>{$('cdpStatus').textContent=e.message;});
if($('cdpPlay'))$('cdpPlay').onclick=()=>cdpPlayAction().catch(e=>{$('cdpStatus').textContent=e.message;});
if($('cdpStop'))$('cdpStop').onclick=async()=>{
 try{const sn=$('cdpDevice').value;if(!sn)return;const ws=await cdpEnsureWs(sn);ws.send(JSON.stringify({cmd:'stop'}));$('cdpStatus').textContent=`已向 ${sn} 发送停止指令`;}
 catch(e){$('cdpStatus').textContent=e.message;}
};
