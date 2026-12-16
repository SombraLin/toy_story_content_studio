"""Restrained co-speech gestures on the full audio clock.

Acoustic activity gates every automatic gesture. Semantic accents receive a
full-amplitude opening pose and hold, then a large change every 2.5..4.5 s
with an 8 s emblem cooldown. PCM decoding is windowed; text and motion history are not.
Rex jaw sync runs independently from body gestures.
"""
from __future__ import annotations

import array
import hashlib
import json
import math
import random
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Sequence

from .tts_markup import CONTROL_TAGS, TAG
from .woody_speech_motion import (
    DATA_DIR,
    FRAME_SIZE,
    JOINT_COUNT,
    NO_AUDIO_CODE,
    TICK_MS,
    TICK_SEC,
    _Clause,
    _Peak,
    _analyze_pcm,
    _decode_pcm_16k,
    _serialize_frame,
)

VEL_SAFETY = 0.92
MAX_PEER_FRAMES = 250  # Hardware peer-greetings .bin limit is 16384B (277 frames)
SIGNATURE_MOTIFS_PATH = DATA_DIR / "signature_motifs.json"


@dataclass(frozen=True)
class ServoAxis:
    index: int
    rest: int
    pos: int
    neg: int | None = None

    def map_val(self, v: float) -> float:
        v = max(-1.0, min(1.0, v))
        if v >= 0.0:
            return self.rest + (self.pos - self.rest) * v
        if self.neg is None:
            return float(self.rest)
        return self.rest + (self.neg - self.rest) * (-v)


# Normalized semantic coordinates:
#   L, R  in [0..1]   (0 = resting down, 1 = full calibrated raise)
#   head  in [-1..1]  (-1 = nod down, +1 = look up / brow lift)
#   yaw   in [-1..1]  (-1 = turn left, +1 = turn right)
#   mouth in [0..1]   (Rex jaw opening)
#   tail  in [-1..1]  (Rex tail swing)
#   eye   in [-1..0]  (Lotso brief blink; 0 = wide open)
ROLE_AXES: dict[str, tuple[tuple[str, ServoAxis], ...]] = {
    "woody": (
        ("L", ServoAxis(0, 70, 5)),
        ("R", ServoAxis(1, 70, 5)),
        ("head", ServoAxis(2, 40, 70, 6)),
        ("yaw", ServoAxis(3, 80, 154, 10)),
    ),
    "buzz": (
        ("L", ServoAxis(0, 173, 12)),
        ("R", ServoAxis(1, 173, 12)),
        ("head", ServoAxis(2, 60, 94, 12)),
        ("yaw", ServoAxis(3, 90, 172, 12)),
    ),
    "jessie": (
        ("L", ServoAxis(0, 20, 100)),
        ("yaw", ServoAxis(1, 60, 104, 12)),
        ("R", ServoAxis(2, 20, 100)),
        ("head", ServoAxis(3, 60, 60, 6)),
    ),
    "lotso": (
        ("head", ServoAxis(0, 10, 70)),
        ("eye", ServoAxis(1, 180, 180, 122)),
        ("R", ServoAxis(2, 180, 55)),
        ("L", ServoAxis(3, 180, 20)),
    ),
    "alien": (
        ("yaw", ServoAxis(0, 80, 148, 20)),
        ("head", ServoAxis(1, 80, 120, 24)),
        ("R", ServoAxis(2, 150, 12)),
        ("L", ServoAxis(3, 150, 20)),
    ),
    "rex": (
        ("mouth", ServoAxis(0, 170, 18)),
        ("L", ServoAxis(1, 60, 120)),
        ("R", ServoAxis(1, 60, 120)),
        ("tail", ServoAxis(2, 90, 150, 30)),
        ("yaw", ServoAxis(3, 170, 28, 28)),
    ),
    "eve": (
        ("L", ServoAxis(0, 170, 15)),
        ("R", ServoAxis(1, 170, 15)),
        ("head", ServoAxis(2, 50, 130, 40)),
        ("yaw", ServoAxis(3, 95, 155, 20)),
    ),
    "walle": (
        ("L", ServoAxis(0, 155, 15)),
        ("R", ServoAxis(1, 155, 15)),
        ("head", ServoAxis(2, 70, 130, 15)),
        ("yaw", ServoAxis(3, 90, 145, 20)),
    ),
    "minion_james": (
        ("L", ServoAxis(0, 70, 15, 95)),
        ("R", ServoAxis(1, 95, 15)),
        ("head", ServoAxis(2, 90, 160, 20)),
        ("yaw", ServoAxis(3, 80, 145, 15)),
    ),
    "minion_henry": (
        ("L", ServoAxis(0, 90, 20, 165)),
        ("R", ServoAxis(1, 80, 20, 165)),
        ("head", ServoAxis(2, 90, 165, 15)),
        ("yaw", ServoAxis(3, 90, 165, 15)),
    ),
}


@dataclass(frozen=True)
class DollRig:
    role: str
    stand: tuple[int, ...]
    limits: tuple[tuple[int, int], ...]
    max_vels: tuple[float, ...]
    axes: tuple[tuple[str, ServoAxis], ...]
    lip_sync: bool
    has_tail: bool
    has_blink: bool


@lru_cache(maxsize=32)
def get_doll_rig(role: str) -> DollRig:
    from .doll_motion import load_doll_catalog
    from .dolls import SUPPORTED_ROLES, role_for_doll_id
    from .woody_speech_motion import SPEECH_POSE_FILES, load_speech_catalog

    r = role_for_doll_id(role)
    if r not in ROLE_AXES and r not in SUPPORTED_ROLES:
        raise ValueError(f"Unsupported speech motion role: {role}")
    if r in SPEECH_POSE_FILES:
        scat = load_speech_catalog(r)
        stand = scat.stand_joints
        limits = scat.limits
        max_vels = scat.max_joint_velocities
    else:
        dcat = load_doll_catalog(r)
        stand = dcat.stand_joints
        pool = (stand,) + dcat.poses_low + dcat.poses_mid + dcat.poses_high
        limits = tuple((min(p[j] for p in pool), max(p[j] for p in pool)) for j in range(JOINT_COUNT))
        max_vels = dcat.max_joint_velocities

    if r in ROLE_AXES:
        axes = ROLE_AXES[r]
    else:
        def _mk_axis(idx: int) -> ServoAxis:
            lo, hi = limits[idx]
            st = stand[idx]
            pos = hi if abs(hi - st) >= abs(lo - st) else lo
            neg = lo if pos == hi and lo < st else (hi if pos == lo and hi > st else None)
            return ServoAxis(idx, st, pos, neg)
        axes = (
            ("L", _mk_axis(0)),
            ("R", _mk_axis(1)),
            ("head", _mk_axis(2)),
            ("yaw", _mk_axis(3)),
        )

    return DollRig(
        role=r,
        stand=stand,
        limits=limits,
        max_vels=max_vels,
        axes=axes,
        lip_sync=(r == "rex"),
        has_tail=(r == "rex"),
        has_blink=(r == "lotso"),
    )


