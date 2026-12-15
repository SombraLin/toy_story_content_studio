/* Shared console login; never reuse the App customer authentication system. */
(() => {
 'use strict';
 async function request(path, body) {
  const response = await fetch(path, {method:body === undefined?'GET':'POST',headers:body === undefined?{}:{'Content-Type':'application/json','X-Studio-Request':'1'},body:body === undefined?undefined:JSON.stringify(body)});
  const data = await response.json();
  if (!response.ok) {const error = Error(data.error || '请求失败');error.status=response.status;throw error;}
  return data;
 }
 async function refresh() {
  const status = await request('api/auth/status');
  const account = document.querySelector('.studio-account-label');
  if (account) {
   account.replaceChildren();
   if (status.user) {const link=document.createElement('a');link.href='staff.html#password';link.textContent=`${status.user.name} · ${status.user.role==='admin'?'管理员':'员工'}`;account.append(link);}
   else account.textContent='尚未登录';
  }
  document.querySelectorAll('[data-studio-setup]').forEach(link=>link.hidden=!status.setup_required);
  if (status.user?.must_change_password && !location.pathname.endsWith('/staff.html')) location.replace('staff.html#password');
  return status;
 }
 async function login() {
  const password = document.getElementById('accessCode') || document.getElementById('code') || document.getElementById('sdCode');
  const result = await request('api/login',{username:document.getElementById('staffUsername').value,password:password.value});
  password.value='';await refresh();return result;
 }
 window.StudioLogin={request,refresh,login};
 const form=document.getElementById('loginForm') || document.getElementById('sdLoginForm');
 if(form) {
  const note=document.createElement('p');note.className='micro';note.textContent='请使用管理员为你开通的员工账号登录。';
  const setup=document.createElement('a');setup.href='staff.html#setup';setup.textContent='首次使用：创建管理员账号';setup.dataset.studioSetup='';setup.hidden=true;
  form.append(note,setup);
 }
 refresh().catch(()=>{const account=document.querySelector('.studio-account-label');if(account)account.textContent='连接暂不可用';});
})();
