"""Adapter for the authorized volc_audio_generator Seed-Audio v3 protocol."""
import base64,hashlib,ipaddress,json,os,socket,urllib.error,urllib.request,uuid
from pathlib import Path
from urllib.parse import urlsplit
from .core import ROOT,Problem

def config():
 path=Path(os.getenv('STUDIO_VOLC_CONFIG',ROOT.parent/'volc_audio_generator/config.json'))
 if not path.is_file():return {}
 values=json.loads(path.read_text());return {k:values.get(k) for k in ('api_key','endpoint','default_model','request_timeout')}

def public_audio_url(url):
 parsed=urlsplit(url)
 if parsed.scheme!='https' or not parsed.hostname or parsed.username or parsed.password or parsed.port not in (None,443):raise Problem('火山返回了不支持的音频链接',502)
 try:
  addresses=socket.getaddrinfo(parsed.hostname,443,type=socket.SOCK_STREAM)
  if not addresses or any(not ipaddress.ip_address(r[4][0]).is_global for r in addresses):raise ValueError()
 except Exception:raise Problem('火山音频链接无法安全读取',502) from None
 return url
class AudioRedirect(urllib.request.HTTPRedirectHandler):
 def redirect_request(self,req,fp,code,msg,headers,newurl):
  public_audio_url(newurl);return super().redirect_request(req,fp,code,msg,headers,newurl)

def _call_volc(payload,*,timeout=None):
 cfg=config()
 if not cfg.get('api_key'):raise Problem('服务器尚未配置火山音频接口',503)
 endpoint=cfg.get('endpoint') or 'https://openspeech.bytedance.com/api/v3/tts/create'
 if urlsplit(endpoint).scheme!='https' or urlsplit(endpoint).hostname!='openspeech.bytedance.com':raise Problem('火山音频端点配置无效',503)
 request_id=str(uuid.uuid4());req=urllib.request.Request(endpoint,data=json.dumps(payload,ensure_ascii=False).encode(),headers={'Content-Type':'application/json','X-Api-Key':cfg['api_key'],'X-Api-Request-Id':request_id},method='POST')
 try:
  req_timeout=min(int(timeout or cfg.get('request_timeout') or 90),120)
  with urllib.request.urlopen(req,timeout=req_timeout) as response:raw=response.read(8*1024*1024+1)
  if len(raw)>8*1024*1024:raise Problem('火山响应超出预算',502)
  data=json.loads(raw)
  if (data.get('code') or 0)!=0:raise Problem(f"火山音频服务返回错误({data.get('code')}): {str(data.get('message') or '未自动重试')[:120]}",502)
  if data.get('audio'):
   result=base64.b64decode(data['audio'],validate=True)
  elif data.get('url'):
   url=public_audio_url(data['url'])
   with urllib.request.build_opener(AudioRedirect()).open(url,timeout=30) as response:result=response.read(4*1024*1024+1)
  else:raise Problem('火山未返回音频，未保存文件',502)
  if not 128<=len(result)<=4*1024*1024:raise Problem('火山音频大小异常',502)
 except Problem:raise
 except urllib.error.HTTPError as e:raise Problem(f'火山音频请求返回 HTTP {e.code}；未自动重试',502) from None
 except Exception:raise Problem('火山音频请求失败或超时；未自动重试',502) from None
 return result,request_id

def generate(spec,prompt):
 cfg=config()
 model=cfg.get('default_model') or 'seed-audio-1.5'
 if model=='seed-audio-1.0':model='seed-audio-1.5'
 ref=ROOT/'assets'/spec['voice'];audio=ref.read_bytes()
 if hashlib.sha256(audio).hexdigest()!=spec['reference_sha256'] or len(audio)>10*1024*1024:raise Problem('角色参考音频校验失败',503)
 text='使用 @音频1 的角色声线，只合成这一个角色。'+prompt+'\n默认加入少量贴合对白的轻量氛围音效，低于人声，不添加其他人声、歌曲或旁白。不要朗读制作指令。\n唯一需要朗读的台词（保持字句不变，只读一次）：'+json.dumps(spec['text'],ensure_ascii=False)
 payload={'model':model,'text_prompt':text,'references':[{'audio_data':base64.b64encode(audio).decode()}],
  'audio_config':{'format':'mp3','sample_rate':24000,'speech_rate':round((spec['rate']-1)*100),'loudness_rate':0,'pitch_rate':0,'enable_subtitle':False}}
 result,request_id=_call_volc(payload)
 return result,{'model':model,'request_id':request_id,'prompt':prompt,'effects_default':True,'reference_sha256':spec['reference_sha256']}

def generate_sfx(prompt,*,sample_rate=24000,timeout=None):
 text=str(prompt or '').strip()
 if not text:raise Problem('请先填写音效 Prompt')
 cfg=config()
 model=cfg.get('default_model') or 'seed-audio-1.5'
 if model=='seed-audio-1.0':model='seed-audio-1.5'
 payload={'model':model,'text_prompt':text,'audio_config':{'format':'mp3','sample_rate':sample_rate}}
 result,request_id=_call_volc(payload,timeout=timeout)
 return result,{'model':model,'request_id':request_id,'prompt':text}