def map_pose(rig: DollRig, state: dict[str, float]) -> tuple[int, ...]:
    out = list(rig.stand)
    chosen: dict[int, tuple[float, float]] = {}
    for name, axis in rig.axes:
        raw = axis.map_val(state.get(name, 0.0))
        dev = abs(raw - axis.rest)
        if axis.index not in chosen or dev > chosen[axis.index][0]:
            chosen[axis.index] = (dev, raw)
    for idx, (_, raw) in chosen.items():
        lo, hi = rig.limits[idx]
        out[idx] = max(lo, min(hi, int(round(raw))))
    return tuple(out)


def min_transition_ticks(rig: DollRig, src: Sequence[int], dst: Sequence[int]) -> int:
    req = 1
    for j in range(4):
        diff = abs(int(dst[j]) - int(src[j]))
        if diff > 0:
            lim = rig.max_vels[j] * VEL_SAFETY
            req = max(req, math.ceil(diff / (lim * TICK_SEC)))
    return req


@dataclass(frozen=True)
class DeliveryStyle:
    name: str
    compat_profile: str
    amp: float
    accent_ticks: int
    min_peak_gap: float
    beat_depth: float
    head_base: float
    space_height: float
    hold_keep: float
    yaw_range: float


DELIVERY_STYLES: dict[str, DeliveryStyle] = {
    "excited": DeliveryStyle("excited", "intense", 1.00, 4, 0.34, 0.44, 0.24, 0.62, 0.56, 0.78),
    "amazed": DeliveryStyle("amazed", "animated", 1.00, 4, 0.38, 0.40, 0.36, 0.58, 0.58, 0.72),
    "angry": DeliveryStyle("angry", "intense", 1.00, 3, 0.32, 0.46, -0.10, 0.60, 0.54, 0.70),
    "urgent": DeliveryStyle("urgent", "intense", 0.96, 3, 0.30, 0.42, 0.14, 0.56, 0.52, 0.85),
    "playful": DeliveryStyle("playful", "animated", 0.98, 4, 0.38, 0.40, 0.18, 0.56, 0.54, 0.82),
    "sincere": DeliveryStyle("sincere", "conversational", 0.95, 5, 0.42, 0.36, 0.08, 0.52, 0.58, 0.64),
    "conversational": DeliveryStyle("conversational", "conversational", 0.94, 5, 0.44, 0.36, 0.10, 0.52, 0.56, 0.68),
    "warm": DeliveryStyle("warm", "conversational", 0.86, 6, 0.48, 0.30, -0.06, 0.48, 0.58, 0.56),
    "calm": DeliveryStyle("calm", "calm", 0.72, 7, 0.62, 0.24, -0.26, 0.38, 0.56, 0.44),
}

EMOTION_MAP: dict[str, str] = {
    "excited": "excited",
    "shouting": "excited",
    "amazed": "amazed",
    "curious": "playful",
    "mischievously": "playful",
    "sarcastic": "playful",
    "scornful": "playful",
    "very fast": "playful",
    "like dracula": "playful",
    "angry": "angry",
    "deep and loud shouting": "angry",
    "panicked": "urgent",
    "trembling": "calm",
    "serious": "sincere",
    "neutral": "conversational",
    "empathetic": "warm",
    "whispers": "calm",
    "asmr": "calm",
    "sad": "calm",
    "crying": "calm",
    "tired": "calm",
    "bored": "calm",
    "reluctantly": "calm",
    "very slowly": "calm",
}


def resolve_style(emotion: str, inferred: str, intensity: str) -> DeliveryStyle:
    emo = (emotion or "neutral").strip().lower()
    if emo in ("", "auto", "default", "neutral"):
        key = "conversational"
    else:
        key = EMOTION_MAP.get(emo, "conversational")
    st = DELIVERY_STYLES[key]
    norm_int = (intensity or "natural").strip().lower()
    if norm_int == "gentle":
        return DeliveryStyle(
            st.name, "calm", st.amp * 0.62, st.accent_ticks + 2, st.min_peak_gap * 1.25,
            st.beat_depth * 0.7, st.head_base, st.space_height * 0.75, st.hold_keep, st.yaw_range * 0.65,
        )
    if norm_int == "intense":
        return DeliveryStyle(
            st.name, "intense", min(1.0, st.amp * 1.12), max(3, st.accent_ticks - 1), st.min_peak_gap * 0.85,
            st.beat_depth * 1.2, st.head_base, min(0.68, st.space_height * 1.15), st.hold_keep, st.yaw_range * 1.1,
        )
    return st


# Semantic lexicon ordered by specificity
SEMANTIC_LEXICON: tuple[tuple[str, int, tuple[str, ...]], ...] = (
    ("reassure", 12, ("不要紧张", "别担心", "别怕", "别哭", "不要担心", "不会有问题", "不是不可以")),
    ("celebrate", 10, ("生日快乐", "新年快乐", "节日快乐", "恭喜", "万岁", "干杯", "太棒了", "太好了", "欢呼", "庆祝", "风头")),
    ("wide", 9, ("全世界", "全宇宙", "所有", "一切", "满满", "无限", "整个", "每一天", "越来越", "心想事成", "财源滚滚")),
    ("sky", 8, ("飞向", "起飞", "天空", "星星", "宇宙", "梦想", "未来", "最高", "向上", "出发")),
    ("gratitude", 8, ("谢谢", "感谢", "辛苦", "陪伴", "温暖", "照顾", "感动", "心里", "珍惜")),
    ("audience", 8, ("大家", "你们", "各位", "朋友们", "小朋友", "所有人")),
    ("offer", 7, ("祝你", "祝您", "祝福", "送给", "给你", "献给", "愿你", "希望", "好运", "健康", "平安", "开心", "快乐")),
    ("affirm", 7, ("一定", "当然", "没错", "肯定", "必须", "绝对", "保证", "放心")),
    ("gentle_no", 7, ("不要", "别担心", "别怕", "别忘", "不会", "不能", "没有")),
    ("look", 6, ("快看", "你看", "看啊", "瞧", "那边", "这边")),
    ("self_ref", 5, ("我们", "咱们", "我")),
    ("you_ref", 5, ("你", "您")),
)

NONVERBAL_TAG_KIND = {
    "giggles": "laugh",
    "laughing": "laugh",
    "sighing": "sigh",
    "gasp": "gasp",
    "clears throat": "throat",
}

SPLIT_PUNCT = set("，。！？；：、,.!?;:…")
SENTENCE_FINAL = set("。！？.!?…")


@dataclass
class SemanticCue:
    kind: str
    priority: int
    ratio: float  # 0..1 relative position within phrase


@dataclass
class TextPhrase:
    text: str
    punct: str
    weight: float
    style_override: str | None
    cues: list[SemanticCue] = field(default_factory=list)

    @property
    def is_question(self) -> bool:
        t = self.text.strip()
        return self.punct in ("？", "?") or t.endswith(("吗", "呢")) or "怎么" in t or "为什么" in t

    @property
    def is_exclaim(self) -> bool:
        return self.punct in ("！", "!")


def _spoken_weight(s: str) -> float:
    total = 0.0
    for ch in s:
        if "\u4e00" <= ch <= "\u9fff":
            total += 1.0
        elif ch.isalnum():
            total += 0.45
    return max(1.0, total)


