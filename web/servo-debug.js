'use strict';
(function(){
const DOLL_ID_ALIASES={'HD-O-WJZDY5':'MINI-WOODY','BSGN-O-WJZDY5':'MINI-BUZZ'};
const canonicalDollId=id=>{const k=String(id||'').trim().toUpperCase();return DOLL_ID_ALIASES[k]||k;};
const DOLL_SERVOS={
 'MINI-WOODY':{role:'woody',name:'胡迪',joints:[['左臂 (s0)',5,70,70],['右臂 (s1)',5,70,70],['点头 (s2)',5,70,40],['腰部 (s3)',5,155,80]]},
 'MINI-BUZZ':{role:'buzz',name:'巴斯',joints:[['左臂 (s0)',10,173,173],['右臂 (s1)',10,190,173],['点头 (s2)',10,95,60],['腰部 (s3)',10,173,90]]},
 'MINI-JESSIE':{role:'jessie',name:'翠丝',joints:[['左臂 (s0)',10,100,20],['腰部 (s1)',10,105,60],['右臂 (s2)',10,100,20],['点头 (s3)',5,60,60]]},
 'MINI-REX':{role:'rex',name:'抱抱龙',joints:[['嘴巴 (s0)',10,170,170],['双臂 (s1)',10,170,60],['尾巴 (s2)',10,170,90],['转头 (s3)',10,170,170]]},
 'MINI-ALIEN':{role:'alien',name:'三眼仔',joints:[['转头 (s0)',10,150,80],['眼睛 (s1)',10,150,80],['右臂 (s2)',10,150,150],['左臂 (s3)',10,150,150]]},
 'MINI-LOTSO':{role:'lotso',name:'草莓熊',joints:[['眉耳 (s0)',10,70,10],['眼睛 (s1)',10,180,180],['右臂 (s2)',10,180,180],['左臂 (s3)',10,180,180]]},
 'MINI-EVE':{role:'eve',name:'伊娃',hasS4:true,joints:[['左臂 (s0)',10,170,170],['右臂 (s1)',10,170,170],['俯仰 (s2)',40,140,50],['转体 (s3)',10,170,95]]},
 'MINI-WALLE':{role:'walle',name:'瓦力',joints:[['左臂 (s0)',10,155,155],['右臂 (s1)',10,155,155],['点头 (s2)',10,150,70],['转头 (s3)',10,180,90]]},
 'MINI-ROBOT-A1':{role:'shin_a1',name:'小新·新高气傲',joints:[['左臂 (s0)',10,90,10],['右臂 (s1)',10,80,60],['头部 (s2)',10,140,70],['腰部 (s3)',10,170,90]]},
 'MINI-ROBOT-A2':{role:'shin_a2',name:'小新·新生无奈',joints:[['头部 (s0)',10,100,50],['手臂 (s1)',10,100,50],['右眉 (s2)',10,100,40],['左眉 (s3)',10,100,40]]},
 'MINI-ROBOT-A3':{role:'shin_a3',name:'小新·新驰神往',joints:[['左眉 (s0)',10,100,50],['右眉 (s1)',10,100,50],['眼睛 (s2)',10,170,90],['嘴巴 (s3)',10,170,90]]},
 'MINI-ROBOT-A4':{role:'shin_a4',name:'小新·新花路放',joints:[['左前轮 (s0)',10,160,160],['右前轮 (s1)',10,160,160],['眉毛 (s2)',10,100,20],['转头 (s3)',10,170,90]]},
 'XWZ-O-WLGZ':{role:'maruko_wlgz',name:'小丸子·丸乐公主',joints:[['左臂 (s0)',10,170,90],['右臂 (s1)',10,170,90],['头部 (s2)',10,170,90],['腰部 (s3)',10,170,90]]},
 'XWZ-O-WPJL':{role:'maruko_wpjl',name:'小丸子·丸皮精灵',joints:[['左臂 (s0)',10,170,90],['右臂 (s1)',10,170,90],['头部 (s2)',10,170,90],['腰部 (s3)',10,170,90]]},
 'XWZ-O-WQGJ':{role:'maruko_wqgj',name:'小丸子·丸趣歌姬',joints:[['左臂 (s0)',10,170,90],['右臂 (s1)',10,170,90],['头部 (s2)',10,170,90],['腰部 (s3)',10,170,90]]},
 'XWZ-O-WQBH':{role:'maruko_wqbh',name:'小丸子·丸全不会',joints:[['左臂 (s0)',10,170,90],['右臂 (s1)',10,170,90],['头部 (s2)',10,170,90],['腰部 (s3)',10,170,90]]},
 'ZMS-O-XHR3':{role:'minion_james',name:'小黄人·导演',joints:[['左臂/眼镜 (s0)',10,95,70],['右臂/喇叭 (s1)',10,95,95],['眼睛 (s2)',10,170,90],['腰部 (s3)',10,150,80]]},
 'HL-O-XHR3':{role:'minion_henry',name:'小黄人·摄影师',joints:[['左臂/黑板 (s0)',10,174,90],['右臂/摄影机 (s1)',10,174,80],['眼睛 (s2)',10,174,90],['腰部 (s3)',10,174,90]]}
};
const ZOOMS=[40,80,140,220,320];
const $=id=>document.getElementById(id);
const mk=(tag,text,cls)=>{const n=document.createElement(tag);if(text!==undefined)n.textContent=text;if(cls)n.className=cls;return n;};
const fmtTime=sec=>{const s=Math.max(0,Number(sec)||0);const m=Math.floor(s/60);const r=(s%60).toFixed(2).padStart(5,'0');return `${String(m).padStart(2,'0')}:${r}`;};

async function req(path,data){
 if(typeof window.api==='function')return window.api(path,data);
 const r=await fetch(path,{method:data===undefined?'GET':'POST',headers:{'Content-Type':'application/json','X-Studio-Request':'1'},body:data===undefined?undefined:JSON.stringify(data)});
 const d=await r.json();if(!r.ok){const err=new Error(typeof d.error==='string'?d.error:d.error?.message||'请求失败');err.status=r.status;throw err;}
 return d;
}

async function uploadBin(path,file){
 const buf=await file.arrayBuffer();
 const r=await fetch(path,{method:'POST',headers:{'Content-Type':'application/octet-stream','X-Studio-Request':'1'},body:buf});
 const d=await r.json();if(!r.ok){const err=new Error(typeof d.error==='string'?d.error:d.error?.message||'上传失败');err.status=r.status;throw err;}
 return d;
}

 const st={
 ws:null,throttle:0,pendingPose:null,poseDragging:false,poseQuietUntil:0,lastPoseSentAt:-Infinity,
 published:[],algorithms:[],activePubKey:'',activeContentId:'',
 frames:[],selectedIdx:-1,actionDirty:false,
 peaks:[],audioDuration:0,
 audioUrl:'',deviceAudioUrl:'',actionUrl:'',deviceActionUrl:'',
 zoomIdx:1,currentTime:0,playing:false,rafId:0,playStartPerf:0,playStartOffset:0,
 deviceFilePreview:false,playbackRequestId:0,deviceSyncActive:false,deviceStreamEndSec:0,deviceStreamNextIdx:0,
 poseEditActive:false,poseEditRecorded:false,framePreviewPoses:null,fineTuneMode:false,fineTuneBaseline:null,fineTuneModified:new Set(),fineTuneUndo:[],fineTuneRedo:[],
 anchorBaseFrames:null,originalAlgoFrames:[],segmentTemplates:[],transitionOverrides:{},selectedTransition:null,rankedSections:[],breathCuts:[],
 editor:null,editorCompiled:null,editorDirty:false,editorSaving:false,editorVersion:0,profile:null,keyId:null,undo:[],redo:[],projectId:null,projectRevision:0,
 groupPlan:null,groupTimeline:[],motifCatalog:[],groupStyle:null,groupId:null,groupUndo:[],groupRedo:[],groupRendering:false,groupDetached:false,lastEditDomain:'key',
 lastActiveIdx:-1
};

const MOTIF_COLORS={
 climax_2x:['#f59e0b','#4a2e08'],
 lr_stagger_2x:['#ef4444','#4c141c'],
 rise_fall_2x:['#ec4899','#4d1536'],
 stair_wave_2x:['#a855f7','#341a52'],
 alt_steps_1x:['#38bdf8','#10344d'],
 head_groove_1x:['#14b8a6','#0e3a38'],
 side_beat_1x:['#22c55e','#103b22'],
 arm_call_1x:['#6366f1','#1e2257'],
 idle_breath:['#60a5fa','#1a2d4a'],
 slow_reach:['#94a3b8','#223044']
};

const RATE_COLORS={
 2:['#f59e0b','#4a2709'],
 1:['#14b8a6','#0e3a38'],
 0.5:['#60a5fa','#1a2d4a']
};

function isFullscreen(){return !!$('sdTrackEditor')?.classList.contains('is-expanded');}
function isGroupMode(){return $('sdEditMode')?.value==='group'&&!!st.groupPlan;}
function showGroupTrack(){return !!st.groupPlan&&(isFullscreen()||$('sdEditMode')?.value==='group');}
function showKeyTrack(){return isFullscreen()||!isGroupMode();}
function showCurves(){return !!st.editorCompiled&&(isFullscreen()||$('sdEditMode')?.value==='professional');}
function currentGroupEntry(){return st.groupTimeline.find(g=>g.id===st.groupId)||null;}
function syncGroupModeOption(){
 const sel=$('sdEditMode');if(!sel)return;
 const opt=sel.querySelector('option[value="group"]');
 if(opt)opt.disabled=!st.groupPlan;
 if(!st.groupPlan&&sel.value==='group')sel.value='simple';
}
function clearGroupState(){
 st.groupPlan=null;st.groupTimeline=[];st.groupStyle=null;st.groupId=null;
 st.groupUndo=[];st.groupRedo=[];st.groupRendering=false;st.groupDetached=false;
 syncGroupModeOption();
}
function attachGroupToEditor(){
 if(!st.editor)return;
 if(st.groupPlan&&!st.groupDetached){
  st.editor.group_plan=st.groupPlan;
  st.editor.group_timeline=st.groupTimeline;
  st.editor.group_style=st.groupStyle;
 }else{
  delete st.editor.group_plan;
  delete st.editor.group_timeline;
  delete st.editor.group_style;
 }
}
function installGroupState(plan,timeline,catalog,style,opts={}){
 st.groupPlan=plan||null;
 st.groupTimeline=Array.isArray(timeline)?timeline:[];
 if(Array.isArray(catalog)&&catalog.length)st.motifCatalog=catalog;
 if(style)st.groupStyle=style;
 st.groupDetached=false;
 if(!opts.keepHistory){st.groupUndo=[];st.groupRedo=[];}
 if(st.groupPlan){
  const segs=st.groupPlan.segments||[];
  const keep=segs.some(g=>g.id===st.groupId);
  if(!keep)st.groupId=segs[0]?.id||null;
 }else{
  st.groupId=null;
 }
 syncGroupModeOption();
 if(st.groupPlan&&$('sdEditMode')&&!opts.keepMode)$('sdEditMode').value='group';
 attachGroupToEditor();
}
function rebuildMotifPicker(){
 const sel=$('sdGroupMotif');if(!sel)return;
 sel.replaceChildren();
 const groups=[['默认',null],['2x 快拍组合',2],['1x 律动组合',1],['0.5x 慢摆组合',0.5]];
 for(const [label,rate] of groups){
  const items=(st.motifCatalog||[]).filter(m=>m.rate===rate);
  if(!items.length)continue;
  const og=document.createElement('optgroup');og.label=label;
  for(const m of items){const o=mk('option',m.name);o.value=m.id;og.append(o);}
  sel.append(og);
 }
}
function renderGroupInspector(){
 const box=$('sdGroupInspector');if(!box)return;
 const entry=showGroupTrack()?currentGroupEntry():null;
 box.hidden=!entry;
 if(!entry)return;
 const segs=st.groupPlan.segments||[];
 const idx=segs.findIndex(g=>g.id===entry.id);
 const seg=segs[idx];
 if(!seg)return;
 $('sdSelectedGroup').textContent=`第 ${idx+1}/${segs.length} 段 · ${(entry.start_ms/1000).toFixed(1)}–${(entry.end_ms/1000).toFixed(1)}s（${((entry.end_ms-entry.start_ms)/1000).toFixed(1)}s）`;
 if(!$('sdGroupMotif').options.length)rebuildMotifPicker();
 $('sdGroupRate').value=String(seg.rate);
 $('sdGroupMotif').value=seg.motif||'auto';
 $('sdGroupMotif').disabled=st.groupRendering||seg.rate===0;
 const ampChoices=[0.55,0.8,1];
 const nearAmp=ampChoices.reduce((a,b)=>Math.abs(b-seg.amp)<Math.abs(a-seg.amp)?b:a);
 $('sdGroupAmp').value=String(nearAmp);
 $('sdGroupAmp').disabled=st.groupRendering||seg.rate===0;
 $('sdGroupRate').disabled=st.groupRendering;
 $('sdGroupMerge').disabled=st.groupRendering||idx>=segs.length-1;
}
async function applyGroupPlan(nextPlan,nextGroupId,pushHistory=true){
 if(!window.GroupEditor||!st.groupPlan||st.groupRendering||st.editorSaving)return false;
 if(st.groupDetached){
  if(!confirm('当前已用关键点模式修改过动作。继续按段编排将丢弃关键点修改，确定继续？'))return false;
 }
 const prevPlan=st.groupPlan,prevId=st.groupId;
 st.groupRendering=true;renderGroupInspector();
 setStatus('正在重新生成电音热舞段落…');
 try{
  const res=await req('api/debug/render-group-plan',{
   audio_url:st.audioUrl,
   doll_id:$('sdDoll').value,
   motion_style:st.groupStyle||buildMotionStylePayload(),
   plan:nextPlan
  });
  if(pushHistory){
   st.groupUndo.push({plan:prevPlan,groupId:prevId});
   if(st.groupUndo.length>40)st.groupUndo.shift();
   st.groupRedo=[];
   st.lastEditDomain='group';
  }
  let endTick=0;
  st.frames=(res.frames||[]).map(f=>({...f,end_tick:(endTick+=f.speed+2*f.delay)}));
  st.actionUrl=res.action_url||'';
  st.deviceActionUrl=res.device_action_url||'';
  st.actionDirty=false;
  if(st.profile&&window.MotionEditor){
   st.anchorBaseFrames=JSON.parse(JSON.stringify(st.frames));
   const nextEditor=window.MotionEditor.create(st.frames,st.audioDuration*1000,st.profile);
   st.editor=nextEditor;
   st.editorCompiled=compileProjectClean(st.editor);
  }
  st.editorDirty=true;st.editorVersion++;
  st.groupId=nextGroupId||res.group_plan.segments[0]?.id||null;
  installGroupState(res.group_plan,res.group_timeline,res.motif_catalog,st.groupStyle,{keepHistory:true,keepMode:true});
  if($('sdActionName'))$('sdActionName').textContent=`电音热舞 (${st.frames.length} 帧)`;
  editorError(null);
  renderTimeline();
  setStatus(`段落已更新：${res.group_timeline.length} 段 / ${st.frames.length} 帧`);
  if(st.audioUrl&&st.editor&&st.editorCompiled&&!st.editor.anchors.length){runAnalyzeKeys(true).catch(()=>{});}
  return true;
 }catch(err){
  editorError(err);
  renderTimeline();
  return false;
 }finally{
  st.groupRendering=false;renderGroupInspector();
 }
}
function bindBoundaryDrag(handle,entry,nextEntry){
 handle.addEventListener('pointerdown',event=>{
  if(event.button!==0||st.groupRendering||st.editorSaving||!nextEntry)return;
  event.preventDefault();event.stopPropagation();
  st.groupId=entry.id;renderGroupInspector();
  const track=$('sdGroupTrack');
  const leftBlock=track.querySelector(`.sd-group-block[data-group-id="${entry.id}"]`);
  const rightBlock=track.querySelector(`.sd-group-block[data-group-id="${nextEntry.id}"]`);
  const startX=event.clientX,pps=pxPerSec();
  let proposedMs=entry.end_ms,moved=false;
  handle.setPointerCapture(event.pointerId);
  leftBlock?.classList.add('is-dragging');
  const cleanup=()=>{leftBlock?.classList.remove('is-dragging');handle.removeEventListener('pointermove',move);handle.removeEventListener('pointerup',up);handle.removeEventListener('pointercancel',cancel);handle.removeEventListener('lostpointercapture',cancel);};
  const move=e=>{
   const dx=e.clientX-startX;
   if(Math.abs(dx)>3)moved=true;
   const rawMs=entry.end_ms+(dx/pps)*1000;
   const minMs=entry.start_ms+window.GroupEditor.MIN_SEG_MS;
   const maxMs=nextEntry.end_ms-window.GroupEditor.MIN_SEG_MS;
   proposedMs=Math.max(minMs,Math.min(maxMs,window.GroupEditor.snapMs(st.groupPlan,rawMs)));
   if(leftBlock)leftBlock.style.width=Math.max(20,(proposedMs-entry.start_ms)/1000*pps)+'px';
   if(rightBlock){rightBlock.style.left=(proposedMs/1000*pps)+'px';rightBlock.style.width=Math.max(20,(nextEntry.end_ms-proposedMs)/1000*pps)+'px';}
  };
  const up=()=>{
   cleanup();
   if(!moved||proposedMs===entry.end_ms){renderGroupTrack();return;}
   try{
    applyGroupPlan(window.GroupEditor.moveBoundary(st.groupPlan,entry.id,proposedMs),entry.id,true);
   }catch(err){editorError(err);renderGroupTrack();}
  };
  const cancel=()=>{cleanup();renderGroupTrack();};
  handle.addEventListener('pointermove',move);handle.addEventListener('pointerup',up);handle.addEventListener('pointercancel',cancel);handle.addEventListener('lostpointercapture',cancel);
 });
}
function renderGroupTrack(){
 const track=$('sdGroupTrack');if(!track)return;
 const full=isFullscreen();
 const showGroup=showGroupTrack();
 const showKey=showKeyTrack();
 if($('sdEditModeWrap'))$('sdEditModeWrap').hidden=full;
 track.hidden=!showGroup;
 if($('sdGroupTools'))$('sdGroupTools').hidden=!showGroup;
 if($('sdGroupLegend'))$('sdGroupLegend').hidden=!showGroup;
 if($('sdKeyTools'))$('sdKeyTools').hidden=!showKey;
 if($('sdKeyLegend'))$('sdKeyLegend').hidden=!showKey;
 if($('sdKeyTrack'))$('sdKeyTrack').hidden=!showKey;
 if($('sdTransitionTrack'))$('sdTransitionTrack').hidden=!showKey;
 renderGroupInspector();
 if(!showGroup)return;
 track.replaceChildren();
 const pps=pxPerSec();
 st.groupTimeline.forEach((entry,idx)=>{
  const left=entry.start_ms/1000*pps;
  const width=Math.max(20,(entry.end_ms-entry.start_ms)/1000*pps);
  const isStand=entry.rate<=0;
  const cls=['sd-group-block'];
  if(isStand)cls.push('is-stand');
  if(entry.rate>=1.99)cls.push('is-2x');
  if(entry.id===st.groupId)cls.push('is-selected');
  const block=mk('div',undefined,cls.join(' '));
  block.style.left=left+'px';block.style.width=width+'px';block.dataset.groupId=entry.id;
  if(!isStand){
   const pal=(entry.motif&&entry.motif!=='auto'&&MOTIF_COLORS[entry.motif])||RATE_COLORS[entry.rate]||RATE_COLORS[1];
   block.style.borderColor=pal[0];
   block.style.background=pal[1];
  }
  const ampLbl=entry.amp<=0.65?'小':entry.amp<=0.9?'中':'大';
  const durSec=((entry.end_ms-entry.start_ms)/1000).toFixed(1);
  block.title=`第${idx+1}段：${entry.name}（${(entry.start_ms/1000).toFixed(1)}–${(entry.end_ms/1000).toFixed(1)}s，${durSec}s）`+(isStand?'':` · 幅度:${ampLbl} · ${entry.beats||0} 拍`);
  const title=mk('span',entry.name,'sd-group-title');
  const meta=mk('span',isStand?`待机 · ${durSec}s`:`${entry.rate}x · 幅度${ampLbl} · ${durSec}s`,'sd-group-meta');
  block.append(title,meta);
  block.addEventListener('click',e=>{e.stopPropagation();st.groupId=entry.id;renderGroupTrack();});
  block.addEventListener('dblclick',e=>{e.stopPropagation();st.groupId=entry.id;renderGroupTrack();seekTo(entry.start_ms/1000);startPlayback();});
  if(idx<st.groupTimeline.length-1){
   const resize=mk('span','↔','sd-group-resize');resize.title='拖动调整与下一段的边界';
   block.append(resize);
   bindBoundaryDrag(resize,entry,st.groupTimeline[idx+1]);
  }
  track.append(block);
  const barLbl=mk('span',`#${idx+1}`,'sd-group-bar-label');
  barLbl.style.left=(left+3)+'px';
  track.append(barLbl);
 });
}
function initGroupEditor(){
 if(!$('sdGroupTrack')||!window.GroupEditor)return;
 $('sdGroupRate').onchange=()=>{
  if(!st.groupId)return;
  applyGroupPlan(window.GroupEditor.setRate(st.groupPlan,st.groupId,Number($('sdGroupRate').value)),st.groupId,true);
 };
 $('sdGroupMotif').onchange=()=>{
  if(!st.groupId)return;
  applyGroupPlan(window.GroupEditor.setMotif(st.groupPlan,st.groupId,$('sdGroupMotif').value),st.groupId,true);
 };
 $('sdGroupAmp').onchange=()=>{
  if(!st.groupId)return;
  applyGroupPlan(window.GroupEditor.setAmp(st.groupPlan,st.groupId,Number($('sdGroupAmp').value)),st.groupId,true);
 };
 $('sdGroupPlay').onclick=()=>{
  const entry=currentGroupEntry();if(!entry)return;
  seekTo(entry.start_ms/1000);startPlayback();
 };
 if($('sdGroupDevicePlay'))$('sdGroupDevicePlay').onclick=async()=>{
  const entry=currentGroupEntry();if(!entry)return;
  if(!st.ws||st.ws.readyState!==1){setStatus('请先绑定并连接在线设备后再实机预览');return;}
  if(!st.frames.length){setStatus('当前没有可预览的动作帧');return;}
  const btn=$('sdGroupDevicePlay');btn.disabled=true;
  setStatus(`正在切片并下发实机预览 (${(entry.start_ms/1000).toFixed(1)}–${(entry.end_ms/1000).toFixed(1)}s)…`);
  try{
   const res=await req('api/debug/slice-preview',{
    audio_url:st.audioUrl||'',
    doll_id:$('sdDoll').value,
    frames:st.frames,
    start_ms:entry.start_ms,
    end_ms:entry.end_ms
   });
   sendCmd({cmd:'action_play',audio_url:res.device_audio_url||'',action_url:res.device_action_url});
   seekTo(entry.start_ms/1000);
   setStatus(`已下发实机预览：${entry.name}（${(entry.start_ms/1000).toFixed(1)}–${(entry.end_ms/1000).toFixed(1)}s，${res.frames} 帧）`);
  }catch(err){setStatus('实机预览失败：'+err.message);}
  finally{btn.disabled=false;}
 };
 $('sdGroupMerge').onclick=()=>{
  if(!st.groupId)return;
  try{applyGroupPlan(window.GroupEditor.mergeNext(st.groupPlan,st.groupId),st.groupId,true);}
  catch(err){editorError(err);}
 };
 $('sdGroupSplit').onclick=()=>{
  if(!st.groupPlan)return;
  try{
   const res=window.GroupEditor.splitAt(st.groupPlan,Math.round(st.currentTime*1000));
   applyGroupPlan(res.plan,res.newId,true);
  }catch(err){editorError(err);}
 };
 $('sdGroupAutoReplan').onclick=()=>{
  if(confirm('将按当前音频重新自动分段，覆盖手动段落调整，确定继续？'))regenerateMotion(false);
 };
 syncGroupModeOption();
}

// High-level edits are immutable transactions; the raw device frames are derived.
function editorError(error){
 const box=$('sdEditError');if(box){box.hidden=!error;box.textContent=error?.message||String(error||'');}
 if(error)setStatus(error.message||String(error));
}
function currentKey(){return st.editor?.anchors.find(a=>a.id===st.keyId);}
function editorGuard(){
 if(st.editorSaving)throw Error('项目正在保存，请稍候再编辑');
 if(!st.editor)throw Error('请先加载音频和动作');
 if(st.editor.doll_id!==$('sdDoll').value)throw Error('当前玩偶与编辑项目不一致，请切回项目玩偶或重新加载素材');
}
function compileProjectClean(project){
 if(st.anchorBaseFrames&&st.anchorBaseFrames.length&&window.MotionEditor?.timeWarpFrames){
  return window.MotionEditor.timeWarpFrames(st.anchorBaseFrames,project.anchors,project.duration_ticks,project.profile);
 }
 return window.MotionEditor.compile(project);
}
function commitEditor(project,keyId=st.keyId){
 try{
  editorGuard();
  if(st.groupPlan){st.groupDetached=true;delete project.group_plan;delete project.group_timeline;delete project.group_style;}
  const compiled=compileProjectClean(project);
  if(!st.poseEditActive||!st.poseEditRecorded){st.undo.push({project:st.editor,keyId:st.keyId});if(st.undo.length>40)st.undo.shift();}
  if(st.poseEditActive)st.poseEditRecorded=true;st.redo=[];st.lastEditDomain='key';
  installEditor(project,compiled,keyId);editorError(null);return true;
 }catch(error){editorError(error);return false;}
}
function installEditor(project,compiled,keyId){
 st.editor=project;st.editorCompiled=compiled;st.keyId=keyId;st.editorDirty=true;st.editorVersion++;
 st.frames=compiled.frames;st.framePreviewPoses=null;st.actionDirty=true;
 const key=currentKey();st.selectedIdx=key?st.frames.findIndex(f=>f.end_tick===key.arrival):-1;
 if(key)setSliderValues(key.joints,st.selectedIdx>=0?(st.frames[st.selectedIdx].s4||0):0);
 renderTimeline();
}
async function resetMotionProject(){
 if(!window.MotionEditor||!$('sdKeyTrack'))return;
 clearGroupState();
 st.editor=null;st.keyId=null;st.undo=[];st.redo=[];st.projectId=null;st.projectRevision=0;st.editorDirty=false;st.editorCompiled=null;st.editorVersion++;
 st.framePreviewPoses=null;st.anchorBaseFrames=null;st.originalAlgoFrames=[];st.transitionOverrides={};st.selectedTransition=null;st.rankedSections=[];st.breathCuts=[];
 if(!st.frames.length){renderEditor();return;}
 let endTick=0;st.frames=st.frames.map(frame=>({...frame,end_tick:(endTick+=frame.speed+2*frame.delay)}));
 st.anchorBaseFrames=JSON.parse(JSON.stringify(st.frames));
 st.originalAlgoFrames=JSON.parse(JSON.stringify(st.frames));
 const version=st.editorVersion,frames=st.frames;
 const cfg=await req('api/debug/editor-profile?doll_id='+encodeURIComponent($('sdDoll').value));
 if(version!==st.editorVersion)return;
 st.profile=cfg;
 DOLL_SERVOS[cfg.doll_id].joints.forEach((joint,j)=>{joint[1]=cfg.limits[j][0];joint[2]=cfg.limits[j][1];joint[3]=cfg.stand[j];});renderSliders();
 st.editor=window.MotionEditor.create(frames,st.audioDuration*1000,cfg);
 try{st.editorCompiled=compileProjectClean(st.editor);editorError(null);}
 catch(error){editorError(Error(error.message+'。原始动作帧已保留。'));}
 renderTimeline();
 if(st.audioUrl&&st.editor&&st.editorCompiled&&!st.editor.anchors.length){
  runAnalyzeKeys(true).catch(()=>{});
 }
}
function replaceAllowed(){
 if(st.editorSaving){editorError(Error('项目正在保存，请稍候'));return false;}
 return !st.editorDirty||confirm('当前编辑尚未保存。确定加载其他素材并放弃未保存修改？');
}
function chooseKey(id){
 editorError(null);st.keyId=id;st.selectedTransition=null;const key=currentKey();if(key){setSliderValues(key.joints);st.selectedIdx=st.frames.findIndex(f=>f.end_tick===key.arrival);}
 renderTimeline();[...$('sdKeyTrack').children].find(n=>n.dataset.keyId===id)?.focus({preventScroll:true});
}
function editKey(patch){
 try{editorGuard();const p=window.MotionEditor.copy(st.editor),key=p.anchors.find(a=>a.id===st.keyId);if(!key)throw Error('请先选择一个关键动作');Object.assign(key,patch);return commitEditor(p);}
 catch(error){editorError(error);return false;}
}
function addEditorKey(time=st.currentTime,joints){
 try{
  editorGuard();const p=window.MotionEditor.copy(st.editor);
  const tick=Math.round(time*20);
  if(st.anchorBaseFrames&&st.anchorBaseFrames.length){
   const used=new Set(p.anchors.map(a=>a.frame_idx).filter(Number.isInteger));
   const fi=window.MotionEditor.nearestFrameIndex(st.anchorBaseFrames,tick,used);
   if(fi<0)throw Error('没有可绑定的空闲动作帧边界');
   const bf=st.anchorBaseFrames[fi];
   const curFrame=st.frames[fi]||bf;
   const key={id:'key_'+Math.random().toString(36).slice(2,14),arrival:curFrame.end_tick||bf.end_tick,entry:Math.min(12,Math.max(1,curFrame.speed||8)),hold:0,source_tick:bf.end_tick,frame_idx:fi,joints:(joints||curFrame.joints).slice(),kind:'manual',locked:true};
   p.anchors.push(key);p.anchors.sort((a,b)=>a.arrival-b.arrival);commitEditor(p,key.id);return;
  }
  const key=window.MotionEditor.anchor(p,tick,'manual',joints);
  p.anchors.push(key);p.anchors.sort((a,b)=>a.arrival-b.arrival);commitEditor(p,key.id);
 }catch(error){editorError(error);}
}
function editorHistory(redo){
 clearPendingPose();finishPoseEdit();
 if(st.editorSaving||st.groupRendering)return;
 if(st.lastEditDomain==='finetune'){
  fineTuneHistory(redo);return;
 }
 const useGroup=showGroupTrack()&&(!showKeyTrack()||st.lastEditDomain==='group');
 if(useGroup){
  const from=redo?st.groupRedo:st.groupUndo,to=redo?st.groupUndo:st.groupRedo;if(!from.length)return;
  const next=from.pop();to.push({plan:st.groupPlan,groupId:st.groupId});
  applyGroupPlan(next.plan,next.groupId,false);return;
 }
 const from=redo?st.redo:st.undo,to=redo?st.undo:st.redo;if(!from.length)return;
 const next=from.at(-1);
 try{
  if(next.anchorBaseFrames){
   const curSnap={project:window.MotionEditor.copy(st.editor),keyId:st.keyId,anchorBaseFrames:JSON.parse(JSON.stringify(st.anchorBaseFrames||st.frames)),transitionOverrides:JSON.parse(JSON.stringify(st.transitionOverrides||{}))};
   st.anchorBaseFrames=JSON.parse(JSON.stringify(next.anchorBaseFrames));
   st.transitionOverrides=JSON.parse(JSON.stringify(next.transitionOverrides||{}));
   const compiled=compileProjectClean(next.project);
   from.pop();to.push(curSnap);
   installEditor(next.project,compiled,next.keyId);editorError(null);return;
  }
  const compiled=compileProjectClean(next.project);from.pop();to.push({project:st.editor,keyId:st.keyId});installEditor(next.project,compiled,next.keyId);editorError(null);
 }catch(error){editorError(error);}
}
function snapEditorTick(t,event){
 let tick=Math.round(t);if($('sdSnapBeat')?.checked&&!event.altKey&&st.editor?.beats.length){
  const beat=st.editor.beats.reduce((a,b)=>Math.abs(b-tick)<Math.abs(a-tick)?b:a);
  if(Math.abs(beat-tick)<=2)tick=beat;
 }
 return tick;
}
function bindKeyDrag(block,key,mode){
 block.addEventListener('pointerdown',event=>{
  if(event.button!==0||st.editorSaving)return;
  event.preventDefault();event.stopPropagation();stopPlayback(false);
  st.keyId=key.id;st.selectedIdx=st.frames.findIndex(f=>f.end_tick===key.arrival);setSliderValues(key.joints);renderKeyInspector();updateFrameInfo();
  const node=event.currentTarget,root=node.closest('.sd-key-block'),startX=event.clientX,version=st.editorVersion;
  const initial=window.MotionEditor.copy(st.editor),scroll=$('sdTimelineScroll'),initialScroll=scroll.scrollLeft;let proposed=initial,moved=false;
  node.setPointerCapture(event.pointerId);
  const cleanup=()=>{node.removeEventListener('pointermove',move);node.removeEventListener('pointerup',up);node.removeEventListener('pointercancel',cancel);node.removeEventListener('lostpointercapture',cancel);};
  const move=e=>{
   const rect=scroll.getBoundingClientRect();if(e.clientX>rect.right-24)scroll.scrollLeft+=20;else if(e.clientX<rect.left+24)scroll.scrollLeft-=20;
   const delta=Math.round((e.clientX-startX+scroll.scrollLeft-initialScroll)/pxPerSec()*20);if(Math.abs(e.clientX-startX)>3)moved=true;
   proposed=window.MotionEditor.copy(initial);const a=proposed.anchors.find(a=>a.id===key.id);
   if(mode==='move')a.arrival=snapEditorTick(key.arrival+delta,e);
   if(mode==='entry')a.entry=key.entry-delta;
   if(mode==='hold')a.hold=key.hold+delta;
   let invalid=false;try{compileProjectClean(proposed);}catch(_){invalid=true;}
   root.classList.toggle('has-conflict',invalid);root.style.left=((a.arrival-a.entry)*.05*pxPerSec())+'px';root.style.width=Math.max(4,(a.entry+a.hold)*.05*pxPerSec())+'px';
   root.querySelector('.sd-key-arrival').style.left=(a.entry*.05*pxPerSec())+'px';
   root.querySelector('.sd-key-text').textContent=`${a.kind==='boundary'?'⚑':'◆'} ${(a.arrival*.05).toFixed(2)}s 🔒`;
  };
  const up=()=>{cleanup();if(moved&&version===st.editorVersion){if(!commitEditor(proposed,key.id))renderTimeline();}else chooseKey(key.id);};
  const cancel=()=>{cleanup();renderTimeline();};
  node.addEventListener('pointermove',move);node.addEventListener('pointerup',up);node.addEventListener('pointercancel',cancel);node.addEventListener('lostpointercapture',cancel);
 });
 block.addEventListener('keydown',event=>{
  if(mode==='move'&&['Enter',' '].includes(event.key)){event.preventDefault();chooseKey(key.id);return;}
  if(!['ArrowLeft','ArrowRight'].includes(event.key))return;
  event.preventDefault();event.stopPropagation();st.keyId=key.id;
  const delta=(event.key==='ArrowRight'?1:-1)*(event.shiftKey?5:1);
  if(editKey(mode==='move'?{arrival:key.arrival+delta}:mode==='entry'?{entry:key.entry-delta}:{hold:key.hold+delta})){const next=[...$('sdKeyTrack').children].find(n=>n.dataset.keyId===key.id);next?.focus({preventScroll:true});next?.scrollIntoView({block:'nearest',inline:'nearest'});}
 });
}
function renderKeyInspector(){
 const key=currentKey(),box=$('sdKeyInspector');if(!box)return;box.hidden=!key;
 if(key){$('sdSelectedKey').textContent=`🔒 ${key.kind==='boundary'?'节奏变化':key.kind==='beat'?'重音':'手动关键点'}`;for(const [id,name] of [['sdKeyArrival','arrival'],['sdKeyEntry','entry'],['sdKeyHold','hold']])$(id).value=(key[name]*.05).toFixed(2);$('sdKeyKind').value=key.kind;}
}
function transitionGapKey(startTick,endTick){return `${startTick}_${endTick}`;}
async function loadSegmentTemplates(){
 const sel=$('sdTransTemplate');if(!sel)return;
 try{
  const data=await req('api/debug/segment-templates');
  st.segmentTemplates=data.templates||[];
  const cur=sel.value||'auto';
  sel.replaceChildren();
  const autoOpt=mk('option','自动过渡（保持原算法）');autoOpt.value='auto';sel.append(autoOpt);
  for(const t of st.segmentTemplates){
   const opt=mk('option',t.name);opt.value=t.id;opt.title=t.desc||'';sel.append(opt);
  }
  sel.value=cur;
 }catch(_){}
}
function poseAtTick(frames,tick){
 if(!frames||!frames.length)return st.profile?.stand?.slice()||[90,90,90,90];
 let acc=0;
 for(const f of frames){
  acc+=(f.speed||1)+2*(f.delay||0);
  if(acc>=tick)return (f.joints||[90,90,90,90]).slice(0,4);
 }
 return (frames[frames.length-1].joints||[90,90,90,90]).slice(0,4);
}
function makeExactTickFrames(joints,s4,ticks,loop=0){
 const out=[];let rem=Math.max(1,Math.round(ticks));
 while(rem>0){
  const sp=Math.min(199,rem);
  out.push({joints:joints.slice(0,4),s4:s4?1:0,speed:sp,delay:0,loop:loop||0,duration_ms:sp*50});
  rem-=sp;
 }
 return out;
}
function extractFramesInTickRange(frames,startTick,endTick){
 const out=[];let acc=0;
 for(const f of frames){
  const dur=(f.speed||1)+2*(f.delay||0);
  const fStart=acc,fEnd=acc+dur;acc=fEnd;
  if(fEnd<=startTick||fStart>=endTick)continue;
  const lo=Math.max(fStart,startTick),hi=Math.min(fEnd,endTick);
  if(lo===fStart&&hi===fEnd){
   out.push({joints:f.joints.slice(0,4),s4:f.s4||0,speed:f.speed,delay:f.delay||0,loop:f.loop||0,duration_ms:dur*50});
  }else{
   out.push(...makeExactTickFrames(f.joints,f.s4||0,hi-lo,f.loop||0));
  }
 }
 return out;
}
function spliceFramesInTickRange(frames,startTick,endTick,replacement){
 const before=[],after=[];let acc=0;
 for(const f of frames){
  const dur=(f.speed||1)+2*(f.delay||0);
  const fStart=acc,fEnd=acc+dur;acc=fEnd;
  if(fEnd<=startTick){
   before.push({joints:f.joints.slice(0,4),s4:f.s4||0,speed:f.speed,delay:f.delay||0,loop:f.loop||0,duration_ms:dur*50});
  }else if(fStart>=endTick){
   after.push({joints:f.joints.slice(0,4),s4:f.s4||0,speed:f.speed,delay:f.delay||0,loop:f.loop||0,duration_ms:dur*50});
  }else{
   if(fStart<startTick)before.push(...makeExactTickFrames(f.joints,f.s4||0,startTick-fStart,f.loop||0));
   if(fEnd>endTick)after.push(...makeExactTickFrames(f.joints,f.s4||0,fEnd-endTick,f.loop||0));
  }
 }
 const merged=[...before,...replacement,...after];
 let endT=0;
 return merged.map(fr=>({...fr,end_tick:(endT+=(fr.speed||1)+2*(fr.delay||0))}));
}
function rebindAnchorsToFrames(project,frames){
 if(!project||!project.anchors?.length||!frames.length)return;
 const used=new Set();
 for(const a of project.anchors){
  const fi=window.MotionEditor.nearestFrameIndex(frames,a.arrival,used);
  if(fi>=0){
   used.add(fi);
   a.frame_idx=fi;
   a.source_tick=frames[fi].end_tick;
  }
 }
}
function findRankedSectionForSpan(startTick,endTick){
 if(!st.rankedSections||!st.rankedSections.length)return null;
 let best=null,bestOverlap=0;
 for(const s of st.rankedSections){
  const lo=Math.max(startTick,Number(s.start_tick||0));
  const hi=Math.min(endTick,Number(s.end_tick||0));
  if(hi-lo>bestOverlap){bestOverlap=hi-lo;best=s;}
 }
 return best;
}
function renderTransitionInspector(){
 const box=$('sdTransitionInspector');if(!box)return;
 const sel=st.selectedTransition;
 if(!sel||!st.editor){box.hidden=true;return;}
 box.hidden=false;
 const key=transitionGapKey(sel.startTick,sel.endTick);
 const ov=st.transitionOverrides[key];
 const sec=findRankedSectionForSpan(sel.startTick,sel.endTick);
 const secInfo=sec?` · 算法判定：L${sec.tier} ${sec.tier_label}（强度 #${sec.rank}/${st.rankedSections.length} · 动能 ${Math.round((sec.rel_drive||0)*100)}% · 幅度 ${Math.round((sec.amp_gain||1)*100)}%）`:'';
 $('sdSelectedTransition').textContent=`过渡区间 ${(sel.startTick*.05).toFixed(2)}s – ${(sel.endTick*.05).toFixed(2)}s（${((sel.endTick-sel.startTick)*.05).toFixed(2)}s）${secInfo}`;
 if($('sdTransTemplate'))$('sdTransTemplate').value=ov?.template_id||'auto';
 if($('sdTransAmp'))$('sdTransAmp').value=String(ov?.amplitude??1);
 if($('sdTransSpeed'))$('sdTransSpeed').value=String(ov?.speed_scale??1);
 const hasS4=!!(DOLL_SERVOS[$('sdDoll').value]?.hasS4||st.profile?.has_s4);
 if($('sdTransS4Wrap'))$('sdTransS4Wrap').hidden=!hasS4;
 if($('sdTransS4'))$('sdTransS4').value=ov?.s4_mode||'auto';
 if($('sdRestoreTransition'))$('sdRestoreTransition').disabled=!ov;
}
function selectTransitionGap(startTick,endTick){
 editorError(null);
 st.keyId=null;
 st.selectedTransition={startTick,endTick,key:transitionGapKey(startTick,endTick)};
 renderTimeline();
}
async function applyTransitionTemplate(forceTemplateId){
 editorGuard();
 const sel=st.selectedTransition;
 if(!sel)throw Error('请先在轨道上点击一个「自动过渡」区间');
 const tid=forceTemplateId!==undefined?forceTemplateId:($('sdTransTemplate')?.value||'auto');
 const amp=Number($('sdTransAmp')?.value||1);
 const spd=Number($('sdTransSpeed')?.value||1);
 const s4Mode=$('sdTransS4')?.value||'auto';
 const durTicks=sel.endTick-sel.startTick;
 if(durTicks<2)throw Error('该区间过短，无法替换模板');
 const applyBtn=$('sdApplyTransition');
 if(applyBtn)applyBtn.disabled=true;
 try{
  let replacement;
  let ovEntry=null;
  if(tid==='auto'){
   const baseSrc=st.originalAlgoFrames.length?st.originalAlgoFrames:st.frames;
   replacement=extractFramesInTickRange(baseSrc,sel.startTick,sel.endTick);
   if(!replacement.length)throw Error('无法恢复原算法帧');
  }else{
   const startJoints=poseAtTick(st.frames,Math.max(0,sel.startTick-1));
   const endJoints=poseAtTick(st.frames,Math.min(st.editor.duration_ticks,sel.endTick+1));
   const res=await req('api/debug/render-segment-template',{
    doll_id:st.editor.doll_id,
    template_id:tid,
    duration_ticks:durTicks,
    amplitude:amp,
    speed_scale:spd,
    s4_mode:s4Mode,
    start_joints:startJoints,
    end_joints:endJoints,
   });
   replacement=res.frames||[];
   ovEntry={template_id:res.template_id,template_name:res.template_name,amplitude:amp,speed_scale:spd,s4_mode:s4Mode};
  }
  const prevSnap={
   project:window.MotionEditor.copy(st.editor),
   keyId:st.keyId,
   anchorBaseFrames:JSON.parse(JSON.stringify(st.anchorBaseFrames||st.frames)),
   transitionOverrides:JSON.parse(JSON.stringify(st.transitionOverrides||{})),
  };
  const nextFrames=spliceFramesInTickRange(st.frames,sel.startTick,sel.endTick,replacement);
  const nextProject=window.MotionEditor.copy(st.editor);
  rebindAnchorsToFrames(nextProject,nextFrames);
  st.undo.push(prevSnap);if(st.undo.length>40)st.undo.shift();st.redo=[];st.lastEditDomain='key';
  st.anchorBaseFrames=JSON.parse(JSON.stringify(nextFrames));
  if(ovEntry)st.transitionOverrides[sel.key]=ovEntry;
  else delete st.transitionOverrides[sel.key];
  const compiled=compileProjectClean(nextProject);
  installEditor(nextProject,compiled,null);
  editorError(null);
  setStatus(ovEntry
   ?`已将 ${(sel.startTick*.05).toFixed(2)}s–${(sel.endTick*.05).toFixed(2)}s 替换为模板「${ovEntry.template_name}」（可网页试听或保存/发布）`
   :`已恢复 ${(sel.startTick*.05).toFixed(2)}s–${(sel.endTick*.05).toFixed(2)}s 为原算法自动过渡`);
 }finally{
  if(applyBtn)applyBtn.disabled=false;
 }
}
function appendTransitionGapBlock(startTick,endTick,pps){
 if(endTick<=startTick)return;
 const key=transitionGapKey(startTick,endTick);
 const ov=st.transitionOverrides[key];
 const sec=findRankedSectionForSpan(startTick,endTick);
 const isSel=st.selectedTransition&&st.selectedTransition.key===key;
 let label='自动过渡';
 let cls='sd-transition-block';
 let tip=`${(startTick*.05).toFixed(2)}s – ${(endTick*.05).toFixed(2)}s（点击可替换动作模板，双击试听该区间）`;
 if(ov){
  label=`模板 · ${ov.template_name}`;
  cls+=' is-template';
 }else if(sec){
  label=`${sec.tier===5?'🔥 ':''}L${sec.tier} ${sec.tier_label} (#${sec.rank})`;
  cls+=` tier-${sec.tier}`;
  tip=`${(startTick*.05).toFixed(2)}s – ${(endTick*.05).toFixed(2)}s · 算法判定：L${sec.tier} ${sec.tier_label}（强度排名 #${sec.rank}/${st.rankedSections.length} · 动能 ${Math.round((sec.rel_drive||0)*100)}% · 幅度 ${Math.round((sec.amp_gain||1)*100)}%）— 点击可替换模板，双击试听`;
 }
 if(isSel)cls+=' is-selected';
 const gap=mk('div',label,cls);
 gap.style.left=startTick*.05*pps+'px';
 gap.style.width=Math.max(4,(endTick-startTick)*.05*pps)+'px';
 gap.tabIndex=0;
 gap.setAttribute('role','button');
 gap.title=tip;
 gap.addEventListener('click',e=>{e.stopPropagation();selectTransitionGap(startTick,endTick);});
 gap.addEventListener('dblclick',e=>{e.stopPropagation();selectTransitionGap(startTick,endTick);seekTo(startTick*.05);startPlayback();});
 $('sdTransitionTrack').append(gap);
}
function showExecutionFrames(){return st.fineTuneMode||isFullscreen()||(!isGroupMode()&&(!st.editor||$('sdEditMode')?.value==='professional'||!st.editorCompiled||!st.editor.anchors.length));}
function renderEditor(){
 const track=$('sdKeyTrack');if(!track)return;
 syncGroupModeOption();
 renderGroupTrack();
 const full=isFullscreen();
 const showGroup=showGroupTrack();
 const showKey=showKeyTrack();
 const curves=showCurves();
 $('sdFrameTrack').hidden=!showExecutionFrames();
 $('sdCurveCanvas').hidden=!curves;
 track.replaceChildren();$('sdTransitionTrack').replaceChildren();renderKeyInspector();renderTransitionInspector();
 $('sdUpdateFrame').textContent=showExecutionFrames()&&st.selectedIdx>=0&&!currentKey()?'将选中执行帧设为关键点':'将当前姿态应用到关键点';
 const useFineTuneHistory=st.lastEditDomain==='finetune';
 const useGroupHistory=!useFineTuneHistory&&showGroup&&(!showKey||st.lastEditDomain==='group');
 $('sdUndo').disabled=(useFineTuneHistory?!st.fineTuneUndo.length:useGroupHistory?!st.groupUndo.length:!st.undo.length)||st.editorSaving||st.groupRendering;
 $('sdRedo').disabled=(useFineTuneHistory?!st.fineTuneRedo.length:useGroupHistory?!st.groupRedo.length:!st.redo.length)||st.editorSaving||st.groupRendering;
 renderFineTuneUI();
 if(showGroup&&!showKey){
  const segs=st.groupPlan.segments||[];
  $('sdEditorSummary').textContent=`电音热舞 · 组块模式 · ${segs.length} 个段落 · ${st.frames.length} 个执行帧${st.editorDirty?' · 未保存':''}${st.projectId?' · 项目 v'+st.projectRevision:''}${st.groupDetached?' · 已脱离段落编排':''}`;
  return;
 }
 if(!st.editor){$('sdEditorSummary').textContent='加载音频和动作后，可标记关键动作。';return;}
 const p=st.editor,pps=pxPerSec();
 const groupSummary=showGroup?`${(st.groupPlan.segments||[]).length} 个动作段 · `:'';
 $('sdEditorSummary').textContent=`${full?'全屏多轨视图 · ':''}${groupSummary}${p.anchors.length} 个锁定关键点 · ${st.frames.length} 个执行帧 · 总时长 ${(p.duration_ticks*.05).toFixed(2)} 秒 · 尾部保持 ${Math.max(0,Math.round(p.duration_ticks*50-st.audioDuration*1000))}ms（设备精度50ms）${st.editorDirty?' · 未保存':''}${st.projectId?' · 项目 v'+st.projectRevision:''}`;
 for(const beat of p.beats){const mark=mk('span',undefined,'sd-beat-mark');mark.style.left=beat*.05*pps+'px';track.append(mark);}
 for(const cut of (st.breathCuts||[])){
  const sTick=Math.round((cut.start_ms||0)/50),eTick=Math.round((cut.attack_ms||0)/50);
  if(eTick<=sTick)continue;
  const cm=mk('span','⏸→⚡','sd-breath-cut');
  cm.style.left=sTick*.05*pps+'px';
  cm.style.width=Math.max(12,(eTick-sTick)*.05*pps)+'px';
  cm.title=`急停屏息 ${(sTick*.05).toFixed(2)}s → 炸裂重击 ${(eTick*.05).toFixed(2)}s（${cut.duration_ms||((eTick-sTick)*50)}ms）· 点击跳至气口试听`;
  cm.addEventListener('click',e=>{e.stopPropagation();seekTo(Math.max(0,sTick*.05-0.8));});
  track.append(cm);
 }
 let previous=0;
 for(const key of p.anchors){
  const start=key.arrival-key.entry;
  if(start>previous){appendTransitionGapBlock(previous,start,pps);}
  previous=key.arrival+key.hold;
  const block=mk('div',undefined,'sd-key-block key-'+key.kind+(key.id===st.keyId?' is-selected':''));
  block.style.left=start*.05*pps+'px';block.style.width=Math.max(4,(key.entry+key.hold)*.05*pps)+'px';block.dataset.keyId=key.id;block.tabIndex=0;block.setAttribute('role','button');block.setAttribute('aria-label',`锁定关键点，到位 ${(key.arrival*.05).toFixed(2)} 秒；左右方向键移动`);
  block.title=`${(key.arrival*.05).toFixed(2)}秒到位 · 准备${(key.entry*.05).toFixed(2)}秒 · 停留${(key.hold*.05).toFixed(2)}秒；锁定仅限制自动调整`;
  const text=mk('span',`${key.kind==='boundary'?'⚑':'◆'} ${(key.arrival*.05).toFixed(2)}s 🔒`,'sd-key-text');
  const arrival=mk('span',undefined,'sd-key-arrival');arrival.style.left=key.entry*.05*pps+'px';
  const left=mk('span','↔','sd-key-handle left'),right=mk('span','↔','sd-key-handle right');
  for(const [node,label] of [[left,'调整准备时长'],[right,'调整停留时长']]){node.tabIndex=0;node.setAttribute('role','button');node.setAttribute('aria-label',label);}
  block.append(left,text,arrival,right);track.append(block);
  bindKeyDrag(block,key,'move');bindKeyDrag(left,key,'entry');bindKeyDrag(right,key,'hold');
 }
 if(previous<p.duration_ticks){appendTransitionGapBlock(previous,p.duration_ticks,pps);}
 if(st.editorCompiled?.smoothed_samples)$('sdEditorSummary').textContent+=' · 已自动平滑局部急转';
 if(!st.editorCompiled)$('sdEditorSummary').textContent+=' · 原始帧预览（待修正）';
 if(curves)drawEditorCurves();
}
function drawEditorCurves(){
 if(!showCurves()||!st.editor)return;
 const p=st.editor,pps=pxPerSec(),c=$('sdCurveCanvas'),scroll=$('sdTimelineScroll'),offset=Math.round(scroll.scrollLeft),width=Math.max(320,scroll.clientWidth);
 c.width=width;c.height=130;c.dataset.offsetPx=offset;c.style.position='sticky';c.style.left='0px';
 const ctx=c.getContext('2d');ctx.fillStyle='#101d31';ctx.fillRect(0,0,width,130);ctx.font='11px sans-serif';
 const loTick=Math.max(0,Math.floor(offset/pps*20)),hiTick=Math.min(p.duration_ticks,Math.ceil((offset+width)/pps*20));
 for(let j=0;j<4;j++){
  ctx.strokeStyle=['#38bdf8','#fb7185','#a78bfa','#34d399'][j];ctx.fillStyle=ctx.strokeStyle;ctx.fillText('s'+j+' 相对行程',8+j*105,12);ctx.beginPath();
  const [lo,hi]=p.profile.limits[j];
  for(let t=loTick;t<=hiTick;t++){const pose=(st.framePreviewPoses||st.editorCompiled.poses)[t],x=t*.05*pps-offset,y=115-(pose[j]-lo)/Math.max(1,hi-lo)*100;if(t===loTick)ctx.moveTo(x,y);else ctx.lineTo(x,y);}ctx.stroke();
 }

}
function projectForFrames(){
 if(!st.editor)return null;
 // Only include keyframe anchors when st.frames actually came from MotionEditor.compile().
 if(st.editorCompiled&&st.frames===st.editorCompiled.frames)return st.editor;
 return {...st.editor,anchors:[]};
}
async function saveEditorProject(){
 editorGuard();if(!st.audioUrl)throw Error('保存服务器项目需要先加载配套音频；仅动作可导出 .sh 或项目JSON');if(!st.editorCompiled)throw Error('当前动作存在冲突，请先修正后保存');
 stopPlayback(false);st.editorSaving=true;renderEditor();
 try{
  const result=await req('api/debug/project/save',{id:st.projectId,revision:st.projectRevision,title:$('sdGenTitle').value.trim()||'动作编辑项目',doll_id:st.editor.doll_id,audio_url:st.audioUrl,project:projectForFrames(),frames:st.frames});
  st.projectId=result.id;st.projectRevision=result.revision;st.editorDirty=false;st.actionDirty=false;
  st.audioUrl=result.audio_url;st.deviceAudioUrl=result.device_audio_url;st.actionUrl=result.action_url;st.deviceActionUrl=result.device_action_url;
  $('sdWebAudio').src=st.audioUrl;editorError(null);setStatus('项目已保存为 v'+result.revision+'，可继续编辑、实机播放或发布');await refreshEditorProjects().catch(()=>{});
 }finally{st.editorSaving=false;renderTimeline();}
}
async function refreshEditorProjects(){
 if(!$('sdProjectSelect'))return;
 const data=await req('api/debug/projects'),box=$('sdProjectSelect');box.replaceChildren();const empty=mk('option','选择编辑项目');empty.value='';box.append(empty);
 for(const p of data.projects){const option=mk('option',`${p.title} · ${p.doll_id} · v${p.revision}`);option.value=p.id;box.append(option);}box.value=st.projectId||'';
}
async function runAnalyzeKeys(isAuto=false){
 if(!st.editor||!st.audioUrl||st.editorSaving)return;
 if(isAuto&&(!st.editorCompiled||st.editor.anchors.length))return;
 if(!isAuto)editorGuard();
 const version=st.editorVersion,button=$('sdAnalyzeKeys');
 if(button)button.disabled=true;
 if(!isAuto)setStatus('正在分析声学重音和节奏变化，不调用生成模型…');
 try{
  const data=await req('api/debug/analyze',{audio_url:st.audioUrl});
  if(version!==st.editorVersion){if(!isAuto)throw Error('分析期间编辑已变化，请重新分析以保留当前修改');return;}
  if(Array.isArray(data.sections)&&data.sections.length)st.rankedSections=data.sections;
  if(Array.isArray(data.breath_cuts))st.breathCuts=data.breath_cuts;
  let p=window.MotionEditor.copy(st.editor),compiled=st.editorCompiled,count=0,skipped=0,extended=0;
  p.beats=data.beats_ms.map(t=>Math.round(t/50));
  if(st.anchorBaseFrames&&st.anchorBaseFrames.length){
   const used=new Set(p.anchors.map(a=>a.frame_idx).filter(Number.isInteger));
   for(const m of data.markers){
    const tick=Math.round(m.time_ms/50);
    if(p.anchors.some(a=>Math.abs(a.arrival-tick)<40))continue;
    const fi=window.MotionEditor.nearestFrameIndex(st.anchorBaseFrames,tick,used);
    if(fi<0){skipped++;continue;}
    const bf=st.anchorBaseFrames[fi];
    if(p.anchors.some(a=>Math.abs(a.arrival-bf.end_tick)<20)){skipped++;continue;}
    used.add(fi);
    p.anchors.push({id:'key_'+Math.random().toString(36).slice(2,14),arrival:bf.end_tick,entry:Math.min(12,Math.max(1,bf.speed||8)),hold:0,source_tick:bf.end_tick,frame_idx:fi,joints:bf.joints.slice(),kind:m.kind,locked:true});
    count++;
   }
   p.anchors.sort((a,b)=>a.arrival-b.arrival);
   compiled=compileProjectClean(p);
  }else{
   for(const m of data.markers){
    const tick=Math.round(m.time_ms/50);
    if(p.anchors.some(a=>Math.abs(a.arrival-tick)<40))continue;
    try{
     const result=window.MotionEditor.suggestAnchor(p,tick,m.kind,compiled);
     if(result.error)skipped++;
     else{p=result.project;compiled=result.compiled;count++;if(result.extended)extended++;}
    }catch(_){skipped++;}
    await new Promise(resolve=>setTimeout(resolve,0));
    if(version!==st.editorVersion){if(!isAuto)throw Error('分析期间编辑已变化，已保留当前修改，请重新分析');return;}
   }
  }
  if(isAuto){
   st.editor=p;st.editorCompiled=compiled;attachGroupToEditor();renderTimeline();
   return;
  }
  if(!count){renderTimeline();editorError(null);setStatus(`宏观分段与气口已投射到轨道（${st.rankedSections.length} 个乐章段落，${st.breathCuts.length} 处急停气口）`);return;}
  if(commitEditor(p))setStatus(`已投射 ${st.rankedSections.length||count} 个宏观乐章段落与 ${st.breathCuts.length} 处急停气口`);
 }finally{if(button)button.disabled=false;}
}
function initMotionEditor(){
 if(!$('sdKeyTrack')||!window.MotionEditor)return;
 const run=fn=>async()=>{try{await fn();}catch(error){editorError(error);}};
 $('sdTimelineScroll').addEventListener('scroll',()=>{cancelAnimationFrame(st.scrollPaint);st.scrollPaint=requestAnimationFrame(()=>{const width=$('sdTimelineContent').clientWidth;drawRuler(width);drawWave(width);drawEditorCurves();});},{passive:true});
 $('sdEditMode').onchange=renderTimeline;
 $('sdEditorDevicePlay').onclick=()=>$('sdDevicePlay').click();$('sdEditorDeviceStop').onclick=()=>$('sdDeviceStop').click();
 $('sdGenTitle').addEventListener('input',()=>{if(st.editor&&!st.editorSaving){st.editorDirty=true;renderEditor();}});
 $('sdAddKey').onclick=()=>addEditorKey();
 $('sdUndo').onclick=()=>editorHistory(false);$('sdRedo').onclick=()=>editorHistory(true);
 $('sdApplyKey').onclick=()=>editKey({arrival:Math.round(Number($('sdKeyArrival').value)*20),entry:Math.round(Number($('sdKeyEntry').value)*20),hold:Math.round(Number($('sdKeyHold').value)*20),kind:$('sdKeyKind').value});
 if($('sdApplyTransition'))$('sdApplyTransition').onclick=run(()=>applyTransitionTemplate());
 if($('sdRestoreTransition'))$('sdRestoreTransition').onclick=run(()=>applyTransitionTemplate('auto'));
 if($('sdPlayTransition'))$('sdPlayTransition').onclick=()=>{if(!st.selectedTransition)return;seekTo(st.selectedTransition.startTick*.05);startPlayback();};
 loadSegmentTemplates();
 $('sdAnalyzeKeys').onclick=run(()=>runAnalyzeKeys(false));
 $('sdSaveProject').onclick=run(saveEditorProject);
 $('sdLoadProject').onclick=run(async()=>{
  if(!replaceAllowed())return;const id=$('sdProjectSelect').value;if(!id)throw Error('请选择编辑项目');
  const version=st.editorVersion,data=await req('api/debug/project?id='+encodeURIComponent(id));if(version!==st.editorVersion)throw Error('加载期间编辑发生变化，已保留当前内容');stopPlayback(true);
  resetFineTuneState(false);$('sdDoll').value=data.doll_id;st.profile=data.project.profile;st.editor=data.project;st.editorCompiled=window.MotionEditor.compile(st.editor);
  const keepSavedFrames=!st.editor.anchors.length||!!st.editor.group_plan;
  st.frames=keepSavedFrames?data.frames:st.editorCompiled.frames;
  DOLL_SERVOS[data.doll_id].joints.forEach((joint,j)=>{joint[1]=st.profile.limits[j][0];joint[2]=st.profile.limits[j][1];joint[3]=st.profile.stand[j];});renderSliders();
  const signature=frames=>frames.map(f=>[f.speed,f.delay,f.loop,...f.joints].join(',')).join(';');const recompiled=!keepSavedFrames&&signature(st.frames)!==signature(data.frames);
  st.projectId=data.id;st.projectRevision=data.revision;st.editorDirty=recompiled;st.actionDirty=recompiled;st.keyId=null;st.undo=[];st.redo=[];st.editorVersion++;st.activeContentId='';st.activePubKey='';st.selectedIdx=-1;
  for(const [key,name] of [['audioUrl','audio_url'],['deviceAudioUrl','device_audio_url'],['actionUrl','action_url'],['deviceActionUrl','device_action_url']])st[key]=data[name];
  st.audioDuration=data.duration;st.peaks=data.peaks;$('sdWebAudio').src=st.audioUrl;$('sdGenTitle').value=data.title;$('sdAudioName').textContent=data.title+'（项目音频）';$('sdActionName').textContent=st.frames.length+' 个执行帧（编辑项目）';
  clearGroupState();
  if(data.project?.group_plan){installGroupState(data.project.group_plan,data.project.group_timeline||[],data.motif_catalog||[],data.project.group_style||null);}
  renderTimeline();editorError(null);setStatus('已打开编辑项目 v'+data.revision+(recompiled?'；已重新编排，请保存新版本后播放':''));
 });
 $('sdExportProject').onclick=run(async()=>{
  editorGuard();const url=URL.createObjectURL(new Blob([JSON.stringify(st.editor)],{type:'application/json'})),a=mk('a');a.href=url;a.download='motion-project.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
 });
 $('sdImportProject').onclick=()=>$('sdProjectFile').click();
 $('sdProjectFile').onchange=async event=>{
  try{
   editorGuard();const file=event.target.files[0];if(!file)return;if(file.size>4*1024*1024)throw Error('项目文件最大 4MB');
   const project=JSON.parse(await file.text());if(project.doll_id!==st.editor.doll_id||project.duration_ticks!==st.editor.duration_ticks)throw Error('请先加载对应玩偶及相同时长的原音频');
   project.profile=st.profile;commitEditor(project,null);
  }catch(error){editorError(error);}finally{event.target.value='';}
 };
 document.addEventListener('keydown',event=>{
  if((event.ctrlKey||event.metaKey)&&!/INPUT|TEXTAREA|SELECT/.test(event.target.tagName)){
   if(event.key.toLowerCase()==='z'){event.preventDefault();editorHistory(event.shiftKey);return;}
   if(event.key.toLowerCase()==='y'){event.preventDefault();editorHistory(true);return;}
  }
  if(event.code==='Space'||event.key===' '){
   const tag=event.target?.tagName||'';
   const typ=(event.target?.type||'').toLowerCase();
   const typing=(tag==='TEXTAREA'||tag==='SELECT'||event.target?.isContentEditable||(tag==='INPUT'&&!['range','checkbox','radio','button','submit'].includes(typ)));
   if(typing||(!st.audioUrl&&!st.frames.length))return;
   event.preventDefault();
   if(st.playing)stopPlayback(false);
   else startPlayback();
  }
 });
 window.addEventListener('beforeunload',event=>{if(st.editorDirty){event.preventDefault();event.returnValue='';}});
 initGroupEditor();
 refreshEditorProjects().catch(()=>{});
}

function wsBase(){
 const proto=location.protocol==='https:'?'wss:':'ws:';
 const prefix=location.pathname.replace(/\/[^/]*$/,'');
 return `${proto}//${location.host}${prefix}/ws/console`;
}

function setStatus(msg){for(const id of ['sdStatus','sdEditorStatus'])if($(id))$(id).textContent=msg;}

function renderSliders(vals,s4Val){
 clearPendingPose();
 const cfg=DOLL_SERVOS[$('sdDoll').value]||DOLL_SERVOS['MINI-WOODY'];
 const box=$('sdSliders');box.replaceChildren();
 cfg.joints.forEach(([label,min,max,def],idx)=>{
  const v=vals&&vals[idx]!==undefined?Math.max(min,Math.min(max,Number(vals[idx]))):def;
  const row=mk('div',undefined,'sd-slider-row');
  const title=mk('span',`${label} [${min}..${max}]`);
  const valEl=mk('strong',String(v));
  const input=document.createElement('input');
  input.type='range';input.min=min;input.max=max;input.value=v;input.dataset.joint=String(idx);
  input.oninput=()=>{valEl.textContent=input.value;commitPoseEdit('joints');scheduleSend();};
  input.onchange=()=>{commitPoseEdit('joints');finishPoseEdit();};
  input.onpointerdown=()=>{st.poseDragging=true;clearTimeout(st.throttle);st.throttle=0;};
  row.append(title,input,valEl);box.append(row);
 });
 const s4Wrap=$('sdS4Wrap');
 if(s4Wrap){
  s4Wrap.replaceChildren();
  s4Wrap.hidden=!cfg.hasS4;
  if(cfg.hasS4){
   const lbl=document.createElement('label');
   const chk=document.createElement('input');
   chk.type='checkbox';chk.id='sdS4Toggle';chk.checked=!!s4Val;
   const stateText=mk('span',chk.checked?'亮 (1)':'灭 (0)','micro');
   chk.onchange=()=>{stateText.textContent=chk.checked?'亮 (1)':'灭 (0)';commitPoseEdit('s4');finishPoseEdit();};
   lbl.append(chk,document.createTextNode('胸灯开关 (s4)'));
   s4Wrap.append(lbl,stateText);
  }
 }
}

function setSliderValues(vals,s4Val){
 const inputs=[...$('sdSliders').querySelectorAll('input')];
 inputs.forEach((inp,i)=>{
  if(vals[i]===undefined)return;
  const min=Number(inp.min),max=Number(inp.max);
  const v=Math.max(min,Math.min(max,Number(vals[i])));
  inp.value=v;if(inp.nextElementSibling)inp.nextElementSibling.textContent=String(v);
 });
 const s4Chk=$('sdS4Toggle');
 if(s4Chk&&s4Val!==undefined){
  s4Chk.checked=!!s4Val;
  const stEl=$('sdS4Wrap')?.querySelector('.micro');
  if(stEl)stEl.textContent=s4Chk.checked?'亮 (1)':'灭 (0)';
 }
}

const POSE_REALTIME_SPEED=1,POSE_MIN_INTERVAL_MS=150,POSE_INPUT_DEBOUNCE_MS=150;
function currentJoints(){return [...$('sdSliders').querySelectorAll('input')].map(n=>Number(n.value));}
function currentS4(){const cfg=DOLL_SERVOS[$('sdDoll')?.value];return (cfg&&cfg.hasS4&&$('sdS4Toggle')?.checked)?1:0;}
function sendCmd(obj){if(!st.ws||st.ws.readyState!==1)return false;st.ws.send(JSON.stringify(obj));return true;}
function clearPendingPose(){clearTimeout(st.throttle);st.throttle=0;st.pendingPose=null;st.poseDragging=false;}
function armPoseSend(){
 clearTimeout(st.throttle);st.throttle=0;
 if(!st.pendingPose||st.poseDragging)return;
 const now=performance.now(),wait=Math.max(st.poseQuietUntil-now,st.lastPoseSentAt+POSE_MIN_INTERVAL_MS-now);
 if(wait>0){st.throttle=setTimeout(armPoseSend,Math.ceil(wait));return;}
 const pose=st.pendingPose;st.pendingPose=null;
 if(sendCmd(pose))st.lastPoseSentAt=performance.now();
}
function sendPose(joints){
 clearPendingPose();if(!st.ws||st.ws.readyState!==1)return false;
 st.pendingPose={cmd:'servo_pose',mode:'frame',joints,speed:POSE_REALTIME_SPEED};st.poseQuietUntil=performance.now();armPoseSend();return true;
}
function scheduleSend(){
 clearTimeout(st.throttle);st.throttle=0;
 if(!st.ws||st.ws.readyState!==1){st.pendingPose=null;return;}
 st.pendingPose={cmd:'servo_pose',mode:'frame',joints:currentJoints(),speed:POSE_REALTIME_SPEED};
 st.poseQuietUntil=performance.now()+POSE_INPUT_DEBOUNCE_MS;armPoseSend();
}
function finishPoseDrag(){
 if(!st.poseDragging)return;st.poseDragging=false;
 if(st.pendingPose){st.poseQuietUntil=performance.now();armPoseSend();}
}

function recomputeFrameEndTicks(){
 let endTick=0;
 st.frames.forEach(f=>{
  f.duration_ms=f.speed*50+f.delay*100;
  endTick+=f.speed+2*f.delay;
  f.end_tick=endTick;
 });
}
function fineTuneStorageKey(){
 const doll=$('sdDoll')?.value||'MINI-WOODY';
 const src=st.activeContentId||st.projectId||($('sdGenTitle')?.value||'').trim()||'local';
 return `sd_finetune_v1:${doll}:${src}:${st.frames.length}`;
}
function saveFineTuneDraft(){
 if(!st.frames.length||!st.fineTuneModified.size){clearFineTuneDraft();return;}
 try{
  localStorage.setItem(fineTuneStorageKey(),JSON.stringify({
   frames:st.frames,
   modified:[...st.fineTuneModified],
   ts:Date.now()
  }));
 }catch(_){}
}
function clearFineTuneDraft(){
 try{localStorage.removeItem(fineTuneStorageKey());}catch(_){}
}
function tryRestoreFineTuneDraft(){
 if(!st.frames.length)return false;
 try{
  const raw=localStorage.getItem(fineTuneStorageKey());
  if(!raw)return false;
  const saved=JSON.parse(raw);
  if(!Array.isArray(saved.frames)||saved.frames.length!==st.frames.length||!Array.isArray(saved.modified)||!saved.modified.length)return false;
  st.fineTuneBaseline=JSON.parse(JSON.stringify(st.frames));
  st.frames=saved.frames;
  recomputeFrameEndTicks();
  st.fineTuneModified=new Set(saved.modified);
  refreshEditedFrames();
  setFineTuneMode(true,true);
  setStatus(`已恢复上次缓存的 ${st.fineTuneModified.size} 帧微调修改，可继续调整、放弃或点击「生成新动作」`);
  return true;
 }catch(_){return false;}
}
function resetFineTuneState(clearStorage){
 if(clearStorage)clearFineTuneDraft();
 st.fineTuneBaseline=null;st.framePreviewPoses=null;finishPoseEdit();
 st.fineTuneModified=new Set();
 st.fineTuneUndo=[];
 st.fineTuneRedo=[];
 renderFineTuneUI();
}
function renderFineTuneUI(){
 const toggle=$('sdFineTuneToggle'),gen=$('sdGenerateNewAction'),disc=$('sdDiscardFineTune'),badge=$('sdFineTuneBadge');
 const posePanel=document.querySelector('.sd-pose-panel');
 const count=st.fineTuneModified.size;
 if(toggle){
  toggle.textContent=st.fineTuneMode?'✏️ 逐帧微调模式：开':'✏️ 逐帧微调模式：关';
  toggle.setAttribute('aria-pressed',String(st.fineTuneMode));
  toggle.classList.toggle('sd-finetune-active',st.fineTuneMode);
 }
 if(posePanel)posePanel.classList.toggle('is-finetune',st.fineTuneMode);
 if(gen)gen.hidden=!count;
 if(disc)disc.hidden=!count;
 if(badge){
  badge.hidden=!count;
  if(count)badge.textContent=`已微调 ${count} 帧 · 已缓存`;
 }
}
function setFineTuneMode(enabled,silent){
 st.fineTuneMode=!!enabled;
 if(st.fineTuneMode&&!st.fineTuneBaseline&&st.frames.length){
  st.fineTuneBaseline=JSON.parse(JSON.stringify(st.frames));
 }
 renderFineTuneUI();
 renderTimeline();
 if(!silent){
  if(st.fineTuneMode){
   setStatus('已开启逐帧微调模式：按空格播放/暂停定位帧，调整右侧滑块或时长将自动写入当前帧并缓存');
  }else{
   setStatus(st.fineTuneModified.size?`已关闭逐帧微调模式（保留 ${st.fineTuneModified.size} 帧已缓存修改，可随时点击「生成新动作」）`:'已关闭逐帧微调模式');
  }
 }
}
function fitSpeedDelayForTicks(targetTicks,preferSpeed){
 let bestSp=Math.max(1,Math.min(199,Math.round(preferSpeed)||8));
 let bestDl=0,bestErr=Infinity;
 for(let sp=1;sp<=199;sp++){
  const rem=targetTicks-sp;
  if(rem<0||rem%2!==0)continue;
  const dl=rem/2;
  if(dl>255)continue;
  const err=Math.abs(sp-preferSpeed);
  if(err<bestErr){bestErr=err;bestSp=sp;bestDl=dl;}
 }
 if(bestErr===Infinity){
  bestSp=Math.max(1,Math.min(199,targetTicks));
  bestDl=Math.max(0,Math.min(255,Math.floor((targetTicks-bestSp)/2)));
 }
 return [bestSp,bestDl];
}
// All track views and preview/export consume the current execution frames.
function refreshEditedFrames(){
 if(st.deviceFilePreview){stopPlayback(false);}
 recomputeFrameEndTicks();
 st.actionDirty=true;st.editorDirty=true;st.editorVersion++;
 st.actionUrl='';st.deviceActionUrl='';
 st.deviceStreamNextIdx=-1;st.deviceLastPoseKey='';
 st.framePreviewPoses=st.editor&&window.MotionEditor
  ?window.MotionEditor.create(st.frames.map(f=>({...f,loop:0})),st.editor.duration_ticks*50,st.editor.profile).source:null;
 renderTimeline();
}
function finishPoseEdit(){st.poseEditActive=false;st.poseEditRecorded=false;}
function commitPoseEdit(reason){
 if(st.editorSaving||st.groupRendering)return;
 if(st.editor&&st.editor.doll_id!==$('sdDoll').value)return;
 st.poseEditActive=true;
 if(currentKey()&&!st.fineTuneMode&&reason==='joints'){
  if(!currentKey().joints.every((v,i)=>v===currentJoints()[i]))editKey({joints:currentJoints()});
  return;
 }
 if(st.selectedIdx<0||st.selectedIdx>=st.frames.length)return;
 // Selecting a frame makes right-panel edits part of the track immediately.
 st.fineTuneMode=true;
 commitFineTuneFrame(reason);
}
function commitFineTuneFrame(reason){
 if(!st.fineTuneMode||st.selectedIdx<0||st.selectedIdx>=st.frames.length)return;
 if(!st.fineTuneBaseline)st.fineTuneBaseline=JSON.parse(JSON.stringify(st.frames));
 const idx=st.selectedIdx;
 const prev=st.frames[idx];
 const nextJoints=currentJoints();
 const nextS4=currentS4();
 let nextSp=Math.max(1,Math.min(199,Math.round(Number($('sdSpeed')?.value)||prev.speed||8)));
 let nextDl=Math.max(0,Math.min(255,Math.round(Number($('sdDelay')?.value)||0)));
 const nextLoop=Math.max(0,Math.min(255,Math.round(Number($('sdLoop')?.value)||0)));
 const sameJoints=prev.joints.every((v,i)=>v===nextJoints[i]);
 if(sameJoints&&(prev.s4||0)===nextS4&&prev.speed===nextSp&&prev.delay===nextDl&&prev.loop===nextLoop)return;

 if(!st.poseEditActive||!st.poseEditRecorded){
  st.fineTuneUndo.push({frames:JSON.parse(JSON.stringify(st.frames)),modified:[...st.fineTuneModified],selectedIdx:idx});
  if(st.fineTuneUndo.length>60)st.fineTuneUndo.shift();
 }
 if(st.poseEditActive)st.poseEditRecorded=true;
 // Never mutate the compiled project's frame array: it is a different revision.
 st.frames=st.frames.map(f=>({...f,joints:f.joints.slice()}));
 const targetFrame=st.frames[idx];st.keyId=null;
 st.fineTuneRedo=[];
 st.lastEditDomain='finetune';

 const oldTicks=prev.speed+2*prev.delay;
 let newTicks=nextSp+2*nextDl;
 let delta=newTicks-oldTicks;
 let compMsg='';
 if(delta!==0&&idx+1<st.frames.length){
  const nxt=st.frames[idx+1];
  const nxtOldTicks=nxt.speed+2*nxt.delay;
  const maxAdd=nxtOldTicks-1;
  if(delta>maxAdd){
   delta=maxAdd;
   newTicks=oldTicks+delta;
   [nextSp,nextDl]=fitSpeedDelayForTicks(newTicks,nextSp);
   if($('sdSpeed'))$('sdSpeed').value=nextSp;
   if($('sdDelay'))$('sdDelay').value=nextDl;
   compMsg='（下一帧已达最短 50ms，已自动限幅以保持音画对齐）';
  }
  const targetNextTicks=nxtOldTicks-delta;
  const [compSp,compDl]=fitSpeedDelayForTicks(targetNextTicks,nxt.speed);
  nxt.speed=compSp;nxt.delay=compDl;
  st.fineTuneModified.add(idx+1);
  if(!compMsg)compMsg=`，已自动补偿第 ${idx+2} 帧时长以保持音乐对齐`;
 }

 targetFrame.joints=nextJoints;
 targetFrame.s4=nextS4;
 targetFrame.speed=nextSp;
 targetFrame.delay=nextDl;
 targetFrame.loop=nextLoop;
 st.fineTuneModified.add(idx);
 if(st.groupPlan)st.groupDetached=true;
 refreshEditedFrames();
 saveFineTuneDraft();
 if($('sdUndo'))$('sdUndo').disabled=!st.fineTuneUndo.length;
 if($('sdRedo'))$('sdRedo').disabled=!st.fineTuneRedo.length;
 setStatus(`已缓存第 ${idx+1} 帧微调${reason==='s4'?'（胸灯 '+(nextS4?'亮':'灭')+'）':''}${compMsg} · 共 ${st.fineTuneModified.size} 帧待生成`);
}
function fineTuneHistory(redo){
 const from=redo?st.fineTuneRedo:st.fineTuneUndo,to=redo?st.fineTuneUndo:st.fineTuneRedo;
 if(!from.length)return;
 const snap=from.pop();
 to.push({frames:JSON.parse(JSON.stringify(st.frames)),modified:[...st.fineTuneModified],selectedIdx:st.selectedIdx});
 st.frames=snap.frames;
 st.fineTuneModified=new Set(snap.modified);
 refreshEditedFrames();
 saveFineTuneDraft();
 if(snap.selectedIdx>=0&&snap.selectedIdx<st.frames.length)selectFrame(snap.selectedIdx,true);
 setStatus(redo?'已重做帧微调':'已撤销帧微调');
}
async function generateNewActionFromFineTune(){
 if(!st.frames.length){setStatus('当前没有动作帧');return;}
 const btn=$('sdGenerateNewAction');if(btn)btn.disabled=true;
 setStatus('正在将微调后的全部帧编译为新动作 .sh…');
 try{
  const res=await req('api/debug/compile-frames',{frames:st.frames});
  st.actionUrl=res.action_url||'';
  st.deviceActionUrl=res.device_action_url||'';
  st.actionDirty=false;
  const count=st.frames.length,kb=(Number(res.bytes||0)/1024).toFixed(1);
  if(st.profile&&window.MotionEditor){
   st.anchorBaseFrames=JSON.parse(JSON.stringify(st.frames));
   st.editor=window.MotionEditor.create(st.frames,st.audioDuration*1000,st.profile);
   try{st.editorCompiled=compileProjectClean(st.editor);}catch(_){st.editorCompiled=null;}
   st.editorDirty=true;st.editorVersion++;
  }
  clearFineTuneDraft();
  st.fineTuneBaseline=JSON.parse(JSON.stringify(st.frames));
  st.fineTuneModified=new Set();
  st.fineTuneUndo=[];st.fineTuneRedo=[];
  if($('sdActionName'))$('sdActionName').textContent=`微调新动作 (${count} 帧)`;
  renderTimeline();
  setStatus(`✅ 已生成新动作（${count} 帧，${kb} KB），可直接下载 .sh、实机联动播放或保存/发布到 App`);
 }catch(err){
  setStatus('生成新动作失败：'+err.message);
 }finally{
  if(btn)btn.disabled=false;
 }
}
function discardFineTuneEdits(){
 if(!st.fineTuneBaseline)return;
 if(!confirm(`确定放弃已缓存的 ${st.fineTuneModified.size} 帧微调，恢复为原始动作？`))return;
 st.frames=JSON.parse(JSON.stringify(st.fineTuneBaseline));
 recomputeFrameEndTicks();
 clearFineTuneDraft();
 st.fineTuneModified=new Set();
 st.fineTuneUndo=[];st.fineTuneRedo=[];
 refreshEditedFrames();
 if(st.selectedIdx>=0&&st.selectedIdx<st.frames.length)selectFrame(st.selectedIdx,true);
 setStatus('已放弃微调，恢复为原始动作');
}

function frameDurationMs(fr){
 const sp=Math.max(1,Number(fr.speed)||8);
 const dl=Math.max(0,Number(fr.delay)||0);
 return fr.duration_ms||(sp*50+dl*100);
}

function actionTotalSec(){
 return st.frames.reduce((acc,f)=>acc+frameDurationMs(f)/1000,0);
}

function totalTimelineSec(){
 if(st.editor)return st.editor.duration_ticks*.05;
 return Math.max(st.audioDuration||0,actionTotalSec(),8);
}

function pxPerSec(){return ZOOMS[st.zoomIdx]||80;}

function updateFrameInfo(){
 const el=$('sdFrameInfo');if(!el)return;
 if(!st.frames.length){el.textContent='动作帧：未加载';return;}
 const tot=actionTotalSec().toFixed(2);
 if(st.selectedIdx>=0&&st.selectedIdx<st.frames.length){
  const f=st.frames[st.selectedIdx];
  el.textContent=`选中第 ${st.selectedIdx+1}/${st.frames.length} 帧 · [${f.joints.join(', ')}] · speed=${f.speed} delay=${f.delay} loop=${f.loop} (${(frameDurationMs(f)/1000).toFixed(2)}s / 总 ${tot}s)${st.actionDirty?' *未编译':''}`;
 }else{
  el.textContent=`共 ${st.frames.length} 帧 · 总时长 ${tot}s${st.actionDirty?' *未编译':''}`;
 }
}

function selectFrame(idx,sendToDevice){
 finishPoseEdit();st.keyId=null;
 if(idx<0||idx>=st.frames.length){st.selectedIdx=-1;renderFrameTrack();updateFrameInfo();return;}
 st.selectedIdx=idx;
 const f=st.frames[idx];
 setSliderValues(f.joints,f.s4||0);
 if($('sdSpeed'))$('sdSpeed').value=f.speed;
 if($('sdDelay'))$('sdDelay').value=f.delay;
 if($('sdLoop'))$('sdLoop').value=f.loop;
 renderFrameTrack();
 updateFrameInfo();
 if(sendToDevice&&st.ws&&st.ws.readyState===1){
  sendPose(currentJoints());
 }
}

function drawRuler(width){
 const c=$('sdRulerCanvas');if(!c)return;
 const pps=pxPerSec(),h=28,offset=Math.round($('sdTimelineScroll')?.scrollLeft||0);
 width=Math.min(width,Math.max(320,$('sdTimelineScroll')?.clientWidth||1200));
 c.width=width;c.height=h;c.dataset.offsetPx=offset;c.style.position='sticky';c.style.left='0px';
 const ctx=c.getContext('2d');
 ctx.clearRect(0,0,width,h);
 ctx.fillStyle='#f8fafc';ctx.fillRect(0,0,width,h);
 ctx.strokeStyle='#cbd5e1';ctx.fillStyle='#475569';ctx.font='11px monospace';
 const step=pps>=140?0.5:1;
 const total=totalTimelineSec();
 for(let t=Math.floor(offset/pps/step)*step;t<=Math.min(total,(offset+width)/pps)+0.001;t+=step){
  const x=Math.round(t*pps-offset)+0.5;
  const major=Math.abs(t-Math.round(t))<0.01;
  ctx.beginPath();ctx.moveTo(x,major?8:16);ctx.lineTo(x,h);ctx.stroke();
  if(major)ctx.fillText(`${Math.round(t)}s`,x+3,13);
 }
}

function drawWave(width){
 const c=$('sdWaveCanvas');if(!c)return;
 const pps=pxPerSec(),h=72,offset=Math.round($('sdTimelineScroll')?.scrollLeft||0);
 width=Math.min(width,Math.max(320,$('sdTimelineScroll')?.clientWidth||1200));
 c.width=width;c.height=h;c.dataset.offsetPx=offset;c.style.position='sticky';c.style.left='0px';
 const ctx=c.getContext('2d');
 ctx.clearRect(0,0,width,h);
 ctx.fillStyle='#0f172a';ctx.fillRect(0,0,width,h);
 const mid=h/2;
 ctx.strokeStyle='rgba(148,163,184,0.25)';
 ctx.beginPath();ctx.moveTo(0,mid);ctx.lineTo(width,mid);ctx.stroke();
 if(!st.peaks.length||!st.audioDuration)return;
 const audioW=Math.max(1,Math.round(st.audioDuration*pps));
 ctx.fillStyle='#38bdf8';
 const n=st.peaks.length;
 for(let x=0;x<width&&offset+x<audioW;x++){
  const idx=Math.min(n-1,Math.floor(((offset+x)/audioW)*n));
  const [mn,mx]=st.peaks[idx];
  const yTop=mid-mx*(mid-4);
  const yBot=mid-mn*(mid-4);
  ctx.fillRect(x,yTop,1,Math.max(1,yBot-yTop));
 }
}

function activeFrameAt(sec){
 let t=0;
 for(let i=0;i<st.frames.length;i++){
  const dur=frameDurationMs(st.frames[i])/1000;
  if(sec>=t&&sec<t+dur)return i;
  t+=dur;
 }
 return -1;
}

function renderFrameTrack(width){
 const track=$('sdFrameTrack');if(!track)return;
 const pps=pxPerSec();
 if(width)track.style.width=`${width}px`;
 track.replaceChildren();
 if(!showExecutionFrames())return;
 let leftSec=0;
 const activeIdx=st.playing?activeFrameAt(st.currentTime):-1;
 st.frames.forEach((f,i)=>{
  const dur=frameDurationMs(f)/1000;
  const w=Math.max(2,Math.round(dur*pps)-1);
  const block=mk('div',undefined,'sd-frame-block');
  if(i===st.selectedIdx)block.classList.add('is-selected');
  if(st.fineTuneModified.has(i))block.classList.add('is-modified');
  if(i===activeIdx)block.classList.add('is-playing');
  block.style.left=`${Math.round(leftSec*pps)}px`;
  block.style.width=`${w}px`;
  const s4Tag=(f.s4?` s4=${f.s4}`:'');
  block.title=`#${i+1}${st.fineTuneModified.has(i)?' [已微调]':''} [${f.joints.join(',')}]${s4Tag} sp=${f.speed} dl=${f.delay} (${dur.toFixed(2)}s)`;
  const head=mk('span',`#${i+1}${st.fineTuneModified.has(i)?'●':''}${f.s4?'💡':''}`,'sd-fb-idx');
  const body=mk('span',f.joints.join('/'),'sd-fb-joints');
  block.dataset.frame=String(i);block.append(head,body);
  block.onclick=ev=>{ev.stopPropagation();st.keyId=st.editor?.anchors.find(a=>a.arrival===f.end_tick)?.id||null;selectFrame(i,true);renderEditor();};
  track.append(block);
  leftSec+=dur;
 });
}

function updatePlayheadUI(){
 const pps=pxPerSec();
 if($('sdPlayhead'))$('sdPlayhead').style.left=`${Math.round(st.currentTime*pps)}px`;
 if($('sdTimeInfo'))$('sdTimeInfo').textContent=`${fmtTime(st.currentTime)} / ${fmtTime(totalTimelineSec())}`;
 const act=st.playing?activeFrameAt(st.currentTime):-1;
 if(act!==st.lastActiveIdx){
  const previous=st.lastActiveIdx;st.lastActiveIdx=act;
  const blocks=$('sdFrameTrack')?.children||[];
  blocks[previous]?.classList.remove('is-playing');blocks[act]?.classList.add('is-playing');
 }
}

function renderTimeline(){
 if(!$('sdTimelineContent'))return;
 const pps=pxPerSec();
 const width=Math.max(640,$('sdTimelineScroll')?.clientWidth||0,Math.ceil(totalTimelineSec()*pps)+40);
 $('sdTimelineContent').style.width=`${width}px`;
 if($('sdZoomLabel'))$('sdZoomLabel').textContent=`${pps} px/s`;
 drawRuler(width);
 drawWave(width);
 renderFrameTrack(width);
 updatePlayheadUI();
 updateFrameInfo();
 renderEditor();
}

function initTrackFullscreen(){
 const editor=$('sdTrackEditor'),button=$('sdFullscreen'),hint=$('sdFullscreenHint');
 if(!editor||!button)return;
 let expanded=false,nativeOwned=false,busy=false,savedScroll=null,inertNodes=[],resizeFrame=0;
 const redraw=()=>{
  cancelAnimationFrame(resizeFrame);
  resizeFrame=requestAnimationFrame(()=>{
   const scroll=$('sdTimelineScroll'),left=scroll?.scrollLeft||0;
   renderTimeline();if(scroll)scroll.scrollLeft=left;
  });
 };
 function setExpanded(value){
  if(expanded===value)return;
  expanded=value;
  if(value){
   savedScroll=[window.scrollX,window.scrollY];
   // Isolate the editor without moving or rebuilding its live audio/servo nodes.
   for(let node=editor;node.parentElement&&node!==document.body;node=node.parentElement){
    for(const sibling of node.parentElement.children){
     if(sibling!==node&&!sibling.inert){inertNodes.push(sibling);sibling.inert=true;}
    }
   }
  }else{
   for(const node of inertNodes)node.inert=false;
   inertNodes=[];
  }
  editor.classList.toggle('is-expanded',value);
  document.body.classList.toggle('sd-editor-fullscreen',value);
  button.textContent=value?'退出全屏':'全屏编辑';button.setAttribute('aria-pressed',String(value));
  if(hint){hint.hidden=true;hint.textContent='';}
  if($('sdEditorStatus')){$('sdEditorStatus').hidden=!value;$('sdEditorStatus').textContent=$('sdStatus')?.textContent||'';}
  button.focus({preventScroll:true});
  if(!value&&savedScroll)window.scrollTo(...savedScroll);
  redraw();
 }
 button.addEventListener('click',async()=>{
  if(busy)return;
  busy=true;
  try{
   if(expanded){
    if(document.fullscreenElement===editor)await document.exitFullscreen();
    else setExpanded(false);
   }else{
    setExpanded(true);
    // HTTP, embedded browsers, and mobile browsers can deny native fullscreen.
    // The same editor remains expanded in-page in that case.
    if(editor.requestFullscreen&&!document.fullscreenElement){
     try{await editor.requestFullscreen();}catch(_){/* Keep the in-page editor. */}
    }
   }
  }catch(_){if(document.fullscreenElement!==editor)setExpanded(false);}
  finally{busy=false;}
 });
 document.addEventListener('fullscreenchange',()=>{
  if(document.fullscreenElement===editor){
   if(!expanded){document.exitFullscreen().catch(()=>{});return;}
   nativeOwned=true;
  }
  else if(nativeOwned){nativeOwned=false;setExpanded(false);}
 });
 document.addEventListener('keydown',event=>{
  if(event.key==='Escape'&&expanded&&document.fullscreenElement!==editor){event.preventDefault();setExpanded(false);}
 });
 window.addEventListener('resize',redraw);
}

function syncDeviceFrameAt(sec,force){
 if(st.deviceFilePreview)return true;
 if(!$('sdSyncDevicePlay')?.checked||!st.ws||st.ws.readyState!==1||!st.frames.length){
  st.deviceSyncActive=false;return false;
 }
 const idx=activeFrameAt(sec);
 if(idx<0)return false;
 if(!force&&idx===st.deviceStreamNextIdx)return true;
 st.deviceStreamNextIdx=idx;
 const f=st.frames[idx];
 const joints=f.joints.slice(0,4).map(v=>Math.max(0,Math.min(255,Math.round(v))));
 const key=joints.join(',');
 if(!force&&key===st.deviceLastPoseKey)return true;
 st.deviceLastPoseKey=key;
 const sp=Math.max(1,Math.min(199,Math.round(Number(f.speed)||8)));
 if(sendCmd({cmd:'servo_pose',mode:'frame',joints,speed:sp})){
  st.deviceSyncActive=true;
  return true;
 }
 return false;
}

function scrollPlayheadIntoView(){
 const scroll=$('sdTimelineScroll');if(!scroll)return;
 const x=Math.round(st.currentTime*pxPerSec());
 const pad=Math.min(120,scroll.clientWidth*0.2);
 if(x<scroll.scrollLeft+20||x>scroll.scrollLeft+scroll.clientWidth-pad){
  scroll.scrollLeft=Math.max(0,x-Math.round(scroll.clientWidth*0.35));
 }
}

function seekTo(sec){
 const restartFilePreview=st.playing&&st.deviceFilePreview;
 if(restartFilePreview)stopPlayback(false);
 st.currentTime=Math.max(0,Math.min(totalTimelineSec(),sec));
 const audio=$('sdWebAudio');
 if(audio&&st.audioUrl&&isFinite(audio.duration)){
  audio.currentTime=Math.min(audio.duration,st.currentTime);
 }
 st.playStartOffset=st.currentTime;
 st.playStartPerf=performance.now();
 if(restartFilePreview){startPlayback();return;}
 updatePlayheadUI();
 if(st.playing&&$('sdSyncDevicePlay')?.checked&&st.ws&&st.ws.readyState===1){
  st.deviceStreamNextIdx=-1;
  st.deviceLastPoseKey='';
  syncDeviceFrameAt(st.currentTime,true);
 }
}

function stopPlayback(resetZero){
 st.playbackRequestId++;st.deviceFilePreview=false;
 const wasPlaying=st.playing;
 st.playing=false;
 if(st.rafId){cancelAnimationFrame(st.rafId);st.rafId=0;}
 const audio=$('sdWebAudio');
 if(audio&&!audio.paused)audio.pause();
 st.deviceStreamNextIdx=-1;
 st.deviceLastPoseKey='';
 if(st.deviceSyncActive){
  st.deviceSyncActive=false;
  sendCmd({cmd:'stop'});
 }
 if(resetZero){
  seekTo(0);
 }else{
  updatePlayheadUI();
  if(wasPlaying&&st.frames.length){
   let idx=activeFrameAt(st.currentTime);
   if(idx<0)idx=Math.max(0,st.frames.length-1);
   selectFrame(idx,false);
   scrollPlayheadIntoView();
   setStatus(`已暂停于 第 ${idx+1}/${st.frames.length} 帧 (${fmtTime(st.currentTime)})${st.fineTuneMode?' · 调整右侧滑块或时长将自动缓存到该帧':' · 可开启「逐帧微调模式」直接修改该帧'}`);
  }
 }
}

function tickPlayback(){
 if(!st.playing)return;
 const audio=$('sdWebAudio');
 if(audio&&st.audioUrl&&!audio.paused){
  st.currentTime=audio.currentTime;
 }else{
  st.currentTime=st.playStartOffset+(performance.now()-st.playStartPerf)/1000;
 }
 if($('sdSyncDevicePlay')?.checked&&st.ws&&st.ws.readyState===1&&st.frames.length){
  syncDeviceFrameAt(st.currentTime,false);
 }
 if(showGroupTrack()&&$('sdGroupLoop')?.checked){
  const g=currentGroupEntry();
  if(g&&st.currentTime>=g.end_ms/1000){seekTo(g.start_ms/1000);}
 }
 if(st.currentTime>=totalTimelineSec()){stopPlayback(true);return;}
 updatePlayheadUI();
 scrollPlayheadIntoView();
 st.rafId=requestAnimationFrame(tickPlayback);
}

async function startPlayback(){
 clearPendingPose();finishPoseEdit();
 const requestId=++st.playbackRequestId;
 // Existing firmware's servo_pose only accepts four joints. Play the actual .sh
 // for EVE so s4 is preserved without requiring a firmware update.
 if($('sdDoll').value==='MINI-EVE'&&$('sdSyncDevicePlay')?.checked&&st.ws?.readyState===1&&st.frames.length){
  if(st.playing)stopPlayback(false);
  const token=st.playbackRequestId;
  setStatus('正在准备包含胸灯的最新动作试听…');
  try{
   let result,revision;
   do{
    revision=st.editorVersion;
    const frames=extractFramesInTickRange(st.frames,Math.floor(st.currentTime*20),st.frames.reduce((n,f)=>n+f.speed+2*f.delay,0));
    if(!frames.length)return;
    result=await req('api/debug/compile-frames',{frames});
    if(token!==st.playbackRequestId)return;
   }while(revision!==st.editorVersion);
   if(!sendCmd({cmd:'action_play',audio_url:'',action_url:result.device_action_url}))return;
   st.deviceFilePreview=true;st.deviceSyncActive=true;
  }catch(error){setStatus('试听准备失败：'+error.message);return;}
 }
 else if(requestId!==st.playbackRequestId)return;
 const audio=$('sdWebAudio');
 st.playing=true;
 st.playStartOffset=st.currentTime;
 st.playStartPerf=performance.now();
 st.deviceStreamNextIdx=-1;
 st.deviceLastPoseKey='';
 if(audio&&st.audioUrl){
  audio.currentTime=Math.min(audio.duration||st.currentTime,st.currentTime);
  audio.play().catch(()=>{});
 }
 const synced=syncDeviceFrameAt(st.currentTime,true);
 if(synced)setStatus(st.deviceFilePreview?'试听中（PC 播音频 + 玩偶动作与胸灯，按空格键暂停定位帧）':'试听中（PC 播音频 + 玩偶逐帧同步动作，按空格键暂停定位帧）');
 else if($('sdSyncDevicePlay')?.checked&&(!st.ws||st.ws.readyState!==1))setStatus('试听中（设备 WS 未连接，仅网页播放音频）');
 if(st.rafId)cancelAnimationFrame(st.rafId);
 st.rafId=requestAnimationFrame(tickPlayback);
}

function makeFrameFromUI(){
 const speed=Math.max(1,Math.min(199,Number($('sdSpeed').value)||8));
 const delay=Math.max(0,Math.min(255,Number($('sdDelay').value)||0));
 const loop=Math.max(0,Math.min(255,Number($('sdLoop').value)||0));
 return {loop,joints:currentJoints(),s4:currentS4(),speed,delay,duration_ms:speed*50+delay*100};
}

async function ensureCompiledAction(){
 finishPoseEdit();
 for(;;){
  const revision=st.editorVersion;
  const url=await compileCurrentAction();
  if(revision===st.editorVersion)return url;
  st.actionDirty=true;
 }
}
async function compileCurrentAction(){
 if(st.fineTuneBaseline||st.editorCompiled?.warped){
  const res=await req('api/debug/compile-frames',{frames:st.frames});
  st.actionUrl=res.action_url;st.deviceActionUrl=res.device_action_url;st.actionDirty=false;
  updateFrameInfo();return st.deviceActionUrl;
 }
 if(st.groupPlan&&!st.groupDetached&&!st.actionDirty&&st.deviceActionUrl){
  return st.deviceActionUrl;
 }
 if(st.editor){
  editorGuard();if(!st.editorCompiled){const res=await req('api/debug/compile-frames',{frames:st.frames});st.actionUrl=res.action_url;st.deviceActionUrl=res.device_action_url;st.actionDirty=false;return st.deviceActionUrl;}
  if(!st.audioUrl){const result=await req('api/debug/compile-frames',{project:projectForFrames(),frames:st.frames,doll_id:st.editor.doll_id});st.actionUrl=result.action_url;st.deviceActionUrl=result.device_action_url;st.actionDirty=false;return st.deviceActionUrl;}
  if(st.editorDirty||st.actionDirty||!st.deviceActionUrl)await saveEditorProject();return st.deviceActionUrl;
 }
 if(!st.frames.length)return '';
 if(!st.actionDirty&&st.deviceActionUrl)return st.deviceActionUrl;
 const res=await req('api/debug/compile-frames',{frames:st.frames});
 st.actionUrl=res.action_url;
 st.deviceActionUrl=res.device_action_url;
 st.actionDirty=false;
 updateFrameInfo();
 return st.deviceActionUrl;
}

function renderPublishedList(){
 const sel=$('sdPubSelect');if(!sel)return;
 const q=($('sdPubFilter')?.value||'').trim();
 const items=st.published.filter(it=>!q||it.doll_id===q);
 sel.replaceChildren();
 const ph=mk('option',items.length?`-- 请选择已发布内容 (共 ${items.length} 条) --`:'暂无匹配的已发布内容');
 ph.value='';sel.append(ph);
 items.forEach(it=>{
  const key=`${it.content_id}:${it.doll_id||''}`;
  const dur=it.duration_ms?` · ${(it.duration_ms/1000).toFixed(1)}s`:'';
  const vis=it.visibility==='beta'?` · 内测(${(it.visible_sns||[]).join(',')})`:'';
  const o=mk('option',`${it.title||it.content_id} [${it.doll_id||'通用'} · ${it.content_type||'内容'}${dur}${vis}]`);
  o.value=key;
  if(key===st.activePubKey)o.selected=true;
  sel.append(o);
 });
}

function loadSelectedPublished(){
 const key=$('sdPubSelect')?.value||'';
 if(!key)return;
 const it=st.published.find(x=>`${x.content_id}:${x.doll_id||''}`===key);
 if(it)loadPublishedTracks(it);
}

function currentRoleId(){
 const d=canonicalDollId($('sdDoll')?.value||'MINI-WOODY');
 if(DOLL_SERVOS[d]?.role)return DOLL_SERVOS[d].role;
 return d.startsWith('MINI-')?d.slice(5).toLowerCase():d.toLowerCase();
}

function renderGenControls(){
 const sel=$('sdGenAlgo'),typeSel=$('sdGenType');
 if(!sel||!typeSel)return;
 const role=currentRoleId(),mtype=typeSel.value||'dialogue',prev=sel.value;
 const algos=(st.algorithms||[]).filter(a=>(a.roles||[]).includes(role)&&a.type===mtype);
 sel.replaceChildren();
 for(const [id,label] of [['gentle','轻微（节奏踩拍）'],['natural','自然（节奏踩拍）'],['intense','剧烈（节奏踩拍）']]){
  const o=mk('option',label);o.value=id;sel.append(o);
 }
 for(const a of algos){
  const o=mk('option',a.name||a.id);o.value=a.id;sel.append(o);
 }
 if([...sel.options].some(o=>o.value===prev))sel.value=prev;
 else sel.value='natural';
 updateGenVisibility();
}

function updateGenVisibility(){
 const algoId=$('sdGenAlgo')?.value||'natural';
 const algo=(st.algorithms||[]).find(a=>a.id===algoId);
 if($('sdGenAdv'))$('sdGenAdv').hidden=!algo;
 if($('sdGenArr'))$('sdGenArr').hidden=!(algo&&algo.arrangement_editor);
 const manual=$('sdGenArrMode')?.value==='manual';
 if($('sdGenAccentsWrap'))$('sdGenAccentsWrap').hidden=!manual;
 if($('sdGenQuietWrap'))$('sdGenQuietWrap').hidden=!manual;
}

function buildMotionStylePayload(){
 const mtype=$('sdGenType')?.value||'dialogue';
 const algoId=$('sdGenAlgo')?.value||'natural';
 const algo=(st.algorithms||[]).find(a=>a.id===algoId);
 if(!algo)return {type:mtype,intensity:algoId};
 const out={
  type:mtype,intensity:'intense',algorithm:algo.id,algorithm_version:algo.version,
  amplitude:Number($('sdGenAmp')?.value||1),pace:$('sdGenPace')?.value||'normal',
  sync_offset_ms:Number($('sdGenOffset')?.value||0),encoding:$('sdGenEnc')?.value||'keyframes'
 };
 if(algo.arrangement_editor){
  const mode=$('sdGenArrMode')?.value||'auto';
  const density=$('sdGenArrDensity')?.value||'spacious';
  const arr={mode,density};
  if(mode==='manual'){
   arr.accents_ms=($('sdGenAccents')?.value||'').split(/[,\s]+/).map(s=>Number(s)).filter(n=>Number.isFinite(n)&&n>0).map(n=>Math.round(n*1000));
   arr.quiet_ranges=($('sdGenQuiet')?.value||'').split(/[,\s]+/).map(tok=>{
    const m=tok.match(/^(\d+(?:\.\d+)?)-(\d+(?:\.\d+)?)$/);
    return m?{start_ms:Math.round(Number(m[1])*1000),end_ms:Math.round(Number(m[2])*1000),gain:0.35}:null;
   }).filter(Boolean);
  }
  out.arrangement=arr;
 }
 return out;
}

async function regenerateMotion(playOnDevice){
 if(!replaceAllowed())return;
 if(!st.audioUrl){setStatus('请先加载已发布内容或上传音频');return;}
 if(playOnDevice&&(!st.ws||st.ws.readyState!==1)){setStatus('请先绑定并连接在线设备');return;}
 setStatus('正在按新策略生成动作…');
 try{
  const stylePayload=buildMotionStylePayload();
  const res=await req('api/debug/regenerate-motion',{
   audio_url:st.audioUrl,
   doll_id:$('sdDoll').value,
   motion_style:stylePayload
  });
  st.frames=res.frames||[];
  st.actionUrl=res.action_url||'';
  st.deviceActionUrl=res.device_action_url||'';
  st.actionDirty=false;
  st.selectedIdx=st.frames.length?0:-1;
  await resetMotionProject();
  if(Array.isArray(res.diagnostics?.sections)&&res.diagnostics.sections.length)st.rankedSections=res.diagnostics.sections;
  if(Array.isArray(res.diagnostics?.breath_cuts))st.breathCuts=res.diagnostics.breath_cuts;
  if(res.diagnostics?.group_plan){
   installGroupState(res.diagnostics.group_plan,res.diagnostics.group_timeline||[],res.diagnostics.motif_catalog||[],stylePayload);
  }
  if($('sdActionName'))$('sdActionName').textContent=`已重生成 (${st.frames.length} 帧)`;
  renderTimeline();
  if(st.selectedIdx>=0)selectFrame(0,false);
  if(playOnDevice){
   await ensureCompiledAction();
   sendCmd({cmd:'action_play',audio_url:st.deviceAudioUrl||'',action_url:st.deviceActionUrl||''});
   setStatus(`已生成 ${st.frames.length} 帧并下发实机播放`);
  }else{
   setStatus(`动作重生成完成：${st.frames.length} 帧（可点击网页试听或生成并实机播放）`);
  }
 }catch(err){setStatus('生成失败：'+err.message);}
}

async function publishDebugContent(){
 if(!st.audioUrl||!st.frames.length){setStatus('请先加载音频和动作后再发布');return;}
 setStatus('正在发布到 App…');
 try{
  if(st.editor&&st.editorCompiled&&!st.editorCompiled.warped&&!st.fineTuneModified.size&&(st.editorDirty||!st.projectId))await saveEditorProject();
  await ensureCompiledAction();
  const title=($('sdGenTitle')?.value||'').trim()||`调试作品_${$('sdDoll').value}`;
  const visibility=$('sdPubVisibility')?.value||'beta';
  const rawSn=($('sdPubBetaSn')?.value||$('sdDevice')?.value||'').trim();
  const visibleSns=visibility==='beta'?rawSn.split(/[,\s;]+/).map(s=>s.trim().toUpperCase()).filter(Boolean):[];
  if(visibility==='beta'&&!visibleSns.length){setStatus('内测可见需要绑定设备或填写至少一个设备 SN');return;}
  const res=await req('api/debug/publish',{
   audio_url:st.audioUrl,
   action_url:st.actionUrl,
   doll_id:$('sdDoll').value,
   title,
   content_id:st.activeContentId,
   visibility,
   visible_sns:visibleSns,
   ...(st.editor&&st.projectId?{editor_project_id:st.projectId,editor_revision:st.projectRevision}:{})
  });
  st.activeContentId=res.content_id||'';
  const scopeMsg=res.visibility==='beta'?`仅内测 SN(${(res.visible_sns||[]).join(',')})可见`:'全员公开';
  setStatus(`已发布到 App（${scopeMsg}）：「${res.title}」(${res.content_id})`);
  loadPublished();
 }catch(err){setStatus('发布失败：'+err.message);}
}

async function loadPublished(){
 try{
  const data=await req('api/debug/published');
  st.published=data.contents||[];
  st.algorithms=data.algorithms||[];
  renderPublishedList();
  renderGenControls();
  const requested=new URLSearchParams(location.search),cid=requested.get('content_id'),did=requested.get('doll_id');
  if(cid&&!st.openedFromRelease){const item=st.published.find(it=>it.content_id===cid&&(!did||it.doll_id===did));if(item){st.openedFromRelease=true;await loadPublishedTracks(item);}else setStatus('当前角色未找到此发布内容，请检查内容是否已下架');}
 }catch(e){
  setStatus('加载已发布内容失败：'+e.message);
 }
}

async function loadPublishedTracks(item){
 if(!replaceAllowed())return;
 setStatus(`正在加载「${item.title||item.content_id}」轨道…`);
 try{
  const q=`content_id=${encodeURIComponent(item.content_id)}&doll_id=${encodeURIComponent(item.doll_id||'')}`;
  const d=await req(`api/debug/published-tracks?${q}`);
  st.activePubKey=`${item.content_id}:${item.doll_id||''}`;
  st.activeContentId=d.content_id||'';
  if($('sdGenTitle'))$('sdGenTitle').value=d.title||'';
  renderPublishedList();
  st.audioUrl=d.audio_url||'';
  st.deviceAudioUrl=d.device_audio_url||'';
  st.actionUrl=d.action_url||'';
  st.deviceActionUrl=d.device_action_url||'';
  st.audioDuration=Number(d.duration)||0;
  st.peaks=d.peaks||[];
  st.frames=d.frames||[];
  st.actionDirty=false;
  st.selectedIdx=st.frames.length?0:-1;
  if($('sdAudioName'))$('sdAudioName').textContent=d.audio_url?`${d.title} (已加载)`:'无音频';
  if($('sdActionName'))$('sdActionName').textContent=st.frames.length?`${st.frames.length} 帧`:'无动作';
  if($('sdWebAudio'))$('sdWebAudio').src=st.audioUrl||'';
  if(d.doll_id&&DOLL_SERVOS[d.doll_id]){$('sdDoll').value=d.doll_id;renderSliders();renderGenControls();}
  stopPlayback(true);
  await resetMotionProject();
  if(d.group_plan){
   installGroupState(d.group_plan,d.group_timeline||[],d.motif_catalog||[],d.group_style||null);
  }
  renderTimeline();
  if(st.selectedIdx>=0)selectFrame(0,false);
  resetFineTuneState(false);
  if(!tryRestoreFineTuneDraft()){
   setStatus(`已加载「${d.title}」：${st.frames.length} 帧，音频 ${st.audioDuration.toFixed(1)}s`);
  }
 }catch(e){
  setStatus('加载轨道失败：'+e.message);
 }
}

async function applyDeviceDoll(sn,newDollId,announce){
 const doll=canonicalDollId(newDollId);
 if(!doll)return;
 const sel=$('sdDevice');
 if(sel){
  const opt=[...sel.options].find(o=>o.value===sn);
  if(opt){opt.dataset.doll=doll;opt.textContent=`${sn} (${doll}) · 在线`;}
 }
 if(!DOLL_SERVOS[doll])return;
 const changed=$('sdDoll')?.value!==doll;
 if(changed){
  $('sdDoll').value=doll;
  renderSliders();
  renderGenControls();
  renderPublishedList();
  try{
   const cfg=await req('api/debug/editor-profile?doll_id='+encodeURIComponent(doll));
   st.profile=cfg;
   DOLL_SERVOS[cfg.doll_id].joints.forEach((joint,j)=>{joint[1]=cfg.limits[j][0];joint[2]=cfg.limits[j][1];joint[3]=cfg.stand[j];});
   renderSliders();
  }catch(_){}
  if(announce)setStatus(`检测到玩偶已更新为 ${DOLL_SERVOS[doll].name} (${doll})，已自动刷新工作台`);
 }
}

async function refreshDevices(preferSn){
 const sel=$('sdDevice');
 const prevSn=(typeof preferSn==='string'&&preferSn)?preferSn:(sel?.value||'');
 try{
  const data=await req('api/debug/devices');
  if($('sdLogin'))$('sdLogin').hidden=true;
  if($('sdWorkspace'))$('sdWorkspace').hidden=false;
  sel.replaceChildren();
  for(const d of data.devices||[]){
   const o=mk('option',`${d.sn} (${d.doll_id||'未识别'})${d.online?' · 在线':' · 离线'}`);
   o.value=d.sn;o.dataset.doll=d.doll_id||'';sel.append(o);
  }
  if(!sel.options.length){
   const o=mk('option','未绑定设备（请在 App 开启调试获取4位配对码）');o.value='';sel.append(o);
   if(st.ws){try{st.ws.close();}catch(_){}st.ws=null;}
   setStatus('未绑定设备（请输入 App 上的 4 位配对码绑定）');
  }else{
   if(prevSn&&[...sel.options].some(o=>o.value===prevSn))sel.value=prevSn;
   connectDevice();
  }
  loadPublished();if($('sdProjectSelect'))refreshEditorProjects().catch(()=>{});
 }catch(e){
  if(e.status===401&&$('sdLogin')){$('sdLogin').hidden=false;if($('sdWorkspace'))$('sdWorkspace').hidden=true;}
  setStatus('获取设备失败：'+e.message);
 }
}

async function bindByPairCode(){
 const input=$('sdPairCode'),code=(input?.value||'').trim();
 if(!/^\d{4}$/.test(code)){setStatus('请输入 4 位数字配对码');input?.focus();return;}
 setStatus('正在配对绑定设备…');
 try{
  const res=await req('api/debug/pair-bind',{code});
  if(input)input.value='';
  await refreshDevices(res.sn);
  if(res.doll_id)await applyDeviceDoll(res.sn,res.doll_id,true);
  setStatus(`已绑定设备 ${res.sn}${res.doll_id?' ('+res.doll_id+')':''}${res.online?' · 已在线':' · 等待设备上线'}`);
 }catch(e){setStatus('配对绑定失败：'+e.message);}
}

async function unbindSelectedDevice(){
 const sn=$('sdDevice')?.value||'';
 if(!sn){setStatus('当前没有已绑定设备');return;}
 if(!confirm(`确定解绑设备 ${sn}？解绑后需重新输入 App 配对码绑定。`))return;
 try{
  await req('api/debug/pair-unbind',{sn});
  if(st.ws){try{st.ws.close();}catch(_){}st.ws=null;}
  await refreshDevices();
  setStatus(`已解绑设备 ${sn}`);
 }catch(e){setStatus('解绑失败：'+e.message);}
}

function connectDevice(){
 clearPendingPose();
 if(st.ws){try{st.ws.close();}catch(_){}st.ws=null;}
 const sn=$('sdDevice').value;if(!sn)return;
 if($('sdPubBetaSn')&&!$('sdPubBetaSn').value.trim())$('sdPubBetaSn').value=sn;
 const opt=$('sdDevice').selectedOptions?.[0];
 if(opt?.dataset.doll&&DOLL_SERVOS[opt.dataset.doll])applyDeviceDoll(sn,opt.dataset.doll,false);
 setStatus(`正在连接 ${sn}…`);
 st.ws=new WebSocket(wsBase()+'?sn='+encodeURIComponent(sn));
 st.ws.onmessage=ev=>{
  try{
   const m=JSON.parse(ev.data);
   if(m.event==='state'){
    if(m.doll_id)applyDeviceDoll(sn,m.doll_id,true);
    setStatus(m.online?`已连接 ${sn} (${m.doll_id||'在线'})`:`设备 ${sn} 未在线（请在 App 开启实机舵机调试）`);
   }else if(m.event==='doll_changed'){
    applyDeviceDoll(m.sn||sn,m.doll_id,true);
   }else if(m.event==='device_online'){
    if(m.doll_id)applyDeviceDoll(m.sn||sn,m.doll_id,true);
    setStatus(`设备 ${m.sn||sn} 已上线${m.doll_id?' ('+m.doll_id+')':''}`);
   }else if(m.event==='device_offline')setStatus(`设备 ${m.sn||sn} 已离线`);
   else if(m.event==='error')setStatus(m.error);
   else if(m.event==='ack'){
    if(!m.ok)setStatus(`设备指令 ${m.cmd} 失败：${m.error||'未知错误'}`);
    else if(m.cmd==='servo_pose'){if(!st.playing)setStatus(m.control_mode==='frame'&&m.mcu_cmd===1?'舵机动作帧已发送（0x01）':'设备未确认动作帧控制模式（0x01），请更新设备固件后使用');}
    else setStatus(`设备已接收 ${m.cmd}`);
   }
  }catch(_){}
 };
 st.ws.onclose=()=>setStatus('WS 连接已关闭');
}

function bindTimelineSeek(el){
 if(!el)return;
 el.addEventListener('click',ev=>{
  const rect=el.getBoundingClientRect();
  const x=ev.clientX-rect.left+Number(el.dataset.offsetPx||0);
  seekTo(x/pxPerSec());
 });
}

function initServoDebug(){
 if(!$('sdDoll')||!$('sdSliders'))return;
 window.addEventListener('pointerup',finishPoseDrag);
 window.addEventListener('pointercancel',clearPendingPose);
 window.addEventListener('blur',clearPendingPose);
 const dollSel=$('sdDoll');dollSel.replaceChildren();
 for(const [id,cfg] of Object.entries(DOLL_SERVOS)){const o=mk('option',`${cfg.name} (${id})`);o.value=id;dollSel.append(o);}
 const pubFilter=$('sdPubFilter');
 if(pubFilter){
  pubFilter.replaceChildren();
  const allOpt=mk('option','全部玩偶');allOpt.value='';pubFilter.append(allOpt);
  for(const [id,cfg] of Object.entries(DOLL_SERVOS)){const o=mk('option',`${cfg.name} (${id})`);o.value=id;pubFilter.append(o);}
 }
 if($('sdFineTuneToggle'))$('sdFineTuneToggle').onclick=()=>setFineTuneMode(!st.fineTuneMode);
 if($('sdGenerateNewAction'))$('sdGenerateNewAction').onclick=generateNewActionFromFineTune;
 if($('sdDiscardFineTune'))$('sdDiscardFineTune').onclick=discardFineTuneEdits;
 for(const id of ['sdSpeed','sdDelay','sdLoop']){
  if($(id)){
   $(id).addEventListener('input',()=>{if($(id).value!==''&&$(id).validity.valid)commitPoseEdit(id);});
   $(id).addEventListener('change',()=>{commitPoseEdit(id);finishPoseEdit();});
  }
 }
 dollSel.onchange=()=>{renderSliders();renderGenControls();if(st.editor){if(st.editor.doll_id!==dollSel.value)editorError(Error('玩偶与项目不一致，请切回项目玩偶或重新加载素材'));else{editorError(null);if(currentKey())setSliderValues(currentKey().joints);}}};
 renderSliders();
 renderGenControls();
 initTrackFullscreen();
 initMotionEditor();

 $('sdRefresh').onclick=()=>refreshDevices();
 $('sdDevice').onchange=connectDevice;
 if($('sdPairBind'))$('sdPairBind').onclick=bindByPairCode;
 if($('sdPairUnbind'))$('sdPairUnbind').onclick=unbindSelectedDevice;
 if($('sdPairCode'))$('sdPairCode').addEventListener('keydown',ev=>{if(ev.key==='Enter'){ev.preventDefault();bindByPairCode();}});
 if($('sdPubRefresh'))$('sdPubRefresh').onclick=loadPublished;
 if($('sdPubFilter'))$('sdPubFilter').onchange=renderPublishedList;
 if($('sdPubSelect'))$('sdPubSelect').onchange=loadSelectedPublished;
 if($('sdPubLoad'))$('sdPubLoad').onclick=loadSelectedPublished;
 if($('sdLab'))$('sdLab').onclick=()=>{
  const match=(st.audioUrl||'').match(/debug-media\/([A-Za-z0-9_-]{20,64})\/audio\.mp3$/);
  if(!match)return setStatus('请先上传音频或载入作品音轨。');
  const params=new URLSearchParams({audio:match[1],model:$('sdDoll').value,type:$('sdGenType').value});
  window.open('motion-lab.html#'+params,'_blank','noopener');
 };
 if($('sdGenType'))$('sdGenType').onchange=renderGenControls;
 if($('sdGenAlgo'))$('sdGenAlgo').onchange=updateGenVisibility;
 if($('sdGenArrMode'))$('sdGenArrMode').onchange=updateGenVisibility;
 if($('sdRegenBtn'))$('sdRegenBtn').onclick=()=>regenerateMotion(false);
 if($('sdRegenPlayBtn'))$('sdRegenPlayBtn').onclick=()=>regenerateMotion(true);
 if($('sdPublishBtn'))$('sdPublishBtn').onclick=publishDebugContent;
 if($('sdPubVisibility')){
  const syncVis=()=>{if($('sdPubBetaSnWrap'))$('sdPubBetaSnWrap').hidden=$('sdPubVisibility').value!=='beta';};
  $('sdPubVisibility').onchange=syncVis;syncVis();
 }

 if($('sdPickAction'))$('sdPickAction').onclick=()=>$('sdActionFile').click();
 if($('sdActionFile'))$('sdActionFile').onchange=async ev=>{
  const f=ev.target.files?.[0];if(!f)return;if(!replaceAllowed()){ev.target.value='';return;}
  setStatus(`正在解析动作 ${f.name}…`);
  try{
   const res=await uploadBin('api/debug/upload-action',f);
   st.frames=res.frames||[];st.actionUrl=res.action_url||'';st.deviceActionUrl=res.device_action_url||'';
   st.actionDirty=false;st.selectedIdx=st.frames.length?0:-1;
   await resetMotionProject();
   if($('sdActionName'))$('sdActionName').textContent=`${f.name} (${st.frames.length} 帧)`;
   renderTimeline();
   if(st.selectedIdx>=0)selectFrame(0,false);
   resetFineTuneState(false);
   if(!tryRestoreFineTuneDraft())setStatus(`已加载动作 ${f.name}：${st.frames.length} 帧`);
  }catch(err){setStatus('动作上传失败：'+err.message);}
  ev.target.value='';
 };

 if($('sdPickAudio'))$('sdPickAudio').onclick=()=>$('sdAudioFile').click();
 if($('sdAudioFile'))$('sdAudioFile').onchange=async ev=>{
  const f=ev.target.files?.[0];if(!f)return;if(!replaceAllowed()){ev.target.value='';return;}
  setStatus(`正在分析音频 ${f.name}…`);
  try{
   const res=await uploadBin('api/debug/upload-audio',f);
   st.audioUrl=res.audio_url||'';st.deviceAudioUrl=res.device_audio_url||'';
   st.activeContentId='';
   if($('sdGenTitle'))$('sdGenTitle').value=f.name.replace(/\.[^.]+$/,'');
   st.audioDuration=Number(res.duration)||0;st.peaks=res.peaks||[];
   if($('sdAudioName'))$('sdAudioName').textContent=`${f.name} (${st.audioDuration.toFixed(1)}s)`;
   if($('sdWebAudio'))$('sdWebAudio').src=st.audioUrl;
   stopPlayback(true);
   await resetMotionProject();
   renderTimeline();
   setStatus(`已加载音频 ${f.name}：${st.audioDuration.toFixed(1)}s`);
  }catch(err){setStatus('音频上传失败：'+err.message);}
  ev.target.value='';
 };

 if($('sdZoomOut'))$('sdZoomOut').onclick=()=>{st.zoomIdx=Math.max(0,st.zoomIdx-1);renderTimeline();};
 if($('sdZoomIn'))$('sdZoomIn').onclick=()=>{st.zoomIdx=Math.min(ZOOMS.length-1,st.zoomIdx+1);renderTimeline();};
 if($('sdWebPlay'))$('sdWebPlay').onclick=startPlayback;
 if($('sdWebPause'))$('sdWebPause').onclick=()=>stopPlayback(false);
 if($('sdWebStop'))$('sdWebStop').onclick=()=>stopPlayback(true);
 if($('sdWebAudio'))$('sdWebAudio').onended=()=>stopPlayback(true);

 bindTimelineSeek($('sdRulerCanvas'));
 bindTimelineSeek($('sdWaveCanvas'));
 bindTimelineSeek($('sdCurveCanvas'));

 if($('sdInsertBefore'))$('sdInsertBefore').onclick=()=>{
  if(st.editor){addEditorKey(Math.max(.05,st.currentTime-.5));return;}
  const pos=st.selectedIdx>=0?st.selectedIdx:0;
  st.frames.splice(pos,0,makeFrameFromUI());st.actionDirty=true;
  renderTimeline();selectFrame(pos,false);
 };
 if($('sdInsertAfter'))$('sdInsertAfter').onclick=()=>{
  if(st.editor){addEditorKey(Math.min(totalTimelineSec(),st.currentTime+.5));return;}
  const pos=st.selectedIdx>=0?st.selectedIdx+1:st.frames.length;
  st.frames.splice(pos,0,makeFrameFromUI());st.actionDirty=true;
  renderTimeline();selectFrame(pos,false);
 };
 if($('sdDupFrame'))$('sdDupFrame').onclick=()=>{
  if(st.editor){const key=currentKey();if(!key){editorError(Error('请选择一个关键点'));return;}const next=st.editor.anchors.find(a=>a.arrival>key.arrival);addEditorKey((key.arrival+key.hold+(next?next.arrival-next.entry:st.editor.duration_ticks))*.025,key.joints);return;}
  if(st.selectedIdx<0||st.selectedIdx>=st.frames.length)return;
  const copy=JSON.parse(JSON.stringify(st.frames[st.selectedIdx]));
  const pos=st.selectedIdx+1;
  st.frames.splice(pos,0,copy);st.actionDirty=true;
  renderTimeline();selectFrame(pos,false);
 };
 if($('sdUpdateFrame'))$('sdUpdateFrame').onclick=()=>{
  if(st.editor){if(currentKey())editKey({joints:currentJoints()});else if(st.selectedIdx>=0)addEditorKey((st.frames[st.selectedIdx].end_tick||1)*.05,currentJoints());else editorError(Error('请先选择关键点或专业模式中的执行帧'));return;}
  if(st.selectedIdx<0||st.selectedIdx>=st.frames.length)return;
  st.frames[st.selectedIdx]=makeFrameFromUI();st.actionDirty=true;
  renderTimeline();selectFrame(st.selectedIdx,false);
 };
 if($('sdDelFrame'))$('sdDelFrame').onclick=()=>{
  if(st.editor){if(!currentKey()){editorError(Error('请选择要删除的关键点'));return;}const project=window.MotionEditor.copy(st.editor);project.anchors=project.anchors.filter(a=>a.id!==st.keyId);commitEditor(project,null);return;}
  if(st.selectedIdx<0||st.selectedIdx>=st.frames.length)return;
  st.frames.splice(st.selectedIdx,1);st.actionDirty=true;
  const next=Math.min(st.selectedIdx,st.frames.length-1);
  renderTimeline();selectFrame(next,false);
 };
 if($('sdClearTrack'))$('sdClearTrack').onclick=()=>{
  if(!replaceAllowed())return;clearGroupState();resetFineTuneState(true);st.editor=null;st.editorCompiled=null;st.editorDirty=false;st.keyId=null;st.undo=[];st.redo=[];st.projectId=null;st.projectRevision=0;st.editorVersion++;
  st.frames=[];st.peaks=[];st.audioDuration=0;st.audioUrl='';st.deviceAudioUrl='';st.actionUrl='';st.deviceActionUrl='';
  st.actionDirty=false;st.selectedIdx=-1;st.activePubKey='';
  if($('sdAudioName'))$('sdAudioName').textContent='未选择';
  if($('sdActionName'))$('sdActionName').textContent='未选择';
  if($('sdWebAudio'))$('sdWebAudio').removeAttribute('src');
  stopPlayback(true);renderPublishedList();renderTimeline();
 };

 if($('sdDownloadSh'))$('sdDownloadSh').onclick=async ()=>{
  if(!st.frames.length){setStatus('当前没有可导出的动作帧');return;}
  try{
   await ensureCompiledAction();
   const a=document.createElement('a');a.href=st.actionUrl;a.download='motion.sh';a.click();
  }catch(err){setStatus('导出失败：'+err.message);}
 };

 if($('sdDevicePlay'))$('sdDevicePlay').onclick=async ()=>{
  if(!st.ws||st.ws.readyState!==1){setStatus('请先绑定并连接在线设备');return;}
  if(!st.deviceAudioUrl&&!st.frames.length){setStatus('请先加载音频或动作');return;}
  try{
   const actUrl=await ensureCompiledAction();
   sendCmd({cmd:'action_play',audio_url:st.deviceAudioUrl||'',action_url:actUrl||''});
   setStatus('已下发实机联动播放指令…');
  }catch(err){setStatus('编译动作失败：'+err.message);}
 };

 if($('sdDeviceStop'))$('sdDeviceStop').onclick=()=>{clearPendingPose();if(!sendCmd({cmd:'stop'}))setStatus('请先连接在线设备');};
 if($('sdStop'))$('sdStop').onclick=()=>{clearPendingPose();if(!sendCmd({cmd:'stop'}))setStatus('请先连接在线设备');};

 $('sdStand').onclick=()=>{
  const cfg=DOLL_SERVOS[$('sdDoll').value]||DOLL_SERVOS['MINI-WOODY'];
  const stand=cfg.joints.map(j=>j[3]);
  setSliderValues(stand,0);
  commitPoseEdit('stand');finishPoseEdit();
  if(!sendPose(stand))setStatus('请先连接在线设备');
 };
 $('sdSend').onclick=()=>{
  if(!sendPose(currentJoints()))setStatus('请先连接在线设备');
 };

 if($('sdLoginForm'))$('sdLoginForm').onsubmit=async e=>{
  e.preventDefault();
  try{await window.StudioLogin.login();$('sdCode').value='';await refreshDevices();}
  catch(err){setStatus(err.message);}
 };

 renderTimeline();
 const btn=$('customServoDebugBtn'),dlg=$('servoDebugDialog');
 if(btn&&dlg&&typeof dlg.showModal==='function'){
  $('sdClose').onclick=()=>dlg.close();
  dlg.addEventListener('close',()=>{if(st.ws){try{st.ws.close();}catch(_){}st.ws=null;}});
  btn.onclick=()=>{dlg.showModal();refreshDevices();};
 }else if($('sdWorkspace')){
  refreshDevices();
 }
}

if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',initServoDebug);
else initServoDebug();
})();
