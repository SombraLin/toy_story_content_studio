"""First-principles multi-band audio structure & breath-cut analyzer for progressive choreography.

Key physical principles:
1. Decouple Amplitude from Speed:
   - Spatial Amplitude <- Sustained Low+Mid loudness (so majestic slow bass pads stay wide & grand).
   - Action Speed      <- Mid+High percussive onset density * Spectral Brightness (>2kHz ratio),
     making the analyzer immune to low-frequency mastering compression.
2. Strict Pyramid Single-Peak Progression (Scheme A):
   - Ranks macro musical sections across the whole track with a narrative timeline prior,
     reserving 100% explosive climax speed (Tier 5) strictly for the single true final climax,
     while keeping earlier waves at controlled sub-climax / progressive build levels (<=70%).
3. Micro Breath-Cut Freeze -> Explosive Attack (Expression A):
   - Detects dramatic short silence/filter cuts (0.35s~2.5s energy valleys inside active sections
     followed by a sharp transient slam) so the robot freezes + extinguishes chest light during
     the breath and explodes on the exact downbeat impact tick.
"""
from __future__ import annotations

import math
import struct
import subprocess
from pathlib import Path
from typing import Any

# 5 progressive tiers mapped to explicit UI display labels and default segment template IDs
TIER_SPEC: dict[int, dict[str, str]] = {
    1: {
        "code": "intro_outro",
        "label": "静谧呼吸",
        "template_id": "calm_wide",
        "template_name": "慢摆舒展（大幅慢速）",
    },
    2: {
        "code": "majestic_glide",
        "label": "大气慢滑",
        "template_id": "calm_wide",
        "template_name": "慢摆舒展（大幅慢速）",
    },
    3: {
        "code": "steady_pulse",
        "label": "稳健推进",
        "template_id": "slow_groove",
        "template_name": "缓步律动（中慢稳健）",
    },
    4: {
        "code": "sub_climax_build",
        "label": "次高潮/蓄力递进",
        "template_id": "progressive_build",
        "template_name": "递进蓄力（由慢渐快）",
    },
    5: {
        "code": "ultimate_climax",
        "label": "终极高潮",
        "template_id": "fast_impact",
        "template_name": "高潮爆发（高速冲击）",
    },
}


