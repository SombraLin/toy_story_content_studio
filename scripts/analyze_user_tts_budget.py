#!/usr/bin/env python3
"""Summarize cached ready TTS speed without exporting text, voice IDs or credentials."""
import argparse,json,re,sqlite3,statistics
from collections import defaultdict
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument('databases',nargs='+',type=Path);args=p.parse_args();speeds=defaultdict(list);seen=set()
for path in args.databases:
 with sqlite3.connect('file:'+str(path.resolve())+'?mode=ro',uri=True) as c:rows=c.execute("SELECT metadata FROM speech WHERE status='ready'").fetchall()
 for row in rows:
  r=json.loads(row[0]);identity=(r.get('sha256'),r.get('text'))
  if r.get('model')!='qwen-audio-3.1-tts-flash' or r.get('rate')!=1.0 or identity in seen:continue
  seen.add(identity);n=len(re.sub(r'[^\w\u4e00-\u9fff]','',r['text']));sec=r['duration_ms']/1000
  if n>=8 and sec>=1:speeds[r['speaker_id']].append(n/sec)
result={}
for role,values in sorted(speeds.items()):
 values.sort();result[role]={'samples':len(values),'characters_per_second':{'min':round(min(values),3),'p10':round(values[int((len(values)-1)*.1)],3),'median':round(statistics.median(values),3)}}
print(json.dumps({'model':'qwen-audio-3.1-tts-flash','rate':1.0,'character_count':'word characters excluding punctuation','roles':result},ensure_ascii=False,indent=2))