def parse_text_phrases(text: str, tts_markup: str = "") -> list[TextPhrase]:
    src = (tts_markup or text or "").strip()
    if not src:
        return [TextPhrase("", "。", 1.0, None, [])]

    clean_chars: list[str] = []
    inline_tags: list[tuple[int, str]] = []
    pos = 0
    for m in TAG.finditer(src):
        seg = src[pos:m.start()]
        clean_chars.append(seg)
        cur_len = sum(len(x) for x in clean_chars)
        inline_tags.append((cur_len, m[0][1:-1].lower()))
        pos = m.end()
    clean_chars.append(src[pos:])
    clean = "".join(clean_chars)

    raw_spans: list[tuple[int, int, str]] = []
    start = 0
    for idx, ch in enumerate(clean):
        if ch in SPLIT_PUNCT:
            if idx > start:
                raw_spans.append((start, idx, ch))
            elif raw_spans:
                ps, pe, _ = raw_spans[-1]
                raw_spans[-1] = (ps, pe, ch)
            start = idx + 1
    if start < len(clean):
        raw_spans.append((start, len(clean), "。"))
    if not raw_spans:
        raw_spans = [(0, len(clean), "。")]

    phrases: list[TextPhrase] = []
    cur_control: str | None = None
    for s_idx, e_idx, punct in raw_spans:
        for t_pos, t_name in inline_tags:
            if t_pos <= s_idx and t_name in CONTROL_TAGS:
                cur_control = t_name
        seg = clean[s_idx:e_idx]
        span_len = max(1, e_idx - s_idx)
        cues: list[SemanticCue] = []

        # Nonverbal tags inside or right before this phrase
        for t_pos, t_name in inline_tags:
            if s_idx <= t_pos <= e_idx and t_name in NONVERBAL_TAG_KIND:
                cues.append(SemanticCue(NONVERBAL_TAG_KIND[t_name], 11, (t_pos - s_idx) / span_len))

        occupied = [False] * len(seg)
        flat_lex = sorted(
            ((pat, kind, prio) for kind, prio, pats in SEMANTIC_LEXICON for pat in pats),
            key=lambda item: -len(item[0]),
        )
        for pat, kind, prio in flat_lex:
            loc = seg.find(pat)
            while loc >= 0:
                rng_idx = range(loc, loc + len(pat))
                if not any(occupied[i] for i in rng_idx):
                    for i in rng_idx:
                        occupied[i] = True
                    cues.append(SemanticCue(kind, prio, (loc + len(pat) * 0.5) / span_len))
                loc = seg.find(pat, loc + 1)

        cues.sort(key=lambda c: (-c.priority, c.ratio))
        selected = cues[:2]
        selected.sort(key=lambda c: c.ratio)
        phrases.append(TextPhrase(seg, punct, _spoken_weight(seg), cur_control, selected))

    return phrases


@lru_cache(maxsize=2)
def load_signature_motifs() -> dict:
    if not SIGNATURE_MOTIFS_PATH.is_file():
        return {"universal_motifs": [], "role_motifs": {}}
    return json.loads(SIGNATURE_MOTIFS_PATH.read_text(encoding="utf-8"))


def match_signature_motif(role: str, text: str) -> dict | None:
    """Match the highest-priority character signature or universal emblem motif for a phrase."""
    t = (text or "").strip()
    if not t:
        return None
    bank = load_signature_motifs()
    candidates = list(bank.get("role_motifs", {}).get(role, ())) + list(bank.get("universal_motifs", ()))
    best: tuple[int, int, dict] | None = None
    for motif in candidates:
        if motif.get('id') == 'woody_sheriff_greet' and not any(w in t for w in ('嗨', '你好', '伙计们', '很高兴认识', '大家好', '打招呼')):
            continue
        if motif.get("mode") == "waist_shake_negate" and any(w in t for w in ("不要紧张", "别担心", "别怕", "别哭", "不要担心", "不会有问题", "不是不", "不能不", "不要忘", "别忘")):
            continue
        prio = int(motif.get("priority", 10))
        for kw in motif.get("keywords", ()):
            if kw and kw in t:
                score = (prio, len(kw), motif)
                if best is None or (score[0], score[1]) > (best[0], best[1]):
                    best = score
    return best[2] if best else None


def _emit_signature_motif(
    motif: dict, rig: DollRig, s_tick: int, e_tick: int,
    peaks: Sequence[_Peak], st: DeliveryStyle, lead_hand: str,
    yaw_dir: float, add_target,
) -> dict[str, float]:
    """One emblem per idea: no internal beat loops or three-nod sequences."""
    a = st.amp
    mode = motif.get("mode", "")
    other = "L" if lead_hand == "R" else "R"
    base = {lead_hand: .95, other: .32, "head": .15 * a, "yaw": .15 * yaw_dir * a}
    if mode == "nod_or_blink_affirm":
        if rig.has_blink:
            seq = [{**base, "head": .75 * a, "eye": -1.0}, {**base, "head": .65 * a, "eye": 0.0}]
        elif rig.lip_sync:
            seq = [{**base, "L": .8 * a, "tail": .6}, {**base, "tail": 0.0}]
        else:
            seq = [{**base, "head": -.8 * a}, {**base, "head": .2 * a}]
    elif mode == "waist_shake_negate":
        if rig.has_blink:
            seq = [{**base, "L": .8 * a, "R": .25 * a}, {**base, "L": .25 * a, "R": .8 * a}, base]
        else:
            seq = [{**base, "yaw": -.65 * a}, {**base, "yaw": .65 * a}, {**base, "yaw": 0.0}]
    elif mode == "wave_right_arm":
        seq = [{**base, "L": .10, "R": 1.0}, {**base, "L": .10, "R": .45}, {**base, "L": .10, "R": 1.0}]
    elif mode in ("hold_high_welcome", "alien_worship"):
        seq = [{**base, "L": 1.0, "R": 1.0, "head": .9 * a}]
    elif mode == "lock_right_comm":
        seq = [{"L": 0.0, "R": 1.0, "head": -.65 * a, "yaw": -.45 * a},
               {"L": 0.0, "R": 1.0, "head": .25 * a, "yaw": 0.0}]
    elif mode == "gentle_blink_goodnight":
        seq = [{**base, "head": .55 * a, "eye": -.95}, {**base, "head": .45 * a, "eye": 0.0}]
    elif mode == "right_salute_nod":
        seq = [{**base, "R": 1.0, "head": -.6 * a}, {**base, "R": 1.0, "head": .2 * a}]
    elif mode in ("hero_launch", "double_cheer_bounce", "rex_joy_wag"):
        seq = [{**base, "L": .95 * a, "R": 1.0 * a, "head": .8 * a, "tail": .7}]
    elif mode == "rally_scan":
        seq = [{**base, "R": .85 * a, "yaw": -.6 * a}, {**base, "R": .85 * a, "yaw": .6 * a}]
    else:
        seq = [base]
    last = base
    for i, pose in enumerate(seq):
        tick = s_tick + i * 8
        if tick > e_tick:
            break
        if mode != 'wave_right_arm' or i % 2 == 0:
            pose = _bold_speaking_pose(pose, lead_hand)
        add_target(tick, pose, 7 if i else 8)
        last = pose
    return last


@dataclass
class GestureTarget:
    tick: int
    state: dict[str, float]
    move_ticks: int


