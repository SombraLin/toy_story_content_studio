"""Per-doll isolated motion & algorithm registry (all 16 supported dolls).

Each doll lives in `studio/dolls/<role>.py` so tuning or replacing one doll's
motion algorithm, poses, joint limits, or hardware channels (such as EVE's s4
chest light) never affects any other doll.
"""
from __future__ import annotations

from importlib import import_module
from pathlib import Path
from typing import Any

ROLE_TO_DOLL_ID: dict[str, str] = {
    "woody": "MINI-WOODY",
    "buzz": "MINI-BUZZ",
    "jessie": "MINI-JESSIE",
    "rex": "MINI-REX",
    "alien": "MINI-ALIEN",
    "lotso": "MINI-LOTSO",
    "eve": "MINI-EVE",
    "walle": "MINI-WALLE",
    "shin_a1": "MINI-ROBOT-A1",
    "shin_a2": "MINI-ROBOT-A2",
    "shin_a3": "MINI-ROBOT-A3",
    "shin_a4": "MINI-ROBOT-A4",
    "maruko_wlgz": "XWZ-O-WLGZ",
    "maruko_wpjl": "XWZ-O-WPJL",
    "maruko_wqgj": "XWZ-O-WQGJ",
    "maruko_wqbh": "XWZ-O-WQBH",
    "minion_james": "ZMS-O-XHR3",
    "minion_henry": "HL-O-XHR3",
}

DOLL_ID_ALIASES: dict[str, str] = {
    "HD-O-WJZDY5": "MINI-WOODY",
    "BSGN-O-WJZDY5": "MINI-BUZZ",
}

DOLL_ID_TO_ROLE: dict[str, str] = {
    **{v: k for k, v in ROLE_TO_DOLL_ID.items()},
    "HD-O-WJZDY5": "woody",
    "BSGN-O-WJZDY5": "buzz",
}

SUPPORTED_ROLES: tuple[str, ...] = tuple(ROLE_TO_DOLL_ID.keys())


def canonical_doll_id(doll_id: str) -> str:
    raw = (doll_id or "").strip().upper()
    return DOLL_ID_ALIASES.get(raw, raw)


def role_for_doll_id(doll_id: str) -> str:
    raw = (doll_id or "").strip().upper()
    if raw in DOLL_ID_TO_ROLE:
        return DOLL_ID_TO_ROLE[raw]
    low = raw.lower()
    if low in ROLE_TO_DOLL_ID:
        return low
    if raw.startswith("MINI-"):
        return raw[5:].lower()
    return low


def doll_id_for_role(role: str) -> str:
    norm = role_for_doll_id(role)
    if norm in ROLE_TO_DOLL_ID:
        return ROLE_TO_DOLL_ID[norm]
    return f"MINI-{norm.upper()}"


def normalize_role(role: str) -> str:
    return role_for_doll_id(role)


def get_doll_module(role: str) -> Any | None:
    norm = normalize_role(role)
    if norm not in ROLE_TO_DOLL_ID:
        return None
    return import_module(f".{norm}", package=__name__)


def generate_doll_music(
    role: str,
    audio_path: str | Path | None,
    duration_ms: int,
    style: dict,
    *,
    start_ms: int = 0,
    audio_code: int = 0,
    source_audio_id: str | None = None,
) -> tuple[bytes, dict] | None:
    mod = get_doll_module(role)
    if mod is None or not hasattr(mod, "generate_music"):
        return None
    return mod.generate_music(
        audio_path,
        duration_ms,
        style,
        start_ms=start_ms,
        audio_code=audio_code,
        source_audio_id=source_audio_id,
    )
