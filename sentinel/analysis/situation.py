"""Turn retrieved evidence into a structured *situation*: onset, first affected component,
alert grouping, change ranking and the generic features that playbooks reference.

Important: everything here is computed **only from evidence items retrieved through the
gateway** (their redacted `data` payloads), so every derived fact can cite evidence IDs.
"""
from __future__ import annotations

import math
import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sentinel.analysis.diffsem import analyse_change
from sentinel.analysis.lineage import LineageGraph
from sentinel.evidence import Evidence, EvidenceStore
from sentinel.timeutil import iso, parse_ts

ERROR_LEVELS = {"ERROR", "CRITICAL", "FATAL", "SEVERE", "ALERT", "EMERGENCY"}
FAILED_STATUSES = {"failed", "timeout", "upstream_failed", "error", "killed", "cancelled"}
VOLUME_RX = re.compile(r"row|count|record|volume|events?|bytes|messages|lines|loaded|ingested|completeness", re.I)
DOCS_RX = re.compile(r"(\.(md|rst|adoc|png|jpg|svg)$)|(^|/)(docs?|documentation)/|readme|changelog|license|codeowners", re.I)
PLATFORM_TOKENS = set("""bq bigquery dbt composer airflow dataflow dataproc pubsub gcs gcp cloud dash looker infra src svc lib
job jobs sql spark beam apache_beam google prod staging dev analytics raw curated stg mart marts model models example
corp acme projects topics subscriptions datasets tables service services api http https grpc""".split())
MONITOR_RX = re.compile(r"alert|monitor|threshold|policy|notification|slo|freshness_check|sla", re.I)

_ID_STOP = set("""error errors warning failed failure exception the and for with from into this that table job task run
runs value values null none true false http https status code message line file files data true info debug select where
order group partition column columns field fields string integer int float date time timestamp update insert delete create
retry retries attempt attempts after before during while expected received found missing unknown invalid access denied
not does have has been was were will would could should project dataset rows row count total""".split())


def message_signature(component, message: str) -> str:
    m = str(message).lower()
    m = re.sub(r"\[redacted:[^\]]+\]", "#", m)
    m = re.sub(r"'[^']*'|\"[^\"]*\"", "#", m)
    m = re.sub(r"\b[0-9a-f]{7,}\b|\b\d[\d.,:/x-]*(?:ms|s|m|h|kb|mb|gb|tb|%|k)?\b", "#", m)
    m = re.sub(r"\b[a-z]+-\d+\b", "#", m)
    return f"{component}|{' '.join(m.split())[:140]}"


def _ident_tokens(text: str) -> set[str]:
    out: set[str] = set()
    for m in re.finditer(r"['\"`]([^'\"`\n]{3,80})['\"`]", text):
        out.add(m.group(1).strip().lower())
    for m in re.finditer(r"\b[A-Za-z_][\w\-]*(?:[./][A-Za-z_][\w\-]*)+\b", text):
        tok = m.group(0).lower()
        out.add(tok)
        out.update(p for p in re.split(r"[./]", tok) if len(p) >= 4)
    for m in re.finditer(r"\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b", text, re.I):
        out.add(m.group(0).lower())
    for m in re.finditer(r"\b[a-z]+[A-Z][A-Za-z0-9]+\b", text):
        out.add(m.group(0).lower())
    for m in re.finditer(r"\b(?:n[12][dc]?|e2|c[23])-(?:standard|highmem|highcpu)-\d+\b", text, re.I):
        out.add(m.group(0).lower())
    return {t for t in out if len(t) >= 4 and t not in _ID_STOP and t not in PLATFORM_TOKENS and not t.isdigit()
            and not re.fullmatch(r"[\d\-:tz.]+", t) and "redacted" not in t}


def _changed_text(change: dict) -> str:
    diff = str(change.get("diff", ""))
    changed = [l[1:] for l in diff.splitlines() if (l.startswith("+") or l.startswith("-"))
               and not l.startswith("+++") and not l.startswith("---")]
    files = " ".join(str(f) for f in change.get("files", []) or [])
    return "\n".join(changed) + "\n" + files + "\n" + str(change.get("summary", ""))


@dataclass
class Fact:
    """A derived fact with the evidence it rests on."""
    value: float
    evidence: list[str] = field(default_factory=list)
    detail: str = ""


@dataclass
class RankedChange:
    change: dict
    evidence_id: str
    score: float
    time_score: float
    lineage_score: float
    overlap_score: float
    prior: float
    overlap: list[str]
    node: str | None
    hours_before_onset: float | None
    mechanisms: list[dict] = field(default_factory=list)  # what kind of change it is (diffsem.py)

    @property
    def mech_names(self) -> set[str]:
        return {m["mechanism"] for m in self.mechanisms}

    @property
    def change_id(self) -> str:
        return str(self.change.get("change_id"))

    @property
    def type(self) -> str:
        return str(self.change.get("type", "")).lower()

    def to_dict(self) -> dict:
        return {"change_id": self.change_id, "type": self.type, "ts": self.change.get("ts"),
                "component": self.change.get("component"), "node": self.node,
                "summary": str(self.change.get("summary", ""))[:200], "files": self.change.get("files", []),
                "score": round(self.score, 3), "time_score": round(self.time_score, 3),
                "lineage_score": round(self.lineage_score, 3), "overlap_score": round(self.overlap_score, 3),
                "prior": self.prior, "shared_identifiers": self.overlap[:12],
                "hours_before_onset": None if self.hours_before_onset is None else round(self.hours_before_onset, 1),
                "evidence_id": self.evidence_id, "shipped_by": getattr(self, "shipped_by", None),
                "ships": getattr(self, "ships", None),
                "mechanisms": [{"mechanism": m["mechanism"], "detail": m["detail"]} for m in self.mechanisms]}


