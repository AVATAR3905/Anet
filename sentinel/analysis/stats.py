"""Small, dependency-free robust statistics for anomaly detection on metric series."""
from __future__ import annotations

import statistics
from datetime import datetime, timedelta
from typing import Sequence

from sentinel.timeutil import iso


def baseline_stats(baseline: Sequence[float]) -> tuple[float, float] | None:
    """(median, 1.4826*MAD) of a baseline, or None when it is too short. Compute once, reuse per value."""
    if len(baseline) < 3:
        return None
    med = statistics.median(baseline)
    scale = 1.4826 * statistics.median(abs(x - med) for x in baseline)
    if scale > 0:
        # a very steady series has a tiny MAD, which would turn a 0.3 % wiggle into a "3.5-sigma" anomaly;
        # floor the scale at 2 % of the level so only material shifts (about 7 % or more) count
        scale = max(scale, REL_SCALE_FLOOR * abs(med))
    return med, scale


REL_SCALE_FLOOR = 0.02


def z_from(value: float, stats: tuple[float, float] | None) -> float:
    if stats is None:
        return 0.0
    med, scale = stats
    if scale == 0:
        # flat baseline: use relative deviation instead
        if med == 0:
            return 0.0 if value == 0 else 10.0
        rel = (value - med) / abs(med)
        return max(-50.0, min(50.0, rel * 20))
    return (value - med) / scale


def robust_z(value: float, baseline: Sequence[float]) -> float:
    return z_from(value, baseline_stats(baseline))


EXHAUSTIVE_MAX = 400   # series up to this length: test every split; longer: coarse grid + local refinement
GRID_POINTS = 160


def _split_strength(vals: list[float], k: int, z_threshold: float) -> float | None:
    right = vals[k:]
    if len(right) < 2:
        return None
    st = baseline_stats(vals[:k])
    zs = [z_from(v, st) for v in right]
    same = [z for z in zs if abs(z) >= z_threshold]
    if len(same) / len(zs) < 0.9:
        return None
    if len({z > 0 for z in same}) != 1:
        return None
    return statistics.median(abs(z) for z in zs)


def change_point(pts: list[tuple[datetime, float]], z_threshold: float = 3.5, min_seg: int = 4) -> int | None:
    """Index where a sustained level shift begins (right segment consistently away from left).

    Seasonal data (e.g. zero on Sundays) is protected by requiring >=90 % of the right segment
    to be anomalous relative to the left segment, which periodic dips do not satisfy.

    Cost: each split needs the left segment's median/MAD once (not once per value). Long series
    are scanned on a coarse grid and refined around the best split, so a bundle with weeks of
    minute-level metrics stays within the time budget.
    """
    n = len(pts)
    if n < 2 * min_seg:
        return None
    vals = [v for _, v in pts]
    ks = range(min_seg, n - 1)
    if n > EXHAUSTIVE_MAX:
        step = max(1, len(ks) // GRID_POINTS)
        ks = range(min_seg, n - 1, step)
    best, best_k = 0.0, None
    for k in ks:
        s = _split_strength(vals, k, z_threshold)
        if s is not None and s > best:
            best, best_k = s, k
    if n > EXHAUSTIVE_MAX and best_k is not None:
        step = max(1, (n - 1 - min_seg) // GRID_POINTS)
        for k in range(max(min_seg, best_k - step), min(n - 1, best_k + step + 1)):
            s = _split_strength(vals, k, z_threshold)
            if s is not None and s > best:
                best, best_k = s, k
    return best_k if best >= z_threshold else None


def _yearly_consistency(pts: list[tuple[datetime, float]], t: datetime, v: float, base_med: float) -> dict | None:
    """Compare a deviation with the same calendar date in earlier years (holidays, year-end, seasonal peaks).

    For each earlier year that has a point on the same date (+-1 day) and some normal points in the two
    weeks before it, compute that year's ratio to its own local baseline. The current deviation is
    'consistent with the yearly pattern' when every such year deviated in the same direction by a similar
    factor (within 1.5x). Returns None when no earlier year is available (absence is not evidence)."""
    years = []
    for back in (1, 2, 3):
        try:
            same_date = t.replace(year=t.year - back)
        except ValueError:  # 29 Feb
            same_date = t.replace(year=t.year - back, day=28)
        # two calendars: the same date (fixed holidays) and the same weekday 52 weeks back (floating holidays,
        # e.g. the fourth Thursday of November); the one whose deviation is closer to today's is used
        best_year = None
        for anchor in (same_date, t - timedelta(weeks=52 * back)):
            near = [(abs((pt - anchor).total_seconds()), pt, pv) for pt, pv in pts
                    if abs((pt - anchor).total_seconds()) <= 86400 * 0.51]
            if not near:
                continue
            _, at, av = min(near)
            local = [pv for pt, pv in pts if at - timedelta(days=15) <= pt <= at - timedelta(days=2)]
            if len(local) < 2 or not statistics.median(local):
                continue
            ratio = av / statistics.median(local)
            cand = (abs(ratio - v / base_med), at, av)
            if best_year is None or cand[0] < best_year[0]:
                best_year = cand
        if best_year is None:
            continue
        _, at, av = best_year
        local = [pv for pt, pv in pts if at - timedelta(days=15) <= pt <= at - timedelta(days=2)]
        if len(local) < 2:
            continue
        lm = statistics.median(local)
        if not lm:
            continue
        years.append({"date": iso(at), "value": av, "local_median": round(lm, 3), "ratio": round(av / lm, 3)})
    if not years:
        return None
    cur = v / base_med
    ok = all(((y["ratio"] < 0.8 and cur < 0.8) or (y["ratio"] > 1.25 and cur > 1.25))
             and 1 / 1.5 <= (cur / y["ratio"] if y["ratio"] else 0) <= 1.5 for y in years)
    return {"current_ratio": round(cur, 3), "years": years, "consistent": ok}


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
    base_st = baseline_stats(base)
    zs = [(t, v, z_from(v, base_st)) for t, v in recent]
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
    yearly = _yearly_consistency(pts, worst[0], worst[1], med) if anomalous and med else None
    # gradual trend over the whole history (steady growth is not a step anomaly, but it matters for capacity)
    vals = [v for _, v in pts]
    trend_pct, rising = None, None
    if len(vals) >= 6:
        head, tail = statistics.median(vals[:3]), statistics.median(vals[-3:])
        trend_pct = round(100.0 * (tail - head) / abs(head), 1) if head else None
        steps = [b - a for a, b in zip(vals, vals[1:])]
        rising = round(sum(1 for s in steps if s > 0) / len(steps), 2) if steps else None
    return {
        "trend_pct": trend_pct,
        "rising_fraction": rising,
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
        "yearly": yearly,
        "consistent_with_yearly_pattern": bool(yearly and yearly["consistent"]),
        "recovered": anomalous and abs(zs[-1][2]) < z_threshold,
    }
