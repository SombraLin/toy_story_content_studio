"""Explicit custom creation, uploaded clips and immutable publication preparation."""
from .motion_v5 import motion_revision
from .staff import audited_target
import copy,hashlib,json,logging,math,os,re,shutil,subprocess,tempfile,threading,time,uuid
from pathlib import Path
from .core import Problem,bounded,clean_generated_line,qwen,available_models,ROOT
from .doll_motion import INTENSITIES,MOTION_TYPES,generate_doll_motion
from .motion_library import normalize_style
from .tts_markup import EMOTIONS,validate_markup

def validate(studio,data,complete=False):
 if not isinstance(data,dict):raise Problem('作品须为对象')
 main=data.get('main_role');partner=data.get('partner') or None;mode=data.get('performance_mode','solo')
 if not isinstance(main,str) or not isinstance(mode,str) or (partner is not None and not isinstance(partner,str)) or main not in studio.role_map or mode not in ('solo','pair') or (mode=='solo' and partner) or (mode=='pair' and (partner not in studio.role_map or partner==main)):raise Problem('角色或表演人数无效')
 result={'creation_mode':'custom','performance_mode':mode,'main_role':main,'partner':partner,'title':bounded(data.get('title',''),100,'标题'),'instructions':bounded(data.get('instructions',data.get('background','')),5000,'创作要求')}
 purpose=data.get('purpose','content')
 if purpose not in ('content','greeting') or (purpose=='greeting' and mode!='pair'):raise Problem('打招呼内容必须选择双角色')
 result['purpose']=purpose
 if 'background_music' in data:
  bgm_val=str(data.get('background_music') or '').strip()
  if bgm_val:
   from .creation_audio import validate_music
   result['background_music']=validate_music(bgm_val,getattr(studio,'data_dir',None))
  else:
   result['background_music']=''
 if 'scene_package' in data and data['scene_package'] is not None:
  sp=str(data.get('scene_package') or '').strip()
  if sp:
   sfx_lib=getattr(studio,'sfx_library',None)
   if sfx_lib is not None:
    valid_sp=sfx_lib.valid_scene_package_ids()
   else:
    pkg_file=ROOT/'data'/'sfx_scene_packages.json'
    valid_sp={x['id'] for x in json.loads(pkg_file.read_text(encoding='utf-8')).get('scene_packages',[]) if x.get('id')} if pkg_file.is_file() else set()
   if sp not in valid_sp:raise Problem('无效的场景包装模板')
   result['scene_package']=sp
  else:
   result['scene_package']=''
 rows=data.get('lines',[])
 if not isinstance(rows,list) or not 1<=len(rows)<=16:raise Problem('需要 1～16 段台词')
 result['lines']=[];roles=set()
 for row in rows:
  if not isinstance(row,dict) or row.get('speaker_id') not in {main,partner}:raise Problem('台词角色不属于本作品')
  row=clean_generated_line(row);role=row['speaker_id'];roles.add(role)
  text=bounded(row.get('text',''),140,'台词',complete and row.get('audio_source','tts')!='upload')
  if any(c in text for c in '（）()[]【】') or re.search(r'https?://',text):raise Problem('台词不能包含舞台说明或 URL')
  emotion=row.get('emotion','neutral');kind=row.get('audio_source','tts')
  if emotion not in EMOTIONS or kind not in ('tts','upload'):raise Problem('无效语气或音频来源')
  line={'speaker_id':role,'text':text,'emotion':emotion,'audio_source':kind}
  if row.get('qwen_tts_text'):
   try:line['qwen_tts_text']=validate_markup(row['qwen_tts_text'],text)
   except ValueError as exc:raise Problem(str(exc)) from None
  if kind=='upload':
   asset=row.get('audio_asset_id','')
   if not isinstance(asset,str) or not re.fullmatch(r'[a-f0-9]{64}',asset):raise Problem('请先上传音频')
   line['audio_asset_id']=asset
  result['lines'].append(line)
 is_pair_music=(mode=='pair' and purpose=='content' and len(result['lines'])==1 and result['lines'][0].get('audio_source')=='upload')
 if purpose=='greeting' and (len(rows)!=2 or roles!={main,partner}):raise Problem('打招呼对白需要两个角色各一句，共两句')
 if complete and not is_pair_music and roles!={main,partner} - {None}:raise Problem('双角色作品必须两位角色都发声')
 if 'dual_focus_segments' in data and isinstance(data['dual_focus_segments'],list):
  result['dual_focus_segments']=copy.deepcopy(data['dual_focus_segments'])
 if 'dual_timeline_text' in data and isinstance(data['dual_timeline_text'],str):
  result['dual_timeline_text']=data['dual_timeline_text'][:8000]
 if 'dual_algorithm' in data and data['dual_algorithm'] is not None:
  from .dual_dance import normalize_dual_algorithm
  result['dual_algorithm']=normalize_dual_algorithm(data['dual_algorithm'])
 if data.get('dual_instruments') is not None:
  if mode!='pair':raise Problem('乐器绑定仅用于双角色作品')
  from .instrument_motion import normalize_instruments
  result['dual_instruments']=normalize_instruments(data['dual_instruments'],main,partner)
 if result.get('dual_algorithm')=='dual_accompaniment':
  from .instrument_motion import normalize_instruments
  result['dual_instruments']=normalize_instruments(result.get('dual_instruments'),main,partner)
 if 'motion_style' in data and data['motion_style'] is not None:
  ms=data['motion_style']
  result['motion_style']=normalize_style(ms,main,mode)
  if result['motion_style'].get('algorithm') in ('buzz_arrangement_d','buzz_arrangement_d2','buzz_arrangement_d3'):
   plan=result['motion_style']['arrangement']
   if plan['mode']=='manual' and len(rows)!=1:raise Problem('手动音乐编排每个作品只支持一条完整音轨')
   if complete and plan['mode']=='manual' and not plan['accents_ms']:raise Problem('请先填写重点重音，或切换自动分析')
   if complete and plan.get('audio_id') and plan['audio_id']!=result['lines'][0].get('audio_asset_id'):raise Problem('音频已改变，请重新确认编排标记')
 if 'audio_edit' in data and data['audio_edit'] is not None:
  ae=data['audio_edit']
  if not isinstance(ae,dict) or not re.fullmatch(r'[a-f0-9]{64}',str(ae.get('source_asset_id',''))):raise Problem('无效音频编辑参数')
  result['audio_edit']=copy.deepcopy(ae)
 from .timing import preserve
 try:return preserve(data,result)
 except ValueError as exc:raise Problem(str(exc)) from None

def duet_groups(lines):
 groups={}
 for line in lines:
  if line.get('start_offset_ms')==0:groups.setdefault(line.get('sync_group'),set()).add(line['speaker_id'])
 return any(len(roles)==2 for roles in groups.values())

def writer_context(data,locked):
 """Keep authored clips intact; reserve their groups before generated scenes."""
 locked=copy.deepcopy(locked)
 pair=data['performance_mode']=='pair'
 if pair:
  if data.get('timing_mode')!='sync_groups_v1':
   for i,line in enumerate(locked,1):line.update(sync_group=i,start_offset_ms=0)
  else:
   # Blank placeholders are not playable prefix clips. Compact their missing
   # groups and rebase an occupied group's origin, preserving relative timing.
   groups={}
   for line in locked:groups.setdefault(line['sync_group'],[]).append(line)
   for number,rows in enumerate(groups.values(),1):
    origin=min(line['start_offset_ms'] for line in rows)
    for line in rows:line.update(sync_group=number,start_offset_ms=line['start_offset_ms']-origin)
  next_group=locked[-1]['sync_group']+1 if locked else 1
  if len(locked)>14 and not duet_groups(locked):raise Problem('双机同播需要给两位角色各留一段，请将已有台词减少至 14 段以内')
  spec={'timing_mode':'sync_groups_v1','first_sync_group':next_group,'max_new_lines':16-len(locked),'require_simultaneous_group':not duet_groups(locked)}
 else:spec={'timing_mode':'serial','max_new_lines':16-len(locked)}
 return locked,spec