@dataclass
class Situation:
    signal: dict
    signal_ev: str
    anchor: datetime | None
    component: str | None
    graph: LineageGraph
    upstream: dict[str, int] = field(default_factory=dict)
    downstream: dict[str, int] = field(default_factory=dict)
    lineage_ev: list[str] = field(default_factory=list)
    grouped_alerts: list[tuple[dict, str]] = field(default_factory=list)
    unrelated_alerts: list[tuple[dict, str]] = field(default_factory=list)
    error_events: list[dict] = field(default_factory=list)
    run_events: list[dict] = field(default_factory=list)
    metric_series: list[tuple[dict, str]] = field(default_factory=list)
    changes: list[RankedChange] = field(default_factory=list)
    status_events: list[tuple[dict, str]] = field(default_factory=list)
    schema_changes: list[tuple[str, dict, str]] = field(default_factory=list)
    source_profiles: list[tuple[dict, str]] = field(default_factory=list)
    past_matches: list[tuple[dict, str]] = field(default_factory=list)
    tickets: list[tuple[dict, str]] = field(default_factory=list)
    onset: datetime | None = None
    onset_evidence: list[str] = field(default_factory=list)
    first_affected: str | None = None
    first_affected_evidence: list[str] = field(default_factory=list)
    features: dict[str, Fact] = field(default_factory=dict)
    identifiers: set[str] = field(default_factory=set)
    sources_missing: list[str] = field(default_factory=list)

    def closure(self) -> set[str]:
        c = set(self.upstream) | set(self.downstream)
        if self.component:
            c.add(self.component)
        return c

    def in_scope(self, node: str | None, raw=None, closure: set[str] | None = None) -> bool:
        """Is a record connected to the incident? A record that maps to a lineage node counts when that
        node is in ``closure``. A record whose component does not map to any node counts only when the
        bundle's records cannot be mapped to the lineage at all (no graph, or naming that never resolves),
        so unrelated services outside the lineage cannot pull the onset or the blame towards them."""
        if node is not None:
            return node in (closure if closure is not None else self.closure())
        if raw in (None, "", "?"):
            return True
        return not self._records_map_to_lineage()

    def _records_map_to_lineage(self) -> bool:
        if not self.graph.nodes:
            return False
        return any(e.get("node") for e in self.error_events) or any(r.get("node") for r in self.run_events)

    def feature(self, name: str) -> float:
        f = self.features.get(name)
        return f.value if f else 0.0

    def to_dict(self) -> dict:
        return {
            "signal_component": self.component,
            "anchor": iso(self.anchor),
            "onset": iso(self.onset), "onset_evidence": self.onset_evidence,
            "first_affected": self.first_affected, "first_affected_evidence": self.first_affected_evidence,
            "upstream": self.upstream, "downstream": self.downstream,
            "grouped_alerts": [{"alert_id": a.get("alert_id"), "component": a.get("component"), "name": a.get("name"),
                                "fired_at": a.get("fired_at"), "evidence": e} for a, e in self.grouped_alerts],
            "unrelated_alerts": [{"alert_id": a.get("alert_id"), "component": a.get("component"), "name": a.get("name"),
                                  "evidence": e} for a, e in self.unrelated_alerts],
            "ranked_changes": [c.to_dict() for c in self.changes[:8]],
            "features": {k: {"value": round(v.value, 3), "evidence": v.evidence, "detail": v.detail}
                         for k, v in sorted(self.features.items())},
            "sources_missing": self.sources_missing,
        }


# -------------------------------------------------------------- builders
def _node_of(graph: LineageGraph, name) -> str | None:
    return graph.resolve(str(name)) if name else None


