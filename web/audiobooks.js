'use strict';
const $=id=>document.getElementById(id);
let busy=false,timer;
function node(tag,text,cls){const e=document.createElement(tag);if(text!==undefined)e.textContent=text;if(cls)e.className=cls;return e;}
async function api(path,data){
  const r=await fetch(path,{method:data===undefined?'GET':'POST',headers:{'Content-Type':'application/json','X-Studio-Request':'1'},body:data===undefined?undefined:JSON.stringify(data)});
  const d=await r.json();if(!r.ok)throw Error(typeof d.error==='string'?d.error:d.error?.message||'请求失败');return d;
}
function setBusy(value){
  busy=value;if(value)clearTimeout(timer);
  for(const b of document.querySelectorAll('#workspace button, #workspace input[type=checkbox], #workspace select'))b.disabled=value||b.dataset.unavailable==='true';
}
async function operate(c,kind){
  if(busy)return;
  if(kind==='delete'&&!window.confirm(`删除《${c.title}》？已发布内容将同时下架。`))return;
  setBusy(true);
  try{
    const payload=kind==='prepare'?{id:c.id,roles:c.target_roles}:{id:c.id,enabled:c.status!=='published'};
    const result=await api('api/audiobooks/'+kind,payload);
    $('message').textContent=kind==='prepare'?(result.id!==c.id?'已创建最新算法动作副本，原发布内容保留；新动作完成后可试听并发布。':'正在为所选玩偶生成角色对白、舞蹈和聆听动作…'):kind==='delete'?'内容已删除并从目录移除':c.status==='published'?'内容已下架':'内容已发布，所选玩偶可在 APP 免费内容中获取';
  }catch(e){$('message').textContent=e.message;}
  finally{setBusy(false);await refresh();}
}
async function updateRoles(c,roles){
  if(busy)return;
  if(!roles.length){$('message').textContent='请至少选择一个适配玩偶';await refresh();return;}
  setBusy(true);
  try{
    await api('api/audiobooks/roles',{id:c.id,roles});
    $('message').textContent='已更新适配玩偶；请点击“生成角色对白和舞蹈动作”生成对应玩偶动作。';
  }catch(e){$('message').textContent=e.message;}
  finally{setBusy(false);await refresh();}
}
async function editAlbum(album){
  const title=window.prompt(album?'修改专辑名称':'新建专辑名称',album?album.title:'');
  if(title===null)return;
  const trimmed=title.trim();
  if(!trimmed){$('message').textContent='专辑名称不能为空';return;}
  const description=window.prompt('专辑简介（可选）',album?album.description:'');
  if(description===null)return;
  setBusy(true);
  try{
    await api('api/audiobooks/album',{album_id:album?album.album_id:'',title:trimmed,description:description.trim()});
    $('message').textContent=album?`已更新专辑《${trimmed}》`:`已新建专辑《${trimmed}》`;
  }catch(e){$('message').textContent=e.message;}
  finally{setBusy(false);await refresh();}
}
async function updateChapterMeta(c,albumId,chapterOrder){
  if(busy)return;
  setBusy(true);
  try{
    await api('api/audiobooks/chapter-meta',{id:c.id,album_id:albumId,chapter_order:chapterOrder});
    $('message').textContent=`已更新《${c.title}》的专辑归属/章节序号`;
  }catch(e){$('message').textContent=e.message;}
  finally{setBusy(false);await refresh();}
}
function button(c,label,kind,available,cls){
  const b=node('button',label,'button '+cls);b.type='button';b.dataset.action=kind;b.dataset.unavailable=String(!available);b.disabled=busy||!available;b.onclick=()=>operate(c,kind);return b;
}
function roleLabel(r){
  const parts=[];
  if(r.speech_count)parts.push(`对白 ${r.speech_count}`);
  if(r.dance_count)parts.push(`舞蹈 ${r.dance_count}`);
  return parts.length?parts.join(' · '):'全程聆听';
}
function renderRoleSelector(c,preparing){
  const wrap=node('section',undefined,'ab-roles');
  wrap.append(node('p','适配玩偶（勾选后将分别生成对应玩偶的专属动作）','ab-roles-title'));
  const grid=node('div',undefined,'ab-role-grid');
  const selected=new Set(c.target_roles||[]);
  for(const role of c.available_roles||[]){
    const checked=selected.has(role.role_id);
    const chip=node('label',undefined,'ab-role-chip'+(checked?' checked':''));
    const input=document.createElement('input');
    input.type='checkbox';input.value=role.role_id;input.checked=checked;
    input.dataset.unavailable=String(preparing);input.disabled=busy||preparing;
    input.onchange=()=>{
      const next=new Set(c.target_roles||[]);
      if(input.checked)next.add(role.role_id);else next.delete(role.role_id);
      updateRoles(c,[...next]);
    };
    chip.append(input,node('span',role.name),node('small',roleLabel(role)));
    grid.append(chip);
  }
  wrap.append(grid);
  const generated=Object.values(c.role_motions||{});
  if(generated.length){
    const text=generated.map(m=>`${m.name}（对白 ${m.counts?.speech||0} · 舞蹈 ${m.counts?.dance||0} · 聆听 ${m.counts?.listening||0}）`).join(' / ');
    wrap.append(node('p','已生成动作：'+text,'ab-role-summary'));
  }
  return wrap;
}
function renderChapterCard(c,albums,statuses){
  const box=node('article',undefined,'panel');box.dataset.chapterId=c.id;
  const roleNames=(c.available_roles||[]).filter(r=>(c.target_roles||[]).includes(r.role_id)).map(r=>r.name).join('、')||'未选择';
  const totalCues=c.dialogue_timeline?.cues?.length||c.cues.length;
  box.append(node('h3',`第 ${c.chapter_order||1} 章 · ${c.title}`),node('p',`${(c.chapter.durationMs/60000).toFixed(1)} 分钟 · ${statuses[c.status]||c.status} · 时间线 ${totalCues} 段 · 适配玩偶：${roleNames}`));
  const preparing=c.status==='preparing',prepared=['ready','published'].includes(c.status),outdated=prepared&&!c.motion_current,dirty=!!c.roles_dirty;
  const metaRow=node('div',undefined,'ab-chapter-meta');
  const albumLabel=node('label',undefined,'ab-inline-field');albumLabel.append(node('span','所属专辑'));
  const albumSelect=document.createElement('select');
  for(const alb of albums){const opt=node('option',alb.title);opt.value=alb.album_id;if(alb.album_id===c.album_id)opt.selected=true;albumSelect.append(opt);}
  albumSelect.dataset.unavailable=String(preparing);albumSelect.disabled=busy||preparing;
  albumSelect.onchange=()=>updateChapterMeta(c,albumSelect.value,c.chapter_order||1);
  albumLabel.append(albumSelect);
  const orderLabel=node('label',undefined,'ab-inline-field');orderLabel.append(node('span','章节序号'));
  const orderInput=document.createElement('input');orderInput.type='number';orderInput.min='1';orderInput.max='9999';orderInput.value=String(c.chapter_order||1);
  orderInput.dataset.unavailable=String(preparing);orderInput.disabled=busy||preparing;
  orderInput.onchange=()=>{const n=parseInt(orderInput.value,10);if(n>=1&&n<=9999)updateChapterMeta(c,c.album_id,n);};
  orderLabel.append(orderInput);
  metaRow.append(albumLabel,orderLabel);box.append(metaRow);
  const canPrepare=!preparing&&c.timing_status==='ready'&&(c.target_roles||[]).length>0&&(!prepared||outdated||dirty);
  const prepareLabel=preparing?'正在生成动作…':outdated?'按最新算法生成角色对白和舞蹈动作':dirty?'重新生成角色对白和舞蹈动作':(prepared&&c.motion_current)?'动作已是最新':'生成角色对白和舞蹈动作';
  const canPublish=!preparing&&prepared&&(c.status==='published'||(c.motion_current&&!dirty));
  box.append(renderRoleSelector(c,preparing));
  const actions=node('div',undefined,'release-actions');
  actions.append(
    button(c,prepareLabel,'prepare',canPrepare,'secondary'),
    button(c,c.status==='published'?'下架内容':'发布内容','publish',canPublish,'primary'),
    button(c,'删除内容','delete',!preparing,'danger')
  );box.append(actions);
  if(dirty)box.append(node('p','适配玩偶列表已调整，请点击“重新生成角色对白和舞蹈动作”后再发布。','ab-hint'));
  else if(outdated)box.append(node('p','动作算法已更新。点击“按最新算法生成角色对白和舞蹈动作”，完成后试听并发布新版本。','ab-hint'));
  else if(!prepared)box.append(node('p',preparing?'动作生成完成后即可试听和发布。':'勾选适配玩偶后点击“生成角色对白和舞蹈动作”，再试听、发布内容。','ab-hint'));
  else if(c.motion_current)box.append(node('p','已采用当前对白、舞蹈及聆听动作算法。','ab-hint'));
  if(c.pending.length)box.append(node('p',`${c.pending.length} 句缺少已确认的时间戳，请从音频工程重新导出完整时间线。`,'error'));
  if(c.error)box.append(node('p',c.error,'error'));
  const audio=node('audio');audio.controls=true;audio.preload='none';audio.src=c.audio_url;box.append(audio);
  const all=c.dialogue_timeline?.cues,detail=node('details');
  detail.append(node('summary',`全部角色台词与舞蹈时间线（${(all||c.cues).length} 段）`));
  for(const cue of all||c.cues)detail.append(node('p',`${(cue.startMs/1000).toFixed(3)}–${(cue.endMs/1000).toFixed(3)} 秒 · ${cue.character||'胡迪'}${cue.intent==='dancing'?' [舞蹈]':''}：${cue.text}`));
  box.append(detail);
  return box;
}
async function refresh(){
  clearTimeout(timer);if(busy)return;
  try{
    const data=await api('api/audiobooks');if(busy)return;
    $('login').hidden=true;$('workspace').hidden=false;
    const root=$('chapters');root.replaceChildren();let running=false;
    const statuses={imported:'已导入 · 待生成动作',preparing:'正在生成角色对白和舞蹈动作',ready:'动作就绪 · 待发布',published:'已发布',failed:'动作生成失败'};
    const albums=data.albums||[];
    const chaptersByAlbum=new Map();
    for(const c of data.chapters){
      const list=chaptersByAlbum.get(c.album_id)||[];list.push(c);chaptersByAlbum.set(c.album_id,list);
      running||=c.status==='preparing';
    }
    const albumList=albums.length?albums:[...chaptersByAlbum.entries()].map(([aid,list])=>({album_id:aid,title:list[0]?.album_title||aid,description:list[0]?.album_description||'',chapter_count:list.length,total_duration_ms:list.reduce((s,x)=>s+x.chapter.durationMs,0)}));
    for(const alb of albumList){
      const list=chaptersByAlbum.get(alb.album_id)||[];
      if(!list.length&&!albums.length)continue;
      const group=node('section',undefined,'ab-album-group');
      const header=node('div',undefined,'ab-album-header');
      const titleBox=node('div');
      titleBox.append(node('h2',`专辑：${alb.title}`));
      titleBox.append(node('p',`${list.length} 章 · 总长 ${((alb.total_duration_ms||0)/60000).toFixed(1)} 分钟${alb.description?' · '+alb.description:''}`,'ab-album-meta'));
      const editBtn=node('button','编辑专辑','button secondary');editBtn.type='button';editBtn.onclick=()=>editAlbum(alb);
      header.append(titleBox,editBtn);group.append(header);
      if(!list.length)group.append(node('p','该专辑暂无章节，可在导入章节后将其归入本专辑。','ab-hint'));
      for(const c of list)group.append(renderChapterCard(c,albumList,statuses));
      root.append(group);
    }
    if(!data.chapters.length&&!albumList.length)root.append(node('p','尚未导入章节。导入后，可按专辑管理章节、选择适配玩偶、生成动作、发布和删除。'));
    if(!running&&$('message').textContent.includes('正在为所选玩偶生成'))$('message').textContent='角色对白、舞蹈和聆听动作已生成完成，请试听后点击“发布内容”。';
    if(running)timer=setTimeout(refresh,2000);
  }catch(e){$('message').textContent=e.message;}
}
$('newAlbum').onclick=()=>editAlbum(null);
$('upload').onclick=async()=>{
  if(busy)return;const file=$('file').files[0];if(!file){$('message').textContent='请选择章节 ZIP 包';return;}
  setBusy(true);$('message').textContent='正在上传并校验章节包…';
  try{
    const r=await fetch('api/audiobooks/upload',{method:'POST',headers:{'Content-Type':'application/octet-stream','X-Studio-Request':'1'},body:file});
    const d=await r.json();if(!r.ok)throw Error(typeof d.error==='string'?d.error:d.error?.message||'导入失败');
    $('message').textContent=`已导入 ${d.title}（归属专辑《${d.album_title}》），请选择适配玩偶并点击“生成角色对白和舞蹈动作”。`;$('file').value='';
  }catch(e){$('message').textContent=e.message;}
  finally{setBusy(false);await refresh();}
};
$('loginForm').onsubmit=async e=>{e.preventDefault();try{await window.StudioLogin.login();$('code').value='';$('message').value='';$('message').textContent='';await refresh();}catch(e){$('message').textContent=e.message;}};
$('refresh').onclick=refresh;refresh();
