"""Bounded two-role sync groups; no network, inference or playback side effects."""
import hashlib,json
MODE='sync_groups_v1'
CAPABILITY='pair_sync_groups_v1'
def schedule(data):
 mode=data.get('timing_mode','serial')
 rows=data['lines']
 if mode not in ('serial',MODE):raise ValueError('未知播放时序模式')
 if mode=='serial':
  if any('sync_group' in r or 'start_offset_ms' in r for r in rows):raise ValueError('同步编排须启用双机同步模式')
  return {}
 if data.get('performance_mode')=='solo' or len({r['speaker_id'] for r in rows})!=2:raise ValueError('同步组仅支持两个角色')
 previous=0;members=[];offsets=[];cues=[]
 for row in rows:
  group=row.get('sync_group');offset=row.get('start_offset_ms')
  if type(group)!=int or not 1<=group<=16 or type(offset)!=int or not 0<=offset<=30000:raise ValueError('组号或起播偏移无效')
  if group!=previous:
   if group!=previous+1 or (offsets and min(offsets)!=0):raise ValueError('组号必须连续且每组至少一句从零开始')
   previous=group;members=[];offsets=[]
  if row['speaker_id'] in members or len(members)>=2:raise ValueError('同组每个角色最多一句')
  members.append(row['speaker_id']);offsets.append(offset)
  duration=row.get('audio_duration_ms')
  if duration is not None and (type(duration)!=int or not 500<=duration<=30000 or offset+duration>60000):raise ValueError('同步片段时长超出预算')
  cues.append([row['speaker_id'],group,offset])
 if not offsets or min(offsets)!=0:raise ValueError('每组至少一句从零开始')
 digest=hashlib.sha256(json.dumps(cues,separators=(',',':')).encode()).hexdigest()
 return {'timing_mode':MODE,'required_capabilities':[CAPABILITY],'timing_sha256':digest}
def preserve(data,result):
 meta=schedule(data)
 if meta:
  result['timing_mode']=MODE
  for src,dst in zip(data['lines'],result['lines']):
   dst.update(sync_group=src['sync_group'],start_offset_ms=src['start_offset_ms'])
 return result
