"""The investigation pipeline:

    Observe -> Detect -> Investigate <-> Diagnose (loop-backs recorded) -> Recommend
            -> Approval package -> STOP at the human gate.

The pipeline is deterministic given a bundle and a config. In LLM mode the LLM investigator
runs inside the Investigate/Diagnose loop, and its conclusions are grounded, merged and
cross-checked against the deterministic reasoner.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sentinel import __version__, resources
from sentinel.analysis.lineage import LineageGraph
from sentinel.analysis.situation import (Situation, collect_identifiers, compute_features, compute_onset,
                                         ingest_evidence, rank_changes)
from sentinel.bundle import Bundle
from sentinel.config import AgentConfig
from sentinel.evidence import EvidenceStore
from sentinel.grounding import collect_cited, verify_diagnosis
from sentinel.playbooks import PlaybookRegistry
from sentinel.reasoning.engine import EvidenceReasoner, HypothesisResult
from sentinel.remediation import NOT_APPLIED, recommend
from sentinel.security import Redactor
from sentinel.timeutil import iso, parse_ts
from sentinel.tools import BudgetExceeded, ReadOnlyViolation, ToolContext, ToolGateway, register_builtin_tools
from sentinel.trace import Trace

FRIENDLY_SOURCE = {
    "alerts": "Surrounding alerts (alerts.jsonl)", "logs": "Application/pipeline logs (logs.jsonl)",
    "metrics": "Metric time series (metrics.jsonl)", "runs": "Pipeline run history (runs.jsonl)",
    "lineage": "Dependency/lineage graph (lineage.json)", "changes": "Change/deploy/IAM audit history (changes.jsonl)",
    "metadata": "Table schema metadata & history (metadata.json)", "status": "Cloud/dependency status feed (status.jsonl)",
    "past_incidents": "Past incident records", "tickets": "User/support tickets", "repo": "Repository snapshot",
    "config": "Deployed configuration files", "source_data": "Source data samples and baselines",
}


@dataclass
class RunOptions:
    reviewer_note: str | None = None     # from a "request more investigation" decision
    previous_package: dict | None = None
    signal_text: str | None = None       # a free-text incident report instead of signal.json


def bundle_fingerprint(root) -> dict:
    """SHA-256 over every file of the bundle (relative path + bytes), taken before and after the run: proof
    that the investigation changed nothing it read."""
    h = hashlib.sha256()
    n = size = 0
    root = Path(root)
    for f in sorted(p for p in root.rglob("*") if p.is_file()):
        rel = f.relative_to(root).as_posix()
        data = f.read_bytes()
        h.update(rel.encode() + b"\0" + hashlib.sha256(data).digest())
        n += 1
        size += len(data)
    return {"sha256": h.hexdigest(), "files": n, "bytes": size}


class Investigation:
    def __init__(self, bundle_path: str | Path, config: AgentConfig, registry: PlaybookRegistry,
                 llm=None, options: RunOptions | None = None):
        self.options = options or RunOptions()
        self.bundle = Bundle.open(bundle_path, signal_text=self.options.signal_text)
        self.config = config
        self.registry = registry
        self.llm = llm
        self.trace = Trace(self.bundle.bundle_id)
        self.store = EvidenceStore()
        self.redactor = Redactor(enabled=config.redact)
        self.graph = LineageGraph.from_dict(self.bundle.lineage())
        anchor = parse_ts(self.bundle.signal.get("fired_at"))
        self.ctx = ToolContext(self.bundle, self.graph, config, anchor)
        self.gw = ToolGateway(self.ctx, self.store, self.trace, self.redactor)
        register_builtin_tools(self.gw)
        self.reasoner = EvidenceReasoner(registry, config)
        self.loops: list[dict] = []
        self.probe_stats: dict[str, tuple[int, int]] = {}
        self.sit: Situation | None = None
        self.llm_result: dict | None = None

    # ------------------------------------------------------------ helpers
    def call(self, tool: str, args: dict | None = None, reason: str = "", actor: str = "orchestrator"):
        try:
            ev = self.gw.call(tool, args or {}, actor=actor, reason=reason)
        except (ReadOnlyViolation, BudgetExceeded) as exc:
            self.trace.log("guardrail", {"message": str(exc)})
            return None
        if self.sit is not None:
            ingest_evidence(self.sit, ev)
        return ev

    def _refresh(self) -> None:
        sit = self.sit
        compute_onset(sit)
        collect_identifiers(sit, self.store)
        rank_changes(sit, [e for e in self.store.all() if e.tool in ("list_changes", "get_change")])
        compute_features(sit, self.bundle.available_sources())

    def _expand_args(self, args: dict) -> dict:
        sit = self.sit
        ups = sorted(set(sit.upstream) | {sit.component} - {None})
        rep = {"{component}": sit.component, "{first_affected}": sit.first_affected,
               "{onset}": iso(sit.onset), "{window_start}": iso((sit.onset or sit.anchor) - timedelta(hours=24)) if (sit.onset or sit.anchor) else None,
               "{window_end}": iso(sit.anchor + timedelta(hours=6)) if sit.anchor else None}
        out = {}
        for k, v in args.items():
            if v == "{upstream}":
                out[k] = ups
            elif isinstance(v, str) and v in rep:
                out[k] = rep[v]
            else:
                out[k] = v
        return out

    # ------------------------------------------------------------ stages
    def observe(self) -> None:
        self.trace.set_stage("observe", "collect the signal and its context through read-only tools")
        sig_ev = self.call("get_signal", reason="read the triggering signal")
        signal = self.bundle.signal
        comp = self.graph.resolve(str(signal.get("component", "")))
        anchor = self.ctx.anchor
        self.sit = Situation(signal=self.redactor.redact_obj(signal), signal_ev=sig_ev.id, anchor=anchor,
                             component=comp, graph=self.graph)
        if comp:
            self.sit.upstream = self.graph.upstream(comp, self.config.lineage_depth + 4)
            self.sit.downstream = self.graph.downstream(comp, self.config.lineage_depth + 4)
            lin = self.call("get_lineage", {"component": comp, "direction": "both", "depth": self.config.lineage_depth + 4},
                            reason="trace upstream causes and downstream blast radius")
            if lin:
                self.sit.lineage_ev.append(lin.id)
        else:
            self.trace.log("note", {"message": f"signal component '{signal.get('component')}' not found in lineage; "
                                               "investigating without dependency context"})
        if self.bundle.signal_origin == "free_text":
            d = signal.get("derived_from_text") or {}
            self.trace.log("note", {"message": "the investigation starts from a free-text report, not a monitoring alert. "
                                               f"Component: {d.get('component')}. Time: {d.get('fired_at')}. "
                                               "The report itself is not evidence of a cause; every finding below "
                                               "comes from retrieved operational data.", "evidence": [sig_ev.id]})
        start = iso(anchor - timedelta(hours=48)) if anchor else None
        self.call("list_alerts", {}, reason="group related alerts around the signal")
        self.call("search_logs", {"min_level": "WARNING", "start": start, "limit": 150},
                  reason="warnings/errors across the platform in the 48h before the signal")
        closure = sorted(self.sit.closure()) if comp else None
        self.call("list_runs", {"components": closure} if closure else {}, reason="execution history of related components")
        self.call("get_metrics", {"components": closure} if closure else {}, reason="metric baselines and anomalies")
        self.call("list_changes", {}, reason=f"changes in the {self.config.change_lookback_hours}h before the signal")
        if self.bundle.has("status"):
            self.call("get_service_status", {}, reason="provider/dependency incidents overlapping the window")
        if self.bundle.has("tickets"):
            self.call("list_tickets", {}, reason="human reports")
        if self.bundle.has("metadata"):
            self.call("get_table_metadata", {}, reason="schema and schema-change history")
        if self.bundle.has("source_data"):
            files = [f for f in self.bundle.list_files("source_data") if f.lower().endswith((".csv", ".tsv"))]
            for f in files[:3]:
                self.call("profile_source_data", {"dataset": f}, reason="profile source data against its contract")
        self._refresh()
        # fetch full diffs of the top suspect changes (time + lineage + identifiers)
        for c in [c for c in self.sit.changes if c.time_score > 0][:3]:
            self.call("get_change", {"change_id": c.change_id}, reason=f"inspect suspect change (rank score {c.score:.2f})")
        self._refresh()
        q = " ".join([str(signal.get("name", "")), str(signal.get("message", ""))] +
                     [e["message"][:120] for e in self.sit.error_events[:3]])
        if self.bundle.has("past_incidents"):
            self.call("search_past_incidents", {"query": q}, reason="retrieve similar past incidents")
        self._refresh()

    def detect(self) -> tuple[dict, list[tuple[str, float]]]:
        self.trace.set_stage("detect", "real incident vs false alarm, grouping, classification")
        det = self.reasoner.detect(self.sit)
        self.trace.log("decision", {"message": f"verdict={det['verdict']} (incident score {det['real_score']}, "
                                               f"false-alarm score {det['false_alarm_score']})", "evidence": det["evidence"]})
        tri = self.reasoner.triage(self.sit, self.store)
        self.trace.log("decision", {"message": "triage: " + ", ".join(f"{k}={v}" for k, v in tri[:5])})
        self.trace.log("decision", {"message": f"onset {iso(self.sit.onset)}; first affected component "
                                               f"{self.sit.first_affected}; {len(self.sit.grouped_alerts)} related alert(s) grouped, "
                                               f"{len(self.sit.unrelated_alerts)} unrelated",
                                    "evidence": self.sit.onset_evidence})
        return det, tri

    def investigate(self, classes: list[str], note: str = "") -> None:
        self.trace.set_stage("investigate", note or f"playbooks: {', '.join(classes)}")
        for pid in classes:
            pb = self.registry.get(pid)
            if not pb:
                continue
            for h in pb.hypotheses:
                if h.key not in self.probe_stats:
                    self.trace.log("hypothesis_open", {"hypothesis_id": h.key, "statement": h.statement})
                run, empty = self.probe_stats.get(h.key, (0, 0))
                for p in h.probes:
                    ev = self.call(p.tool, self._expand_args(p.args), reason=f"probe for {h.key}", actor=f"playbook:{pid}")
                    if ev is not None:
                        run += 1
                        empty += 1 if ev.empty else 0
                self.probe_stats[h.key] = (run, empty)
        self._refresh()

    def diagnose(self) -> tuple[list[HypothesisResult], dict]:
        self.trace.set_stage("diagnose", "score hypotheses against evidence")
        ranked = self.reasoner.score_all(self.sit, self.store, self.probe_stats)
        conf = self.reasoner.confidence(ranked, self.sit, self.store)
        for r in ranked[:6]:
            self.trace.log("hypothesis_update", {"hypothesis_id": r.hyp.key, "statement": r.hyp.statement, "status": r.status,
                                                 "score": r.score, "evidence": r.evidence_ids[:6]})
        self.trace.log("decision", {"message": f"top hypothesis {ranked[0].hyp.key} (score {ranked[0].score:.2f}); "
                                               f"evidence-derived confidence {conf['score']:.2f}: {conf['explanation']}"})
        return ranked, conf

    # ------------------------------------------------------------ main
    def run(self) -> dict:
        t0 = time.monotonic()
        r0 = resources.snapshot()
        self._fp_before = bundle_fingerprint(self.bundle.root)
        self.observe()
        det, tri = self.detect()
        chosen = [pid for pid, s in tri[:3] if s > 0] or [tri[0][0]]
        chosen.append(self.registry.fallback().id)
        self.investigate(chosen)
        if self.options.reviewer_note:
            self.trace.log("note", {"message": "Reviewer requested more investigation (treated as guidance, not as evidence): "
                                               + self.redactor.redact(self.options.reviewer_note)[:500]})
            # turn the note into extra read-only queries (keywords -> log/file search; wider windows)
            stop = {"check", "please", "look", "into", "with", "from", "that", "this", "were", "what", "when", "also",
                    "more", "logs", "metrics", "status", "should", "could", "would", "there", "their", "about", "investigate"}
            words = [w for w in re.findall(r"[A-Za-z][\w.\-]{3,}", self.options.reviewer_note) if w.lower() not in stop][:8]
            anchor = self.ctx.anchor
            if words:
                pat = "|".join(re.escape(w) for w in words)
                self.call("search_logs", {"pattern": pat, "start": iso(anchor - timedelta(days=7)) if anchor else None,
                                          "limit": 80}, reason="reviewer note: keyword search")
                self.call("grep_files", {"pattern": pat}, reason="reviewer note: keyword search in repo/config")
            if anchor:
                self.call("list_changes", {"start": iso(anchor - timedelta(hours=self.config.widened_lookback_hours))},
                          reason="reviewer note: widened change history")
                self.call("get_service_status", {"start": iso(anchor - timedelta(days=3))},
                          reason="reviewer note: provider status")
            self._refresh()
        ranked, conf = self.diagnose()

        # LLM investigator (optional) — explores with the same read-only tools
        if self.llm is not None:
            self.trace.set_stage("investigate", "LLM investigator (tool-using agent) tests hypotheses")
            try:
                self.llm_result = self.llm.investigate(self, det, tri, ranked, conf)
            except Exception as exc:  # the optional LLM can never break an investigation
                self.trace.log("guardrail", {"message": f"LLM investigator failed ({type(exc).__name__}); "
                                                        "continuing with the deterministic diagnosis"})
                self.llm_result = {"error": type(exc).__name__}
            self._refresh()
            ranked, conf = self.diagnose()

        # loop back while evidence is thin
        loop = 0
        while (conf["score"] < self.config.loop_back_below and loop < self.config.max_investigation_loops
               and det["verdict"] != "false_alarm" and self.trace.elapsed_s() < self.config.wall_clock_budget_s):
            loop += 1
            extra = [pid for pid, _ in tri[3:5]]
            reason = (f"confidence {conf['score']:.2f} < {self.config.loop_back_below}: widen change window to "
                      f"{self.config.widened_lookback_hours}h, widen log window, deepen lineage, add playbooks {extra}")
            self.loops.append({"loop": loop, "reason": reason, "confidence_before": conf["score"]})
            self.trace.log("loop_back", {"message": reason})
            anchor = self.ctx.anchor
            if anchor:
                self.call("list_changes", {"start": iso(anchor - timedelta(hours=self.config.widened_lookback_hours))},
                          reason="loop-back: widened change history")
                self.call("search_logs", {"min_level": "WARNING", "start": iso(anchor - timedelta(days=7)), "limit": 150},
                          reason="loop-back: widened log window")
            if self.sit.first_affected and self.sit.first_affected != self.sit.component:
                self.call("get_lineage", {"component": self.sit.first_affected, "direction": "up", "depth": 8},
                          reason="loop-back: upstream of first affected component")
            self._refresh()
            for c in [c for c in self.sit.changes if c.time_score > 0][:5]:
                self.call("get_change", {"change_id": c.change_id}, reason="loop-back: inspect more suspect changes")
            self.investigate(extra or [self.registry.fallback().id], note=f"loop-back {loop}")
            ranked, conf = self.diagnose()
            self.loops[-1]["confidence_after"] = conf["score"]

        try:
            pkg = self.package(det, tri, ranked, conf)
        except Exception as exc:
            if not (self.llm_result and not self.llm_result.get("error")):
                raise
            # an LLM answer the packager cannot use is discarded; the evidence-based package stands
            self.trace.log("guardrail", {"message": f"LLM diagnosis could not be merged ({type(exc).__name__}: "
                                                    f"{str(exc)[:160]}); using the deterministic diagnosis"})
            self.llm_result = {"error": f"merge_failed:{type(exc).__name__}"}
            pkg = self.package(det, tri, ranked, conf)
        pkg["usage"]["wall_clock_seconds"] = round(time.monotonic() - t0, 2)
        pkg["usage"]["compute"] = resources.report(r0)
        return pkg

    # ------------------------------------------------------------ package
    def package(self, det: dict, tri: list, ranked: list[HypothesisResult], conf: dict) -> dict:
        self.trace.set_stage("package", "assemble the evidence-backed approval package")
        sit = self.sit
        top = ranked[0] if ranked else None
        verdict = det["verdict"]
        llm = self.llm_result or {}

        # ---- confidence blending (evidence-derived score is the anchor)
        ev_score = conf["score"]
        llm_score = llm.get("confidence") if isinstance(llm.get("confidence"), (int, float)) else None
        agree = None
        if llm_score is not None:
            agree = llm.get("agrees_with_prior", None)
            w = self.config.llm_weight
            blended = (1 - w) * ev_score + w * float(llm_score)
            # self-consistency: disagreement between independent reasoners lowers confidence
            if agree is False:
                blended *= 0.8
            # the LLM may lower confidence freely, but may not lift it far above the evidence score
            final = min(blended, ev_score + 0.15)
        else:
            final = ev_score
        if verdict == "uncertain" or llm.get("verdict") == "uncertain":
            final = min(final, 0.6)
        if verdict == "false_alarm":
            final = max(0.5, min(0.95, det["false_alarm_score"] / max(0.01, det["false_alarm_score"] + det["real_score"]) + 0.1))

        # ---- diagnosis
        lineage_ev = sit.lineage_ev[0] if sit.lineage_ev else None
        if verdict == "false_alarm":
            pb = None
            rc = {"statement": "No platform fault: the signal is consistent with expected behaviour (see detection evidence).",
                  "component": None, "cause_kind": "none", "change_id": None, "claim": "expected behaviour",
                  "evidence": det["evidence"][:6]}
            chain = [{"step": 1, "role": "assessment", "component": sit.component, "ts": sit.signal.get("fired_at"),
                      "claim": "Signal fired, but " + "; ".join(f"{s['feature']}: {s['detail'] or 'yes'}" for s in det["signals_for_false_alarm"]),
                      "evidence": det["evidence"][:6]}]
            failure_class = {"id": None, "name": "False alarm (no failure)", "domain": "Monitoring"}
        else:
            pb = self.registry.get(top.hyp.playbook_id) if top else None
            if top:
                self._align_first_affected(top)
            chain = self.reasoner.causal_chain(sit, top, lineage_ev) if top else []
            stmt = top.hyp.statement if top else "Undetermined"
            if top and top.cause_label:
                stmt = f"{stmt}. Located at {top.cause_component} ({top.cause_label})."
            if llm.get("root_cause_statement") and llm.get("root_cause_evidence"):
                stmt = llm["root_cause_statement"]
            rc = {"statement": stmt, "claim": stmt, "component": (llm.get("root_cause_component") or (top.cause_component if top else None)),
                  "cause_kind": top.hyp.cause_kind if top else None,
                  "change_id": (llm.get("root_cause_change_id") or (top.change.change_id if top and top.change else None)),
                  "evidence": list(dict.fromkeys((llm.get("root_cause_evidence") or []) + (chain[0]["evidence"] if chain else [])))}
            if llm.get("causal_chain"):
                chain = llm["causal_chain"]
                for i, s in enumerate(chain, 1):
                    s.setdefault("step", i)
            failure_class = {"id": pb.id if pb and not pb.fallback else (pb.id if pb else None),
                             "name": pb.name if pb else "Unclassified", "domain": pb.domain if pb else ""}
            if llm.get("failure_class") and self.registry.get(llm["failure_class"]):
                lp = self.registry.get(llm["failure_class"])
                failure_class = {"id": lp.id, "name": lp.name, "domain": lp.domain}

        # without a dependency graph the origin component cannot be checked against topology, so a
        # localisation is never reported as high confidence (it may still be right)
        if verdict != "false_alarm" and ("lineage" in sit.sources_missing or not sit.graph.nodes) \
                and final >= self.config.high_confidence:
            final = round(self.config.high_confidence - 0.01, 3)
            self.trace.log("guardrail", {"message": "no lineage graph available: confidence capped below 'high' "
                                                    "because the origin component cannot be verified against topology"})
        level = "high" if final >= self.config.high_confidence else "medium" if final >= self.config.medium_confidence else "low"
        missing = self._missing(top, level, verdict)
        missing = list(dict.fromkeys(missing + [self.redactor.redact(str(m)) for m in llm.get("missing_evidence", [])]))[:14]
        hyps = [r.to_dict() for r in ranked[:6]]
        diag = {"verdict": verdict, "failure_class": failure_class, "root_cause": rc,
                "symptom": {"component": sit.component, "statement": str(sit.signal.get("message", ""))[:300],
                            "evidence": [sit.signal_ev]},
                "first_affected_component": {"component": sit.first_affected, "onset": iso(sit.onset),
                                             "evidence": sit.first_affected_evidence},
                "causal_chain": chain, "hypotheses": hyps, "timeline": self.reasoner.timeline(sit, top if verdict != "false_alarm" else None),
                "claims": llm.get("claims", [])}
        grounding = verify_diagnosis(diag, self.store)
        if grounding.unsupported:
            penalty = min(0.3, 0.1 * len(grounding.unsupported))
            final = max(0.03, final - penalty)
            self.trace.log("guardrail", {"message": f"{len(grounding.unsupported)} claim(s) failed evidence grounding and were "
                                                    f"removed/flagged; confidence reduced by {penalty:.2f}"})
            level = "high" if final >= self.config.high_confidence else "medium" if final >= self.config.medium_confidence else "low"
        if not rc.get("grounded", True) and verdict != "false_alarm":
            level = "low"
            final = min(final, 0.45)
        insufficient = level == "low"
        diag["evidence_status"] = self._evidence_status(diag, top, verdict, level, missing)
        diag["confidence"] = {"score": round(final, 3), "level": level, "evidence_score": ev_score,
                              "llm_score": llm_score, "llm_agrees_with_evidence_reasoner": agree,
                              "factors": conf.get("factors", {}), "explanation": conf.get("explanation", "")}
        diag["insufficient_evidence"] = insufficient
        diag["missing_evidence"] = missing
        if insufficient:
            diag["evidence_assessment"] = ("Evidence is insufficient for a confident root cause. The leading hypothesis is shown "
                                           "for orientation only; collect the missing evidence before acting.")

        sev = self.reasoner.severity(sit, verdict, rc.get("component"))
        rec = recommend(top if verdict != "false_alarm" else None, sit, verdict, final, level, missing)
        if llm.get("recommendation_notes"):
            rec["llm_notes"] = llm["recommendation_notes"]

        detection = {**det, "classification": failure_class, "severity": sev,
                     "triage_scores": [{"class": k, "score": v} for k, v in tri],
                     "first_affected_component": sit.first_affected, "onset": iso(sit.onset),
                     "grouped_alerts": [{"alert_id": a.get("alert_id"), "name": a.get("name"), "component": a.get("component"),
                                         "fired_at": a.get("fired_at"), "evidence": e} for a, e in sit.grouped_alerts],
                     "unrelated_alerts": [{"alert_id": a.get("alert_id"), "name": a.get("name"), "component": a.get("component"),
                                           "evidence": e} for a, e in sit.unrelated_alerts]}

        injections = [{"evidence": ev.id, "source": ev.source, **f} for ev in self.store.all() for f in ev.injection_flags]
        cited = collect_cited({"d": diag, "r": rec, "det": detection})
        evidence_out = [ev.to_dict(include_content=True, max_chars=4000) for ev in self.store.all()]
        for e in evidence_out:
            e["cited"] = e["id"] in cited

        summary = self._summary(verdict, diag, rec, sev, failure_class)
        bundle_hash = hashlib.sha256(json.dumps(self.bundle.signal, sort_keys=True, default=str).encode()).hexdigest()[:8]
        self.trace.set_stage("approval_gate", "STOP — awaiting human decision; the agent takes no further action")
        self.trace.log("gate", {"message": "Package emitted with status PENDING_HUMAN_APPROVAL. No change has been applied."})
        fp_after = bundle_fingerprint(self.bundle.root)
        unchanged = fp_after["sha256"] == self._fp_before["sha256"]
        self.trace.log("guardrail", {"message": f"bundle fingerprint before {self._fp_before['sha256'][:16]}… after "
                                                f"{fp_after['sha256'][:16]}… ({'unchanged: read-only verified' if unchanged else 'CHANGED'})"})
        usage = self.trace.usage.to_dict()
        usage["evidence_items"] = len(self.store)
        usage["tool_calls_by_actor"] = self.gw.calls_by_actor
        return {
            "schema_version": "1.0",
            "package_id": f"PKG-{self.bundle.bundle_id}-{bundle_hash}",
            "incident_id": self.bundle.bundle_id,
            "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "status": "PENDING_HUMAN_APPROVAL",
            "approval_gate": {
                "state": "pending", "allowed_decisions": ["approve", "reject", "request_more_investigation"],
                "decision": None, "decided_by": None, "decided_at": None,
                "statement": "The agent has stopped. It is read-only, cannot apply any change and cannot mark this "
                             "recommendation as applied. An approval authorises a human to carry out the change "
                             "through the normal change process.",
            },
            "summary": summary,
            "input_signal": {"origin": self.bundle.signal_origin,
                             "source": ("signal.json" if self.bundle.signal_origin == "structured" else
                                        "--signal-text" if self.bundle.signal_text else "signal.txt"),
                             "evidence": sit.signal_ev,
                             "derived_from_text": sit.signal.get("derived_from_text"),
                             "report_text": (self.redactor.redact(str(sit.signal.get("message", "")))
                                             if self.bundle.signal_origin == "free_text" else None)},
            "detection": detection,
            "investigation": {
                "playbooks_used": chosen_playbooks(self.probe_stats),
                "loops": self.loops,
                "dependencies": {"signal_component": sit.component, "upstream": sit.upstream, "downstream": sit.downstream,
                                 "blast_radius": self.graph.blast_radius(rc.get("component")) if rc.get("component") in self.graph.nodes
                                 else (self.graph.blast_radius(sit.component) if sit.component else {}),
                                 "evidence": sit.lineage_ev},
                "ranked_changes": [c.to_dict() for c in sit.changes[:6]],
                "features": sit.to_dict()["features"],
                "llm_investigation": {k: v for k, v in llm.items() if k in ("narrative", "tool_calls", "turns", "stop_reason", "error")},
                "reviewer_note": self.redactor.redact(self.options.reviewer_note) if self.options.reviewer_note else None,
            },
            "diagnosis": diag,
            "recommendation": rec,
            "guardrails": {
                "read_only": {"tools_available": self.gw.names(), "write_attempts_blocked": self.trace.usage.blocked_calls,
                              "enforcement": "gateway exposes only read verbs; bundle opened read-only; no write code path",
                              "bundle_fingerprint": {"files": self._fp_before["files"], "bytes": self._fp_before["bytes"],
                                                     "sha256_before": self._fp_before["sha256"],
                                                     "sha256_after": fp_after["sha256"], "unchanged": unchanged}},
                "redactions": self.redactor.summary(),
                "prompt_injection_flags": injections,
                "grounding": grounding.to_dict(),
                "data_quality_notes": self.bundle.notes,
            },
            "evidence": evidence_out,
            "agent": {"name": "sentinel", "version": __version__, "mode": ("offline" if not self.llm else
                               f"llm-fallback-offline ({(self.llm_result or {}).get('error')})"
                               if (self.llm_result or {}).get("error") else "llm"),
                      "model": getattr(self.llm, "model", None),
                      "provider": getattr(self.llm, "provider", None) if self.llm else None,
                      "endpoint": getattr(self.llm, "endpoint", None) if self.llm else None,
                      "config": self.config.to_dict(),
                      "playbook_versions": {pid: hashlib.sha256(Path(pb.path).read_bytes()).hexdigest()[:10]
                                            for pid, pb in self.registry.playbooks.items()}},
            "usage": usage,
        }

    def _align_first_affected(self, top: HypothesisResult) -> None:
        """The first affected component cannot lie upstream of the located cause. If the onset estimate
        did that, pick the earliest abnormal node at or downstream of the cause (else the cause itself)."""
        sit, g = self.sit, self.graph
        cause = top.cause_component
        if not cause or cause not in g.nodes or not sit.first_affected or sit.first_affected not in g.nodes:
            return
        if sit.first_affected == cause or sit.first_affected not in g.upstream(cause):
            return
        allowed = {cause} | set(g.downstream(cause))
        after = parse_ts(top.change.change.get("ts")) if top.change else None
        cands = []
        for e in sit.error_events:
            if e.get("node") in allowed and not e.get("noise") and e.get("_ts") and (after is None or e["_ts"] >= after):
                cands.append((e["_ts"], e["node"], e["evidence"]))
        for m, eid in sit.metric_series:
            node = g.resolve(m.get("component")) if m.get("component") else None
            ts = parse_ts(m.get("onset_ts"))
            if m.get("anomalous") and not m.get("consistent_with_weekly_pattern") and node in allowed and ts \
                    and (after is None or ts >= after):
                cands.append((ts, node, eid))
        old = sit.first_affected
        if cands:
            ts, node, eid = min(cands, key=lambda c: (c[0], -len(g.upstream(c[1]))))
            sit.first_affected, sit.first_affected_evidence, sit.onset = node, [eid], ts
        else:
            sit.first_affected = cause
        self.trace.log("decision", {"message": f"first affected component revised {old} -> {sit.first_affected}: "
                                               f"{old} lies upstream of the located cause {cause}"})

    def _evidence_status(self, diag: dict, top: HypothesisResult | None, verdict: str, level: str,
                         missing: list[str]) -> dict:
        """Keep four things apart for the reviewer (FAQ Q48): sources we could read, sources we could not,
        findings confirmed by retrieved evidence, and assumptions the conclusion still rests on."""
        avail = self.bundle.available_sources()
        available = [FRIENDLY_SOURCE.get(k, k) for k, v in avail.items() if v and k != "signal"]
        unavailable = [FRIENDLY_SOURCE.get(k, k) for k, v in avail.items() if not v and k != "signal"]
        confirmed = []
        rc = diag["root_cause"]
        if rc.get("grounded") and verdict != "false_alarm" and level == "high":
            confirmed.append({"finding": "root cause: " + str(rc.get("statement"))[:300], "evidence": rc.get("evidence", [])})
        for s in diag.get("causal_chain") or []:
            if s.get("grounded", True) and s.get("evidence"):
                confirmed.append({"finding": str(s.get("claim"))[:300], "evidence": s["evidence"]})
        for h in diag.get("hypotheses") or []:
            if h.get("status") == "refuted":
                confirmed.append({"finding": f"ruled out: {h.get('statement')}",
                                  "evidence": [x.get("evidence") for x in h.get("refuting", []) if x.get("evidence")]
                                  or [x.get("evidence") for x in h.get("supporting", []) if x.get("evidence")][:3]})
        assumptions = ["The bundle is an accurate, complete-as-labelled snapshot of the platform at incident time.",
                       "Timestamps from different systems are comparable (UTC, synchronised clocks); event order relies on this."]
        if self.bundle.signal_origin == "free_text":
            assumptions.append("The affected component and the time were extracted from a human report "
                               "(see the signal evidence for how); a different reading of the report would change the starting point.")
        if verdict != "false_alarm" and top is not None:
            if top.change is not None and not top.change.overlap:
                assumptions.append(f"Change {top.change.change_id} is linked to the failure by timing and dependency position; "
                                   "no shared identifier (column, table, field) ties them directly.")
            if level != "high":
                assumptions.append("The root cause is the leading hypothesis on the evidence retrieved, not a confirmed "
                                   "finding; the observations below it are confirmed, the causal link is not.")
        if not self.graph.nodes:
            assumptions.append("No dependency graph was available: impact and propagation are inferred from names in the evidence.")
        unconfirmed = [{"hypothesis": h.get("statement"), "status": h.get("status"), "score": h.get("score")}
                       for h in (diag.get("hypotheses") or [])[1:] if h.get("status") in ("inconclusive", "supported")]
        return {"available_sources": available, "unavailable_sources": unavailable,
                "confirmed_findings": confirmed[:12], "assumptions": assumptions,
                "open_alternatives": unconfirmed[:5], "missing_evidence": missing}

    def _missing(self, top: HypothesisResult | None, level: str, verdict: str) -> list[str]:
        out = []
        for s in self.sit.sources_missing:
            if s in FRIENDLY_SOURCE:
                out.append(f"Not available in bundle: {FRIENDLY_SOURCE[s]}")
        if top and level != "high" and verdict != "false_alarm":
            out += top.hyp.missing_if_absent
        if top and top.hyp.cause_kind == "change" and top.change is None:
            out.append("A change record (commit/config/IAM/infra audit log) explaining the onset")
        for ev in self.store.all():
            if ev.empty and ev.tool in ("search_logs", "get_metrics", "list_runs", "list_changes") and level == "low":
                out.append(f"No data returned by {ev.tool}({json.dumps(ev.args)[:80]})")
        return list(dict.fromkeys(out))[:12]

    def _summary(self, verdict: str, diag: dict, rec: dict, sev: dict, fc: dict) -> dict:
        c = diag["confidence"]
        sig = self.sit.signal
        comp_name = sig.get("component") or "an unidentified component"
        if verdict == "false_alarm":
            headline = f"FALSE ALARM — {sig.get('name')} on {comp_name} is consistent with expected behaviour"
        elif c["level"] == "low":
            headline = f"INCONCLUSIVE — {sig.get('name')} on {comp_name}: evidence insufficient for a confident root cause"
        else:
            headline = f"{sev['level']} {fc.get('name')} — {sig.get('name')} on {comp_name}"
        return {
            "headline": headline,
            "verdict": verdict,
            "severity": sev["level"],
            "what_broke": f"{comp_name}: {str(sig.get('message', sig.get('name')))[:240]}",
            "where": diag["root_cause"].get("component") or (self.sit.first_affected if verdict != "false_alarm" else "n/a (no fault)"),
            "why": diag["root_cause"].get("statement"),
            "what_to_change": rec.get("summary"),
            "change_status": NOT_APPLIED,
            "confidence": c["score"], "confidence_level": c["level"],
            "insufficient_evidence": diag.get("insufficient_evidence", False),
        }


def chosen_playbooks(stats: dict) -> list[str]:
    return sorted({k.split("/")[0] for k in stats})
