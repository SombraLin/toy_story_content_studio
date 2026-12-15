"""Offline BS.1770 normalization, verified after MP3 encoding before publication."""
import hashlib,json,math,re,subprocess,tempfile
from pathlib import Path

def _scan(path,target=-16,peak=-1.5):
 result=subprocess.run(['ffmpeg','-hide_banner','-nostats','-i',str(path),'-af',f'aformat=channel_layouts=mono,loudnorm=I={target}:TP={peak}:LRA=11:print_format=json','-f','null','-'],capture_output=True,text=True,check=True,timeout=300)
 blocks=re.findall(r'\{[^{}]*"input_i"[^{}]*\}',result.stderr,re.S)
 if not blocks:raise ValueError('Loudness measurement is missing')
 data=json.loads(blocks[-1])
 if not all(math.isfinite(float(data[k])) for k in ('input_i','input_tp','input_lra','input_thresh','target_offset')):raise ValueError('Silent or invalid audio cannot be normalized')
 return data

def measure(path):return _scan(path)

def _finalize_gain(candidate,target,attempts):
 """Correct measured headroom; prefer a quieter verified file to clipping.

 loudnorm's dynamic pass may converge below the requested I even after offset
 retries. A static gain preserves its envelope and uses the actual encoded peak.
 Each retry reads the same candidate, never the previous lossy correction.
 """
 initial=attempts[-1];lufs=initial['after_lufs'];tp=initial['after_true_peak_dbtp']
 gain=min(target-lufs,-1.-tp)
 with tempfile.NamedTemporaryFile(prefix='.gain-',suffix='.mp3',dir=candidate.parent,delete=False) as f:adjusted=Path(f.name)
 try:
  for attempt in range(3):
   subprocess.run(['ffmpeg','-v','error','-y','-i',str(candidate),'-af',f'volume={gain:.4f}dB','-ar','24000','-ac','1','-c:a','libmp3lame','-b:a','96k',str(adjusted)],check=True,timeout=300)
   after=measure(adjusted);lufs=float(after['input_i']);tp=float(after['input_tp'])
   attempts.append({'after_lufs':lufs,'after_true_peak_dbtp':tp,'gain_db':round(gain,4),'stage':'measured-headroom-gain'})
   if tp<=-.5 and lufs<=target+1:
    if lufs<target-1 and tp<-1.05 and attempt<2:
     gain+=min(target-lufs,-1.-tp)
     continue
    adjusted.replace(candidate)
    return lufs,tp
   gain-=max(0.,tp+1.,lufs-target)
  # A finite, already peak-safe candidate remains usable if a codec behaves
  # unexpectedly. Never replace it with an unverified louder correction.
  if initial['after_true_peak_dbtp']<=-.5 and initial['after_lufs']<=target+1:
   return initial['after_lufs'],initial['after_true_peak_dbtp']
  raise ValueError(f'Audio peak protection failed after gain correction ({tp:.2f} dBTP)')
 finally:adjusted.unlink(missing_ok=True)