def ingest_evidence(sit: Situation, ev: Evidence) -> None:
    """Fold one evidence item into the situation (idempotent per evidence id)."""
    g = sit.graph
    if ev.empty or ev.data is None:
        return
    if ev.tool == "search_logs":
        seen = {e["evidence"] + e["ts"] + e["message"][:40] for e in sit.error_events}
        for r in ev.data:
            lvl = str(r.get("level", "")).upper()
            if lvl not in ERROR_LEVELS and lvl not in {"WARNING", "WARN"}:
                continue
            ts = parse_ts(r.get("ts"))
            k = ev.id + str(iso(ts)) + str(r.get("message", ""))[:40]
            if ts is None or k in seen:
                continue
            seen.add(k)
            sit.error_events.append({"ts": iso(ts), "_ts": ts, "level": lvl, "component": r.get("component"),
                                     "node": _node_of(g, r.get("component")), "message": str(r.get("message", "")),
                                     "evidence": ev.id})
    elif ev.tool == "list_runs":
        known = {(e["run_id"], e["status"]) for e in sit.run_events}
        for r in ev.data:
            key = (r.get("run_id"), str(r.get("status", "")).lower())
            if key in known:
                continue
            known.add(key)
            sit.run_events.append({"run_id": r.get("run_id"), "status": str(r.get("status", "")).lower(),
                                   "ts": r.get("started_at"), "_ts": parse_ts(r.get("started_at")) or parse_ts(r.get("ended_at")),
                                   "component": r.get("component"), "node": _node_of(g, r.get("component")) or _node_of(g, r.get("pipeline")),
                                   "error": r.get("error"), "rows_in": r.get("rows_in"), "rows_out": r.get("rows_out"),
                                   "evidence": ev.id})
    elif ev.tool == "get_metrics":
        have = {(m.get("component"), m.get("metric")) for m, _ in sit.metric_series}
        for a in ev.data:
            if (a.get("component"), a.get("metric")) not in have:
                sit.metric_series.append((a, ev.id))
    elif ev.tool == "list_alerts":
        have = {a.get("alert_id") for a, _ in sit.grouped_alerts + sit.unrelated_alerts}
        closure = sit.closure()
        for a in ev.data:
            if a.get("alert_id") in have or a.get("alert_id") == sit.signal.get("alert_id"):
                continue
            node = _node_of(g, a.get("component"))
            ts = parse_ts(a.get("fired_at"))
            near = sit.anchor is None or ts is None or abs((ts - sit.anchor).total_seconds()) <= 24 * 3600
            (sit.grouped_alerts if (node in closure and near) else sit.unrelated_alerts).append((a, ev.id))
    elif ev.tool == "get_change":
        pass  # handled by rank_changes via data lookup
    elif ev.tool == "get_service_status":
        have = {(s.get("service"), s.get("started_at")) for s, _ in sit.status_events}
        for s in ev.data:
            if (s.get("service"), s.get("started_at")) not in have:
                sit.status_events.append((s, ev.id))
    elif ev.tool == "get_table_metadata":
        have = {(t, c.get("ts")) for t, c, _ in sit.schema_changes}
        for t, info in (ev.data or {}).items():
            for ch in info.get("schema_changes", []):
                if (t, ch.get("ts")) not in have:
                    sit.schema_changes.append((t, ch, ev.id))
    elif ev.tool == "profile_source_data":
        if not any(p.get("dataset") == ev.data.get("dataset") for p, _ in sit.source_profiles):
            sit.source_profiles.append((ev.data, ev.id))
    elif ev.tool == "search_past_incidents":
        for d in ev.data:
            if not any(p.get("incident_id") == d.get("incident_id") for p, _ in sit.past_matches):
                sit.past_matches.append((d, ev.id))
    elif ev.tool == "list_tickets":
        for t in ev.data:
            if not any(x.get("ticket_id") == t.get("ticket_id") for x, _ in sit.tickets):
                sit.tickets.append((t, ev.id))


def mark_noise(sit: Situation) -> None:
    """Baseline-noise suppression: a log signature (component + message template) that was
    already recurring early in the retrieved window is background noise, not a symptom."""
    evs = [e for e in sit.error_events if e.get("_ts")]
    if not evs:
        return
    start = min(e["_ts"] for e in evs)
    end = sit.anchor or max(e["_ts"] for e in evs)
    span = max((end - start).total_seconds(), 1.0)
    by_sig: dict[str, list[dict]] = defaultdict(list)
    for e in evs:
        by_sig[message_signature(e.get("component"), e["message"])].append(e)
    for sig, items in by_sig.items():
        first = min(i["_ts"] for i in items)
        days = {i["_ts"].date() for i in items}
        early = (first - start).total_seconds() / span < 0.35
        noise = len(items) >= 2 and early and len(days) >= 2 and (end - first) > timedelta(hours=20)
        for i in items:
            i["noise"] = noise
            i["signature"] = sig


HEALTHY_STATUS = {"operational", "ok", "healthy", "resolved_before", "normal", "available"}

# provider service name -> id prefixes platforms commonly use for assets on that service
SERVICE_ALIASES = [
    (r"cloud storage|\bgcs\b|object storage|\bs3\b|blob storage", {"gcs", "s3", "blob", "storage", "bucket", "adls"}),
    (r"bigquery", {"bq", "bigquery"}),
    (r"pub/?sub", {"pubsub", "ps", "topic"}),
    (r"dataflow|apache beam", {"dataflow", "df", "beam"}),
    (r"dataproc|emr|spark", {"dataproc", "spark", "emr"}),
    (r"composer|airflow|mwaa", {"composer", "airflow", "dag", "mwaa"}),
    (r"cloud run|app engine|cloud functions", {"run", "cloudrun", "gcf"}),
    (r"cloud sql|alloydb|spanner|\brds\b", {"cloudsql", "spanner", "alloydb", "rds"}),
    (r"kafka|confluent|kinesis|event hubs", {"kafka", "kinesis", "eventhub"}),
    (r"snowflake", {"sf", "snowflake"}),
    (r"gke|kubernetes|\beks\b|\baks\b", {"gke", "k8s", "eks", "aks"}),
]