def _pose_for_cue(
    kind: str,
    lead_hand: str,
    yaw_dir: float,
    style: DeliveryStyle,
) -> tuple[dict[str, float], bool]:
    """Return (accent_pose_state, uses_double_beat) for a semantic cue."""
    a = style.amp
    other = "L" if lead_hand == "R" else "R"
    yaw = yaw_dir * style.yaw_range

    if kind == "reassure":
        return {lead_hand: .65 * a, other: .28 * a, "head": .12 * a, "yaw": .12 * yaw_dir * a}, False
    if kind in ("celebrate", "laugh"):
        return {"L": 1.00 * a, "R": 1.00 * a, "head": 0.90 * a, "yaw": yaw * 0.65, "tail": 1.00 * yaw_dir}, True
    if kind == "wide":
        return {"L": 0.95 * a, "R": 0.95 * a, "head": 0.72 * a, "yaw": yaw * 0.80, "tail": 0.90 * yaw_dir}, False
    if kind == "sky":
        return {lead_hand: 1.00 * a, other: 0.42 * a, "head": 0.95 * a, "yaw": yaw * 0.85, "tail": 0.85 * yaw_dir}, False
    if kind == "gratitude":
        return {"L": 0.72 * a, "R": 0.72 * a, "head": -0.68 * a, "yaw": yaw * 0.55, "tail": 0.65 * yaw_dir}, False
    if kind == "audience":
        return {"L": 0.86 * a, "R": 0.86 * a, "head": 0.56 * a, "yaw": 0.95 * yaw_dir * a, "tail": 0.90 * yaw_dir}, False
    if kind == "offer":
        return {lead_hand: 0.94 * a, other: 0.54 * a, "head": 0.54 * a, "yaw": yaw * 0.90, "tail": 0.80 * yaw_dir}, False
    if kind == "affirm":
        return {lead_hand: 0.88 * a, other: 0.38 * a, "head": -0.82 * a, "yaw": yaw * 0.60, "tail": 0.75 * yaw_dir}, False
    if kind == "gentle_no":
        return {"L": 0.74 * a, "R": 0.74 * a, "head": -0.32 * a, "yaw": -0.92 * yaw_dir * a, "tail": -0.85 * yaw_dir}, False
    if kind == "look":
        return {lead_hand: 0.92 * a, other: 0.28 * a, "head": 0.76 * a, "yaw": 0.96 * yaw_dir * a, "tail": 0.80 * yaw_dir}, False
    if kind == "gasp":
        return {"L": 0.94 * a, "R": 0.94 * a, "head": 0.92 * a, "yaw": 0.0, "tail": 0.90 * yaw_dir}, False
    if kind == "sigh":
        return {"L": 0.36 * a, "R": 0.36 * a, "head": -0.85 * a, "yaw": yaw * 0.45, "tail": -0.55 * yaw_dir}, False
    if kind == "throat":
        return {lead_hand: 0.64 * a, other: 0.30 * a, "head": 0.70 * a, "yaw": 0.0, "tail": 0.55 * yaw_dir}, False
    if kind == "self_ref":
        return {lead_hand: 0.78 * a, other: 0.78 * a, "head": -0.45 * a, "yaw": 0.0, "tail": 0.65 * yaw_dir}, False
    # Default conversational / you_ref gesture
    return {lead_hand: 0.90 * a, other: 0.32 * a, "head": max(-0.85, min(0.90, style.head_base + 0.48 * a)), "yaw": yaw, "tail": 0.80 * yaw_dir}, False


def _hold_from_accent(accent: dict[str, float], style: DeliveryStyle) -> dict[str, float]:
    """Post-accent hold: arms stay elevated in gesture space with clear contrast from peak."""
    return dict(accent)


def _syllable_envelope_ticks(samples: array.array, duration_ticks: int) -> list[float]:
    """Compute per-50ms-tick normalized vocal energy for Rex lip-sync."""
    if not samples or duration_ticks <= 0:
        return [0.0] * max(1, duration_ticks)
    spc = 800  # 50ms at 16kHz
    vals: list[float] = []
    for t in range(duration_ticks):
        a = t * spc
        b = min(len(samples), a + spc)
        if b <= a:
            vals.append(0.0)
            continue
        acc = 0.0
        for s in samples[a:b]:
            v = s / 32768.0
            acc += v * v
        vals.append(math.sqrt(acc / (b - a)))
    peak = max(vals) if vals else 0.0
    if peak < 1e-4:
        return [0.0] * duration_ticks
    return [min(1.0, max(0.0, (v / peak - 0.12) / 0.72)) for v in vals]


def _align_phrases_to_clauses(phrases: list[TextPhrase], clauses: Sequence[_Clause], body_end_sec: float) -> list[tuple[TextPhrase, float, float, tuple[_Peak, ...]]]:
    """Map semantic text phrases onto acoustic speech clauses proportionally."""
    if not clauses:
        return []

    if len(phrases) == len(clauses):
        return [(p, c.start_sec, min(body_end_sec, c.end_sec), c.peaks) for p, c in zip(phrases, clauses)]

    # Distribute phrases across total voiced duration, snapping boundaries to real clause gaps when close
    voiced_total = sum(max(0.12, c.end_sec - c.start_sec) for c in clauses)
    weight_total = sum(p.weight for p in phrases) or 1.0
    all_peaks = tuple(pk for c in clauses for pk in c.peaks if pk.time_sec <= body_end_sec)

    # Map cumulative voiced time -> wall clock time (preserving real inter-clause silences!)
    segments: list[tuple[float, float, float]] = []
    v_acc = 0.0
    for c in clauses:
        dur = max(0.08, c.end_sec - c.start_sec)
        segments.append((v_acc, v_acc + dur, c.start_sec))
        v_acc += dur

    def voiced_to_wall(v_pos: float, is_end: bool = False) -> float:
        for idx, (vs, ve, wall_s) in enumerate(segments):
            if v_pos <= ve + 1e-6 or idx == len(segments) - 1:
                if is_end and abs(v_pos - ve) <= 0.06:
                    return min(body_end_sec, wall_s + (ve - vs))
                if not is_end and abs(v_pos - vs) <= 0.06:
                    return wall_s
                return min(body_end_sec, wall_s + max(0.0, min(ve - vs, v_pos - vs)))
        return min(body_end_sec, clauses[-1].end_sec)

    mapped = []
    w_cursor = 0.0
    for p in phrases:
        v0 = voiced_total * (w_cursor / weight_total)
        w_cursor += p.weight
        v1 = voiced_total * (w_cursor / weight_total)
        t0 = voiced_to_wall(v0, is_end=False)
        t1 = max(t0 + 0.16, voiced_to_wall(v1, is_end=True))
        sub_peaks = tuple(pk for pk in all_peaks if t0 - 0.04 <= pk.time_sec <= t1 + 0.04)
        mapped.append((p, t0, min(body_end_sec, t1), sub_peaks))
    return mapped


@dataclass
class SpeechMotionState:
    """Per-export, per-role history on the original audio clock (never global)."""
    gesture_times_ms: list[int] = field(default_factory=list)
    last_family_ms: dict[str, int] = field(default_factory=dict)
    last_family: str = ""
    recent_entries: list[tuple] = field(default_factory=list)
    partner_side: int = 0
    answering: bool = False
    short_count: int = 0


