'use strict';

const $ = id => document.getElementById(id);
let busy = false;
let activeJoints = [0, 1, 2, 3];

const TEMPO_VALUES = ['calm', 'normal', 'energetic'];
const TEMPO_TEXTS = ['舒缓 0.5×', '适中 1×', '动感 1.5×'];
const DOLL_JOINTS = {
 'MINI-WOODY': { name: '胡迪', labels: ['左臂', '右臂', '头部', '腰部'] },
 'MINI-BUZZ': { name: '巴斯光年', labels: ['左臂', '右臂', '头部', '腰部'] },
 'MINI-JESSIE': { name: '翠丝', labels: ['左臂', '腰部', '右臂', '头部'] },
 'MINI-LOTSO': { name: '草莓熊', labels: ['眉毛耳朵', '眼睛', '右臂', '左臂'] },
 'MINI-REX': { name: '抱抱龙', labels: ['嘴巴', '双臂', '尾巴', '转头'] },
 'MINI-ALIEN': { name: '三眼仔', labels: ['转头', '眼睛', '右臂', '左臂'] },
};

function node(tag, text, cls) {
 const el = document.createElement(tag);
 if (text !== undefined) el.textContent = text;
 if (cls) el.className = cls;
 return el;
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

function updateSliderLabels() {
 $('vAmplitude').textContent = `${$('pAmplitude').value}%`;
 $('vRepetition').textContent = `${$('pRepetition').value} 拍`;
 const sh = Number($('pSharpness').value);
 const shWord = sh <= 30 ? '柔和' : sh >= 70 ? '爆发' : '利落';
 $('vSharpness').textContent = `${sh}% ${shWord}`;
 $('vTempo').textContent = TEMPO_TEXTS[Number($('pTempo').value)] || '适中 1×';
}

function renderDofChips() {
 const doll = DOLL_JOINTS[$('previewDoll').value] || DOLL_JOINTS['MINI-WOODY'];
 $('vDofHint').textContent = `当前玩偶：${doll.name}（已选 ${activeJoints.length}/4）`;
 const root = $('dofChips');
 root.replaceChildren();
 doll.labels.forEach((label, idx) => {
  const selected = activeJoints.includes(idx);
  const btn = node('button', `${selected ? '✓ ' : ''}${label}`, `cs-dof-chip${selected ? ' active' : ''}`);
  btn.type = 'button';
  btn.onclick = () => {
   if (selected) {
    if (activeJoints.length <= 1) {
     $('message').textContent = '至少保留 1 个参与舞蹈的自由度';
     return;
    }
    activeJoints = activeJoints.filter(j => j !== idx);
   } else {
    activeJoints = [...activeJoints, idx].sort((a, b) => a - b);
   }
   $('message').textContent = '';
   renderDofChips();
  };
  root.append(btn);
 });
}

function readParams() {
 return {
  amplitude: Number($('pAmplitude').value),
  repetition: Number($('pRepetition').value),
  sharpness: Number($('pSharpness').value),
  tempo: TEMPO_VALUES[Number($('pTempo').value)] || 'normal',
  active_joints: [...activeJoints],
 };
}

function applyParams(p) {
 if (!p) return;
 if (typeof p.amplitude === 'number') $('pAmplitude').value = String(p.amplitude);
 if (typeof p.repetition === 'number') $('pRepetition').value = String(p.repetition);
 if (typeof p.sharpness === 'number') $('pSharpness').value = String(p.sharpness);
 const tIdx = TEMPO_VALUES.indexOf(p.tempo);
 if (tIdx >= 0) $('pTempo').value = String(tIdx);
 if (Array.isArray(p.active_joints) && p.active_joints.length) {
  activeJoints = p.active_joints.filter(v => [0, 1, 2, 3].includes(v));
  if (!activeJoints.length) activeJoints = [0, 1, 2, 3];
 } else {
  activeJoints = [0, 1, 2, 3];
 }
 updateSliderLabels();
 renderDofChips();
}

function drawFrames(frames) {
 const canvas = $('previewCanvas');
 const ctx = canvas.getContext('2d');
 canvas.hidden = false;
 ctx.fillStyle = '#f8fafc';
 ctx.fillRect(0, 0, canvas.width, canvas.height);
 if (!frames || !frames.length) return;

 const pts = [];
 let t = 0;
 const maxT = Math.min(20000, frames.reduce((acc, f) => acc + (f.duration_ms || 0), 0));
 for (const f of frames) {
  if (t > maxT) break;
  pts.push({ t, j: (f.joints || [0, 0, 0, 0]).slice(0, 4) });
  t += f.duration_ms || 50;
 }
 const maxVal = Math.max(180, ...pts.flatMap(p => p.j));
 const colors = ['#2563eb', '#e87916', '#16a34a', '#9333ea'];
 const doll = DOLL_JOINTS[$('previewDoll').value] || DOLL_JOINTS['MINI-WOODY'];
 ctx.strokeStyle = '#dbe2eb';
 for (let y = 36; y <= 190; y += 38) {
  ctx.beginPath();
  ctx.moveTo(30, y);
  ctx.lineTo(880, y);
  ctx.stroke();
 }
 for (let j = 0; j < 4; j++) {
  ctx.fillStyle = colors[j];
  ctx.fillText(doll.labels[j], 32 + j * 95, 18);
  ctx.strokeStyle = colors[j];
  ctx.lineWidth = activeJoints.includes(j) ? 2.2 : 1;
  ctx.beginPath();
  pts.forEach((p, i) => {
   const x = 30 + (p.t / Math.max(1, maxT)) * 845;
   const y = 195 - (p.j[j] / maxVal) * 155;
   if (i === 0) ctx.moveTo(x, y);
   else ctx.lineTo(x, y);
  });
  ctx.stroke();
 }
 ctx.fillStyle = '#475569';
 ctx.fillText(`前 ${(maxT / 1000).toFixed(1)} 秒四轴动作曲线（共 ${frames.length} 帧）`, 440, 18);
}

function renderPresets(presets) {
 const root = $('presetList');
 root.replaceChildren();
 $('presetCount').textContent = `${presets.length} 个预设`;
 $('presetCount').hidden = false;
 if (!presets.length) {
  root.append(node('p', '尚未保存自定义风格预设。在上方调好滑块与自由度并输入名称即可保存下发至 APP。', 'micro'));
  return;
 }
 for (const item of presets) {
  const card = node('div', undefined, 'cs-preset-card');
  const info = node('div');
  info.append(node('p', item.name, 'cs-preset-title'));
  info.append(node('p', item.description, 'cs-preset-desc'));

  const actions = node('div', undefined, 'cs-preset-actions');
  const loadBtn = node('button', '载入参数', 'button secondary');
  loadBtn.type = 'button';
  loadBtn.onclick = () => {
   applyParams(item.params);
   $('message').textContent = `已载入「${item.name}」的参数，可直接预览或微调后另存`;
  };
  const delBtn = node('button', '删除', 'button secondary cs-danger');
  delBtn.type = 'button';
  delBtn.onclick = async () => {
   if (!window.confirm(`确定删除预设「${item.name}」吗？\n删除后 APP 端将不再显示该预设，不影响已生成的历史舞蹈。`)) return;
   try {
    await api('api/custom-styles/delete', { id: item.id });
    $('message').textContent = `已删除预设「${item.name}」`;
    await refresh();
   } catch (e) {
    $('message').textContent = e.message;
   }
  };
  actions.append(loadBtn, delBtn);
  card.append(info, actions);
  root.append(card);
 }
}

async function refresh() {
 try {
  const [presetsData, libData] = await Promise.all([
   api('api/custom-styles'),
   api('api/music-library'),
  ]);
  $('login').hidden = true;
  $('workspace').hidden = false;
  $('logout').hidden = false;
  renderPresets(presetsData.presets || []);

  const sel = $('previewMusic');
  const prevVal = sel.value;
  sel.replaceChildren();
  const tracks = libData.tracks || [];
  if (!tracks.length) {
   const opt = node('option', '音乐库暂无歌曲（请先到音乐库上传）');
   opt.value = '';
   sel.append(opt);
  } else {
   for (const t of tracks) {
    const opt = node('option', `${t.title} (${Math.round((t.duration_ms || 0) / 1000)}s)`);
    opt.value = t.id;
    sel.append(opt);
   }
   if (prevVal && tracks.some(t => t.id === prevVal)) sel.value = prevVal;
  }
 } catch (e) {
  if (e.status === 401) {
   $('login').hidden = false;
   $('workspace').hidden = true;
   $('logout').hidden = true;
   $('presetCount').hidden = true;
  } else {
   $('message').textContent = e.message;
  }
 }
}

$('savePreset').onclick = async () => {
 const name = ($('presetName').value || '').trim();
 if (!name) {
  $('message').textContent = '请先输入新风格名称';
  return;
 }
 busy = true;
 $('savePreset').disabled = true;
 $('message').textContent = '正在保存预设风格…';
 try {
  const created = await api('api/custom-styles/create', {
   name,
   description: ($('presetDesc').value || '').trim(),
   params: readParams(),
  });
  $('presetName').value = '';
  $('presetDesc').value = '';
  $('message').textContent = `已保存「${created.name}」，APP 端音乐舞蹈风格列表已自动生效`;
  await refresh();
 } catch (e) {
  $('message').textContent = e.message;
 } finally {
  busy = false;
  $('savePreset').disabled = false;
 }
};

$('runPreview').onclick = async () => {
 const musicId = $('previewMusic').value;
 if (!musicId) {
  $('message').textContent = '请先在「音乐库」页面上传至少一首音乐后再试看预览';
  return;
 }
 busy = true;
 $('runPreview').disabled = true;
 $('previewInfo').textContent = '正在按当前参数生成预览动作…';
 try {
  const data = await api('api/custom-styles/preview', {
   music_id: musicId,
   doll_id: $('previewDoll').value,
   params: readParams(),
  });
  $('previewInfo').textContent = `生成完成：${data.diagnostics?.custom_params_summary || ''} · 共 ${data.frames?.length || 0} 帧 · BPM ${data.diagnostics?.bpm || 0}`;
  const audio = $('previewAudio');
  audio.src = data.audio_url;
  audio.hidden = false;
  drawFrames(data.frames || []);
 } catch (e) {
  $('previewInfo').textContent = e.message;
 } finally {
  busy = false;
  $('runPreview').disabled = false;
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
 $('presetCount').hidden = true;
};

['pAmplitude', 'pRepetition', 'pSharpness', 'pTempo'].forEach(id => {
 $(id).oninput = updateSliderLabels;
});
$('previewDoll').onchange = renderDofChips;
$('refresh').onclick = refresh;
updateSliderLabels();
renderDofChips();
refresh();