def writer_result(studio,data,locked,result):
 if not isinstance(result,dict) or not isinstance(result.get('lines'),list) or not result['lines'] or any(not isinstance(l,dict) for l in result['lines']):raise Problem('模型未返回有效台词列表，请重新生成',502)
 generated=[dict(l,audio_source='tts') for l in result['lines']]
 # Uploaded identities belong only to the locked prefix, never to the writer.
 for line in generated:line.pop('audio_asset_id',None)
 output={**data,'lines':locked+generated}
 if data['performance_mode']=='pair':
  output['timing_mode']='sync_groups_v1'
  first=locked[-1]['sync_group']+1 if locked else 1
  if generated[0].get('sync_group')!=first:raise Problem('模型返回的同步组未衔接已有开场，请重新生成',502)
 try:clean=validate(studio,output,True)
 except Problem as exc:raise Problem('模型返回的对白或同步编排无效：'+str(exc),502) from None
 if data['performance_mode']=='pair' and not duet_groups(clean['lines']):raise Problem('模型未生成两位角色同时开口的段落，请重新生成',502)
 return clean

def view(studio,work):
 data=work['data'];v=copy.copy(studio);source='custom-'+work['id'];partner=data.get('partner') or ''
 v.sources={**studio.sources,source:{'role_id':data['main_role']}}
 v.pair=lambda s,p:v.sources[source] if (s,p)==(source,partner) else (_ for _ in ()).throw(Problem('作品角色不匹配'))
 v.draft=lambda s,p,c=None:{**copy.deepcopy(data),'revision':work['revision']}
 v.card=lambda s,c=None:{'transcript':'','mainline':data['instructions']}
 return v,source,partner

