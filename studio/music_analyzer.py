"""Unified music profile analyzer: genre/type classification, bar/phrase segmentation, and style routing."""
from __future__ import annotations

from .motion_library import algorithms


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = min(len(sorted_vals) - 1, max(0, int(round((pct / 100.0) * (len(sorted_vals) - 1)))))
    return sorted_vals[idx]


def segment_phrases(analysis: dict, duration_ms: int, beats_per_phrase: int = 8) -> list[dict]:
    """Group beat phrases with acoustic-change overrides and heuristic energy labels."""
    dur_s = duration_ms / 1000.0
    beats = list(analysis.get("beats") or [])
    energy = analysis.get("energy") or []
    hop_s = (analysis.get("analysis_hop_ms") or 20) / 1000.0
    if len(beats) < 4:
        step = max(1.8, min(3.2, dur_s / max(1, round(dur_s / 2.2))))
        beats = []
        t = 0.0
        while t < dur_s:
            beats.append(t)
            t += step
    # Keep musical phrasing for variety, but split at evidenced acoustic
    # changes so averaging eight beats cannot hide a local entrance.
    from .music_sections import segment_tempo_zones
    boundaries = {0.: 'phrase_grid'}
    for idx in range(beats_per_phrase, len(beats), beats_per_phrase):
        if 0. < beats[idx] < dur_s:
            boundaries[beats[idx]] = 'phrase_grid'
    for zone in segment_tempo_zones(analysis, duration_ms):
        if zone.get('boundary_origin') == 'spectral_change' and 0. < zone['start_s'] < dur_s:
            boundaries[zone['start_s']] = 'spectral_change'
    points = sorted(boundaries) + [dur_s]
    phrases: list[dict] = []
    for start_s, end_s in zip(points, points[1:]):
        e0 = max(0, min(len(energy), round(start_s / hop_s)))
        e1 = max(e0, min(len(energy), round(end_s / hop_s)))
        e_mean = sum(energy[e0:e1]) / max(1, e1 - e0) if energy else .5
        phrases.append({'index': len(phrases), 'start_s': round(start_s, 3),
                        'end_s': round(end_s, 3), 'beats': [b for b in beats if start_s <= b < end_s],
                        'energy_mean': round(e_mean, 3), 'section': 'verse',
                        'boundary_origin': boundaries[start_s]})

    if not phrases:
        return phrases
    energies = sorted(p["energy_mean"] for p in phrases)
    chorus_thr = max(0.55, _percentile(energies, 65))
    intro_thr = min(0.38, _percentile(energies, 25))
    for i, p in enumerate(phrases):
        if i == 0 and p["energy_mean"] <= intro_thr:
            p["section"] = "intro"
        elif i == len(phrases) - 1 and p["end_s"] >= dur_s - 6.0 and p["energy_mean"] <= chorus_thr * 0.85:
            p["section"] = "outro"
        elif p["energy_mean"] >= chorus_thr:
            p["section"] = "chorus"
        else:
            p["section"] = "verse"
    return phrases


