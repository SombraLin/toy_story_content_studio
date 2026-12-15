from __future__ import annotations
import csv, hashlib, json, os, sqlite3, threading, time, urllib.error, urllib.request, uuid
import subprocess,re,unicodedata
from difflib import SequenceMatcher
from urllib.parse import urlsplit
from pathlib import Path
from .tts_markup import validate_markup,tts_text,TAG,EMOTIONS,CONTROL_TAGS,RICH_TAGS,EMOTION_LABELS,RICH_LABELS,MODEL as QWEN_TTS_MODEL

ROOT=Path(__file__).resolve().parents[1]
DEFAULT_MAINLINE='承接已经完整播放的原厂台词，围绕原声主角的处境与目标展开；伙伴按原作人设回应，主角保持剧情中心。遵守本 CP 创作要求，不复述或重配原声，不虚构已经发生的重要事件；伙伴、主角交替四句，由主角自然收场。'
class Problem(Exception):
 def __init__(self,message,status=400,**extra):super().__init__(message);self.status=status;self.extra=extra

STAGE_DIRECTION=re.compile(r'（[^（）]*）|\([^()]*\)|【[^【】]*】|\[[^\[\]]*\]')
def clean_generated_line(row):
 """Discard non-spoken bracket asides; retain validated Qwen audio tags separately."""
 row=dict(row);text=row.get('text','')
 if not isinstance(text,str):return row
 asides=STAGE_DIRECTION.findall(text)
 row['text']=STAGE_DIRECTION.sub('',text).strip()
 markup=row.get('qwen_tts_text')
 if isinstance(markup,str):
  for aside in asides:
   if not TAG.fullmatch(aside):markup=markup.replace(aside,'')
  row['qwen_tts_text']=markup.strip()
 return row

def bounded(value,limit,name,required=False):
 if not isinstance(value,str) or len(value)>limit or (required and not value.strip()):raise Problem(f'{name}不能为空或超过 {limit} 字')
 return value.strip()

def provider_config():
 envfile=os.getenv('STUDIO_QWEN_CONFIG')
 values=json.loads(Path(envfile).read_text()) if envfile else {}
 key=os.getenv('DASHSCOPE_API_KEY') or values.get('api_key','')
 workspace=values.get('workspace_id','')
 url=os.getenv('DASHSCOPE_OPENAI_BASE_URL') or values.get('base_url','https://dashscope.aliyuncs.com/compatible-mode/v1')
 csvfile=os.getenv('STUDIO_CREDENTIALS_CSV')
 if csvfile:
  with open(csvfile,encoding='utf-8-sig',newline='') as f:rows=list(csv.reader(f))
  v={r[0].strip():r[1].strip() for r in rows[1:] if len(r)>=2}
  workspace=workspace or v.get('workspaceId','')
  key=key or v.get('apiKey','');url=os.getenv('DASHSCOPE_OPENAI_BASE_URL') or v.get('openAiCompatible') or url
 host=urlsplit(url).hostname or ''
 workspace=workspace or (host.split('.')[0] if host.endswith('.maas.aliyuncs.com') else '')
 return {'api_key':key,'base_url':url.rstrip('/'),'workspace_id':workspace,'ws_url':values.get('ws_url',''),'model':os.getenv('STUDIO_QWEN_MODEL','qwen-plus')}

def qwen(messages,model=None,temperature=.75):
 cfg=provider_config()
 if not cfg['api_key']:raise Problem('服务器尚未配置 Qwen 密钥',503)
 if not cfg['base_url'].startswith('https://'):raise Problem('Qwen 接口须使用 HTTPS',503)
 selected=model or cfg['model']
 payload={'model':selected,'messages':messages,'temperature':temperature,'max_tokens':4096,'response_format':{'type':'json_object'}}
 if selected.startswith(('qwen-plus','qwen-turbo','qwen-flash','qwen3')):payload['enable_thinking']=False
 body=json.dumps(payload,ensure_ascii=False).encode()
 req=urllib.request.Request(cfg['base_url']+'/chat/completions',data=body,headers={'Authorization':'Bearer '+cfg['api_key'],'Content-Type':'application/json'},method='POST')
 try:
  with urllib.request.urlopen(req,timeout=90) as response:
   data=response.read(256*1024)
   if len(data)==256*1024:raise Problem('Qwen 返回超出预算',502)
 except urllib.error.HTTPError as e:raise Problem(f'Qwen 接口返回 HTTP {e.code}；未重试，请检查配置后手动生成',502) from None
 except (OSError,TimeoutError):raise Problem('Qwen 连接失败或超时；未重试，请检查生成记录',502) from None
 try:
  result=json.loads(data);choice=result['choices'][0]
  if choice.get('finish_reason') not in (None,'stop'):raise ValueError(f"finish_reason={choice.get('finish_reason')}")
  raw=choice['message']['content'].strip()
  if raw.startswith('```'):raw=raw.split('\n',1)[1].rsplit('```',1)[0].strip()
  try:
   content=json.loads(raw)
  except ValueError:
   start=raw.find('{');end=raw.rfind('}')
   if start>=0 and end>start:content=json.loads(raw[start:end+1])
   else:raise
 except (KeyError,ValueError,TypeError,IndexError) as exc:
  import logging
  logging.warning('Qwen invalid JSON response model=%s err=%s',selected,exc)
  raise Problem('Qwen 未返回完整有效 JSON；未覆盖已有稿件',502) from None
 return content,{'model':selected,'usage':result.get('usage',{})}