def node_for_service(sit: Situation, service: str, region: str | None = None) -> str | None:
    """The platform asset (upstream of / at the signal) that runs on a provider service.
    Matched on node id/type/platform tokens of the service, or on common short names
    (e.g. 'Cloud Storage' -> gcs.*). The most upstream match wins."""
    low = service.lower()
    generic = {"api", "apis", "service", "services", "cloud", "global", "the", "and", "platform", "data", "status"}
    toks = {t for t in re.split(r"[^a-z0-9]+", low) if len(t) > 2 and t not in generic}
    squashed = re.sub(r"[^a-z0-9]", "", low.replace("cloud", "").replace("api", ""))
    prefixes = set().union(*[names for rx, names in SERVICE_ALIASES if re.search(rx, low)] or [set()])
    if not toks and not prefixes:
        return None
    words = [w for w in re.split(r"[^a-z0-9]+", low) if w]
    bigrams = {a + b for a, b in zip(words, words[1:]) if len(a + b) >= 7}
    region = re.sub(r"[^a-z0-9]", "", (region or "").lower())
    region = region if len(region) >= 5 and region not in ("global", "multiregion", "allregions") else ""
    cands = []
    for nid in sit.closure():
        n = sit.graph.node(nid) if nid in sit.graph.nodes else {}
        n = n if isinstance(n, dict) else {}
        # whole id segments (and type/platform words), never substrings across segments: "bq.ap.invoices" is not "api"
        segs = [s for s in re.split(r"[^a-z0-9]+", f"{nid} {n.get('type', '')} {n.get('platform', '')}".lower()) if s]
        joined = re.sub(r"[^a-z0-9]", "", nid.lower().split(".", 1)[-1])
        score = sum(1.0 for t in toks if t in segs or any(len(t) >= 4 and s.startswith(t) for s in segs))
        if len(squashed) >= 5 and squashed in joined:
            score += 2.0  # 'Quanta FX' -> quanta_fx
        # adjacent words written as one segment: 'Data Catalog' -> datacatalog
        score += 1.5 * sum(1 for b in bigrams if b in segs or b in joined)
        if region and region in re.sub(r"[^a-z0-9]", "", nid.lower()):
            score += 1.0  # the event's region names this asset (eu-west-1, europe-west3)
        if re.split(r"[./:]", nid.lower())[0] in prefixes:
            score += 1.5
        if score > 0:
            dist = sit.upstream.get(nid, 0 if nid == sit.component else 99)
            cands.append((score, dist, nid))
    return max(cands)[2] if cands else None


def _status_relevant(sit: Situation, s: dict) -> bool:
    """A provider event matters only if it plausibly touches this incident: its service runs a component
    in the affected lineage, or the in-scope failures mention the provider/service, or there is no
    lineage to tell. An outage of an unrelated vendor is context, not a cause."""
    if not sit.graph.nodes:
        return True
    if node_for_service(sit, str(s.get("service") or ""), s.get("region")):
        return True
    names = _ident_tokens(f"{s.get('service') or ''} {s.get('provider') or ''}")
    names |= {re.sub(r"[^a-z0-9]", "", str(s.get(k) or "").lower()) for k in ("service", "provider")}
    names = {n for n in names if len(n) >= 4 and n not in {"cloud", "service", "status", "global", "google", "rates"}}
    if not names:
        return False
    closure = sit.closure()
    texts = [e["message"] for e in sit.error_events if sit.in_scope(e.get("node"), e.get("component"), closure)]
    texts += [str(r.get("error") or "") for r in sit.run_events if sit.in_scope(r.get("node"), r.get("component"), closure)]
    blob = " ".join(texts).lower()
    squashed = re.sub(r"[^a-z0-9]", "", blob)
    return any(n in blob or n in squashed for n in names)


def overlapping_status_events(sit: Situation) -> list[tuple[dict, str]]:
    """Non-healthy, relevant provider/dependency status events whose window overlaps the incident
    (from 1 h before the onset to 30 min after the signal). Order-independent: sorted by start time."""
    onset = sit.onset or sit.anchor
    hi = (sit.anchor or onset) + timedelta(minutes=30) if (sit.anchor or onset) else None
    out = []
    for s, eid in sit.status_events:
        if str(s.get("status", "")).lower() in HEALTHY_STATUS:
            continue
        a, b = parse_ts(s.get("started_at")), parse_ts(s.get("ended_at"))
        if (onset is None or ((a is None or a <= hi) and (b is None or b >= onset - timedelta(hours=1)))) \
                and _status_relevant(sit, s):
            out.append((s, eid))
    out.sort(key=lambda x: (parse_ts(x[0].get("started_at")) is None, str(x[0].get("started_at")),
                            str(x[0].get("service")), str(x[0].get("region"))))
    return out


def compute_onset(sit: Situation) -> None:
    """Earliest abnormal event connected to the signal (earliest-onset criterion)."""
    mark_noise(sit)
    closure = set(sit.upstream) | ({sit.component} if sit.component else set())
    lo = sit.anchor - timedelta(hours=7 * 24) if sit.anchor else None
    hi = sit.anchor + timedelta(minutes=5) if sit.anchor else None
    cands: list[tuple[datetime, str | None, str, str]] = []  # ts, node, kind, evidence
    for e in sit.error_events:
        if e.get("noise") or not e["_ts"] or not sit.in_scope(e["node"], e.get("component"), closure):
            continue
        if lo is not None and not (lo <= e["_ts"] <= hi):
            continue
        if e["level"] in ERROR_LEVELS or (e["level"] in {"WARNING", "WARN"} and sit.anchor
                                          and e["_ts"] >= sit.anchor - timedelta(hours=48)):
            cands.append((e["_ts"], e["node"], "error log" if e["level"] in ERROR_LEVELS else "novel warning",
                          e["evidence"]))
    for r in sit.run_events:
        if r["status"] in FAILED_STATUSES and r["_ts"] and sit.in_scope(r["node"], r.get("component"), closure) \
                and (lo is None or lo <= r["_ts"] <= hi):
            cands.append((r["_ts"], r["node"], f"run {r['status']}", r["evidence"]))
    for m, eid in sit.metric_series:
        node = _node_of(sit.graph, m.get("component"))
        if m.get("anomalous") and not m.get("consistent_with_weekly_pattern") and m.get("onset_ts") \
                and sit.in_scope(node, m.get("component"), closure):
            ts = parse_ts(m.get("onset_ts"))
            if ts and (lo is None or lo <= ts <= hi):
                cands.append((ts, node, f"metric {m.get('metric')} anomaly", eid))
    for a, eid in sit.grouped_alerts:
        ts = parse_ts(a.get("fired_at"))
        node = _node_of(sit.graph, a.get("component"))
        if ts and node in closure and (lo is None or lo <= ts <= hi):
            cands.append((ts, node, "alert", eid))
    if not cands:
        sit.onset = sit.anchor
        sit.onset_evidence = [sit.signal_ev]
        sit.first_affected = sit.component
        sit.first_affected_evidence = [sit.signal_ev]
        return
    cands.sort(key=lambda c: c[0])
    t0 = cands[0][0]
    sit.onset = t0
    # among events within 15 minutes of the earliest, prefer the most upstream node
    early = [c for c in cands if (c[0] - t0) <= timedelta(minutes=15) and c[1]]
    if early:
        best = max(early, key=lambda c: (sit.upstream.get(c[1], -1), -c[0].timestamp()))
        sit.first_affected = best[1]
        sit.first_affected_evidence = sorted({c[3] for c in early if c[1] == best[1]})
    else:
        sit.first_affected = sit.component
        sit.first_affected_evidence = [sit.signal_ev]
    sit.onset_evidence = sorted({c[3] for c in cands if (c[0] - t0) <= timedelta(minutes=15)})


