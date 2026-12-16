#!/usr/bin/env python3
"""Build an immutable device continuation from explicitly selected studio audio.
No inference, SSH, firmware changes, or live binding changes.
"""
import argparse, hashlib, json, os, shutil, subprocess, sys, tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
PEER=Path(os.environ.get('STUDIO_DEVICE_SERVICE_ROOT',ROOT.parent/'aliyun_realtime_mock'))
sys.path.insert(0,str(PEER))
sys.path.insert(0,str(ROOT))
from studio.audio_publish import normalize
from studio.timing import schedule
from studio.native_registry import original as original_entry,opener,script_id
from studio.woody_speech_motion import generate_speech_action
from studio.speech_gesture import SpeechMotionState
from realtime_mock.authored_actions import match
from realtime_mock.peer_greetings import read_pack, resolve

def build(snapshot, peer_root, version, output_root=None):
 snapshot=Path(snapshot);peer_root=Path(peer_root)
 if not 50002<=version<=65535:raise ValueError('A new version >= 50002 is required')
 data=json.loads(snapshot.read_text());draft=data['draft'];rows=draft['data']['lines']
 custom=data.get('custom_work_id');work=draft['data']
 if custom:
  from studio.custom import validate
  from types import SimpleNamespace
  roles=json.loads((ROOT/'data/roles.json').read_text())
  work=validate(SimpleNamespace(role_map={r['id']:r for r in roles}),work,True)
  sid=1;entry=None
  original={'id':'wb_greeting_01','title':work.get('title',''),'roles':list(dict.fromkeys(r['speaker_id'] for r in rows)),
   'creation_mode':'custom','performance_mode':work['performance_mode'],'main_role':work['main_role'],'purpose':work['purpose']}
  if len(rows)!=len(data['speech']):raise ValueError('Incomplete custom audio')
 else:
  sid=script_id(draft['source'],draft['partner']);entry=original_entry(draft['source'],draft['partner'])
  original={'id':f'wb_greeting_{sid:02d}','title':work.get('title',''),'roles':[entry['role_id']] if draft['partner']=='solo' else [draft['partner'],entry['role_id']],
            'opener':opener(draft['source'],draft['partner'])}
  if draft['partner']=='solo':original.update(performance_mode='solo',main_role=entry['role_id'])
  original.update({k:work[k] for k in ('premise','instructions','creative_intent','variant_id') if k in work})
  if len(rows)!=4 or len(data['speech'])!=4:raise ValueError('Four complete dialogue/audio lines are required')
  if len({r['model'] for r in data['speech']})!=1:raise ValueError('All four lines must use the selected audio model')
 output_root=Path(output_root or peer_root);output_root.mkdir(parents=True,exist_ok=True)
 target=output_root/f'v{version}'
 if target.exists():raise ValueError('Published versions cannot be overwritten')
 timing=schedule(work)
 original.update(timing)
 previous={};lines=[];speech_states={};timeline_cursor=0;group_id=None;group_end=0
 with tempfile.TemporaryDirectory(prefix='.studio-publish-',dir=output_root) as temporary:
  stage=Path(temporary);script_dir=stage/original['id'];script_dir.mkdir()
  for i,(row,audio) in enumerate(zip(rows,data['speech']),1):
   if (audio['index']!=i or audio['model'] not in (('seed-audio-1.0','cosyvoice-v3.5-plus','qwen-audio-3.1-tts-flash','upload') if custom else ('seed-audio-1.0','cosyvoice-v3.5-plus','qwen-audio-3.1-tts-flash')) or
       any(audio[k]!=row[k] for k in ('speaker_id','text')) or
       audio['emotion']!=(row['emotion'] if audio['model']!='cosyvoice-v3.5-plus' else 'neutral')):
    raise ValueError('Ready Volc audio does not match current dialogue')
   role=row['speaker_id']
   expected_role=entry['role_id'] if not custom and draft['partner']=='solo' else draft['partner'] if i%2 else draft['source'].split('-')[0]
   if not custom and role!=expected_role:raise ValueError('Unexpected speaker order')
   name=f'{i:02d}_{role}.mp3'
   if audio['file']!=name:raise ValueError('Invalid audio path')
   source=snapshot.parent/name;raw=source.read_bytes()
   if len(raw)!=audio['bytes'] or hashlib.sha256(raw).hexdigest()!=audio['sha256']:raise ValueError('Audio integrity failure')
   probe=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_entries','format=duration:stream=codec_name','-of','json',str(source)]))
   duration=round(float(probe['format']['duration'])*1000)
   is_solo=(work.get('performance_mode')=='solo') if custom else (draft['partner']=='solo')
   max_duration=50000 if (role=='woody' and is_solo) else 30000
   if not 500<=duration<=max_duration or abs(duration-audio['duration_ms'])>50 or any(s['codec_name']!='mp3' for s in probe['streams']):raise ValueError('Audio exceeds authored-motion budget')
   reference=(ROOT/'assets/native'/f'{role}-action-01/original.mp3') if custom else ROOT/'assets/native'/entry['audio_file']
   processed=stage/name
   normalization=normalize(source,reference,processed)
   source=processed;raw=source.read_bytes()
   duration=round(float(json.loads(subprocess.check_output(['ffprobe','-v','error','-show_entries','format=duration','-of','json',str(source)]))['format']['duration'])*1000)
   gap_ms=0 if work.get('background_music') else 280
   if timing:
    if row['sync_group']!=group_id:
     timeline_cursor=group_end+(gap_ms if group_id is not None else 0);group_id=row['sync_group']
    line_start=timeline_cursor+row['start_offset_ms'];group_end=max(group_end,line_start+duration)
   else:
    line_start=timeline_cursor;timeline_cursor+=duration+gap_ms
   state=speech_states.setdefault(role,SpeechMotionState())
   if not is_solo:
    state.partner_side=1 if role==original['roles'][0] else -1
    state.answering=i>1 and rows[i-2]['speaker_id']!=role and rows[i-2].get('text','').rstrip().endswith(('？','?','吗','呢'))
   prov=audio.get('provider') or {}
   speech_win=(prov.get('speech_start_ms'),prov.get('speech_end_ms')) if ('speech_start_ms' in prov or 'speech_end_ms' in prov) else None
   binary,diagnostics=generate_speech_action(source,duration,role=role,emotion=row.get('emotion','neutral'),text=row.get('text',''),tts_markup=row.get('qwen_tts_text',''),audio_code=0x0201,seed_material=f"{hashlib.sha256(raw).hexdigest()}:{i}:{row.get('emotion','neutral')}:{row.get('text','')}",motion_state=state,timeline_start_ms=line_start,speech_window_ms=speech_win)
   previous[role]=diagnostics['source_action']
   binary=bytearray(binary);binary[57:59]=b'\x02\x01'
   relative=f"{original['id']}/{name}";action_file=str(Path(relative).with_suffix('.bin'))
   shutil.copyfile(source,stage/relative);source.unlink();(stage/action_file).write_bytes(binary)
   lines.append({'index':i,**row,'file':relative,'sha256':hashlib.sha256(raw).hexdigest(),'bytes':len(raw),'normalization':normalization,'audio_duration_ms':duration,'duration_ms':duration+10000,'playback_type':'generated_url',
     'action':{'file':action_file,'sha256':hashlib.sha256(binary).hexdigest(),'bytes':len(binary)},'action_diagnostics':diagnostics,
     'studio_audio_fingerprint':audio['fingerprint']})
  if custom:
   for role in original['roles']:
    if not work.get('background_music') and sum(l['bytes']+1 for l in lines if l['speaker_id']==role)>2*1024*1024:raise ValueError('单角色音频总量超过设备 2 MB 预加载预算，请缩短台词或减少段数')
  manifest={'schema_version':2 if timing else 1,'pack_id':'woody_buzz_peer_greetings','version':version,'gap_ms':280,'model':data['speech'][0]['model'],'kind':'native_opener_continuations','runtime_model_requests':0,'user_microphone':False,
   'studio':{'source':draft['source'],'partner':draft['partner'],'draft_revision':draft['revision'],'publication_fingerprint':data.get('publication_fingerprint',''),'content_id':'cp-'+hashlib.sha256((draft['source']+'/'+draft['partner']+'/'+data['publication_fingerprint']).encode()).hexdigest()[:32]},
   'scripts':[{**original,'lines':lines}]}
  if not custom and draft['partner']=='solo':
   manifest['kind']='native_solo_continuations'
   if entry['audio_bytes']+sum(l['bytes']+1 for l in lines)>2*1024*1024:raise ValueError('原声和单角色续演音频超过设备 2 MB 预加载预算')
  if custom:
   manifest['kind']='custom_content';manifest['studio']['custom_work_id']=custom
  if data.get('batch_entry_id'):manifest['studio']['batch_entry_id']=data['batch_entry_id']
  schedule({**original,'lines':lines})
  (stage/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
  stage.rename(target)
 try:
  _,wire=read_pack(output_root,version)
  for line in wire[sid]['lines']:
   for asset in (line,line['action']):resolve(output_root,f"v{version}/"+asset['file'])
 except Exception:
  shutil.rmtree(target);raise
 return {'version':version,'script_id':sid,'draft_revision':draft['revision'],'lines':len(lines),'binding':{f'50001:{sid}':{'version':version,'script_id':sid}},'actions':[{'speaker':l['speaker_id'],'source':l['action_diagnostics']['source_action'],'duration_ms':l['audio_duration_ms']} for l in lines]}
if __name__=='__main__':
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--snapshot',type=Path,required=True);p.add_argument('--peer-root',type=Path,default=PEER/'assets/peer-greetings');p.add_argument('--version',type=int,required=True);p.add_argument('--output-root',type=Path);a=p.parse_args();print(json.dumps(build(a.snapshot,a.peer_root,a.version,a.output_root),ensure_ascii=False,indent=2))