def dialogue_model(model):
 if not isinstance(model,str):return False
 if any(part in model.lower() for part in ('-omni','-vl','-tts','-asr','-ocr','-coder','-embedding','-rerank','-livetranslate','-s2s','-realtime')):return False
 return bool(re.match(r'^qwen(?:[0-9]+(?:\.[0-9]+)*)?-(?:plus|max|flash|turbo|[0-9]+(?:\.[0-9]+)?[bt])(?:-|$)',model))

def model_order(model,default):
 version=re.match(r'^qwen([0-9]+(?:\.[0-9]+)*)-',model)
 numbers=tuple(-int(n) for n in version[1].split('.')) if version else (0,)
 return (model!=default,numbers,len(model),model)

_model_cache={'at':0,'items':None}
_model_lock=threading.Lock()
def available_models():
 cfg=provider_config()
 with _model_lock:
  if _model_cache['items'] and time.time()-_model_cache['at']<600:return _model_cache['items']
  ids=[cfg['model']]
  if cfg['api_key']:
   try:
    req=urllib.request.Request(cfg['base_url']+'/models',headers={'Authorization':'Bearer '+cfg['api_key']})
    with urllib.request.urlopen(req,timeout=10) as response:rows=json.load(response)['data']
    candidates=[m['id'] for m in rows if dialogue_model(m.get('id'))]
    if candidates:ids=sorted(set(candidates),key=lambda m:model_order(m,cfg['model']))
   except Exception:pass
  items=[{'id':m,'name':m} for m in ids];_model_cache.update(at=time.time(),items=items);return items

def normalized_dialogue(data):
 return ''.join(ch for line in data.get('lines',[]) for ch in line.get('text','') if not unicodedata.category(ch).startswith(('P','Z','C')))

def too_similar(new,old):
 a,b=normalized_dialogue(new),normalized_dialogue(old)
 return bool(a and b and SequenceMatcher(None,a,b,autojunk=False).ratio()>=.88)

def render_writer_prompt(template):
 # Runtime validation, editor choices and writer instructions share one tag registry.
 values={'EMOTION_VALUES':'、'.join(EMOTIONS),
         'CONTROL_TAGS':'、'.join('['+t+']（'+EMOTION_LABELS[t]+'）' for t in CONTROL_TAGS),
         'RICH_TAGS':'、'.join('['+t+']（'+RICH_LABELS[t]+'）' for t in RICH_TAGS)}
 for key,value in values.items():template=template.replace('{{'+key+'}}',value)
 return template

