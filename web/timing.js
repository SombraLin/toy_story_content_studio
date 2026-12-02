'use strict';
function timingFields(data){return data.timing_mode==='sync_groups_v1'?{timing_mode:data.timing_mode}:{};}
function timingLine(data,line){return data.timing_mode==='sync_groups_v1'?{sync_group:line.sync_group,start_offset_ms:line.start_offset_ms}:{};}
let timingPlayback=null;
const timingVolumes=new Map();
function stopTimingPreview(){if(timingPlayback){for(const s of timingPlayback.sources){try{s.stop();}catch(e){}}timingPlayback.context.close();timingPlayback=null;}}
function timingEditor(root,data,changed,urls){
 const id=root.id+'Timing';$(id)?.remove();const panel=el('div',undefined,'timing-panel');panel.id=id;
 const label=el('label','双机同步编排');const toggle=el('input');toggle.type='checkbox';toggle.checked=data.timing_mode==='sync_groups_v1';
 const pair=data.performance_mode!=='solo'&&new Set(data.lines.map(l=>l.speaker_id)).size===2;
 toggle.disabled=!pair&&!toggle.checked;label.prepend(toggle);panel.append(label,el('p','同组支持同时开口或抢话；组结束后继续下一组。需要两台设备均支持同步播放。','micro'));
 for(const speaker of new Set(data.lines.map(l=>l.speaker_id))){
  const volume=el('input');volume.type='range';volume.min='0';volume.max='1';volume.step='.05';volume.value=timingVolumes.get(speaker)??.7;
  volume.setAttribute('aria-label',`${role(speaker)?.short_name||speaker}试听音量`);
  const vl=el('label',`${role(speaker)?.short_name||speaker}音量`);vl.append(volume);panel.append(vl);
  volume.oninput=()=>{const value=Number(volume.value);timingVolumes.set(speaker,value);const gain=timingPlayback?.gains.get(speaker);if(gain)gain.gain.value=value;};
 }
 const preview=el('button','组合试听','button secondary');const stop=el('button','停止试听','button secondary');stop.onclick=stopTimingPreview;
 preview.onclick=async()=>{try{await previewTiming(data,urls());}catch(e){toast(e.message);}};panel.append(preview,stop);root.before(panel);
 toggle.onchange=()=>{stopTimingPreview();if(toggle.checked){data.timing_mode='sync_groups_v1';data.lines.forEach((l,i)=>{l.sync_group=i+1;l.start_offset_ms=0;});}else{delete data.timing_mode;data.lines.forEach(l=>{delete l.sync_group;delete l.start_offset_ms;});}changed();timingEditor(root,data,changed,urls);};
 root.querySelectorAll('.timing-row').forEach(n=>n.remove());
 if(!toggle.checked)return;
 [...root.children].filter(n=>n.classList.contains('line-card')).forEach((box,i)=>{
  const line=data.lines[i],row=el('div',undefined,'timing-row');const group=el('input');group.type='number';group.min=1;group.max=16;group.step=1;group.value=line.sync_group??(i?data.lines[i-1].sync_group+1:1);line.sync_group=Number(group.value);
  const offset=el('input');offset.type='number';offset.min=0;offset.max=30000;offset.step=10;offset.value=line.start_offset_ms??0;line.start_offset_ms=Number(offset.value);
  const gl=el('label','同步组');gl.append(group);const ol=el('label','组内开口时间（毫秒）');ol.append(offset);
  const same=el('button','与上一句同组','button secondary');same.disabled=i===0;same.onclick=()=>{line.sync_group=data.lines[i-1].sync_group;for(let j=i+1;j<data.lines.length;j++)data.lines[j].sync_group=line.sync_group+j-i;changed();timingEditor(root,data,changed,urls);};
  group.onchange=()=>{line.sync_group=Number(group.value);stopTimingPreview();changed();};offset.onchange=()=>{line.start_offset_ms=Number(offset.value);stopTimingPreview();changed();};row.append(gl,ol,same);box.append(row);
 });
}
async function previewTiming(data,urls){
 stopTimingPreview();if(urls.length!==data.lines.length||urls.some(u=>!u))throw Error('请先保存并生成每段音频，再组合试听');
 const context=new AudioContext();await context.resume();const run={context,sources:[],gains:new Map()};timingPlayback=run;
 try{
  const buffers=await Promise.all(urls.map(async url=>{const r=await fetch(url);if(!r.ok)throw Error('音频读取失败，请刷新后重试');return context.decodeAudioData(await r.arrayBuffer());}));
  if(timingPlayback!==run)return;
  const groups=new Map();let previous=0;
  data.lines.forEach((line,i)=>{const g=data.timing_mode==='sync_groups_v1'?line.sync_group:i+1;const o=data.timing_mode==='sync_groups_v1'?line.start_offset_ms:0;
   if(!Number.isInteger(g)||g<1||g>16||!Number.isInteger(o)||o<0||o>30000||g<previous||g>previous+1)throw Error('组号必须连续，偏移为 0～30000 毫秒');previous=g;
   if(!groups.has(g))groups.set(g,[]);const rows=groups.get(g);if(rows.some(r=>r.role===line.speaker_id)||rows.length>=2)throw Error('同组每角色最多一句');rows.push({i,offset:o/1000,role:line.speaker_id});});
  let start=context.currentTime+.1;
  for(const rows of groups.values()){
   if(!rows.some(r=>r.offset===0))throw Error('每组至少一句从零开始');let duration=0;
   for(const r of rows){const source=context.createBufferSource();source.buffer=buffers[r.i];
    if(!run.gains.has(r.role)){const gain=context.createGain();gain.gain.value=timingVolumes.get(r.role)??.7;gain.connect(context.destination);run.gains.set(r.role,gain);}
    source.connect(run.gains.get(r.role));source.start(start+r.offset);run.sources.push(source);duration=Math.max(duration,r.offset+source.buffer.duration);}
   start+=duration+.08;
  }
 }catch(e){if(timingPlayback===run)stopTimingPreview();throw e;}
}

globalThis.addEventListener?.('pagehide',stopTimingPreview);
document.addEventListener?.('click',event=>{if(event.target.closest?.('#customNav,#editorNav,#releasesNav,#userCreateNav'))stopTimingPreview();},true);