def _percentile(sorted_vals: list[float], q: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = min(len(sorted_vals) - 1, max(0, int(round((len(sorted_vals) - 1) * q))))
    return sorted_vals[idx]


def _moving_avg(vals: list[float], radius: int) -> list[float]:
    n = len(vals)
    if n == 0 or radius <= 0:
        return list(vals)
    prefix = [0.0] * (n + 1)
    for i, v in enumerate(vals):
        prefix[i + 1] = prefix[i] + v
    out: list[float] = []
    for i in range(n):
        lo = max(0, i - radius)
        hi = min(n, i + radius + 1)
        out.append((prefix[hi] - prefix[lo]) / max(1, hi - lo))
    return out


def extract_50ms_features(
    audio_path: str | Path | None,
    total_ticks: int,
) -> dict[str, list[float]]:
    """Extract 50ms multi-band (Low <180Hz, Mid 180-2kHz, High >2kHz), peak, brightness & onset flux."""
    n_t = max(1, int(total_ticks))
    if not audio_path or not Path(audio_path).is_file() or total_ticks <= 0:
        return {
            "rms": [0.1] * n_t,
            "peak": [0.2] * n_t,
            "low": [0.08] * n_t,
            "mid": [0.05] * n_t,
            "high": [0.02] * n_t,
            "mh": [0.054] * n_t,
            "bright": [0.15] * n_t,
            "flux": [0.0] * n_t,
            "mh_flux": [0.0] * n_t,
        }
    raw = subprocess.run(
        [
            "ffmpeg", "-v", "error", "-nostdin",
            "-i", str(audio_path),
            "-ac", "1", "-ar", "16000", "-f", "s16le", "-",
        ],
        capture_output=True,
        check=True,
        timeout=90,
    ).stdout
    n_samples = len(raw) // 2
    if n_samples <= 0:
        return extract_50ms_features(None, n_t)

    ints = struct.unpack(f"<{n_samples}h", raw[: n_samples * 2])
    hop = 800  # 50ms at 16 kHz

    rms: list[float] = []
    peak: list[float] = []
    low: list[float] = []
    mid: list[float] = []
    high: list[float] = []
    mh: list[float] = []
    bright: list[float] = []

    # 1-pole IIR filter states across continuous audio stream
    lp1 = 0.0  # ~180 Hz cutoff at 16 kHz (alpha = 0.068)
    lp2 = 0.0  # ~2000 Hz cutoff at 16 kHz (alpha = 0.45)
    inv_norm = 1.0 / 32768.0

    for t in range(n_t):
        lo_i = t * hop
        hi_i = min(n_samples, lo_i + hop)
        if lo_i >= hi_i:
            rms.append(0.0)
            peak.append(0.0)
            low.append(0.0)
            mid.append(0.0)
            high.append(0.0)
            mh.append(0.0)
            bright.append(0.0)
            continue
        acc_r = 0.0
        acc_l = 0.0
        acc_m = 0.0
        acc_h = 0.0
        pk = 0.0
        for s in ints[lo_i:hi_i]:
            x = s * inv_norm
            ax = -x if x < 0.0 else x
            if ax > pk:
                pk = ax
            lp1 += 0.068 * (x - lp1)
            lp2 += 0.45 * (x - lp2)
            v_l = lp1
            v_m = lp2 - lp1
            v_h = x - lp2
            acc_r += x * x
            acc_l += v_l * v_l
            acc_m += v_m * v_m
            acc_h += v_h * v_h
        cnt = hi_i - lo_i
        r_val = math.sqrt(acc_r / cnt)
        l_val = math.sqrt(acc_l / cnt)
        m_val = math.sqrt(acc_m / cnt)
        h_val = math.sqrt(acc_h / cnt)
        mh_val = math.sqrt((acc_m + acc_h) / cnt)
        rms.append(r_val)
        peak.append(pk)
        low.append(l_val)
        mid.append(m_val)
        high.append(h_val)
        mh.append(mh_val)
        bright.append(h_val / (r_val + 0.02))

    flux = [0.0] + [max(0.0, rms[i] - rms[i - 1]) for i in range(1, n_t)]
    # Mid+high transient flux captures drum/percussion/lead attacks without sub-bass mud
    mh_flux = [0.0] + [
        max(0.0, mh[i] - mh[i - 1]) * 0.75 + max(0.0, high[i] - high[i - 1]) * 1.25
        for i in range(1, n_t)
    ]
    return {
        "rms": rms,
        "peak": peak,
        "low": low,
        "mid": mid,
        "high": high,
        "mh": mh,
        "bright": bright,
        "flux": flux,
        "mh_flux": mh_flux,
    }


def detect_breath_cuts(
    feats: dict[str, list[float]],
    total_ticks: int,
) -> list[dict[str, Any]]:
    """Detect dramatic short silence/filter cuts followed by explosive transient drops (Expression A).

    A breath cut is a short energy valley (6..52 ticks = 0.30s..2.60s) inside an
    otherwise energetic region where RMS drops sharply (< 54% of local surrounding
    energy) and then slams back in with a strong attack at `attack_tick`.
    """
    rms = feats["rms"]
    peak = feats["peak"]
    mh_flux = feats["mh_flux"]
    flux = feats["flux"]
    if total_ticks < 60:
        return []

    # 3.5s trailing & leading context envelope (70 ticks)
    ctx_win = 70
    prefix_r = [0.0] * (total_ticks + 1)
    for i, v in enumerate(rms):
        prefix_r[i + 1] = prefix_r[i] + v

    def rmean(a: int, b: int) -> float:
        a = max(0, min(total_ticks, a))
        b = max(a + 1, min(total_ticks, b))
        return (prefix_r[b] - prefix_r[a]) / (b - a)

    s_rms = sorted(v for v in rms if v > 0.005)
    active_floor = max(0.11, _percentile(s_rms, 0.45) * 0.85) if s_rms else 0.12

    cuts: list[dict[str, Any]] = []
    t = 20
    limit = total_ticks - 20
    while t < limit:
        pre_ctx = rmean(t - ctx_win, t)
        if pre_ctx < active_floor:
            t += 1
            continue
        # Enter a sudden energy drop
        if rms[t] <= pre_ctx * 0.56 and rms[t] < 0.155:
            v_start = t
            j = t + 1
            max_valley = min(limit, v_start + 54)  # up to 2.7s breath cut
            while j < max_valley and rms[j] <= pre_ctx * 0.62 and rms[j] < 0.175:
                j += 1
            v_len = j - v_start
            post_ctx = rmean(j, min(total_ticks, j + 40))
            if 6 <= v_len <= 52 and post_ctx >= active_floor * 0.95:
                # Verify a sharp re-entry slam right around j (within j..j+4)
                slam_hi = min(total_ticks, j + 5)
                attack_tick = max(
                    range(j, slam_hi),
                    key=lambda k: flux[k] + mh_flux[k] * 1.4 + rms[k] * 0.35,
                )
                valley_min = min(rms[v_start:j])
                slam_peak = max(peak[j:slam_hi])
                slam_rms = max(rms[j:min(total_ticks, j + 10)])
                if slam_rms >= max(valley_min * 1.85, pre_ctx * 0.72) and slam_peak >= 0.42:
                    cuts.append({
                        "start_tick": v_start,
                        "end_tick": attack_tick,
                        "attack_tick": attack_tick,
                        "start_ms": v_start * 50,
                        "attack_ms": attack_tick * 50,
                        "duration_ms": (attack_tick - v_start) * 50,
                        "valley_rms": round(valley_min, 4),
                        "attack_rms": round(slam_rms, 4),
                    })
                    t = attack_tick + 20  # minimum 1.0s cooldown before next breath cut
                    continue
            t = max(t + 1, j)
        else:
            t += 1
    return cuts


def _detect_multiband_boundaries(
    feats: dict[str, list[float]],
    breath_cuts: list[dict[str, Any]],
    total_ticks: int,
    min_sec_ticks: int = 160,   # >= 8.0s macro musical chapters for long tracks
    max_sec_ticks: int = 640,   # <= 32.0s max span before internal split
) -> list[int]:
    """Detect macro section boundaries using 4-channel spectral/onset novelty + breath-cut snapping."""
    if total_ticks <= min_sec_ticks * 2:
        return [0, total_ticks]

    sr = _moving_avg(feats["rms"], 20)
    smh = _moving_avg(feats["mh"], 20)
    sh = _moving_avg(feats["high"], 20)
    sf = _moving_avg(feats["mh_flux"], 20)

    mr = max(sr) or 1e-6
    mmh = max(smh) or 1e-6
    mh_max = max(sh) or 1e-6
    mf = max(sf) or 1e-6

    # Compare 4.0s (80 ticks) before vs 4.0s after across all 4 orthogonal channels
    win = min(80, max(30, total_ticks // 12))
    pr = [0.0] * (total_ticks + 1)
    pmh = [0.0] * (total_ticks + 1)
    ph = [0.0] * (total_ticks + 1)
    pf = [0.0] * (total_ticks + 1)
    for i in range(total_ticks):
        pr[i + 1] = pr[i] + sr[i]
        pmh[i + 1] = pmh[i] + smh[i]
        ph[i + 1] = ph[i] + sh[i]
        pf[i + 1] = pf[i] + sf[i]

    def wmean(pref: list[float], a: int, b: int) -> float:
        a = max(0, min(total_ticks, a))
        b = max(a + 1, min(total_ticks, b))
        return (pref[b] - pref[a]) / (b - a)

    novelty = [0.0] * total_ticks
    for t in range(win, total_ticks - win):
        dr = abs(wmean(pr, t, t + win) - wmean(pr, t - win, t)) / mr
        dmh = abs(wmean(pmh, t, t + win) - wmean(pmh, t - win, t)) / mmh
        dh = abs(wmean(ph, t, t + win) - wmean(ph, t - win, t)) / mh_max
        df = abs(wmean(pf, t, t + win) - wmean(pf, t - win, t)) / mf
        # High-freq brightness shifts (e.g. 47s drum/lead entry, 96s filter drop) carry heavy structural weight!
        novelty[t] = 0.24 * dr + 0.24 * dmh + 0.30 * dh + 0.22 * df

    nov_pos = sorted(v for v in novelty if v > 0.0)
    nov_thresh = max(0.11, _percentile(nov_pos, 0.72) if nov_pos else 0.12)

    candidates: list[tuple[float, int]] = []
    peak_r = 30  # 1.5s local peak radius
    for t in range(min_sec_ticks, total_ticks - min_sec_ticks):
        v = novelty[t]
        if v < nov_thresh:
            continue
        if v >= max(novelty[max(0, t - peak_r) : min(total_ticks, t + peak_r + 1)]):
            candidates.append((v, t))

    candidates.sort(key=lambda x: x[0], reverse=True)
    picked: list[int] = []
    for _sc, t in candidates:
        if all(abs(t - p) >= min_sec_ticks for p in picked):
            picked.append(t)

    bounds = sorted([0, *picked, total_ticks])

    # Split overly long spans (> max_sec_ticks) at their strongest internal novelty peak
    refined: list[int] = [0]
    for i in range(len(bounds) - 1):
        stack = [(bounds[i], bounds[i + 1])]
        while stack:
            lo, hi = stack.pop(0)
            if hi - lo > max_sec_ticks and (hi - lo) >= min_sec_ticks * 2:
                best_t = max(range(lo + min_sec_ticks, hi - min_sec_ticks), key=lambda k: novelty[k])
                stack.insert(0, (best_t, hi))
                stack.insert(0, (lo, best_t))
            else:
                if hi > refined[-1]:
                    refined.append(hi)

    # Snap boundaries:
    # 1) If a major breath-cut attack sits within [-2.5s, +2.0s] of a macro boundary (like 71s or 130s),
    #    snap the new section entrance directly to `cut["attack_tick"]` (or `cut["start_tick"]` so the
    #    breath cut precedes the drop cleanly!). Putting boundary at `cut["attack_tick"]` makes the new
    #    climax section explode right on the downbeat!
    # 2) Otherwise snap within +/-0.75s (15 ticks) to sharpest local mh_flux + rms step.
    rms = feats["rms"]
    mh_flux = feats["mh_flux"]
    snapped: list[int] = [0]
    for b in refined[1:-1]:
        lo_guard = snapped[-1] + min_sec_ticks // 2
        hi_guard = total_ticks - min_sec_ticks // 2
        near_cuts = [
            c for c in breath_cuts
            if abs(c["attack_tick"] - b) <= 50 and lo_guard <= c["attack_tick"] <= hi_guard
        ]
        if near_cuts:
            # Prefer longest/deepest breath cut near the boundary
            best_c = max(near_cuts, key=lambda c: c["duration_ms"] * (c["attack_rms"] - c["valley_rms"]))
            snapped.append(int(best_c["attack_tick"]))
            continue
        lo = max(lo_guard, b - 15)
        hi = min(hi_guard, b + 15)
        if hi <= lo:
            snapped.append(b)
            continue
        best = max(
            range(lo, hi + 1),
            key=lambda k: abs(rms[min(total_ticks - 1, k + 3)] - rms[max(0, k - 3)]) + mh_flux[k] * 1.2,
        )
        snapped.append(best)
    snapped.append(total_ticks)
    return snapped


def analyze_ranked_sections(
    audio_path: str | Path | None,
    duration_ms: int,
    *,
    min_section_s: float | None = None,
) -> dict[str, Any]:
    """Segment audio into macro chapters, rank with decoupled kinetic drive, and assign Pyramid Tiers 1..5."""
    total_ticks = max(10, int(round(max(500, int(duration_ms)) / 50.0)))
    feats = extract_50ms_features(audio_path, total_ticks)
    rms = feats["rms"]
    mh = feats["mh"]
    high = feats["high"]
    bright = feats["bright"]
    mh_flux = feats["mh_flux"]

    breath_cuts = detect_breath_cuts(feats, total_ticks)

    # Adaptive minimum macro section duration: ~8s for >=90s songs, ~4.5s for shorter clips
    if min_section_s is None:
        dur_s = total_ticks * 0.05
        min_sec_s = 8.5 if dur_s >= 95.0 else (6.0 if dur_s >= 55.0 else 4.2)
    else:
        min_sec_s = float(min_section_s)
    min_ticks = max(40, int(round(min_sec_s * 20)))
    max_ticks = max(min_ticks * 2 + 20, int(round(min_sec_s * 3.6 * 20)))

    bounds = _detect_multiband_boundaries(
        feats, breath_cuts, total_ticks,
        min_sec_ticks=min_ticks, max_sec_ticks=max_ticks,
    )

    # Active musical duration (excluding trailing near-silence outro so narrative position isn't skewed)
    active_end_tick = total_ticks
    while active_end_tick > 40 and rms[active_end_tick - 1] < 0.02:
        active_end_tick -= 1
    active_end_tick = max(40, active_end_tick)

    # Track-wide normalization ceilings (95th percentile so single spikes don't crush everything)
    p95_rms = max(1e-5, _percentile(sorted(rms), 0.95))
    p95_mh = max(1e-5, _percentile(sorted(mh), 0.95))
    p95_high = max(1e-5, _percentile(sorted(high), 0.95))
    p95_flux = max(1e-5, _percentile(sorted(mh_flux), 0.95))

    # Hit threshold on Mid+High flux
    s_mhf = sorted(v for v in mh_flux if v > 0.0)
    hit_thresh = max(0.014, _percentile(s_mhf, 0.80)) if s_mhf else 0.02

    raw_sections: list[dict[str, Any]] = []
    for idx in range(len(bounds) - 1):
        a, b = bounds[idx], bounds[idx + 1]
        if b <= a:
            continue
        n_seg = b - a
        seg_r = rms[a:b]
        seg_mh = mh[a:b]
        seg_h = high[a:b]
        seg_br = bright[a:b]
        seg_f = mh_flux[a:b]

        mean_r = sum(seg_r) / n_seg
        s_r = sorted(seg_r)
        s_mh = sorted(seg_mh)
        s_h = sorted(seg_h)
        s_f = sorted(seg_f)
        p80_r = _percentile(s_r, 0.80)
        p85_r = _percentile(s_r, 0.85)
        # Use upper-half / p75-p90 statistics so dramatic 1s silence cuts inside a climax
        # do NOT dilute the measured brilliance & impact power of the active climax hits!
        p75_mh = _percentile(s_mh, 0.75)
        p80_h = _percentile(s_h, 0.80)
        mean_h = sum(seg_h) / n_seg
        mean_br = sum(seg_br) / n_seg
        p90_f = _percentile(s_f, 0.90)
        p96_f = _percentile(s_f, 0.96)
        mean_f = sum(seg_f) / n_seg
        hit_rate = sum(1 for v in seg_f if v >= hit_thresh) / max(0.2, n_seg * 0.05)

        # 1) Spatial Amplitude Gain (driven by sustained loudness -> keeps slow bass pads wide!)
        amp_norm = min(1.0, p85_r / p95_rms)
        amp_gain = round(0.74 + 0.26 * math.sqrt(max(0.0, amp_norm)), 3)

        # Count breath-cuts strictly inside this section (excluding the right boundary which belongs to the next section's entrance)
        sec_cuts = [c for c in breath_cuts if a < c["attack_tick"] < b]
        strong_cuts = [c for c in sec_cuts if c["attack_rms"] - c["valley_rms"] >= 0.22]

        # 2) Decoupled Kinetic Drive (immune to sub-bass pad compression AND silence-cut dilution!)
        n_mh = min(1.20, p75_mh / (p95_mh * 0.85))
        n_h = min(1.25, p80_h / (p95_high * 0.85))
        # Sharp transient punch (p90/p96 onset flux) separates smooth pads/pulses from explosive drops
        n_punch = min(1.30, (0.50 * p90_f + 0.50 * p96_f) / (p95_flux * 0.85))
        cut_bonus = min(0.18, 0.05 * len(strong_cuts))
        drive_raw = 0.24 * n_mh + 0.36 * n_h + 0.40 * n_punch + cut_bonus

        # Narrative position factor (0.0 at start -> 1.0 near end of active audio)
        mid_tick = 0.5 * (a + b)
        pos_u = min(1.0, max(0.0, mid_tick / active_end_tick))
        # Strict Pyramid (Scheme A): strong narrative ramp so final climax wins single-peak crown
        narrative_mult = 0.68 + 0.36 * pos_u
        pyramid_score = drive_raw * narrative_mult

        raw_sections.append({
            "index": idx,
            "start_tick": a,
            "end_tick": b,
            "start_ms": a * 50,
            "end_ms": b * 50,
            "pos_u": round(pos_u, 3),
            "mean_rms": round(mean_r, 5),
            "p80_rms": round(p80_r, 5),
            "p85_rms": round(p85_r, 5),
            "mean_high": round(mean_h, 5),
            "p80_high": round(p80_h, 5),
            "brightness": round(mean_br, 4),
            "onset_density": round(mean_f, 5),
            "punch": round(n_punch, 4),
            "hit_rate": round(hit_rate, 2),
            "breath_cuts": len(sec_cuts),
            "amp_gain": amp_gain,
            "drive_raw": drive_raw,
            "raw_score": pyramid_score,
        })

    if not raw_sections:
        raw_sections = [{
            "index": 0, "start_tick": 0, "end_tick": total_ticks,
            "start_ms": 0, "end_ms": total_ticks * 50, "pos_u": 0.5,
            "mean_rms": 0.1, "p80_rms": 0.1, "p85_rms": 0.1,
            "mean_high": 0.02, "p80_high": 0.02, "brightness": 0.15,
            "onset_density": 0.01, "punch": 0.5, "hit_rate": 1.0,
            "breath_cuts": 0, "amp_gain": 1.0, "drive_raw": 0.5, "raw_score": 0.5,
        }]

    max_drv = max(s["drive_raw"] for s in raw_sections) or 1e-6
    max_h_sec = max(s["p80_high"] for s in raw_sections) or 1e-6
    max_rms_sec = max(s["mean_rms"] for s in raw_sections) or 1e-6
    max_p85_sec = max(s["p85_rms"] for s in raw_sections) or 1e-6

    n_sec = len(raw_sections)
    # Scheme A Pyramid: in multi-section tracks (>=3 sections, >=25s), ultimate climax (Tier 5)
    # must come from the back half (pos_u >= 0.42) so early bursts don't peak prematurely.
    late_candidates = [
        i for i in range(n_sec)
        if (n_sec < 3 or total_ticks < 500 or raw_sections[i]["pos_u"] >= 0.42)
        and raw_sections[i]["mean_rms"] >= 0.03
    ]
    if not late_candidates:
        late_candidates = list(range(n_sec))
    peak_idx = max(late_candidates, key=lambda i: raw_sections[i]["raw_score"])

    tiers = [1] * n_sec
    tiers[peak_idx] = 5 if raw_sections[peak_idx]["mean_rms"] >= 0.025 else 2

    # Allow adjacent sub-phrase(s) of the SAME unbroken final climax to join Tier 5
    # (e.g. 130-141s + 141-153s), capped at <= 26% of track duration
    climax_ticks = raw_sections[peak_idx]["end_tick"] - raw_sections[peak_idx]["start_tick"]
    max_climax_ticks = max(climax_ticks, int(total_ticks * 0.26))
    for adj in (peak_idx - 1, peak_idx + 1):
        if 0 <= adj < n_sec and tiers[peak_idx] == 5:
            s_adj = raw_sections[adj]
            seg_t = s_adj["end_tick"] - s_adj["start_tick"]
            if (
                s_adj["pos_u"] >= 0.45
                and s_adj["drive_raw"] / max_drv >= 0.85
                and s_adj["p80_high"] / max_h_sec >= 0.85
                and climax_ticks + seg_t <= max_climax_ticks
            ):
                tiers[adj] = 5
                climax_ticks += seg_t

    # Classify non-peak sections using decoupled Loudness vs Kinetic/Brightness features
    for i, sec in enumerate(raw_sections):
        if tiers[i] == 5:
            continue
        rel_drv = sec["drive_raw"] / max_drv
        rel_h = sec["p80_high"] / max_h_sec
        rel_r = sec["mean_rms"] / max_rms_sec

        # Quiet intro / quiet outro -> Tier 1 (静谧呼吸)
        if rel_r < 0.42 or sec["mean_rms"] < 0.095 or (i == 0 and n_sec >= 4 and rel_r < 0.56 and rel_drv < 0.55):
            tiers[i] = 1
        # Dark / low-punch sustained bass pad or filtered bridge (e.g. 21-47s & 94-106s!) -> Tier 2 (大气慢滑)
        elif rel_h < 0.53 or rel_drv < 0.56 or (rel_h < 0.68 and sec["punch"] < 0.52 and sec["breath_cuts"] == 0):
            tiers[i] = 2
        # Strong earlier wave chorus (with dramatic cuts or full-band peak energy) or pre-climax build -> Tier 4 (~70% cap)
        elif (
            (rel_drv >= 0.86 and (sec["breath_cuts"] >= 1 or sec["p85_rms"] / max_p85_sec >= 0.93))
            or (rel_drv >= 0.78 and sec["breath_cuts"] >= 1)
            or (i + 1 < n_sec and tiers[i + 1] == 5 and rel_drv >= 0.66)
        ):
            tiers[i] = 4
        # Steady mid-tempo propulsion (e.g. 47-70s) -> Tier 3 (稳健推进)
        else:
            tiers[i] = 3

    if n_sec >= 3 and tiers[0] > 2:
        tiers[0] = 2

    # Merge contiguous sections that share the exact same tier so the projected debug timeline
    # shows clean, meaningful musical chapters without internal sub-phrase clutter!
    merged: list[dict[str, Any]] = []
    merged_tiers: list[int] = []
    for sec, t in zip(raw_sections, tiers):
        if merged and merged_tiers[-1] == t:
            prev = merged[-1]
            w1 = prev["end_tick"] - prev["start_tick"]
            w2 = sec["end_tick"] - sec["start_tick"]
            wt = max(1, w1 + w2)
            prev["end_tick"] = sec["end_tick"]
            prev["end_ms"] = sec["end_ms"]
            prev["mean_rms"] = round((prev["mean_rms"] * w1 + sec["mean_rms"] * w2) / wt, 5)
            prev["p80_high"] = round(max(prev["p80_high"], sec["p80_high"]), 5)
            prev["mean_high"] = round((prev["mean_high"] * w1 + sec["mean_high"] * w2) / wt, 5)
            prev["onset_density"] = round((prev["onset_density"] * w1 + sec["onset_density"] * w2) / wt, 5)
            prev["amp_gain"] = round(max(prev["amp_gain"], sec["amp_gain"]), 3)
            prev["breath_cuts"] += sec["breath_cuts"]
            prev["drive_raw"] = max(prev["drive_raw"], sec["drive_raw"])
            prev["raw_score"] = max(prev["raw_score"], sec["raw_score"])
        else:
            merged.append(dict(sec))
            merged_tiers.append(t)

    max_pyr = max(s["raw_score"] for s in merged) or 1e-6
    max_drv_m = max(s["drive_raw"] for s in merged) or 1e-6
    order_m = sorted(range(len(merged)), key=lambda i: merged[i]["raw_score"], reverse=True)
    rank_m = {sec_i: rk + 1 for rk, sec_i in enumerate(order_m)}

    for i, sec in enumerate(merged):
        t = merged_tiers[i]
        spec = TIER_SPEC[t]
        sec["index"] = i
        sec["rank"] = rank_m[i]
        sec["rel_score"] = round(sec["raw_score"] / max_pyr, 4)
        sec["rel_drive"] = round(sec["drive_raw"] / max_drv_m, 4)
        sec["tier"] = t
        sec["tier_code"] = spec["code"]
        sec["tier_label"] = spec["label"]
        sec["template_id"] = spec["template_id"]
        sec["template_name"] = spec["template_name"]
        sec["drive_raw"] = round(sec["drive_raw"], 4)
        sec["raw_score"] = round(sec["raw_score"], 4)

    return {
        "total_ticks": total_ticks,
        "duration_ms": total_ticks * 50,
        "sections": merged,
        "breath_cuts": breath_cuts,
        **feats,
    }