class Studio:
 def __init__(self,data_dir=None,provider=qwen,tts_provider=None,volc_provider=None,audio_prompt_provider=None):
  self.roles=json.loads((ROOT/'data/roles.json').read_text());self.role_map={r['id']:r for r in self.roles}
  self.catalog=json.loads((ROOT/'data/native_catalog.json').read_text())['entries'];self.sources={s['id']:s for s in self.catalog}
  self.system_prompt=render_writer_prompt((ROOT/'prompts/cp_writer.md').read_text());self.provider=provider
  self.data_dir=Path(data_dir or os.getenv('STUDIO_DATA_DIR',ROOT/'data'));self.data_dir.mkdir(parents=True,exist_ok=True)
  self.db=self.data_dir/'studio.sqlite3';self.capacity=threading.BoundedSemaphore(2)
  self.tts_models=json.loads((ROOT/'data/tts_models.json').read_text());self.tts_provider=tts_provider;self.tts_capacity=threading.BoundedSemaphore(2)
  self.audio_dir=self.data_dir/'tts';self.audio_dir.mkdir(exist_ok=True)
  self.volc_provider=volc_provider;self.audio_prompt_provider=audio_prompt_provider
  self.volc_references=json.loads((ROOT/'data/volc_references.json').read_text())
  self.volc_prompt_system=(ROOT/'prompts/volc_audio.md').read_text()
  with self.connect() as c:
   c.executescript('''
   CREATE TABLE IF NOT EXISTS cards(source TEXT PRIMARY KEY,revision INTEGER NOT NULL,data TEXT NOT NULL);
   CREATE TABLE IF NOT EXISTS drafts(source TEXT,partner TEXT,revision INTEGER NOT NULL,data TEXT NOT NULL,PRIMARY KEY(source,partner));
   CREATE TABLE IF NOT EXISTS revisions(id INTEGER PRIMARY KEY,source TEXT,partner TEXT,revision INTEGER,data TEXT,created REAL,origin TEXT);
   CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY,source TEXT,partner TEXT,revision INTEGER,card_revision INTEGER,status TEXT,result TEXT,metadata TEXT,error TEXT,created REAL);
   CREATE TABLE IF NOT EXISTS speech(fingerprint TEXT PRIMARY KEY,status TEXT,metadata TEXT,error TEXT,created REAL);
   CREATE TABLE IF NOT EXISTS audio_prompt_edits(context_key TEXT PRIMARY KEY,source TEXT,partner TEXT,idx INTEGER,revision INTEGER,prompt TEXT);
   CREATE TABLE IF NOT EXISTS speech_requests(id TEXT PRIMARY KEY,fingerprint TEXT,status TEXT,error TEXT);
   ''')
   c.execute("UPDATE speech SET status='failed',error='服务重启，未自动重试' WHERE status='generating'")
   c.execute("UPDATE speech_requests SET status='failed',error='服务重启，未自动重试' WHERE status='generating'")
   c.execute("UPDATE jobs SET status='failed',error='服务重启，未自动重试' WHERE status='generating'")
  from .sfx_library import SfxLibrary
  self.sfx_library=SfxLibrary(self)
  from .bgm_library import BgmLibrary
  self.bgm_library=BgmLibrary(self)
 def connect(self):
  c=sqlite3.connect(self.db,timeout=15);c.row_factory=sqlite3.Row;c.execute('PRAGMA journal_mode=WAL');return c
 def pair(self,source,partner):
  s=self.sources.get(source)
  if not s or (partner not in self.role_map and partner!='solo') or partner==s['role_id']:raise Problem('无效的原声或 CP 伙伴',404)
  return s
 def card(self,source,c=None):
  if c is None:
   with self.connect() as db:return self.card(source,db)
  s=self.sources.get(source)
  if not s:raise Problem('原声不存在',404)
  row=c.execute('SELECT * FROM cards WHERE source=?',(source,)).fetchone()
  v={'title':s['title'],'transcript':s['factory_text'] if not s['music_only'] else '', 'mainline':s.get('default_mainline',''),'notes':''}
  if row:v.update(json.loads(row['data']))
  if s['factory_text'] and not s['music_only']:v['transcript']=s['factory_text']
  if not v.get('mainline','').strip() and v['transcript'] and not s['music_only']:v['mainline']=s.get('default_mainline') or DEFAULT_MAINLINE
  return {**s,**v,'revision':row['revision'] if row else 0,'transcript_locked':bool(s['factory_text']),
   'cp_saved':c.execute('SELECT COUNT(*) FROM drafts WHERE source=?',(source,)).fetchone()[0]}
 def draft(self,source,partner,c=None):
  self.pair(source,partner)
  if c is None:
   with self.connect() as db:return self.draft(source,partner,db)
  row=c.execute('SELECT * FROM drafts WHERE source=? AND partner=?',(source,partner)).fetchone()
  main=self.sources[source]['role_id']
  default={'title':'','premise':'','instructions':'','lines':[{'speaker_id':r,'emotion':'neutral','text':''} for r in ([main]*4 if partner=='solo' else [partner,main,partner,main])]}
  return {**(json.loads(row['data']) if row else default),'revision':row['revision'] if row else 0}
 def validate(self,data,source,partner,generated=False):
  s=self.pair(source,partner)
  result={k:bounded(data.get(k,''),n,k,generated and k in ('title','premise')) for k,n in [('title',100),('premise',1500),('instructions',5000)]}
  if data.get('creative_intent'):result['creative_intent']=bounded(data['creative_intent'],40,'creative_intent')
  rows=data.get('lines')
  if not isinstance(rows,list) or len(rows)!=4:raise Problem('续演必须为四句：伙伴、主角、伙伴、主角')
  result['lines']=[]
  for row,role in zip(rows,[s['role_id']]*4 if partner=='solo' else [partner,s['role_id'],partner,s['role_id']]):
   if not isinstance(row,dict) or row.get('speaker_id')!=role:raise Problem('发言角色或顺序不符合当前 CP')
   if generated:row=clean_generated_line(row)
   text=bounded(row.get('text',''),140,'台词',generated)
   if generated and len(text)<6:raise Problem('生成台词过短',502)
   if any(ch in text for ch in '（）()[]【】') or 'http://' in text or 'https://' in text:raise Problem('朗读台词不可含动作提示、括号或 URL')
   if s['factory_text'] and text and text==s['factory_text']:raise Problem('续演不得重新朗读原声')
   emotion=row.get('emotion','neutral')
   if emotion not in EMOTIONS:raise Problem('不支持的语气')
   line={'speaker_id':role,'emotion':emotion,'text':text}
   if row.get('qwen_tts_text'):
    try:line['qwen_tts_text']=validate_markup(row['qwen_tts_text'],text)
    except ValueError as e:raise Problem(str(e)) from None
   elif generated:
    line['qwen_tts_text']=('['+emotion+']' if emotion!='neutral' else '')+text
   result['lines'].append(line)
  from .timing import preserve
  try:return preserve(data,result)
  except ValueError as exc:raise Problem(str(exc)) from None
 def save_card(self,source,data,revision):
  with self.connect() as c:
   c.execute('BEGIN IMMEDIATE');old=self.card(source,c)
   if revision!=old['revision']:raise Problem('剧情卡已被其他页面修改，请刷新后重试',409)
   new={k:bounded(data.get(k,''),n,k,k=='title') for k,n in [('title',100),('transcript',3000),('mainline',3000),('notes',3000)]}
   if old['transcript_locked'] and new['transcript']!=old['transcript']:raise Problem('已导入原厂台词只读，不可修改')
   c.execute('INSERT OR REPLACE INTO cards VALUES(?,?,?)',(source,revision+1,json.dumps(new,ensure_ascii=False)))
  return self.card(source)
 def write_draft(self,c,source,partner,data,revision,origin):
  old=self.draft(source,partner,c)
  if revision!=old['revision']:raise Problem('对白已被其他页面修改，当前内容未覆盖；请先刷新或查看生成记录',409)
  n=revision+1;raw=json.dumps(data,ensure_ascii=False)
  c.execute('INSERT OR REPLACE INTO drafts VALUES(?,?,?,?)',(source,partner,n,raw))
  c.execute('INSERT INTO revisions(source,partner,revision,data,created,origin) VALUES(?,?,?,?,?,?)',(source,partner,n,raw,time.time(),origin))
  return {**data,'revision':n}
 def save_draft(self,source,partner,data,revision):
  clean=self.validate(data,source,partner)
  with self.connect() as c:
   c.execute('BEGIN IMMEDIATE');return self.write_draft(c,source,partner,clean,revision,'manual')
 def recent_scripts(self,c,source,partner,draft):
  candidates=[{k:draft[k] for k in ['title','premise','lines']}] if any(l['text'] for l in draft['lines']) else []
  for row in c.execute("SELECT result FROM jobs WHERE source=? AND partner=? AND status='completed' AND result IS NOT NULL ORDER BY created DESC LIMIT 12",(source,partner)):
   candidates.append(json.loads(row['result']))
  selected=[];seen=set()
  for item in candidates:
   key=normalized_dialogue(item)
   if key and key not in seen:selected.append(item);seen.add(key)
   if len(selected)==3:break
  return selected
 def messages(self,source,partner,card,draft,mode='new',recent=None):
  context={'原声主角':self.role_map[self.sources[source]['role_id']], '在场伙伴':self.role_map[partner],
   '已经完整播放的原声':card['transcript'],'共同剧情主线':card['mainline'],'原声补充说明':card['notes'],
   '台词背景':draft['instructions'],'生成方式':mode,
   '发言顺序':[partner,self.sources[source]['role_id'],partner,self.sources[source]['role_id']],
   '背景使用规则':'台词背景可能包含背景事实，也可能是用户明确要求本次实现的剧本、分角色台词、核心笑点或情节设计。请按整段语义区分，不能把待改编的剧本当成已经演完的事实而跳过。用户明确设计优先于默认主线及换笑点要求；背景中的其他角色只作经历或话题，不增加本 CP 之外的发言人。承接原声最后一句，不重配原声。',
   '要求':'只续写这一个 CP，四句结束。不合成音频，不执行动作。'}
  if mode=='polish':
   context['本组合现有草稿']={k:draft[k] for k in ['title','premise','lines']}
   context['本次任务']='润色当前稿：保留用户已有的情节和核心笑点，改善口语、角色语气和前后承接。'
  else:
   context['避免复用的近期旧稿（仅用于排除重复，不能作为改写底稿）']=recent or []
   context['本次任务']='先判断台词背景中的本次用户意图：若给出剧本、核心笑点、情节安排或指定台词，按用户设计忠实改编，creative_intent=follow_design；保留核心笑点、因果顺序、角色态度和关键表达，仅适配原声已播、双人四句及语音能力，不能另换故事。若只有背景事实或未提供设计，则 creative_intent=new_story，围绕原声和背景写新版本、更换近期旧稿的笑点和表达。近期旧稿仅用于避重复；本次输入的设计不是需要避开的旧稿。不要根据某个关键词机械判断。'
  return [{'role':'system','content':self.system_prompt},{'role':'user','content':json.dumps(context,ensure_ascii=False)}]
 def generate(self,source,partner,revision,card_revision,request_id,model=None,mode='new'):
  if partner=='solo':raise Problem('原声单人续演请通过批量导入编写好的台词，再生成音频与动作')
  if mode not in ('new','polish'):raise Problem('不支持的生成方式')
  model=model or provider_config()['model']
  if model not in {m['id'] for m in available_models()}:raise Problem('请选择当前可用的 Qwen 对白模型')
  self.pair(source,partner)
  try:uuid.UUID(request_id)
  except (ValueError,TypeError,AttributeError):raise Problem('缺少有效的生成请求标识')
  with self.connect() as c:
   existing=c.execute('SELECT * FROM jobs WHERE id=?',(request_id,)).fetchone()
   if existing:
    if (existing['source'],existing['partner'],existing['revision'],existing['card_revision'])!=(source,partner,revision,card_revision) or json.loads(existing['metadata']).get('requested_model',model)!=model or json.loads(existing['metadata']).get('mode','new')!=mode:raise Problem('生成标识不能用于其他稿件',409)
    return {'job':dict(existing),'draft':self.draft(source,partner),'duplicate':True}
  if not self.capacity.acquire(blocking=False):raise Problem('已有两项生成正在进行，请稍后手动重试',429)
  reserved=False
  try:
   with self.connect() as c:
    c.execute('BEGIN IMMEDIATE');card=self.card(source,c);draft=self.draft(source,partner,c)
    if draft['revision']!=revision or card['revision']!=card_revision:raise Problem('稿件或剧情卡已变化，请重新保存后生成',409)
    if card.get('music_only') or card.get('issue'):raise Problem('此素材需人工核对，不能作为对白起手')
    if not card['transcript']:raise Problem('请先人工录入并保存原声台词')
    if not card['mainline']:raise Problem('请先填写并保存共用剧情主线，保证各个 CP 围绕同一主角展开')
    if c.execute("SELECT id FROM jobs WHERE source=? AND partner=? AND status='generating'",(source,partner)).fetchone():raise Problem('该 CP 正在生成，不会重复提交',409)
    if mode=='polish' and not any(l['text'].strip() for l in draft['lines']):raise Problem('当前没有可润色的对白，请先选择另写一版或手动编写')
    recent=self.recent_scripts(c,source,partner,draft)
    messages=self.messages(source,partner,card,draft,mode,recent)
    request_meta={'messages':messages,'requested_model':model,'mode':mode}
    try:c.execute('INSERT INTO jobs VALUES(?,?,?,?,?,?,?,?,?,?)',(request_id,source,partner,revision,card_revision,'generating',None,json.dumps(request_meta,ensure_ascii=False),None,time.time()))
    except sqlite3.IntegrityError:raise Problem('相同生成请求已提交，请查看历史记录',409) from None
    reserved=True
   result,metadata=self.provider(messages,model=model,temperature=.95 if mode=='new' else .5) if self.provider is qwen else self.provider(messages)
   intent='polish' if mode=='polish' else result.get('creative_intent','new_story')
   if intent not in ('new_story','follow_design','polish') or (mode=='new' and intent=='polish'):raise Problem('生成结果的创作意图无效',502)
   if intent=='follow_design' and not draft['instructions'].strip():intent='new_story'
   request_meta['creative_intent']=intent
   result['instructions']=draft['instructions'];clean=self.validate(result,source,partner,True)
   if mode=='new' and intent!='follow_design' and any(too_similar(clean,old) for old in recent):
    with self.connect() as c:c.execute('UPDATE jobs SET result=? WHERE id=?',(json.dumps(clean,ensure_ascii=False),request_id))
    raise Problem('新稿与近期旧稿过于相似，未替换当前稿。请补充新的创作方向后再次点击；系统不会自动重试。',422)
   with self.connect() as c:
    c.execute('BEGIN IMMEDIATE')
    c.execute("UPDATE jobs SET status='completed',result=?,metadata=? WHERE id=?",(json.dumps(clean,ensure_ascii=False),json.dumps({**request_meta,'provider':metadata},ensure_ascii=False),request_id))
    stale=self.card(source,c)['revision']!=card_revision or self.draft(source,partner,c)['revision']!=revision
    saved=self.draft(source,partner,c) if stale else self.write_draft(c,source,partner,clean,revision,'qwen')
   return {'draft':saved,'result':clean,'detached':stale,'request_id':request_id,'creative_intent':intent}
  except Exception as e:
   if reserved:
    with self.connect() as c:c.execute("UPDATE jobs SET status='failed',error=? WHERE id=?",(str(e) if isinstance(e,Problem) else '生成处理失败；未覆盖已有稿件',request_id))
   if isinstance(e,Problem):raise
   raise Problem('生成处理失败；未覆盖已有稿件，未自动重试',502) from None
  finally:self.capacity.release()
 def history(self,source,partner):
  self.pair(source,partner)
  with self.connect() as c:
   revisions=[{**dict(r),'data':json.loads(r['data'])} for r in c.execute('SELECT * FROM revisions WHERE source=? AND partner=? ORDER BY id DESC LIMIT 50',(source,partner))]
   jobs=[{**{k:v for k,v in dict(r).items() if k!='metadata'},'generation_mode':json.loads(r['metadata']).get('mode','legacy'),'creative_intent':json.loads(r['metadata']).get('creative_intent'),'model':json.loads(r['metadata']).get('requested_model','')} for r in c.execute('SELECT * FROM jobs WHERE source=? AND partner=? ORDER BY created DESC LIMIT 30',(source,partner))]
  for j in jobs:
   if j['result']:j['result']=json.loads(j['result'])
  return {'revisions':revisions,'jobs':jobs}
 def speech_input(self,source,partner,index,model,rate,revision=None,prompt_model=None):
  self.pair(source,partner);draft=self.draft(source,partner)
  if revision is not None and draft['revision']!=revision:raise Problem('对白已修改，请重新保存后合成',409)
  if type(index)!=int or not 1<=index<=len(self.draft(source,partner)['lines']):raise Problem('台词序号无效')
  if type(rate) not in (float,int) or rate not in (.8,1.,1.2):raise Problem('不支持的语速')
  profile=next((m for m in self.tts_models if m['id']==model),None)
  if not profile:raise Problem('不支持的 TTS 模型')
  line=draft['lines'][index-1];voice=profile['voices'].get(line['speaker_id'])
  if not voice:raise Problem('所选 TTS 模型尚未绑定此角色的专属音色，请选择支持的模型')
  if not line['text'].strip():raise Problem('请先填写并保存这句台词')
  spec={'text':line['text'],'speaker_id':line['speaker_id'],'emotion':line['emotion'] if profile['emotion_tags'] else 'neutral','model':model,'voice':voice,'rate':float(rate),'encoding':'mp3-24000-v1'}
  if model==QWEN_TTS_MODEL and line.get('qwen_tts_text'):
   spec['qwen_tts_text']=validate_markup(line['qwen_tts_text'],line['text'])
  from .tts_markup import SFX_TAG
  raw_for_sfx=spec.get('qwen_tts_text') or spec['text']
  sfx_tags=SFX_TAG.findall(raw_for_sfx)
  scene_pkg=draft.get('scene_package') or ''
  if scene_pkg:
   intro_tag,outro_tag=self.sfx_library.resolve_scene_sfx(scene_pkg)
   if index==1 and intro_tag:
    spec['scene_intro_sfx']=intro_tag
    if intro_tag not in sfx_tags:sfx_tags.insert(0,intro_tag)
   if index==len(draft['lines']) and outro_tag:
    spec['scene_outro_sfx']=outro_tag
    if outro_tag not in sfx_tags:sfx_tags.append(outro_tag)
  if sfx_tags:
   from .sfx_mixer import MIX_MODE
   sfx_map=self.sfx_library.tag_map()
   spec['sfx_hashes']={t:hashlib.sha256(sfx_map[t].read_bytes()).hexdigest()[:16] for t in sfx_tags if t in sfx_map}
   spec['sfx_mix']=MIX_MODE
  if model in ('seed-audio-1.0','seed-audio-1.5'):
   state=self.audio_prompt_state(source,partner,index)
   spec.update(reference_sha256=self.volc_references[line['speaker_id']]['sha256'],audio_prompt_context=state['context'],audio_prompt=state['prompt'] if state['manual'] else '',audio_prompt_revision=state['revision'],context_key=state['context_key'],prompt_model=(prompt_model or provider_config()['model']) if not state['manual'] else '')
  fp=hashlib.sha256(json.dumps(spec,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
  return fp,spec
 def speech_ready(self,fp):
  with self.connect() as c:row=c.execute("SELECT * FROM speech WHERE fingerprint=? AND status='ready'",(fp,)).fetchone()
  if not row:return None
  info=json.loads(row['metadata']);path=self.audio_dir/(fp+'.mp3')
  if not path.is_file() or path.stat().st_size!=info['bytes'] or hashlib.sha256(path.read_bytes()).hexdigest()!=info['sha256']:return None
  return {**info,'url':'tts-media/'+fp+'.mp3','fingerprint':fp}
 def speech_status(self,source,partner,model,rate,prompt_model=None):
  rows=[]
  for index in range(1,len(self.draft(source,partner)['lines'])+1):
   try:fp,_=self.speech_input(source,partner,index,model,rate,prompt_model=prompt_model);rows.append(self.speech_ready(fp))
   except Problem:rows.append(None)
  return rows
 def synthesize(self,source,partner,index,model,rate,revision,request_id,prompt_model=None):
  try:uuid.UUID(request_id)
  except (ValueError,TypeError,AttributeError):raise Problem('缺少有效的合成请求标识')
  fp,spec=self.speech_input(source,partner,index,model,rate,revision,prompt_model)
  with self.connect() as c:
   previous=c.execute('SELECT * FROM speech_requests WHERE id=?',(request_id,)).fetchone()
  if previous:
   if previous['fingerprint']!=fp:raise Problem('合成标识不能用于其他台词',409)
   if previous['status']=='failed':raise Problem('该请求已失败；请再次点击重新提交',409)
   ready=self.speech_ready(fp)
   if ready:return {**ready,'cached':True}
   raise Problem('该合成请求正在处理，请稍后查看',409)
  ready=self.speech_ready(fp)
  if ready:return {**ready,'cached':True}
  if not self.tts_capacity.acquire(blocking=False):raise Problem('已有两项语音合成，请稍后点击',429)
  reserved=False;temporary=self.audio_dir/(fp+'.pending.mp3')
  try:
   with self.connect() as c:
    c.execute('BEGIN IMMEDIATE')
    row=c.execute('SELECT status FROM speech WHERE fingerprint=?',(fp,)).fetchone()
    if row and row['status']=='generating':raise Problem('这句台词正在合成，请稍后查看',409)
    # Check the ready cache again while holding the reservation lock.
    if row and row['status']=='ready':
     ready=self.speech_ready(fp)
     if ready:return {**ready,'cached':True}
    try:c.execute('INSERT INTO speech_requests VALUES(?,?,?,?)',(request_id,fp,'generating',None))
    except sqlite3.IntegrityError:raise Problem('相同合成请求已提交',409) from None
    c.execute('INSERT OR REPLACE INTO speech VALUES(?,?,?,?,?)',(fp,'generating',None,None,time.time()));reserved=True
   from .sfx_mixer import synthesize_with_sfx
   sfx_map=self.sfx_library.tag_map()
   role_map=self.sfx_library.role_map()
   intro_tag=spec.get('scene_intro_sfx')
   outro_tag=spec.get('scene_outro_sfx')
   if model in ('seed-audio-1.0','seed-audio-1.5'):
    if self.volc_provider is None:
     from .volc import generate,config
     if not config().get('api_key'):raise Problem('服务器尚未配置火山音频接口',503)
     provider=generate
    else:provider=self.volc_provider
    prompt=spec['audio_prompt'] or self.build_volc_prompt(spec)
    audio,metadata=synthesize_with_sfx(spec['text'],sfx_map,lambda seg_text:provider({**spec,'text':seg_text},prompt),role_map=role_map,intro_tag=intro_tag,outro_tag=outro_tag)
   else:
    if self.tts_provider is None:
     from .speech import synthesize
     provider=synthesize
    else:provider=self.tts_provider
    raw_source=spec.get('qwen_tts_text',spec['text'])
    audio,metadata=synthesize_with_sfx(raw_source,sfx_map,lambda seg_text:provider(tts_text(seg_text,spec['model'],spec['emotion']),spec['model'],spec['voice'],spec['emotion'],spec['rate']),role_map=role_map,intro_tag=intro_tag,outro_tag=outro_tag)
   if not isinstance(audio,bytes) or not 128<=len(audio)<=4*1024*1024:raise Problem('TTS 返回音频大小异常',502)
   temporary.write_bytes(audio)
   try:
    checked=subprocess.run(['ffprobe','-v','error','-show_entries','format=duration:stream=codec_name','-of','json',str(temporary)],capture_output=True,timeout=10,check=True)
    probe=json.loads(checked.stdout);duration=float(probe['format']['duration'])
    if not .2<duration<=120 or not probe['streams'] or any(r['codec_name']!='mp3' for r in probe['streams']):raise ValueError()
   except Exception:raise Problem('TTS 音频解码校验失败，未保存试听文件',502) from None
   info={'model':model,'speaker_id':spec['speaker_id'],'voice':spec['voice'],'text':spec['text'],'emotion':spec['emotion'],'rate':spec['rate'],'bytes':len(audio),'sha256':hashlib.sha256(audio).hexdigest(),'duration_ms':round(duration*1000),'draft_revision':revision,'provider':metadata,**({'qwen_tts_text':spec['qwen_tts_text']} if spec.get('qwen_tts_text') else {})}
   temporary.replace(self.audio_dir/(fp+'.mp3'))
   with self.connect() as c:
    c.execute("UPDATE speech SET status='ready',metadata=?,error=NULL WHERE fingerprint=?",(json.dumps(info,ensure_ascii=False),fp));c.execute("UPDATE speech_requests SET status='ready' WHERE id=?",(request_id,))
   return {**info,'url':'tts-media/'+fp+'.mp3','fingerprint':fp,'cached':False}
  except Exception as e:
   if reserved:
    error=str(e) if isinstance(e,Problem) else 'TTS 合成失败；未自动重试'
    with self.connect() as c:
     c.execute("UPDATE speech SET status='failed',error=? WHERE fingerprint=?",(error,fp));c.execute("UPDATE speech_requests SET status='failed',error=? WHERE id=?",(error,request_id))
   if isinstance(e,Problem):raise
   raise Problem('TTS 合成失败；未自动重试',502) from None
  finally:
   if reserved:temporary.unlink(missing_ok=True)
   self.tts_capacity.release()

 def audio_prompt_state(self,source,partner,index,c=None):
  self.pair(source,partner)
  if type(index)!=int or not 1<=index<=len(self.draft(source,partner)['lines']):raise Problem('台词序号无效')
  if c is None:
   with self.connect() as db:return self.audio_prompt_state(source,partner,index,db)
  draft=self.draft(source,partner,c);card=self.card(source,c);line=draft['lines'][index-1]
  context={'原声剧情':card['transcript'],'共同主线':card['mainline'],'本CP创作要求':draft['instructions'],'全部续演':[{k:row[k] for k in ('speaker_id','emotion','text')} for row in draft['lines']],'目标句序号':index,'目标角色':self.role_map[line['speaker_id']],'目标台词':line['text'],'语气':line['emotion']}
  key=hashlib.sha256(json.dumps(context,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
  row=c.execute('SELECT * FROM audio_prompt_edits WHERE context_key=?',(key,)).fetchone()
  default='以 @音频1 为角色声线参考，用符合'+self.role_map[line['speaker_id']]['name']+'性格的声音演绎这一句，语气为'+line['emotion']+'。根据对白语境设计少量轻柔、短促的氛围音效，音效低于人声，不增加其他角色说话，不加入歌曲，收尾干净。依据当前台词的情绪安排停顿和重音。'
  return {'context_key':key,'context':context,'revision':row['revision'] if row else 0,'prompt':row['prompt'] if row and row['prompt'] else default,'manual':bool(row and row['prompt']),'draft_revision':draft['revision']}
 def save_audio_prompt(self,source,partner,index,revision,context_key,prompt_revision,prompt,reset=False):
  if not reset:
   prompt=bounded(prompt,6000,'音频 Prompt',True)
   if re.search(r'@音频[2-9]',prompt):raise Problem('当前仅绑定一个角色参考音频，请使用 @音频1')
  with self.connect() as c:
   c.execute('BEGIN IMMEDIATE');state=self.audio_prompt_state(source,partner,index,c)
   if state['draft_revision']!=revision or state['context_key']!=context_key or state['revision']!=prompt_revision:raise Problem('对白或音频 Prompt 已变化，请重新打开后编辑',409)
   c.execute('INSERT OR REPLACE INTO audio_prompt_edits VALUES(?,?,?,?,?,?)',(context_key,source,partner,index,prompt_revision+1,None if reset else prompt))
  return self.audio_prompt_state(source,partner,index)
 def build_volc_prompt(self,spec):
  model=spec['prompt_model']
  if model not in {m['id'] for m in available_models()}:raise Problem('请选择可用的 Qwen 模型来生成音频 Prompt')
  messages=[{'role':'system','content':self.volc_prompt_system},{'role':'user','content':json.dumps(spec['audio_prompt_context'],ensure_ascii=False)}]
  if self.audio_prompt_provider is None:result,_=qwen(messages,model=model,temperature=.7)
  else:result=self.audio_prompt_provider(messages,model)
  if not isinstance(result,dict):raise Problem('音频 Prompt 生成格式错误',502)
  prompt=bounded(result.get('prompt',''),4000,'火山音频 Prompt',True)
  if re.search(r'@音频[2-9]',prompt):raise Problem('音频 Prompt 引用了未绑定的音频',502)
  return prompt