class Custom:
 def __init__(self,studio,publisher):
  self.studio=studio;self.publisher=publisher;self.lock=threading.Lock();self.group_lock=threading.Lock()
  self.upload_dir=studio.data_dir/'uploads';self.upload_dir.mkdir(exist_ok=True)
  self.free_dir=studio.data_dir/'custom-free';self.free_dir.mkdir(exist_ok=True)
  with studio.connect() as c:
   c.execute('CREATE TABLE IF NOT EXISTS custom_works(id TEXT PRIMARY KEY,revision INTEGER,data TEXT,status TEXT,model TEXT,rate REAL,job_id TEXT,error TEXT,created REAL)')
   c.execute('CREATE TABLE IF NOT EXISTS custom_groups(id TEXT PRIMARY KEY,work_ids TEXT,status TEXT,error TEXT,created REAL)')
   c.execute("CREATE TABLE IF NOT EXISTS custom_free_contents(content_id TEXT PRIMARY KEY,work_id TEXT,doll_id TEXT,title TEXT,duration_ms INTEGER,enabled INTEGER,folder TEXT,meta TEXT,created REAL,published_at REAL,visible_sns TEXT NOT NULL DEFAULT '')")
   c.execute("CREATE TABLE IF NOT EXISTS custom_pair_free_contents(content_id TEXT PRIMARY KEY,work_id TEXT,main_doll_id TEXT,partner_doll_id TEXT,title TEXT,duration_ms INTEGER,enabled INTEGER,folder TEXT,meta TEXT,created REAL,published_at REAL,visible_sns TEXT NOT NULL DEFAULT '')")
   cols={r['name'] for r in c.execute('PRAGMA table_info(custom_free_contents)').fetchall()}
   if 'visible_sns' not in cols:
    c.execute("ALTER TABLE custom_free_contents ADD COLUMN visible_sns TEXT NOT NULL DEFAULT ''")
   c.execute("UPDATE custom_groups SET status='interrupted',error='服务重启，请重试' WHERE status IN ('generating','publishing')")
   c.execute("UPDATE custom_works SET status='failed',error='服务重启，请重试' WHERE status IN ('generating','publishing')")
 def get(self,id):
  with self.studio.connect() as c:r=c.execute('SELECT * FROM custom_works WHERE id=?',(id,)).fetchone()
  if not r:raise Problem('作品不存在',404)
  w=dict(r);w['data']=json.loads(w['data']);w['audio']=[];w['motions']=[]
  v,source,partner=view(self.studio,w)
  for i,line in enumerate(w['data']['lines'],1):
   if line['audio_source']=='upload':
    try:w['audio'].append(self.upload_info(line['audio_asset_id']))
    except Problem:
     if w['status']=='ready':w['audio'].append(None)
     else:raise
   elif w['model']:
    try:fp,_=v.speech_input(source,partner,i,w['model'],w['rate']);w['audio'].append(v.speech_ready(fp))
    except Problem:w['audio'].append(None)
   else:w['audio'].append(None)
  if w['data'].get('performance_mode')=='pair':
   from .instrument_motion import instrument_options,default_instrument
   w['dual_instrument_options']={r:instrument_options(r) for r in (w['data']['main_role'],w['data']['partner'])}
   w['dual_instrument_defaults']={r:default_instrument(r) for r in w['dual_instrument_options']}
  if w['job_id']:
   job_dir=self.studio.data_dir/'publication-jobs'/w['job_id']
   app_manifest=job_dir/'app-free/manifest.json'
   pair_manifest=job_dir/'pair-app-free/manifest.json'
   if pair_manifest.exists():
    m=json.loads(pair_manifest.read_text());w['publish_channel']='pair_app_free'
    w['pair_manifest']=m
    w['dual_focus_segments']=m.get('focus_segments') or []
    w['motions']=[{'index':1,'duration_ms':m['duration_ms'],'source_action':'dual_instrument_focus','continuous':True,'diagnostics':m.get('diagnostics') or {},'url':f"custom-preview/{w['id']}/1.mp3"}]
   elif app_manifest.exists():
    m=json.loads(app_manifest.read_text());w['publish_channel']='app_free'
    w['motions']=[{'index':l['index'],'duration_ms':l['audio_duration_ms'],'source_action':l['action_diagnostics'].get('source_action',l['action_diagnostics'].get('algorithm','')),'continuous':l['action_diagnostics'].get('continuous',True),'diagnostics':l['action_diagnostics'],'url':f"custom-preview/{w['id']}/{l['index']}.mp3"} for l in m['lines']]
   else:
    paths=list((job_dir/'pack').glob('v*/manifest.json'))
    if len(paths)==1:
     m=json.loads(paths[0].read_text());w['publish_channel']='peer_greetings'
     w['motions']=[{'index':l['index'],'duration_ms':l['audio_duration_ms'],'source_action':l['action_diagnostics']['source_action'],'continuous':l['action_diagnostics']['continuous'],'diagnostics':l['action_diagnostics'],'url':f"custom-preview/{w['id']}/{l['index']}.mp3"} for l in m['scripts'][0]['lines']]
  if w['job_id']:
   mix_path=self.studio.data_dir/'publication-jobs'/w['job_id']/'pack/mix.json'
   if mix_path.is_file():w['mix']={**json.loads(mix_path.read_text()),'preview_url':f"user-mix-preview/{w['id']}.mp3"}
  w['motion_stale']=w['status']=='ready' and (not w['motions'] or any(
   m.get('diagnostics',{}).get('motion_revision')!=motion_revision() for m in w['motions']))
  return w
 def list(self):
  with self.studio.connect() as c:rows=list(c.execute('SELECT id,revision,data,status,error FROM custom_works ORDER BY created DESC LIMIT 200'))
  with self.studio.connect() as c:groups=[dict(r) for r in c.execute('SELECT id,status,error,created FROM custom_groups ORDER BY created DESC LIMIT 100')]
  return {'works':[{**dict(r),'data':json.loads(r['data'])} for r in rows],'groups':groups}
 def save(self,id,revision,data):
  if self.group_lock.locked():raise Problem('自定义批次正在处理中，请完成后编辑',409)
  clean=validate(self.studio,data);id=id or str(uuid.uuid4())
  try:
   if not isinstance(id,str) or str(uuid.UUID(id))!=id:raise ValueError()
  except (ValueError,AttributeError):raise Problem('无效作品 ID') from None
  self._check_upload_durations(clean)
  with self.studio.connect() as c:
   c.execute('BEGIN IMMEDIATE');old=c.execute('SELECT revision,status FROM custom_works WHERE id=?',(id,)).fetchone()
   if type(revision)!=int or revision!=(old['revision'] if old else 0):raise Problem('作品已变化，请重新打开',409)
   if old and old['status'] in ('generating','publishing'):raise Problem('作品正在处理中',409)
   c.execute('INSERT OR REPLACE INTO custom_works VALUES(?,?,?,?,?,?,?,?,?)',(id,revision+1,json.dumps(clean,ensure_ascii=False),'draft',None,None,None,None,time.time()))
  return self.get(id)
 def _check_upload_durations(self,clean):
  is_solo=clean['performance_mode']=='solo'
  is_pair_music=(clean['performance_mode']=='pair' and clean.get('purpose','content')=='content' and len(clean['lines'])==1 and clean['lines'][0].get('audio_source')=='upload')
  max_ms=1800000 if is_solo else (300000 if is_pair_music else 30000)
  for line in clean['lines']:
   if line['audio_source']=='upload':
    info=self.upload_info(line['audio_asset_id'])
    if info['duration_ms']>max_ms:
     raise Problem('单人模式每段音频最长 30 分钟' if is_solo else ('双角色伴舞音频最长 5 分钟' if is_pair_music else '双角色每段音频最长 30 秒；长音频请选择单人模式导入用于 App 点播'))
 def upload_info(self,asset):
  if not isinstance(asset,str) or not re.fullmatch(r'[a-f0-9]{64}',asset):raise Problem('无效音频标识')
  try:
   info=json.loads((self.upload_dir/(asset+'.json')).read_text());raw=(self.upload_dir/(asset+'.mp3')).read_bytes()
   if len(raw)!=info['bytes'] or hashlib.sha256(raw).hexdigest()!=info['sha256']:raise ValueError()
   return {**info,'url':'custom-media/'+asset+'.mp3','fingerprint':asset}
  except (OSError,ValueError,KeyError):raise Problem('上传音频不存在或已损坏',404) from None
 def upload(self,raw):
  if not 128<=len(raw)<=64*1024*1024:raise Problem('音频最大 64 MB',413)
  asset=hashlib.sha256(raw).hexdigest();original=self.upload_dir/(asset+'.original')
  if (self.upload_dir/(asset+'.mp3')).is_file() and (self.upload_dir/(asset+'.json')).is_file():
   try:return self.upload_info(asset)
   except Problem:pass
  with tempfile.TemporaryDirectory(dir=self.upload_dir) as tmp:
   src=Path(tmp)/'input';dst=Path(tmp)/'audio.mp3';src.write_bytes(raw)
   from .audio_publish import transcode_uploaded_audio
   duration=transcode_uploaded_audio(src,dst,.5,1800,'单段音频须在 0.5 秒～30 分钟之间','转码后时长须在 0.5 秒～30 分钟之间')
   audio=dst.read_bytes();info={'bytes':len(audio),'sha256':hashlib.sha256(audio).hexdigest(),'duration_ms':round(duration*1000),'model':'upload'}
   if not original.exists():original.write_bytes(raw)
   # Content-addressed, deterministic output; publish only after metadata exists.
   dst.replace(self.upload_dir/(asset+'.mp3'));(self.upload_dir/(asset+'.json')).write_text(json.dumps(info))
  return self.upload_info(asset)
 def generate(self,id,revision,model,*,mode='generate',feedback=''):
  if self.group_lock.locked():raise Problem('自定义批次正在处理中',409)
  w=self.get(id)
  if w['status'] in ('generating','publishing'):raise Problem('作品正在处理中',409)
  if w['revision']!=revision:raise Problem('作品版本已变化',409)
  if model not in {m['id'] for m in available_models()}:raise Problem('请选择可用对白模型')
  if w['data'].get('purpose')=='greeting':raise Problem('请直接填写两个角色各一句打招呼台词，再生成音频与动作')
  clean_mode=str(mode or 'generate').strip().lower()
  if clean_mode not in ('generate','refine'):raise Problem('无效生成模式')
  clean_feedback=str(feedback or '').strip()[:2000]
  if clean_mode=='refine' and not clean_feedback:raise Problem('请填写自然语言优化要求，例如：把语气改得更俏皮、增加反转或调整音效')
  locked=[]
  current_lines=[]
  if clean_mode=='refine':
   # In refine mode, only retain leading uploaded audio clips as locked prefix; all TTS lines can be revised.
   prefix_done=False
   for line in w['data']['lines']:
    if not prefix_done and line.get('audio_source')=='upload':
     if not line.get('text'):raise Problem('请先补充上传音频的台词／声音说明，供模型承接')
     locked.append(line)
    else:
     prefix_done=True
     if line.get('text','').strip():
      current_lines.append(line)
   if not current_lines:raise Problem('当前还没有可优化的对白文本，请先生成或填写对白')
  else:
   for i,line in enumerate(w['data']['lines']):
    if line['text'] or line['audio_source']=='upload':
     if line['audio_source']=='upload' and not line['text']:raise Problem('请先补充上传音频的台词／声音说明，供模型承接')
     locked.append(line)
   if len(locked)>=16:raise Problem('已有 16 段，请删除部分台词后续写')
  prompt=(ROOT/'prompts/custom_writer.md').read_text()+'\n'+(ROOT/'prompts/pair_timing.md').read_text()
  from .core import render_writer_prompt
  prompt=render_writer_prompt(prompt)
  locked,spec=writer_context(w['data'],locked)
  sfx_lib=getattr(self.studio,'sfx_library',None)
  sfx_items=[];scene_packages=[];valid_sfx_tags=set()
  if sfx_lib is not None:
   role_dolls=[self.studio.role_map[r]['doll_id'] for r in [w['data']['main_role'],w['data'].get('partner')] if r in self.studio.role_map and self.studio.role_map[r].get('doll_id')]
   core_rows=sfx_lib.list(doll_ids=role_dolls or None,only_approved=True,tier='core',exclude_roles=('intro','outro'))['items']
   if not core_rows:
    core_rows=sfx_lib.list(doll_ids=role_dolls or None,only_approved=True,exclude_roles=('intro','outro'))['items']
   sfx_items=[{'tag':r['tag'],'title':r['title'],'role':r.get('role','foley'),'duration_s':round((r['duration_ms'] or 0)/1000,1)} for r in core_rows]
   valid_sfx_tags=set(sfx_lib.tag_map().keys())
   scene_packages=[{'id':sp['id'],'name':sp['name'],'description':sp['description']} for sp in sfx_lib.scene_packages()]
  user_payload={
   'mode':clean_mode,
   'work':w['data'],
   'locked_prefix':locked,
   'generation_spec':spec,
   'profiles':[self.studio.role_map[r] for r in [w['data']['main_role'],w['data'].get('partner')] if r],
   **({'current_lines':current_lines,'refine_feedback':clean_feedback} if clean_mode=='refine' else {}),
   **({'scene_packages':scene_packages} if scene_packages else {}),
   **({'available_sfx':sfx_items} if sfx_items else {}),
  }
  messages=[{'role':'system','content':prompt},{'role':'user','content':json.dumps(user_payload,ensure_ascii=False)}]
  if not self.studio.capacity.acquire(False):raise Problem('已有两项对白生成任务',429)
  try:
   from .tts_markup import SFX_TAG
   for attempt in range(2):
    result,_=self.studio.provider(messages) if self.studio.provider and self.studio.provider is not qwen else qwen(messages,model=model)
    try:
     # Strip any hallucinated [sfx:unknown] tags so validation/playback stays clean
     if isinstance(result,dict) and isinstance(result.get('lines'),list) and valid_sfx_tags:
      for ln in result['lines']:
       if isinstance(ln,dict) and isinstance(ln.get('qwen_tts_text'),str):
        ln['qwen_tts_text']=SFX_TAG.sub(lambda m: m.group(0) if m.group(1) in valid_sfx_tags else '', ln['qwen_tts_text'])
     data=writer_result(self.studio,w['data'],locked,result)
     # Apply scene_package returned by LLM (keep user's pinned scene_package during initial generate unless empty; allow update on refine)
     if sfx_lib is not None and isinstance(result,dict):
      sp=str(result.get('scene_package') or '').strip()
      valid_sp=sfx_lib.valid_scene_package_ids()
      if sp in valid_sp and (clean_mode=='refine' or not data.get('scene_package')):
       data['scene_package']=sp
     break
    except Problem as exc:
     if exc.status!=502 or attempt:raise
     messages.extend([{'role':'assistant','content':json.dumps(result,ensure_ascii=False)},{'role':'user','content':'编排校验失败：'+str(exc)+'。请修正后返回完整的新台词 JSON，继续遵守 generation_spec；不要返回 locked_prefix。'}])
  finally:self.studio.capacity.release()
  return self.save(id,revision,data)
 def start(self,id,revision,model,rate,publish=False,_group=False,visible_sns=None):
  if self.group_lock.locked() and not _group:raise Problem('自定义批次正在处理中',409)
  if not self.lock.acquire(False):raise Problem('已有自定义任务处理中',409)
  try:
   w=self.get(id)
   if w['revision']!=revision or w['status'] in ('generating','publishing'):raise Problem('作品版本已变化或正在处理',409)
   if publish:
    if w['status'] not in ('ready','published') or not w['job_id']:raise Problem('动作设置已修改，请先生成动作，再发布')
    if w['status']=='published' and (self.studio.data_dir/'publication-jobs'/w['job_id']/'app-free/manifest.json').exists():w=self._clone_app_free(w)
    model=w['model'];rate=w['rate']
   else:
    validate(self.studio,w['data'],True)
    has_tts=any(line['audio_source']=='tts' for line in w['data']['lines'])
    if not has_tts:model='upload';rate=1.
    elif type(rate) not in (int,float) or rate not in (.8,1.,1.2):raise Problem('无效语速')
    for index,line in enumerate(w['data']['lines'],1):
     if line['audio_source']=='tts':
      v,s,p=view(self.studio,w);v.speech_input(s,p,index,model,rate)
   with self.studio.connect() as c:
    changed=c.execute("UPDATE custom_works SET status=?,job_id=?,error=NULL WHERE id=? AND revision=? AND status IN ('draft','ready','published','failed')",('publishing' if publish else 'generating',w['job_id'],id,revision)).rowcount
    if changed!=1:raise Problem('作品版本已变化，请刷新后重试',409)
   threading.Thread(target=audited_target(self._run,lambda:self.get(w['id'])),args=(w,model,rate,publish,visible_sns),daemon=True).start()
  except Exception:self.lock.release();raise
  return self.get(id)
 def _is_pair_music(self,work_data,clips):
  return (
   work_data['performance_mode']=='pair'
   and work_data.get('purpose','content')=='content'
   and len(clips)==1
   and len(work_data.get('lines') or [])==1
   and work_data['lines'][0].get('audio_source')=='upload'
  )
 def _needs_app_free(self,work_data,clips):
  if work_data['performance_mode']!='solo' or work_data.get('purpose','content')=='greeting':return False
  if work_data.get('background_music'):return False # User scenes stream bounded per-file chunks, not whole-scene preload.
  if work_data.get('motion_style') or work_data.get('audio_edit'):return True
  return sum(c['bytes']+1 for c in clips)>2*1024*1024 or any(c['duration_ms']>(50000 if c['speaker_id']=='woody' else 30000) or c['bytes']>1024*1024 for c in clips)
 def waveform(self,asset):
  info=self.upload_info(asset);cache=self.upload_dir/(asset+'.peaks.json')
  if cache.exists():return json.loads(cache.read_text())
  mp3=self.upload_dir/(asset+'.mp3')
  raw=subprocess.run(['ffmpeg','-v','error','-nostdin','-i',str(mp3),'-ac','1','-ar','8000','-f','f32le','-'],capture_output=True,check=True,timeout=120).stdout
  import struct
  n=len(raw)//4;samples=struct.unpack(f'<{n}f',raw[:n*4]) if n else ()
  step=max(1,math.ceil(n/2400));peaks=[]
  for i in range(0,n,step):
   chunk=samples[i:i+step];peaks.append([round(min(chunk),4),round(max(chunk),4)])
  result={'asset':asset,'duration':info['duration_ms']/1000.0,'peaks':peaks}
  cache.write_text(json.dumps(result));return result
 def _validate_edit_params(self,source_asset,edit):
  info=self.upload_info(source_asset);total=info['duration_ms']/1000.0
  start=float(edit.get('start',0));end=float(edit.get('end',total))
  gain_db=float(edit.get('gainDb',0));fade_in=float(edit.get('fadeIn',0));fade_out=float(edit.get('fadeOut',0))
  if not all(math.isfinite(v) for v in (start,end,gain_db,fade_in,fade_out)) or start<0 or end>total+.02 or end-start<.5:
   raise Problem('裁剪范围无效，至少保留 0.5 秒')
  end=min(end,total)
  if not -24<=gain_db<=18:raise Problem('增益范围须在 -24～+18 dB 之间')
  if fade_in<0 or fade_out<0 or fade_in+fade_out>(end-start):raise Problem('淡入与淡出时长之和不能超过裁剪后长度')
  gains=[]
  for g in (edit.get('gains') or []):
   gs,ge,gdb=float(g.get('start',0)),float(g.get('end',0)),float(g.get('db',0))
   if not all(math.isfinite(v) for v in (gs,ge,gdb)) or gs<0 or ge>total+.02 or ge-gs<.05 or not -24<=gdb<=18:
    raise Problem('选区增益参数无效（需 >=0.05 秒，-24～+18 dB）')
   if any(gs<a['end'] and ge>a['start'] for a in gains):raise Problem('增益选区不能重叠')
   gains.append({'start':gs,'end':min(ge,total),'db':gdb})
  if len(gains)>20:raise Problem('最多添加 20 段增益选区')
  return {'source_asset_id':source_asset,'start':round(start,3),'end':round(end,3),'gainDb':round(gain_db,2),'fadeIn':round(fade_in,3),'fadeOut':round(fade_out,3),'gains':gains}
 def _render_audio_edit(self,edit):
  src_mp3=self.upload_dir/(edit['source_asset_id']+'.mp3')
  length=edit['end']-edit['start'];filters=[]
  if edit['gains']:
   terms=[f"{g['db']}*max(0,min(1,min((t-{g['start']})/{min(.02,(g['end']-g['start'])/4)},({g['end']}-t)/{min(.02,(g['end']-g['start'])/4)})))" for g in edit['gains']]
   db_expr='+'.join(terms)
   filters.append(f"aeval=exprs='if(eq({db_expr},0),val(0),clip(val(0)*pow(10,({db_expr})/20),-0.98,0.98))':channel_layout=mono")
  if abs(edit['gainDb'])>1e-6:filters.append(f"volume={edit['gainDb']}dB")
  filters.append(f"atrim=start={edit['start']}:end={edit['end']},asetpts=PTS-STARTPTS")
  if edit['fadeIn']>0:filters.append(f"afade=t=in:d={edit['fadeIn']}")
  if edit['fadeOut']>0:filters.append(f"afade=t=out:st={max(0.0,length-edit['fadeOut'])}:d={edit['fadeOut']}")
  filters.append("alimiter=limit=0.94:attack=5:level=false")
  with tempfile.TemporaryDirectory(dir=self.upload_dir) as tmp:
   out=Path(tmp)/'edited.mp3'
   subprocess.run(['ffmpeg','-v','error','-y','-i',str(src_mp3),'-af',','.join(filters),'-ar','24000','-ac','1','-c:a','libmp3lame','-b:a','96k',str(out)],capture_output=True,timeout=240,check=True)
   return self.upload(out.read_bytes())
 def preview_audio_edit(self,asset,edit):
  clean=self._validate_edit_params(asset,edit);rendered=self._render_audio_edit(clean)
  return {'upload':rendered,'waveform':self.waveform(rendered['fingerprint'])}
 def apply_audio_edit(self,id,revision,payload):
  w=self.get(id)
  if w['revision']!=revision:raise Problem('作品版本已变化，请刷新重试',409)
  if w['data']['performance_mode']!='solo' or len(w['data']['lines'])!=1 or w['data']['lines'][0]['audio_source']!='upload':
   raise Problem('音轨编辑目前仅支持单人上传音频作品')
  line=w['data']['lines'][0];prev_edit=w['data'].get('audio_edit') or {}
  source_asset=payload.get('source_asset_id') or prev_edit.get('source_asset_id') or line['audio_asset_id']
  clean_edit=self._validate_edit_params(source_asset,payload)
  ms=payload.get('motion_style') or w['data'].get('motion_style') or {'type':'dialogue','intensity':'natural'}
  ms=normalize_style(ms,w['data']['main_role'],w['data']['performance_mode'])
  rendered=self._render_audio_edit(clean_edit)
  new_data=copy.deepcopy(w['data']);new_data['lines'][0]['audio_asset_id']=rendered['fingerprint']
  new_data['audio_edit']=clean_edit;new_data['motion_style']=ms
  saved=self.save(id,revision,new_data)
  if payload.get('auto_prepare',True):return self.start(saved['id'],saved['revision'],'upload',1.)
  return saved
 def _build_app_free(self,w,clips,fp,job):
  from .audio_publish import normalize
  from .content_tracks import compose_role_audio,motion_track,pcm_duration
  from .release_library import peer_api
  from .woody_speech_motion import generate_woody_speech_action
  peer_api()
  from realtime_mock.authored_actions import asset,expand,load,match
  from .dolls import doll_id_for_role
  data=w['data'];main=data['main_role'];doll_id=doll_id_for_role(main)
  peer=Path(os.getenv('STUDIO_DEVICE_SERVICE_ROOT',ROOT.parent/'aliyun_realtime_mock'))
  library,index=load(peer/'assets/action-library');pose=asset(library,index,index['dolls'][doll_id]['initial_file']).read_bytes()
  folder=self.studio.data_dir/'publication-jobs'/job;app_dir=folder/'app-free';(app_dir/'lines').mkdir(parents=True,exist_ok=True)
  from .speech_gesture import SpeechMotionState
  speech_states={}
  cues=[];audio_inputs=[];line_entries=[];cursor=0;prev_action=None
  for line,clip in zip(data['lines'],clips):
   role=line['speaker_id'];src=self.upload_dir/(line['audio_asset_id']+'.mp3') if line['audio_source']=='upload' else self.studio.audio_dir/(clip['fingerprint']+'.mp3')
   norm_rel='lines/'+clip['file'];norm_path=app_dir/norm_rel
   ref_audio=ROOT/'assets/native'/f'{role}-action-01/original.mp3'
   if not ref_audio.is_file():ref_audio=ROOT/'assets/native/buzz-action-01/original.mp3'
   norm_info=normalize(src,ref_audio,norm_path)
   span=max(500,((int(pcm_duration(norm_path)+.999)+49)//50)*50);start=((cursor+49)//50)*50
   ms=data.get('motion_style') or {'type':'dialogue','intensity':'natural'}
   prov=clip.get('provider') or {}
   speech_win=(prov.get('speech_start_ms'),prov.get('speech_end_ms')) if ('speech_start_ms' in prov or 'speech_end_ms' in prov) else None
   count=1 if ms['type']=='dialogue' or ms.get('algorithm','legacy')!='legacy' else max(1,math.ceil(span/30000));last_diag=None
   for k in range(count):
    s0=((span*k//count)//50)*50;s1=span if k==count-1 else ((span*(k+1)//count)//50)*50;seg_ms=s1-s0
    binary,diag=generate_doll_motion(norm_path,seg_ms,role=role,motion_type=ms['type'],intensity=ms['intensity'],start_ms=s0,emotion=line['emotion'],text=line['text'],tts_markup=line.get('qwen_tts_text',''),audio_code=0xFCFC,seed_material=f"{fp}:{clip['index']}:{k}",motion_style=ms,source_audio_id=line.get('audio_asset_id'),speech_frame_limit=512*1024//59,speech_motion_state=speech_states.setdefault(role,SpeechMotionState()),timeline_start_ms=start+s0,speech_window_ms=speech_win)
    last_diag=diag;expanded,_=expand(binary);cues.append({'startMs':start+s0,'limitEndMs':start+s1,'raw':b''.join(expanded),'speech':diag})
   line_entries.append({'index':clip['index'],'speaker_id':role,'file':norm_rel,'start_ms':start,'audio_duration_ms':span,'normalization':norm_info,'action_diagnostics':last_diag})
   audio_inputs.append({'file':norm_path,'startMs':start});cursor=start+span+(280 if len(clips)>1 else 0)
  total_ms=cursor-(280 if len(clips)>1 else 0);final_audio=app_dir/'audio.mp3'
  if len(audio_inputs)==1 and audio_inputs[0]['startMs']==0:
   import shutil
   shutil.copyfile(audio_inputs[0]['file'],final_audio)
  else:compose_role_audio(audio_inputs,final_audio,total_ms)
  raw_motion,motion_diag=motion_track(total_ms,cues,pose);(app_dir/'motion.sh').write_bytes(raw_motion)
  audio_bytes=final_audio.read_bytes();content_id='ab_'+hashlib.sha256(f"custom-free:{w['id']}:{fp}:{job}:{hashlib.sha256(audio_bytes).hexdigest()}:{motion_diag['sha256']}".encode()).hexdigest()[:32]
  title=(data.get('title') or '').strip() or f"{self.studio.role_map[main]['short_name']}自制内容"
  manifest={'schema_version':1,'motion_version':'v5','motion_revision':motion_revision(),'channel':'app_free','content_id':content_id,'work_id':w['id'],'prepared_revision':w['revision'],'doll_id':doll_id,'title':title,'duration_ms':motion_diag['duration_ms'],'audio':{'bytes':len(audio_bytes),'sha256':hashlib.sha256(audio_bytes).hexdigest()},'action':motion_diag,'lines':line_entries}
  (app_dir/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2))
  return manifest
 def _clone_app_free(self,w):
  source=self.studio.data_dir/'publication-jobs'/w['job_id']/'app-free'
  m=json.loads((source/'manifest.json').read_text());job=str(uuid.uuid4());folder=self.studio.data_dir/'publication-jobs'/job
  m.update(content_id='ab_'+uuid.uuid4().hex,prepared_revision=w['revision'],republished_from=m['content_id'])
  with tempfile.TemporaryDirectory(prefix='.republish-',dir=folder.parent) as tmp:
   stage=Path(tmp);shutil.copytree(source,stage/'app-free');(stage/'app-free/manifest.json').write_text(json.dumps(m,ensure_ascii=False,indent=2));stage.rename(folder)
  fp=hashlib.sha256(json.dumps(m,sort_keys=True).encode()).hexdigest()
  with self.studio.connect() as c:c.execute('INSERT INTO publications VALUES(?,?,?,?,?,?,?,?)',(job,'custom-'+w['id'],w['data'].get('partner') or '',fp,'prepared',None,None,time.time()))
  return {**w,'job_id':job,'status':'ready'}
 def _publish_app_free(self,w,job,visible_sns=None):
  import shutil
  app_dir=self.studio.data_dir/'publication-jobs'/job/'app-free';m=json.loads((app_dir/'manifest.json').read_text())
  cid=m['content_id'];target=self.free_dir/cid
  if m['work_id']!=w['id'] or not re.fullmatch(r'ab_[a-f0-9]{32}',cid):raise Problem('发布内容身份不一致',409)
  for fname,rec in (('audio.mp3',m['audio']),('motion.sh',m['action'])):
   raw=(app_dir/fname).read_bytes()
   if len(raw)!=rec['bytes'] or hashlib.sha256(raw).hexdigest()!=rec['sha256']:raise Problem('发布资源校验失败',409)
  meta={'duration_ms':m['duration_ms'],'audio':m['audio'],'action':m['action'],'job_id':job,'work_revision':m.get('prepared_revision',w.get('revision'))}
  if (target/'track.json').exists():
   for fname,rec in (('audio.mp3',m['audio']),('motion.sh',m['action'])):
    raw=(target/fname).read_bytes()
    if len(raw)!=rec['bytes'] or hashlib.sha256(raw).hexdigest()!=rec['sha256']:raise Problem('旧发布资源与新动作不同，请重新生成后发布',409)
  else:
   with tempfile.TemporaryDirectory(prefix='.free-',dir=self.free_dir) as tmp:
    stage=Path(tmp);shutil.copyfile(app_dir/'audio.mp3',stage/'audio.mp3');shutil.copyfile(app_dir/'motion.sh',stage/'motion.sh')
    (stage/'track.json').write_text(json.dumps(meta))
    stage.rename(target)
  now=time.time()
  with self.studio.connect() as c:
   c.execute('BEGIN IMMEDIATE')
   current=c.execute('SELECT revision,status,job_id FROM custom_works WHERE id=?',(w['id'],)).fetchone()
   if not current or current['job_id']!=job or current['status'] not in ('ready','publishing','published') or (m.get('prepared_revision') is not None and current['revision']!=m['prepared_revision']):raise Problem('作品或动作版本已变化，请重新生成后发布',409)
   if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='release_deletions'").fetchone() and c.execute('SELECT 1 FROM release_deletions WHERE key=?',('app_free:'+cid,)).fetchone():raise Problem('此发布版本已删除，请重新生成后发布',409)
   from .free_content import serialize_visible_sns
   vis_str=serialize_visible_sns(visible_sns if visible_sns is not None else w['data'].get('visible_sns'))
   c.execute('INSERT OR IGNORE INTO custom_free_contents(content_id,work_id,doll_id,title,duration_ms,enabled,folder,meta,created,published_at,visible_sns) VALUES(?,?,?,?,?,?,?,?,?,?,?)',(cid,w['id'],m['doll_id'],m['title'],m['duration_ms'],0,str(target),json.dumps(meta),now,now,vis_str))
  return {'channel':'app_free','enabled':False,'publication_target':'content_platform','content_id':cid,'title':m['title'],'duration_ms':m['duration_ms'],'doll_id':m['doll_id']}
 def _build_pair_app_free(self,w,clips,fp,job):
  from .dolls import doll_id_for_role
  from .dual_dance import generate_dual_dance_pair
  data=w['data'];main=data['main_role'];partner=data['partner']
  main_doll=doll_id_for_role(main);partner_doll=doll_id_for_role(partner)
  line=data['lines'][0];src=self.upload_dir/(line['audio_asset_id']+'.mp3')
  folder=self.studio.data_dir/'publication-jobs'/job;pair_dir=folder/'pair-app-free';pair_dir.mkdir(parents=True,exist_ok=True)
  # Decode to exact 16kHz mono PCM so audio.mp3 & silent.mp3 have byte-identical frame counts for ESP32 pair sync
  pcm=subprocess.run(['ffmpeg','-v','error','-nostdin','-i',str(src),'-vn','-ac','1','-ar','16000','-f','s16le','pipe:1'],capture_output=True,check=True,timeout=90).stdout
  pcm_frames=len(pcm)//2
  if pcm_frames<8000 or pcm_frames>240*16000:raise Problem('双角色音乐音频须在 0.5 秒～4 分钟之间（最多 8 组，每组 30 秒）')
  dur_ms=max(500,((int(pcm_frames/16.0+.999)+49)//50)*50)
  audio_bytes=subprocess.run(['ffmpeg','-v','error','-nostdin','-f','s16le','-ar','16000','-ac','1','-i','pipe:0','-c:a','libmp3lame','-b:a','64k','-write_xing','0','-id3v2_version','0','-f','mp3','pipe:1'],input=pcm,capture_output=True,check=True,timeout=90).stdout
  silent_pcm=bytes(pcm_frames*2)
  silent_bytes=subprocess.run(['ffmpeg','-v','error','-nostdin','-f','s16le','-ar','16000','-ac','1','-i','pipe:0','-c:a','libmp3lame','-b:a','64k','-write_xing','0','-id3v2_version','0','-f','mp3','pipe:1'],input=silent_pcm,capture_output=True,check=True,timeout=90).stdout
  (pair_dir/'audio.mp3').write_bytes(audio_bytes)
  (pair_dir/'silent.mp3').write_bytes(silent_bytes)
  main_raw,partner_raw,diag=generate_dual_dance_pair(pair_dir/'audio.mp3',dur_ms,main,partner,focus_segments=data.get('dual_focus_segments'),algorithm=data.get('dual_algorithm') or 'dual_dance',instruments=data.get('dual_instruments'),timeline_text=data.get('dual_timeline_text'))
  (pair_dir/'main_motion.sh').write_bytes(main_raw)
  (pair_dir/'partner_motion.sh').write_bytes(partner_raw)
  audio_rec={'bytes':len(audio_bytes),'sha256':hashlib.sha256(audio_bytes).hexdigest()}
  silent_rec={'bytes':len(silent_bytes),'sha256':hashlib.sha256(silent_bytes).hexdigest()}
  main_act={'bytes':len(main_raw),'sha256':hashlib.sha256(main_raw).hexdigest(),'frames':diag['main_frames'],'duration_ms':diag['duration_ms']}
  partner_act={'bytes':len(partner_raw),'sha256':hashlib.sha256(partner_raw).hexdigest(),'frames':diag['partner_frames'],'duration_ms':diag['duration_ms']}
  cid='pd_'+hashlib.sha256(f"custom-pair:{w['id']}:{fp}:{job}:{audio_rec['sha256']}:{main_act['sha256']}:{partner_act['sha256']}".encode()).hexdigest()[:32]
  title=(data.get('title') or '').strip() or f"{self.studio.role_map[main]['short_name']}&{self.studio.role_map[partner]['short_name']}{diag['algorithm_name']}"
  manifest={
   'schema_version':1,'channel':'pair_app_free','content_id':cid,'work_id':w['id'],'prepared_revision':w['revision'],
   'timing_mode':'sync_groups_v1','main_role':main,'partner_role':partner,'main_doll_id':main_doll,'partner_doll_id':partner_doll,
   'motion_revision':diag['motion_revision'],'motion_version':diag['motion_version'],'dual_algorithm':diag['algorithm'],'algorithm_name':diag['algorithm_name'],'instruments':diag['instruments'],
   'title':title,'duration_ms':diag['duration_ms'],'pcm_frames':pcm_frames,
   'audio':audio_rec,'silent':silent_rec,'main_action':main_act,'partner_action':partner_act,
   'focus_segments':diag['focus_segments'],'diagnostics':diag,
  }
  (pair_dir/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2))
  return manifest
 def _publish_pair_app_free(self,w,job,visible_sns=None):
  pair_dir=self.studio.data_dir/'publication-jobs'/job/'pair-app-free';m=json.loads((pair_dir/'manifest.json').read_text())
  cid=m['content_id'];target=self.free_dir/cid
  if m['work_id']!=w['id'] or not re.fullmatch(r'pd_[a-f0-9]{32}',cid):raise Problem('双角色发布内容身份不一致',409)
  for fname,rec in (('audio.mp3',m['audio']),('silent.mp3',m['silent']),('main_motion.sh',m['main_action']),('partner_motion.sh',m['partner_action'])):
   raw=(pair_dir/fname).read_bytes()
   if len(raw)!=rec['bytes'] or hashlib.sha256(raw).hexdigest()!=rec['sha256']:raise Problem('双角色发布资源校验失败',409)
  meta={**m,'job_id':job,'work_revision':m.get('prepared_revision',w.get('revision'))}
  if not (target/'track.json').exists():
   with tempfile.TemporaryDirectory(prefix='.pair-',dir=self.free_dir) as tmp:
    stage=Path(tmp)
    for fname in ('audio.mp3','silent.mp3','main_motion.sh','partner_motion.sh'):
     shutil.copyfile(pair_dir/fname,stage/fname)
    (stage/'track.json').write_text(json.dumps(meta,ensure_ascii=False))
    stage.rename(target)
  now=time.time()
  with self.studio.connect() as c:
   c.execute('BEGIN IMMEDIATE')
   current=c.execute('SELECT revision,status,job_id FROM custom_works WHERE id=?',(w['id'],)).fetchone()
   if not current or current['job_id']!=job or current['status'] not in ('ready','publishing','published') or (m.get('prepared_revision') is not None and current['revision']!=m['prepared_revision']):raise Problem('作品或动作版本已变化，请重新生成后发布',409)
   from .free_content import serialize_visible_sns
   vis_str=serialize_visible_sns(visible_sns if visible_sns is not None else w['data'].get('visible_sns'))
   c.execute('INSERT OR IGNORE INTO custom_pair_free_contents(content_id,work_id,main_doll_id,partner_doll_id,title,duration_ms,enabled,folder,meta,created,published_at,visible_sns) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',(cid,w['id'],m['main_doll_id'],m['partner_doll_id'],m['title'],m['duration_ms'],0,str(target),json.dumps(meta,ensure_ascii=False),now,now,vis_str))
  return {'channel':'pair_app_free','enabled':False,'publication_target':'content_platform','content_id':cid,'title':m['title'],'duration_ms':m['duration_ms'],'main_doll_id':m['main_doll_id'],'partner_doll_id':m['partner_doll_id']}
 def _run(self,w,model,rate,publish,visible_sns=None):
  id=w['id'];job=w['job_id']
  try:
   if publish:
    if (self.studio.data_dir/'publication-jobs'/job/'pair-app-free/manifest.json').exists():
     result=self._publish_pair_app_free(w,job,visible_sns=visible_sns)
    elif (self.studio.data_dir/'publication-jobs'/job/'app-free/manifest.json').exists():
     result=self._publish_app_free(w,job,visible_sns=visible_sns)
    elif w['status']=='published':
     with self.studio.connect() as c:previous=json.loads(c.execute('SELECT result FROM publications WHERE id=?',(job,)).fetchone()['result'])
     result=self.publisher.republish(previous['version'],previous['script_id'])
    else:result=self.publisher.rpc({'operation':'publish','job_id':job})
    status='published'
    with self.studio.connect() as c:c.execute("UPDATE publications SET status='ready',result=? WHERE id=?",(json.dumps(result,ensure_ascii=False),job))
   else:
    v,source,partner=view(self.studio,w);clips=[]
    is_pair_music_req=(w['data']['performance_mode']=='pair' and w['data'].get('purpose','content')=='content' and len(w['data']['lines'])==1 and w['data']['lines'][0].get('audio_source')=='upload')
    max_ms=1800000 if w['data']['performance_mode']=='solo' else (300000 if is_pair_music_req else 30000)
    for i,line in enumerate(w['data']['lines'],1):
     if line['audio_source']=='upload':clip=self.upload_info(line['audio_asset_id'])
     else:clip=v.synthesize(source,partner,i,model,rate,w['revision'],str(uuid.uuid4()))
     if not 500<=clip['duration_ms']<=max_ms:raise Problem('单人单段音频须在 0.5 秒～30 分钟之间' if max_ms>300000 else ('双角色伴舞音频须在 0.5 秒～5 分钟之间' if is_pair_music_req else '双角色单段音频须为 0.5～30 秒'))
     clips.append({**clip,'index':i,'speaker_id':line['speaker_id'],'text':line['text'],'emotion':line['emotion'] if line['audio_source']=='upload' else clip['emotion'],'file':f"{i:02d}_{line['speaker_id']}.mp3"})
    from .creation_audio import MUSIC,MAX_MS,LEAD_MS,TAIL_MS
    if w['data'].get('background_music'):
     groups={}
     if w['data'].get('timing_mode')=='sync_groups_v1':
      for line,clip in zip(w['data']['lines'],clips):groups[line['sync_group']]=max(groups.get(line['sync_group'],0),line['start_offset_ms']+clip['duration_ms'])
      duration=sum(groups.values())
     else:duration=sum(c['duration_ms'] for c in clips)
     if duration+LEAD_MS+TAIL_MS>MAX_MS:raise Problem(f'实际语音加首尾留白为 {(duration+LEAD_MS+TAIL_MS)/1000:.1f} 秒，超过 300 秒；请缩短文案，已保留 TTS 缓存')
     if any(c['duration_ms']>30000 for c in clips):raise Problem('单段实际语音超过 30 秒，请拆分或缩短该段文案后重新确认；已保留 TTS 缓存')
    fp=hashlib.sha256(json.dumps({'motion_revision':motion_revision(),'data':w['data'],'clips':[c['sha256'] for c in clips],**({'user_soundtrack_revision':3,'music_sha256':hashlib.sha256(MUSIC[w['data']['background_music']].read_bytes()).hexdigest()} if w['data'].get('background_music') else {})},sort_keys=True,ensure_ascii=False).encode()).hexdigest();job=str(uuid.uuid4())
    folder=self.studio.data_dir/'publication-jobs'/job;folder.mkdir(parents=True)
    with self.studio.connect() as c:c.execute('INSERT INTO publications VALUES(?,?,?,?,?,?,?,?)',(job,source,partner,fp,'building',None,None,time.time()))
    if self._is_pair_music(w['data'],clips):
     self._build_pair_app_free(w,clips,fp,job)
    elif self._needs_app_free(w['data'],clips):
     self._build_app_free(w,clips,fp,job)
    else:
     info=self.publisher.rpc({'operation':'status','reserve':True})
     for line,clip in zip(w['data']['lines'],clips):
      src=self.upload_dir/(line['audio_asset_id']+'.mp3') if line['audio_source']=='upload' else self.studio.audio_dir/(clip['fingerprint']+'.mp3')
      (folder/clip['file']).write_bytes(src.read_bytes())
     snapshot={'draft':{'source':source,'partner':partner,'revision':w['revision'],'data':w['data']},'speech':clips,'publication_fingerprint':fp,'custom_work_id':id}
     (folder/'snapshot.json').write_text(json.dumps(snapshot,ensure_ascii=False))
     result=subprocess.run([__import__('sys').executable,str(ROOT/'scripts/publish_device_continuation.py'),'--snapshot',str(folder/'snapshot.json'),'--peer-root',info['peer_root'],'--version',str(info['next_version']),'--output-root',str(folder/'pack')],capture_output=True,text=True,timeout=480)
     if result.returncode:raise Problem('素材处理失败：'+(result.stderr.splitlines() or ['未知错误'])[-1][:250])
    if w['data'].get('background_music'):
     from .creation_audio import render_pack
     render_pack(folder/'pack',folder/'mixed-pack',w['data']['background_music'])
     (folder/'pack').rename(folder/'speech-pack');(folder/'mixed-pack').rename(folder/'pack')
    with self.studio.connect() as c:c.execute("UPDATE publications SET status='prepared' WHERE id=?",(job,))
    status='ready'
   with self.studio.connect() as c:c.execute('UPDATE custom_works SET status=?,job_id=?,model=?,rate=?,error=NULL WHERE id=?',(status,job,model,rate,id))
  except Exception as exc:
   logging.getLogger(__name__).exception('Custom material generation failed work=%s job=%s',id,job)
   with self.studio.connect() as c:
    c.execute("UPDATE custom_works SET status=?,error=? WHERE id=?",('ready' if publish else 'failed',str(exc)[:400],id))
    if job and not publish:c.execute("UPDATE publications SET status='failed',error=? WHERE id=?",(str(exc)[:400],job))
  finally:self.lock.release()
 def import_files(self,files):
  if not isinstance(files,list) or not 1<=len(files)<=20:raise Problem('请选择 1～20 个文件')
  entries=[]
  for file in files:
   payload=file.get('data',{}) if isinstance(file,dict) else {}
   if payload.get('schema_version')!=2 or not isinstance(payload.get('entries'),list):raise Problem('自定义导入需要 schema_version=2 和 entries')
   for item in payload['entries']:
    if item.get('creation_mode')!='custom':raise Problem('此入口仅接受自定义作品，原声文件使用原有批量导入')
    clean=validate(self.studio,item)
    self._check_upload_durations(clean)
    entries.append(clean)
  if not 1<=len(entries)<=200:raise Problem('每批需要 1～200 组内容')
  ids=[];group_id=str(uuid.uuid4())
  with self.studio.connect() as c:
   c.execute('BEGIN IMMEDIATE')
   for data in entries:
    id=str(uuid.uuid4());ids.append(id)
    c.execute('INSERT INTO custom_works VALUES(?,?,?,?,?,?,?,?,?)',(id,1,json.dumps(data,ensure_ascii=False),'draft',None,None,None,None,time.time()))
   c.execute('INSERT INTO custom_groups VALUES(?,?,?,?,?)',(group_id,json.dumps(ids),'parsed',None,time.time()))
  return {'works':[self.get(id) for id in ids],'group_id':group_id}

 def group(self,id):
  with self.studio.connect() as c:row=c.execute('SELECT * FROM custom_groups WHERE id=?',(id,)).fetchone()
  if not row:raise Problem('批次不存在',404)
  result=dict(row);result['work_ids']=json.loads(result['work_ids']);return result
 def group_start(self,id,action,model,rate):
  if action not in ('prepare','publish'):raise Problem('无效批次操作')
  if not self.group_lock.acquire(False):raise Problem('已有自定义批次处理中',409)
  try:
   if self.lock.locked():raise Problem('作品正在处理中',409)
   group=self.group(id)
   if group['status'] in ('generating','publishing'):raise Problem('批次正在处理中',409)
   with self.studio.connect() as c:c.execute('UPDATE custom_groups SET status=?,error=NULL WHERE id=?',('generating' if action=='prepare' else 'publishing',id))
   threading.Thread(target=audited_target(self._group_run,lambda:self.group(group['id'])),args=(group,action,model,rate),daemon=True).start()
  except Exception:self.group_lock.release();raise
  return self.group(id)
 def _group_run(self,group,action,model,rate):
  errors=[]
  try:
   for id in group['work_ids']:
    try:
     w=self.get(id)
     if w['status']=='published' or (action=='prepare' and w['status']=='ready' and not w.get('motion_stale')):continue
     if action=='publish' and w['status']!='ready':raise Problem('音频和动作尚未完成')
     self.start(id,w['revision'],model,rate,action=='publish',True)
     while self.lock.locked():time.sleep(.1)
     done=self.get(id)
     if done['error']:errors.append(done['error'])
    except Exception as exc:errors.append(str(exc))
   with self.studio.connect() as c:c.execute('UPDATE custom_groups SET status=?,error=? WHERE id=?',('partial' if errors else 'ready' if action=='prepare' else 'published','；'.join(errors)[:400] if errors else None,group['id']))
  finally:self.group_lock.release()
 def parse_text(self,data,text):
  text=bounded(text,10000,'剧本',True);aliases={}
  for role in self.studio.roles:
   for name in (role['id'],role['name'],role['short_name']):aliases[name]=role['id']
  rows=[];speaker=None
  for paragraph in text.splitlines():
   paragraph=paragraph.strip().lstrip('> ').strip()
   if not paragraph:continue
   match=re.match(r'^([^：:]{1,20})[：:]\s*(.*)$',paragraph)
   if match:
    name=match[1].strip().strip('*');speaker=aliases.get(name)
    if not speaker:raise Problem('无法识别发言角色：'+name)
    paragraph=match[2].strip()
   elif data.get('performance_mode')=='solo':speaker=data.get('main_role')
   elif speaker is None:raise Problem('双角色剧本请用“巴斯：台词”标记每位说话人')
   if paragraph:rows.append({'speaker_id':speaker,'text':paragraph,'emotion':'neutral','audio_source':'tts'})
  if data.get('timing_mode')=='sync_groups_v1':
   for i,line in enumerate(rows,1):line.update(sync_group=i,start_offset_ms=0)
  return validate(self.studio,{**data,'lines':rows})

 def motion_preview(self,id,index):
  if type(index)!=int or not 1<=index<=16:raise Problem('动作预览不存在',404)
  w=self.get(id)
  if not w['job_id']:raise Problem('请先生成动作',404)
  folder=self.studio.data_dir/'publication-jobs'/w['job_id']/'app-free'
  try:
   m=json.loads((folder/'manifest.json').read_text());line=m['lines'][index-1]
   if not line['action_diagnostics'].get('algorithm'):raise ValueError()
   raw=(folder/'motion.sh').read_bytes()
   if hashlib.sha256(raw).hexdigest()!=m['action']['sha256'] or len(raw)!=m['action']['bytes']:raise ValueError()
  except (OSError,ValueError,KeyError,IndexError):raise Problem('此动作暂无曲线预览',404) from None
  from .woody_speech_motion import load_speech_catalog
  start=line['start_ms'];end=start+line['audio_duration_ms'];cursor=0;points=[[0,*load_speech_catalog(line['speaker_id']).stand_joints[:4]]]
  for offset in range(0,len(raw),59):
   f=raw[offset:offset+59];cursor+=f[55]*50+f[56]*100
   if start<cursor<=end:points.append([cursor-start,*f[7:11]])
  return {'duration_ms':line['audio_duration_ms'],'points':points,'algorithm_name':line['action_diagnostics']['algorithm_name']}
 def media(self,id,index):
  if type(index)!=int or not 1<=index<=16:raise Problem('音频不存在',404)
  w=self.get(id)
  if not w['job_id']:raise Problem('素材尚未处理',404)
  job_dir=self.studio.data_dir/'publication-jobs'/w['job_id']
  pair_audio=job_dir/'pair-app-free/audio.mp3'
  if pair_audio.is_file():return pair_audio
  app_manifest=job_dir/'app-free/manifest.json'
  if app_manifest.exists():
   try:
    m=json.loads(app_manifest.read_text());path=(job_dir/'app-free'/m['lines'][index-1]['file']).resolve()
    if not path.is_relative_to((job_dir/'app-free').resolve()) or not path.is_file():raise ValueError()
    return path
   except (OSError,ValueError,IndexError,KeyError):raise Problem('成品音频不存在或校验失败',404) from None
  root=job_dir/'pack';paths=list(root.glob('v*/manifest.json'))
  if len(paths)!=1:raise Problem('素材尚未处理',404)
  try:
   m=json.loads(paths[0].read_text());line=m['scripts'][0]['lines'][index-1]
   from .release_library import peer_api
   _,resolve,_=peer_api();_,path=resolve(root,f"v{m['version']}/"+line['file']);return path
  except (OSError,ValueError,IndexError,KeyError):raise Problem('成品音频不存在或校验失败',404) from None