def collect_identifiers(sit: Situation, store: EvidenceStore) -> None:
    texts = [str(sit.signal.get("message", "")), str(sit.signal.get("component", "")), str(sit.signal.get("metric", ""))]
    closure = sit.closure()
    texts += [e["message"] + " " + str(e.get("component", "")) for e in sit.error_events
              if sit.in_scope(e.get("node"), e.get("component"), closure)]
    texts += [str(r.get("error") or "") for r in sit.run_events if r["status"] in FAILED_STATUSES
              and sit.in_scope(r.get("node"), r.get("component"), closure)]
    texts += [str(a.get("message", "")) + " " + str(a.get("component", "")) for a, _ in sit.grouped_alerts]
    texts += [str(t.get("text", "")) for t, _ in sit.tickets]
    for p, _ in sit.source_profiles:
        texts += [str(d) for d in p.get("deviations", [])]
    for t, ch, _ in sit.schema_changes:
        texts.append(f"{t} {' '.join(ch.get('added', []))} {' '.join(ch.get('removed', []))} {' '.join(ch.get('type_changed', []))}")
    if sit.first_affected:
        texts.append(sit.first_affected)
    ids = set()
    for t in texts:
        ids |= _ident_tokens(t)
    sit.identifiers = ids


def _effect_after_change(sit: Situation, cts: datetime | None, node: str | None, raw_component=None) -> float | None:
    """Hours from a change to the first abnormal event with a *new* signature on the change's
    component or downstream of it (None if no such event before the signal)."""
    if cts is None or sit.anchor is None or cts > sit.anchor:
        return None
    if node is None and not sit.in_scope(None, raw_component):
        return None  # a change on a service outside the lineage cannot claim effects inside it
    scope = None
    if node is not None:
        scope = set(sit.graph.downstream(node)) | {node}
        if not (scope & sit.closure()):
            return None
    before = {e.get("signature") for e in sit.error_events if e.get("_ts") and e["_ts"] < cts}
    first = None
    for e in sit.error_events:
        ts = e.get("_ts")
        if ts is None or ts < cts or ts > sit.anchor or e.get("noise"):
            continue
        if scope is not None and e.get("node") is not None and e["node"] not in scope:
            continue
        if e.get("signature") in before:
            continue
        if e["level"] not in ERROR_LEVELS and e["level"] not in {"WARNING", "WARN"}:
            continue
        if first is None or ts < first:
            first = ts
    for r in sit.run_events:
        ts = r.get("_ts")
        if r["status"] in FAILED_STATUSES and ts and cts <= ts <= sit.anchor and \
                (scope is None or r.get("node") is None or r["node"] in scope):
            if first is None or ts < first:
                first = ts
    # silent failures surface in metrics, not errors: a non-seasonal metric onset on/below the change counts too
    if scope is not None:
        for m, _ in sit.metric_series:
            if not m.get("anomalous") or m.get("consistent_with_weekly_pattern") or m.get("consistent_with_yearly_pattern"):
                continue
            mn = _node_of(sit.graph, m.get("component"))
            ts = parse_ts(m.get("onset_ts"))
            if mn in scope and ts and cts <= ts <= sit.anchor and (first is None or ts < first):
                first = ts
    if first is None:
        return None
    return (first - cts).total_seconds() / 3600


