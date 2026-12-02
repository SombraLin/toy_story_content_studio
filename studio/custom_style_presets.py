"""Persistent user-created custom choreography presets published to the APP style list."""
from __future__ import annotations

import json, re, secrets, time
from .core import Problem
from .custom_choreo_motion import describe_custom_params, normalize_custom_params


class CustomStylePresets:
 def __init__(self, studio):
  self.studio = studio
  with studio.connect() as c:
   c.execute('''CREATE TABLE IF NOT EXISTS custom_style_presets(
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT NOT NULL,
    params TEXT NOT NULL,
    created REAL NOT NULL
   )''')

 def _to_dict(self, row):
  params = json.loads(row['params'])
  return {
   'id': row['id'],
   'name': row['name'],
   'description': row['description'],
   'params': params,
   'created': row['created'],
  }

 def list(self):
  with self.studio.connect() as c:
   rows = c.execute('SELECT * FROM custom_style_presets ORDER BY created DESC, id DESC').fetchall()
  return {'presets': [self._to_dict(r) for r in rows]}

 def get(self, preset_id):
  if not isinstance(preset_id, str) or not re.fullmatch(r'cp_[0-9a-f]{12}', preset_id):
   raise Problem('自定义风格预设不存在', 404)
  with self.studio.connect() as c:
   row = c.execute('SELECT * FROM custom_style_presets WHERE id=?', (preset_id,)).fetchone()
  if not row:
   raise Problem('自定义风格预设不存在', 404)
  return self._to_dict(row)

 def create(self, name, params, description=''):
  clean_name = name.strip() if isinstance(name, str) else ''
  if not clean_name or len(clean_name) > 40:
   raise Problem('风格名称须为 1～40 字')
  clean_params = normalize_custom_params(params)
  clean_desc = (description.strip() if isinstance(description, str) else '')[:120]
  if not clean_desc:
   clean_desc = describe_custom_params(clean_params)
  preset_id = 'cp_' + secrets.token_hex(6)
  now = time.time()
  with self.studio.connect() as c:
   if c.execute('SELECT COUNT(*) FROM custom_style_presets').fetchone()[0] >= 50:
    raise Problem('自定义风格预设最多保存 50 个，请先删除不用的预设')
   c.execute(
    'INSERT INTO custom_style_presets(id,name,description,params,created) VALUES(?,?,?,?,?)',
    (preset_id, clean_name, clean_desc, json.dumps(clean_params, ensure_ascii=False), now),
   )
  return self.get(preset_id)

 def delete(self, preset_id):
  self.get(preset_id)
  with self.studio.connect() as c:
   c.execute('DELETE FROM custom_style_presets WHERE id=?', (preset_id,))
  return {'ok': True, 'id': preset_id}
