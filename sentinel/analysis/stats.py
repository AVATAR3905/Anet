"""Small, dependency-free robust statistics for anomaly detection on metric series."""
from __future__ import annotations

import statistics
from datetime import datetime
from typing import Sequence

from sentinel.timeutil import iso


def robust_z(value: float, baseline: Sequence[float]) -> float:
    if len(baseline) < 3:
        return 0.0
    med = statistics.median(baseline)
    mad = statistics.median(abs(x - med) for x in baseline)
    scale = 1.4826 * mad
    if scale == 0:
        # flat baseline: use relative deviation instead
        if med == 0:
            return 0.0 if value == 0 else 10.0
        rel = (value - med) / abs(med)
        return max(-50.0, min(50.0, rel * 20))
    return (value - med) / scale


def change_point(pts: list[tuple[datetime, float]], z_threshold: float = 3.5, min_seg: int = 4) -> int | None:
    """Index where a sustained level shift begins (right segment consistently away from left).

    Seasonal data (e.g. zero on Sundays) is protected by requiring >=70 % of the right segment
    to be anomalous relative to the left segment (>=90 %), which periodic dips do not satisfy.
    """
    n = len(pts)
    if n < 2 * min_seg:
        return None
    vals = [v for _, v in pts]
    best, best_k = 0.0, None
    for k in range(min_seg, n - 1):
        left, right = vals[:k], vals[k:]
        if len(right) < 2:
            continue
        zs = [robust_z(v, left) for v in right]
        same = [z for z in zs if abs(z) >= z_threshold]
        if len(same) / len(zs) < 0.9:
            continue
        signs = {z > 0 for z in same}
        if len(signs) != 1:
            continue
        strength = statistics.median(abs(z) for z in zs)
        if strength > best:
            best, best_k = strength, k
    return best_k if best >= z_threshold else None


def analyse_series(points: list[tuple[datetime, float]], onset_hint: datetime | None = None,
                   z_threshold: float = 3.5) -> dict:
    """Describe a metric series: baseline, latest value, anomaly score and onset.

    The baseline is everything before ``onset_hint`` (alert time minus a margin) when given,
    otherwise the first 70 % of the series. Same-weekday comparison is added for daily data,
    which is what separates seasonal dips (false alarms) from real drops.
    """
    pts = sorted((t, float(v)) for t, v in points if t is not None and v is not None)
    if len(pts) < 2:
        return {"points": len(pts), "anomalous": False, "reason": "not enough points"}
    cp = change_point(pts, z_threshold)
    if cp is not None and (onset_hint is None or pts[cp][0] < onset_hint):
        # a sustained level shift started before the default baseline cut: use it as the split
        onset_hint = pts[cp][0]
    if onset_hint:
        base = [v for t, v in pts if t < onset_hint]
        recent = [(t, v) for t, v in pts if t >= onset_hint]
    else:
        cut = max(2, int(len(pts) * 0.7))
        base = [v for _, v in pts[:cut]]
        recent = pts[cut:]
    if not recent:
        recent = pts[-1:]
        base = [v for _, v in pts[:-1]]
    latest_t, latest_v = recent[-1]
    zs = [(t, v, robust_z(v, base)) for t, v in recent]
    worst = max(zs, key=lambda x: abs(x[2]))
    # onset = first point of a *sustained* excursion (two consecutive anomalous points of the
    # same sign, or the final point) — single-point blips are not onsets
    onset = None
    for i, (t, v, z) in enumerate(zs):
        if abs(z) < z_threshold:
            continue
        nxt = zs[i + 1] if i + 1 < len(zs) else None
        if nxt is None or (abs(nxt[2]) >= z_threshold and (nxt[2] > 0) == (z > 0)):
            onset = (t, v, z)
            break
    med = statistics.median(base) if base else None

    # same weekday comparison (helps with weekly seasonality)
    same_wd = [v for t, v in pts if t < latest_t and t.weekday() == latest_t.weekday()
               and abs((latest_t - t).days) % 7 == 0 and t.hour == latest_t.hour]
    seasonal_z = robust_z(latest_v, same_wd) if len(same_wd) >= 3 else None
    seasonal_ok = False
    if seasonal_z is not None:
        wd_med = statistics.median(same_wd)
        rel = abs(latest_v - wd_med) / max(abs(wd_med), 1e-9) if wd_med else (0.0 if latest_v == 0 else 1.0)
        # robust z is unstable with only a few same-weekday points: also accept a small relative deviation
        seasonal_ok = abs(seasonal_z) < z_threshold or rel <= 0.25

    anomalous = abs(worst[2]) >= z_threshold
    return {
        "points": len(pts),
        "baseline_median": round(med, 3) if med is not None else None,
        "baseline_n": len(base),
        "latest_ts": iso(latest_t),
        "latest_value": latest_v,
        "worst_ts": iso(worst[0]),
        "worst_value": worst[1],
        "worst_z": round(worst[2], 2),
        "pct_change_vs_baseline": (round(100.0 * (worst[1] - med) / abs(med), 1) if med else None),
        "onset_ts": iso(onset[0]) if onset else None,
        "anomalous": anomalous,
        "same_weekday_n": len(same_wd),
        "same_weekday_z": round(seasonal_z, 2) if seasonal_z is not None else None,
        "consistent_with_weekly_pattern": bool(seasonal_ok),
        "recovered": anomalous and abs(zs[-1][2]) < z_threshold,
    }
