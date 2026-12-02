"""Independent user creation workflow; reuse custom audio/action publication."""
import copy,json
from .core import ROOT,Problem,available_models,qwen,render_writer_prompt
from .custom import writer_context,writer_result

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
  if action not in ('rewrite','continue') or type(locked_count)!=int or not 0<=locked_count<=len(data['lines']):raise Problem('生成方式或保留段数无效')
  if not data['instructions'].strip():raise Problem('请先填写创作需求')
  count=len(data['lines']) if action=='continue' else locked_count
  if data.get('timing_mode')=='sync_groups_v1' and 0<count<len(data['lines']) and data['lines'][count-1]['sync_group']==data['lines'][count]['sync_group']:raise Problem('同组台词须一起保留，请保留或重写完整的同步口号')
  # Never silently replace uploaded audio. It must be an explicitly retained prefix.
  if any(l['audio_source']=='upload' for l in data['lines'][count:]):raise Problem('上传音频必须保留，请增加保留段数或选择续写')
  locked=copy.deepcopy(data['lines'][:count])
  if any(not l['text'].strip() for l in locked):raise Problem('保留台词不能为空；上传音频请补充供模型承接的说明')
  if len(locked)>=16:raise Problem('已有 16 段，请减少保留内容')
  locked,spec=writer_context(data,locked)
  work={k:v for k,v in data.items() if k!='lines'}
  from .creation_audio import music_catalog,budget,choose_music
  context={'audio_budget':budget(data),'background_music_choices':music_catalog(),'work':work,'generation_spec':spec,'action':action,'locked_prefix':locked,'previous_draft_for_avoidance':data['lines'][count:] if action=='rewrite' else [],'profiles':[self.studio.role_map[r] for r in [data['main_role'],data.get('partner')] if r]}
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
  out['title']=(result.get('title','')[:60] if isinstance(result.get('title'),str) else '') or data.get('title') or data['instructions'].strip().split('\n')[0][:24]
  out['background_music']=result.get('background_music') if result.get('background_music') in music_catalog() else choose_music(data['instructions'])
  return self.save(id,revision,out)
