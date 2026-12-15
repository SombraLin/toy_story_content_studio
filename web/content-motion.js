'use strict';
(() => {
 const $=id=>document.getElementById(id),clone=v=>JSON.parse(JSON.stringify(v));
 const state={data:null,tracks:[],active:0,selected:0,dirty:false,busy:false,gesture:false,pps:80,raf:0};
 const colors=['#38bdf8','#fb7185','#a78bfa','#34d399'];
 function message(text){$('cmStatus').textContent=text;}
 async function api(path,data){const r=await fetch(path,{method:data===undefined?'GET':'POST',headers:{'Content-Type':'application/json','X-Studio-Request':'1'},body:data===undefined?undefined:JSON.stringify(data)});const result=await r.json();if(!r.ok){if(r.status===401)$('cmLogin').hidden=false;throw Error(result.error||'请求失败');}return result;}
 const track=()=>state.tracks[state.active];
 const selected=()=>track()?.frames[state.selected];
 function clock(frames){let tick=0;for(const f of frames){f.start_tick=tick;tick+=f.speed+2*(f.delay||0);f.end_tick=tick;f.duration_ms=(f.end_tick-f.start_tick)*50;}return tick;}
 function at(frames,tick){let a=0,b=frames.length;while(a<b){const m=(a+b)>>1;if(frames[m].end_tick<=tick)a=m+1;else b=m;}return Math.min(a,frames.length-1);}
 function pose(t,tick){const i=at(t.frames,tick),f=t.frames[i],prev=i?t.frames[i-1].joints:t.profile.stand;const u=Math.max(0,Math.min(1,(tick-f.start_tick)/f.speed));return f.joints.map((v,j)=>prev[j]+(v-prev[j])*u);}
 function gate(){for(const id of ['cmSave','cmPublish','cmDownload','cmTrack','cmFrame','cmSpeed','cmDelay','cmLamp'])$(id).disabled=state.busy;document.querySelectorAll('#cmJoints input').forEach(n=>n.disabled=state.busy);$('cmUndo').disabled=state.busy||!track()?.undo.length;$('cmRedo').disabled=state.busy||!track()?.redo.length;$('cmSave').textContent=state.dirty?'保存轨道草稿 *':'保存轨道草稿';}
 function inspector(rebuild=false){const t=track(),f=selected();if(!f)return;$('cmTrack').value=state.active;$('cmFrame').value=state.selected+1;$('cmFrame').max=t.frames.length;$('cmSpeed').value=f.speed;$('cmDelay').value=f.delay||0;
  $('cmFrameInfo').textContent=`第 ${state.selected+1} / ${t.frames.length} 帧 · ${(f.start_tick*.05).toFixed(2)}–${(f.end_tick*.05).toFixed(2)}s`;
  $('cmLampWrap').hidden=!t.profile.has_s4;$('cmLamp').checked=!!f.s4;
  if(rebuild){$('cmJoints').replaceChildren();t.labels.slice(0,4).forEach((label,j)=>{const wrap=document.createElement('label'),head=document.createElement('div'),name=document.createElement('span'),value=document.createElement('strong'),input=document.createElement('input');head.className='cm-joint';name.textContent=label;value.id='cmValue'+j;head.append(name,value);input.type='range';input.min=t.profile.limits[j][0];input.max=t.profile.limits[j][1];input.step=1;input.dataset.joint=j;input.oninput=()=>edit({joint:j,value:+input.value});input.onchange=()=>state.gesture=false;input.onblur=()=>state.gesture=false;wrap.append(head,input);$('cmJoints').append(wrap);});}
  document.querySelectorAll('#cmJoints input').forEach((input,j)=>{input.value=f.joints[j];$('cmValue'+j).textContent=f.joints[j];});gate();
 }
 function draw(){if(!state.data)return;const c=$('cmCanvas'),scroll=$('cmScroll'),width=Math.max(320,scroll.clientWidth),height=145+state.tracks.length*190,offset=scroll.scrollLeft,pps=state.pps,duration=state.data.duration_ms/1000;
  $('cmContent').style.width=Math.max(width,duration*pps)+'px';if(c.width!==width)c.width=width;if(c.height!==height)c.height=height;const ctx=c.getContext('2d');ctx.fillStyle='#0f172a';ctx.fillRect(0,0,width,height);ctx.font='12px sans-serif';
  const step=pps>=160?.5:1;for(let sec=Math.floor(offset/pps/step)*step;sec<=(offset+width)/pps;sec+=step){const x=sec*pps-offset;ctx.strokeStyle='#334155';ctx.beginPath();ctx.moveTo(x,0);ctx.lineTo(x,height);ctx.stroke();ctx.fillStyle='#cbd5e1';ctx.fillText(sec.toFixed(1)+'s',x+3,17);}
  ctx.fillStyle='#38bdf8';const peaks=state.data.peaks||[];for(let x=0;x<width;x++){const p=peaks[Math.floor((x+offset)/(duration*pps)*peaks.length)];if(p)ctx.fillRect(x,60-p[1]*28,1,Math.max(1,(p[1]-p[0])*28));}ctx.fillStyle='#e2e8f0';ctx.fillText('音频',8,36);
  for(const s of state.data.focus_segments||[]){const x=s.start_ms/1000*pps-offset,w=(s.end_ms-s.start_ms)/1000*pps;if(x+w<0||x>width)continue;ctx.fillStyle=s.focus==='both'?'#854d0e':s.focus==='lead_a'?'#1e40af':'#6b21a8';ctx.fillRect(x,98,w-1,25);ctx.fillStyle='#fff';ctx.fillText(s.label||s.focus,Math.max(2,x+4),115);}
  state.tracks.forEach((t,k)=>{const y=145+k*190;ctx.fillStyle=k===state.active?'#fbbf24':'#cbd5e1';ctx.fillText(`${k===0?'主角':'伙伴'} · ${t.name||t.doll_id}`,8,y-8);const active=at(t.frames,$('cmAudio').currentTime*20);
   for(let i=at(t.frames,offset/pps*20);i<t.frames.length;i++){const f=t.frames[i],x=f.start_tick*.05*pps-offset,w=(f.end_tick-f.start_tick)*.05*pps;if(x>width)break;ctx.fillStyle=k===state.active&&i===state.selected?'#f59e0b':!$('cmAudio').paused&&i===active?'#0d9488':k===0?'#1d4ed8':'#7c3aed';ctx.fillRect(x,y,Math.max(1,w-1),47);if(w>25){ctx.save();ctx.beginPath();ctx.rect(x,y,Math.max(1,w-1),47);ctx.clip();ctx.fillStyle='#fff';ctx.fillText(`#${i+1}${f.s4?' 💡':''}`,Math.max(1,x+3),y+17);if(w>65)ctx.fillText(f.joints.join('/'),x+3,y+35);ctx.restore();}}
   for(let j=0;j<4;j++){ctx.strokeStyle=colors[j];ctx.beginPath();for(let x=0;x<width;x+=2){const tick=(x+offset)/pps*20;if(tick>state.data.duration_ms/50)break;const v=pose(t,tick)[j],[lo,hi]=t.profile.limits[j],cy=y+155-(v-lo)/Math.max(1,hi-lo)*88;if(x===0)ctx.moveTo(x,cy);else ctx.lineTo(x,cy);}ctx.stroke();}
  });
  const sec=$('cmAudio').currentTime||0,x=sec*pps-offset;ctx.strokeStyle='#fb7185';ctx.beginPath();ctx.moveTo(x,0);ctx.lineTo(x,height);ctx.stroke();$('cmSeek').value=sec;$('cmClock').textContent=sec.toFixed(2)+'s';
 }
 function choose(k,i){state.gesture=false;state.active=k;state.selected=Math.max(0,Math.min(state.tracks[k].frames.length-1,i));inspector(true);draw();}
 function fit(ticks,preferred){let best=null;for(let speed=1;speed<=199;speed++){const delay=(ticks-speed)/2;if(Number.isInteger(delay)&&delay>=0&&delay<=255&&(!best||Math.abs(speed-preferred)<Math.abs(best.speed-preferred)))best={speed,delay};}return best;}
 function edit(patch){if(state.busy||!selected())return;const t=track(),before=clone(t.frames),f=t.frames[state.selected];
  if(patch.joint!==undefined)f.joints[patch.joint]=patch.value;
  if(patch.s4!==undefined)f.s4=patch.s4;
  if(patch.speed!==undefined||patch.delay!==undefined){const old=f.speed+2*f.delay;f.speed=patch.speed??f.speed;f.delay=patch.delay??f.delay;const delta=f.speed+2*f.delay-old,n=state.selected+1<t.frames.length?state.selected+1:state.selected-1;
   if(delta!==0){const other=t.frames[n],comp=other&&fit(other.speed+2*other.delay-delta,other.speed);if(!comp){t.frames=before;message('相邻帧时长不足，请减小调整幅度');inspector();return;}Object.assign(other,comp);}}
  if(JSON.stringify(t.frames)===JSON.stringify(before))return;
  if(!state.gesture){t.undo.push({frames:before,selected:state.selected});if(t.undo.length>60)t.undo.shift();t.redo=[];state.gesture=true;}
  clock(t.frames);state.dirty=true;inspector();draw();message('动作轨道已实时更新；试听、保存和发布使用当前修改。');
 }
 function history(redo){const t=track(),from=redo?t.redo:t.undo,to=redo?t.undo:t.redo;if(state.busy||!from.length)return;const next=from.pop();to.push({frames:clone(t.frames),selected:state.selected});t.frames=next.frames;state.selected=next.selected;state.gesture=false;clock(t.frames);state.dirty=true;inspector(true);draw();message(redo?'已重做当前角色动作':'已撤销当前角色动作');}
 function payload(){return {content_id:state.data.content_id,base_version:state.data.base_version,revision:state.data.revision,tracks:state.tracks.map(t=>({key:t.key,doll_id:t.doll_id,frames:t.frames}))};}
 async function save(){const result=await api('api/releases/motion/save',payload());state.data.revision=result.revision;state.dirty=false;gate();message((state.tracks.length===2?'两条动作轨道':'动作轨道')+'已保存 · v'+result.revision);return result;}
 async function run(fn){if(state.busy)return;state.gesture=false;state.busy=true;gate();try{await fn();}catch(e){message(e.message);}finally{state.busy=false;gate();}}
 async function load(){const params=new URLSearchParams(location.search),cid=params.get('content_id'),work=params.get('work_id');if(!cid&&!work){message('请从内容发布中心选择“编辑动作轨道”。');return;}try{const data=await api('api/releases/motion?'+(cid?'content_id='+encodeURIComponent(cid):'work_id='+encodeURIComponent(work)));state.data=data;state.tracks=data.tracks.map(t=>({...t,frames:clone(t.frames),undo:[],redo:[]}));state.tracks.forEach(t=>clock(t.frames));state.active=0;state.selected=0;state.dirty=false;
  $('cmTitle').textContent=data.title+' · '+(state.tracks.length===2?'双人动作轨道':'动作轨道');$('cmInfo').textContent=[data.algorithm_name,(data.duration_ms/1000).toFixed(2)+' 秒',data.restored?'已恢复保存的轨道草稿':'已加载发布版本'].filter(Boolean).join(' · ');
  $('cmTrack').replaceChildren();state.tracks.forEach((t,i)=>{const o=document.createElement('option');o.value=i;o.textContent=(i===0?'主角':'伙伴')+' · '+(t.name||t.doll_id);$('cmTrack').append(o);});$('cmAudio').src=data.audio_url;$('cmSeek').max=data.duration_ms/1000;$('cmWorkspace').hidden=false;$('cmLogin').hidden=true;inspector(true);draw();message('已加载。选择动作帧即可编辑，保存后可继续调整或发布新版本。');
 }catch(e){message(e.message);}}
 $('cmTrack').onchange=()=>choose(+$('cmTrack').value,0);$('cmFrame').onchange=()=>choose(state.active,(+$('cmFrame').value||1)-1);
 for(const [id,field] of [['cmSpeed','speed'],['cmDelay','delay']]){const input=$(id);input.oninput=()=>{if(input.value!==''&&input.validity.valid)edit({[field]:+input.value});};input.onchange=()=>state.gesture=false;input.onblur=()=>state.gesture=false;}
 $('cmLamp').onchange=()=>{edit({s4:$('cmLamp').checked?1:0});state.gesture=false;};$('cmUndo').onclick=()=>history(false);$('cmRedo').onclick=()=>history(true);
 $('cmSave').onclick=()=>run(save);$('cmPublish').onclick=()=>run(async()=>{await save();if(!confirm('发布当前全部角色动作？将保留音频、双人算法和可见范围，并下架同作品旧版本。'))return;const result=await api('api/releases/motion/publish',payload());state.dirty=false;location.href='content-motion.html?content_id='+encodeURIComponent(result.content_id);});
 $('cmDownload').onclick=()=>run(async()=>{const r=await api('api/debug/compile-frames',{frames:track().frames});const a=document.createElement('a');a.href=r.action_url;a.download=track().doll_id+'.sh';a.click();message('已导出当前角色的最新动作。');});
 function tick(){draw();if(!$('cmAudio').paused)state.raf=requestAnimationFrame(tick);}
 $('cmPlay').onclick=async()=>{try{await $('cmAudio').play();cancelAnimationFrame(state.raf);tick();}catch(e){message('试听失败：'+e.message);}};
 $('cmPause').onclick=()=>{$('cmAudio').pause();const t=track();choose(state.active,at(t.frames,$('cmAudio').currentTime*20));};$('cmStop').onclick=()=>{$('cmAudio').pause();$('cmAudio').currentTime=0;draw();};$('cmAudio').onended=draw;
 $('cmSeek').oninput=()=>{$('cmAudio').currentTime=+$('cmSeek').value;draw();};$('cmZoom').onchange=()=>{const sec=$('cmScroll').scrollLeft/state.pps;state.pps=+$('cmZoom').value;draw();$('cmScroll').scrollLeft=sec*state.pps;draw();};$('cmScroll').onscroll=draw;window.addEventListener('resize',draw);
 $('cmCanvas').onclick=e=>{if(state.busy)return;const r=e.target.getBoundingClientRect(),tick=(e.clientX-r.left+$('cmScroll').scrollLeft)/state.pps*20,y=e.clientY-r.top;const k=Math.floor((y-145)/190);if(k>=0&&k<state.tracks.length)choose(k,at(state.tracks[k].frames,tick));else{$('cmAudio').currentTime=Math.max(0,Math.min(state.data.duration_ms/1000,tick*.05));draw();}};
 document.addEventListener('keydown',e=>{if(['INPUT','TEXTAREA','SELECT'].includes(e.target.tagName))return;if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='z'){e.preventDefault();history(e.shiftKey);}else if(e.code==='Space'&&state.data){e.preventDefault();$('cmAudio').paused?$('cmPlay').click():$('cmPause').click();}});
 window.addEventListener('beforeunload',e=>{if(state.dirty){e.preventDefault();e.returnValue='';}});
 $('sdLoginForm').onsubmit=async e=>{e.preventDefault();try{await window.StudioLogin.login();await load();}catch(error){message(error.message);}};
 load();
})();
