"""Shared base dispatcher for per-doll isolated motion modules."""
from __future__ import annotations

from pathlib import Path


def dispatch_music_algorithm(
    role: str,
    audio_path: str | Path | None,
    duration_ms: int,
    style: dict,
    *,
    start_ms: int = 0,
    audio_code: int = 0,
    source_audio_id: str | None = None,
) -> tuple[bytes, dict]:
    """Run the requested choreography algorithm for `role`."""
    algo_id = style["algorithm"]
    if algo_id == "custom_choreo":
        from ..custom_choreo_motion import generate_custom_choreo_motion
        return generate_custom_choreo_motion(audio_path, duration_ms, style, start_ms=start_ms, audio_code=audio_code, role=role)
    if algo_id == "rock_anthem":
        from ..rock_anthem_motion import generate_rock_anthem_motion
        return generate_rock_anthem_motion(audio_path, duration_ms, style, start_ms=start_ms, audio_code=audio_code, role=role)
    if algo_id == "audiobook_listener":
        from ..audiobook_listener_motion import generate_audiobook_listener_motion
        return generate_audiobook_listener_motion(audio_path, duration_ms, style, start_ms=start_ms, audio_code=audio_code, role=role)
    if algo_id == "kids_playful":
        from ..kids_playful_motion import generate_kids_playful_motion
        return generate_kids_playful_motion(audio_path, duration_ms, style, start_ms=start_ms, audio_code=audio_code, role=role)
    if algo_id == "jazz_chill":
        from ..jazz_chill_motion import generate_jazz_chill_motion
        return generate_jazz_chill_motion(audio_path, duration_ms, style, start_ms=start_ms, audio_code=audio_code, role=role)
    if algo_id == "hiphop_groove":
        from ..hiphop_groove_motion import generate_hiphop_groove_motion
        return generate_hiphop_groove_motion(audio_path, duration_ms, style, start_ms=start_ms, audio_code=audio_code, role=role)
    if algo_id == "lyrical_sway":
        from ..lyrical_sway_motion import generate_lyrical_sway_motion
        return generate_lyrical_sway_motion(audio_path, duration_ms, style, start_ms=start_ms, audio_code=audio_code, role=role)
    if algo_id == "human_choreo_rhythm":
        from ..human_choreo_motion import generate_human_choreo_motion
        return generate_human_choreo_motion(audio_path, duration_ms, style, start_ms=start_ms, audio_code=audio_code, role=role)
    if algo_id == "dynamic_tempo_rhythm":
        from ..dynamic_tempo_motion import generate_dynamic_tempo_motion
        return generate_dynamic_tempo_motion(audio_path, duration_ms, style, start_ms=start_ms, audio_code=audio_code, role=role)
    if algo_id in ("buzz_arrangement_d", "buzz_arrangement_d2", "buzz_arrangement_d3"):
        from ..arranged_motion import generate_arranged_motion
        return generate_arranged_motion(audio_path, duration_ms, style, start_ms=start_ms, audio_code=audio_code, source_audio_id=source_audio_id, role=role)
    if algo_id.startswith("buzz_beat_"):
        from ..beat_dance import generate_beat_dance
        return generate_beat_dance(audio_path, duration_ms, style, start_ms=start_ms, audio_code=audio_code)
    from ..groove_motion import generate_groove_motion
    return generate_groove_motion(audio_path, duration_ms, style, start_ms=start_ms, audio_code=audio_code)
