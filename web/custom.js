'use strict';
const C={work:null,data:null,dirty:false,busy:false,timer:null,imported:[],importedWorks:[],group:null,groupTimer:null,creationKind:null,batchStyle:null,batchMotionControl:null};
function customData(){return {creation_mode:'custom',purpose:$('customPurpose').value||'content',performance_mode:$('customMode').value||'solo',main_role:$('customMain').value||'woody',partner:$('customMode').value==='pair'?$('customPartner').value:null,title:$('customTitle').value||'',instructions:$('customInstructions').value||'',lines:C.data.lines,...(C.data.motion_style?{motion_style:C.data.motion_style}:{}),...(C.data.audio_edit?{audio_edit:C.data.audio_edit}:{}),...timingFields(C.data)};}
function customDirty(){C.dirty=true;customGate();}
function setCreationKind(kind){C.creationKind=kind;$('customGenerativePanel').hidden=kind!=='generative';const map=[['customImportAudio',kind==='audio','aria-pressed'],['customImport',kind==='json','aria-pressed'],['customModeGenerative',kind==='generative','aria-expanded']];for(const [id,on,attr] of map){const n=$(id);n.classList?.toggle('is-active',on);n.setAttribute?.(attr,on?'true':'false');}}
function customGate(){$('customGenerativePanel').hidden=C.creationKind!=='generative';$('customPartnerLabel').hidden=C.data?.performance_mode!=='pair';const uploadOnly=!!C.data?.lines?.length&&C.data.lines.every(l=>l.audio_source==='upload');for(const id of ['customLLMLabel','customTTSLabel','customRateLabel','customInstructionsLabel','customScriptPanel','customGenerate'])$(id).hidden=uploadOnly;$('customPrepare').textContent=uploadOnly?'匹配动作':'生成音频与动作';$('customPublish').textContent=C.work?.status==='published'?'再次发布':C.work?.publish_channel==='app_free'?'发布到 App 免费内容':'发布到设备';const pair=C.data?.performance_mode==='pair';$('customGenerate').textContent=pair?'根据背景生成／续写双机同播':'生成／续写台词';$('customGenerationHint').hidden=uploadOnly||C.data?.purpose==='greeting';$('customGenerationHint').textContent=pair?'选好主角和伙伴，填写背景，再生成双机同播台词。系统自动编排轮流说话与同时开口，生成音频与动作后可组合试听。':'选择一位主角，填写创作需求或粘贴台词，即可生成单角色音频与动作；所有段落由当前角色按顺序独自表演，无需伙伴设备。';$('customInstructions').placeholder=pair?'例如：胡迪鼓励巴斯冒险，最后两人齐声喊出发！':'例如：胡迪为小朋友送上生日祝福，先夸他勇敢，再鼓励他快乐成长。也可直接粘贴单角色剧本。';const busy=C.busy||['generating','publishing'].includes(C.work?.status);for(const id of ['customSave','customGenerate','customPrepare','customNew','customAdd','customImport','customImportAudio','customModeGenerative','customHistory','customBatchPrepare','customBatchPublish','customBatchApplyStyle','customParseText'])if($(id))$(id).disabled=busy;$('customPublish').disabled=busy||C.dirty||!['ready','published'].includes(C.work?.status);if($('customDevicePlay'))$('customDevicePlay').disabled=busy||C.dirty||!['ready','published'].includes(C.work?.status);const guide={audio:'向导：当前为「音频导入」（仅单人模式），支持多选 0.5 秒～30 分钟音频（单文件最大 64 MB）；导入后在下方批次中生成动作并一键发布至 App 免费内容。',json:'向导：当前为「JSON 导入」，请选择 schema_version=2 的自定义作品 JSON 文件（最多 20 个、共 4 MB），导入后生成音频与动作并发布。',generative:'向导：当前为「生成式创作」，可填写背景并生成／续写台词，或粘贴剧本、逐段上传音频，完成后保存并生成音频与动作。'}[C.creationKind]||'向导：先在上方确认表演人数（默认单人）、主角与标题（选填），再选择创作方式——「音频导入」用于直传音频发布，「JSON 导入」用于批量导入，「生成式创作」可展开编写背景与对白。';$('customStatus').textContent=C.work||C.dirty?(C.dirty?'有未保存修改 · ':'')+(C.work?.error||({draft:'草稿 · 修改设置后请先生成动作，再发布',generating:uploadOnly?'正在匹配动作':'音频与动作正在后台处理',ready:'音频与动作已就绪，可发布',publishing:'发布中',published:'已发布',failed:'处理失败，可重试'}[C.work?.status]||guide)):guide;document.querySelectorAll('#customStudio input,#customStudio select,#customStudio textarea,#customLines button,#customStudio .motion-style-editor button').forEach(n=>n.disabled=busy);syncImportedControls(busy);if(C.data?.purpose==='greeting'){$('customMode').disabled=true;$('customAdd').disabled=true;$('customGenerate').hidden=true;for(const id of ['customLLMLabel','customInstructionsLabel','customScriptPanel'])$(id).hidden=true;}}
function syncImportedControls(busy){for(const row of document.querySelectorAll('#customWorks [data-work-id]')){const w=C.importedWorks.find(w=>w.id===row.dataset.workId);const locked=busy||['generating','publishing'].includes(w?.status);row.querySelectorAll('button,input,select,textarea').forEach(n=>n.disabled=locked);}}
function customOptions(id,roles,selected){const s=$(id);s.replaceChildren();for(const r of roles){const o=el('option',r.short_name);o.value=r.id;s.append(o);}s.value=selected;}
async function openCustom(){if(!S.catalog||S.busy||!canLeave())return false;document.querySelector('.workspace-grid').hidden=true;document.querySelector('.intro').hidden=true;$('releaseCenter').hidden=true;$('customStudio').hidden=false;for(const id of ['editorNav','releasesNav'])$(id).classList.remove('nav-current');$('customNav').classList.add('nav-current');if(location.hash!=='#custom')history.replaceState(null,'','#custom');if(!C.data)customNew();return true;}
function customNew(){if(C.dirty&&!confirm('放弃未保存修改？'))return;clearTimeout(C.timer);C.work=null;C.dirty=false;C.creationKind=null;C.data={purpose:'content',performance_mode:'solo',main_role:'woody',partner:null,title:'',instructions:'',lines:[{speaker_id:'woody',emotion:'neutral',text:'',audio_source:'tts'}]};customDraw();}
function customDraw(){const d=C.data;drawCustomMotionSettings();setCreationKind(C.creationKind);$('customPurpose').value=d.purpose||'content';$('customMode').value=d.performance_mode||'solo';customOptions('customMain',S.catalog.roles,d.main_role);customOptions('customPartner',S.catalog.roles.filter(r=>r.id!==d.main_role),d.partner||S.catalog.roles.find(r=>r.id!==d.main_role).id);$('customPartnerLabel').hidden=d.performance_mode!=='pair';$('customTitle').value=d.title;$('customInstructions').value=d.instructions||'';
 for(const [id,items,defaultId] of [['customLLM',S.catalog.llm_models,S.catalog.model],['customTTS',S.catalog.tts_models,'qwen-audio-3.1-tts-flash']]){const select=$(id),selected=C.work?.[id==='customTTS'?'model':'llm_model']||select.value||defaultId;select.replaceChildren();for(const m of items){const option=el('option',m.name||m.id||m);option.value=m.id||m;select.append(option);}select.value=[...select.options].some(o=>o.value===selected)?selected:defaultId;}
 const root=$('customLines');root.replaceChildren();d.lines.forEach((line,i)=>{const box=el('div',undefined,'line-card');const head=el('div',undefined,'line-heading');head.append(el('strong',`第 ${i+1} 段`));const speaker=el('select');for(const r of S.catalog.roles.filter(r=>[d.main_role,d.partner].includes(r.id))){const o=el('option',r.short_name);o.value=r.id;speaker.append(o);}speaker.value=line.speaker_id;speaker.onchange=()=>{line.speaker_id=speaker.value;customDirty();};const emotion=el('select');for(const e of S.catalog.emotions){const o=el('option',emotionLabel(e));o.value=e;emotion.append(o);}emotion.value=line.emotion;emotion.onchange=()=>{line.emotion=emotion.value;delete line.qwen_tts_text;customDirty();};head.append(speaker);if(line.audio_source!=='upload')head.append(emotion);
 const up=el('button','上移','button secondary');up.disabled=i===0;up.onclick=()=>{if(i){[d.lines[i-1],d.lines[i]]=[d.lines[i],d.lines[i-1]];customDirty();customDraw();}};const remove=el('button','删除','button secondary');remove.onclick=()=>{if(d.lines.length>1){d.lines.splice(i,1);customDirty();customDraw();}};if(d.purpose!=='greeting')head.append(up,remove);box.append(head);
 const area=el('textarea');area.rows=3;area.maxLength=140;area.value=line.text;area.placeholder='输入确定的台词；上传音频可补充转写，修改文字不会改变录音';area.oninput=()=>{line.text=area.value;delete line.qwen_tts_text;customDirty();};if(line.audio_source==='upload'){const notes=el('details');notes.append(el('summary','备注（选填，不影响音频）'),area);area.placeholder='可留空，不需要填写台词';box.append(notes);}else box.append(area);
 const details=el('details');details.append(el('summary','情绪与拟声标签'));const markup=el('textarea');markup.value=line.qwen_tts_text||'';markup.rows=2;markup.maxLength=1000;markup.oninput=()=>{line.qwen_tts_text=markup.value;customDirty();};const palette=el('select');const hint=el('option','插入标签…');hint.value='';palette.append(hint);for(const tag of [...S.catalog.emotions.filter(e=>e!=='neutral'),...(S.catalog.rich_tags||[])]){const o=el('option',`${S.catalog.emotion_labels?.[tag]||S.catalog.rich_labels?.[tag]||tag} [${tag}]`);o.value=tag;palette.append(o);}palette.onchange=()=>{if(palette.value){markup.value=(markup.value||line.text)+'['+palette.value+']';line.qwen_tts_text=markup.value;palette.value='';customDirty();}};details.append(markup,palette);if(line.audio_source!=='upload')box.append(details);
 const actions=el('div',undefined,'release-actions');const file=el('input');file.type='file';file.accept='.mp3,.wav,.m4a,audio/mpeg,audio/wav,audio/mp4';file.hidden=true;const upload=el('button',line.audio_source==='upload'?'替换上传音频':'上传音频','button secondary');upload.onclick=()=>file.click();file.onchange=async()=>{if(!file.files.length)return;C.busy=true;customGate();try{const f=file.files[0];if(f.size>64*1024*1024)throw Error('音频最大 64 MB');const response=await fetch('api/custom/upload',{method:'POST',headers:{'X-Studio-Request':'1','Content-Type':'application/octet-stream'},body:f});const a=await response.json();if(!response.ok)throw Error(a.error);line.audio_source='upload';line.audio_asset_id=a.fingerprint;line.emotion='neutral';delete line.qwen_tts_text;C.dirty=true;customDraw();}catch(e){toast(e.message);}finally{C.busy=false;customGate();}};actions.append(upload,file);if(line.audio_source==='upload'){const tts=el('button','改为 TTS','button secondary');tts.onclick=()=>{line.audio_source='tts';delete line.audio_asset_id;customDirty();customDraw();};actions.append(tts,el('span','使用上传原声，不重新配音','micro'));}box.append(actions);
 const ready=C.work?.audio?.[i],url=!C.dirty&&C.work?.motions?.[i]?.url?C.work.motions[i].url:line.audio_source==='upload'?'custom-media/'+line.audio_asset_id+'.mp3':!C.dirty?ready?.url:null;if(url){const audio=el('audio');audio.controls=true;audio.preload='none';audio.src=url;box.append(audio);}const motion=!C.dirty?C.work?.motions?.[i]:null;if(motion)box.append(el('p',typeof motionResultText==='function'?motionResultText(motion):motion.source_action,'micro'));if(typeof appendMotionPreview==='function'&&!C.dirty)appendMotionPreview(box,C.work,motion,i+1);root.append(box);});timingEditor(root,d,customDirty,()=>{if(C.dirty)throw Error('请先保存修改并确认音频就绪');return d.lines.map((l,i)=>{const a=C.work?.audio?.[i];return l.audio_source==='upload'?'custom-media/'+l.audio_asset_id+'.mp3':a?.url;});});customGate();}
