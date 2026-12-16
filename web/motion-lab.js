'use strict';
(() => {
 const $=id=>document.getElementById(id), api=StudioLogin.request;
 const player=$('player'), note=text=>$('status').textContent=text;
 let models=[];
 let data, version, sockets=[], upload, animation;
 const params=new URLSearchParams(location.hash.slice(1)), token=params.get('audio');
 async function loadModels(){
   const info=await api('api/debug/motion-lab');
   models=info.models;
   for(const {role,name} of models){
     for(const id of ['a','b']) $(id).add(new Option(name,role));
   }
   $('a').value='woody';$('b').value='buzz';
   if(token&&/^[A-Za-z0-9_-]{20,64}$/.test(token)){
     const id=canonical(params.get('model')||'');
     const match=models.find(m=>m.doll_id===id);
     $('source').add(new Option('舵机调试音频','debug',true,true));
     $('a').value=match?.role||'';
     $('b').value='';
     $('mode').value=params.get('type')==='music'?'mirror':'dialogue';
     history.replaceState(null,'',location.pathname);
   }
   options();
 }
 function options(){
   const pair=!!$('b').value, dialogue=$('mode').value==='dialogue', demo=$('source').value==='demo';
   $('respond').hidden=!pair||!dialogue;
   $('upload').hidden=$('source').value!=='file';
   $('script').hidden=demo||!dialogue;
   const borrowed=models.some(m=>!m.native&&[$('a').value,$('b').value].includes(m.role));
   $('help').textContent=demo?(dialogue?(borrowed?'缺少角色原声的轨道借用胡迪或巴斯的样例音频，动作按所选型号生成。':'使用角色原声片段串联，对比换人和连续发言。'):'使用 20 秒节奏练习音频。'):'';
   for(const opt of $('mode').options) opt.disabled=!pair&&['relay','echo'].includes(opt.value);
   if($('mode').selectedOptions[0].disabled)$('mode').value='mirror';
   $('mode').options[1].textContent=pair?'音乐 · 镜像齐舞':'音乐 · 单人舞步';
 }
 $('setup').onchange=()=>{
   options();
   if(data)note('设置已修改，重新生成后更新下方预览。');
 };
 options();
 async function init(){
   const ok=(await StudioLogin.refresh()).user;
   if(ok&&!models.length)await loadModels();
   $('setup').hidden=!ok;$('sdLoginForm').hidden=!!ok;
   note(ok?'选择表演方式，或直接用内置样例生成。':'请先使用工作台员工账号登录。');
 }
 $('sdLoginForm').onsubmit=async e=>{
   e.preventDefault();try{await StudioLogin.login();await init();}catch(err){note(err.message);}
 };
 init().catch(e=>note(e.message));
 async function audioUrl(){
   if($('source').value==='demo')return '';
   if($('source').value==='debug')return 'debug-media/'+token+'/audio.mp3';
   const file=$('file').files[0];
   if(!file||file.size>4194304)throw Error('请选择不超过 4 MB 的音频文件');
   if(upload?.file===file&&Date.now()-upload.time<7000000)return upload.url;
   const res=await fetch('api/debug/upload-audio',{method:'POST',headers:{'Content-Type':'application/octet-stream','X-Studio-Request':'1'},body:file});
   const json=await res.json();
   if(!res.ok)throw Error(json.error||'上传失败');
   upload={file,time:Date.now(),url:json.audio_url};
   return upload.url;
 }
 $('generate').onclick=async()=>{
   const roles=[$('a').value,$('b').value].filter(Boolean);
   if(roles[0]===roles[1])return note('请为 A 和 B 选择不同角色。');
   for(const el of $('setup').querySelectorAll('input,select,textarea,button'))el.disabled=true;
   note('正在生成 V5 标准版和连贯版，并检查每一帧的行程与速度…');
   try{
     const next=await api('api/debug/motion-lab',{roles,mode:$('mode').value,interaction:$('interaction').checked,
       turns:$('turns').value,audio_url:await audioUrl()});
     stop();player.pause();data=next;
     player.src=data.audio_url;$('mp3').href=data.audio_url;
     $('preview').hidden=false;$('original').disabled=!data.versions.original;
     $('marks').replaceChildren();
     for(const line of data.turns.split('\n').filter(Boolean)){
       const [time,who]=line.split(' '), mark=document.createElement('button');
       mark.className='button secondary';
       mark.textContent=time+'s · '+data.versions.v5[who==='A'?0:1].name;
       mark.onclick=()=>{player.currentTime=Number(time);};
       $('marks').append(mark);
     }
     show('v5');await devices();
     note('已生成 '+data.duration.toFixed(2)+' 秒'+(data.beats?' · 连贯版选用 '+data.beats+' 个节拍':'')+'。'+data.warning);
   }catch(e){note(e.message);}
   finally{for(const el of $('setup').querySelectorAll('input,select,textarea,button'))el.disabled=false;}
 };
 const rows=()=>data.versions[version];
 function show(key){
   version=key;
   for(const id of ['v5','original'])$(id).className='button '+(id===key?'primary':'secondary');
   $('tracks').replaceChildren();
   for(const row of rows()){
     const article=document.createElement('article'),line=document.createElement('div'),title=document.createElement('b');
     line.className='line';title.textContent=row.name;
     line.append(title,row.frames.length+' 帧 · 归位 '+row.resets+' 次'+(key==='v5'?' · 倾听 '+row.reactions+' 次 · 限速缩幅 '+row.limited+' 次':''));
     if(row.safe){
       const link=document.createElement('a');link.href=row.action_url;link.download=row.role+'-'+key+'.sh';link.textContent='下载 .sh';line.append(link);
     }else line.append('轨道未通过体验版校验，仅供查看');
     const canvas=document.createElement('canvas');canvas.width=1600;canvas.height=180;
     canvas.onclick=e=>player.currentTime=data.duration*e.offsetX/canvas.clientWidth;
     article.append(line,canvas);$('tracks').append(article);
   }
   draw();
 }
 function draw(){
   cancelAnimationFrame(animation);
   if(!data)return;
   document.querySelectorAll('#tracks canvas').forEach((canvas,i)=>{
     const ctx=canvas.getContext('2d'),row=rows()[i],x=ms=>ms*1.6/data.duration;
     ctx.clearRect(0,0,1600,180);ctx.lineWidth=3;
     ['#007d77','#e8812a','#7160c3','#c24372'].forEach((color,j)=>{
       const [lo,hi]=row.limits[j],y=v=>166-152*(v-lo)/Math.max(1,hi-lo);
       let ms=0;ctx.beginPath();ctx.strokeStyle=color;ctx.moveTo(0,y(row.stand[j]));
       for(const f of row.frames){
         ms+=f.speed*50;ctx.lineTo(x(ms),y(f.joints[j]));
         ms+=f.delay*100;ctx.lineTo(x(ms),y(f.joints[j]));
       }
       ctx.stroke();
     });
     ctx.fillStyle='#182f3d';ctx.fillRect(x(player.currentTime*1000),0,4,180);
   });
   if(!player.paused)animation=requestAnimationFrame(draw);
 }
 player.onplay=player.onseeked=draw;
 $('restart').onclick=()=>{player.currentTime=0;player.play().catch(e=>note(e.message));};
 for(const key of ['original','v5'])$(key).onclick=()=>{stop();show(key);note('已切换到'+$(key).textContent+'。');};
 const canonical=id=>({'HD-O-WJZDY5':'MINI-WOODY','BSGN-O-WJZDY5':'MINI-BUZZ'}[id]||id);
 async function devices(){
   const list=(await api('api/debug/devices')).devices;
   $('devices').replaceChildren();
   for(const row of rows()){
     const label=document.createElement('label'),sel=document.createElement('select');
     sel.add(new Option('不发送',''));
     for(const d of list)if(d.online&&canonical(d.doll_id)===row.doll_id)sel.add(new Option(d.sn,d.sn));
     label.append(row.name,sel);if(sel.length===1)label.append('无匹配在线设备');
     $('devices').append(label);
   }
 }
 $('refresh').onclick=()=>devices().catch(e=>note(e.message));
 function stop(){
   for(const ws of sockets){
     if(ws.readyState===1)ws.send(JSON.stringify({cmd:'stop'}));
     ws.close();
   }
   sockets=[];
 }
 $('stop').onclick=()=>{stop();note('已结束本页实机调试连接。');};
 function connect(sn,row){
   return new Promise((resolve,reject)=>{
     const url=new URL('ws/console',location.href);url.protocol=location.protocol==='https:'?'wss:':'ws:';url.searchParams.set('sn',sn);
     const ws=new WebSocket(url);sockets.push(ws);
     const timer=setTimeout(()=>reject(Error('连接设备超时')),6000);
     ws.onmessage=e=>{
       const m=JSON.parse(e.data);
       if(m.event==='state'){
         clearTimeout(timer);
         if(!m.online||canonical(m.doll_id)!==row.doll_id)return reject(Error('设备离线或型号已改变'));
         resolve({ws,row});
       }else if(['error','device_offline','doll_changed'].includes(m.event)){
         stop();note(m.error||'设备状态变化，已停止调试。');
       }
     };
     ws.onclose=()=>{clearTimeout(timer);reject(Error('设备连接已关闭'));};
   });
 }
 $('send').onclick=async()=>{
   const selected=Array.from($('devices').querySelectorAll('select'),(s,i)=>({sn:s.value,row:rows()[i]})).filter(x=>x.sn);
   if(!selected.length)return note('请先选择已绑定的在线设备。');
   if(selected.some(x=>!x.row.safe))return note('所选轨道未通过校验。');
   stop();player.pause();$('send').disabled=true;
   try{
     const connected=await Promise.all(selected.map(x=>connect(x.sn,x.row)));
     connected.forEach(({ws,row},i)=>ws.send(JSON.stringify({cmd:'action_play',audio_url:i?'':data.base+'/'+data.audio_url,action_url:data.base+'/'+row.action_url})));
     note('已下发'+$(version).textContent+'，请观察实机。');
   }catch(e){stop();note(e.message);}finally{$('send').disabled=false;}
 };
 window.addEventListener('pagehide',stop);
})();
