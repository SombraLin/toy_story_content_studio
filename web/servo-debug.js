'use strict';
(function(){
const DOLL_SERVOS={
 'MINI-WOODY':{name:'胡迪',joints:[['左臂 (s0)',5,70,70],['右臂 (s1)',5,70,70],['点头 (s2)',5,70,40],['腰部 (s3)',5,155,80]]},
 'MINI-BUZZ':{name:'巴斯',joints:[['左臂 (s0)',10,173,173],['右臂 (s1)',10,190,173],['点头 (s2)',10,95,60],['腰部 (s3)',10,173,90]]},
 'MINI-JESSIE':{name:'翠丝',joints:[['左臂 (s0)',10,100,20],['腰部 (s1)',10,105,60],['右臂 (s2)',10,100,20],['点头 (s3)',5,60,60]]},
 'MINI-REX':{name:'抱抱龙',joints:[['嘴巴 (s0)',10,170,170],['双臂 (s1)',10,170,60],['尾巴 (s2)',10,170,90],['转头 (s3)',10,170,170]]},
 'MINI-ALIEN':{name:'三眼仔',joints:[['转头 (s0)',10,150,80],['眼睛 (s1)',10,150,80],['右臂 (s2)',10,150,150],['左臂 (s3)',10,150,150]]},
 'MINI-LOTSO':{name:'草莓熊',joints:[['眉耳 (s0)',10,70,10],['眼睛 (s1)',10,180,180],['右臂 (s2)',10,180,180],['左臂 (s3)',10,180,180]]}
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
 ws:null,throttle:0,pendingPose:null,
 published:[],algorithms:[],activePubKey:'',activeContentId:'',
 frames:[],selectedIdx:-1,actionDirty:false,
 peaks:[],audioDuration:0,
 audioUrl:'',deviceAudioUrl:'',actionUrl:'',deviceActionUrl:'',
 zoomIdx:1,currentTime:0,playing:false,rafId:0,playStartPerf:0,playStartOffset:0,
 lastActiveIdx:-1
};

function wsBase(){
 const proto=location.protocol==='https:'?'wss:':'ws:';
 const prefix=location.pathname.replace(/\/[^/]*$/,'');
 return `${proto}//${location.host}${prefix}/ws/console`;
}

function setStatus(msg){if($('sdStatus'))$('sdStatus').textContent=msg;}

function renderSliders(vals){
 const cfg=DOLL_SERVOS[$('sdDoll').value]||DOLL_SERVOS['MINI-WOODY'];
 const box=$('sdSliders');box.replaceChildren();
 cfg.joints.forEach(([label,min,max,def],idx)=>{
  const v=vals&&vals[idx]!==undefined?Math.max(min,Math.min(max,Number(vals[idx]))):def;
  const row=mk('div',undefined,'sd-slider-row');
  const title=mk('span',`${label} [${min}..${max}]`);
  const valEl=mk('strong',String(v));
  const input=document.createElement('input');
  input.type='range';input.min=min;input.max=max;input.value=v;input.dataset.joint=String(idx);
  input.oninput=()=>{valEl.textContent=input.value;scheduleSend();};
  row.append(title,input,valEl);box.append(row);
 });
}

function setSliderValues(vals){
 const inputs=[...$('sdSliders').querySelectorAll('input')];
 inputs.forEach((inp,i)=>{
  if(vals[i]===undefined)return;
  const min=Number(inp.min),max=Number(inp.max);
  const v=Math.max(min,Math.min(max,Number(vals[i])));
  inp.value=v;if(inp.nextElementSibling)inp.nextElementSibling.textContent=String(v);
 });
}

function currentJoints(){return [...$('sdSliders').querySelectorAll('input')].map(n=>Number(n.value));}
function sendCmd(obj){if(!st.ws||st.ws.readyState!==1)return false;st.ws.send(JSON.stringify(obj));return true;}
function scheduleSend(){
 st.pendingPose={cmd:'servo_pose',joints:currentJoints(),speed:Number($('sdSpeed').value)||6};
 if(st.throttle)return;
 st.throttle=setTimeout(()=>{st.throttle=0;if(st.pendingPose){sendCmd(st.pendingPose);st.pendingPose=null;}},60);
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
 if(idx<0||idx>=st.frames.length){st.selectedIdx=-1;renderFrameTrack();updateFrameInfo();return;}
 st.selectedIdx=idx;
 const f=st.frames[idx];
 setSliderValues(f.joints);
 if($('sdSpeed'))$('sdSpeed').value=f.speed;
 if($('sdDelay'))$('sdDelay').value=f.delay;
 if($('sdLoop'))$('sdLoop').value=f.loop;
 renderFrameTrack();
 updateFrameInfo();
 if(sendToDevice&&st.ws&&st.ws.readyState===1){
  sendCmd({cmd:'servo_pose',joints:currentJoints(),speed:Number(f.speed)||8});
 }
}

function drawRuler(width){
 const c=$('sdRulerCanvas');if(!c)return;
 const pps=pxPerSec(),h=28;
 c.width=width;c.height=h;
 const ctx=c.getContext('2d');
 ctx.clearRect(0,0,width,h);
 ctx.fillStyle='#f8fafc';ctx.fillRect(0,0,width,h);
 ctx.strokeStyle='#cbd5e1';ctx.fillStyle='#475569';ctx.font='11px monospace';
 const step=pps>=140?0.5:1;
 const total=totalTimelineSec();
 for(let t=0;t<=total+0.001;t+=step){
  const x=Math.round(t*pps)+0.5;
  const major=Math.abs(t-Math.round(t))<0.01;
  ctx.beginPath();ctx.moveTo(x,major?8:16);ctx.lineTo(x,h);ctx.stroke();
  if(major)ctx.fillText(`${Math.round(t)}s`,x+3,13);
 }
}

function drawWave(width){
 const c=$('sdWaveCanvas');if(!c)return;
 const pps=pxPerSec(),h=72;
 c.width=width;c.height=h;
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
 for(let x=0;x<audioW;x++){
  const idx=Math.min(n-1,Math.floor((x/audioW)*n));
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
 let leftSec=0;
 const activeIdx=st.playing?activeFrameAt(st.currentTime):-1;
 st.frames.forEach((f,i)=>{
  const dur=frameDurationMs(f)/1000;
  const w=Math.max(22,Math.round(dur*pps)-2);
  const block=mk('div',undefined,'sd-frame-block');
  if(i===st.selectedIdx)block.classList.add('is-selected');
  if(i===activeIdx)block.classList.add('is-playing');
  block.style.left=`${Math.round(leftSec*pps)}px`;
  block.style.width=`${w}px`;
  block.title=`#${i+1} [${f.joints.join(',')}] sp=${f.speed} dl=${f.delay} (${dur.toFixed(2)}s)`;
  const head=mk('span',`#${i+1}`,'sd-fb-idx');
  const body=mk('span',f.joints.join('/'),'sd-fb-joints');
  block.append(head,body);
  block.onclick=ev=>{ev.stopPropagation();selectFrame(i,true);};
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
  st.lastActiveIdx=act;
  const blocks=$('sdFrameTrack')?.children||[];
  for(let i=0;i<blocks.length;i++)blocks[i].classList.toggle('is-playing',i===act);
 }
}

function renderTimeline(){
 if(!$('sdTimelineContent'))return;
 const pps=pxPerSec();
 const width=Math.max(640,Math.ceil(totalTimelineSec()*pps)+40);
 $('sdTimelineContent').style.width=`${width}px`;
 if($('sdZoomLabel'))$('sdZoomLabel').textContent=`${pps} px/s`;
 drawRuler(width);
 drawWave(width);
 renderFrameTrack(width);
 updatePlayheadUI();
 updateFrameInfo();
}

function seekTo(sec){
 st.currentTime=Math.max(0,Math.min(totalTimelineSec(),sec));
 const audio=$('sdWebAudio');
 if(audio&&st.audioUrl&&isFinite(audio.duration)){
  audio.currentTime=Math.min(audio.duration,st.currentTime);
 }
 st.playStartOffset=st.currentTime;
 st.playStartPerf=performance.now();
 updatePlayheadUI();
}

function stopPlayback(resetZero){
 st.playing=false;
 if(st.rafId){cancelAnimationFrame(st.rafId);st.rafId=0;}
 const audio=$('sdWebAudio');
 if(audio&&!audio.paused)audio.pause();
 if(resetZero)seekTo(0);
 else updatePlayheadUI();
}

function tickPlayback(){
 if(!st.playing)return;
 const audio=$('sdWebAudio');
 if(audio&&st.audioUrl&&!audio.paused){
  st.currentTime=audio.currentTime;
 }else{
  st.currentTime=st.playStartOffset+(performance.now()-st.playStartPerf)/1000;
 }
 if(st.currentTime>=totalTimelineSec()){stopPlayback(true);return;}
 updatePlayheadUI();
 st.rafId=requestAnimationFrame(tickPlayback);
}

function startPlayback(){
 const audio=$('sdWebAudio');
 st.playing=true;
 st.playStartOffset=st.currentTime;
 st.playStartPerf=performance.now();
 if(audio&&st.audioUrl){
  audio.currentTime=Math.min(audio.duration||st.currentTime,st.currentTime);
  audio.play().catch(()=>{});
 }
 if(st.rafId)cancelAnimationFrame(st.rafId);
 st.rafId=requestAnimationFrame(tickPlayback);
}

function makeFrameFromUI(){
 const speed=Math.max(1,Math.min(199,Number($('sdSpeed').value)||8));
 const delay=Math.max(0,Math.min(255,Number($('sdDelay').value)||0));
 const loop=Math.max(0,Math.min(255,Number($('sdLoop').value)||0));
 return {loop,joints:currentJoints(),speed,delay,duration_ms:speed*50+delay*100};
}

async function ensureCompiledAction(){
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
  const o=mk('option',`${it.title||it.content_id} [${it.doll_id||'通用'} · ${it.content_type||'内容'}${dur}]`);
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
 const d=$('sdDoll')?.value||'MINI-WOODY';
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
 if(!st.audioUrl){setStatus('请先加载已发布内容或上传音频');return;}
 if(playOnDevice&&(!st.ws||st.ws.readyState!==1)){setStatus('请先绑定并连接在线设备');return;}
 setStatus('正在按新策略生成动作…');
 try{
  const res=await req('api/debug/regenerate-motion',{
   audio_url:st.audioUrl,
   doll_id:$('sdDoll').value,
   motion_style:buildMotionStylePayload()
  });
  st.frames=res.frames||[];
  st.actionUrl=res.action_url||'';
  st.deviceActionUrl=res.device_action_url||'';
  st.actionDirty=false;
  st.selectedIdx=st.frames.length?0:-1;
  if($('sdActionName'))$('sdActionName').textContent=`已重生成 (${st.frames.length} 帧)`;
  renderTimeline();
  if(st.selectedIdx>=0)selectFrame(0,false);
  if(playOnDevice){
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
  await ensureCompiledAction();
  const title=($('sdGenTitle')?.value||'').trim()||`调试作品_${$('sdDoll').value}`;
  const res=await req('api/debug/publish',{
   audio_url:st.audioUrl,
   action_url:st.actionUrl,
   doll_id:$('sdDoll').value,
   title,
   content_id:st.activeContentId
  });
  st.activeContentId=res.content_id||'';
  setStatus(`已直接发布到 App：「${res.title}」(${res.content_id})`);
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
 }catch(e){
  setStatus('加载已发布内容失败：'+e.message);
 }
}

async function loadPublishedTracks(item){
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
  renderTimeline();
  if(st.selectedIdx>=0)selectFrame(0,false);
  setStatus(`已加载「${d.title}」：${st.frames.length} 帧，音频 ${st.audioDuration.toFixed(1)}s`);
 }catch(e){
  setStatus('加载轨道失败：'+e.message);
 }
}

async function refreshDevices(){
 const sel=$('sdDevice');
 try{
  const data=await req('api/debug/devices');
  if($('sdLogin'))$('sdLogin').hidden=true;
  if($('sdWorkspace'))$('sdWorkspace').hidden=false;
  sel.replaceChildren();
  for(const d of data.devices||[]){
   const o=mk('option',`${d.sn} (${d.doll_id||'未识别'})`);o.value=d.sn;o.dataset.doll=d.doll_id||'';sel.append(o);
  }
  if(!sel.options.length){
   const o=mk('option','暂无在线调试设备（请在 App 开启实机舵机调试）');o.value='';sel.append(o);
   setStatus('暂无在线设备（仍可离线编辑/试听轨道）');
  }else{
   connectDevice();
  }
  loadPublished();
 }catch(e){
  if(e.status===401&&$('sdLogin')){$('sdLogin').hidden=false;if($('sdWorkspace'))$('sdWorkspace').hidden=true;}
  setStatus('获取设备失败：'+e.message);
 }
}

function connectDevice(){
 if(st.ws){try{st.ws.close();}catch(_){}st.ws=null;}
 const sn=$('sdDevice').value;if(!sn)return;
 const opt=$('sdDevice').selectedOptions?.[0];
 if(opt?.dataset.doll&&DOLL_SERVOS[opt.dataset.doll]){$('sdDoll').value=opt.dataset.doll;renderSliders();}
 setStatus(`正在连接 ${sn}…`);
 st.ws=new WebSocket(wsBase()+'?sn='+encodeURIComponent(sn));
 st.ws.onmessage=ev=>{
  try{
   const m=JSON.parse(ev.data);
   if(m.event==='state')setStatus(m.online?`已绑定 ${sn} (${m.doll_id||'在线'}) · 可拖动滑块或实机联动播放`:`设备 ${sn} 未连接`);
   else if(m.event==='device_online')setStatus(`设备 ${m.sn} 已上线`);
   else if(m.event==='device_offline')setStatus(`设备 ${m.sn} 已离线`);
   else if(m.event==='error')setStatus(m.error);
   else if(m.event==='ack')setStatus(`设备已执行 ${m.cmd} (${m.ok?'成功':'失败'})`);
  }catch(_){}
 };
 st.ws.onclose=()=>setStatus('WS 连接已关闭');
}

function bindTimelineSeek(el){
 if(!el)return;
 el.addEventListener('click',ev=>{
  const rect=el.getBoundingClientRect();
  const x=ev.clientX-rect.left;
  seekTo(x/pxPerSec());
 });
}

function initServoDebug(){
 if(!$('sdDoll')||!$('sdSliders'))return;
 const dollSel=$('sdDoll');dollSel.replaceChildren();
 for(const [id,cfg] of Object.entries(DOLL_SERVOS)){const o=mk('option',`${cfg.name} (${id})`);o.value=id;dollSel.append(o);}
 dollSel.onchange=()=>{renderSliders();renderGenControls();};
 renderSliders();
 renderGenControls();

 $('sdRefresh').onclick=refreshDevices;
 $('sdDevice').onchange=connectDevice;
 if($('sdBind'))$('sdBind').onclick=connectDevice;
 if($('sdPubRefresh'))$('sdPubRefresh').onclick=loadPublished;
 if($('sdPubFilter'))$('sdPubFilter').onchange=renderPublishedList;
 if($('sdPubSelect'))$('sdPubSelect').onchange=loadSelectedPublished;
 if($('sdPubLoad'))$('sdPubLoad').onclick=loadSelectedPublished;
 if($('sdGenType'))$('sdGenType').onchange=renderGenControls;
 if($('sdGenAlgo'))$('sdGenAlgo').onchange=updateGenVisibility;
 if($('sdGenArrMode'))$('sdGenArrMode').onchange=updateGenVisibility;
 if($('sdRegenBtn'))$('sdRegenBtn').onclick=()=>regenerateMotion(false);
 if($('sdRegenPlayBtn'))$('sdRegenPlayBtn').onclick=()=>regenerateMotion(true);
 if($('sdPublishBtn'))$('sdPublishBtn').onclick=publishDebugContent;

 if($('sdPickAction'))$('sdPickAction').onclick=()=>$('sdActionFile').click();
 if($('sdActionFile'))$('sdActionFile').onchange=async ev=>{
  const f=ev.target.files?.[0];if(!f)return;
  setStatus(`正在解析动作 ${f.name}…`);
  try{
   const res=await uploadBin('api/debug/upload-action',f);
   st.frames=res.frames||[];st.actionUrl=res.action_url||'';st.deviceActionUrl=res.device_action_url||'';
   st.actionDirty=false;st.selectedIdx=st.frames.length?0:-1;
   if($('sdActionName'))$('sdActionName').textContent=`${f.name} (${st.frames.length} 帧)`;
   renderTimeline();
   if(st.selectedIdx>=0)selectFrame(0,false);
   setStatus(`已加载动作 ${f.name}：${st.frames.length} 帧`);
  }catch(err){setStatus('动作上传失败：'+err.message);}
  ev.target.value='';
 };

 if($('sdPickAudio'))$('sdPickAudio').onclick=()=>$('sdAudioFile').click();
 if($('sdAudioFile'))$('sdAudioFile').onchange=async ev=>{
  const f=ev.target.files?.[0];if(!f)return;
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

 if($('sdInsertBefore'))$('sdInsertBefore').onclick=()=>{
  const pos=st.selectedIdx>=0?st.selectedIdx:0;
  st.frames.splice(pos,0,makeFrameFromUI());st.actionDirty=true;
  renderTimeline();selectFrame(pos,false);
 };
 if($('sdInsertAfter'))$('sdInsertAfter').onclick=()=>{
  const pos=st.selectedIdx>=0?st.selectedIdx+1:st.frames.length;
  st.frames.splice(pos,0,makeFrameFromUI());st.actionDirty=true;
  renderTimeline();selectFrame(pos,false);
 };
 if($('sdDupFrame'))$('sdDupFrame').onclick=()=>{
  if(st.selectedIdx<0||st.selectedIdx>=st.frames.length)return;
  const copy=JSON.parse(JSON.stringify(st.frames[st.selectedIdx]));
  const pos=st.selectedIdx+1;
  st.frames.splice(pos,0,copy);st.actionDirty=true;
  renderTimeline();selectFrame(pos,false);
 };
 if($('sdUpdateFrame'))$('sdUpdateFrame').onclick=()=>{
  if(st.selectedIdx<0||st.selectedIdx>=st.frames.length)return;
  st.frames[st.selectedIdx]=makeFrameFromUI();st.actionDirty=true;
  renderTimeline();selectFrame(st.selectedIdx,false);
 };
 if($('sdDelFrame'))$('sdDelFrame').onclick=()=>{
  if(st.selectedIdx<0||st.selectedIdx>=st.frames.length)return;
  st.frames.splice(st.selectedIdx,1);st.actionDirty=true;
  const next=Math.min(st.selectedIdx,st.frames.length-1);
  renderTimeline();selectFrame(next,false);
 };
 if($('sdClearTrack'))$('sdClearTrack').onclick=()=>{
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

 if($('sdDeviceStop'))$('sdDeviceStop').onclick=()=>{if(!sendCmd({cmd:'stop'}))setStatus('请先连接在线设备');};
 if($('sdStop'))$('sdStop').onclick=()=>{if(!sendCmd({cmd:'stop'}))setStatus('请先连接在线设备');};

 $('sdStand').onclick=()=>{
  const cfg=DOLL_SERVOS[$('sdDoll').value]||DOLL_SERVOS['MINI-WOODY'];
  const stand=cfg.joints.map(j=>j[3]);
  setSliderValues(stand);
  if(!sendCmd({cmd:'servo_pose',joints:stand,speed:Number($('sdSpeed').value)||8}))setStatus('请先连接在线设备');
 };
 $('sdSend').onclick=()=>{
  if(!sendCmd({cmd:'servo_pose',joints:currentJoints(),speed:Number($('sdSpeed').value)||6}))setStatus('请先连接在线设备');
 };

 if($('sdLoginForm'))$('sdLoginForm').onsubmit=async e=>{
  e.preventDefault();
  try{await req('api/login',{code:$('sdCode').value});$('sdCode').value='';await refreshDevices();}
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
