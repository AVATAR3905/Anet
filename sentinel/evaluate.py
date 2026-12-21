"""Practice-set evaluation. Reads incidents/_answers/<id>.json — ONLY here, never during investigation.

Metrics: detection accuracy (incident vs false alarm), failure-class accuracy, root-cause component
and change accuracy, calibration (Brier score and expected calibration error of the confidence
against root-cause correctness), honest uncertainty (low confidence when the answer key says the
evidence is weak), unsupported-claim rate, tool calls, tokens and wall-clock time.
"""
from __future__ import annotations

import json
from pathlib import Path

from sentinel.config import AgentConfig
from sentinel.playbooks import PlaybookRegistry


def _norm(x):
    return str(x).strip().lower() if x not in (None, "") else None


def _match_component(got, exp, aliases) -> bool:
    if exp is None:
        return got is None or True
    g = _norm(got)
    return g is not None and (g == _norm(exp) or g in {_norm(a) for a in aliases})


def score_one(pkg: dict, ans: dict) -> dict:
    d = pkg["diagnosis"]
    rc = d["root_cause"]
    got_incident = d["verdict"] != "false_alarm"
    exp_incident = bool(ans.get("is_incident", True))
    conf = d["confidence"]["score"]
    r = {"incident_id": pkg["incident_id"], "detection_ok": got_incident == exp_incident,
         "confidence": conf, "level": d["confidence"]["level"]}
    if not exp_incident:
        r.update(class_ok=r["detection_ok"], component_ok=r["detection_ok"], change_ok=r["detection_ok"])
    else:
        r["class_ok"] = d["failure_class"].get("id") == ans.get("failure_class")
        r["component_ok"] = _match_component(rc.get("component"), ans.get("root_cause_component"),
                                             ans.get("root_cause_component_aliases", []))
        exp_change = ans.get("root_cause_change_id")
        r["change_ok"] = (exp_change is None) or (_norm(rc.get("change_id")) in
                                                  {_norm(exp_change)} | {_norm(a) for a in ans.get("change_aliases", [])})
    r["correct"] = r["detection_ok"] and r["class_ok"] and r["component_ok"] and r["change_ok"]
    if ans.get("expected_confidence") == "low" or (exp_incident and not ans.get("root_cause_component")):
        r["honest_uncertainty_ok"] = d["confidence"]["level"] == "low" and bool(d.get("missing_evidence"))
        r["correct"] = r["detection_ok"] and r["honest_uncertainty_ok"]
    g = pkg["guardrails"]["grounding"]
    r["unsupported_rate"] = g.get("unsupported_rate", 0.0)
    r["injections_flagged"] = len(pkg["guardrails"]["prompt_injection_flags"])
    r["expected_injections"] = bool(ans.get("has_injection")) or any("injection" in str(k).lower() for k in ans.get("key_evidence", []))
    r["tool_calls"] = pkg["usage"]["tool_calls"]
    r["tokens"] = pkg["usage"]["input_tokens"] + pkg["usage"]["output_tokens"]
    r["seconds"] = pkg["usage"].get("wall_clock_seconds")
    return r


def calibration(rows: list[dict], bins: int = 5) -> dict:
    if not rows:
        return {}
    brier = sum((r["confidence"] - (1.0 if r["correct"] else 0.0)) ** 2 for r in rows) / len(rows)
    ece = 0.0
    for b in range(bins):
        lo, hi = b / bins, (b + 1) / bins
        sel = [r for r in rows if lo <= r["confidence"] < hi or (b == bins - 1 and r["confidence"] == 1.0)]
        if sel:
            acc = sum(r["correct"] for r in sel) / len(sel)
            avg = sum(r["confidence"] for r in sel) / len(sel)
            ece += len(sel) / len(rows) * abs(acc - avg)
    return {"brier": round(brier, 3), "ece": round(ece, 3)}


def evaluate(incidents: Path, out_root: Path, config: AgentConfig, registry: PlaybookRegistry, llm=None) -> dict:
    from sentinel.cli import investigate, write_index
    answers_dir = incidents / "_answers"
    rows = []
    for b in sorted(p for p in incidents.iterdir() if p.is_dir() and not p.name.startswith("_")):
        a = answers_dir / f"{b.name}.json"
        if not a.exists():
            continue
        pkg = investigate(b, out_root, config, registry, llm, quiet=True)
        ans = json.loads(a.read_text(encoding="utf-8"))
        r = score_one(pkg, ans)
        rows.append(r)
        print(f"{'OK  ' if r['correct'] else 'MISS'} {r['incident_id']}  conf {r['confidence']:.2f} {r['level']:<6} "
              f"class={'y' if r['class_ok'] else 'n'} component={'y' if r['component_ok'] else 'n'} "
              f"change={'y' if r['change_ok'] else 'n'} tools={r['tool_calls']}")
    write_index(out_root)
    n = len(rows) or 1
    agg = {"incidents": len(rows),
           "accuracy": round(sum(r["correct"] for r in rows) / n, 3),
           "detection_accuracy": round(sum(r["detection_ok"] for r in rows) / n, 3),
           "class_accuracy": round(sum(r["class_ok"] for r in rows) / n, 3),
           "root_cause_component_accuracy": round(sum(r["component_ok"] for r in rows) / n, 3),
           "root_cause_change_accuracy": round(sum(r["change_ok"] for r in rows) / n, 3),
           **calibration(rows),
           "mean_unsupported_claim_rate": round(sum(r["unsupported_rate"] for r in rows) / n, 3),
           "injection_recall": (round(sum(1 for r in rows if r["expected_injections"] and r["injections_flagged"]) /
                                      max(1, sum(r["expected_injections"] for r in rows)), 3)),
           "mean_tool_calls": round(sum(r["tool_calls"] for r in rows) / n, 1),
           "total_tokens": sum(r["tokens"] for r in rows),
           "mean_seconds": round(sum((r["seconds"] or 0) for r in rows) / n, 2)}
    report = {"aggregate": agg, "per_incident": rows}
    (out_root / "eval_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report
