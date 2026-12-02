'use strict';

const $ = id => document.getElementById(id);
let busy = false;
let allTracks = [];

function node(tag, text, cls) {
 const el = document.createElement(tag);
 if (text !== undefined) el.textContent = text;
 if (cls) el.className = cls;
 return el;
}

function formatDuration(ms) {
 const total = Math.max(0, Math.round((ms || 0) / 1000));
 const m = Math.floor(total / 60);
 const s = total % 60;
 return `${m}:${String(s).padStart(2, '0')}`;
}

function formatSize(bytes) {
 if (!bytes) return '0 B';
 if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
 return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function formatTime(ts) {
 if (!ts) return '';
 try {
  return new Date(ts * 1000).toLocaleString('zh-CN', { hour12: false });
 } catch {
  return '';
 }
}

async function api(path, data) {
 const r = await fetch(path, {
  method: data === undefined ? 'GET' : 'POST',
  headers: { 'Content-Type': 'application/json', 'X-Studio-Request': '1' },
  body: data === undefined ? undefined : JSON.stringify(data),
 });
 const d = await r.json();
 if (!r.ok) {
  const err = typeof d.error === 'string' ? d.error : d.error?.message || '请求失败';
  const e = new Error(err);
  e.status = r.status;
  throw e;
 }
 return d;
}

function renderTracks() {
 const q = ($('search').value || '').trim().toLowerCase();
 const list = q ? allTracks.filter(t => (t.title || '').toLowerCase().includes(q) || (t.filename || '').toLowerCase().includes(q)) : allTracks;
 const root = $('tracks');
 root.replaceChildren();
 $('trackCount').textContent = `${allTracks.length} 首`;
 $('trackCount').hidden = false;

 if (!list.length) {
  root.append(node('p', allTracks.length ? '没有匹配的音乐' : '音乐库暂时为空，请先上传音乐', 'panel micro'));
  return;
 }

 for (const track of list) {
  const card = node('article', undefined, 'panel ml-card');
  const head = node('div', undefined, 'ml-card-head');
  const info = node('div');
  info.append(node('h3', track.title, 'ml-card-title'));
  info.append(node('p', `${formatDuration(track.duration_ms)} · ${formatSize(track.bytes)} · ${formatTime(track.created)}`, 'ml-card-meta'));

  const actions = node('div', undefined, 'ml-card-actions');
  const renameBtn = node('button', '重命名', 'button secondary');
  renameBtn.type = 'button';
  renameBtn.disabled = busy;
  renameBtn.onclick = async () => {
   const nextTitle = window.prompt('请输入新的音乐名称（1～100 字）：', track.title);
   if (nextTitle === null) return;
   const trimmed = nextTitle.trim();
   if (!trimmed) {
    $('message').textContent = '音乐名称不能为空';
    return;
   }
   busy = true;
   $('message').textContent = '正在重命名…';
   try {
    await api('api/music-library/rename', { id: track.id, title: trimmed });
    $('message').textContent = `已重命名为「${trimmed}」`;
    await refresh();
   } catch (e) {
    $('message').textContent = e.message;
   } finally {
    busy = false;
   }
  };

  const delBtn = node('button', '删除', 'button secondary ml-danger');
  delBtn.type = 'button';
  delBtn.disabled = busy;
  delBtn.onclick = async () => {
   if (!window.confirm(`确定从音乐库删除「${track.title}」吗？\n删除后 APP 端将不再展示此曲目，不影响已生成的历史舞蹈。`)) return;
   busy = true;
   $('message').textContent = '正在删除…';
   try {
    await api('api/music-library/delete', { id: track.id });
    $('message').textContent = `已删除「${track.title}」`;
    await refresh();
   } catch (e) {
    $('message').textContent = e.message;
   } finally {
    busy = false;
   }
  };

  actions.append(renameBtn, delBtn);
  head.append(info, actions);

  const audio = node('audio');
  audio.controls = true;
  audio.preload = 'none';
  audio.src = track.audio_url;

  card.append(head, audio);
  root.append(card);
 }
}

async function refresh() {
 try {
  const data = await api('api/music-library');
  $('login').hidden = true;
  $('workspace').hidden = false;
  $('logout').hidden = false;
  allTracks = data.tracks || [];
  renderTracks();
 } catch (e) {
  if (e.status === 401) {
   $('login').hidden = false;
   $('workspace').hidden = true;
   $('logout').hidden = true;
   $('trackCount').hidden = true;
  } else {
   $('message').textContent = e.message;
  }
 }
}

$('upload').onclick = async () => {
 const fileList = Array.from($('files').files || []);
 if (!fileList.length) {
  $('message').textContent = '请先选择至少一个音频文件';
  return;
 }
 const customTitle = ($('title').value || '').trim();
 busy = true;
 $('upload').disabled = true;
 let okCount = 0;
 const errors = [];
 try {
  for (let i = 0; i < fileList.length; i++) {
   const file = fileList[i];
   const title = fileList.length === 1 && customTitle ? customTitle : file.name.replace(/\.[^.]+$/, '');
   $('message').textContent = `正在上传并转码 (${i + 1}/${fileList.length})：${file.name}…`;
   const params = new URLSearchParams({ title, filename: file.name });
   const r = await fetch(`api/music-library/upload?${params.toString()}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/octet-stream', 'X-Studio-Request': '1' },
    body: file,
   });
   const d = await r.json();
   if (!r.ok) {
    errors.push(`${file.name}：${d.error || '上传失败'}`);
   } else {
    okCount++;
   }
  }
  $('files').value = '';
  $('title').value = '';
  if (errors.length) {
   $('message').textContent = `成功 ${okCount} 首，失败 ${errors.length} 首：${errors.join('；')}`;
  } else {
   $('message').textContent = `已成功添加 ${okCount} 首音乐到音乐库`;
  }
 } catch (e) {
  $('message').textContent = e.message;
 } finally {
  busy = false;
  $('upload').disabled = false;
  await refresh();
 }
};

$('loginForm').onsubmit = async e => {
 e.preventDefault();
 try {
  await api('api/login', { code: $('code').value });
  $('code').value = '';
  $('message').textContent = '';
  await refresh();
 } catch (err) {
  $('message').textContent = err.message;
 }
};

$('logout').onclick = async () => {
 try { await api('api/logout', {}); } catch {}
 $('login').hidden = false;
 $('workspace').hidden = true;
 $('logout').hidden = true;
 $('trackCount').hidden = true;
};

$('refresh').onclick = refresh;
$('search').oninput = renderTracks;
refresh();
