"""MINION_HENRY (HL-O-XHR3, 小黄人M3摄影师 Henry) isolated motion algorithm module."""
from __future__ import annotations

from pathlib import Path

from ._common import dispatch_music_algorithm

ROLE = "minion_henry"
DOLL_ID = "HL-O-XHR3"
JOINT_LABELS = ("左臂(黑板)", "右臂(摄影机)", "眼睛", "腰部")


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
