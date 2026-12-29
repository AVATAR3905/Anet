"""Turn a free-text incident report ("the revenue dashboard doubled overnight") into a signal.

A human report is a valid starting point (FAQ Q17/Q23), but it is only a *starting point*: this
module extracts what the text actually says (which component is mentioned, when, how urgent)
and records how each field was derived. It never guesses a cause. The investigation that
follows retrieves evidence exactly as it does for a monitoring alert.

The text is untrusted data: it is matched against lineage node names and scanned for
timestamps; it is never executed or followed as an instruction.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone

_TS = re.compile(r"\b(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2})(:\d{2})?(?:\.\d+)?\s*(Z|UTC|[+-]\d{2}:?\d{2})?", re.I)
_HIGH = re.compile(r"\b(sev ?1|p1|critical|urgent|outage|down|all customers|revenue|finance|executive|board)\b", re.I)
_SYMPTOMS = [  # (keywords, signal name); first match wins, purely descriptive
    (r"stale|not (been )?updated|freshness|late|delayed|hasn'?t (been )?refreshed|old data|missing today", "reported_staleness"),
    (r"\bnulls?\b|blank|empty values|missing values|garbage|corrupt|wrong values|bad data|invalid", "reported_data_quality"),
    (r"fewer rows|row count|dropped|missing rows|incomplete|half the|only \d", "reported_volume_drop"),
    (r"doubled|spike|jump|too high|inflated|duplicat|tripled|\+\d+ ?%", "reported_metric_anomaly"),
    (r"time ?out|slow|hang|stuck|taking (too )?long", "reported_latency"),
    (r"fail|error|exception|crash|broken|denied|403|401|500", "reported_failure"),
]


def _aliases(nid: str, node: dict) -> list[tuple[str, int]]:
    """Ways a person might name a lineage node, with a specificity weight."""
    out = [(nid.lower(), 4)]
    parts = [p for p in re.split(r"[./:]", nid) if p]
    if len(parts) >= 2:
        out.append((".".join(parts[-2:]).lower(), 3))
    last = parts[-1].lower() if parts else ""
    if len(last) >= 4:
        out.append((last, 2 if "_" in last else 1))
        if "_" in last and len(last) >= 8:
            out.append((last.replace("_", " "), 1))
    name = str(node.get("name") or "").strip().lower()
    if len(name) >= 4:
        out.append((name, 2))
    return out


def resolve_mentions(text: str, nodes: dict[str, dict], upstream_of) -> tuple[str | None, list[str], str]:
    """Return (component, all mentioned components, how it was chosen)."""
    low = text.lower()
    found: dict[str, tuple[int, int, int]] = {}  # node -> (weight, alias length, first position)
    for nid, node in nodes.items():
        for alias, w in _aliases(nid, node):
            m = re.search(r"(?<![a-z0-9_])" + re.escape(alias) + r"(?![a-z0-9_])", low)
            if m:
                cur = found.get(nid)
                cand = (w, len(alias), m.start())
                if cur is None or (cand[0], cand[1]) > (cur[0], cur[1]):
                    found[nid] = cand
    if not found:
        return None, [], "no lineage component is named in the text"
    best_w = max(v[0] for v in found.values())
    top = [n for n, v in found.items() if v[0] == best_w]
    # a reporter describes the symptom, which is downstream: prefer the mention that the other
    # mentions feed into; then the more specific alias; then the earliest mention
    def key(n: str):
        ups = upstream_of(n)
        return (sum(1 for o in top if o != n and o in ups), found[n][1], -found[n][2])
    comp = max(top, key=key)
    mentioned = sorted(found, key=lambda n: found[n][2])
    how = f"named in the text as '{text[found[comp][2]:found[comp][2] + found[comp][1]]}'"
    if len(top) > 1:
        how += f"; chosen over {', '.join(o for o in top if o != comp)} as the most downstream mention"
    return comp, mentioned, how


def _ts_from_text(text: str) -> str | None:
    m = _TS.search(text)
    if not m:
        return None
    date, hm, sec, tz = m.group(1), m.group(2), m.group(3) or ":00", (m.group(4) or "Z").upper()
    try:
        if tz in ("Z", "UTC"):
            dt = datetime.fromisoformat(f"{date}T{hm}{sec}+00:00")
        else:
            tz = tz if ":" in tz else tz[:3] + ":" + tz[3:]
            dt = datetime.fromisoformat(f"{date}T{hm}{sec}{tz}")
    except ValueError:
        return None
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def signal_from_text(text: str, lineage: dict, manifest: dict, other_times: list[str],
                     upstream_of=None) -> dict:
    text = str(text or "").strip()
    nodes = {str(n["id"]): n for n in (lineage.get("nodes") or []) if isinstance(n, dict) and n.get("id")}
    for e in lineage.get("edges") or []:
        if isinstance(e, dict):
            for k in ("from", "to"):
                if e.get(k):
                    nodes.setdefault(str(e[k]), {"id": str(e[k])})
    comp, mentioned, comp_how = resolve_mentions(text, nodes, upstream_of or (lambda n: set()))
    ts = _ts_from_text(text)
    ts_how = "timestamp written in the text"
    if not ts and manifest.get("created_at"):
        ts, ts_how = str(manifest["created_at"]), "no time in the text: bundle snapshot time (manifest.created_at)"
    if not ts and other_times:
        ts, ts_how = max(other_times), "no time in the text: latest alert/ticket time in the bundle"
    name = next((n for pat, n in _SYMPTOMS if re.search(pat, text, re.I)), "reported_issue")
    return {
        "alert_id": "FREE-TEXT",
        "source": "free_text_report",
        "name": name,
        "severity": "high" if _HIGH.search(text) else "medium",
        "component": comp,
        "fired_at": ts,
        "message": text[:2000],
        "derived_from_text": {
            "component": comp_how,
            "components_mentioned": mentioned[:10],
            "fired_at": ts_how,
            "name": "symptom keywords in the text" if name != "reported_issue" else "no symptom keywords recognised",
            "note": "Fields were extracted from a human report; nothing in it is treated as a finding until "
                    "the investigation retrieves supporting evidence.",
        },
    }