def _analyze_speech_audio(path: Path, duration_ms: int, start_ms: int, lip_sync: bool):
    """Bound PCM memory while retaining a single full-length planning clock."""
    clauses: list[_Clause] = []
    energy: list[float] = []
    for offset in range(0, duration_ms, 30000):
        span = min(30000, duration_ms - offset)
        samples = _decode_pcm_16k(path, start_ms=start_ms + offset, span_ms=span)
        local, _ = _analyze_pcm(samples, span / 1000, .40)
        if lip_sync:
            energy.extend(_syllable_envelope_ticks(samples, span // TICK_MS))
        for c in local:
            shift = offset / 1000
            shifted = _Clause(c.start_sec + shift, c.end_sec + shift, c.mean_energy,
                              c.peak_energy, c.end_ratio,
                              tuple(_Peak(pk.time_sec + shift, pk.strength, pk.is_strong) for pk in c.peaks))
            if clauses and shifted.start_sec - clauses[-1].end_sec <= .24:
                prev = clauses.pop()
                shifted = _Clause(prev.start_sec, shifted.end_sec,
                                  (prev.mean_energy + shifted.mean_energy) / 2,
                                  max(prev.peak_energy, shifted.peak_energy), shifted.end_ratio,
                                  prev.peaks + shifted.peaks)
            clauses.append(shifted)
    return tuple(clauses), energy


def _bold_speaking_pose(state: dict[str, float], hand: str) -> dict[str, float]:
    """Frequency never scales down the principal arm's calibrated excursion."""
    result = dict(state)
    lead = max(("L", "R"), key=lambda h: result.get(h, 0)) if max(result.get("L", 0), result.get("R", 0)) > .8 else hand
    result[lead] = max(.95, result.get(lead, 0))
    return result


def _speech_spans(clauses):
    spans = []
    for clause in clauses:
        if spans and clause.start_sec - spans[-1][1] <= 1.0:
            spans[-1] = (spans[-1][0], clause.end_sec)
        else:
            spans.append((clause.start_sec, clause.end_sec))
    return spans


def _still_diagnostics(steps, rig, clauses):
    """Measure actual compiled body holds; jaw/blink frames do not reset them."""
    axes = {axis.index for name, axis in rig.axes if name not in ("mouth", "eye")}
    previous = rig.stand
    clock = 0
    last_arrival = 0
    holds = []
    for pose, speed, delay in steps:
        if any(pose[j] != previous[j] for j in axes):
            holds.append((last_arrival, clock))
            last_arrival = clock + speed * TICK_MS
        clock += speed * TICK_MS + delay * 100
        previous = pose
    holds.append((last_arrival, clock))
    spans = _speech_spans(clauses)
    return max((max(0, min(end, round(b * 1000)) - max(start, round(a * 1000)))
                for start, end in holds for a, b in spans), default=0)


def plan_co_speech_targets(
    rig: DollRig, clauses: Sequence[_Clause], phrases: list[TextPhrase],
    base_style: DeliveryStyle, intensity: str, body_end_tick: int,
    rng: random.Random, tick_energy: list[float], *,
    motion_state: SpeechMotionState | None = None, timeline_start_ms: int = 0,
    diagnostics: dict | None = None,
) -> tuple[list[GestureTarget], list[str]]:
    history = motion_state if motion_state is not None else SpeechMotionState()
    stats = diagnostics if diagnostics is not None else {}
    events = []
    targets: list[GestureTarget] = []
    motifs = []
    min_gap = 70 if intensity == "gentle" else 50
    stats.update(gesture_events=events, suppressed_density=0, suppressed_repeat=0,
                 min_gesture_gap_ms=min_gap * TICK_MS, family_cooldown_ms=8000,
                 max_gestures_per_10s=4, max_speaking_still_ms=0,
                 opening_arrival_ms=None, opening_hold_start_ms=None,
                 principal_arm_amplitude=.95, max_gesture_gap_ms=4500)
    if not clauses or body_end_tick < 8:
        return targets, motifs
    aligned = _align_phrases_to_clauses(phrases, clauses, body_end_tick * TICK_SEC)
    candidates = []
    scene = match_signature_motif(rig.role, ''.join(p.text for p in phrases))
    if scene and scene.get('scope') != 'line':
        scene = None
    for index, (phrase, start, end, peaks) in enumerate(aligned):
        motif = match_signature_motif(rig.role, phrase.text)
        kind = phrase.cues[0].kind if phrase.cues else 'default'
        ratio = phrase.cues[0].ratio if phrase.cues else .35
        if motif:
            matches = [(phrase.text.find(w), len(w)) for w in motif.get('keywords', ()) if w in phrase.text]
            loc, length = min(matches) if matches else (0, 1)
            ratio = (loc + length / 2) / max(1, len(phrase.text))
        wanted = start + (end - start) * ratio
        if peaks:
            wanted = min(peaks, key=lambda pk: abs(pk.time_sec - wanted)).time_sec
        candidates.append((round(wanted / TICK_SEC), phrase, motif, kind, index))

    current = {}
    locked = scene
    last_hand = 'L' if rng.random() < .5 else 'R'
    yaw_sign = 1.0

    def add_target(tick, state, speed):
        if not 2 <= tick <= body_end_tick:
            return False
        pose = dict(state)
        if rig.lip_sync and tick < len(tick_energy):
            pose['mouth'] = min(.92, tick_energy[tick] * 1.1)
        targets.append(GestureTarget(tick, pose, max(6, speed)))
        return True

    def record(tick, family, motif=None, opening=False):
        absolute = timeline_start_ms + tick * TICK_MS
        history.gesture_times_ms = [t for t in history.gesture_times_ms if absolute - 10000 < t] + [absolute]
        history.last_family_ms[family] = absolute
        history.last_family = family
        events.append({'time_ms': absolute, 'family': family, 'motif': motif['id'] if motif else None,
                       'opening': opening})
        if motif:
            motifs.append(motif['id'])

    def available(family, tick):
        return timeline_start_ms + tick * TICK_MS - history.last_family_ms.get(family, -100000) >= 8000

    def variation(tick):
        nonlocal last_hand, yaw_sign
        choices = []
        for variant, family in enumerate(('explain_right', 'explain_left', 'open', 'present')):
            if not available(('scene_' if locked else '') + family, tick):
                continue
            hand = 'R' if variant % 2 == 0 else 'L'
            other = 'L' if hand == 'R' else 'R'
            pose = {hand: .95, other: .22, 'head': .5 if variant % 2 == 0 else -.45,
                    'yaw': .72 if variant < 2 else -.72, 'tail': .85 if variant % 2 == 0 else -.85}
            if variant == 2:
                pose.update(L=.98, R=.98, head=.65)
            if variant == 3:
                pose.update(head=-.65, yaw=.15)
            if locked and locked['mode'] == 'lock_right_comm':
                pose.update(L=0.0, R=1.0, head=(.7, -.7, .7, -.7)[variant], yaw=(-.8, .8, .15, -.15)[variant])
            elif locked and locked['mode'] == 'alien_worship':
                pose.update(L=1.0, R=1.0, head=(1.0, .35, .85, .35)[variant])
            # Rex has one arm channel: vary its large tail/turn rather than
            # treating left/right aliases as different physical arm motions.
            if rig.lip_sync:
                pose.update(tail=(-.9, .9, 0.0, -.9)[variant], yaw=(.1, .8, .8, .1)[variant])
            before, after = map_pose(rig, current), map_pose(rig, pose)
            contrast = max((abs(after[j] - before[j]) / max(1, rig.limits[j][1] - rig.limits[j][0])
                            for j in {a.index for n, a in rig.axes if n not in ('mouth', 'eye')}), default=0)
            choices.append((contrast, hand != last_hand, family, pose, hand))
        if not choices:
            raise ValueError('Speech variation cooldown exhausted')
        _, _, family, pose, hand = max(choices, key=lambda c: (c[0], c[1]))
        last_hand = hand
        return ('scene_' if locked else '') + family, pose

    # A speaking turn always announces its speaker. Enter a full pose directly,
    # then hold it; do not wait for a later lexical/acoustic accent.
    first = aligned[0][0] if aligned else phrases[0]
    first_clause_tick = max(8, round(clauses[0].start_sec / TICK_SEC))
    entry_motif = scene or match_signature_motif(rig.role, first.text)
    if entry_motif and not available(entry_motif['mode'], first_clause_tick):
        stats['suppressed_repeat'] += 1
        entry_motif = None
    entry_kind = first.cues[0].kind if first.cues else 'default'
    hand = 'R'
    entry, _ = _pose_for_cue(entry_kind, hand, 1.0, base_style)
    entry = _bold_speaking_pose(entry, hand)
    if entry_motif and entry_motif['mode'] == 'lock_right_comm':
        entry = {'L': 0.0, 'R': 1.0, 'head': -.65 * base_style.amp, 'yaw': -.45 * base_style.amp}
    if rig.has_blink and base_style.name not in ('angry', 'calm'):
        entry['head'] = max(.52, entry.get('head', 0))
    if not entry_motif and entry_kind == 'default':
        from .performance_planner import Track
        entry = Track(rig, body_end_tick, recent=history.recent_entries).choose(entry, None)
        if history.partner_side:
            entry['yaw'] = history.partner_side * (.55 if history.answering else .28)
        last_hand = max(('L','R'), key=lambda side: entry[side])
    entry_tick = max(first_clause_tick, min_transition_ticks(rig, rig.stand, map_pose(rig, entry)))
    if entry_tick > body_end_tick:
        return targets, motifs
    motif_span = 16 if entry_motif and entry_motif['mode'] in ('wave_right_arm', 'waist_shake_negate') else 8
    if entry_motif and entry_tick + motif_span <= body_end_tick:
        current = _emit_signature_motif(entry_motif, rig, entry_tick, body_end_tick, (), base_style, hand, 1.0, add_target)
        # Entry pose must be conspicuous even for head/brow-only emblems.
        targets[0].state = _bold_speaking_pose(targets[0].state, hand)
        family = entry_motif['mode']
        record(entry_tick, family, entry_motif, opening=True)
        if entry_motif.get('scope') == 'line':
            locked = entry_motif
    else:
        add_target(entry_tick, entry, 8)
        current = entry
        record(entry_tick, entry_kind if entry_kind != 'default' else 'speaker_entry', opening=True)
    history.recent_entries[:] = history.recent_entries[-2:] + [map_pose(rig, targets[0].state)]
    stats['opening_arrival_ms'] = entry_tick * TICK_MS
    stats['opening_hold_start_ms'] = targets[-1].tick * TICK_MS
    last_tick = entry_tick
    used = {0}

    # A continuing voice gets a new large gesture every 2.5..4.5 seconds.
    # Cooldown suppresses repeating an emblem, never all body movement.
    for clause in clauses:
        start = max(2, math.ceil(clause.start_sec / TICK_SEC))
        end = min(body_end_tick - 2, math.floor(clause.end_sec / TICK_SEC))
        while True:
            lo = max(start + 2, last_tick + min_gap)
            if lo > end:
                break
            deadline = min(end, last_tick + 90)
            if lo > deadline:  # A real silent interval, then a new voice segment.
                deadline = min(end, lo + 20)
            nominal = max(lo, min(deadline, last_tick + 70))
            options = []
            for tick, phrase, motif, kind, index in candidates:
                if index in used or not lo <= tick <= deadline:
                    continue
                if locked and (motif is None or motif['id'] == locked['id']):
                    continue
                family = motif['mode'] if motif else kind
                if not available(family, tick):
                    stats['suppressed_repeat'] += 1
                    continue
                needed = 16 if motif and motif['mode'] in ('wave_right_arm', 'waist_shake_negate') else 8
                if motif and tick + needed > end:
                    continue
                priority = motif.get('priority', 0) if motif else (phrase.cues[0].priority if phrase.cues else 0)
                options.append((priority, -abs(tick - nominal), tick, phrase, motif, kind, index))
            if options:
                _, _, tick, phrase, motif, kind, index = max(options, key=lambda x: x[:2])
                used.add(index)
                st = resolve_style(phrase.style_override, 'conversational', intensity) if phrase.style_override else base_style
                if motif:
                    current = _emit_signature_motif(motif, rig, tick, end, (), st, hand, yaw_sign, add_target)
                    family = motif['mode']
                    if locked and motif['id'] != locked['id']:
                        locked = None
                    if motif.get('scope') == 'line':
                        locked = motif
                else:
                    hand = 'L' if last_hand == 'R' else 'R'
                    pose, _ = _pose_for_cue(kind, hand, yaw_sign, st)
                    pose = _bold_speaking_pose(pose, hand)
                    before, after = map_pose(rig, current), map_pose(rig, pose)
                    contrast = max(abs(after[a.index] - before[a.index]) / max(1, rig.limits[a.index][1] - rig.limits[a.index][0])
                                   for name, a in rig.axes if name not in ('mouth', 'eye'))
                    family = kind
                    if contrast < .4:
                        family, pose = variation(tick)
                    current = pose
                    add_target(tick, current, 8)
                record(tick, family, motif)
            else:
                peaks = [pk for pk in clause.peaks if lo <= round(pk.time_sec / TICK_SEC) <= deadline]
                tick = round(min(peaks, key=lambda pk: abs(pk.time_sec / TICK_SEC - nominal)).time_sec / TICK_SEC) if peaks else nominal
                family, current = variation(tick)
                add_target(tick, current, 9)
                record(tick, family)
            last_tick = tick
            last_hand = 'L' if current.get('L', 0) > current.get('R', 0) else 'R'
            yaw_sign = -yaw_sign

    # Retract at real pauses, with no artificial rests at decoder boundaries.
    for index, clause in enumerate(clauses):
        next_start = clauses[index + 1].start_sec if index + 1 < len(clauses) else body_end_tick * TICK_SEC
        if next_start - clause.end_sec >= 1.0 and not locked:
            tick = round(clause.end_sec / TICK_SEC) + 9
            if tick < body_end_tick and all(abs(t.tick - tick) >= 9 for t in targets):
                add_target(tick, {}, 9)
    targets.sort(key=lambda t: t.tick)
    filtered = []
    for target in targets:
        if not filtered or target.tick >= filtered[-1].tick + 3:
            filtered.append(target)
    targets = filtered
    if rig.lip_sync and tick_energy:
        body = targets
        targets = []
        current = {}
        index = 0
        body_ticks = {g.tick for g in body}
        jaw_ticks = {t for t in range(6, body_end_tick, 6)
                     if not any(0 < bt - t < 6 for bt in body_ticks)}
        for tick in sorted(jaw_ticks | body_ticks):
            while index < len(body) and body[index].tick <= tick:
                current = dict(body[index].state)
                index += 1
            voiced = any(c.start_sec <= tick * TICK_SEC <= c.end_sec for c in clauses)
            pose = dict(current)
            pose['mouth'] = min(.92, tick_energy[tick] * 1.1) if voiced and tick < len(tick_energy) else 0.0
            targets.append(GestureTarget(tick, pose, 6))
    return targets, motifs


def generate_co_speech_motion(
    audio_path: str | Path | None,
    duration_ms: int,
    *,
    role: str = "woody",
    intensity: str = "natural",
    start_ms: int = 0,
    emotion: str = "neutral",
    text: str = "",
    tts_markup: str = "",
    audio_code: int = NO_AUDIO_CODE,
    seed_material: str = "",
    frame_limit: int = MAX_PEER_FRAMES,
    motion_state: SpeechMotionState | None = None,
    timeline_start_ms: int | None = None,
    speech_window_ms: tuple[int | None, int | None] | None = None,
) -> tuple[bytes, dict]:
    if type(duration_ms) is not int or duration_ms < 500:
        raise ValueError("Invalid speech action budget (< 500ms)")

    norm_role = (role or "woody").strip().lower()
    rig = get_doll_rig(norm_role)
    duration_tick = duration_ms // TICK_MS
    duration_sec = duration_tick * TICK_SEC

    path_obj = Path(audio_path) if audio_path is not None else None
    if not 1 <= frame_limit <= 512 * 1024 // FRAME_SIZE:
        raise ValueError("Invalid speech frame limit")
    if duration_ms > 1800000:
        raise ValueError("Speech audio exceeds 30 minutes")
    if path_obj is not None and path_obj.is_file():
        clauses, tick_energy = _analyze_speech_audio(path_obj, duration_tick * TICK_MS, start_ms, rig.lip_sync)
        audio_status = "analyzed" if clauses else "no_voice_activity"
    else:
        clauses, tick_energy = (), []
        audio_status = "missing_audio"

    # Exclude intro/outro scene SFX intervals so dolls stay calm (no speaking gestures) during curtain SFX
    win_start_ms, win_end_ms = speech_window_ms if speech_window_ms is not None else (None, None)
    if win_start_ms is not None or win_end_ms is not None:
        w_start_s = max(0.0, (win_start_ms - start_ms) / 1000.0) if win_start_ms is not None else 0.0
        w_end_s = min(duration_sec, (win_end_ms - start_ms) / 1000.0) if win_end_ms is not None else duration_sec
        filtered_clauses = []
        for c in clauses:
            cs = max(c.start_sec, w_start_s)
            ce = min(c.end_sec, w_end_s)
            if ce - cs < 0.08:
                continue
            peaks = tuple(pk for pk in c.peaks if cs <= pk.time_sec <= ce)
            filtered_clauses.append(_Clause(cs, ce, c.mean_energy, c.peak_energy, c.end_ratio, peaks))
        clauses = tuple(filtered_clauses)
        if tick_energy:
            w_start_tk = max(0, round(w_start_s / TICK_SEC))
            w_end_tk = min(len(tick_energy), round(w_end_s / TICK_SEC))
            tick_energy = [v if w_start_tk <= idx < w_end_tk else 0.0 for idx, v in enumerate(tick_energy)]
        if not clauses:
            audio_status = "no_voice_activity"

    style = resolve_style(emotion, "conversational", intensity)
    phrases = parse_text_phrases(text, tts_markup)

    seed_src = f"{seed_material}|{emotion}|{duration_tick}|{norm_role}|co_speech_v5"
    rng = random.Random(int.from_bytes(hashlib.sha256(seed_src.encode("utf-8")).digest()[:8], "big"))

    if motion_state is None:
        motion_state = SpeechMotionState()
    ending_ticks = 11 if duration_tick >= 22 else max(5, duration_tick // 2)
    body_end_tick = max(2, duration_tick - ending_ticks)
    if win_end_ms is not None:
        speech_end_tick = min(duration_tick, max(2, round(max(0.0, (win_end_ms - start_ms) / 1000.0) / TICK_SEC)))
        body_end_tick = min(body_end_tick, max(2, speech_end_tick - 6))

    plan_diag: dict = {}
    targets, used_motifs = plan_co_speech_targets(
        rig, clauses if duration_tick >= 30 else (), phrases, style, intensity, body_end_tick, rng, tick_energy,
        motion_state=motion_state, timeline_start_ms=start_ms if timeline_start_ms is None else timeline_start_ms,
        diagnostics=plan_diag,
    )

    if clauses and duration_tick < 30:
        # Short lines need a visible dwell. Reserve both directions before moving.
        onset = max(0, round(clauses[0].start_sec / TICK_SEC))
        span = duration_tick-onset
        targets, used_motifs = [], []
        plan_diag.update(gesture_events=[],opening_arrival_ms=None,opening_hold_start_ms=None)
        if span >= 8:
            hand = 'L' if motion_state.short_count%2 else 'R'
            short = {hand:min(.78,.025*span),'head':.33,'yaw':motion_state.partner_side*.2,'tail':.25}
            if rig.lip_sync and tick_energy:
                short['mouth'] = min(.45,max(tick_energy))
            travel = max(min(7,span//3),min_transition_ticks(rig,rig.stand,map_pose(rig,short)))
            if 2*travel+1 <= span:
                motion_state.short_count += 1
                tick = onset+travel
                targets = [GestureTarget(tick,short,travel)]
                body_end_tick = duration_tick-travel
                motion_state.recent_entries[:] = motion_state.recent_entries[-2:] + [map_pose(rig, short)]
                absolute = (start_ms if timeline_start_ms is None else timeline_start_ms)+tick*TICK_MS
                plan_diag.update(gesture_events=[dict(time_ms=absolute,family='short_response',motif=None,opening=True)],
                                 opening_arrival_ms=tick*TICK_MS,opening_hold_start_ms=tick*TICK_MS,
                                 principal_arm_amplitude=short[hand])

    # Compile targets into 59-byte hardware frames with exact 50ms grid & velocity guardrails
    raw_steps: list[tuple[tuple[int, ...], int, int]] = []
    cur_tick = 0
    cur_pose = rig.stand

    for tgt in targets:
        if tgt.tick <= cur_tick or tgt.tick > body_end_tick:
            continue
        servo_pose = map_pose(rig, tgt.state)
        if servo_pose == cur_pose:
            continue
        gap = tgt.tick - cur_tick
        if gap < 3:
            continue
        min_safe = min_transition_ticks(rig, cur_pose, servo_pose)
        if min_safe > gap:
            # Never drop a big accent gesture: move as far as hardware-safe velocity allows in `gap` ticks
            clamped = list(cur_pose)
            for j in range(4):
                max_delta = int(math.floor(rig.max_vels[j] * VEL_SAFETY * gap * TICK_SEC))
                diff = servo_pose[j] - cur_pose[j]
                step = max(-max_delta, min(max_delta, diff))
                lo, hi = rig.limits[j]
                clamped[j] = max(lo, min(hi, cur_pose[j] + step))
            servo_pose = tuple(clamped)
            if servo_pose == cur_pose:
                continue
            min_safe = min_transition_ticks(rig, cur_pose, servo_pose)
            if min_safe > gap:
                continue
        desired = max(3, min_safe, tgt.move_ticks)
        if gap <= desired + 1:
            move_ticks, hold_ticks = gap, 0
        else:
            move_ticks = desired
            hold_ticks = gap - move_ticks
            if hold_ticks % 2 == 1:
                if move_ticks + 1 <= gap:
                    move_ticks += 1
                    hold_ticks -= 1
                elif move_ticks - 1 >= max(3, min_safe):
                    move_ticks -= 1
                    hold_ticks += 1
        if hold_ticks > 0:
            add_dl = hold_ticks // 2
            if raw_steps and raw_steps[-1][2] + add_dl <= 255:
                pp, ps, pd = raw_steps[-1]
                raw_steps[-1] = (pp, ps, pd + add_dl)
            else:
                while add_dl > 0:
                    c = min(198, add_dl * 2)
                    raw_steps.append((cur_pose, c, 0))
                    add_dl -= c // 2
        raw_steps.append((servo_pose, min(199, move_ticks), 0))
        cur_tick = tgt.tick
        cur_pose = servo_pose

    # Absorb remaining body ticks before natural closing retraction
    rem_body = body_end_tick - cur_tick
    if rem_body > 0:
        if raw_steps:
            lp, ls, ld = raw_steps[-1]
            even = (rem_body // 2) * 2
            if rem_body % 2:
                if ls + 1 <= 199:
                    ls += 1
                    raw_steps[-1] = (lp, ls, ld)
                else:
                    raw_steps.append((lp, 1, 0))
                    lp, ls, ld = raw_steps[-1]
            if even > 0 and ld + even // 2 <= 255:
                raw_steps[-1] = (lp, ls, ld + even // 2)
            elif even > 0:
                rem = even
                while rem > 0:
                    c = min(199, rem)
                    raw_steps.append((lp, c, 0))
                    rem -= c
        else:
            rem = rem_body
            while rem > 0:
                c = min(199, rem)
                raw_steps.append((rig.stand, c, 0))
                rem -= c
        cur_tick = body_end_tick

    # Natural two-stage closing retraction (soft ease-down -> stand_joints; resting joints stay at rest)
    rem_end = duration_tick - cur_tick
    soft_close = tuple(
        round(rig.stand[j] + (cur_pose[j] - rig.stand[j]) * 0.25) if j < 4 else rig.stand[j]
        for j in range(JOINT_COUNT)
    )
    s1 = min_transition_ticks(rig, cur_pose, soft_close)
    s2 = max(4, min_transition_ticks(rig, soft_close, rig.stand))
    if rem_end >= max(10, s1 + s2) and soft_close != cur_pose and soft_close != rig.stand:
        first_ticks = rem_end - s2
        while first_ticks > 199:
            raw_steps.append((cur_pose, 199, 0))
            first_ticks -= 199
        raw_steps.append((soft_close, first_ticks, 0))
        raw_steps.append((rig.stand, s2, 0))
    else:
        min_ret = min_transition_ticks(rig, cur_pose, rig.stand)
        if rem_end < min_ret and raw_steps:
            deficit = min_ret - rem_end
            lp, ls, ld = raw_steps[-1]
            rec_dl = min(ld, (deficit + 1) // 2)
            ld -= rec_dl
            rem_end += rec_dl * 2
            if rem_end < min_ret and ls > 4:
                rec_sp = min(ls - 4, min_ret - rem_end)
                ls -= rec_sp
                rem_end += rec_sp
            raw_steps[-1] = (lp, ls, ld)
        while rem_end > 199:
            raw_steps.append((rig.stand, 199, 0))
            rem_end -= 199
        raw_steps.append((rig.stand, max(1, rem_end), 0))

    # Strict hardware & timing invariant verification
    total_ticks = sum(sp + dl * 2 for _, sp, dl in raw_steps)
    if total_ticks != duration_tick:
        raise ValueError(f"Speech gesture duration mismatch: {total_ticks} != {duration_tick}")
    if raw_steps[-1][0] != rig.stand:
        raise ValueError("Speech gesture did not return to resting pose")

    max_vel = 0.0
    prev = rig.stand
    for idx, (pose, sp, dl) in enumerate(raw_steps):
        if not 1 <= sp < 200 or not 0 <= dl <= 255:
            raise ValueError(f"Frame {idx} invalid timing sp={sp} dl={dl}")
        for j in range(JOINT_COUNT):
            lo, hi = rig.limits[j]
            if not lo <= pose[j] <= hi:
                raise ValueError(f"Frame {idx} joint {j}={pose[j]} out of [{lo}, {hi}]")
            vel = abs(pose[j] - prev[j]) / (sp * TICK_SEC)
            max_vel = max(max_vel, vel)
            lim = rig.max_vels[j] if j < len(rig.max_vels) else 275.0
            if vel > lim + 1e-6:
                raise ValueError(f"Frame {idx} joint {j} velocity {vel:.1f} > {lim:.1f}")
        prev = pose

    if len(raw_steps) > frame_limit:
        raise ValueError("Speech motion exceeds frame budget; use full-track export")
    plan_diag['max_speaking_still_ms'] = _still_diagnostics(raw_steps, rig, clauses)
    if plan_diag['max_speaking_still_ms'] > 5000:
        raise ValueError('Speech body hold exceeds 5 seconds')
    binary = b"".join(
        _serialize_frame(p, sp, dl, audio_code if i == 0 else NO_AUDIO_CODE)
        for i, (p, sp, dl) in enumerate(raw_steps)
    )
    engine_name = f"{norm_role}_speech_v1"
    diagnostics = {
        "frame_count": len(raw_steps),
        "duration_ticks": total_ticks,
        "duration_ms": total_ticks * TICK_MS,
        "delay_frame_count": sum(1 for _, _, dl in raw_steps if dl > 0),
        "unique_pose_count": len({p for p, _, _ in raw_steps}),
        "max_joint_velocity": round(max_vel, 2),
        "engine": engine_name,
        "algorithm": "co_speech_gesture_v5",
        "audio_analysis_status": audio_status,
        "analysis_scope": "whole_track",
        **plan_diag,
        "doll_id": f"MINI-{norm_role.upper()}",
        "continuous": True,
        "source_action": f"{engine_name}:{style.compat_profile}",
        "profile": style.compat_profile,
        "delivery_style": style.name,
        "audio_duration_ms": duration_ms,
        "clauses_count": len(clauses),
        "phrases_count": len(phrases),
        "peaks_count": sum(len(c.peaks) for c in clauses),
        "signature_motifs": used_motifs,
    }
    from .motion_v5 import finalize
    return finalize(binary, diagnostics, norm_role, budget=frame_limit, speech=True)