def normalize(source,reference,output,*,allow_compression=True):
 source,reference,output=map(Path,(source,reference,output))
 if output.resolve() in (source.resolve(),reference.resolve()):raise ValueError('Normalized output must not replace source or reference')
 ref=measure(reference);before=measure(source);target=float(ref['input_i'])
 if not -30<=target<=-8:raise ValueError('Original reference loudness is outside publication bounds')
 peak=-1.5;correction=0.;attempts=[]
 with tempfile.NamedTemporaryFile(prefix='.normalize-',suffix='.mp3',dir=output.parent,delete=False) as f:candidate=Path(f.name)
 try:
  for attempt in range(3):
   # Analysis always uses the untouched source. Never repeatedly encode an MP3.
   stats=_scan(source,target,peak)
   offset=float(stats['target_offset'])+correction
   args=f'I={target}:TP={peak}:LRA=11'
   filt='aformat=channel_layouts=mono,loudnorm='+args+':measured_I='+stats['input_i']+':measured_TP='+stats['input_tp']+':measured_LRA='+stats['input_lra']+':measured_thresh='+stats['input_thresh']+f':offset={offset:.4f}:linear='+('true' if attempt==0 else 'false')
   subprocess.run(['ffmpeg','-v','error','-y','-i',str(source),'-af',filt,'-ar','24000','-ac','1','-c:a','libmp3lame','-b:a','96k',str(candidate)],check=True,timeout=300)
   after=measure(candidate);lufs=float(after['input_i']);true_peak=float(after['input_tp'])
   attempts.append({'after_lufs':lufs,'after_true_peak_dbtp':true_peak,'offset_db':round(offset,4),'peak_ceiling_dbtp':peak})
   if abs(lufs-target)<=1 and true_peak<=-.5:
    candidate.replace(output)
    return {'algorithm':'BS.1770-two-pass-loudnorm-verified-v2','reference_sha256':hashlib.sha256(reference.read_bytes()).hexdigest(),'source_sha256':hashlib.sha256(source.read_bytes()).hexdigest(),'target_lufs':target,'before_lufs':float(before['input_i']),'after_lufs':lufs,'after_true_peak_dbtp':true_peak,'peak_ceiling_dbtp':peak,'attempts':attempts}
   # Encoder overshoot and short, dynamic speech need closed-loop compensation.
   # Preserve both existing acceptance limits; retries are bounded local DSP only.
   correction=max(-6.,min(6.,correction+max(-3.,min(3.,target-lufs))))
   if true_peak>-.5:peak=max(-6.,peak-(true_peak+.5)-.5)
  # A short expressive utterance can hit the true-peak ceiling before its
  # integrated loudness reaches the reference. Limit mild shortfalls with one
  # bounded compressor pass over lossless PCM, always decoded from the original.
  # If compression cannot reach the reference, finalize against measured peak
  # headroom and record any remaining loudness shortfall instead of blocking.
  if allow_compression and abs(target-lufs) <= 3 and (target-lufs > 1 or true_peak > -.5):
   with tempfile.NamedTemporaryFile(prefix='.compress-',suffix='.wav',dir=output.parent,delete=False) as f:compressed=Path(f.name)
   try:
    compression='acompressor=threshold=0.125:ratio=4:attack=5:release=50:makeup=1'
    subprocess.run(['ffmpeg','-v','error','-y','-i',str(source),'-af','aformat=channel_layouts=mono,'+compression,'-c:a','pcm_f32le',str(compressed)],check=True,timeout=300)
    info=normalize(compressed,reference,candidate,allow_compression=False)
    info.update(algorithm='BS.1770-compressed-'+info['algorithm'],source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),before_lufs=float(before['input_i']),attempts=attempts+info['attempts'],preprocessing={'algorithm':'soft-knee-compressor','threshold':0.125,'ratio':4,'attack_ms':5,'release_ms':50,'input':'lossless PCM decoded from original'})
    candidate.replace(output);return info
   finally:compressed.unlink(missing_ok=True)
  lufs,true_peak=_finalize_gain(candidate,target,attempts)
  matched=abs(lufs-target)<=1
  candidate.replace(output)
  return {'algorithm':'BS.1770-verified-headroom-gain-v4','reference_sha256':hashlib.sha256(reference.read_bytes()).hexdigest(),'source_sha256':hashlib.sha256(source.read_bytes()).hexdigest(),'target_lufs':target,'before_lufs':float(before['input_i']),'after_lufs':lufs,'after_true_peak_dbtp':true_peak,'peak_ceiling_dbtp':-.5,'attempts':attempts,'loudness_matched':matched,'quality_warning':None if matched else 'Peak-safe audio published below reference loudness; clipping protection takes priority.'}

 finally:candidate.unlink(missing_ok=True)

ALLOWED_AUDIO_CODECS=('mp3','aac','pcm_s16le','pcm_s24le','pcm_s32le','pcm_f32le','pcm_u8')

def _is_valid_uploaded_stream(stream):
 ctype=stream.get('codec_type')
 if ctype=='audio':
  return stream.get('codec_name') in ALLOWED_AUDIO_CODECS
 # Allow embedded album artwork (ID3 APIC / MP4 covr) which ffmpeg -vn strips.
 if ctype=='video':
  return (stream.get('disposition') or {}).get('attached_pic')==1
 return False

def transcode_uploaded_audio(src,dst,min_duration_s,max_duration_s,duration_error,transcoded_duration_error):
 """Validate an uploaded MP3/WAV/M4A file (allowing embedded cover art), transcode to 24kHz mono MP3, and return duration in seconds."""
 from .core import Problem
 try:
  probe=json.loads(subprocess.check_output(
   ['ffprobe','-v','error','-protocol_whitelist','file,pipe','-format_whitelist','mp3,wav,mov',
    '-show_entries','format=duration:stream=codec_type,codec_name:stream_disposition=attached_pic','-of','json',str(src)],
   timeout=30,stderr=subprocess.PIPE
  ))
  streams=probe.get('streams') or []
  if not any(s.get('codec_type')=='audio' for s in streams) or not all(_is_valid_uploaded_stream(s) for s in streams):
   raise ValueError('unsupported stream')
  src_duration=float(probe['format']['duration'])
  if not min_duration_s<=src_duration<=max_duration_s:
   raise Problem(duration_error)
  subprocess.run(
   ['ffmpeg','-v','error','-y','-protocol_whitelist','file,pipe','-format_whitelist','mp3,wav,mov',
    '-i',str(src),'-vn','-ac','1','-ar','24000','-c:a','libmp3lame','-b:a','96k',str(dst)],
   capture_output=True,timeout=240,check=True
  )
  measure(dst)
  duration=float(json.loads(subprocess.check_output(
   ['ffprobe','-v','error','-show_entries','format=duration','-of','json',str(dst)],
   timeout=30
  ))['format']['duration'])
  if not min_duration_s<=duration<=max_duration_s:
   raise Problem(transcoded_duration_error)
  return duration
 except Problem:
  raise
 except (ValueError,KeyError,OSError,subprocess.SubprocessError):
  raise Problem('无法解码音频，或内容为静音；请选择 MP3、WAV、M4A') from None
