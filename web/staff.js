(() => {
 'use strict';
 const $=id=>document.getElementById(id), api=window.StudioLogin.request;
 const labels={admin:'管理员',staff:'内容员工'},stages={request:'接收请求',change:'修改前快照',response:'接口结果',task_queued:'任务已排队',task_finished:'任务最终结果'};
 const states={succeeded:'成功',failed:'失败',pending:'已记录 / 处理中',interrupted:'中断，待核对'};
 const actions={
  '/api/login':'员工登录','/api/logout':'退出登录','/api/auth/setup':'创建首位管理员','/api/auth/password':'修改个人密码',
  '/api/staff/users/create':'添加员工','/api/staff/users/update':'修改员工权限 / 状态','/api/staff/users/reset-password':'重置员工密码',
  '/api/card':'修改原声剧情卡','/api/draft':'修改对白草稿','/api/generate':'生成对白','/api/tts':'合成音频','/api/audio-prompt':'修改音频提示','/api/publish':'发布对白',
  '/api/custom/upload':'上传自定义音频','/api/custom/import':'导入自定义作品','/api/custom/save':'保存自定义作品','/api/custom/generate':'生成自定义剧本','/api/custom/prepare':'生成自定义音频与动作','/api/custom/publish':'发布自定义作品','/api/custom/group/start':'启动批量任务','/api/custom/audio-edit':'修改音频','/api/custom/preview-audio':'预览音频编辑','/api/custom/parse-text':'解析剧本','/api/custom/debug-tracks':'加载调试轨道',
  '/api/user-creation/save':'保存用户创作','/api/user-creation/generate':'生成用户创作','/api/user-creation/prepare':'生成用户作品素材','/api/user-creation/publish':'发布用户作品',
  '/api/batches/import':'导入批次','/api/batches/generate':'批次生成素材','/api/batches/publish':'批次发布',
  '/api/music-library/upload':'上传音乐','/api/music-library/rename':'修改音乐名称','/api/music-library/delete':'删除音乐',
  '/api/custom-styles/create':'保存自定义风格','/api/custom-styles/delete':'删除自定义风格','/api/custom-styles/preview':'预览动作风格',
  '/api/audiobooks/upload':'上传有声章节','/api/audiobooks/prepare':'生成章节动作','/api/audiobooks/publish':'发布 / 下架章节',
  '/api/releases/republish':'重新发布内容','/api/releases/state':'上架 / 下架内容','/api/releases/delete':'删除已发布内容',
  '/api/debug/analyze':'分析音乐关键点','/api/debug/project/save':'保存动作编辑项目',
  '/api/debug/upload-audio':'上传调试音频','/api/debug/upload-action':'上传调试动作','/api/debug/compile-frames':'保存调试动作帧','/api/debug/regenerate-motion':'重新生成调试动作','/api/debug/publish':'发布调试作品'
 };
 let user=null,users=[],nextBefore=null,operationFilter='';
 const node=(tag,text,className)=>{const n=document.createElement(tag);if(text!==undefined)n.textContent=text;if(className)n.className=className;return n;};
 const date=value=>value?new Date(value*1000).toLocaleString('zh-CN',{hour12:false}):'—';
 function message(text){$('message').textContent=text;}
 function fail(error){message(error.message);if(error.status===401)boot().catch(()=>{});}
 const values=form=>Object.fromEntries(new FormData(form));
 function bind(id,fn){$(id).addEventListener('submit',async event=>{
  event.preventDefault();const form=event.currentTarget,button=event.submitter||form.querySelector('button');button.disabled=true;
  try{await fn(values(form),form);}catch(error){fail(error);}finally{button.disabled=false;}
 });}
 for(const [value,label] of Object.entries(actions)){const option=node('option',label);option.value=value;$('action').append(option);}
 async function boot(){
  const status=await window.StudioLogin.refresh();user=status.user;
  for(const id of ['setupPanel','login','accountPanel','usersPanel','auditPanel'])$(id).hidden=true;
  if(status.setup_required){$('setupPanel').hidden=false;return;}
  if(!user){$('login').hidden=false;return;}
  $('accountPanel').hidden=false;$('accountInfo').textContent=`${user.name} · ${user.username} · ${labels[user.role]}`;
  $('passwordNotice').hidden=!user.must_change_password;
  $('passwordDetails').open=Boolean(user.must_change_password||location.hash==='#password');
  if(user.must_change_password){$('passwordForm').elements.old_password.focus();return;}
  $('auditPanel').hidden=false;$('actorLabel').hidden=user.role!=='admin';
  $('auditScope').textContent=user.role==='admin'?'查看全部员工的内容和账号操作记录。':'查看本人操作记录；全部员工记录由管理员查看。';
  if(user.role==='admin'){$('usersPanel').hidden=false;await loadUsers();}
  await loadAudit(false);
 }
 async function loadUsers(){
  const data=await api('api/staff/users');users=data.users;$('users').replaceChildren();const selected=$('actor').value;
  $('actor').replaceChildren(node('option','全部员工'));$('actor').firstChild.value='';
  for(const employee of users){
   const option=node('option',`${employee.name} (${employee.username})`);option.value=employee.id;$('actor').append(option);
   const row=node('tr');
   for(const value of [employee.name,employee.username,labels[employee.role],employee.enabled?(employee.must_change_password?'启用 · 待改密码':'启用'):'已停用',date(employee.last_login)])row.append(node('td',value));
   const cell=node('td'),edit=node('button','编辑','button secondary');edit.type='button';
   edit.onclick=()=>{const form=$('editForm');for(const key of ['id','name','role'])form.elements[key].value=employee[key];form.elements.enabled.value=String(Boolean(employee.enabled));$('editDialog').showModal();};cell.append(edit);
   if(employee.id!==user.id){const reset=node('button','重置密码','button secondary');reset.type='button';reset.onclick=()=>{$('resetForm').reset();$('resetForm').elements.id.value=employee.id;$('resetName').textContent=`${employee.name} · ${employee.username}`;$('resetDialog').showModal();};cell.append(reset);}
   row.append(cell);$('users').append(row);
  }
  $('actor').value=selected;
 }
 function filters(){
  const data=values($('auditFilter')),query=new URLSearchParams();
  for(const [key,value] of Object.entries(data)){if(!value)continue;query.set(key,['from','to'].includes(key)?String(new Date(value).getTime()/1000):value);}
  if(operationFilter)query.set('operation_id',operationFilter);return query;
 }
 function drawRecords(records){
  for(const record of records){
   const row=node('tr');row.append(node('td',date(record.created)),node('td',record.actor_name?`${record.actor_name} (${record.username})`:'未登录 / 初始化'),node('td',actions[record.action]||record.action));
   const result=node('td');result.append(node('div',stages[record.stage]||record.stage),node('span',states[record.status]||record.status,`staff-state ${record.status}`));row.append(result);
   const cell=node('td'),link=node('button',operationFilter?'返回全部筛选记录':`关联 ${record.operation_id.slice(0,10)}…`,'button secondary');link.type='button';link.title=record.operation_id;
   link.onclick=()=>{operationFilter=operationFilter?'':record.operation_id;loadAudit(false).catch(fail);};
   const detail=node('details');detail.append(node('summary','查看请求、版本与结果'),node('pre',JSON.stringify({operation_id:record.operation_id,ip:record.ip,...record.details},null,2)));cell.append(link,detail);row.append(cell);$('records').append(row);
  }
 }
 async function loadAudit(append){
  const query=filters();if(append&&nextBefore)query.set('before',nextBefore);
  const data=await api('api/staff/audit?'+query);if(!append)$('records').replaceChildren();drawRecords(data.records);
  nextBefore=data.next_before;$('moreAudit').hidden=!nextBefore;$('auditEmpty').hidden=Boolean($('records').children.length);
 }
 bind('setupForm',async(data,form)=>{if(data.password!==data.confirm)throw Error('两次输入的密码不一致');delete data.confirm;await api('api/auth/setup',data);form.reset();message('管理员已创建，可以添加员工账号。');await boot();});
 bind('loginForm',async()=>{await window.StudioLogin.login();message('登录成功');await boot();});
 bind('passwordForm',async(data,form)=>{if(data.new_password!==data.confirm)throw Error('两次输入的新密码不一致');delete data.confirm;await api('api/auth/password',data);form.reset();history.replaceState(null,'',location.pathname);message('密码已修改，其他登录已失效。');await boot();});
 bind('createForm',async(data,form)=>{await api('api/staff/users/create',data);form.reset();$('newUser').open=false;message('员工已添加。首次登录需要修改初始密码。');await loadUsers();await loadAudit(false);});
 bind('editForm',async(data)=>{data.enabled=data.enabled==='true';await api('api/staff/users/update',data);$('editDialog').close();message('员工信息已更新，该账号需要重新登录。');await boot();});
 bind('resetForm',async(data,form)=>{await api('api/staff/users/reset-password',data);form.reset();$('resetDialog').close();message('密码已重置，该员工原有登录已失效。');await loadUsers();await loadAudit(false);});
 bind('auditFilter',async()=>{operationFilter='';await loadAudit(false);});
 $('refreshUsers').onclick=()=>loadUsers().catch(fail);$('moreAudit').onclick=()=>loadAudit(true).catch(fail);
 document.querySelectorAll('[data-close]').forEach(button=>button.onclick=()=>$(button.dataset.close).close());
 $('exportAudit').onclick=async()=>{
  const button=$('exportAudit');button.disabled=true;
  try{
   const query=filters(),records=[];let before=null;
   do{if(before)query.set('before',before);const data=await api('api/staff/audit?'+query);records.push(...data.records);before=data.next_before;}while(before&&records.length<10000);
   const truncated=Boolean(before),blob=new Blob([JSON.stringify({exported_at:new Date().toISOString(),scope:user.role==='admin'?'all':'self',filters:Object.fromEntries(filters()),truncated,records},null,2)],{type:'application/json'});
   const url=URL.createObjectURL(blob),a=node('a');a.href=url;a.download=`studio-audit-${new Date().toISOString().slice(0,10)}.json`;document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);
   message(truncated?'已导出最近 10000 条记录，请缩小时间范围以导出其余记录。':`已导出 ${records.length} 条操作记录。`);
  }catch(error){fail(error);}finally{button.disabled=false;}
 };
 boot().catch(fail);
})();
