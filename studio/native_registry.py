"""Trusted original identities and compatibility aliases; never a trigger whitelist."""
import json,re
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
LEGACY={('buzz-action-01','woody'):1,('woody-action-01','buzz'):2,('woody-action-09','buzz'):3}
def original(source,partner):
 entries=json.loads((ROOT/'data/native_catalog.json').read_text())['entries']
 entry=next((s for s in entries if s['id']==source),None)
 roles={r['id'] for r in json.loads((ROOT/'data/roles.json').read_text())}
 if not entry or (partner not in roles and partner!='solo') or partner==entry['role_id']:raise ValueError('无效原声与伙伴')
 if entry.get('issue') or not entry.get('audio_file') or (not entry.get('music_only') and not entry.get('factory_text')):raise ValueError('原声动作或台词尚未完整导入')
 return entry
def opener(source,partner):
 e=original(source,partner)
 return {'performance':f"{e['role_id']}:{e['action_number']}",'action_sha256':e['action_sha256'],'action_bytes':e['action_bytes'],
         'audio_sha256':e['audio_sha256'],'audio_bytes':e['audio_bytes'],'already_played_text':'' if e.get('music_only') else e['factory_text'],
         **({'already_played_kind':'music','already_played_description':e.get('factory_text','')} if e.get('music_only') else {}),
         'source':'SD original; completed action AND audio; never replay'}
def lookup_key(source,partner):
 e=original(source,partner)
 return f"{e['role_id']}/{partner}/{e['action_sha256']}"
def script_id(source,partner):return LEGACY.get((source,partner),1)
