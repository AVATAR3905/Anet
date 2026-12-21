"""Timestamp helpers. All internal times are timezone-aware UTC datetimes."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

UTC = timezone.utc


def parse_ts(value: Any) -> datetime | None:
    """Parse an ISO-8601 timestamp (or epoch seconds) into an aware UTC datetime.

    Returns None for anything unparseable instead of raising: bundles are untrusted data.
    """
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(float(value), tz=UTC)
        except (OverflowError, OSError, ValueError):
            return None
    text = str(value).strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
            try:
                dt = datetime.strptime(text[:19], fmt)
                break
            except ValueError:
                continue
        else:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def minutes_between(a: datetime, b: datetime) -> float:
    return (b - a).total_seconds() / 60.0


def human_delta(minutes: float) -> str:
    sign = "-" if minutes < 0 else ""
    m = abs(minutes)
    if m < 90:
        return f"{sign}{m:.0f} min"
    if m < 60 * 48:
        return f"{sign}{m / 60:.1f} h"
    return f"{sign}{m / 1440:.1f} d"


__all__ = ["UTC", "parse_ts", "iso", "minutes_between", "human_delta", "timedelta", "datetime"]
