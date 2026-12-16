"""Compose TTS speech segments with sound effects using loudness-balanced timeline overlap & amix."""
import json, math, re, subprocess, tempfile
from pathlib import Path
from .core import Problem
from .tts_markup import SFX_TAG, TAG

MIX_MODE = 'timeline_amix_v3'
_LOUDNORM_JSON_RE = re.compile(r'\{[^{}]*"input_i"[^{}]*\}', re.S)
_MEAN_VOL_RE = re.compile(r'mean_volume:\s*([-\d.]+)\s*dB')
_MAX_VOL_RE = re.compile(r'max_volume:\s*([-\d.]+)\s*dB')


def _probe_duration_ms(path: Path) -> int:
 checked = subprocess.run(
  ['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'json', str(path)],
  capture_output=True, timeout=10, check=True,
 )
 dur = float(json.loads(checked.stdout)['format']['duration'])
 return max(50, round(dur * 1000))


def _parse_float(val):
 try:
  f = float(val)
  return f if math.isfinite(f) else None
 except (TypeError, ValueError):
  return None


def measure_loudness(path: Path):
 """Return (integrated_lufs_or_mean_db, true_peak_or_max_db) for an audio clip."""
 try:
  res = subprocess.run(
   ['ffmpeg', '-hide_banner', '-nostats', '-i', str(path),
    '-af', 'loudnorm=I=-16:TP=-1.5:LRA=11:print_format=json', '-f', 'null', '-'],
   capture_output=True, text=True, timeout=15,
  )
  m = _LOUDNORM_JSON_RE.search(res.stderr or '')
  if m:
   info = json.loads(m.group(0))
   inp_i = _parse_float(info.get('input_i'))
   inp_tp = _parse_float(info.get('input_tp'))
   if inp_i is not None and inp_i > -65.0:
    return inp_i, inp_tp
 except Exception:
  pass
 # Fallback for ultra-short clips (<400ms) where EBU R128 returns -inf
 try:
  res = subprocess.run(
   ['ffmpeg', '-hide_banner', '-nostats', '-i', str(path), '-af', 'volumedetect', '-f', 'null', '-'],
   capture_output=True, text=True, timeout=15,
  )
  stderr = res.stderr or ''
  mm = _MEAN_VOL_RE.search(stderr)
  mx = _MAX_VOL_RE.search(stderr)
  mean_db = _parse_float(mm.group(1)) if mm else None
  max_db = _parse_float(mx.group(1)) if mx else None
  return mean_db, max_db
 except Exception:
  return None, None


def compute_norm_gain_db(measured_i, measured_tp, target_lufs, max_tp=-1.5, min_gain=-18.0, max_gain=18.0):
 """Compute static gain (dB) to match target loudness without clipping transients."""
 if measured_i is None:
  return 0.0
 gain = target_lufs - measured_i
 gain = max(min_gain, min(max_gain, gain))
 if measured_tp is not None:
  gain = min(gain, max_tp - measured_tp)
 return round(gain, 2)


def split_sfx_segments(text, sfx_map):
 raw = str(text or '')
 segments = []
 pos = 0
 for m in SFX_TAG.finditer(raw):
  head = raw[pos:m.start()]
  if head:
   segments.append(('tts', head))
  tag = m.group(1)
  sfx_path = sfx_map.get(tag)
  if sfx_path is not None and Path(sfx_path).is_file():
   segments.append(('sfx', Path(sfx_path)))
  pos = m.end()
 tail = raw[pos:]
 if tail:
  segments.append(('tts', tail))
 # Merge adjacent TTS fragments and carry tag-only fragments (e.g. "[shouting]" before [sfx:...])
 # forward onto the next spoken fragment so TTS is never invoked with empty text.
 merged = []
 pending_tags = ''
 for kind, val in segments:
  if kind == 'tts':
   if not TAG.sub('', val).strip():
    pending_tags += val.strip()
    continue
   combined = (pending_tags + val) if pending_tags else val
   pending_tags = ''
   if merged and merged[-1][0] == 'tts':
    merged[-1] = ('tts', merged[-1][1] + combined)
   else:
    merged.append(('tts', combined))
  else:
   merged.append(('sfx', val))
 return merged


def strip_sfx_tags(text):
 return SFX_TAG.sub('', str(text or ''))


def synthesize_with_sfx(raw_text, sfx_map, tts_fn, *, role_map=None, intro_tag=None, outro_tag=None):
 sfx_map = sfx_map or {}
 role_map = role_map or {}
 composed_text = str(raw_text or '')
 existing_tags = set(SFX_TAG.findall(composed_text))
 if intro_tag and intro_tag in sfx_map and intro_tag not in existing_tags:
  composed_text = f'[sfx:{intro_tag}]' + composed_text
 if outro_tag and outro_tag in sfx_map and outro_tag not in existing_tags:
  composed_text = composed_text + f'[sfx:{outro_tag}]'

 # Build path->tag reverse lookup so split_sfx_segments stays backward compatible
 path_to_tag = {}
 for t, p in sfx_map.items():
  path_to_tag[str(Path(p))] = t

 segments = split_sfx_segments(composed_text, sfx_map)
 has_sfx = any(kind == 'sfx' for kind, _ in segments)
 if not has_sfx:
  clean = ''.join(val for _, val in segments) if segments else strip_sfx_tags(composed_text)
  return tts_fn(clean)

 used_tags = []
 resolved = []  # list of (kind, Path, duration_ms, role)
 temp_files = []
 last_meta = {}
 try:
  for kind, val in segments:
   if kind == 'tts':
    audio_bytes, meta = tts_fn(val)
    if isinstance(meta, dict):
     last_meta = meta
    with tempfile.NamedTemporaryFile(suffix='.mp3', delete=False) as tf:
     tf.write(audio_bytes)
     p = Path(tf.name)
    temp_files.append(p)
    resolved.append(('tts', p, _probe_duration_ms(p), 'tts'))
   else:
    tag_name = path_to_tag.get(str(val), val.stem)
    sfx_role = role_map.get(tag_name, 'foley')
    if tag_name == intro_tag:
     sfx_role = 'intro'
    elif tag_name == outro_tag:
     sfx_role = 'outro'
    resolved.append(('sfx', val, _probe_duration_ms(val), sfx_role))
    used_tags.append(tag_name)

  if len(resolved) == 1:
   return resolved[0][1].read_bytes(), {**last_meta, 'sfx_applied': True, 'sfx_count': len(used_tags)}

  # Build overlapping timeline tracks with loudness-balanced gain and role-aware timing.
  # Each track: (path, start_ms, trim_ms_or_None, gain_db, fade_in_ms, fade_out_ms)
  tracks = []
  cursor_ms = 0
  total = len(resolved)
  first_tts_start_ms = None
  last_tts_end_ms = None
  has_intro_sfx = False
  has_outro_sfx = False
  for idx, (kind, path, dur_ms, sfx_role) in enumerate(resolved):
   has_prev_tts = idx > 0 and resolved[idx - 1][0] == 'tts'
   has_next_tts = idx + 1 < total and resolved[idx + 1][0] == 'tts'
   measured_i, measured_tp = measure_loudness(path)

   if kind == 'tts':
    gain_db = compute_norm_gain_db(measured_i, measured_tp, target_lufs=-16.0, max_tp=-1.5, min_gain=-12.0, max_gain=12.0)
    if first_tts_start_ms is None:
     first_tts_start_ms = cursor_ms
    tracks.append((path, cursor_ms, None, gain_db, 15, 25))
    cursor_ms += dur_ms
    last_tts_end_ms = cursor_ms
   else:
    if not has_prev_tts and has_next_tts:
     # Leading SFX: explicit role=='intro' (4s-15s) vs pre-line action cue
     if sfx_role == 'intro' or dur_ms > 7000:
      has_intro_sfx = True
      if dur_ms > 7000:
       # Long intro music (e.g. 12s talk-show intro): play 4.0s upbeat, then duck & fade under opening speech.
       trim_ms = min(dur_ms, 6800)
       lead_ms = 4000
       fade_out = 2400
      else:
       # Standard 4s-6s scene intro bumper (news / celebration / story / adventure / sitcom):
       # play signature hook (~62% of duration), then fade smoothly under opening speech.
       trim_ms = dur_ms
       lead_ms = max(2200, int(dur_ms * 0.62))
       fade_out = min(2000, max(900, int(dur_ms * 0.36)))
      gain_db = compute_norm_gain_db(measured_i, measured_tp, target_lufs=-18.0)
      tracks.append((path, cursor_ms, trim_ms, gain_db, 40, fade_out))
      cursor_ms += lead_ms
     else:
      # Short leading action cue: lead briefly, then overlap under speech.
      lead_ms = min(750, max(350, int(dur_ms * 0.35)))
      gain_db = compute_norm_gain_db(measured_i, measured_tp, target_lufs=-19.5)
      tracks.append((path, cursor_ms, min(dur_ms, 2800), gain_db, 30, 450))
      cursor_ms += lead_ms
    elif has_prev_tts and has_next_tts:
     # Mid-sentence Foley/action SFX: tuck slightly into previous speech tail and overlap into next speech.
     start_ms = max(0, cursor_ms - 150)
     trim_ms = min(dur_ms, 2600)
     gain_db = compute_norm_gain_db(measured_i, measured_tp, target_lufs=-19.5)
     tracks.append((path, start_ms, trim_ms, gain_db, 40, 350))
     cursor_ms = start_ms + min(750, max(300, int(trim_ms * 0.45)))
    elif has_prev_tts and not has_next_tts:
     # Trailing SFX: explicit role=='outro' (4s-15s) vs reaction cue
     start_ms = max(0, cursor_ms - 250)
     if sfx_role == 'outro' or dur_ms > 7000:
      has_outro_sfx = True
      # Curtain-call outro (e.g. 谢幕退场 / news_outro / story_outro): play up to 6.5s with smooth fade-out.
      trim_ms = min(dur_ms, 6500)
      fade_out = min(2000, max(800, int(trim_ms * 0.32)))
      gain_db = compute_norm_gain_db(measured_i, measured_tp, target_lufs=-17.5)
      tracks.append((path, start_ms, trim_ms, gain_db, 40, fade_out))
      cursor_ms = start_ms + trim_ms
     else:
      # Trailing reaction SFX (laugh / sad_violin / clock_ticking / roast): keep up to 3.6s so 3.5s cues play cleanly.
      trim_ms = min(dur_ms, 3600)
      fade_out = min(700, max(250, int(trim_ms * 0.22)))
      gain_db = compute_norm_gain_db(measured_i, measured_tp, target_lufs=-19.0)
      tracks.append((path, start_ms, trim_ms, gain_db, 40, fade_out))
      cursor_ms = start_ms + trim_ms
    else:
     # Standalone SFX
     gain_db = compute_norm_gain_db(measured_i, measured_tp, target_lufs=-17.0)
     tracks.append((path, cursor_ms, None, gain_db, 30, 250))
     cursor_ms += dur_ms

  with tempfile.NamedTemporaryFile(suffix='.mp3', delete=False) as tf:
   out_path = Path(tf.name)
  temp_files.append(out_path)

  cmd = ['ffmpeg', '-v', 'error', '-y']
  for path, *_ in tracks:
   cmd.extend(['-i', str(path)])

  filter_parts = []
  mix_labels = []
  for i, (path, start_ms, trim_ms, gain_db, fade_in_ms, fade_out_ms) in enumerate(tracks):
   chain = ['aformat=sample_rates=24000:channel_layouts=mono']
   eff_dur_ms = trim_ms if trim_ms is not None else resolved[i][2]
   if trim_ms is not None:
    chain.append(f'atrim=0:{trim_ms / 1000.0:.3f}')
    chain.append('asetpts=PTS-STARTPTS')
   if abs(gain_db) >= 0.1:
    chain.append(f'volume={gain_db:.2f}dB')
   if fade_in_ms > 0 and eff_dur_ms > fade_in_ms * 2:
    chain.append(f'afade=t=in:st=0:d={fade_in_ms / 1000.0:.3f}')
   if fade_out_ms > 0 and eff_dur_ms > fade_out_ms:
    st_s = max(0.0, (eff_dur_ms - fade_out_ms) / 1000.0)
    chain.append(f'afade=t=out:st={st_s:.3f}:d={fade_out_ms / 1000.0:.3f}')
   if start_ms > 0:
    chain.append(f'adelay={start_ms}|{start_ms}')
   label = f't{i}'
   filter_parts.append(f'[{i}:a]' + ','.join(chain) + f'[{label}]')
   mix_labels.append(f'[{label}]')

  n = len(tracks)
  filter_complex = (
   ';'.join(filter_parts)
   + f';{"".join(mix_labels)}amix=inputs={n}:duration=longest:dropout_transition=0:normalize=0,alimiter=limit=0.95[out]'
  )
  cmd.extend(['-filter_complex', filter_complex, '-map', '[out]', '-ar', '24000', '-ac', '1', '-c:a', 'libmp3lame', '-b:a', '96k', str(out_path)])
  subprocess.run(cmd, capture_output=True, timeout=120, check=True)
  window_meta = {}
  if has_intro_sfx and first_tts_start_ms is not None:
   window_meta['speech_start_ms'] = first_tts_start_ms
  if has_outro_sfx and last_tts_end_ms is not None:
   window_meta['speech_end_ms'] = last_tts_end_ms
  return out_path.read_bytes(), {**last_meta, 'sfx_applied': True, 'sfx_count': len(used_tags), 'mix_mode': MIX_MODE, 'loudness_normalized': True, **window_meta}
 except Problem:
  raise
 except Exception:
  raise Problem('音效与对白混音合成失败，请重试', 502) from None
 finally:
  for p in temp_files:
   p.unlink(missing_ok=True)
