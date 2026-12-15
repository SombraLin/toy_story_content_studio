"""Role-bound instrument vocabulary and physical-channel-aware playing gestures."""
import math
from .core import Problem
from .speech_gesture import ROLE_AXES

INSTRUMENTS={
 'banjo':('班卓琴','左手扶琴头，右手扫弦'),
 'melodica':('口风琴','双手托举，点头转身踩拍'),
 'drums':('架子鼓','双臂交替抬落，重拍击鼓'),
 'guitar':('吉他','左手扶琴颈，右手大幅扫弦'),
 'piano':('钢琴','双手在中低位交替按键'),
 'violin':('小提琴','左手托琴，右手平缓往复运弓'),
}

def instrument_options(role):
 axes=dict(ROLE_AXES.get(role,()))
 if 'L' not in axes or 'R' not in axes:return []
 ids=INSTRUMENTS if axes['L'].index!=axes['R'].index else ('drums','piano')
 return [{'id':k,'name':INSTRUMENTS[k][0],'description':INSTRUMENTS[k][1]+('（双臂联动）' if role=='rex' else '')} for k in ids]

def default_instrument(role):
 return {'woody':'banjo','buzz':'melodica'}.get(role,'drums')

def normalize_instruments(value,main,partner):
 if value is None:value={}
 if not isinstance(value,dict) or set(value)-{main,partner}:raise Problem('乐器绑定须使用本作品的角色 ID')
 result={}
 for role in (main,partner):
  inst=value.get(role,default_instrument(role))
  if not isinstance(inst,str) or inst not in {o['id'] for o in instrument_options(role)}:raise Problem(f'{role} 的当前自由度不支持此乐器，请重新选择')
  result[role]=inst
 return result

def playing_state(instrument,beat,lead=True):
 g=1.0 if lead else .62
 # Held positions are independent of support intensity; only strokes become softer.
 state={'head':g*(-.35 if beat%2 else .32),'yaw':.32*g*math.sin(beat*math.pi/4),'tail':.18*g*math.sin(beat*math.pi/2)}
 if instrument=='banjo':state.update(L=.98-.04*(beat%4==2),R=.48+(.34 if beat%2==0 else -.34)*g)
 elif instrument=='melodica':state.update(L=.95,R=.95,yaw=.75*g*math.sin(beat*math.pi/4))
 elif instrument=='guitar':state.update(L=.58+.06*g*math.sin(beat*math.pi/4),R=.47+(.42 if beat%2==0 else -.34)*g)
 elif instrument=='piano':state.update(L=.34+.16*g*math.cos(beat*math.pi),R=.34-.16*g*math.cos(beat*math.pi),head=.12*g*math.sin(beat*math.pi/2),yaw=.12*g*math.sin(beat*math.pi/4))
 elif instrument=='violin':state.update(L=.88,R=.52+.29*g*math.cos(beat*math.pi/2),head=.16*g*math.sin(beat*math.pi/4),yaw=.22*g*math.sin(beat*math.pi/4))
 elif instrument=='drums':state.update(L=.48+(.43 if beat%4 in (0,3) else -.35)*g,R=.48+(.40 if beat%2 else -.33)*g,head=-.4*g if beat%2 else .25*g)
 else:raise Problem('未知演奏乐器')
 return state

def map_instrument_pose(srig,state):
 out=list(srig['stand_4']);values={}
 for name,axis in ROLE_AXES[srig['role']]:
  # Eye/brow mechanisms are not neck-pitch joints.
  if name=='head' and srig['role'] not in ('woody','buzz','jessie','eve','walle'):continue
  if name not in state:continue
  values.setdefault(axis.index,[]).append(axis.map_val(state[name]))
 for j,items in values.items():
  # Rex's two arms share one servo: a single synchronized stroke, not competing writes.
  value=max(items,key=lambda v:abs(v-out[j])) if len(items)>1 else items[0]
  lo,hi=srig.get('instrument_limits',srig['limits_4'])[j];out[j]=max(lo,min(hi,round(value)))
 return tuple(out)

def synthesize_instrument(srig,segments,events,energy_gate,total_ticks,*,is_main,instrument):
 from .dual_dance import _emit_ticks
 stand=srig['stand_4'];vel=srig['max_vels'];frames=[];cur=stand;clock=1
 _emit_ticks(frames,stand,1)
 reserve=min(total_ticks-1,max(8,math.ceil(max((hi-lo)/max(1,v)/.05 for (lo,hi),v in zip(srig['limits_4'],vel)))))
 for beat,(sec,rate) in enumerate(events):
  tick=round(sec/.05)
  if tick<=clock or tick>total_ticks-reserve:continue
  seg=next((s for s in segments if s['start_ms']<=sec*1000<s['end_ms']),segments[-1])
  if seg['focus']=='outro' or rate<=0 or energy_gate(sec)<=0:continue
  lead=seg['focus']=='both' or seg['focus']==('lead_a' if is_main else 'lead_b')
  target=map_instrument_pose(srig,playing_state(instrument,beat,lead));gap=tick-clock
  movement=min(gap,8 if instrument=='drums' else 12)
  scale=min([1.]+[vel[j]*movement*.05/max(1,abs(target[j]-cur[j])) for j in range(4)])
  target=tuple(cur[j]+math.trunc((target[j]-cur[j])*scale) for j in range(4))
  if gap>movement:_emit_ticks(frames,cur,gap-movement)
  _emit_ticks(frames,target,movement);cur=target;clock=tick
 remaining=total_ticks-clock
 if remaining:
  movement=min(remaining,max(1,math.ceil(max(abs(cur[j]-stand[j])/max(1,vel[j])/.05 for j in range(4)))))
  _emit_ticks(frames,stand,movement)
  if remaining>movement:_emit_ticks(frames,stand,remaining-movement)
 return frames
