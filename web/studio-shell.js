/* Shared application chrome. Loaded before page scripts so their element IDs stay stable. */
(() => {
 'use strict';
 const pages = [
  {key:'editor', group:'内容创作', label:'对白创作', href:'./#editor', id:'editorNav', icon:'dialogue', description:'从角色原声出发，编写对白、合成音频并编排角色表演。'},
  {key:'custom', group:'内容创作', label:'自定义创作', href:'./#custom', id:'customNav', icon:'create', description:'导入音频或剧本，自由组合角色，完成音频与动作创作。'},
  {key:'user', group:'内容创作', label:'用户创作', href:'user-create.html', icon:'user', description:'管理面向用户的创作流程，从故事构思到完整作品。'},
  {key:'releases', group:'内容管理', label:'内容发布中心', href:'./#releases', id:'releasesNav', icon:'publish', description:'集中查看发布记录、管理上架状态，跟踪内容交付。'},
  {key:'audiobooks', group:'内容管理', label:'有声读物', href:'audiobooks.html', icon:'book', description:'导入完整章节，为胡迪对白匹配动作并发布有声内容。'},
  {key:'music', group:'素材与工具', label:'音乐库', href:'music-library.html', icon:'music', description:'管理 App 音乐舞蹈创作使用的公共音乐，支持上传、试听和维护。'},
  {key:'styles', group:'素材与工具', label:'自定义风格', href:'custom-styles.html', icon:'sliders', description:'调整动作幅度、节奏与参与关节，预览并保存可复用的动作风格。'},
  {key:'lab',group:'素材与工具',label:'动作体验',href:'motion-lab.html',icon:'sliders',description:'用同一段音频对比 V5 标准版和连贯版，试听后可发送到已绑定的玩偶。'},
  {key:'servo', group:'素材与工具', label:'舵机调试', href:'servo-debug.html', icon:'device', description:'连接实机设备，调试舵机姿态，校准音频与动作轨道。'},
 ];
 pages.push({key:'staff',group:'工作空间',label:'账号与操作记录',href:'staff.html',icon:'user',description:'管理员工账号、修改个人密码，并追踪内容上传、修改和发布。'});
 const paths = {
  dialogue:'M4 4h16v12H9l-5 4V4Z M8 8h8 M8 12h5',
  create:'m14 5 5 5 M4 20l5-1L20 8a2 2 0 0 0-5-5L4 14v6Z',
  user:'M16 20v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2 M9 10a4 4 0 1 0 0-8 4 4 0 0 0 0 8 M17 4a4 4 0 0 1 0 8 M22 20v-2a4 4 0 0 0-3-3.87',
  publish:'M4 15v5h16v-5 M12 16V3 M7 8l5-5 5 5',
  book:'M12 5v15 M3 3h5a4 4 0 0 1 4 2 4 4 0 0 1 4-2h5v15h-5a4 4 0 0 0-4 2 4 4 0 0 0-4-2H3V3Z',
  music:'M9 18V5l12-2v13 M9 8l12-2 M9 18a3 3 0 1 1-3-3c1.66 0 3 .5 3 3Z M21 16a3 3 0 1 1-3-3c1.66 0 3 .5 3 3Z',
  sliders:'M4 21v-7 M4 10V3 M12 21v-9 M12 8V3 M20 21v-5 M20 12V3 M1 10h6 M9 8h6 M17 16h6',
  device:'M8 3h8 M12 3v3 M5 6h14v14H5V6Z M8 10h1 M15 10h1 M9 16h6 M2 10v6 M22 10v6',
  menu:'M4 6h16 M4 12h16 M4 18h16', close:'m6 6 12 12 M6 18 18 6',
 };
 const icon = name => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${paths[name]}"/></svg>`;
 const file = location.pathname.split('/').pop() || 'index.html';
 const isEditor = file === 'index.html';
 const fileKeys = {'motion-lab.html':'lab','content-motion.html':'releases','user-create.html':'user','audiobooks.html':'audiobooks','music-library.html':'music','custom-styles.html':'styles','servo-debug.html':'servo','staff.html':'staff'};
 const host = document.querySelector('[data-studio-shell]');
 if (!host) return;
 const model = host.querySelector('#modelStatus');
 let logout = host.querySelector('#logout');
 document.body.classList.add('studio-app');
 document.body.dataset.studioPage = isEditor ? 'editor' : fileKeys[file];
 host.className = 'studio-topbar';
 host.innerHTML = `<a class="studio-skip" href="#studio-content">跳至主要内容</a>
  <button class="studio-menu text-button" type="button" aria-label="打开导航菜单" aria-expanded="false" aria-controls="studio-navigation">${icon('menu')}</button>
  <a class="studio-brand" href="./#editor"><span class="studio-logo">${icon('device')}</span><span>玩具剧场<small>内容工作台</small></span></a>
  <div class="studio-topbar-divider"></div><span class="studio-platform">内容管理平台</span>
  <div class="studio-account"><span class="studio-model"></span><span class="studio-account-label">工作空间</span></div>`;
 if (model) host.querySelector('.studio-model').append(model);
 if (!logout) {
  logout = document.createElement('button');
  logout.type = 'button'; logout.className = 'text-button'; logout.textContent = '退出登录';
  logout.addEventListener('click', async () => {
   const leave = new Event('beforeunload', {cancelable:true});
   if (!window.dispatchEvent(leave) && !confirm('当前有未保存的内容，确定退出登录？')) return;
   logout.disabled = true;
   try {
    const r = await fetch('api/logout', {method:'POST', headers:{'Content-Type':'application/json','X-Studio-Request':'1'}, body:'{}'});
    if (!r.ok) throw Error('退出失败，请重试');
    location.reload();
   } catch (e) { alert(e.message); logout.disabled = false; }
  });
 }
 host.querySelector('.studio-account').append(logout);
 const sidebar = document.createElement('aside');
 sidebar.className = 'studio-sidebar'; sidebar.id = 'studio-navigation';
 sidebar.innerHTML = '<div class="studio-nav-heading">工作台导航</div><nav aria-label="主导航"></nav><div class="studio-sidebar-footer"><strong>玩具剧场</strong><span>内容创作 · 管理 · 交付</span></div>';
 const nav = sidebar.querySelector('nav');
 for (const group of [...new Set(pages.map(p=>p.group))]) {
  const section = document.createElement('div'); section.className = 'studio-nav-group';
  const heading = document.createElement('p'); heading.className = 'studio-nav-label'; heading.textContent = group; section.append(heading);
  for (const page of pages.filter(p=>p.group===group)) {
   const link = document.createElement(isEditor && page.id ? 'button' : 'a');
   if (link.tagName === 'BUTTON') { link.type = 'button'; link.id = page.id; }
   else link.href = page.href;
   link.className = 'studio-nav-link'+(link.tagName==='BUTTON'?' text-button':''); link.dataset.page = page.key;
   link.innerHTML = icon(page.icon)+`<span>${page.label}</span>`;
   section.append(link);
  }
  nav.append(section);
 }
 const backdrop = document.createElement('button');
 backdrop.type = 'button'; backdrop.className = 'studio-backdrop text-button'; backdrop.tabIndex = -1; backdrop.setAttribute('aria-label','关闭导航菜单');
 const frame = document.createElement('div'); frame.className = 'studio-frame'; frame.id = 'studio-content'; frame.tabIndex = -1;
 frame.innerHTML = '<div class="studio-page-heading"><div class="studio-breadcrumb" aria-label="当前位置"><span id="studio-group"></span><span aria-hidden="true">/</span><span id="studio-current"></span></div><h1 id="studio-title"></h1><p id="studio-description"></p></div>';
 const main = document.querySelector('main');
 main.before(frame); frame.append(main);
 const loginPanel = document.getElementById('loginPanel');
 if(loginPanel) frame.append(loginPanel);
 host.after(sidebar,backdrop);
 const menu = host.querySelector('.studio-menu');
 function closeMenu(restoreFocus = false) {
  document.body.classList.remove('studio-nav-open'); menu.setAttribute('aria-expanded','false'); menu.setAttribute('aria-label','打开导航菜单');
  if (restoreFocus) menu.focus();
 }
 menu.addEventListener('click', () => {
  const open = document.body.classList.toggle('studio-nav-open');
  menu.setAttribute('aria-expanded',String(open)); menu.setAttribute('aria-label',open?'关闭导航菜单':'打开导航菜单');
  if(open) sidebar.querySelector('.studio-nav-link').focus();
 });
 backdrop.addEventListener('click',()=>closeMenu(true));
 sidebar.addEventListener('click',e=>{if(e.target.closest('.studio-nav-link'))closeMenu();});
 document.addEventListener('keydown',e=>{
  if (!document.body.classList.contains('studio-nav-open')) return;
  if (e.key==='Escape') closeMenu(true);
  if (e.key==='Tab') {
   const targets=[menu,...sidebar.querySelectorAll('a,button')];
   const current = targets.indexOf(document.activeElement);
   const next = (current + (e.shiftKey ? -1 : 1) + targets.length) % targets.length;
   e.preventDefault(); targets[next].focus();
  }
 });
 const mobile = matchMedia('(max-width: 900px)'); mobile.addEventListener('change',()=>closeMenu());
 function sync() {
  let key = fileKeys[file] || 'editor';
  if(isEditor) {
   const current = nav.querySelector('.nav-current');
   key = current?.dataset.page || (['#custom','#releases'].includes(location.hash)?location.hash.slice(1):'editor');
  }
  const basePage = pages.find(p=>p.key===key) || pages[0];
  const page = file==='content-motion.html'?{...basePage,label:'动作轨道编辑',description:'在共享音频时间线上编辑单人或双人动作，保存草稿并发布新版本。'}:basePage;
  for (const item of nav.querySelectorAll('[data-page]')) {
   const active = item.dataset.page === page.key;
   if(item.classList.contains('is-active') !== active) item.classList.toggle('is-active',active);
   if(active) item.setAttribute('aria-current','page'); else item.removeAttribute('aria-current');
  }
  document.getElementById('studio-group').textContent = page.group;
  document.getElementById('studio-current').textContent = page.label;
  document.getElementById('studio-title').textContent = page.label;
  document.getElementById('studio-description').textContent = page.description;
  document.title = page.label+' · 玩具剧场';
 }
 if(isEditor) new MutationObserver(sync).observe(nav,{subtree:true,attributes:true,attributeFilter:['class']});
 // Active classes are changed only when needed, keeping observer updates finite.
 sync();
})();
