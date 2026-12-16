'use strict';

function motionAlgorithms(roleId, mode, type) {
 return (S.catalog?.motion_algorithms||[]).filter(a=>a.roles.includes(roleId)&&mode==='solo'&&a.type===type);
}

function motionStyleForContext(style, roleId, mode='solo') {
 const s=style||{};
 const out={type:s.type==='music'?'music':'dialogue',intensity:['gentle','natural','intense'].includes(s.intensity)?s.intensity:'natural'};
 const a=motionAlgorithms(roleId,mode,out.type).find(a=>a.id===s.algorithm);
 if(a){Object.assign(out,{algorithm:a.id,algorithm_version:a.version,amplitude:s.amplitude??1,pace:s.pace||'normal',sync_offset_ms:s.sync_offset_ms??0,encoding:s.encoding||'keyframes'});if(a.arrangement_editor)out.arrangement=structuredClone(s.arrangement||{mode:'auto',density:'spacious'});}
 return out;
}

function renderMotionStyle(root, initial, roleId, mode, onChange, resolvedArrangement=null) {
 if(!root?.replaceChildren)return null;
 let value=motionStyleForContext(initial,roleId,mode);
 let saving=false;
 const legacy=[['gentle','轻微（节奏踩拍）'],['natural','自然（节奏踩拍）'],['intense','剧烈（节奏踩拍）']];
 root.classList.add('motion-style-editor');
 const notify=()=>{
  const pending=onChange?.(structuredClone(value));
  if(pending?.then){saving=true;root.querySelectorAll('button,input,select').forEach(n=>n.disabled=true);Promise.resolve(pending).catch(()=>{}).finally(()=>{saving=false;if(root.isConnected)root.querySelectorAll('button,input,select').forEach(n=>n.disabled=false);});}
 };
 const label=(text,node)=>{const n=el('label',text);n.append(node);return n;};
 const select=(entries,current,change)=>{const n=el('select');for(const [id,text] of entries){const option=el('option',text);option.value=id;n.append(option);}n.value=String(current);n.onchange=()=>change(n.value);return n;};
 function draw(){
  root.replaceChildren();
  const header=el('div',undefined,'motion-style-header');header.append(el('strong',root.id==='customMotionSettings'?'新建 / 导入的默认动作':root.id==='customBatchMotionSettings'?'批次目标动作':root.id==='ceMotionSettings'?'编辑后生成的动作':'本条作品动作设置'),el('span',role(roleId).short_name+' · V5 · '+(mode==='solo'?'单人':'双人'),'micro'));root.append(header);
  const controls=el('div',undefined,'motion-style-controls');
  const type=select([['dialogue','对白 / 故事'],['music','音乐 / 舞蹈']],value.type,v=>{value={type:v,intensity:value.intensity};draw();notify();});type.setAttribute('aria-label','内容类型');
  const available=motionAlgorithms(roleId,mode,value.type);
  const styleSel=select([...legacy,...available.map(a=>[a.id,a.name])],value.algorithm||value.intensity,v=>{
   const a=available.find(a=>a.id===v);
   value=a?motionStyleForContext({type:value.type,intensity:'intense',algorithm:a.id},roleId,mode):{type:value.type,intensity:v};draw();notify();
  });styleSel.setAttribute('aria-label','动作风格');
  controls.append(label('内容类型',type),label('动作风格',styleSel));root.append(controls);
  const chosen=available.find(a=>a.id===value.algorithm);
  if(chosen){
   const strength=select(legacy,value.intensity,v=>{value.intensity=v;notify();});strength.setAttribute('aria-label','动作强度');controls.append(label('动作强度',strength));
   const offset=el('input');offset.type='number';offset.min='-500';offset.max='500';offset.step='10';offset.value=String(value.sync_offset_ms);offset.setAttribute('aria-label','同步偏移（毫秒）');offset.onchange=()=>{const n=Number(offset.value);if(!Number.isInteger(n)||n< -500||n>500){offset.value=String(value.sync_offset_ms);return;}value.sync_offset_ms=n;notify();};controls.append(label('同步偏移（毫秒）',offset));
   root.append(el('p',chosen.description+' '+chosen.tags.join(' · ')+'；负偏移提前动作。','micro'));
   if(chosen.arrangement_editor){
    const plan=value.arrangement;
    const modeSel=select([['auto','自动分析／匹配已确认音轨'],['manual','手动标记']],plan.mode,v=>{
     value.arrangement=v==='auto'?{mode:'auto',density:plan.density}:{...(resolvedArrangement?structuredClone(resolvedArrangement):{accents_ms:[],quiet_ranges:[]}),mode:'manual',density:plan.density};draw();notify();
    });modeSel.setAttribute('aria-label','编排标记来源');controls.append(label('编排标记来源',modeSel));
    const density=select([['spacious','疏朗：短组伴舞＋较长留白'],['balanced','适中：短组伴舞＋短留白'],['continuous','中组伴舞（重复4～6次）＋无留白']],plan.density,v=>{value.arrangement.density=v;notify();});density.setAttribute('aria-label','伴舞密度');controls.append(label('伴舞密度',density));
    if(plan.mode==='manual'){
     const fields=el('div',undefined,'motion-arrangement-fields');
     const accents=el('input');accents.type='text';accents.value=(plan.accents_ms||[]).map(t=>t/1000).join(', ');accents.placeholder='16.1, 32.1, 48.9, 96.1, 107.6';accents.setAttribute('aria-label','重点重音（秒）');
     const quiet=el('input');quiet.type='text';quiet.value=(plan.quiet_ranges||[]).map(r=>`${r.start_ms/1000}-${r.end_ms/1000}@${Math.round(r.gain*100)}`).join(', ');quiet.placeholder='80-94@35';quiet.setAttribute('aria-label','减幅区间（秒）');
     const outro=el('input');outro.type='number';outro.min='0';outro.max='1800';outro.step='.05';outro.value=plan.outro_start_ms===undefined?'':String(plan.outro_start_ms/1000);outro.placeholder='留空：最后重音后收势';outro.setAttribute('aria-label','收势开始（秒）');
     const error=el('p','', 'error');
     const parseTime=s=>{s=s.trim();if(!/^\d+(?::[0-5]?\d)?(?:\.\d+)?$/.test(s))throw Error('时间请填写秒数或分:秒');const p=s.split(':').map(Number);return Math.round((p.length===2?p[0]*60+p[1]:p[0])*1000);};
     const pieces=s=>s.trim()?s.split(/[,，;；\n]+/).map(x=>x.trim()).filter(Boolean):[];
     const update=()=>{
      try{
       const times=pieces(accents.value).map(parseTime);
       if(times.some((t,i)=>t<750||t>=1800000||(i&&t-times[i-1]<4000)))throw Error('重音须递增，相邻至少间隔4秒');
       const ranges=pieces(quiet.value).map(text=>{const [span,percent]=text.split('@');const pair=span.split('-');if(pair.length!==2||text.split('@').length>2)throw Error('区间格式如80-94@35');const a=parseTime(pair[0]),b=parseTime(pair[1]),g=percent===undefined?.35:Number(percent)/100;if(a>=b||!Number.isFinite(g)||g<.1||g>.7)throw Error('区间须起点早于终点，幅度10%～70%');return {start_ms:a,end_ms:b,gain:g};});
       if(ranges.some((r,i)=>(i&&r.start_ms<ranges[i-1].end_ms)||times.some(t=>r.start_ms<=t&&t<r.end_ms)))throw Error('区间不能重叠，也不能包含重点重音');
       const end=outro.value.trim()===''?undefined:parseTime(outro.value);if(end!==undefined&&times.length&&end<times[times.length-1])throw Error('收势开始须晚于最后重音');
       value.arrangement={...value.arrangement,accents_ms:times,quiet_ranges:ranges};if(end===undefined)delete value.arrangement.outro_start_ms;else value.arrangement.outro_start_ms=end;error.textContent='';notify();
      }catch(e){error.textContent=e.message;}
     };
     accents.onchange=update;quiet.onchange=update;outro.onchange=update;
     fields.append(label('重点重音（秒）',accents),label('减幅区间（秒）',quiet),label('收势开始（秒，可留空）',outro),el('p','逗号分隔。80-94@35 表示80～94秒保留35%伴舞幅度。首个重音前缓慢蓄势；收势时间留空时，从最后重音后开始缓慢收势。','micro'),error);root.append(fields);
    }else root.append(el('p','已确认音轨按音频身份匹配；其他音乐生成候选后，请试听并切换手动标记校正。','micro'));
   }

  }
  if(saving)root.querySelectorAll('button,input,select').forEach(n=>n.disabled=true);
 }
 draw();
 return {getValue:()=>structuredClone(value)};
}