def rank_changes(sit: Situation, change_evidence: list[Evidence]) -> None:
    """MagmaScope-style deterministic change ranking: time proximity × lineage proximity × identifier overlap."""
    changes: dict[str, tuple[dict, str]] = {}
    for ev in change_evidence:
        if ev.empty or not ev.data:
            continue
        rows = [ev.data] if ev.tool == "get_change" else ev.data
        for c in rows:
            cid = str(c.get("change_id"))
            # prefer the full record (with diff) when available
            if cid not in changes or ("diff" in c and "diff" not in changes[cid][0]):
                changes[cid] = (c, ev.id if ev.tool == "get_change" or cid not in changes else changes[cid][1])
    if not changes:
        sit.changes = []
        return
    # component names are already accounted for by the lineage score; overlap should be about
    # columns, roles, parameters, endpoints… so node-name segments are excluded here
    node_tokens = set()
    for nid in sit.graph.nodes:
        node_tokens.add(nid.lower())
        node_tokens.update(p for p in re.split(r"[./:]", nid.lower()) if p)
    token_sets = {cid: (_ident_tokens(_changed_text(c)) | {f.lower() for f in c.get("files", []) or []}) - node_tokens
                  for cid, (c, _) in changes.items()}
    df = defaultdict(int)
    for ts in token_sets.values():
        for t in ts:
            df[t] += 1
    onset = sit.onset or sit.anchor
    fa = sit.first_affected or sit.component
    fa_up = sit.graph.upstream(fa) if fa else {}
    ranked = []
    for cid, (c, eid) in changes.items():
        cts = parse_ts(c.get("ts"))
        hours = (onset - cts).total_seconds() / 3600 if (onset and cts) else None
        if hours is None:
            t_score = 0.3
        elif hours < -0.25:
            t_score = 0.0  # after the onset: cannot be the cause (unless new failures follow it, below)
        else:
            t_score = math.exp(-max(hours, 0) / 36.0)
        node = _node_of(sit.graph, c.get("component"))
        if node is None:
            # try files / repo names against lineage repo_path/config_path
            for nid, n in sit.graph.nodes.items():
                paths = {str(n.get("repo_path", "")).lower(), str(n.get("config_path", "")).lower()} - {""}
                files = {("repo/" + str(f)).lower() for f in c.get("files", []) or []} | \
                        {("config/" + str(f)).lower() for f in c.get("files", []) or []} | \
                        {str(f).lower() for f in c.get("files", []) or []}
                if any(p.endswith(f) or f.endswith(p) for p in paths for f in files if f and p):
                    node = nid
                    break
        if node is not None and node in fa_up:
            l_score = 1.0 / (1 + 0.25 * fa_up[node])
        elif node is not None and node in sit.upstream:
            l_score = 0.7 / (1 + 0.25 * sit.upstream[node])
        elif node is not None and node in sit.downstream:
            l_score = 0.25
        elif node is None:
            # unmapped: neutral when naming cannot be mapped at all, weak when everything else maps
            l_score = 0.35 if (not c.get("component") or not sit._records_map_to_lineage()) else 0.15
        else:
            l_score = 0.1
        # effect-based timing: did *new* failure signatures appear on/downstream of this change soon after it?
        effect = _effect_after_change(sit, cts, node, c.get("component"))
        if effect is not None:
            e_score = math.exp(-max(effect, 0.0) / 12.0)
            if e_score > t_score:
                t_score = e_score
                if hours is not None and hours < 0:
                    hours = -effect  # report the lag between change and first new failure instead
        idents = sit.identifiers - node_tokens
        # the change's own component and repo name are lineage facts, not shared identifiers
        own = _ident_tokens(f"{c.get('component') or ''} {c.get('repo') or ''}")
        own |= {p for p in re.split(r"[./:]", str(c.get("component") or "").lower()) if p}
        own_names = {x for x in (_node_names(sit, node) if node else set()) | own if len(x) >= 4}
        idents = {t for t in idents - own if not any(t in nm for nm in own_names)}
        shared = sorted((token_sets[cid] - own) & idents)
        # substring matches (e.g. identifier 'cust_id' inside a longer changed token)
        if len(shared) < 8:
            for ident in idents:
                if len(ident) >= 6 and ident not in shared and any(ident in t for t in token_sets[cid]):
                    shared.append(ident)
        w = sum(1.0 / df.get(t, 1) for t in shared)
        o_score = 1 - math.exp(-0.8 * w)
        files = [str(f) for f in c.get("files", []) or []]
        prior = 0.15 if files and all(DOCS_RX.search(f) for f in files) else 1.0
        score = prior * (0.30 * t_score + 0.25 * l_score + 0.45 * o_score)
        if t_score == 0.0:
            score *= 0.2
        ranked.append(RankedChange(c, eid, score, t_score, l_score, o_score, prior, shared, node, hours,
                                   analyse_change(c)))
    _link_vehicles(sit, ranked)
    # ties: the origin commit beats the deploy/bump that shipped it; then earlier change; id last
    ranked.sort(key=lambda r: (-round(r.score, 6), 0 if getattr(r, "shipped_by", None) else 1,
                               1 if getattr(r, "ships", None) else 0, str(r.change.get("ts") or ""), r.change_id))
    sit.changes = ranked


_GENERIC_PATH_PARTS = {"repo", "src", "config", "configs", "lib", "libs", "app", "apps", "main", "jobs", "job",
                       "models", "dags", "services", "service", "pipelines", "pipeline", "init", "__init__", "py",
                       "yaml", "yml", "sql", "staging", "marts", "tests"}


def _node_names(sit: Situation, nid: str) -> set[str]:
    """Names a component is known by: the last id segment, its `name`, and distinctive repo/config path parts."""
    n = sit.graph.nodes.get(nid) if isinstance(sit.graph.nodes, dict) else None
    n = n if isinstance(n, dict) else {}
    names = {re.split(r"[./:]", nid)[-1].lower()}
    if n.get("name"):
        names.add(str(n["name"]).lower())
    for k in ("repo_path", "config_path"):
        for part in re.split(r"[/\\.]", str(n.get(k) or "").lower()):
            if part and part not in _GENERIC_PATH_PARTS:
                names.add(part)
    return names


