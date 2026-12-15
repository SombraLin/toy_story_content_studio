'use strict';

(() => {
 const $ = id => document.getElementById(id);
 const el = (tag, text, cls) => {
  const n = document.createElement(tag);
  if (text !== undefined) n.textContent = text;
  if (cls) n.className = cls;
  return n;
 };

 async function bgmApi(path, data) {
  const r = await fetch(path, {
   method: data === undefined ? 'GET' : 'POST',
   headers: { 'Content-Type': 'application/json', 'X-Studio-Request': '1' },
   body: data === undefined ? undefined : JSON.stringify(data),
  });
  const d = await r.json();
  if (!r.ok) {
   const err = typeof d.error === 'string' ? d.error : d.error?.message || '请求失败';
   throw new Error(err);
  }
  return d;
 }

 function setStatus(text, isError = false) {
  const box = $('message');
  if (!box) return;
  box.textContent = text || '';
  box.classList.toggle('error', isError);
 }

 const state = { items: [], draft: null, busy: false, loaded: false };

 function setBusy(on) {
  state.busy = on;
  for (const id of ['bgmLlmPromptBtn', 'bgmGenerateBtn', 'bgmUploadBtn', 'bgmSaveBtn', 'bgmRefreshBtn']) {
   if ($(id)) $(id).disabled = on;
  }
 }

 async function loadBgm() {
  const data = await bgmApi('api/bgm-library');
  state.items = data.items || [];
  state.loaded = true;
  renderBgmList();
 }

 window.loadBgmLibrary = () => {
  if (!state.loaded) loadBgm().catch(e => setStatus(e.message, true));
 };

 function renderBgmList() {
  const root = $('bgmList');
  if (!root) return;
  const q = ($('bgmSearch')?.value || '').trim().toLowerCase();
  const list = state.items.filter(it => {
   if (!q) return true;
   return `${it.name || ''} ${it.mood || ''}`.toLowerCase().includes(q);
  });
  root.replaceChildren();
  if (!list.length) {
   root.append(el('p', state.items.length ? '没有匹配的背景乐' : '背景乐库为空。', 'panel micro'));
   return;
  }
  for (const item of list) {
   const card = el('article', undefined, 'panel ml-card');
   const head = el('div', undefined, 'ml-card-head');
   const info = el('div');
   const title = el('h3', item.name, 'ml-card-title');
   const dur = ((item.duration_ms || 0) / 1000).toFixed(1);
   const badge = item.is_builtin ? el('span', '系统内置', 'ml-doll-tag') : el('span', '30s 循环垫乐', 'sfx-preset-done');
   const meta = el('p', `时长 ${dur} 秒 · ${(item.bytes / 1024).toFixed(1)} KB${item.mood ? ' · ' + item.mood : ''}`, 'ml-card-meta');
   info.append(title, badge, meta);

   const actions = el('div', undefined, 'ml-card-actions');
   const editBtn = el('button', '改名/场景', 'button secondary');
   editBtn.type = 'button';
   editBtn.onclick = async () => {
    const newName = prompt('请输入背景乐名称：', item.name);
    if (newName === null) return;
    const newMood = prompt('请输入适用场景描述（供 LLM 自动匹配）：', item.mood || '');
    if (newMood === null) return;
    setBusy(true);
    try {
     await bgmApi('api/bgm-library/update', { id: item.id, name: newName.trim(), mood: newMood.trim() });
     setStatus(`已更新背景乐「${newName.trim()}」`);
     await loadBgm();
    } catch (e) { setStatus(e.message, true); }
    finally { setBusy(false); }
   };
   actions.append(editBtn);

   if (!item.is_builtin) {
    const delBtn = el('button', '删除', 'button secondary');
    delBtn.type = 'button';
    delBtn.onclick = async () => {
     if (!confirm(`确定删除背景乐「${item.name}」？`)) return;
     setBusy(true);
     try {
      await bgmApi('api/bgm-library/delete', { id: item.id });
      setStatus(`已删除背景乐「${item.name}」`);
      await loadBgm();
     } catch (e) { setStatus(e.message, true); }
     finally { setBusy(false); }
    };
    actions.append(delBtn);
   }

   head.append(info, actions);
   const audio = el('audio');
   audio.controls = true;
   audio.loop = true;
   audio.preload = 'none';
   audio.src = `${item.audio_url}?t=${Date.now()}`;
   card.append(head, audio);
   if (item.prompt) {
    const det = el('details');
    det.append(el('summary', '查看生成 Prompt'), el('pre', item.prompt, 'micro'));
    card.append(det);
   }
   root.append(card);
  }
 }

 $('bgmSearch')?.addEventListener('input', renderBgmList);
 $('bgmRefreshBtn')?.addEventListener('click', () => loadBgm().catch(e => setStatus(e.message, true)));

 $('bgmLlmPromptBtn')?.addEventListener('click', async () => {
  const desc = ($('bgmNaturalInput')?.value || '').trim();
  if (!desc) return setStatus('请先输入背景乐风格描述', true);
  setBusy(true);
  setStatus('正在调用大模型生成 30 秒循环背景乐 Prompt…');
  try {
   const res = await bgmApi('api/bgm-library/llm-prompt', { description: desc });
   $('bgmPromptInput').value = res.prompt || '';
   if (res.name) $('bgmNameInput').value = res.name;
   if (res.mood) $('bgmMoodInput').value = res.mood;
   setStatus('已生成 30 秒循环背景乐 Prompt，可直接点击「调用火山 1.5 生成 30s 背景乐」。');
  } catch (e) { setStatus(e.message, true); }
  finally { setBusy(false); }
 });

 $('bgmGenerateBtn')?.addEventListener('click', async () => {
  const promptText = ($('bgmPromptInput')?.value || '').trim();
  if (!promptText) return setStatus('请先填写或生成背景乐 Prompt', true);
  setBusy(true);
  setStatus('正在调用火山 Seed-Audio 1.5 生成 30 秒背景乐，约需 15～30 秒…');
  try {
   const res = await bgmApi('api/bgm-library/generate', { prompt: promptText });
   state.draft = res;
   $('bgmDraftBox').hidden = false;
   $('bgmDraftDuration').textContent = `时长 ${(res.duration_ms / 1000).toFixed(1)} 秒（循环试听已开启）`;
   const audio = $('bgmDraftAudio');
   audio.loop = true;
   audio.src = res.audio_url;
   setStatus('背景乐生成成功，请循环试听，确认后填写名称和场景描述保存入库。');
  } catch (e) { setStatus(e.message, true); }
  finally { setBusy(false); }
 });

 $('bgmUploadBtn')?.addEventListener('click', () => {
  if (state.busy) return;
  $('bgmUploadFile').value = '';
  $('bgmUploadFile').click();
 });

 $('bgmUploadFile')?.addEventListener('change', async () => {
  const file = $('bgmUploadFile').files?.[0];
  if (!file) return;
  if (file.size > 32 * 1024 * 1024) return setStatus('背景乐文件不能超过 32 MB', true);
  setBusy(true);
  setStatus(`正在上传并均衡「${file.name}」…`);
  try {
   const r = await fetch(`api/bgm-library/upload?filename=${encodeURIComponent(file.name)}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/octet-stream', 'X-Studio-Request': '1' },
    body: file,
   });
   const res = await r.json();
   if (!r.ok) throw new Error(typeof res.error === 'string' ? res.error : res.error?.message || '上传失败');
   state.draft = res;
   $('bgmDraftBox').hidden = false;
   $('bgmDraftDuration').textContent = `时长 ${(res.duration_ms / 1000).toFixed(1)} 秒（手动上传）`;
   const audio = $('bgmDraftAudio');
   audio.loop = true;
   audio.src = res.audio_url;
   if (!$('bgmNameInput').value.trim()) $('bgmNameInput').value = res.name || file.name.replace(/\.[^.]+$/, '');
   setStatus('背景乐上传成功，请试听并填写名称与适用场景后保存。');
  } catch (e) { setStatus(e.message, true); }
  finally {
   setBusy(false);
   $('bgmUploadFile').value = '';
  }
 });

 $('bgmSaveBtn')?.addEventListener('click', async () => {
  if (!state.draft?.draft_id) return setStatus('请先生成或上传背景乐后再保存', true);
  const name = ($('bgmNameInput')?.value || '').trim();
  const mood = ($('bgmMoodInput')?.value || '').trim();
  if (!name) return setStatus('请填写背景乐名称', true);
  setBusy(true);
  try {
   const res = await bgmApi('api/bgm-library/save', {
    draft_id: state.draft.draft_id,
    name,
    mood,
    prompt: state.draft.prompt || $('bgmPromptInput')?.value || '',
   });
   state.draft = null;
   $('bgmDraftBox').hidden = true;
   $('bgmDraftAudio').pause?.();
   $('bgmNameInput').value = '';
   $('bgmMoodInput').value = '';
   setStatus(`已保存背景乐「${res.item.name}」，APP 端 LLM 创作将自动纳入匹配范围。`);
   await loadBgm();
  } catch (e) { setStatus(e.message, true); }
  finally { setBusy(false); }
 });
})();