async function customSave(){const data=customData();if(C.work&&!C.dirty&&JSON.stringify(data)===JSON.stringify(C.work.data))return C.work;C.work=await api('api/custom/save',{id:C.work?.id,revision:C.work?.revision||0,data});C.data=structuredClone(C.work.data);C.dirty=false;customDraw();return C.work;}
async function customAction(action){if(C.busy)return;C.busy=true;customGate();try{if(action!=='publish')await customSave();const w=await api('api/custom/'+action,{id:C.work.id,revision:C.work.revision,model:$(action==='generate'?'customLLM':'customTTS').value,rate:Number($('customRate').value)});C.work=w;C.data=structuredClone(w.data);C.dirty=false;customDraw();if(['generating','publishing'].includes(w.status))customPoll(w.id);}catch(e){toast(e.message);}finally{C.busy=false;customGate();}}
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
function renderCurrentImportWorks(){
 if(typeof el!=='function')return;
 drawBatchMotionSettings();
 const root=$('customWorks');root.replaceChildren();
 const statusMap={draft:'待确认生成动作',generating:'正在生成匹配动作…',ready:'动作已生成，可发布',publishing:'正在发布…',published:'已发布到 App 免费内容',failed:'处理失败，可重试'};
 for(const w of C.importedWorks){
  const row=el('div',undefined,'release-card');row.dataset.workId=w.id;
  const info=w.audio?.[0],dur=info?.duration_ms?(info.duration_ms/1000).toFixed(1)+' 秒':'';
  row.append(el('strong',`${w.data.title||role(w.data.main_role).short_name}${dur?' · '+dur:''}`),el('p',w.error||statusMap[w.status]||w.status));
  const busy=C.busy||['generating','publishing'].includes(w.status);
  if(w.data.performance_mode==='solo'){
   const editor=el('div');
   if(typeof renderMotionStyle==='function')renderMotionStyle(editor,w.data.motion_style,w.data.main_role,'solo',async ms=>{
    editor.querySelectorAll('button,input,select').forEach(n=>n.disabled=true);
    try{const updated=await api('api/custom/save',{id:w.id,revision:w.revision,data:{...structuredClone(w.data),motion_style:ms}});replaceImportedWork(updated);}catch(e){toast(e.message);renderCurrentImportWorks();}
   },w.motions?.[0]?.diagnostics?.arrangement_plan);
   editor.querySelectorAll?.('button,input,select').forEach(n=>n.disabled=busy);row.append(editor);
  }
  const ctrls=el('div',undefined,'custom-work-controls');
  if(w.data.performance_mode==='solo'&&w.data.lines?.[0]?.audio_source==='upload'){
   const editBtn=el('button','编辑音轨','button secondary');editBtn.disabled=busy;editBtn.onclick=()=>openAudioEditDialog(w);ctrls.append(editBtn);
  }
  const generate=el('button','生成此风格动作','button secondary');generate.disabled=busy;
  generate.onclick=async()=>{generate.disabled=true;try{const next=await api('api/custom/prepare',{id:w.id,revision:w.revision,model:$('customTTS').value,rate:Number($('customRate').value)||1});replaceImportedWork(next);pollSingleImported(w.id);}catch(e){toast(e.message);generate.disabled=false;}};ctrls.append(generate);
  if(['ready','published'].includes(w.status)){const pubBtn=el('button',w.status==='published'?'再次发布到 App':'发布新动作到 App','button primary');pubBtn.disabled=busy;pubBtn.onclick=async()=>{pubBtn.disabled=true;try{const next=await api('api/custom/publish',{id:w.id,revision:w.revision,model:w.model,rate:w.rate});replaceImportedWork(next);pollSingleImported(w.id);}catch(e){toast(e.message);pubBtn.disabled=false;}};const playBtn=el('button','实机播放','button secondary');playBtn.disabled=busy;playBtn.onclick=()=>openCustomDevicePlay(w.id);ctrls.append(pubBtn,playBtn);}
  row.append(ctrls);
  const url=w.motions?.[0]?.url||(w.data.lines?.[0]?.audio_source==='upload'?'custom-media/'+w.data.lines[0].audio_asset_id+'.mp3':null);
  if(url){const audio=el('audio');audio.controls=true;audio.preload='none';audio.src=url;row.append(audio);}
  if(w.motions?.[0])row.append(el('p',typeof motionResultText==='function'?motionResultText(w.motions[0]):w.motions[0].source_action,'micro'));
  if(typeof appendMotionPreview==='function')appendMotionPreview(row,w,w.motions?.[0]);root.append(row);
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
$('customNav').onclick=openCustom;$('customNew').onclick=customNew;$('customHistory').onclick=()=>customHistory().catch(e=>toast(e.message));$('customSave').onclick=()=>customSave().catch(e=>toast(e.message));$('customGenerate').onclick=()=>customAction('generate');$('customPrepare').onclick=()=>customAction('prepare');$('customPublish').onclick=()=>customAction('publish');if($('customDevicePlay'))$('customDevicePlay').onclick=()=>openCustomDevicePlay(C.work?.id);
$('customModeGenerative').onclick=()=>{setCreationKind(C.creationKind==='generative'?null:'generative');customGate();};
$('customAdd').onclick=()=>{if(C.data.lines.length>=16)return toast('最多 16 段');C.data.lines.push({speaker_id:C.data.performance_mode==='pair'&&C.data.lines.at(-1)?.speaker_id===C.data.main_role?C.data.partner:C.data.main_role,text:'',emotion:'neutral',audio_source:'tts'});customDirty();customDraw();};for(const id of ['customTitle','customInstructions'])$(id).oninput=()=>{C.data=customData();customDirty();};for(const id of ['customMode','customMain','customPartner'])$(id).onchange=()=>{C.data=customData();if(C.data.performance_mode==='solo'){delete C.data.timing_mode;for(const l of C.data.lines){delete l.sync_group;delete l.start_offset_ms;}}if(C.data.performance_mode==='pair'&&C.data.partner===C.data.main_role)C.data.partner=S.catalog.roles.find(r=>r.id!==C.data.main_role).id;for(const l of C.data.lines)if(![C.data.main_role,C.data.partner].includes(l.speaker_id))l.speaker_id=C.data.main_role;if(C.data.purpose==='greeting'){const roles=[C.data.main_role,C.data.partner];C.data.lines=roles.map(r=>C.data.lines.find(l=>l.speaker_id===r)||{speaker_id:r,text:'',emotion:'neutral',audio_source:'tts'});}customDirty();customDraw();};for(const id of ['customTTS','customRate'])$(id).onchange=()=>{C.dirty=true;customGate();};
$('customImport').onclick=()=>{setCreationKind('json');customGate();$('customImportFiles').click();};$('customImportFiles').onchange=async()=>{try{const files=[...$('customImportFiles').files];if(files.length>20||files.reduce((n,f)=>n+f.size,0)>4*1024*1024)throw Error('最多 20 个文件、总计 4 MB');const payload=[];for(const f of files)payload.push({name:f.name,data:JSON.parse(await f.text())});const result=await api('api/custom/import',{files:payload});C.batchStyle=structuredClone(C.data?.motion_style||{type:'dialogue',intensity:'natural'});C.importedWorks=result.works;C.imported=result.works.map(w=>w.id);C.group=result.group_id;setCreationKind('json');customGate();renderCurrentImportWorks();toast(`解析成功：${result.works.length} 组自定义作品。请确认动作设置并生成。`);}catch(e){toast(e.message);}finally{$('customImportFiles').value='';}};
$('customImportAudio').onclick=()=>{if($('customMode').value==='pair')return toast('音频批量导入当前支持单人模式；双人请切换为「单人」或使用「生成式创作」');setCreationKind('audio');customGate();$('customImportAudioFiles').click();};$('customImportAudioFiles').onchange=async()=>{const files=[...$('customImportAudioFiles').files];if(!files.length)return;if($('customMode').value==='pair')return toast('音频批量导入当前支持单人模式；双人请切换为「单人」或使用「生成式创作」');if(files.length>200)return toast('单批最多导入 200 个音频');if(files.some(f=>f.size>64*1024*1024))return toast('单个音频最大 64 MB');setCreationKind('audio');C.busy=true;customGate();try{const mainRole=$('customMain').value||C.data?.main_role||'woody';const baseTitle=($('customTitle').value||'').trim();const ms=C.data?.motion_style||{type:'dialogue',intensity:'natural'};const entries=[];for(let i=0;i<files.length;i++){const f=files[i];$('customStatus').textContent=`正在上传音频 (${i+1}/${files.length})：${f.name}`;const response=await fetch('api/custom/upload',{method:'POST',headers:{'X-Studio-Request':'1','Content-Type':'application/octet-stream'},body:f});const a=await response.json();if(!response.ok)throw Error(`${f.name}：${a.error}`);const stem=f.name.replace(/\.[^.]+$/,'');const title=(files.length===1&&baseTitle?baseTitle:baseTitle?`${baseTitle}_${stem}`:stem).slice(0,100);entries.push({creation_mode:'custom',performance_mode:'solo',main_role:mainRole,partner:null,title,motion_style:ms,lines:[{speaker_id:mainRole,audio_source:'upload',audio_asset_id:a.fingerprint,emotion:'neutral',text:''}]});}const result=await api('api/custom/import',{files:[{name:'audio-import.json',data:{schema_version:2,entries}}]});C.batchStyle=structuredClone(C.data?.motion_style||{type:'dialogue',intensity:'natural'});C.importedWorks=result.works;C.imported=result.works.map(w=>w.id);C.group=result.group_id;renderCurrentImportWorks();toast(`已导入 ${result.works.length} 条音频（${role(mainRole).short_name}单角色），可编辑音轨或确认生成动作。`);}catch(e){toast(e.message);}finally{$('customImportAudioFiles').value='';C.busy=false;customGate();}};
async function customBatch(action){if(C.busy||!C.group)return;C.busy=true;customGate();try{const group=await api('api/custom/group/start',{id:C.group,action,model:$('customTTS').value,rate:Number($('customRate').value)});customGroupPoll(group.id);toast('批次任务已在后台启动，关闭页面后仍会继续。');}catch(e){toast(e.message);}finally{C.busy=false;customGate();}}
async function customGroupPoll(id){clearTimeout(C.groupTimer);C.groupTimer=setTimeout(async()=>{try{const group=await api('api/custom/group?id='+id);if(C.importedWorks.length){for(let i=0;i<C.importedWorks.length;i++){C.importedWorks[i]=await api('api/custom/detail?id='+encodeURIComponent(C.importedWorks[i].id));}renderCurrentImportWorks();}else await customHistory();if(['generating','publishing'].includes(group.status))customGroupPoll(id);else toast(group.error||'批次处理完成，可试听或发布');}catch(e){toast(e.message);}},2000);}
if($('customBatchPrepare'))$('customBatchPrepare').onclick=()=>customBatch('prepare');if($('customBatchPublish'))$('customBatchPublish').onclick=()=>customBatch('publish');

async function openCustomWork(id){if(C.dirty&&!confirm('放弃未保存修改？'))return;if(!await openCustom())return;C.work=await api('api/custom/detail?id='+encodeURIComponent(id));C.data=structuredClone(C.work.data);C.dirty=false;C.creationKind='generative';customDraw();if(['generating','publishing'].includes(C.work.status))customPoll(id);}

$('customParseText').onclick=async()=>{try{const result=await api('api/custom/parse-text',{data:customData(),text:$('customScript').value});C.data=result.data;customDirty();customDraw();toast('已按角色编排，未调用模型；请检查后保存');}catch(e){toast(e.message);}};

$('customPurpose').onchange=()=>{C.data=customData();if(C.data.purpose==='greeting'){C.data.performance_mode='pair';C.data.partner=C.data.partner||$('customPartner').value;const roles=[C.data.main_role,C.data.partner];C.data.lines=roles.map(r=>C.data.lines.find(l=>l.speaker_id===r)||{speaker_id:r,text:'',emotion:'neutral',audio_source:'tts'});}customDirty();customDraw();};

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
