"""Independent user creation workflow; reuse custom audio/action publication."""
import copy,json,logging
from .core import ROOT,Problem,available_models,qwen,render_writer_prompt
from .custom import writer_context,writer_result
from .tts_markup import EMOTIONS,validate_markup

class UserCreation:
 def __init__(self,studio,custom):
  self.studio=studio;self.custom=custom
  with studio.connect() as c:c.execute('CREATE TABLE IF NOT EXISTS user_creations(id TEXT PRIMARY KEY)')
 def get(self,id):
  with self.studio.connect() as c:
   if not c.execute('SELECT 1 FROM user_creations WHERE id=?',(id,)).fetchone():raise Problem('用户作品不存在',404)
  return self.custom.get(id)
 def list(self):
  with self.studio.connect() as c:ids={r[0] for r in c.execute('SELECT id FROM user_creations')}
  return {'works':[w for w in self.custom.list()['works'] if w['id'] in ids]}
 def save(self,id,revision,data):
  if id:self.get(id)
  if data.get('purpose','content')!='content':raise Problem('用户创作仅支持表演内容')
  w=self.custom.save(id,revision,data)
  with self.studio.connect() as c:c.execute('INSERT OR IGNORE INTO user_creations VALUES(?)',(w['id'],))
  return w
 def generate(self,id,revision,model,action='rewrite',locked_count=0,*,fixed_model=False,stage_callback=None):
  w=self.get(id);data=w['data']
  if w['revision']!=revision:raise Problem('作品已变化，请重新打开',409)
  if w['status'] in ('generating','publishing') or self.custom.group_lock.locked():raise Problem('作品正在处理中',409)
  if not fixed_model and model not in {m['id'] for m in available_models()}:raise Problem('请选择可用对白模型')
  if action not in ('rewrite','continue','refine') or type(locked_count)!=int or not 0<=locked_count<=len(data['lines']):raise Problem('生成方式或保留段数无效')
  if action!='refine' and not data['instructions'].strip():raise Problem('请先填写创作需求')
  if action=='refine' and not any(l.get('text','').strip() for l in data['lines']):raise Problem('请至少保留一段台词后再优化')
  count=0 if action=='refine' else (len(data['lines']) if action=='continue' else locked_count)
  if data.get('timing_mode')=='sync_groups_v1' and 0<count<len(data['lines']) and data['lines'][count-1]['sync_group']==data['lines'][count]['sync_group']:raise Problem('同组台词须一起保留，请保留或重写完整的同步口号')
  # Never silently replace uploaded audio. It must be an explicitly retained prefix.
  if any(l['audio_source']=='upload' for l in data['lines'][count:]):raise Problem('上传音频必须保留，请增加保留段数或选择续写')
  locked=copy.deepcopy(data['lines'][:count])
  if any(not l['text'].strip() for l in locked):raise Problem('保留台词不能为空；上传音频请补充供模型承接的说明')
  if len(locked)>=16:raise Problem('已有 16 段，请减少保留内容')
  locked,spec=writer_context(data,locked)
  work={k:v for k,v in data.items() if k!='lines'}
  from .creation_audio import music_catalog,budget,choose_music
  bgm_lib=getattr(self.studio,'bgm_library',None)
  bgm_choices=bgm_lib.catalog_for_llm() if bgm_lib is not None else music_catalog()
  bgm_names=bgm_lib.catalog_names() if bgm_lib is not None else music_catalog()
  context={'audio_budget':budget(data),'background_music_choices':bgm_choices,'work':work,'generation_spec':spec,'action':action,'locked_prefix':locked,'previous_draft_for_avoidance':data['lines'][count:] if action=='rewrite' else [],'profiles':[self.studio.role_map[r] for r in [data['main_role'],data.get('partner')] if r]}
  if action=='refine':context['current_draft']=copy.deepcopy(data['lines'])
  prompt=render_writer_prompt((ROOT/'prompts/user_creator.md').read_text()+'\n'+(ROOT/'prompts/pair_timing.md').read_text())
  messages=[{'role':'system','content':prompt},{'role':'user','content':json.dumps(context,ensure_ascii=False)}]
  if not self.studio.capacity.acquire(False):raise Problem('已有两项对白生成任务',429)
  try:
   result,_=self.studio.provider(messages) if self.studio.provider and self.studio.provider is not qwen else qwen(messages,model=model,temperature=.85)
   if stage_callback:stage_callback()
   if not isinstance(result,dict) or not isinstance(result.get('lines'),list) or not result['lines']:raise Problem('模型未返回有效台词，原稿已保留',502)
   # A separate editorial pass checks the actual candidate against the request,
   # rather than relying only on the writer's self-review instruction.
   review=(ROOT/'prompts/user_editor.md').read_text()+'\n'+prompt
   review_messages=[{'role':'system','content':review},{'role':'user','content':json.dumps({**context,'candidate':result['lines']},ensure_ascii=False)}]
   result,_=self.studio.provider(review_messages) if self.studio.provider and self.studio.provider is not qwen else qwen(review_messages,model=model,temperature=.35)
  finally:self.studio.capacity.release()
  if not isinstance(result,dict) or not isinstance(result.get('lines'),list) or not result['lines']:raise Problem('模型未返回有效台词，原稿已保留',502)
  if any(not isinstance(l,dict) for l in result['lines']):raise Problem('模型台词格式无效，原稿已保留',502)
  for line in result['lines']:
   chorus=data['performance_mode']=='pair' and type(line.get('sync_group'))==int and line.get('start_offset_ms')==0 and any(other is not line and other.get('sync_group')==line['sync_group'] and other.get('start_offset_ms')==0 and other.get('speaker_id')!=line.get('speaker_id') for other in result['lines'])
   if not isinstance(line.get('text'),str) or not (2 if chorus else 6)<=len(line['text'].strip())<=60:raise Problem('普通台词须为 6～60 字符，同步口号可为 2～60 字符，原稿已保留',502)
  out=writer_result(self.studio,data,locked,result)
  budget(out,enforce=True)
  raw_title=(result.get('title','') if isinstance(result.get('title'),str) else '').strip().rstrip('。！？!.,，、 ')
  fallback_title=data['instructions'].strip().split('\n')[0].strip().rstrip('。！？!.,，、 ')[:10]
  out['title']=raw_title[:10] if raw_title else ((data.get('title') or '').strip()[:60] or fallback_title)
  out['background_music']=data.get('background_music','') if action=='refine' and data.get('background_music') in bgm_names else ''
  return self.save(id,revision,out)
 def tag_tts_markup(self,data,model):
  """Generate fresh Aliyun Qwen TTS emotion and onomatopoeia tags right before synthesis."""
  updated=copy.deepcopy(data)
  tts_entries=[(idx,line) for idx,line in enumerate(updated.get('lines',[])) if line.get('audio_source','tts')=='tts' and line.get('text','').strip()]
  if not tts_entries:return updated
  input_lines=[]
  for pos,(_,line) in enumerate(tts_entries,1):
   entry={'index':pos,'speaker_id':line['speaker_id'],'text':line['text']}
   if 'sync_group' in line:entry['sync_group']=line['sync_group']
   if 'start_offset_ms' in line:entry['start_offset_ms']=line['start_offset_ms']
   input_lines.append(entry)
  sfx_items=[]
  scene_packages=[]
  sfx_lib=getattr(self.studio,'sfx_library',None)
  if sfx_lib is not None:
   role_dolls=[self.studio.role_map[r]['doll_id'] for r in [updated['main_role'],updated.get('partner')] if r in self.studio.role_map and self.studio.role_map[r].get('doll_id')]
   core_rows=sfx_lib.list(doll_ids=role_dolls or None,only_approved=True,tier='core',exclude_roles=('intro','outro'))['items']
   if not core_rows:
    core_rows=sfx_lib.list(doll_ids=role_dolls or None,only_approved=True,exclude_roles=('intro','outro'))['items']
   sfx_items=[{'tag':r['tag'],'title':r['title'],'role':r.get('role','foley'),'duration_s':round((r['duration_ms'] or 0)/1000,1)} for r in core_rows]
   scene_packages=[{'id':sp['id'],'name':sp['name'],'description':sp['description']} for sp in sfx_lib.scene_packages()]
  context={
   'work':{k:updated[k] for k in ('title','instructions','performance_mode','main_role','partner','background_music','scene_package') if k in updated},
   'profiles':[self.studio.role_map[r] for r in [updated['main_role'],updated.get('partner')] if r in self.studio.role_map],
   'lines':input_lines,
   **({'scene_packages':scene_packages} if scene_packages else {}),
   **({'available_sfx':sfx_items} if sfx_items else {}),
  }
  prompt=render_writer_prompt((ROOT/'prompts/tts_markup.md').read_text())
  messages=[{'role':'system','content':prompt},{'role':'user','content':json.dumps(context,ensure_ascii=False)}]
  def validate_rows(rows):
   applied={};errors=[]
   if not isinstance(rows,list) or len(rows)!=len(tts_entries):
    return applied,['返回段数必须与输入台词段数完全一致']
   for pos,((orig_idx,orig_line),item) in enumerate(zip(tts_entries,rows),1):
    if not isinstance(item,dict):
     errors.append(f'第 {pos} 段格式无效');continue
    emo=item.get('emotion','neutral')
    if not isinstance(emo,str) or emo not in EMOTIONS:
     errors.append(f'第 {pos} 段情绪无效：{emo}');continue
    raw_markup=item.get('qwen_tts_text','')
    if raw_markup:
     try:markup=validate_markup(raw_markup,orig_line['text'])
     except ValueError as exc:
      errors.append(f'第 {pos} 段标签校验失败：{exc}');continue
    else:
     markup=('['+emo+']' if emo!='neutral' else '')+orig_line['text']
    applied[orig_idx]={'emotion':emo,'qwen_tts_text':markup}
   return applied,errors
  applied={}
  proposed_sfx=[]
  chosen_scene=''
  if not self.studio.capacity.acquire(timeout=60):
   logging.getLogger(__name__).warning('Pre-TTS markup tagging skipped due to capacity timeout')
   return updated
  try:
   for attempt in range(2):
    result,_=self.studio.provider(messages) if self.studio.provider and self.studio.provider is not qwen else qwen(messages,model=model,temperature=.35)
    rows=result.get('lines') if isinstance(result,dict) else None
    candidate,errors=validate_rows(rows)
    if candidate:applied.update(candidate)
    if isinstance(result,dict) and isinstance(result.get('new_sfx'),list):
     proposed_sfx=result['new_sfx'][:3]
    if isinstance(result,dict) and isinstance(result.get('scene_package'),str):
     chosen_scene=result['scene_package'].strip()
    if not errors:break
    if attempt==0:
     messages.extend([
      {'role':'assistant','content':json.dumps(result,ensure_ascii=False)},
      {'role':'user','content':'标注校验失败：'+'；'.join(errors)+'。请修正后返回完整 JSON，严禁修改任何正文字符，只使用合法方括号标签。'},
     ])
  except Exception:
   logging.getLogger(__name__).warning('Pre-TTS markup tagging failed; falling back to existing line emotions',exc_info=True)
  finally:
   self.studio.capacity.release()
  if sfx_lib is not None and not updated.get('scene_package'):
   valid_sp=sfx_lib.valid_scene_package_ids()
   if chosen_scene in valid_sp:
    updated['scene_package']=chosen_scene
   else:
    # Keep empty for blessings / heartfelt messages so BGM stays clean and uncluttered
    updated['scene_package']=''
  if sfx_lib is not None and proposed_sfx:
   for item in proposed_sfx:
    if not isinstance(item,dict):continue
    tag=str(item.get('tag') or '').strip();title=str(item.get('title') or tag).strip();sfx_prompt=str(item.get('prompt') or '').strip()
    if not tag or not sfx_prompt:continue
    try:sfx_lib.create_pending_from_llm(tag,title,sfx_prompt,doll_ids=None)
    except Exception:logging.getLogger(__name__).warning('Auto-generating pending SFX %s failed',tag,exc_info=True)
  for orig_idx,patch in applied.items():
   updated['lines'][orig_idx]['emotion']=patch['emotion']
   updated['lines'][orig_idx]['qwen_tts_text']=patch['qwen_tts_text']
  return updated