function motionResultText(motion){
 const d=motion?.diagnostics;
 if(d?.arrangement_plan)return `${d.algorithm_name} · ${d.arrangement_plan.accents_ms.length}处${d.impact_motion?'下砸重音':'重点重音'} · ${d.arrangement_origin?.startsWith('reviewed_audio:')?'已确认音轨':d.arrangement_origin==='manual'?'手动标记':'自动候选待确认'} · 伴舞${Math.round(d.accompaniment_duration_ms/1000)}秒／留白${Math.round(d.rest_duration_ms/1000)}秒`+(d.warnings?.length?' · '+d.warnings.join('；'):'');
 if(!d?.algorithm_name)return motion?`动作：${motion.source_action} · ${(motion.duration_ms/1000).toFixed(1)} 秒`:'';
 return `${d.algorithm_name} · ${d.bpm} BPM · ${d.beat_tracking==='tracked'?'已跟踪拍点':'拍点不明确，稳定律动'} · ${d.rhythm_fold>1?'慢速律动 · ':''}${d.frames} 帧`+(d.warnings?.length?' · '+d.warnings.join('；'):'');
}

function appendMotionPreview(root,work,motion,index=1){
 if(!motion?.diagnostics?.algorithm)return;
 const details=el('details',undefined,'motion-preview');details.append(el('summary','查看动作曲线'));
 if(motion.diagnostics?.intro_motion)details.append(el('p',`前奏${motion.diagnostics.intro_motion.stages}段慢动作，逐渐抬高蓄势；重点下砸，伴舞重复两次后换组。`,'micro'));
 if(motion.diagnostics?.arrangement_plan){const p=motion.diagnostics.arrangement_plan;details.append(el('p','重点重音：'+p.accents_ms.map(t=>(t/1000).toFixed(1)+'秒').join('、'),'micro'));details.append(el('p','减幅区间：'+(p.quiet_ranges.map(r=>`${r.start_ms/1000}～${r.end_ms/1000}秒（${Math.round(r.gain*100)}%）`).join('、')||'无'),'micro'));}
 const status=el('p','展开后加载动作预览。','micro');details.append(status);root.append(details);
 let loaded=false;
 details.ontoggle=async()=>{
  if(!details.open||loaded)return;loaded=true;
  try{
   const data=await api('api/custom/motion-preview?id='+encodeURIComponent(work.id)+'&index='+index);
   status.textContent='目标位置示意；实物动作与音乐同步效果请在 App 中测试。';
   const canvas=el('canvas');canvas.width=900;canvas.height=210;canvas.style.width='100%';canvas.setAttribute('aria-label',data.algorithm_name+'动作曲线');
   const range=el('input');range.type='range';range.min='0';range.max=String(Math.max(0,data.duration_ms/1000-15));range.step='.5';range.value='0';range.setAttribute('aria-label','动作预览起点');
   const time=el('span',undefined,'micro');details.append(canvas,range,time);
   const colors=['#2563eb','#e87916','#16a34a','#9333ea'];
   function draw(){
    const start=Number(range.value)*1000,end=Math.min(data.duration_ms,start+15000),ctx=canvas.getContext('2d'),maxJoint=Math.max(140,...data.points.flatMap(p=>p.slice(1,5)));
    ctx.fillStyle='#f8fafc';ctx.fillRect(0,0,900,210);
    for(const r of motion.diagnostics?.arrangement_plan?.quiet_ranges||[]){const a=Math.max(start,r.start_ms),b=Math.min(end,r.end_ms);if(b>a){ctx.fillStyle='#dbeafe';ctx.fillRect(30+(a-start)/(end-start)*850,30,(b-a)/(end-start)*850,160);}}
    for(const t of motion.diagnostics?.impact_times_ms||[]){if(t<start||t>end)continue;const x=30+(t-start)/(end-start)*850;ctx.strokeStyle='#dc2626';ctx.setLineDash([4,4]);ctx.beginPath();ctx.moveTo(x,30);ctx.lineTo(x,190);ctx.stroke();ctx.setLineDash([]);ctx.fillStyle='#b91c1c';ctx.fillText((t/1000).toFixed(1)+'s 重音',Math.min(x+3,805),42);}
    ctx.strokeStyle='#dbe2eb';
    for(let y=40;y<180;y+=35){ctx.beginPath();ctx.moveTo(30,y);ctx.lineTo(880,y);ctx.stroke();}
    ['左臂','右臂','低头 / 抬头','左右转向'].forEach((name,j)=>{
     ctx.fillStyle=colors[j];ctx.fillText(name,30+j*170,18);ctx.strokeStyle=colors[j];ctx.lineWidth=2;ctx.save();ctx.beginPath();ctx.rect(30,30,850,160);ctx.clip();ctx.beginPath();
     data.points.forEach((p,i)=>{const x=30+(p[0]-start)/Math.max(1,end-start)*850,y=180-p[j+1]/maxJoint*140;if(i===0)ctx.moveTo(x,y);else ctx.lineTo(x,y);});
     ctx.stroke();ctx.restore();
    });
    ctx.fillStyle='#526176';ctx.fillText((start/1000).toFixed(1)+' 秒',30,205);ctx.fillText((end/1000).toFixed(1)+' 秒',830,205);time.textContent=`预览 ${(start/1000).toFixed(1)}～${(end/1000).toFixed(1)} 秒`;
   }
   range.oninput=draw;draw();
  }catch(e){loaded=false;status.textContent=e.message;}
 };
}
