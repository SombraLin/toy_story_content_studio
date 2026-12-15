/* Pure, deterministic dynamic_tempo_plan/1 segment editing helpers. Also exercised in Node. */
(function(root){
 'use strict';
 const MIN_SEG_MS=500;
 const clone=v=>JSON.parse(JSON.stringify(v));

 function nextId(segs){
  const used=new Set(segs.map(s=>s.id));
  for(let i=1;i<10000;i++){const id='s'+i;if(!used.has(id))return id;}
  return 's_'+Date.now();
 }

 function snapMs(plan,ms){
  let t=Math.round(ms/50)*50;
  const beats=plan?.beats_ms||[];
  if(beats.length){
   let best=t,bestD=251;
   for(const b of beats){const d=Math.abs(b-t);if(d<bestD){bestD=d;best=Math.round(b/50)*50;}}
   if(bestD<=250)t=best;
  }
  return Math.max(0,Math.min(plan.duration_ms,t));
 }

 function setRate(plan,segId,rate){
  const p=clone(plan),s=p.segments.find(x=>x.id===segId);
  if(!s)throw Error('未找到目标段落');
  s.rate=Number(rate);
  if(s.rate===0)s.motif='auto';
  return p;
 }

 function setMotif(plan,segId,motifId){
  const p=clone(plan),s=p.segments.find(x=>x.id===segId);
  if(!s)throw Error('未找到目标段落');
  s.motif=motifId;
  return p;
 }

 function setAmp(plan,segId,amp){
  const p=clone(plan),s=p.segments.find(x=>x.id===segId);
  if(!s)throw Error('未找到目标段落');
  s.amp=Number(amp);
  return p;
 }

 function moveBoundary(plan,leftSegId,newBoundaryMs){
  const p=clone(plan),idx=p.segments.findIndex(x=>x.id===leftSegId);
  if(idx<0||idx>=p.segments.length-1)throw Error('无法拖动末尾段落的右边界');
  const left=p.segments[idx],right=p.segments[idx+1];
  const minMs=left.start_ms+MIN_SEG_MS;
  const maxMs=right.end_ms-MIN_SEG_MS;
  if(minMs>maxMs)return p;
  const snapped=Math.max(minMs,Math.min(maxMs,snapMs(p,newBoundaryMs)));
  left.end_ms=snapped;
  right.start_ms=snapped;
  return p;
 }

 function splitAt(plan,timeMs){
  const p=clone(plan);
  const t=snapMs(p,timeMs);
  const idx=p.segments.findIndex(s=>s.start_ms<t&&t<s.end_ms);
  if(idx<0)throw Error('请将播放头移到段落内部后再拆分');
  const s=p.segments[idx];
  if(t-s.start_ms<MIN_SEG_MS||s.end_ms-t<MIN_SEG_MS)throw Error('拆分后的段落至少需保留 0.5 秒');
  const right={...clone(s),id:nextId(p.segments),start_ms:t,end_ms:s.end_ms};
  s.end_ms=t;
  p.segments.splice(idx+1,0,right);
  return {plan:p,newId:right.id};
 }

 function mergeNext(plan,segId){
  const p=clone(plan),idx=p.segments.findIndex(x=>x.id===segId);
  if(idx<0||idx>=p.segments.length-1)throw Error('没有可合并的下一段落');
  p.segments[idx].end_ms=p.segments[idx+1].end_ms;
  p.segments.splice(idx+1,1);
  return p;
 }

 const api={MIN_SEG_MS,snapMs,setRate,setMotif,setAmp,moveBoundary,splitAt,mergeNext};
 if(typeof module==='object'&&module.exports)module.exports=api;
 else root.GroupEditor=api;
})(typeof globalThis!=='undefined'?globalThis:window);
