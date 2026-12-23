"""Deterministic, evidence-scoring reasoner.

It always runs, in both offline and LLM modes:
* offline mode: it *is* the diagnosis;
* LLM mode: it is the prior handed to the LLM investigator, and an independent check. Where
  the two agree, confidence goes up; where they disagree, it goes down (self-consistency).

Nothing here is keyed to a specific incident: hypotheses, patterns and feature weights come
from playbooks, and features are computed generically from evidence (see situation.py).
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from datetime import timedelta

from sentinel.analysis.situation import (ERROR_LEVELS, FAILED_STATUSES, RankedChange, Situation, _changed_text,
                                         node_for_service, overlapping_status_events)
from sentinel.config import AgentConfig
from sentinel.evidence import Evidence, EvidenceStore
from sentinel.playbooks import Hypothesis, PlaybookRegistry
from sentinel.timeutil import human_delta, iso, parse_ts

SOURCE_TYPE = {
    "search_logs": "logs", "list_runs": "run history", "get_metrics": "metrics", "list_changes": "change history",
    "get_change": "change history", "get_table_metadata": "table metadata", "profile_source_data": "source data",
    "query_source_data": "source data", "get_service_status": "provider status", "list_tickets": "tickets",
    "list_alerts": "alerts", "get_signal": "alerts", "read_file": "code/config", "grep_files": "code/config",
    "get_lineage": "lineage", "search_past_incidents": "past incidents", "list_files": "code/config",
}
GENERIC_FEATURES = {"error_logs", "failed_runs", "metric_anomaly", "volume_drop", "volume_spike",
                    "runs_succeeded_but_anomalous", "no_changes_in_window", "no_error_logs", "past_incident_match",
                    "change_in_window", "change_commit", "change_deploy", "change_config", "change_identifier_overlap"}
PATTERN_WEIGHT = {
    "search_logs": 1.0, "list_runs": 1.0, "get_signal": 0.9, "list_alerts": 0.7, "get_metrics": 0.5,
    "get_change": 0.6, "list_changes": 0.4, "profile_source_data": 0.9, "get_table_metadata": 0.0,
    "get_service_status": 0.9, "list_tickets": 0.5, "read_file": 0.3, "grep_files": 0.3,
    "query_source_data": 0.15, "get_lineage": 0.0, "search_past_incidents": 0.0, "list_files": 0.0,
}

_TIME_RX = re.compile(
    r"\b\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?)?(?:\s*(?:Z|UTC|GMT|[+-]\d{2}:?\d{2}))?\b"
    r"|\b(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)[a-z]*,?\s+(?:\d{1,2}\s+)?[A-Z][a-z]{2,8}\s+\d{1,2}?\s*\d{2}:\d{2}(?::\d{2})?\s*(?:UTC|GMT|Z)?(?:\s+\d{4})?"
    r"|\b\d{1,2}:\d{2}(?::\d{2})?\s*(?:UTC|GMT|Z)\b")
_GENERIC_PROBE = "[ERROR] RuntimeError: Exception raised: request failed with error; job failed. Traceback (most recent call last)"
_CATCH_ALL: dict[str, bool] = {}


def mask_times(text: str) -> str:
    """Replace date/time expressions with a neutral token (pattern matching only; evidence quotes stay verbatim)."""
    return _TIME_RX.sub("<time>", text or "")


def is_catch_all(p: re.Pattern) -> bool:
    """A support pattern that matches a generic error sentence says nothing about *which* failure this is."""
    if p.pattern not in _CATCH_ALL:
        _CATCH_ALL[p.pattern] = bool(p.search(_GENERIC_PROBE))
    return _CATCH_ALL[p.pattern]


# ------------------------------------------------------------------ text views


def matchable_text(ev: Evidence, sit: Situation) -> str:
    """The part of an evidence item that may support a hypothesis pattern.

    Healthy INFO log lines and successful runs are excluded (they mention table/column names
    all the time). Changes only count if they are plausible suspects (ranked, before onset).
    """
    if ev.empty:
        return ""
    if ev.tool == "search_logs":
        # only non-noise warning/error lines retrieved in this evidence item
        return "\n".join(f"[{e['level']}] {e.get('component')}: {e['message']}" for e in sit.error_events
                         if e["evidence"] == ev.id and not e.get("noise"))
    if ev.tool == "list_runs":
        return "\n".join(l for l in ev.content.splitlines()
                         if "status=success" not in l or "error=" in l)
    if ev.tool in ("get_change", "list_changes"):
        suspects = {c.change_id: c for c in sit.changes if c.time_score > 0 and c.score >= 0.3}
        rows = [ev.data] if ev.tool == "get_change" else (ev.data or [])
        texts = []
        for c in rows:
            if isinstance(c, dict) and str(c.get("change_id")) in suspects:
                texts.append(_changed_text(c) if "diff" in c else str(c.get("summary", "")))
        return "\n".join(texts)
    if ev.tool == "get_table_metadata":
        return "\n".join(l for l in ev.content.splitlines() if "SCHEMA CHANGE" in l)
    if ev.tool == "profile_source_data":
        return "\n".join(l for l in ev.content.splitlines() if l.startswith("DEVIATIONS") and "none detected" not in l)
    if ev.tool == "get_metrics":
        return "\n".join(l for l in ev.content.splitlines() if "ANOMALOUS" in l)
    return ev.content


# ------------------------------------------------------------------ results
@dataclass
class HypothesisResult:
    hyp: Hypothesis
    raw: float = 0.0
    score: float = 0.0
    status: str = "open"
    supporting: list[dict] = field(default_factory=list)
    refuting: list[dict] = field(default_factory=list)
    source_types: set[str] = field(default_factory=set)
    cause_component: str | None = None
    cause_label: str = ""
    change: RankedChange | None = None
    external: dict | None = None
    external_ev: str | None = None
    dataset: dict | None = None
    dataset_ev: str | None = None
    probes_run: int = 0
    probes_empty: int = 0
    coverage: float = 0.0
    kind_mismatch: bool = False

    @property
    def signature(self) -> tuple:
        return (self.cause_component,
                self.change.change_id if self.change else None,
                (self.external or {}).get("service"))

    @property
    def evidence_ids(self) -> list[str]:
        return sorted({s["evidence"] for s in self.supporting})

    def to_dict(self) -> dict:
        return {
            "id": self.hyp.key, "playbook": self.hyp.playbook_id, "statement": self.hyp.statement,
            "cause_kind": self.hyp.cause_kind, "status": self.status, "score": round(self.score, 3),
            "cause_component": self.cause_component,
            "change_id": self.change.change_id if self.change else None,
            "supporting": self.supporting, "refuting": self.refuting,
            "evidence_types": sorted(self.source_types),
        }


def _safe_summary(text, limit: int = 160) -> str:
    """Change summaries are untrusted: keep their descriptive lines, drop instruction-like lines."""
    from sentinel.security import scan_injection
    kept, dropped = [], 0
    for line in str(text).splitlines():
        if not line.strip():
            continue
        if scan_injection(line):
            dropped += 1
            continue
        kept.append(line.strip())
    out = " ".join(kept)[:limit]
    return out + (" [instruction-like text in this record omitted and flagged]" if dropped else "")


def _squash(raw: float, k: float = 3.2) -> float:
    return 1 - math.exp(-max(raw, 0.0) / k)


class EvidenceReasoner:
    def __init__(self, registry: PlaybookRegistry, config: AgentConfig):
        self.registry = registry
        self.config = config

    # ----------------------------------------------------------- triage
    def triage(self, sit: Situation, store: EvidenceStore) -> list[tuple[str, float]]:
        """Rank failure classes by how well their classify patterns match the early evidence."""
        corpus = []
        for ev in store.all():
            if ev.tool in ("get_signal", "list_alerts", "search_logs", "list_runs", "get_metrics", "list_tickets",
                           "get_service_status", "profile_source_data", "get_table_metadata"):
                corpus.append(matchable_text(ev, sit))
        text = "\n".join(corpus)
        scores = []
        for pb in self.registry.classes():
            hits = sum(1 for p in pb.classify_patterns if p.search(text))
            feat = 0.0
            for h in pb.hypotheses:
                feat = max(feat, sum(w * sit.feature(f) for f, w in h.features.items()))
            scores.append((pb.id, round(hits / max(1, len(pb.classify_patterns)) + 0.25 * feat, 3)))
        scores.sort(key=lambda x: (-x[1], x[0]))
        return scores

    # ----------------------------------------------------------- scoring
    def score_all(self, sit: Situation, store: EvidenceStore, probe_stats: dict[str, tuple[int, int]] | None = None
                  ) -> list[HypothesisResult]:
        texts = {ev.id: (ev, matchable_text(ev, sit)) for ev in store.all()}
        sit._fail_sigs = None  # evidence may have grown since the last scoring pass
        results = []
        for h in self.registry.all_hypotheses():
            r = self._score(h, sit, texts)
            if probe_stats and h.key in probe_stats:
                r.probes_run, r.probes_empty = probe_stats[h.key]
            results.append(r)
        # status assignment relative to competitors
        results.sort(key=lambda r: (-r.score, r.hyp.key))
        for r in results:
            if r.score >= 0.55 and len(r.source_types) >= 2 and len(r.supporting) >= 2:
                r.status = "supported"
            elif r.score < 0.15 or (r.refuting and sum(x.get("weight", 0) for x in r.refuting) >= r.raw):
                r.status = "refuted"
            else:
                r.status = "inconclusive"
        return results

    def _score(self, h: Hypothesis, sit: Situation, texts: dict[str, tuple[Evidence, str]]) -> HypothesisResult:
        r = HypothesisResult(hyp=h)
        raw = 0.0
        if getattr(self, "_masked_for", None) is not texts:
            # patterns are matched on text with dates/times masked, so "UTC" in a timestamp is not "a timezone bug"
            self._masked_for, self._masked = texts, {eid: mask_times(t) for eid, (_, t) in texts.items()}
        masked = self._masked
        # 0) locate the cause first: change-related evidence is judged per hypothesis
        self._locate(h, r, sit)
        change_text = _changed_text(r.change.change) if r.change and "diff" in r.change.change else \
            (str(r.change.change.get("summary", "")) if r.change else "")
        # 1) support patterns (class-specific evidence)
        pat_total = 0.0
        for p in h.support_patterns:
            best = None
            for eid, (ev, t) in texts.items():
                if ev.tool in ("get_change", "list_changes"):
                    continue
                w = PATTERN_WEIGHT.get(ev.tool, 0.3)
                if not t or w <= 0:
                    continue
                m = p.search(masked.get(eid, t))
                if not m:
                    continue
                if ev.injection_flags:
                    w *= 0.5
                if is_catch_all(p):
                    w *= 0.4  # matches any error text at all: barely discriminates between hypotheses
                lines = [l for l in t.splitlines() if p.search(mask_times(l))] or [m.group(0)]
                if ev.tool == "search_logs":
                    # error-level evidence outweighs warnings
                    err = [l for l in lines if re.match(r"\[(ERROR|CRITICAL|FATAL|SEVERE)\]", l)]
                    line = err[0] if err else lines[0]
                    w *= 1.0 if err else 0.6
                else:
                    line = lines[0]
                if best is None or w > best[0]:
                    best = (w, eid, ev, line)
            if best is None and r.change and change_text and p.search(change_text):
                line = next((l for l in change_text.splitlines() if p.search(l)), "")
                ev = texts.get(r.change.evidence_id, (None, ""))[0]
                if ev is not None:
                    # the mechanism appears in the very change this hypothesis blames
                    best = (1.0, r.change.evidence_id, ev, line)
            if best:
                pat_total += best[0]
                r.supporting.append({"evidence": best[1], "reason": f"matches /{p.pattern[:60]}/: "
                                                                     f"{best[3].strip()[:220]}", "weight": round(best[0], 2)})
                r.source_types.add(SOURCE_TYPE.get(best[2].tool, best[2].tool))
        P = min(2.2, 0.55 * pat_total)
        # 2) features — specific features count fully; generic ones are gated by specific evidence
        S = G = 0.0
        for f, w in h.features.items():
            if f.startswith("change_"):
                val, ev_ids, detail = self._change_feature(f, r)
            else:
                fact = sit.features.get(f)
                val, ev_ids, detail = (fact.value, fact.evidence[:3], fact.detail) if fact else (0.0, [], "")
            if val <= 0:
                continue
            if f in GENERIC_FEATURES:
                G += w * val
            else:
                S += w * val
            for eid in ev_ids:
                ev = texts.get(eid, (None, ""))[0]
                if ev is not None:
                    r.source_types.add(SOURCE_TYPE.get(ev.tool, ev.tool))
            if ev_ids:
                r.supporting.append({"evidence": ev_ids[0], "reason": f"feature {f}={val:.2f}"
                                     + (f" ({detail})" if detail else ""), "weight": round(w * val, 2),
                                     "all_evidence": ev_ids})
        # coverage: how many distinct failure signatures does this hypothesis explain?
        sigs = self._failure_signatures(sit, r.cause_component if h.cause_kind != "external" else None)
        cov = 0.0
        if sigs and h.support_patterns:
            hit = [s for s in sigs if any(p.search(mask_times(s[1])) for p in h.support_patterns if not is_catch_all(p))]
            cov = len(hit) / len(sigs)
            if hit:
                r.supporting.append({"evidence": hit[0][2], "reason": f"explains {len(hit)}/{len(sigs)} distinct failure "
                                                                      f"signature(s), e.g. {hit[0][1][:160]}",
                                     "weight": round(1.5 * cov, 2)})
        r.coverage = cov
        S += 1.5 * cov
        gate = min(1.0, 0.3 + 0.7 * min(1.0, (P + S) / 1.5))
        raw = P + S + G * gate
        # 3) refutation
        ref = 0.0
        for f, w in h.refute_features.items():
            fact = sit.features.get(f)
            if fact and fact.value > 0:
                ref += w * fact.value
                r.refuting.append({"evidence": (fact.evidence or [""])[0], "reason": f"feature {f}={fact.value:.2f}"
                                   + (f" ({fact.detail})" if fact.detail else ""), "weight": round(w * fact.value, 2)})
        for p in h.refute_patterns:
            for eid, (ev, t) in texts.items():
                if t and PATTERN_WEIGHT.get(ev.tool, 0) > 0.5 and p.search(t):
                    ref += 0.6
                    r.refuting.append({"evidence": eid, "reason": f"contradicting pattern /{p.pattern[:50]}/", "weight": 0.6})
                    break
        raw -= ref
        # 4) penalties when the hypothesised cause cannot be located
        if h.cause_kind == "change" and r.change is None:
            raw -= 1.2
            r.refuting.append({"evidence": "", "reason": "no plausible change of the required type before onset", "weight": 1.2})
        if r.kind_mismatch:
            raw -= 0.6
            r.refuting.append({"evidence": r.change.evidence_id,
                               "reason": f"{r.change.change_id} does something else ("
                                         + ", ".join(sorted(r.change.mech_names)) + "), not the mechanism this hypothesis needs",
                               "weight": 0.6})
        if h.cause_kind == "external" and r.external is None:
            raw -= 0.8
            r.refuting.append({"evidence": "", "reason": "no external status event overlaps the onset", "weight": 0.8})
        if h.cause_kind == "source_data" and r.dataset is None and sit.feature("volume_drop") == 0:
            raw -= 0.6
        # a hypothesis must explain the failures actually observed: when there are error signatures,
        # hypotheses that explain few of them are discounted (circumstantial evidence alone is not enough)
        if sigs and h.support_patterns and raw > 0:
            raw *= 0.55 + 0.45 * cov
        if self.registry.get(h.playbook_id) and self.registry.get(h.playbook_id).fallback:
            raw *= 0.85  # specific playbooks win ties against the generic fallback
        r.raw = raw
        r.score = _squash(raw)
        return r

    @staticmethod
    def _failure_signatures(sit: Situation, scope_node: str | None = None) -> list[tuple[str, str, str]]:
        """Distinct non-noise error signatures in the affected area since (onset - 1h)."""
        cache = getattr(sit, "_fail_sigs", None) or {}
        if scope_node in cache:
            return cache[scope_node]
        scope = (set(sit.graph.downstream(scope_node)) | {scope_node}) if scope_node in sit.graph.nodes else None
        closure = sit.closure()
        lo = (sit.onset or sit.anchor) - timedelta(hours=1) if (sit.onset or sit.anchor) else None
        seen: dict[str, tuple[str, str, str]] = {}
        for e in sit.error_events:
            if e["level"] not in ERROR_LEVELS or e.get("noise"):
                continue
            if not (e.get("node") in closure or e.get("node") is None):
                continue
            if scope is not None and e.get("node") is not None and e["node"] not in scope:
                continue
            if lo and e.get("_ts") and e["_ts"] < lo:
                continue
            # symptom checks (the monitor that raised the signal) restate the symptom; they are not failure mechanisms
            if e.get("node") in (None, sit.component) and sit.anchor and e.get("_ts") \
                    and abs((e["_ts"] - sit.anchor).total_seconds()) <= 900:
                continue
            if sit.signal.get("metric") and str(sit.signal.get("metric")).lower() in e["message"].lower():
                continue
            if re.search(r"(?i)(anomaly|threshold|check failed|below|above|outside band|expected)", e["message"]) \
                    and e.get("node") in (None, sit.component):
                continue
            sig = e.get("signature") or e["message"][:80]
            seen.setdefault(sig, (sig, e["message"], e["evidence"]))
        for r in sit.run_events:
            if r["status"] in FAILED_STATUSES and r.get("error") and (scope is None or r.get("node") is None or r["node"] in scope):
                sig = f"run|{str(r['error'])[:60]}"
                seen.setdefault(sig, (sig, str(r["error"]), r["evidence"]))
        out = list(seen.values())
        cache[scope_node] = out
        sit._fail_sigs = cache
        return out

    @staticmethod
    def _change_feature(f: str, r: HypothesisResult) -> tuple[float, list[str], str]:
        """Change features are evaluated on the change this hypothesis blames, not globally."""
        c = r.change
        if c is None:
            return 0.0, [], ""
        if f == "change_identifier_overlap":
            val = c.overlap_score * c.prior * min(1.0, 2 * c.time_score)
            return val, [c.evidence_id], f"{c.change_id} shares {', '.join(c.overlap[:5])}"
        if f == "change_in_window":
            return c.score, [c.evidence_id], f"{c.change_id} rank score {c.score:.2f}"
        if f.startswith("change_mech_"):
            mech = f[len("change_mech_"):]
            m = next((x for x in c.mechanisms if x["mechanism"] == mech), None)
            if m is None:
                return 0.0, [], ""
            return (min(1.0, c.score * 1.6) * min(1.0, 2 * c.time_score), [c.evidence_id],
                    f"{c.change_id}: {m['detail']}")
        t = f[len("change_"):]
        if c.type == t:
            return c.score, [c.evidence_id], f"{c.type} {c.change_id} rank score {c.score:.2f}"
        return 0.0, [], ""

    def _locate(self, h: Hypothesis, r: HypothesisResult, sit: Situation) -> None:
        if h.cause_kind == "change":
            types = set(h.change_types)
            cands = [c for c in sit.changes if c.time_score > 0 and (not types or c.type in types) and c.prior >= 0.5]
            if h.change_file_patterns:
                def touches(c) -> bool:
                    files = [str(f) for f in c.change.get("files", []) or []]
                    return not files or any(p.search(f) for p in h.change_file_patterns for f in files)
                cands = [c for c in cands if touches(c)]
            if h.required_mechanisms:
                cands = [c for c in cands if set(h.required_mechanisms) & c.mech_names and c.lineage_score >= 0.3]
            if cands:
                order = {id(c): i for i, c in enumerate(sit.changes)}  # deterministic tie-break (see rank_changes)
                # a change whose *kind* is what this hypothesis describes (e.g. capacity lowered, credential
                # rotated) is preferred over a better-correlated change of the wrong kind
                wanted = {f[len("change_mech_"):] for f in h.features if f.startswith("change_mech_")}

                def fit(c):
                    return c.score + (0.3 if wanted & c.mech_names else 0.0)
                # a plausible change (in time, on the affected path) whose kind is what this hypothesis describes is
                # preferred over a better-correlated change of the wrong kind
                kind_match = [c for c in cands if wanted & c.mech_names and c.time_score > 0 and c.score >= 0.25
                              and c.lineage_score >= 0.3]
                pool = kind_match or cands
                best = min(pool, key=lambda c: (-round(fit(c), 6), -round(c.overlap_score, 6), order.get(id(c), 0)))
                if best.score >= 0.2:
                    r.change = best
                    # the hypothesis names a mechanism, and the blamed change demonstrably does something else
                    r.kind_mismatch = bool(wanted and best.mechanisms and not (wanted & best.mech_names)
                                           and not kind_match)
                    r.cause_component = best.node or str(best.change.get("component") or "")
                    r.cause_label = f"{best.type} change {best.change_id}"
                    r.source_types.add("change history")
        elif h.cause_kind == "external":
            fact = sit.features.get("status_event_overlap")
            if fact and fact.value > 0:
                # several events can overlap: prefer one whose service runs a component in the affected
                # lineage (the most upstream), then the one that started closest to the onset
                onset = sit.onset or sit.anchor

                def rank(item):
                    s = item[0]
                    node = self._node_for_service(sit, str(s.get("service") or ""), s.get("region"))
                    a = parse_ts(s.get("started_at"))
                    gap = abs((a - onset).total_seconds()) if (a and onset) else 1e12
                    return (node is None, -(sit.upstream.get(node, 0) if node else 0), gap)
                ov = sorted(overlapping_status_events(sit), key=rank)
                if ov:
                    r.external, r.external_ev = ov[0]
            if r.external:
                provider = f"{r.external.get('provider') or 'provider'}:{r.external.get('service')}" \
                           f"{('/' + str(r.external.get('region'))) if r.external.get('region') else ''}"
                node = self._node_for_service(sit, str(r.external.get("service") or ""), r.external.get("region"))
                r.cause_component = node or provider
                r.cause_label = f"{provider} {r.external.get('status')}" + (f" (affects {node})" if node else "")
                r.source_types.add("provider status")
        elif h.cause_kind == "source_data":
            devs = [(p, e) for p, e in sit.source_profiles if p.get("deviations")]
            if devs:
                # the dataset with the most deviations, then by name: independent of file order
                r.dataset, r.dataset_ev = sorted(devs, key=lambda x: (-len(x[0]["deviations"]),
                                                                      str(x[0].get("dataset"))))[0]
                node = self._node_for_dataset(sit, str(r.dataset.get("dataset", "")))
                r.cause_component = self._delivering_source(sit, node) if node else self._most_upstream_source(sit)
                r.cause_label = f"source dataset {r.dataset.get('dataset')}"
                r.source_types.add("source data")
            else:
                r.cause_component = self._most_upstream_source(sit)
                r.cause_label = "source delivery"
        else:
            asset = self._node_for_asset(sit, h)
            r.cause_component = asset or sit.first_affected or sit.component
            r.cause_label = f"{'asset' if asset else 'internal fault in'} {r.cause_component}"
        if h.cause_kind == "external" and r.external is None and not r.cause_component:
            # an external dependency failing with no status page entry: locate it at the first component that
            # observably failed while calling it (the caller), which is where a human starts
            r.cause_component = sit.first_affected or sit.component
            r.cause_label = f"external dependency of {r.cause_component} (no provider status event)"
        if h.cause_kind == "external" and r.external is not None and h.cause_asset_patterns:
            asset = self._node_for_asset(sit, h)
            if asset and not self._node_for_service(sit, str(r.external.get("service") or "")):
                r.cause_component = asset  # e.g. the vendor API node whose provider announced the change

    @staticmethod
    def _node_for_asset(sit: Situation, h: Hypothesis) -> str | None:
        """For causes that are assets (a certificate, a credential, a vendor API): the matching lineage node
        on the affected path, most upstream first."""
        if not h.cause_asset_patterns:
            return None
        best = None
        for nid in sit.upstream.keys() | ({sit.component} if sit.component else set()):
            n = sit.graph.node(nid) if nid in sit.graph.nodes else {}
            n = n if isinstance(n, dict) else {}
            blob = f"{nid} {n.get('type', '')} {n.get('description', '')}"
            if any(p.search(blob) for p in h.cause_asset_patterns):
                key = (sit.upstream.get(nid, 0), nid)
                if best is None or key > best[0]:
                    best = (key, nid)
        return best[1] if best else None

    @staticmethod
    def _node_for_dataset(sit: Situation, dataset: str) -> str | None:
        """The lineage node a source-data sample belongs to. Scored, not first-match, so the answer does not
        depend on node order: the full dataset name in the id beats the name in the description or path, which
        beats a shared long token. Ties prefer source-type nodes, then roots, then nodes upstream of the alert."""
        stem = re.sub(r"\.(csv|tsv|json|jsonl|parquet)$", "", dataset.split("/")[-1]).lower()
        stem = re.sub(r"\.baseline$", "", stem)
        if not stem:
            return None
        toks = [t for t in re.split(r"[^a-z0-9]+", stem) if len(t) > 4]
        best = None
        for nid, n in sit.graph.nodes.items():
            n = n if isinstance(n, dict) else {}
            idl = nid.lower()
            other = " ".join(str(n.get(k, "")) for k in ("description", "name", "repo_path", "config_path", "path")).lower()
            if stem in idl:
                m = 3
            elif stem in other:
                m = 2
            elif toks and any(t in idl for t in toks):
                m = 1
            else:
                continue
            key = (m, str(n.get("type", "")).lower() == "source", not sit.graph.up.get(nid),
                   sit.upstream.get(nid, -1), nid)
            if best is None or key > best[0]:
                best = (key, nid)
        return best[1] if best else None

    @staticmethod
    def _node_for_service(sit: Situation, service: str, region: str | None = None) -> str | None:
        """The platform asset (upstream of / at the signal) that runs on the degraded provider service.
        Matched on node type/name tokens of the service (e.g. 'Cloud Pub/Sub' -> pubsub.*); earliest-failing wins."""
        return node_for_service(sit, service, region)

    @staticmethod
    def _delivering_source(sit: Situation, node: str) -> str:
        """A dataset sample usually belongs to a landing/ingest node; out-of-contract data was produced by the
        source that delivers it. Walk up (at most 3 hops) to a node typed as a source, if there is one."""
        n = sit.graph.node(node) if node in sit.graph.nodes else {}
        if isinstance(n, dict) and str(n.get("type", "")).lower() in ("source", "external", "vendor", "partner"):
            return node
        frontier, seen = [node], {node}
        for _ in range(3):
            nxt = []
            for x in frontier:
                for u in sorted(sit.graph.up.get(x, [])):
                    if u in seen:
                        continue
                    seen.add(u)
                    un = sit.graph.node(u) if u in sit.graph.nodes else {}
                    if isinstance(un, dict) and str(un.get("type", "")).lower() in ("source", "external", "vendor", "partner"):
                        return u
                    nxt.append(u)
            frontier = nxt
        return node

    @staticmethod
    def _most_upstream_source(sit: Situation) -> str | None:
        fa = sit.first_affected or sit.component
        if not fa:
            return None
        srcs = sit.graph.sources_of(fa)
        return srcs[0] if srcs else fa

    # ------------------------------------------------------- detection
    def detect(self, sit: Situation) -> dict:
        f = sit.feature
        real = (0.35 * f("error_logs") + 0.30 * f("failed_runs") + 0.30 * f("metric_anomaly")
                + 0.20 * f("runs_succeeded_but_anomalous") + 0.25 * f("source_data_deviation")
                + 0.20 * f("status_event_overlap") + 0.10 * min(1.0, len(sit.grouped_alerts) / 2)
                + 0.10 * min(1.0, len(sit.tickets)))
        runs_seen = 0.0 if "runs" in sit.sources_missing else 1.0
        false = (0.45 * max(f("weekly_pattern_consistent"), f("yearly_pattern_consistent")) + 0.20 * f("no_error_logs") + 0.15 * runs_seen * (1 - f("failed_runs"))
                 + 0.15 * f("runs_skipped") * (1 - f("failed_runs")) + 0.20 * f("recovered")
                 + 0.20 * f("monitoring_config_changed") * f("no_error_logs"))
        reasons_real = [k for k in ("error_logs", "failed_runs", "metric_anomaly", "runs_succeeded_but_anomalous",
                                    "source_data_deviation", "status_event_overlap") if f(k) > 0]
        reasons_false = [k for k in ("weekly_pattern_consistent", "yearly_pattern_consistent", "no_error_logs", "runs_skipped", "recovered",
                                     "monitoring_config_changed") if f(k) > 0]
        if real >= false + 0.10:
            verdict = "incident"
        elif (false >= real + 0.15 and f("error_logs") == 0 and f("failed_runs") == 0
              # "nothing looks wrong" is not enough: require a positive, evidence-backed sign of expected behaviour
              and any(f(k) > 0 and sit.features[k].evidence
                      for k in ("weekly_pattern_consistent", "yearly_pattern_consistent", "runs_skipped", "recovered",
                                "monitoring_config_changed"))):
            verdict = "false_alarm"
        else:
            verdict = "uncertain"
        ev = sorted({e for k in reasons_real + reasons_false for e in sit.features[k].evidence})
        return {"verdict": verdict, "real_score": round(real, 3), "false_alarm_score": round(false, 3),
                "signals_for_incident": [{"feature": k, "detail": sit.features[k].detail, "evidence": sit.features[k].evidence}
                                         for k in reasons_real],
                "signals_for_false_alarm": [{"feature": k, "detail": sit.features[k].detail, "evidence": sit.features[k].evidence}
                                            for k in reasons_false],
                "evidence": ev}

    def severity(self, sit: Situation, verdict: str, cause_component: str | None) -> dict:
        g = sit.graph
        sig = sit.signal
        factors, ev = [], [sit.signal_ev] + sit.lineage_ev[:1]
        affected = {sit.component} if sit.component else set()
        for base in {cause_component, sit.first_affected, sit.component} - {None}:
            if base in g.nodes:
                affected |= set(g.downstream(base))
        tiers = [str(g.node(n).get("criticality", "")).lower() for n in affected]
        tier_pts = 3 if "tier1" in tiers else 2 if "tier2" in tiers else 1
        factors.append(f"highest criticality among affected assets: {'tier1' if tier_pts == 3 else 'tier2' if tier_pts == 2 else 'tier3/unknown'}")
        pts = float(tier_pts)
        # SLA breach
        breach = False
        try:
            val, thr = float(sig.get("value")), float(sig.get("threshold"))
            name = (str(sig.get("metric", "")) + str(sig.get("name", ""))).lower()
            lower_is_bad = any(k in name for k in ("count", "rows", "volume", "completeness", "records"))
            breach = val < thr if lower_is_bad else val > thr
            if breach:
                factors.append(f"signal breaches threshold ({sig.get('metric') or sig.get('name')}={val:g} vs {thr:g})")
        except (TypeError, ValueError):
            pass
        node = g.node(sit.component) if sit.component else {}
        sla = (node.get("sla") or {}).get("freshness_minutes") if isinstance(node.get("sla"), dict) else None
        if sla and "fresh" in str(sig.get("metric", "")) + str(sig.get("name", "")):
            try:
                if float(sig.get("value")) > float(sla):
                    breach = True
                    factors.append(f"freshness SLA of {sla} min breached")
            except (TypeError, ValueError):
                pass
        if breach:
            pts += 1
        if sit.feature("runs_succeeded_but_anomalous") > 0:
            pts += 1
            factors.append("silent data-correctness impact: jobs report success while data is wrong/incomplete")
        consumers = set()
        for n in affected:
            consumers |= set(map(str, g.node(n).get("consumers", []) or []))
        spread = len(affected - {sit.component}) + len(sit.grouped_alerts)
        if spread >= 3 or len(consumers) >= 3:
            pts += 0.5
            factors.append(f"downstream spread: {len(affected)} affected asset(s), {len(sit.grouped_alerts)} related alert(s), "
                           f"consumers: {', '.join(sorted(consumers)[:6]) or 'n/a'}")
        if verdict == "false_alarm":
            level, pts = "SEV4", min(pts, 1.0)
            factors.append("assessed as false alarm — no business impact expected")
        else:
            level = "SEV1" if pts >= 5 else "SEV2" if pts >= 3.5 else "SEV3" if pts >= 2 else "SEV4"
        return {"level": level, "score": pts, "factors": factors, "affected_assets": sorted(affected),
                "consumers": sorted(consumers), "sla_breached": breach, "evidence": ev}

    # ------------------------------------------------------ confidence
    def confidence(self, ranked: list[HypothesisResult], sit: Situation, store: EvidenceStore) -> dict:
        if not ranked:
            return {"score": 0.05, "factors": {}, "explanation": "no hypotheses"}
        top = ranked[0]
        rival = next((r for r in ranked[1:] if r.signature != top.signature and r.score > 0), None)
        margin = top.score - (rival.score if rival else 0.0)
        key_sources = ["logs", "changes", "metrics", "runs", "lineage"]
        avail = sum(1 for k in key_sources if k not in sit.sources_missing) / len(key_sources)
        diversity = min(1.0, len(top.source_types) / 3)
        sufficiency = 0.5 * avail + 0.5 * diversity
        # explanatory depth: an 'internal' cause without an identified trigger (change / external event /
        # source data) says *what* failed but not *why* — that caps confidence (symptom vs cause separation)
        if not top.cause_component:
            located = 0.6
        elif top.hyp.cause_kind == "internal":
            located = 0.65
        else:
            located = 1.0
        score = top.score * (0.55 + 0.45 * min(1.0, margin / 0.35)) * (0.55 + 0.45 * sufficiency) * located
        score = max(0.03, min(0.97, score))
        return {
            "score": round(score, 3),
            "factors": {"hypothesis_support": round(top.score, 3), "margin_over_rival": round(margin, 3),
                        "rival": rival.hyp.key if rival else None, "evidence_sufficiency": round(sufficiency, 3),
                        "independent_evidence_types": sorted(top.source_types), "cause_located": bool(top.cause_component)},
            "explanation": (f"support {top.score:.2f} for '{top.hyp.key}', margin {margin:.2f} over "
                            f"{rival.hyp.key if rival else 'no rival'}, {len(top.source_types)} independent evidence type(s), "
                            f"{int(avail * 100)}% of key data sources available"),
        }

    # -------------------------------------------------------- timeline
    def timeline(self, sit: Situation, top: HypothesisResult | None) -> list[dict]:
        items: list[dict] = []
        onset = sit.onset or sit.anchor
        for c in sit.changes[:6]:
            if c.time_score > 0 or (top and top.change is c):
                items.append({"ts": c.change.get("ts"), "kind": "change",
                              "text": f"{c.type} {c.change_id} on {c.change.get('component')}: {str(c.change.get('summary', ''))[:140]}",
                              "evidence": [c.evidence_id], "suspect": bool(top and top.change is c)})
        for s, eid in sit.status_events:
            items.append({"ts": s.get("started_at"), "kind": "provider_status",
                          "text": f"{s.get('service')} [{s.get('region', '')}] {s.get('status')}: {str(s.get('description', ''))[:140]}",
                          "evidence": [eid]})
        firsts: dict[str, dict] = {}
        for e in sorted(sit.error_events, key=lambda e: e["_ts"]):
            if e["level"] not in ERROR_LEVELS or e.get("noise"):
                continue
            k = str(e.get("node") or e.get("component"))
            if k not in firsts:
                firsts[k] = e
        for k, e in firsts.items():
            items.append({"ts": e["ts"], "kind": "first_error", "text": f"first error on {e.get('component')}: {e['message'][:160]}",
                          "evidence": [e["evidence"]]})
        seen_runs = set()
        for r in sorted([r for r in sit.run_events if r["status"] in FAILED_STATUSES and r["_ts"]], key=lambda r: r["_ts"]):
            k = r.get("node") or r.get("component")
            if k in seen_runs:
                continue
            seen_runs.add(k)
            items.append({"ts": iso(r["_ts"]), "kind": "run_failed",
                          "text": f"run {r['run_id']} on {r.get('component')} {r['status']}: {str(r.get('error') or '')[:120]}",
                          "evidence": [r["evidence"]]})
        for m, eid in sit.metric_series:
            if m.get("anomalous") and m.get("onset_ts"):
                items.append({"ts": m.get("onset_ts"), "kind": "metric_anomaly",
                              "text": f"{m.get('component')}/{m.get('metric')} anomalous (z={m.get('worst_z')}, "
                                      f"{m.get('pct_change_vs_baseline')}% vs baseline"
                              + ("; matches weekly pattern" if m.get("consistent_with_weekly_pattern") else "") + ")",
                              "evidence": [eid]})
        for a, eid in sit.grouped_alerts:
            items.append({"ts": a.get("fired_at"), "kind": "alert", "text": f"alert {a.get('name')} on {a.get('component')}",
                          "evidence": [eid]})
        for t, eid in sit.tickets:
            items.append({"ts": t.get("ts"), "kind": "ticket", "text": f"ticket {t.get('ticket_id')} from {t.get('reporter')}",
                          "evidence": [eid]})
        items.append({"ts": sit.signal.get("fired_at"), "kind": "signal",
                      "text": f"SIGNAL {sit.signal.get('name')} on {sit.signal.get('component')}: {str(sit.signal.get('message', ''))[:140]}",
                      "evidence": [sit.signal_ev]})
        for it in items:
            t = parse_ts(it["ts"])
            it["_t"] = t
            it["relative_to_onset"] = human_delta((t - onset).total_seconds() / 60) if (t and onset) else None
            it["ts"] = iso(t) if t else it["ts"]
        items.sort(key=lambda x: (x["_t"] is None, x["_t"] or onset))
        for it in items:
            it.pop("_t", None)
        return items

    # --------------------------------------------------- causal chain
    def causal_chain(self, sit: Situation, top: HypothesisResult, lineage_ev: str | None) -> list[dict]:
        """Root cause -> first failure -> propagation -> symptom; every step cites evidence."""
        chain = []
        h = top.hyp
        if top.change:
            c = top.change
            from sentinel.analysis.situation import _effect_after_change
            lag = _effect_after_change(sit, parse_ts(c.change.get("ts")), c.node)
            if lag is not None and (c.hours_before_onset is None or c.hours_before_onset < 0):
                hb = f"first new failure signature {human_delta(lag * 60)} after this change"
            elif c.hours_before_onset is not None:
                hb = f"{human_delta(c.hours_before_onset * 60)} before onset"
            else:
                hb = "time unknown"
            chain.append({"role": "root_cause", "component": top.cause_component, "ts": c.change.get("ts"),
                          "claim": f"{c.type} change {c.change_id} on {c.change.get('component')} ({hb}): "
                                   f"{_safe_summary(c.change.get('summary', ''))}"
                                   + (f" (shipped by {c.shipped_by})" if getattr(c, "shipped_by", None) else "")
                                   + (f" — touches identifiers seen in failure evidence: {', '.join(c.overlap[:5])}" if c.overlap else ""),
                          "evidence": [c.evidence_id]})
        elif top.external:
            s = top.external
            chain.append({"role": "root_cause", "component": top.cause_component, "ts": s.get("started_at"),
                          "claim": f"{s.get('service')} ({s.get('region', '')}) reported '{s.get('status')}' from {s.get('started_at')}: "
                                   f"{str(s.get('description', ''))[:160]}", "evidence": [top.external_ev]})
        elif top.dataset:
            d = top.dataset
            chain.append({"role": "root_cause", "component": top.cause_component, "ts": None,
                          "claim": f"Source data {d.get('dataset')} deviates from its expected profile: "
                                   f"{'; '.join(d.get('deviations', [])[:3])}", "evidence": [top.dataset_ev]})
        else:
            chain.append({"role": "root_cause", "component": top.cause_component, "ts": iso(sit.onset),
                          "claim": f"{h.statement} (cause not further localisable from available evidence)",
                          "evidence": sit.first_affected_evidence[:2]})
        # first failure
        fa = sit.first_affected
        lo = (sit.onset - timedelta(minutes=5)) if sit.onset else None
        at_fa = [e for e in sorted(sit.error_events, key=lambda e: e["_ts"])
                 if not e.get("noise") and e.get("node") == fa and (lo is None or e["_ts"] >= lo)]
        benign = re.compile(r"(?i)deprecat|benign|\bnoise\b|slow (query|insert)")
        first_err = (next((e for e in at_fa if any(p.search(e["message"]) for p in h.support_patterns)), None)
                     or next((e for e in at_fa if e["level"] in ERROR_LEVELS), None)
                     or next((e for e in at_fa if not benign.search(e["message"])), None))
        if first_err is None:
            first_err = next((e for e in sorted(sit.error_events, key=lambda e: e["_ts"])
                              if e["level"] in ERROR_LEVELS and not e.get("noise") and sit.onset and e["_ts"] >= sit.onset - timedelta(minutes=5)), None)
        if first_err is not None and fa and first_err.get("node") != fa and sit.first_affected_evidence:
            first_err = None  # prefer the first affected node's own evidence over an event elsewhere
        if first_err:
            chain.append({"role": "first_failure", "component": first_err.get("node") or first_err.get("component") or fa,
                          "ts": first_err["ts"],
                          "claim": f"First failure at {first_err.get('component')}: {first_err['message'][:200]}",
                          "evidence": [first_err["evidence"]]})
        elif fa and sit.first_affected_evidence:
            chain.append({"role": "first_failure", "component": fa, "ts": iso(sit.onset),
                          "claim": f"Earliest abnormal behaviour observed at {fa} (onset {iso(sit.onset)})",
                          "evidence": sit.first_affected_evidence[:2]})
        # propagation along lineage
        if fa and sit.component and fa != sit.component:
            path = sit.graph.path(fa, sit.component)
            if len(path) > 2 and lineage_ev:
                chain.append({"role": "propagation", "component": " → ".join(path), "ts": None,
                              "claim": f"Impact propagates downstream along lineage: {' → '.join(path)}", "evidence": [lineage_ev]})
            # alerts on the propagation path, or on consumers of the symptom (not side branches)
            on_path = set(path[1:-1]) | (set(sit.graph.downstream(sit.component)) if sit.component in sit.graph.nodes else set())
            rel = [(a, eid) for a, eid in sit.grouped_alerts
                   if a.get("component") in on_path and a.get("component") not in (sit.component, top.cause_component)
                   and (not sit.onset or not parse_ts(a.get("fired_at")) or parse_ts(a.get("fired_at")) >= sit.onset)]
            for a, eid in rel[:3]:
                chain.append({"role": "propagation", "component": a.get("component"), "ts": a.get("fired_at"),
                              "claim": f"Related alert {a.get('name')} on {a.get('component')}", "evidence": [eid]})
        chain.append({"role": "symptom", "component": sit.component or sit.signal.get("component"),
                      "ts": sit.signal.get("fired_at"),
                      "claim": f"Observed symptom (the signal): {str(sit.signal.get('message', sit.signal.get('name')))[:200]}",
                      "evidence": [sit.signal_ev]})
        for i, step in enumerate(chain, 1):
            step["step"] = i
        return chain
