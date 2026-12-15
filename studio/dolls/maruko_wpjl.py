"""MARUKO_WPJL (XWZ-O-WPJL) isolated motion algorithm module."""
from __future__ import annotations

from pathlib import Path

from ._common import dispatch_music_algorithm

ROLE = "maruko_wpjl"
DOLL_ID = "XWZ-O-WPJL"
JOINT_LABELS = ("自由度1", "自由度2", "自由度3", "自由度4")


def generate_music(
    audio_path: str | Path | None,
    duration_ms: int,
    style: dict,
    *,
    start_ms: int = 0,
    audio_code: int = 0,
    source_audio_id: str | None = None,
) -> tuple[bytes, dict]:
    return dispatch_music_algorithm(
        ROLE,
        audio_path,
        duration_ms,
        style,
        start_ms=start_ms,
        audio_code=audio_code,
        source_audio_id=source_audio_id,
    )
