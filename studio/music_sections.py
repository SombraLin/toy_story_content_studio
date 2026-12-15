"""Shared acoustic change boundaries; density labels are not semantic verse/chorus recognition."""
from __future__ import annotations
import math

def _median(vals: list[float]) -> float:
    s = sorted(vals)
    return s[len(s) // 2] if s else 0.0


def _refine_boundaries(zones: list[dict], analysis: dict) -> list[dict]:
    """Refine coarse density changes using centred 200ms spectral windows.

    Four tracked beats do not establish downbeat phase. Only snap a detected
    change to an actual nearby beat (<=150ms), never to an arbitrary bar index.
    """
    rms = analysis.get("rms_envelope") or []
    feats = analysis.get("timbre_features") or []
    if not rms or not feats:
        return zones
    hop_s = (analysis.get("analysis_hop_ms") or 20) / 1000.0
    n = min(len(rms), len(feats))
    width = max(1, round(0.2 / hop_s))
    sustain = max(width, round(0.4 / hop_s))
    dim = len(feats[0])
    prefix = [[0.0] for _ in range(dim)]
    rms_prefix = [0.0]
    for row, value in zip(feats, rms):
        rms_prefix.append(rms_prefix[-1] + value)
        for d in range(dim):
            prefix[d].append(prefix[d][-1] + row[d])
    def mean(values, lo, hi):
        return (values[hi] - values[lo]) / max(1, hi - lo)
    beats = analysis.get("beats") or []
    for index in range(1, len(zones)):
        left, right = zones[index - 1], zones[index]
        coarse = right["start_s"]
        lo_s = max(left["start_s"] + 0.4, coarse - 1.0)
        hi_s = min(right["end_s"] - 0.4, coarse + 1.0)
        best = None
        for at in range(max(sustain, math.ceil(lo_s / hop_s)), min(n - sustain, math.floor(hi_s / hop_s)) + 1):
            before = mean(rms_prefix, at - sustain, at)
            after = mean(rms_prefix, at, at + sustain)
            rising = right["rate"] > left["rate"]
            ratio = (after + 1e-6) / (before + 1e-6) if rising else (before + 1e-6) / (after + 1e-6)
            novelty = math.sqrt(sum((mean(v, at, at + width) - mean(v, at - width, at)) ** 2 for v in prefix))
            # Require a sustained change in the expected direction. A single
            # drum transient must not drag a section boundary onto itself.
            near_before = mean(rms_prefix, at - width, at)
            near_after = mean(rms_prefix, at, at + width)
            far_before = mean(rms_prefix, at - sustain, at - width)
            far_after = mean(rms_prefix, at + width, at + sustain)
            near_ratio = (near_after + 1e-6) / (near_before + 1e-6) if rising else (near_before + 1e-6) / (near_after + 1e-6)
            far_ratio = (far_after + 1e-6) / (far_before + 1e-6) if rising else (far_before + 1e-6) / (far_after + 1e-6)
            if ratio < 1.15 or min(near_ratio, far_ratio) < 1.10 or novelty < 0.35:
                continue
            score = novelty * min(3.0, ratio)
            if best is None or score > best[0]:
                best = (score, at * hop_s)
        detected = best[1] if best else coarse
        boundary = detected
        if beats:
            nearest = min(beats, key=lambda t: abs(t - detected))
            if abs(nearest - detected) <= 0.15 and lo_s <= nearest <= hi_s:
                boundary = nearest
        if not left["start_s"] < boundary < right["end_s"]:
            continue
        left["end_s"] = right["start_s"] = boundary
        right.update(detected_start_s=round(detected, 3), coarse_start_s=round(coarse, 3),
                     boundary_origin="spectral_change" if best else "density_window")
    return zones


def segment_tempo_zones(analysis: dict, duration_ms: int) -> list[dict]:
    """Detect variable-tempo zones (0.5x / 1.0x / 2.0x) from RMS, timbre novelty, and vocal band lift."""
    rms = analysis.get("rms_envelope") or []
    feats = analysis.get("timbre_features") or []
    hop_ms = int(analysis.get("analysis_hop_ms") or 20)
    dur_s = duration_ms / 1000.0
    if not rms or not feats or len(rms) != len(feats):
        return [{"start_s": 0.0, "end_s": dur_s, "rate": 1.0, "reason": "fallback"}]

    pos_rms = [v for v in rms if v > 0.001]
    med_rms = max(1e-6, _median(pos_rms))
    dim = len(feats[0])
    vocal_idx = [i for i in (3, 4, 5) if i < dim]
    vocal_series = [sum(row[i] for i in vocal_idx) / max(1, len(vocal_idx)) for row in feats]
    med_vocal = max(1e-6, _median([v for v in vocal_series if v > 0.01]))

    # Use 1s windows with 0.5s overlap for faster reactivity
    win_s = 1.0
    hop_step = max(1, int(round(0.5 * 1000 / hop_ms)))  # 0.5s step (50% overlap)
    full_step = max(1, int(round(win_s * 1000 / hop_ms)))
    n = len(rms)
    windows = []
    for i_start in range(0, n, hop_step):
        i0 = i_start
        i1 = min(n, i0 + full_step)
        t0 = i0 * hop_ms / 1000.0
        t1 = min(dur_s, i1 * hop_ms / 1000.0)
        r_ratio = (sum(rms[i0:i1]) / max(1, i1 - i0)) / med_rms
        v_ratio = (sum(vocal_series[i0:i1]) / max(1, i1 - i0)) / med_vocal
        p0 = max(0, i0 - full_step)
        nov = 0.0
        if i0 > p0 and i1 > i0:
            m_prev = [sum(feats[k][d] for k in range(p0, i0)) / (i0 - p0) for d in range(dim)]
            m_cur = [sum(feats[k][d] for k in range(i0, i1)) / (i1 - i0) for d in range(dim)]
            nov = math.sqrt(sum((m_cur[d] - m_prev[d]) ** 2 for d in range(dim)))
        windows.append({"t0": t0, "t1": t1, "rms": r_ratio, "vocal": v_ratio, "nov": nov})

    # Classify each window with hysteresis & minimum dwell to prevent chatter
    raw_rates: list[tuple[float, float, float, str]] = []
    in_climax = False
    for idx, w in enumerate(windows):
        if w["t0"] >= max(0.0, dur_s - 3.0) or w["rms"] < 0.45:
            rate, reason = 0.5, "intro_or_outro"
            in_climax = False
        elif (w["rms"] >= 1.12 and (w["nov"] >= 0.85 or w["vocal"] >= 1.14)) or (in_climax and w["rms"] >= 1.04):
            rate, reason = 2.0, "vocal_climax_2x"
            in_climax = True
        elif w["rms"] < 0.94:
            rate, reason = 0.5, "verse_half_0.5x"
            in_climax = False
        else:
            rate, reason = 1.0, "groove_1x"
            in_climax = False
        raw_rates.append((w["t0"], w["t1"], rate, reason))

    # Each overlapping window labels its hop interval, not its full 1s
    # support. Using the previous window's end adds a spurious 0.5s delay.
    merged: list[dict] = []
    for index, (t0, _t1, rate, reason) in enumerate(raw_rates):
        end = raw_rates[index + 1][0] if index + 1 < len(raw_rates) else dur_s
        if merged and merged[-1]["rate"] == rate:
            merged[-1]["end_s"] = end
        else:
            merged.append({"start_s": t0, "end_s": end, "rate": rate, "reason": reason})

    # Remove brief classification chatter before locating precise boundaries.
    cleaned: list[dict] = []
    for z in merged:
        if cleaned and z["end_s"] - z["start_s"] < 1.5 and z["end_s"] < dur_s - 0.5:
            cleaned[-1]["end_s"] = z["end_s"]
        elif cleaned and cleaned[-1]["rate"] == z["rate"]:
            cleaned[-1]["end_s"] = z["end_s"]
        else:
            cleaned.append(dict(z))
    return _refine_boundaries(cleaned, analysis)



def phrase_at(phrases, audio_time_s):
    """Select in audio time with half-tick tolerance for quantized boundaries."""
    from bisect import bisect_right
    if not phrases:
        return {'index': 0, 'start_s': 0., 'section': 'verse', 'boundary_origin': 'fallback'}
    i = bisect_right([p['start_s'] for p in phrases], audio_time_s + .025) - 1
    return phrases[max(0, i)]


def include_section_entrances(ticks, phrases, offset_s, first_tick, total_ticks, tail_ticks=12, min_gap=4):
    """Acoustic changes override skipped beats in half-time and swing schedules."""
    result = set(ticks)
    for phrase in phrases:
        if phrase.get('boundary_origin') != 'spectral_change':
            continue
        tick = round((phrase['start_s'] + offset_s) / .05)
        if first_tick + min_gap <= tick <= total_ticks - tail_ticks:
            result = {t for t in result if abs(t - tick) >= min_gap}
            result.add(tick)
    return sorted(result)