def classify_music_type(analysis: dict) -> str:
    """Classify audio into audiobook, lyrical, hiphop, rock, jazz_chill, dramatic, energetic_dance, or pop_groove."""
    if analysis.get("silence"):
        return "lyrical"
    confidence = float(analysis.get("confidence", 0.0))
    prominence = float(analysis.get("tempo_prominence", 1.0))
    percussiveness = float(analysis.get("percussiveness", 0.5))
    bpm = float(analysis.get("bpm", 0.0))
    active = analysis.get("active") or []
    energy = analysis.get("energy") or []
    active_ratio = sum(1 for v in active if v >= 0.5) / max(1, len(active))
    e_sorted = sorted(energy)
    energy_p20 = _percentile(e_sorted, 20) if e_sorted else 0.5
    energy_p50 = _percentile(e_sorted, 50) if e_sorted else 0.5
    energy_p90 = _percentile(e_sorted, 90) if e_sorted else 0.5
    energy_contrast = (energy_p90 - energy_p20) if e_sorted else 0.0
    feats = analysis.get("timbre_features") or []
    rms = analysis.get("rms_envelope") or []

    low = mid = high = 0.0
    has_timbre = bool(feats and len(feats[0]) >= 8)
    if has_timbre:
        bm = [sum(row[j] for row in feats) / max(1, len(feats)) for j in range(8)]
        low = (bm[0] + bm[1]) / 2.0
        mid = (bm[2] + bm[3] + bm[4]) / 3.0
        high = (bm[5] + bm[6] + bm[7]) / 3.0

    # Spoken audiobook / podcast: no steady musical beat + speech-band mid dominance + natural pauses
    if (
        has_timbre
        and confidence < 0.25
        and prominence < 0.22
        and 0.20 <= active_ratio <= 0.85
        and mid > low * 1.45
        and mid > high * 1.35
    ):
        return "audiobook"

    # Acapella, classical, piano, ballad: weak drum pulse or low percussiveness
    if bpm <= 0 or confidence < 0.30 or prominence < 0.25 or percussiveness < 0.28:
        return "lyrical"

    # Hip-Hop / Boom-Bap: 80~104 BPM, rock-solid drum lock, heavy sub-bass dominance & crisp transient dynamics
    if has_timbre and 80.0 <= bpm <= 104.0 and prominence >= 0.65 and percussiveness >= 0.85:
        low_hi = low / max(1e-4, high)
        low_mid = low / max(1e-4, mid)
        rms_p = sorted(v for v in rms if v > 0.005)
        rms_dyn = ((_percentile(rms_p, 90) - _percentile(rms_p, 20)) / max(1e-6, _percentile(rms_p, 50))) if rms_p else 0.0
        if low_hi >= 2.5 and low_mid >= 1.5 and rms_dyn >= 1.45:
            return "hiphop"

    # Rock / Band Anthem: driving tempo (>=106 BPM), punchy drums, strong mid-high guitar/cymbal presence
    if (
        has_timbre
        and bpm >= 106.0
        and confidence >= 0.45
        and prominence >= 0.35
        and percussiveness >= 0.65
        and active_ratio >= 0.65
        and (mid + high) / max(1e-4, low) >= 1.35
    ):
        return "rock"

    # High contrast with substantial quiet/build-up passages -> dramatic arrangement
    if confidence >= 0.40 and 0.30 <= active_ratio < 0.70 and energy_contrast >= 0.45:
        return "dramatic"
    # Warm/calm mid-slow songs with steady light drums or acoustic strumming (e.g. ballad/folk/ambient):
    # avoid routing <110 BPM low-brightness or quiet-passage tracks into high-energy EDM/pop dance!
    low_hi_ratio = (low / max(1e-4, high)) if has_timbre else 0.0
    if bpm < 110.0 and ((e_sorted and energy_p20 < 0.20) or (has_timbre and low_hi_ratio >= 2.0)):
        return "lyrical"
    # Bright, playful mid-upbeat tracks (nursery/cartoon/cheerful pop) without heavy rock/sub-bass grit
    if (
        has_timbre
        and 105.0 <= bpm <= 138.0
        and confidence >= 0.35
        and prominence >= 0.25
        and percussiveness < 0.72
        and (high / max(1e-4, low) >= 0.55 or mid / max(1e-4, low) >= 1.05)
    ):
        return "kids_playful"
    # Strong steady beat & high continuous energy -> energetic dance / EDM / upbeat pop
    if (
        confidence >= 0.45
        and prominence >= 0.30
        and active_ratio >= 0.70
        and (bpm >= 112.0 or (e_sorted and energy_p50 >= 0.45))
    ):
        return "energetic_dance"
    # Relaxed Jazz / Lo-Fi / R&B chill groove
    if (
        70.0 <= bpm <= 112.0
        and 0.28 <= percussiveness < 0.48
        and 0.30 <= confidence < 0.52
        and 0.25 <= prominence < 0.45
        and energy_contrast < 0.40
    ):
        return "jazz_chill"
    # General pop / kids / light groove
    return "pop_groove"


def analyze_music_profile(audio_path, duration_ms: int, start_ms: int = 0, _analysis: dict | None = None) -> dict:
    if _analysis is None:
        from .beat_dance import analyze_beats
        analysis = analyze_beats(audio_path, duration_ms, start_ms=start_ms, include_features=True)
    else:
        analysis = _analysis
    music_type = classify_music_type(analysis)
    phrases = segment_phrases(analysis, duration_ms)
    active = analysis.get("active") or []
    active_ratio = sum(1 for v in active if v >= 0.5) / max(1, len(active))
    return {
        "music_type": music_type,
        "bpm": analysis.get("bpm", 0.0),
        "confidence": analysis.get("confidence", 0.0),
        "tempo_prominence": analysis.get("tempo_prominence", 0.0),
        "percussiveness": analysis.get("percussiveness", 0.0),
        "active_ratio": round(active_ratio, 3),
        "phrases": phrases,
        "analysis": analysis,
    }


def recommend_algorithm(profile: dict, role: str, mode: str = "solo") -> str:
    if mode != "solo":
        dual_mapping = {
            "lyrical": "dual_lyrical_sway",
            "audiobook": "dual_lyrical_sway",
            "jazz_chill": "dual_lyrical_sway",
            "hiphop": "dual_hiphop_battle",
            "rock": "dual_rock_anthem",
            "kids_playful": "dual_kids_playful",
            "energetic_dance": "dual_dance",
            "pop_groove": "dual_dance",
            "dramatic": "dual_rock_anthem",
        }
        return dual_mapping.get(profile.get("music_type", ""), "dual_dance")
    supported = {a["id"] for a in algorithms() if a.get("type") == "music" and role in a.get("roles", [])}
    if not supported:
        return "legacy"
    mapping = {
        "audiobook": "audiobook_listener",
        "lyrical": "lyrical_sway",
        "hiphop": "hiphop_groove",
        "rock": "rock_anthem",
        "jazz_chill": "jazz_chill",
        "kids_playful": "kids_playful",
        "dramatic": "buzz_arrangement_d3",
        "energetic_dance": "dynamic_tempo_rhythm",
        "pop_groove": "human_choreo_rhythm",
    }
    target = mapping.get(profile.get("music_type", ""), "human_choreo_rhythm")
    if target in supported:
        return target
    return "legacy"
