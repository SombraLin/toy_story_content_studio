'use strict';

const $ = id => document.getElementById(id);
let busy = false;
let allTracks = [];
let allDolls = [];
let editingDollsTrackId = null;

function dollLabel(doll) {
 return `${doll.icon ? doll.icon + ' ' : ''}${doll.short_name || doll.name || doll.doll_id}`;
}

function renderDollCheckboxes(container, selectedIds) {
 const selected = new Set(selectedIds);
 container.replaceChildren();
 for (const doll of allDolls) {
  const chip = node('label', undefined, 'ml-doll-chip');
  const cb = document.createElement('input');
  cb.type = 'checkbox';
  cb.value = doll.doll_id;
  cb.checked = selected.has(doll.doll_id);
  chip.append(cb, document.createTextNode(dollLabel(doll)));
  container.append(chip);
 }
}

function readCheckedDolls(container) {
 return Array.from(container.querySelectorAll('input[type="checkbox"]:checked')).map(el => el.value);
}

function syncDollControls() {
 const uploadBox = $('uploadDolls');
 const current = uploadBox.children.length ? readCheckedDolls(uploadBox) : allDolls.map(d => d.doll_id);
 renderDollCheckboxes(uploadBox, current);

 const filter = $('dollFilter');
 const prevFilter = filter.value;
 filter.replaceChildren();
 const allOpt = document.createElement('option');
 allOpt.value = '';
 allOpt.textContent = '全部玩偶';
 filter.append(allOpt);
 for (const doll of allDolls) {
  const opt = document.createElement('option');
  opt.value = doll.doll_id;
  opt.textContent = dollLabel(doll);
  filter.append(opt);
 }
 filter.value = allDolls.some(d => d.doll_id === prevFilter) ? prevFilter : '';
}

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
 const dollFilter = $('dollFilter').value;
 const list = allTracks.filter(t => {
  if (q && !(t.title || '').toLowerCase().includes(q) && !(t.filename || '').toLowerCase().includes(q)) return false;
  if (dollFilter && !(t.doll_ids || []).includes(dollFilter)) return false;
  return true;
 });
 const root = $('tracks');
 root.replaceChildren();
 $('trackCount').textContent = `${allTracks.length} 首`;
 $('trackCount').hidden = false;

 if (!list.length) {
  root.append(node('p', allTracks.length ? '没有匹配的音乐' : '音乐库暂时为空，请先上传音乐', 'panel micro'));
  return;
 }

 const dollMap = new Map(allDolls.map(d => [d.doll_id, d]));

 for (const track of list) {
  const card = node('article', undefined, 'panel ml-card');
  const head = node('div', undefined, 'ml-card-head');
  const info = node('div');
  info.append(node('h3', track.title, 'ml-card-title'));
  info.append(node('p', `${formatDuration(track.duration_ms)} · ${formatSize(track.bytes)} · ${formatTime(track.created)}`, 'ml-card-meta'));

  const dollTags = node('div', undefined, 'ml-card-dolls');
  const trackDolls = track.doll_ids || [];
  if (allDolls.length && trackDolls.length >= allDolls.length) {
   dollTags.append(node('span', `适配：全部玩偶 (${allDolls.length})`, 'ml-doll-tag'));
  } else {
   for (const did of trackDolls) {
    const doll = dollMap.get(did);
    dollTags.append(node('span', doll ? dollLabel(doll) : did, 'ml-doll-tag'));
   }
  }
  info.append(dollTags);

  const actions = node('div', undefined, 'ml-card-actions');
  const dollsBtn = node('button', '适配玩偶', 'button secondary');
  dollsBtn.type = 'button';
  dollsBtn.disabled = busy;
  dollsBtn.onclick = () => {
   editingDollsTrackId = editingDollsTrackId === track.id ? null : track.id;
   renderTracks();
  };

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

  actions.append(dollsBtn, renameBtn, delBtn);
  head.append(info, actions);

  const audio = node('audio');
  audio.controls = true;
  audio.preload = 'none';
  audio.src = track.audio_url;

  card.append(head);
  if (editingDollsTrackId === track.id) {
   const editor = node('div', undefined, 'ml-doll-editor');
   const box = node('div', undefined, 'ml-doll-list');
   renderDollCheckboxes(box, trackDolls);
   const edActions = node('div', undefined, 'ml-card-actions');
   const allBtn = node('button', '全选', 'button secondary');
   allBtn.type = 'button';
   allBtn.onclick = () => renderDollCheckboxes(box, allDolls.map(d => d.doll_id));
   const saveBtn = node('button', '保存适配玩偶', 'button primary');
   saveBtn.type = 'button';
   saveBtn.disabled = busy;
   saveBtn.onclick = async () => {
    const picked = readCheckedDolls(box);
    if (!picked.length) {
     $('message').textContent = '请至少选择一个适配玩偶';
     return;
    }
    busy = true;
    $('message').textContent = '正在更新适配玩偶…';
    try {
     await api('api/music-library/dolls', { id: track.id, doll_ids: picked });
     editingDollsTrackId = null;
     $('message').textContent = `已更新「${track.title}」的适配玩偶`;
     await refresh();
    } catch (e) {
     $('message').textContent = e.message;
    } finally {
     busy = false;
     renderTracks();
    }
   };
   const cancelBtn = node('button', '取消', 'button secondary');
   cancelBtn.type = 'button';
   cancelBtn.onclick = () => {
    editingDollsTrackId = null;
    renderTracks();
   };
   edActions.append(saveBtn, allBtn, cancelBtn);
   editor.append(box, edActions);
   card.append(editor);
  }
  card.append(audio);
  root.append(card);
 }
}

async function refresh() {
 try {
  const data = await api('api/music-library');
  $('login').hidden = true;
  $('workspace').hidden = false;
  $('logout').hidden = false;
  allDolls = data.dolls || [];
  allTracks = data.tracks || [];
  syncDollControls();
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
 const selectedDolls = readCheckedDolls($('uploadDolls'));
 if (!selectedDolls.length) {
  $('message').textContent = '请至少选择一个适配玩偶';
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
   const params = new URLSearchParams({ title, filename: file.name, doll_ids: selectedDolls.join(',') });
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
  await window.StudioLogin.login();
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

$('selectAllDolls').onclick = () => renderDollCheckboxes($('uploadDolls'), allDolls.map(d => d.doll_id));
$('clearAllDolls').onclick = () => renderDollCheckboxes($('uploadDolls'), []);
$('refresh').onclick = refresh;
$('search').oninput = renderTracks;
$('dollFilter').onchange = renderTracks;
refresh();
