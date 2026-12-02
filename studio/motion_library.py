"""Versioned choreography registry and strict, shared request validation."""
import json
import math
from functools import lru_cache
from .core import ROOT, Problem


@lru_cache(maxsize=1)
def algorithms():
    return json.loads((ROOT / 'data/motion_algorithms.json').read_text())['algorithms']


def normalize_style(value, role, mode='solo'):
    if not isinstance(value, dict) or value.get('type') not in ('dialogue', 'music') or value.get('intensity') not in ('gentle', 'natural', 'intense'):
        raise Problem('无效动作类型或强度')
    out = {'type': value['type'], 'intensity': value['intensity']}
    algorithm = value.get('algorithm', 'legacy')
    if not isinstance(algorithm, str):
        raise Problem('动作风格无效')
    if algorithm == 'legacy':
        # Existing content keeps its historical generator and exact data shape.
        if 'algorithm' in value:
            out['algorithm'] = 'legacy'
        return out
    definition = next((a for a in algorithms() if a['id'] == algorithm), None)
    if not definition or out['type'] != definition['type'] or role not in definition['roles'] or mode != 'solo':
        raise Problem('所选动作风格不支持当前角色或内容类型，请切换风格或角色')
    version = value.get('algorithm_version', definition['version'])
    # Saved 1.0 drafts remain editable; regeneration upgrades to the corrected clock.
    if algorithm == 'dynamic_tempo_rhythm' and version == '1.0.0':
        version = definition['version']
    if version != definition['version']:
        raise Problem('动作策略版本不可用，请刷新后重新选择')
    amplitude = value.get('amplitude', 1.0)
    offset = value.get('sync_offset_ms', 0)
    pace = value.get('pace', 'normal')
    encoding = value.get('encoding', 'keyframes')
    if type(amplitude) not in (int, float) or not math.isfinite(amplitude) or not .4 <= amplitude <= 1:
        raise Problem('动作幅度须在40%～100%之间')
    if type(offset) is not int or not -500 <= offset <= 500:
        raise Problem('动作同步偏移须为-500～500毫秒整数')
    if pace not in ('normal', 'half') or encoding not in ('keyframes', 'dense'):
        raise Problem('无效动作速度或输出方式')
    out.update(algorithm=algorithm, algorithm_version=version, amplitude=float(amplitude), pace=pace, sync_offset_ms=offset, encoding=encoding)
    if definition.get('arrangement_editor'):
        from .arrangement_plan import normalize_arrangement
        out['arrangement']=normalize_arrangement(value.get('arrangement'))
    if definition.get('custom_params_editor'):
        from .custom_choreo_motion import normalize_custom_params
        out['custom_params'] = normalize_custom_params(value.get('custom_params'))
    return out


def recommend_music_style(audio_path, duration_ms, role, mode='solo', _analysis=None):
    """Recommend a music choreography algorithm from lightweight audio beat/energy features."""
    from .music_analyzer import analyze_music_profile, recommend_algorithm
    profile = analyze_music_profile(audio_path, duration_ms, _analysis=_analysis)
    return recommend_algorithm(profile, role, mode=mode)
