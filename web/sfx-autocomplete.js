'use strict';

(() => {
 let sfxItems = [];
 let loaded = false;
 let activeTextarea = null;
 let matchStart = -1;
 let matchEnd = -1;
 let selectedIndex = 0;

 const menu = document.createElement('div');
 menu.className = 'sfx-ac-menu';
 menu.hidden = true;
 document.body.appendChild(menu);

 async function ensureLoaded() {
  if (loaded) return;
  loaded = true;
  try {
   const r = await fetch('api/sfx-library', { headers: { 'X-Studio-Request': '1' } });
   if (!r.ok) { loaded = false; return; }
   const d = await r.json();
   sfxItems = d.items || [];
  } catch {
   loaded = false;
  }
 }

 window.refreshSfxAutocomplete = () => { loaded = false; return ensureLoaded(); };

 function hideMenu() {
  menu.hidden = true;
  activeTextarea = null;
  matchStart = -1;
  matchEnd = -1;
 }

 function applySelection(item) {
  if (!activeTextarea || matchStart < 0) return;
  const ta = activeTextarea;
  const val = ta.value;
  const tagText = `[sfx:${item.tag}]`;
  const next = val.slice(0, matchStart) + tagText + val.slice(matchEnd);
  ta.value = next;
  const pos = matchStart + tagText.length;
  ta.setSelectionRange(pos, pos);
  ta.dispatchEvent(new Event('input', { bubbles: true }));
  hideMenu();
  ta.focus();
 }

 function filteredList(query) {
  const q = (query || '').toLowerCase();
  return sfxItems.filter(it =>
   !q || (it.title || '').toLowerCase().includes(q) || (it.tag || '').toLowerCase().includes(q)
  ).slice(0, 12);
 }

 function renderMenu(ta, list) {
  if (!list.length) { hideMenu(); return; }
  if (selectedIndex >= list.length) selectedIndex = 0;
  menu.replaceChildren();
  list.forEach((item, idx) => {
   const btn = document.createElement('button');
   btn.type = 'button';
   btn.className = 'sfx-ac-item' + (idx === selectedIndex ? ' is-selected' : '');
   const left = document.createElement('span');
   left.textContent = item.title;
   const right = document.createElement('code');
   right.textContent = `[sfx:${item.tag}] · ${((item.duration_ms || 0) / 1000).toFixed(1)}s`;
   btn.append(left, right);
   btn.onmousedown = e => { e.preventDefault(); applySelection(item); };
   menu.append(btn);
  });
  const rect = ta.getBoundingClientRect();
  menu.style.left = `${Math.max(8, rect.left + window.scrollX)}px`;
  menu.style.top = `${rect.bottom + window.scrollY + 4}px`;
  menu.style.minWidth = `${Math.min(420, Math.max(260, rect.width))}px`;
  menu.hidden = false;
 }

 function isTargetTextarea(el) {
  return el && el.tagName === 'TEXTAREA' && (el.closest('#lines') || el.closest('#customLines'));
 }

 document.addEventListener('input', async e => {
  const ta = e.target;
  if (!isTargetTextarea(ta)) return;
  const cursor = ta.selectionStart ?? ta.value.length;
  const before = ta.value.slice(0, cursor);
  const m = before.match(/(?:^|[\s\S])([@/]([^\s\[\]@\/]{0,24}))$/);
  if (!m) { hideMenu(); return; }
  await ensureLoaded();
  const token = m[1];
  const query = m[2];
  activeTextarea = ta;
  matchStart = cursor - token.length;
  matchEnd = cursor;
  selectedIndex = 0;
  renderMenu(ta, filteredList(query));
 });

 document.addEventListener('keydown', e => {
  if (menu.hidden || !activeTextarea) return;
  const items = menu.querySelectorAll('.sfx-ac-item');
  if (!items.length) return;
  if (e.key === 'ArrowDown') {
   e.preventDefault();
   selectedIndex = (selectedIndex + 1) % items.length;
   items.forEach((n, i) => n.classList.toggle('is-selected', i === selectedIndex));
  } else if (e.key === 'ArrowUp') {
   e.preventDefault();
   selectedIndex = (selectedIndex - 1 + items.length) % items.length;
   items.forEach((n, i) => n.classList.toggle('is-selected', i === selectedIndex));
  } else if (e.key === 'Enter' || e.key === 'Tab') {
   const before = activeTextarea.value.slice(0, matchEnd);
   const m = before.match(/([@/]([^\s\[\]@\/]{0,24}))$/);
   const list = filteredList(m ? m[2] : '');
   if (list[selectedIndex]) {
    e.preventDefault();
    applySelection(list[selectedIndex]);
   }
  } else if (e.key === 'Escape') {
   e.preventDefault();
   hideMenu();
  }
 });

 document.addEventListener('click', e => {
  if (!menu.hidden && e.target !== activeTextarea && !menu.contains(e.target)) hideMenu();
 });
})();
