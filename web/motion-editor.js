/* Pure, deterministic 50 ms motion authoring model. Also exercised in Node. */
(function(root){
 'use strict';
 const TICK=50,copy=value=>value?.schema_version===1&&Array.isArray(value.source)?{...value,anchors:value.anchors.map(a=>({...a,joints:a.joints.slice()})),beats:value.beats.slice()}:JSON.parse(JSON.stringify(value));
 const smooth=u=>u*u*u*(10+u*(-15+6*u));
 const mix=(a,b,u)=>a.map((v,j)=>v+(b[j]-v)*u);
 function check(ok,message){if(!ok)throw Error(message);}
 function integer(n){return Number.isInteger(n)&&Number.isFinite(n);}
 function sample(samples,t){const at=Math.max(0,Math.min(samples.length-1,t)),i=Math.floor(at);return mix(samples[i],samples[Math.min(i+1,samples.length-1)],at-i);}
 function create(frames,durationMs,profile){
  const original=frames.reduce((n,f)=>n+f.speed+2*f.delay,0);
  const ticks=durationMs>0?Math.ceil(durationMs/TICK):original;
  check(integer(ticks)&&ticks>=1&&ticks<=36000,'动作时长须为 0.05 秒～30 分钟');
  const samples=[profile.stand.slice()];let prev=profile.stand.slice();
  for(const f of frames){
   check(integer(f.speed)&&f.speed>=1&&f.speed<=199&&integer(f.delay)&&f.delay>=0&&f.delay<=255,'原动作含无效运动时长');
   check(f.loop===0||f.loop===undefined,'循环动作请先展开后再编辑');
   for(let t=1;t<=f.speed&&samples.length<=ticks;t++)samples.push(mix(prev,f.joints,t/f.speed));
   for(let t=0;t<2*f.delay&&samples.length<=ticks;t++)samples.push(f.joints.slice());
   prev=f.joints.slice();if(samples.length>ticks)break;
  }
  while(samples.length<=ticks)samples.push(prev.slice());
  return {schema_version:1,doll_id:profile.doll_id,tick_ms:TICK,duration_ticks:ticks,audio_duration_ms:durationMs||ticks*TICK,
   profile:copy(profile),source:samples,anchors:[],beats:[]};
 }
 function validate(p){
  check(p&&p.schema_version===1&&p.tick_ms===TICK,'项目格式或时间精度不支持');
  check(integer(p.duration_ticks)&&p.duration_ticks>=1&&p.duration_ticks<=36000,'项目时长无效');
  check(p.source?.length===p.duration_ticks+1,'项目原始轨迹长度不一致');
  check(p.profile?.doll_id===p.doll_id&&p.profile.limits?.length===4&&p.profile.stand?.length===4&&p.profile.velocities?.length===4,'玩偶校准参数无效');
  check(Array.isArray(p.anchors)&&p.anchors.length<=256,'关键点最多 256 个');
  const ids=new Set();let end=0,source=-1;
  for(const pose of p.source)check(Array.isArray(pose)&&pose.length===4&&pose.every(Number.isFinite),'原始轨迹含无效关节数据');
  for(const a of p.anchors){
   check(typeof a.id==='string'&&!ids.has(a.id),'关键点标识重复');ids.add(a.id);
   check(integer(a.arrival)&&integer(a.entry)&&a.entry>=1&&integer(a.hold)&&a.hold>=0,'关键点时长须按 50ms 对齐');
   check(a.arrival-a.entry>=end,'关键动作重叠：请缩短准备/停留时间，或移动当前关键点');
   check(a.arrival+a.hold<=p.duration_ticks,'关键动作超出音频结尾');
   check(integer(a.source_tick)&&a.source_tick>=source&&a.source_tick<=p.duration_ticks,'关键点顺序不可交叉');
   check(a.locked===true,'关键点必须保持自动锁定');
   check(['beat','boundary','manual'].includes(a.kind),'关键点类型无效');
   check(Array.isArray(a.joints)&&a.joints.length===4&&a.joints.every((v,j)=>integer(v)&&v>=p.profile.limits[j][0]&&v<=p.profile.limits[j][1]),'关键姿态超出玩偶关节范围');
   source=a.source_tick;end=a.arrival+a.hold;
  }
 }
 function sourceTime(p,t){
  const points=[{arrival:0,source_tick:0},...p.anchors,{arrival:p.duration_ticks,source_tick:p.duration_ticks}];
  for(let i=1;i<points.length;i++)if(t<=points[i].arrival){const a=points[i-1],b=points[i];return a.source_tick+(b.source_tick-a.source_tick)*(t-a.arrival)/Math.max(1,b.arrival-a.arrival);}
  return p.duration_ticks;
 }
 function anchor(p,t,kind='manual',joints){
  t=Math.round(t);check(t>=1&&t<=p.duration_ticks,'请在音频范围内选择到位时间');
  const previous=p.anchors.filter(a=>a.arrival<t).at(-1),next=p.anchors.find(a=>a.arrival>=t);
  check(!next||next.arrival!==t,'此处已有关键点');
  const available=t-(previous?previous.arrival+previous.hold:0);
  const entry=Math.min(12,Math.max(1,Math.floor(available/2)));
  const at=Math.round(sourceTime(p,t));
  return {id:'key_'+Math.random().toString(36).slice(2,14),arrival:t,entry,hold:0,source_tick:at,
   joints:(joints||sample(p.source,at)).map((v,j)=>Math.round(Math.max(p.profile.limits[j][0],Math.min(p.profile.limits[j][1],v)))),kind,locked:true};
 }
 function compile(p){
  validate(p);
  const n=p.duration_ticks,poses=new Array(n+1),fixed=new Set([0,n]);
  const clamp=pose=>pose.map((v,j)=>Math.max(p.profile.limits[j][0],Math.min(p.profile.limits[j][1],v)));
  const spans=[];
  let prev={arrival:0,hold:0,source_tick:0,joints:p.profile.stand};
  poses[0]=prev.joints.slice();
  for(const a of [...p.anchors,{arrival:n,entry:0,hold:0,source_tick:n,joints:clamp(p.source[n]),terminal:true}]){
   const start=prev.arrival+prev.hold,end=a.arrival-a.entry;
   if(a.terminal&&start===n)break;
   const source0=prev.source_tick,source1=Math.max(source0,a.source_tick-a.entry);
   const base0=sample(p.source,source0),base1=sample(p.source,source1);
   const target=a.entry?clamp(base1):a.joints;
   for(let t=start;t<=end;t++){
    const u=(t-start)/Math.max(1,end-start),baseline=sample(p.source,source0+(source1-source0)*u);
    const linear=mix(base0,base1,u),path=mix(prev.joints,target,smooth(u));
    const envelope=Math.sin(Math.PI*u)**2;
    poses[t]=clamp(path.map((v,j)=>v+(baseline[j]-linear[j])*envelope));
   }
   if(end===start)poses[start]=prev.joints.slice();
   spans.push([start,end]);fixed.add(start);fixed.add(end);
   for(let t=end+1;t<=a.arrival;t++)poses[t]=mix(poses[end],a.joints,smooth((t-end)/a.entry));
   spans.push([end,a.arrival]);fixed.add(a.arrival);
   for(let t=a.arrival;t<=a.arrival+a.hold;t++)poses[t]=a.joints.slice();
   fixed.add(a.arrival+a.hold);
   prev=a;
  }
  // Smooth only inside independently bounded intervals. Locked poses are immutable.
  for(const [lo,hi] of spans){
   for(let pass=0;pass<8;pass++){
    const next=[];
    for(let t=lo+1;t<hi;t++)if(!fixed.has(t))next.push([t,poses[t].map((v,j)=>(poses[t-1][j]+4*v+poses[t+1][j])/6)]);
    for(const [t,pose] of next)poses[t]=pose;
   }
  }
  // Imported commands can reverse abruptly. Repair only the neighbourhood of
  // failing samples, without moving interval boundaries, arrivals or holds.
  const movable=new Uint8Array(n+1),repaired=new Set();
  for(const [lo,hi] of spans)for(let t=lo+1;t<hi;t++)if(!fixed.has(t))movable[t]=1;
  function violations(){
   const bad=[];
   for(let t=1;t<=n;t++)for(let j=0;j<4;j++){
    if(Math.abs(poses[t][j]-poses[t-1][j])*20>p.profile.velocities[j]+.01||
       (t>1&&Math.abs(poses[t][j]-2*poses[t-1][j]+poses[t-2][j])*400>1500+.01)){
     bad.push(t);break;
    }
   }
   return bad;
  }
  for(let pass=0;pass<256;pass++){
   const bad=violations();if(!bad.length)break;
   const active=new Set();
   for(const at of bad)for(let t=Math.max(1,at-8);t<=Math.min(n-1,at+8);t++)if(movable[t])active.add(t);
   if(!active.size)break;
   const next=[];
   for(const t of active)next.push([t,poses[t].map((v,j)=>(poses[t-1][j]+4*v+poses[t+1][j])/6)]);
   for(const [t,pose] of next){poses[t]=pose;repaired.add(t);}
  }
  for(const a of p.anchors)check(a.joints.every((v,j)=>Math.abs(poses[a.arrival][j]-v)<1e-8),'关键点到位姿态被改变');
  let maxVelocity=0,maxAcceleration=0;
  for(let t=1;t<=n;t++)for(let j=0;j<4;j++){
   const velocity=Math.abs(poses[t][j]-poses[t-1][j])*20;maxVelocity=Math.max(maxVelocity,velocity);
   check(velocity<=p.profile.velocities[j]+.01,`第 ${(t*.05).toFixed(2)} 秒关节 ${j+1} 速度超限，请延长准备时间或减小幅度`);
   if(t>1){const acceleration=Math.abs(poses[t][j]-2*poses[t-1][j]+poses[t-2][j])*400;maxAcceleration=Math.max(maxAcceleration,acceleration);check(acceleration<=1500+.01,`第 ${(t*.05).toFixed(2)} 秒关节 ${j+1} 过渡过急，请延长动作时间`);}
  }
  const rounded=poses.map(pose=>pose.map(Math.round)),frames=[];
  // Exact critical boundaries plus bounded-error linear device commands.
  const stops=[...fixed].sort((a,b)=>a-b);let at=0;
  while(at<n){
   let end=Math.min(n,at+199,stops.find(t=>t>at)??n),best=at+1;
   for(let candidate=at+1;candidate<=end;candidate++){
    let good=true;
    for(let t=at+1;t<candidate&&good;t++)for(let j=0;j<4;j++)if(Math.abs(rounded[t][j]-(rounded[at][j]+(rounded[candidate][j]-rounded[at][j])*(t-at)/(candidate-at)))>.65){good=false;break;}
    if(!good)break;best=candidate;
   }
   const duration=best-at,joints=rounded[best];
   for(let j=0;j<4;j++)check(Math.abs(joints[j]-rounded[at][j])*20/duration<=p.profile.velocities[j]+.01,'编码后关节速度超限，请延长动作时间');
   frames.push({joints,speed:duration,delay:0,loop:0,duration_ms:duration*TICK,end_tick:best});at=best;
  }
  check(frames.length<=4096,'编译超过 4096 帧，请减少关键点或缩短内容');
  return {frames,poses:rounded,maxVelocity,maxAcceleration,smoothed_samples:repaired.size,duration_ms:n*TICK};
 }
 // Suggestions are provisional until the complete trajectory passes checks.
 // Only the newly suggested preparation may grow; existing locks never change.
 function suggestAnchor(project,t,kind,compiled){
  const p=copy(project),key=anchor(p,t,kind,compiled?.poses[t]);
  const previous=p.anchors.filter(a=>a.arrival<t).at(-1);
  const available=t-(previous?previous.arrival+previous.hold:0);
  const entries=[...new Set([key.entry,16,24,32,48,available].map(n=>Math.min(available,Math.max(key.entry,n))))];
  p.anchors.push(key);p.anchors.sort((a,b)=>a.arrival-b.arrival);
  let error;
  for(const entry of entries){
   key.entry=entry;
   try{return {project:p,compiled:compile(p),extended:entry>entries[0]};}catch(e){error=e;}
  }
  return {error};
 }
 function fitSpeedDelay(targetTicks,origSpeed,origDelay){
  if(origDelay===0&&targetTicks>=1&&targetTicks<=199)return [targetTicks,0];
  let bestSp=Math.max(1,Math.min(199,origSpeed||8)),bestDl=0,bestErr=Infinity;
  for(let sp=1;sp<=199;sp++){
   const rem=targetTicks-sp;
   if(rem<0||rem%2!==0)continue;
   const dl=rem/2;
   if(dl>255)continue;
   const err=Math.abs(sp-origSpeed);
   if(err<bestErr){bestErr=err;bestSp=sp;bestDl=dl;}
  }
  if(bestErr===Infinity){
   bestSp=Math.max(1,Math.min(199,targetTicks));
   bestDl=Math.max(0,Math.min(255,Math.floor((targetTicks-bestSp)/2)));
  }
  return [bestSp,bestDl];
 }
 function nearestFrameIndex(baseFrames,tick,usedSet){
  if(!Array.isArray(baseFrames)||!baseFrames.length)return -1;
  let best=-1,bestDist=Infinity;
  for(let i=0;i<baseFrames.length;i++){
   if(usedSet&&usedSet.has(i))continue;
   const d=Math.abs((baseFrames[i].end_tick||0)-tick);
   if(d<bestDist){bestDist=d;best=i;}
  }
  return best;
 }
 function buildLinearPoses(frames,durationTicks,stand){
  const poses=[stand.slice()];let prev=stand.slice();
  for(const f of frames){
   for(let t=1;t<=f.speed&&poses.length<=durationTicks;t++)poses.push(mix(prev,f.joints,t/f.speed).map(Math.round));
   for(let t=0;t<2*f.delay&&poses.length<=durationTicks;t++)poses.push(f.joints.slice());
   prev=f.joints.slice();
   if(poses.length>durationTicks)break;
  }
  while(poses.length<=durationTicks)poses.push(prev.slice());
  return poses;
 }
 function timeWarpFrames(baseFrames,anchors,durationTicks,profile){
  check(Array.isArray(baseFrames)&&baseFrames.length>=1,'缺少原始动作帧');
  const normBase=[];let acc=0;
  for(const f of baseFrames){
   const sp=Math.max(1,Math.min(199,Math.round(Number(f.speed)||8)));
   const dl=Math.max(0,Math.min(255,Math.round(Number(f.delay)||0)));
   acc+=sp+2*dl;
   normBase.push({...f,joints:f.joints.slice(),speed:sp,delay:dl,loop:f.loop||0,s4:f.s4||0,end_tick:acc,duration_ms:sp*TICK+dl*100});
  }
  const origTotal=acc,totalTicks=Math.max(origTotal,durationTicks||origTotal);
  const used=new Set(),pinned=[];
  for(const a of (anchors||[])){
   let fi=Number.isInteger(a.frame_idx)&&a.frame_idx>=0&&a.frame_idx<normBase.length?a.frame_idx:nearestFrameIndex(normBase,a.source_tick??a.arrival,used);
   if(fi<0||used.has(fi))continue;
   used.add(fi);
   pinned.push({frame_idx:fi,arrival:Math.round(a.arrival),anchor:a});
  }
  pinned.sort((x,y)=>x.frame_idx-y.frame_idx);
  const pins=[{frame_idx:-1,arrival:0,anchor:null},...pinned];
  if(!pinned.length||pinned.at(-1).frame_idx<normBase.length-1){
   pins.push({frame_idx:normBase.length-1,arrival:origTotal,anchor:null});
  }
  for(let k=1;k<pins.length;k++){
   check(pins[k].arrival>pins[k-1].arrival,'关键点顺序重叠，请缩短拖动幅度');
  }
  const out=[];let clock=0;
  for(let p=1;p<pins.length;p++){
   const lo=pins[p-1].frame_idx+1,hi=pins[p].frame_idx;
   const slice=normBase.slice(lo,hi+1);
   const m=slice.length;
   const origTicks=slice.map(f=>f.speed+2*f.delay);
   const sumOrig=origTicks.reduce((s,v)=>s+v,0);
   const sumTarget=pins[p].arrival-pins[p-1].arrival;
   check(sumTarget>=m,`区间内包含 ${m} 个动作帧，至少需要 ${(m*0.05).toFixed(2)} 秒，请减小压缩幅度`);
   check(sumTarget<=m*709,'区间拉伸超过单帧最大时长，请减小拖动幅度');
   let alloc;
   if(sumTarget===sumOrig){
    alloc=origTicks.slice();
   }else{
    const ideal=origTicks.map(v=>v*(sumTarget/sumOrig));
    alloc=ideal.map(v=>Math.max(1,Math.min(709,Math.floor(v))));
    let rem=sumTarget-alloc.reduce((s,v)=>s+v,0);
    if(rem>0){
     const order=ideal.map((v,i)=>({i,frac:v-alloc[i]})).sort((a,b)=>b.frac-a.frac);
     for(let k=0;k<order.length&&rem>0;k++){if(alloc[order[k].i]<709){alloc[order[k].i]++;rem--;}}
    }else if(rem<0){
     const order=ideal.map((v,i)=>({i,frac:v-alloc[i]})).sort((a,b)=>a.frac-b.frac);
     while(rem<0){
      let changed=false;
      for(let k=0;k<order.length&&rem<0;k++){if(alloc[order[k].i]>1){alloc[order[k].i]--;rem++;changed=true;}}
      if(!changed)break;
     }
    }
   }
   for(let k=0;k<m;k++){
    const src=slice[k];
    const [sp,dl]=alloc[k]===origTicks[k]?[src.speed,src.delay]:fitSpeedDelay(alloc[k],src.speed,src.delay);
    const isPinnedFrame=(k===m-1&&pins[p].anchor);
    const joints=isPinnedFrame&&Array.isArray(pins[p].anchor.joints)?pins[p].anchor.joints.slice():src.joints.slice();
    clock+=sp+2*dl;
    out.push({...src,joints,speed:sp,delay:dl,duration_ms:sp*TICK+dl*100,end_tick:clock});
   }
  }
  const stand=(profile&&profile.stand)||normBase[0].joints;
  const poses=buildLinearPoses(out,totalTicks,stand);
  return {frames:out,poses,maxVelocity:0,maxAcceleration:0,smoothed_samples:0,duration_ms:clock*TICK,warped:true};
 }
 const api={TICK,copy,create,validate,compile,anchor,sample,sourceTime,suggestAnchor,nearestFrameIndex,timeWarpFrames};
 if(typeof module==='object'&&module.exports)module.exports=api;else root.MotionEditor=api;
})(typeof window==='object'?window:globalThis);