def _link_vehicles(sit: Situation, ranked: list[RankedChange]) -> None:
    """Origin/vehicle linkage: a deploy or dependency bump of component X ships earlier commits
    made on X. The origin commit inherits the vehicle's timing and lineage proximity."""
    by_node: dict[str, list[RankedChange]] = defaultdict(list)
    for r in ranked:
        if r.node:
            by_node[r.node].append(r)
    for v in ranked:
        if v.type not in ("deploy", "dependency") or not v.node:
            continue
        vts = parse_ts(v.change.get("ts"))
        text = (_changed_text(v.change) + " " + str(v.change.get("summary", ""))).lower()
        for parent in sit.graph.up.get(v.node, ()):
            if not any(len(nm) >= 4 and nm in text for nm in _node_names(sit, parent)):
                continue
            for o in by_node.get(parent, []):
                ots = parse_ts(o.change.get("ts"))
                if o is v or not ots or not vts or not (vts - timedelta(days=14) <= ots <= vts):
                    continue
                o.time_score = max(o.time_score, v.time_score)
                o.lineage_score = max(o.lineage_score, v.lineage_score)
                o.shipped_by = v.change_id
                v.ships = o.change_id
                o.score = o.prior * (0.30 * o.time_score + 0.25 * o.lineage_score + 0.45 * o.overlap_score)
                if o.hours_before_onset is not None and v.hours_before_onset is not None:
                    o.hours_before_onset = max(o.hours_before_onset, v.hours_before_onset)


