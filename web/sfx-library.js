'use strict';

(() => {
 const $ = id => document.getElementById(id);
 const el = (tag, text, cls) => {
  const n = document.createElement(tag);
  if (text !== undefined) n.textContent = text;
  if (cls) n.className = cls;
  return n;
 };

 async function sfxApi(path, data) {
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

 const state = {
  items: [],
  dolls: [],
  catalogCategories: [],
  catalogItems: [],
  selectedPresetTag: '',
  presetPanelOpen: false,
  editingDollsId: null,
  draft: null, // { draft_id, audio_url, duration_ms, prompt }
  trimTarget: null, // { id, isDraft, audioUrl, durationMs, peaks }
  busy: false,
  loaded: false,
 };

 function dollLabel(doll) {
  return `${doll.icon ? doll.icon + ' ' : ''}${doll.short_name || doll.name || doll.doll_id}`;
 }

 function renderDollCheckboxes(container, selectedIds) {
  if (!container) return;
  const selected = new Set(selectedIds);
  container.replaceChildren();
  for (const doll of state.dolls) {
   const chip = el('label', undefined, 'ml-doll-chip');
   const cb = document.createElement('input');
   cb.type = 'checkbox';
   cb.value = doll.doll_id;
   cb.checked = selected.has(doll.doll_id);
   chip.append(cb, document.createTextNode(dollLabel(doll)));
   container.append(chip);
  }
 }

 function readCheckedDolls(container) {
  return Array.from(container.querySelectorAll('input[type="checkbox"]:checked')).map(n => n.value);
 }

 function syncSfxDollControls() {
  const saveBox = $('sfxSaveDolls');
  if (saveBox) {
   const current = saveBox.children.length ? readCheckedDolls(saveBox) : state.dolls.map(d => d.doll_id);
   renderDollCheckboxes(saveBox, current);
  }
  const filter = $('sfxDollFilter');
  if (filter) {
   const prev = filter.value;
   filter.replaceChildren();
   const allOpt = document.createElement('option');
   allOpt.value = '';
   allOpt.textContent = '全部玩偶';
   filter.append(allOpt);
   for (const doll of state.dolls) {
    const opt = document.createElement('option');
    opt.value = doll.doll_id;
    opt.textContent = dollLabel(doll);
    filter.append(opt);
   }
   filter.value = state.dolls.some(d => d.doll_id === prev) ? prev : '';
  }
 }

 function setBusy(on) {
  state.busy = on;
  for (const id of ['sfxLlmPromptBtn', 'sfxGenerateBtn', 'sfxUploadBtn', 'sfxTrimDraftBtn', 'sfxSaveBtn', 'sfxRefreshBtn', 'sfxTrimApply']) {
   if ($(id)) $(id).disabled = on;
  }
 }

 function switchTab(tab) {
  const isMusic = tab === 'music';
  const isSfx = tab === 'sfx';
  const isBgm = tab === 'bgm';
  $('tabMusic')?.classList.toggle('active', isMusic);
  $('tabSfx')?.classList.toggle('active', isSfx);
  $('tabBgm')?.classList.toggle('active', isBgm);
  $('tabMusic')?.setAttribute('aria-selected', String(isMusic));
  $('tabSfx')?.setAttribute('aria-selected', String(isSfx));
  $('tabBgm')?.setAttribute('aria-selected', String(isBgm));
  if ($('musicPane')) $('musicPane').hidden = !isMusic;
  if ($('sfxPane')) $('sfxPane').hidden = !isSfx;
  if ($('bgmPane')) $('bgmPane').hidden = !isBgm;
  if (isSfx && !state.loaded) {
   loadSfx().catch(e => setStatus(e.message, true));
  }
  if (isBgm && typeof window.loadBgmLibrary === 'function') {
   window.loadBgmLibrary();
  }
 }

 $('tabMusic')?.addEventListener('click', () => switchTab('music'));
 $('tabSfx')?.addEventListener('click', () => switchTab('sfx'));
 $('tabBgm')?.addEventListener('click', () => switchTab('bgm'));

 async function loadSfx() {
  const [data, catalog] = await Promise.all([
   sfxApi('api/sfx-library'),
   sfxApi('api/sfx-library/prompt-catalog').catch(() => ({ categories: [], items: [] })),
  ]);
  state.items = data.items || [];
  state.dolls = data.dolls || [];
  state.catalogCategories = catalog.categories || [];
  state.catalogItems = catalog.items || [];
  state.loaded = true;
  syncSfxDollControls();
  syncPresetControls();
  renderSfxList();
 }

 function existingTagSet() {
  return new Set(state.items.map(it => it.tag));
 }

 function togglePresetPanel(force) {
  const panel = $('sfxPresetPanel');
  const btn = $('sfxPresetToggleBtn');
  if (!panel || !btn) return;
  state.presetPanelOpen = typeof force === 'boolean' ? force : !state.presetPanelOpen;
  panel.hidden = !state.presetPanelOpen;
  btn.setAttribute('aria-expanded', String(state.presetPanelOpen));
  btn.textContent = state.presetPanelOpen ? '收起列表 ▴' : '展开列表 ▾';
 }

 function syncPresetControls() {
  const catSelect = $('sfxPresetCategory');
  const stats = $('sfxPresetStats');
  const existing = existingTagSet();
  const total = state.catalogItems.length;
  const savedCount = state.catalogItems.filter(it => existing.has(it.tag) || it.already_in_library).length;
  const remainCount = Math.max(0, total - savedCount);
  if (stats) {
   stats.textContent = total
    ? `共 ${total} 种预设 · 待生成 ${remainCount} 种 · 已入库 ${savedCount} 种`
    : '暂无预设库';
  }
  if (catSelect) {
   const prev = catSelect.value;
   catSelect.replaceChildren();
   const allOpt = document.createElement('option');
   allOpt.value = '';
   allOpt.textContent = `全部分类（${total}）`;
   catSelect.append(allOpt);
   for (const cat of state.catalogCategories) {
    const cnt = state.catalogItems.filter(it => it.category === cat.category).length;
    const opt = document.createElement('option');
    opt.value = cat.category;
    opt.textContent = `${cat.label}（${cnt}）`;
    catSelect.append(opt);
   }
   catSelect.value = state.catalogCategories.some(c => c.category === prev) ? prev : '';
  }
  renderPresetOptions();
 }

 function filteredPresets() {
  const cat = $('sfxPresetCategory')?.value || '';
  const q = ($('sfxPresetSearch')?.value || '').trim().toLowerCase();
  const onlyNew = Boolean($('sfxPresetOnlyNew')?.checked);
  const existing = existingTagSet();
  return state.catalogItems.filter(it => {
   const inLib = existing.has(it.tag) || Boolean(it.already_in_library);
   if (cat && it.category !== cat) return false;
   if (onlyNew && inLib) return false;
   if (q) {
    const hay = `${it.title || ''} ${it.tag || ''} ${it.use_cases || ''} ${it.category_label || ''}`.toLowerCase();
    if (!hay.includes(q)) return false;
   }
   return true;
  });
 }

 function renderPresetPicked() {
  const box = $('sfxPresetPicked');
  if (!box) return;
  const preset = state.catalogItems.find(it => it.tag === state.selectedPresetTag);
  if (!preset) {
   box.hidden = true;
   box.replaceChildren();
   return;
  }
  const inLib = existingTagSet().has(preset.tag) || Boolean(preset.already_in_library);
  box.hidden = false;
  box.replaceChildren();
  const textWrap = el('div');
  textWrap.append(
   el('strong', `已选预设：${preset.title} `),
   el('span', `[sfx:${preset.tag}]`, 'sfx-tag-pill'),
   document.createTextNode(` · ${preset.duration_s}s · 适用：${preset.use_cases}`),
  );
  if (inLib) {
   textWrap.append(document.createTextNode(' '), el('span', '✓ 音效库已有同名标签', 'sfx-preset-done'));
  }
  const clearBtn = el('button', '清除选择', 'text-button');
  clearBtn.type = 'button';
  clearBtn.onclick = () => {
   state.selectedPresetTag = '';
   if ($('sfxPresetSelect')) $('sfxPresetSelect').value = '';
   renderPresetOptions();
  };
  box.append(textWrap, clearBtn);
 }

 function applyPreset(tag, { closePanel = false } = {}) {
  const preset = state.catalogItems.find(it => it.tag === tag);
  if (!preset) {
   state.selectedPresetTag = '';
   renderPresetPicked();
   return;
  }
  state.selectedPresetTag = preset.tag;
  if ($('sfxPromptInput')) $('sfxPromptInput').value = preset.prompt || '';
  if ($('sfxTitleInput')) $('sfxTitleInput').value = preset.title || '';
  if ($('sfxTagInput')) $('sfxTagInput').value = preset.tag || '';
  if ($('sfxNaturalInput')) $('sfxNaturalInput').value = `${preset.title}（${preset.use_cases}）`;
  if ($('sfxPresetSelect')) $('sfxPresetSelect').value = preset.tag;
  if (closePanel && state.presetPanelOpen) togglePresetPanel(false);
  renderPresetOptions();
  const inLib = existingTagSet().has(preset.tag) || Boolean(preset.already_in_library);
  setStatus(
   inLib
    ? `已填入预设「${preset.title}」([sfx:${preset.tag}])；该标签已在音效库中，若重新生成保存请换个标签或先删除旧音效。`
    : `已填入预设「${preset.title}」([sfx:${preset.tag}])，确认或微调 Prompt 后点击「调用火山 1.5 生成音效」即可试听。`
  );
 }

 function renderPresetOptions() {
  const select = $('sfxPresetSelect');
  const listRoot = $('sfxPresetList');
  const existing = existingTagSet();
  const list = filteredPresets();

  if (select) {
   select.replaceChildren();
   const placeholder = document.createElement('option');
   placeholder.value = '';
   placeholder.textContent = list.length
    ? `— 下拉选择预设音效（当前匹配 ${list.length} 种）—`
    : '— 当前筛选条件下无匹配预设 —';
   select.append(placeholder);

   const byCat = new Map();
   for (const it of list) {
    if (!byCat.has(it.category_label)) byCat.set(it.category_label, []);
    byCat.get(it.category_label).push(it);
   }
   for (const [catLabel, groupItems] of byCat.entries()) {
    const og = document.createElement('optgroup');
    og.label = `${catLabel}（${groupItems.length}）`;
    for (const it of groupItems) {
     const inLib = existing.has(it.tag) || Boolean(it.already_in_library);
     const opt = document.createElement('option');
     opt.value = it.tag;
     opt.textContent = `${inLib ? '✓ [已入库] ' : ''}${it.title} (${it.tag} · ${it.duration_s}s) — ${it.use_cases}`;
     og.append(opt);
    }
    select.append(og);
   }
   select.value = list.some(it => it.tag === state.selectedPresetTag) ? state.selectedPresetTag : '';
  }

  if (listRoot) {
   listRoot.replaceChildren();
   if (!list.length) {
    listRoot.append(el('p', '没有找到匹配的预设音效，请调整分类或搜索词。', 'micro'));
   } else {
    for (const it of list) {
     const inLib = existing.has(it.tag) || Boolean(it.already_in_library);
     const btn = el('button', undefined, `sfx-preset-item${state.selectedPresetTag === it.tag ? ' is-active' : ''}`);
     btn.type = 'button';
     btn.setAttribute('role', 'option');
     btn.setAttribute('aria-selected', String(state.selectedPresetTag === it.tag));
     const top = el('div', undefined, 'sfx-preset-item-top');
     top.append(el('span', it.title, 'sfx-preset-item-title'));
     if (inLib) top.append(el('span', '✓ 已入库', 'sfx-preset-done'));
     const sub = el('div', undefined, 'sfx-preset-item-sub');
     sub.append(el('span', `[sfx:${it.tag}]`, 'sfx-tag-pill'), el('span', `${it.duration_s}s · ${it.category_label}`));
     const use = el('div', `场景：${it.use_cases}`, 'sfx-preset-item-use');
     btn.append(top, sub, use);
     btn.onclick = () => applyPreset(it.tag, { closePanel: true });
     listRoot.append(btn);
    }
   }
  }

  renderPresetPicked();
 }

 function renderSfxList() {
  const root = $('sfxList');
  if (!root) return;
  const q = ($('sfxSearch')?.value || '').trim().toLowerCase();
  const dollFilter = $('sfxDollFilter')?.value || '';
  const list = state.items.filter(item => {
   if (q && !(item.title || '').toLowerCase().includes(q) && !(item.tag || '').toLowerCase().includes(q)) return false;
   if (dollFilter && !(item.doll_ids || []).includes(dollFilter)) return false;
   return true;
  });
  root.replaceChildren();
  if (!list.length) {
   root.append(el('p', state.items.length ? '没有匹配的音效' : '音效库暂时为空，请在上方生成或上传音效后保存入库。', 'panel micro'));
   return;
  }
  const dollMap = new Map(state.dolls.map(d => [d.doll_id, d]));
  for (const item of list) {
   const card = el('article', undefined, 'panel ml-card');
   const head = el('div', undefined, 'ml-card-head');
   const info = el('div');
   const title = el('h3', item.title, 'ml-card-title');
   const tagPill = el('span', `[sfx:${item.tag}]`, 'sfx-tag-pill');
   const roleLabels = { intro: '开幕', outro: '落幕', reaction: '反应', foley: '拟音' };
   const rolePill = el('span', roleLabels[item.role] || '拟音', 'ml-doll-tag');
   const tierPill = item.tier === 'core' ? el('span', '高频核心', 'sfx-preset-done') : null;
   const isPending = item.status === 'pending';
   const statusPill = isPending ? el('span', '待确认上架（AI 自动生成）', 'sfx-pending-pill') : null;
   const dur = ((item.duration_ms || 0) / 1000).toFixed(2);
   const meta = el('p', `时长 ${dur} 秒 · ${(item.bytes / 1024).toFixed(1)} KB`, 'ml-card-meta');
   const dollTags = el('div', undefined, 'ml-doll-tags');
   const ids = item.doll_ids || [];
   if (state.dolls.length && ids.length >= state.dolls.length) {
    dollTags.append(el('span', '全部玩偶', 'ml-doll-tag is-all'));
   } else {
    for (const did of ids) {
     const d = dollMap.get(did);
     dollTags.append(el('span', d ? dollLabel(d) : did, 'ml-doll-tag'));
    }
   }
   info.append(title, tagPill, document.createTextNode(' '), rolePill);
   if (tierPill) info.append(document.createTextNode(' '), tierPill);
   if (statusPill) info.append(document.createTextNode(' '), statusPill);
   info.append(meta, dollTags);

   const actions = el('div', undefined, 'ml-card-actions');
   if (isPending) {
    const approveBtn = el('button', '确认上架', 'button primary');
    approveBtn.type = 'button';
    approveBtn.onclick = async () => {
     setBusy(true);
     try {
      await sfxApi('api/sfx-library/approve', { id: item.id });
      setStatus(`已确认上架音效「${item.title}」([sfx:${item.tag}])，后续创作将自动复用。`);
      await loadSfx();
     } catch (e) { setStatus(e.message, true); }
     finally { setBusy(false); }
    };
    actions.append(approveBtn);
   }
   const dollsBtn = el('button', state.editingDollsId === item.id ? '收起玩偶' : '编辑玩偶', 'button secondary');
   dollsBtn.type = 'button';
   dollsBtn.onclick = () => {
    state.editingDollsId = state.editingDollsId === item.id ? null : item.id;
    renderSfxList();
   };
   const editBtn = el('button', '改名/标签', 'button secondary');
   editBtn.type = 'button';
   editBtn.onclick = async () => {
    const newTitle = prompt('请输入音效名称：', item.title);
    if (newTitle === null) return;
    const newTag = prompt('请输入绑定标签（对白中通过 @ 或 / 呼出插入 [sfx:标签]）：', item.tag);
    if (newTag === null) return;
    setBusy(true);
    try {
     await sfxApi('api/sfx-library/update', { id: item.id, title: newTitle.trim(), tag: newTag.trim() });
     setStatus(`已更新音效「${newTitle.trim()}」([sfx:${newTag.trim()}])`);
     await loadSfx();
    } catch (e) { setStatus(e.message, true); }
    finally { setBusy(false); }
   };

   const trimBtn = el('button', '裁剪音轨', 'button secondary');
   trimBtn.type = 'button';
   trimBtn.onclick = () => openTrimDialog(item.id, false, item.audio_url, item.duration_ms);

   const delBtn = el('button', '删除', 'button secondary');
   delBtn.type = 'button';
   delBtn.onclick = async () => {
    if (!confirm(`确定删除音效「${item.title}」([sfx:${item.tag}])？`)) return;
    setBusy(true);
    try {
     await sfxApi('api/sfx-library/delete', { id: item.id });
     setStatus(`已删除音效「${item.title}」`);
     await loadSfx();
    } catch (e) { setStatus(e.message, true); }
    finally { setBusy(false); }
   };

   actions.append(dollsBtn, editBtn, trimBtn, delBtn);
   head.append(info, actions);

   const audio = el('audio');
   audio.controls = true;
   audio.preload = 'none';
   audio.src = `${item.audio_url}?t=${Date.now()}`;

   card.append(head, audio);
   if (state.editingDollsId === item.id) {
    const editor = el('div', undefined, 'ml-doll-editor');
    const listBox = el('div', undefined, 'ml-doll-list');
    renderDollCheckboxes(listBox, item.doll_ids || state.dolls.map(d => d.doll_id));
    const bar = el('div', undefined, 'release-actions');
    const allB = el('button', '全选', 'text-button');
    allB.type = 'button';
    allB.onclick = () => listBox.querySelectorAll('input[type="checkbox"]').forEach(c => { c.checked = true; });
    const saveB = el('button', '保存适配玩偶', 'button primary');
    saveB.type = 'button';
    saveB.onclick = async () => {
     const chosen = readCheckedDolls(listBox);
     if (!chosen.length) return setStatus('请至少选择一个适配玩偶', true);
     setBusy(true);
     try {
      await sfxApi('api/sfx-library/dolls', { id: item.id, doll_ids: chosen });
      state.editingDollsId = null;
      setStatus(`已更新音效「${item.title}」的适配玩偶`);
      await loadSfx();
     } catch (e) { setStatus(e.message, true); }
     finally { setBusy(false); }
    };
    bar.append(allB, saveB);
    editor.append(listBox, bar);
    card.append(editor);
   }
   if (item.prompt) {
    const det = el('details');
    det.append(el('summary', '查看生成 Prompt'), el('pre', item.prompt, 'micro'));
    card.append(det);
   }
   root.append(card);
  }
 }

 $('sfxSearch')?.addEventListener('input', renderSfxList);
 $('sfxDollFilter')?.addEventListener('change', renderSfxList);
 $('sfxPresetCategory')?.addEventListener('change', renderPresetOptions);
 $('sfxPresetSearch')?.addEventListener('input', renderPresetOptions);
 $('sfxPresetOnlyNew')?.addEventListener('change', renderPresetOptions);
 $('sfxPresetToggleBtn')?.addEventListener('click', () => togglePresetPanel());
 $('sfxPresetSelect')?.addEventListener('change', e => {
  const tag = e.target.value || '';
  if (tag) applyPreset(tag, { closePanel: false });
 });
 $('sfxSelectAllDolls')?.addEventListener('click', () => {
  $('sfxSaveDolls')?.querySelectorAll('input[type="checkbox"]').forEach(c => { c.checked = true; });
 });
 $('sfxClearAllDolls')?.addEventListener('click', () => {
  $('sfxSaveDolls')?.querySelectorAll('input[type="checkbox"]').forEach(c => { c.checked = false; });
 });
 $('sfxRefreshBtn')?.addEventListener('click', () => loadSfx().catch(e => setStatus(e.message, true)));

 $('sfxLlmPromptBtn')?.addEventListener('click', async () => {
  const desc = ($('sfxNaturalInput').value || '').trim();
  if (!desc) return setStatus('请先输入自然语言描述', true);
  setBusy(true);
  setStatus('正在调用大模型生成标准火山 1.5 音效 Prompt…');
  try {
   const res = await sfxApi('api/sfx-library/llm-prompt', { description: desc });
   state.selectedPresetTag = '';
   renderPresetOptions();
   $('sfxPromptInput').value = res.prompt || '';
   if (res.title) $('sfxTitleInput').value = res.title;
   if (res.tag) $('sfxTagInput').value = res.tag;
   setStatus('已生成标准音效 Prompt，可直接点击「调用火山 1.5 生成音效」或微调 Prompt。');
  } catch (e) {
   setStatus(e.message, true);
  } finally {
   setBusy(false);
  }
 });

 $('sfxGenerateBtn')?.addEventListener('click', async () => {
  const promptText = ($('sfxPromptInput').value || '').trim();
  if (!promptText) return setStatus('请先填写或生成音效 Prompt', true);
  setBusy(true);
  setStatus('正在调用火山 Seed-Audio 1.5 生成音效，请稍候…');
  try {
   const res = await sfxApi('api/sfx-library/generate', { prompt: promptText });
   state.draft = res;
   $('sfxDraftBox').hidden = false;
   $('sfxDraftDuration').textContent = `时长 ${(res.duration_ms / 1000).toFixed(2)} 秒`;
   $('sfxDraftAudio').src = res.audio_url;
   if (!$('sfxTitleInput').value.trim()) {
    const nl = ($('sfxNaturalInput').value || '').trim();
    $('sfxTitleInput').value = nl ? nl.slice(0, 20) : '未命名音效';
   }
   setStatus('音效生成成功，请试听；如需调整可点击「裁剪音轨」。');
  } catch (e) {
   setStatus(e.message, true);
  } finally {
   setBusy(false);
  }
 });

 $('sfxUploadBtn')?.addEventListener('click', () => {
  if (state.busy) return;
  $('sfxUploadFile').value = '';
  $('sfxUploadFile').click();
 });

 $('sfxUploadFile')?.addEventListener('change', async () => {
  const file = $('sfxUploadFile').files?.[0];
  if (!file) return;
  if (file.size > 32 * 1024 * 1024) return setStatus('音效文件不能超过 32 MB', true);
  setBusy(true);
  setStatus(`正在上传并转码「${file.name}」…`);
  try {
   const r = await fetch(`api/sfx-library/upload?filename=${encodeURIComponent(file.name)}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/octet-stream', 'X-Studio-Request': '1' },
    body: file,
   });
   const res = await r.json();
   if (!r.ok) throw new Error(typeof res.error === 'string' ? res.error : res.error?.message || '上传失败');
   state.draft = res;
   $('sfxDraftBox').hidden = false;
   $('sfxDraftDuration').textContent = `时长 ${(res.duration_ms / 1000).toFixed(2)} 秒（手动上传）`;
   $('sfxDraftAudio').src = res.audio_url;
   if (!$('sfxTitleInput').value.trim()) $('sfxTitleInput').value = res.title || file.name.replace(/\.[^.]+$/, '');
   setStatus('音效上传成功，请试听或点击「裁剪音轨」，填写标签后保存入库。');
  } catch (e) {
   setStatus(e.message, true);
  } finally {
   setBusy(false);
   $('sfxUploadFile').value = '';
  }
 });

 $('sfxSaveBtn')?.addEventListener('click', async () => {
  if (!state.draft?.draft_id) return setStatus('请先生成音效后再保存', true);
  const title = ($('sfxTitleInput').value || '').trim();
  const tag = ($('sfxTagInput').value || '').trim();
  const dollIds = readCheckedDolls($('sfxSaveDolls'));
  if (!title) return setStatus('请填写音效名称', true);
  if (!tag) return setStatus('请填写绑定标签（如 studio_laugh）', true);
  if (!dollIds.length) return setStatus('请至少选择一个适配玩偶', true);
  setBusy(true);
  try {
   const res = await sfxApi('api/sfx-library/save', {
    draft_id: state.draft.draft_id,
    title,
    tag,
    prompt: state.draft.prompt || $('sfxPromptInput').value || '',
    doll_ids: dollIds,
   });
   state.draft = null;
   state.selectedPresetTag = '';
   $('sfxDraftBox').hidden = true;
   $('sfxDraftAudio').pause?.();
   $('sfxTitleInput').value = '';
   $('sfxTagInput').value = '';
   setStatus(`已保存音效「${res.item.title}」并绑定标签 [sfx:${res.item.tag}]，后续对白可用 @ 或 / 引用。`);
   await loadSfx();
  } catch (e) {
   setStatus(e.message, true);
  } finally {
   setBusy(false);
  }
 });

 // --- 音轨可视化裁剪弹窗 ---
 function drawWaveform() {
  const t = state.trimTarget;
  const canvas = $('sfxTrimCanvas');
  if (!t || !canvas) return;
  const width = Math.max(520, $('sfxTrimScroll').clientWidth || 680);
  canvas.width = width;
  const h = canvas.height;
  const ctx = canvas.getContext('2d');
  ctx.clearRect(0, 0, width, h);
  ctx.fillStyle = '#0f172a';
  ctx.fillRect(0, 0, width, h);

  const totalS = Math.max(0.15, (t.durationMs || 1000) / 1000);
  const startS = Math.max(0, Math.min(totalS, Number($('sfxTrimStart').value) || 0));
  const endS = Math.max(startS + 0.15, Math.min(totalS, Number($('sfxTrimEnd').value) || totalS));
  const x0 = (startS / totalS) * width;
  const x1 = (endS / totalS) * width;

  ctx.fillStyle = 'rgba(56, 189, 248, 0.18)';
  ctx.fillRect(x0, 0, Math.max(2, x1 - x0), h);

  const peaks = t.peaks || [];
  if (peaks.length) {
   ctx.fillStyle = '#38bdf8';
   const barW = width / peaks.length;
   for (let i = 0; i < peaks.length; i++) {
    const amp = Math.max(0.04, Math.min(1, peaks[i]));
    const bh = amp * (h - 16);
    ctx.fillRect(i * barW, (h - bh) / 2, Math.max(1, barW - 0.5), bh);
   }
  }
  ctx.strokeStyle = '#facc15';
  ctx.lineWidth = 2;
  ctx.beginPath();
  ctx.moveTo(x0, 0); ctx.lineTo(x0, h);
  ctx.moveTo(x1, 0); ctx.lineTo(x1, h);
  ctx.stroke();
 }

 async function openTrimDialog(id, isDraft, audioUrl, durationMs) {
  const dlg = $('sfxTrimDialog');
  if (!dlg) return;
  state.trimTarget = { id, isDraft, audioUrl, durationMs, peaks: [] };
  const totalS = Number(((durationMs || 1000) / 1000).toFixed(2));
  $('sfxTrimStart').value = '0';
  $('sfxTrimEnd').value = String(totalS);
  $('sfxTrimEnd').max = String(totalS);
  $('sfxTrimStart').max = String(totalS);
  $('sfxTrimGain').value = '0';
  $('sfxTrimFadeIn').value = '0';
  $('sfxTrimFadeOut').value = '0';
  $('sfxTrimAudio').src = audioUrl;
  $('sfxTrimStatus').textContent = `总时长 ${totalS} 秒 · 在波形上点击可定位起点/终点，或直接输入数值。`;
  dlg.showModal();
  drawWaveform();
  try {
   const wf = await sfxApi(`api/sfx-library/waveform?id=${encodeURIComponent(id)}&draft=${isDraft ? '1' : '0'}`);
   if (state.trimTarget?.id === id) {
    state.trimTarget.peaks = wf.peaks || [];
    state.trimTarget.durationMs = wf.duration_ms;
    drawWaveform();
   }
  } catch (e) {
   $('sfxTrimStatus').textContent = e.message;
  }
 }

 $('sfxTrimDraftBtn')?.addEventListener('click', () => {
  if (!state.draft) return;
  openTrimDialog(state.draft.draft_id, true, state.draft.audio_url, state.draft.duration_ms);
 });

 for (const id of ['sfxTrimStart', 'sfxTrimEnd']) {
  $(id)?.addEventListener('input', drawWaveform);
 }

 $('sfxTrimCanvas')?.addEventListener('click', e => {
  const t = state.trimTarget;
  if (!t) return;
  const rect = $('sfxTrimCanvas').getBoundingClientRect();
  const ratio = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
  const totalS = (t.durationMs || 1000) / 1000;
  const clickS = Number((ratio * totalS).toFixed(2));
  const curStart = Number($('sfxTrimStart').value) || 0;
  const curEnd = Number($('sfxTrimEnd').value) || totalS;
  if (Math.abs(clickS - curStart) <= Math.abs(clickS - curEnd)) {
   $('sfxTrimStart').value = String(Math.min(clickS, curEnd - 0.15));
  } else {
   $('sfxTrimEnd').value = String(Math.max(clickS, curStart + 0.15));
  }
  drawWaveform();
  const audio = $('sfxTrimAudio');
  if (audio && Number.isFinite(clickS)) audio.currentTime = clickS;
 });

 const closeTrim = () => {
  $('sfxTrimAudio')?.pause?.();
  $('sfxTrimDialog')?.close();
 };
 $('sfxTrimClose')?.addEventListener('click', closeTrim);
 $('sfxTrimCancel')?.addEventListener('click', closeTrim);

 $('sfxTrimApply')?.addEventListener('click', async () => {
  const t = state.trimTarget;
  if (!t) return;
  setBusy(true);
  $('sfxTrimStatus').textContent = '正在裁剪并转码…';
  try {
   const res = await sfxApi('api/sfx-library/trim', {
    id: t.id,
    draft: t.isDraft,
    start_s: Number($('sfxTrimStart').value) || 0,
    end_s: Number($('sfxTrimEnd').value),
    gain_db: Number($('sfxTrimGain').value) || 0,
    fade_in_s: Number($('sfxTrimFadeIn').value) || 0,
    fade_out_s: Number($('sfxTrimFadeOut').value) || 0,
   });
   if (t.isDraft) {
    state.draft.audio_url = res.audio_url;
    state.draft.duration_ms = res.duration_ms;
    $('sfxDraftAudio').src = res.audio_url;
    $('sfxDraftDuration').textContent = `时长 ${(res.duration_ms / 1000).toFixed(2)} 秒（已裁剪）`;
   } else {
    await loadSfx();
   }
   closeTrim();
   setStatus('音轨裁剪已完成！');
  } catch (e) {
   $('sfxTrimStatus').textContent = e.message;
  } finally {
   setBusy(false);
  }
 });
})();
