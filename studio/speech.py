"""DashScope duplex TTS. Invoked only by an explicit authenticated POST."""
import asyncio,json,uuid
from urllib.parse import urlsplit
from .core import Problem,provider_config
from .tts_markup import tts_text

async def _synthesize(text,model,voice,emotion,rate):
 import websockets
 cfg=provider_config()
 if not cfg['api_key']:raise Problem('服务器尚未配置 TTS 密钥',503)
 task=str(uuid.uuid4());headers={'Authorization':'Bearer '+cfg['api_key']}
 if cfg.get('workspace_id'):headers['X-DashScope-WorkSpace']=cfg['workspace_id']
 host=urlsplit(cfg['base_url']).hostname
 endpoint=cfg.get('ws_url') or ('wss://'+host+'/api-ws/v1/inference' if host and host.endswith('.maas.aliyuncs.com') else 'wss://dashscope.aliyuncs.com/api-ws/v1/inference')
 if not endpoint.startswith('wss://'):raise Problem('TTS 连接必须使用 WSS',503)
 def packet(action,payload):return json.dumps({'header':{'action':action,'task_id':task,'streaming':'duplex'},'payload':payload},ensure_ascii=False)
 raw_text=tts_text(text,model,emotion)
 audio=bytearray();started=False;finished=False
 try:
  async with websockets.connect(endpoint,additional_headers=headers,max_size=2*1024*1024,open_timeout=15,close_timeout=1) as ws:
   await ws.send(packet('run-task',{'task_group':'audio','task':'tts','function':'SpeechSynthesizer','model':model,'parameters':{'text_type':'PlainText','voice':voice,'format':'mp3','sample_rate':24000,'volume':70,'rate':rate,'pitch':1.0},'input':{}}))
   async for raw in ws:
    if isinstance(raw,bytes):
     if not started:raise Problem('TTS 音频早于任务启动',502)
     audio.extend(raw)
     if len(audio)>2*1024*1024:raise Problem('TTS 音频超出 2 MB 预算',502)
     continue
    event=json.loads(raw).get('header',{})
    if event.get('task_id') not in (None,task):raise Problem('TTS 任务标识不匹配',502)
    if event.get('event')=='task-started' and not started:
     started=True;await ws.send(packet('continue-task',{'input':{'text':raw_text}}));await ws.send(packet('finish-task',{'input':{}}))
    elif event.get('event')=='task-failed':raise Problem('TTS 服务拒绝合成，请检查所选模型与角色音色；未自动重试',502)
    elif event.get('event')=='task-finished':finished=True;break
 except Problem:raise
 except Exception:raise Problem('TTS 连接失败或合成超时；未自动重试',502) from None
 if not started or not finished or len(audio)<128:raise Problem('TTS 音频不完整，未保存试听文件',502)
 return bytes(audio),{'model':model,'voice':voice,'emotion_applied':model=='qwen-audio-3.1-tts-flash','task_id':task}

def synthesize(text,model,voice,emotion,rate):
 try:return asyncio.run(asyncio.wait_for(_synthesize(text,model,voice,emotion,rate),timeout=70))
 except asyncio.TimeoutError:raise Problem("TTS 合成超时；未自动重试",502) from None