def compute_features(sit: Situation, available: dict[str, bool]) -> None:
    F = sit.features
    F.clear()
    closure = sit.closure()
    onset = sit.onset or sit.anchor
    lo = onset - timedelta(hours=1) if onset else None

    errs = [e for e in sit.error_events if e["level"] in ERROR_LEVELS and not e.get("noise")
            and sit.in_scope(e["node"], e.get("component"), closure)
            and (lo is None or (e["_ts"] and e["_ts"] >= lo))]
    F["error_logs"] = Fact(min(1.0, len(errs) / 3), sorted({e["evidence"] for e in errs}), f"{len(errs)} error-level log line(s)")
    # absence of errors only counts when there were logs to look at (missing data is not evidence)
    F["no_error_logs"] = Fact(1.0 if not errs and available.get("logs") else 0.0, F["error_logs"].evidence,
                              "" if available.get("logs") else "logs unavailable")

    fails = [r for r in sit.run_events if r["status"] in FAILED_STATUSES and sit.in_scope(r["node"], r.get("component"), closure)
             and (lo is None or (r["_ts"] and r["_ts"] >= lo - timedelta(hours=23)))]
    F["failed_runs"] = Fact(min(1.0, len(fails) / 2), sorted({r["evidence"] for r in fails}), f"{len(fails)} failed run(s)")

    anom = [(m, e) for m, e in sit.metric_series if m.get("anomalous") and not m.get("consistent_with_weekly_pattern")
            and not m.get("consistent_with_yearly_pattern")
            and sit.in_scope(_node_of(sit.graph, m.get("component")), m.get("component"), closure)]
    F["metric_anomaly"] = Fact(1.0 if anom else 0.0, sorted({e for _, e in anom}),
                               "; ".join(f"{m.get('component')}/{m.get('metric')} z={m.get('worst_z')}" for m, _ in anom[:4]))
    drops = [(m, e) for m, e in anom if VOLUME_RX.search(str(m.get("metric"))) and (m.get("worst_z") or 0) < 0]
    spikes = [(m, e) for m, e in anom if VOLUME_RX.search(str(m.get("metric"))) and (m.get("worst_z") or 0) > 0]
    F["volume_drop"] = Fact(1.0 if drops else 0.0, sorted({e for _, e in drops}))
    F["volume_spike"] = Fact(1.0 if spikes else 0.0, sorted({e for _, e in spikes}))
    seasonal = [(m, e) for m, e in sit.metric_series if m.get("anomalous") and m.get("consistent_with_weekly_pattern")]
    F["weekly_pattern_consistent"] = Fact(1.0 if seasonal and not anom else 0.0, sorted({e for _, e in seasonal}),
                                          "; ".join(f"{m.get('component')}/{m.get('metric')} same-weekday z={m.get('same_weekday_z')}"
                                                    for m, _ in seasonal[:4]))
    yearly = [(m, e) for m, e in sit.metric_series if m.get("anomalous") and m.get("consistent_with_yearly_pattern")
              and sit.in_scope(_node_of(sit.graph, m.get("component")), m.get("component"), closure)]
    # anomalies that have no earlier year to compare with are "unknown", not "unexplained": the feature is the share
    # of anomalous series that the yearly pattern explains, and 0 if any series *contradicts* it (had history, differed)
    contradicted = [m for m, _ in anom if m.get("yearly") and not m["yearly"]["consistent"]]
    yr_val = 0.0 if (contradicted or not yearly) else len(yearly) / (len(yearly) + len(anom))
    if yearly and not contradicted and anom:
        F["metric_anomaly"] = Fact(round(1.0 - yr_val, 3), F["metric_anomaly"].evidence, F["metric_anomaly"].detail
                                   + " (other anomalous series on the path follow the same-date pattern of earlier years)")
    F["yearly_pattern_consistent"] = Fact(round(yr_val, 3), sorted({e for _, e in yearly}),
                                          "; ".join(f"{m.get('component')}/{m.get('metric')} now x{m['yearly']['current_ratio']} of baseline; "
                                                    + ", ".join(f"{y['date'][:10]}: x{y['ratio']}" for y in m["yearly"]["years"])
                                                    for m, _ in yearly[:3]))
    # steady input growth on the affected path (e.g. +3 %/day for weeks): capacity eventually runs out
    grow = [(m, e) for m, e in sit.metric_series
            if VOLUME_RX.search(str(m.get("metric"))) and (m.get("trend_pct") or 0) >= 30
            and (m.get("rising_fraction") or 0) >= 0.6
            and sit.in_scope(_node_of(sit.graph, m.get("component")), m.get("component"), closure)]
    F["input_volume_growth"] = Fact(min(1.0, max((m["trend_pct"] for m, _ in grow), default=0) / 60), sorted({e for _, e in grow}),
                                    "; ".join(f"{m.get('component')}/{m.get('metric')} +{m.get('trend_pct')}% over the history "
                                              f"({int(100 * m.get('rising_fraction'))}% of steps rising)" for m, _ in grow[:3]))
    rec = [(m, e) for m, e in anom if m.get("recovered")]
    F["recovered"] = Fact(1.0 if anom and len(rec) == len(anom) else 0.0, sorted({e for _, e in rec}))

    dq_warn = [e for e in sit.error_events if e["level"] in {"WARNING", "WARN"} and not e.get("noise")
               and sit.in_scope(e["node"], e.get("component"), closure)
               and re.search(r"reconcil|mismatch|dq|quality|reject|quarantin|null|duplicate|unexpected|expect", e["message"], re.I)]
    silent = (anom or dq_warn) and not fails
    F["runs_succeeded_but_anomalous"] = Fact(1.0 if silent else 0.0,
                                             sorted({e for _, e in anom} | {w["evidence"] for w in dq_warn}) if silent else [])

    # change mechanisms (diffsem): strongest plausible change of each kind on the affected path
    for c in sit.changes:
        if c.time_score <= 0 or c.prior < 0.5 or not sit.in_scope(c.node, c.change.get("component"), closure):
            continue
        for m in c.mechanisms:
            key = "change_mech_" + m["mechanism"]
            val = min(1.0, c.score * 1.6) * min(1.0, 2 * c.time_score)
            if key not in F or val > F[key].value:
                F[key] = Fact(round(val, 3), [c.evidence_id], f"{c.change_id}: {m['detail']}")

    best = sit.changes[0] if sit.changes else None
    F["change_in_window"] = Fact(best.score if best and best.score >= 0.3 else 0.0, [best.evidence_id] if best else [],
                                 f"top change {best.change_id} score {best.score:.2f}" if best else "")
    F["no_changes_in_window"] = Fact(1.0 if not best or best.score < 0.25 else 0.0, [])
    for t in ("commit", "config", "infra", "iam", "deploy", "schema", "dependency", "feature_flag"):
        cs = [c for c in sit.changes if c.type == t and c.time_score > 0]
        c = cs[0] if cs else None
        F[f"change_{t}"] = Fact(c.score if c and c.score >= 0.25 else 0.0, [c.evidence_id] if c else [],
                                f"{c.change_id} score {c.score:.2f}" if c else "")
    def _ovv(c):
        return c.overlap_score * c.prior * min(1.0, 2 * c.time_score)
    ov = max((c for c in sit.changes if c.time_score > 0), key=_ovv, default=None)
    F["change_identifier_overlap"] = Fact(_ovv(ov) if ov else 0.0, [ov.evidence_id] if ov else [],
                                          f"{ov.change_id} shares {ov.overlap[:6]}" if ov else "")

    sc, breaking, details = [], False, []
    for t, ch, eid in sit.schema_changes:
        ts = parse_ts(ch.get("ts"))
        if ts is None or onset is None or (onset - timedelta(days=7) <= ts <= (sit.anchor or onset) + timedelta(hours=1)):
            sc.append(eid)
            # contract-breaking = columns removed/renamed or retyped; pure additions are compatible
            if ch.get("removed") or ch.get("type_changed"):
                breaking = True
            details.append(f"{t}: -{ch.get('removed')} +{ch.get('added')} ~{ch.get('type_changed')}")
    F["schema_change_detected"] = Fact((1.0 if breaking else 0.3) if sc else 0.0, sorted(set(sc)), "; ".join(details[:3]))

    st = [eid for _, eid in overlapping_status_events(sit)]
    F["status_event_overlap"] = Fact(1.0 if st else 0.0, sorted(set(st)))

    devs = [(p, e) for p, e in sit.source_profiles if p.get("deviations")]
    F["source_data_deviation"] = Fact(min(1.0, sum(len(p["deviations"]) for p, _ in devs) / 2), sorted({e for _, e in devs}))

    top_past = max((d.get("score", 0) for d, _ in sit.past_matches), default=0)
    F["past_incident_match"] = Fact(min(1.0, top_past / 6), sorted({e for _, e in sit.past_matches}))

    def _before_signal(c):
        ts = parse_ts(c.change.get("ts"))
        return ts is not None and (sit.anchor is None or ts <= sit.anchor)
    mon = [c for c in sit.changes if _before_signal(c) and
           any(MONITOR_RX.search(str(f)) for f in (c.change.get("files", []) or []) + [c.change.get("component", "")])]
    F["monitoring_config_changed"] = Fact(1.0 if mon else 0.0, [mon[0].evidence_id] if mon else [],
                                          f"{mon[0].change_id}" if mon else "")
    skipped = [r for r in sit.run_events if r["status"] == "skipped"]
    F["runs_skipped"] = Fact(1.0 if skipped else 0.0, sorted({r["evidence"] for r in skipped}))

    sit.sources_missing = [k for k, v in available.items() if not v and k not in ("signal",)]
