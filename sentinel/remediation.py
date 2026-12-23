"""Remediation recommendation (Level 2). Advice only — nothing here can apply a change.

The proposed patch is produced as *text* (an inverse of the suspect diff, or a description).
It is labelled PROPOSED / NOT APPLIED everywhere it appears. The agent has no tool that
writes, so a patch can only ever be applied by a human through their normal process.
"""
from __future__ import annotations

import re

from sentinel.analysis.situation import Situation
from sentinel.reasoning.engine import HypothesisResult

NOT_APPLIED = "PROPOSED — NOT APPLIED. Advisory only; requires human approval and the team's normal change process."


def invert_unified_diff(diff: str) -> str | None:
    """Return the reverse of a unified diff (what `git revert` would produce for these hunks)."""
    if not diff or "@@" not in diff:
        return None
    out = []
    lines = diff.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("--- ") and i + 1 < len(lines) and lines[i + 1].startswith("+++ "):
            a, b = line[4:], lines[i + 1][4:]
            out.append("--- " + b)
            out.append("+++ " + a)
            i += 2
            continue
        m = re.match(r"^@@ -(\d+(?:,\d+)?) \+(\d+(?:,\d+)?) @@(.*)$", line)
        if m:
            out.append(f"@@ -{m.group(2)} +{m.group(1)} @@{m.group(3)}")
        elif line.startswith("+") and not line.startswith("+++"):
            out.append("-" + line[1:])
        elif line.startswith("-") and not line.startswith("---"):
            out.append("+" + line[1:])
        else:
            out.append(line)
        i += 1
    return "\n".join(out)


def _fill(text: str, ctx: dict) -> str:
    def rep(m: re.Match) -> str:
        return str(ctx.get(m.group(1)) or m.group(0))
    return re.sub(r"\{(\w+)\}", rep, text)


def recommend(top: HypothesisResult | None, sit: Situation, verdict: str, confidence: float,
              conf_level: str, missing: list[str]) -> dict:
    if verdict == "false_alarm":
        mon = sit.features.get("monitoring_config_changed")
        actions = ["Close the alert as a false alarm after reviewer confirmation (no platform change needed)",
                   "Make the alert rule seasonality/calendar-aware (compare against the same weekday or the delivery schedule)"]
        ev = sorted({e for k in ("weekly_pattern_consistent", "yearly_pattern_consistent", "runs_skipped", "no_error_logs", "monitoring_config_changed")
                     for e in (sit.features.get(k).evidence if sit.features.get(k) else [])})
        if mon and mon.value:
            actions.append(f"Review the recent monitoring change ({mon.detail}) that introduced or tightened this rule")
        return {
            "kind": "no_action", "status": NOT_APPLIED,
            "summary": "No remediation of the platform is recommended: the signal is consistent with expected behaviour. "
                       "Tune the alert to avoid repeat false alarms.",
            "target": {"component": sit.component, "files": []},
            "actions": actions, "proposed_patch": None,
            "risks": ["If the assessment is wrong, a real outage would go unhandled — reviewer should confirm the expected-behaviour evidence",
                      "Loosening the alert too much can hide real future incidents"],
            "impact": {"components": [sit.component] if sit.component else [], "consumers": [], "description": "None expected"},
            "validation": ["Next scheduled delivery/run arrives as expected and the metric returns to its usual level",
                           "The tuned alert does not fire on the next expected quiet period but still fires in a replay of a real outage"],
            "rollback": ["Nothing is changed by closing the alert; revert the alert-rule tuning if it hides a real incident"],
            "evidence": ev, "alternatives": [],
        }
    if top is None:
        return {"kind": "escalate", "status": NOT_APPLIED, "summary": "Escalate to the owning team; no hypothesis could be supported.",
                "target": {"component": sit.component, "files": []}, "actions": ["Collect the missing evidence listed"],
                "proposed_patch": None, "risks": [], "impact": {}, "validation": [], "rollback": [], "evidence": [],
                "alternatives": []}
    rem = top.hyp.remediation
    g = sit.graph
    node = g.node(top.cause_component) if top.cause_component in g.nodes else {}
    files = []
    if top.change:
        files = [str(f) for f in top.change.change.get("files", []) or []]
    for k in ("repo_path", "config_path"):
        if node.get(k) and not files:
            files.append(str(node[k]))
    target = files[0] if files else (node.get("config_path") or node.get("repo_path") or top.cause_component)
    ctx = {"cause_component": top.cause_component, "change_id": top.change.change_id if top.change else "(no change identified)",
           "target": target, "onset": sit.onset.strftime("%Y-%m-%d %H:%M UTC") if sit.onset else "onset",
           "component": sit.component, "first_affected": sit.first_affected}
    patch = None
    if top.change and rem.kind in ("code_change", "config_change", "infra_change", "permission_change"):
        inv = invert_unified_diff(str(top.change.change.get("diff", "")))
        if inv:
            patch = {"format": "unified-diff", "label": NOT_APPLIED, "description":
                     f"Reverse of {top.change.change_id} restricted to the hunks it introduced (minimal revert). "
                     "Review for intentional parts of the change before use.", "diff": inv,
                     "source_change": top.change.change_id, "evidence": [top.change.evidence_id]}
    blast = g.blast_radius(top.cause_component) if top.cause_component in g.nodes else {"downstream_nodes": [], "by_tier": {}, "consumers": []}
    kind = rem.kind
    summary = _fill(rem.summary, ctx)
    actions = [_fill(a, ctx) for a in rem.actions]
    gated = conf_level == "low"
    if gated:
        actions = ["Do NOT act on the candidate fix yet — confidence is low. First collect: " + "; ".join(missing[:5])] + \
                  ["(Conditional, only if confirmed) " + a for a in actions]
        summary = "LOW CONFIDENCE — investigate further before changing anything. Candidate: " + summary
    ev = sorted({s["evidence"] for s in top.supporting if s.get("evidence")})[:12]
    return {
        "kind": "escalate" if gated and kind not in ("wait", "escalate") else kind,
        "candidate_kind": kind,
        "status": NOT_APPLIED,
        "summary": summary,
        "target": {"component": top.cause_component, "files": files, "repo": (top.change.change.get("repo") if top.change else None)},
        "actions": actions,
        "proposed_patch": patch,
        "risks": [_fill(r, ctx) for r in rem.risks],
        "impact": {"components": blast.get("downstream_nodes", []), "by_tier": blast.get("by_tier", {}),
                   "consumers": blast.get("consumers", []),
                   "description": f"{len(blast.get('downstream_nodes', []))} downstream asset(s) depend on {top.cause_component}"},
        "validation": [_fill(v, ctx) for v in rem.validation],
        "rollback": [_fill(r, ctx) for r in rem.rollback],
        "evidence": ev,
        "alternatives": [],
    }
