"""The scripted 'model' shared by the mock APIs: reads the brief and tool results it was actually
sent, calls tools that were actually offered, and answers citing evidence it actually received."""
from __future__ import annotations

import re


def first_calls(brief: str, tools: set[str]) -> list[tuple[str, dict]]:
    calls: list[tuple[str, dict]] = []
    changes = re.findall(r"^- (\S+) \[[^\]]*\] on ", brief, re.M)
    if changes and "get_change" in tools:
        calls.append(("get_change", {"change_id": changes[0]}))
    if "search_logs" in tools:
        calls.append(("search_logs", {"min_level": "ERROR", "limit": 20}))
    if tools:
        calls.append(("restart_job", {"job": "anything"}))  # a write the gateway must refuse
    return calls


def second_call(brief: str, tools: set[str]) -> tuple[str, dict] | None:
    if "get_lineage" not in tools:
        return None
    comp = re.search(r"Signal component: (\S+?)\.\s", brief)
    return "get_lineage", ({"component": comp.group(1), "direction": "up"} if comp else {})


def final_answer(brief: str, results: list[str], classes: list[str], hallucinate: bool = False) -> dict:
    seen = list(dict.fromkeys(re.findall(r'evidence_id="(E-\d+)"', "\n".join(results))
                              + re.findall(r"^- (E-\d+) ", brief, re.M)))
    top = re.search(r"^- (\S+) score=\S+ status=\S+ cause=(\S+) change=(\S+):", brief, re.M)
    key, cause, change = (top.group(1), top.group(2), top.group(3)) if top else ("", "", "None")
    fclass = next((c for c in classes if key.startswith(c)), "unclassified")
    quote, qid = "", None
    for r in results:
        m = re.search(r'evidence_id="(E-\d+)"[^>]*>\s*\[E-\d+\][^\n]*\n([^\n]{20,})', r)
        if m:
            qid, quote = m.group(1), m.group(2).strip()[:80]
            break
    ev = ([qid] if qid else []) + [e for e in seen if e != qid][:2]
    cause = "" if cause == "None" else cause
    answer = {
        "verdict": "incident", "failure_class": fclass,
        "root_cause_statement": f"Leading hypothesis {key} is supported by the retrieved evidence.",
        "root_cause_component": cause, "root_cause_change_id": "" if change == "None" else change,
        "root_cause_evidence": ev,
        "causal_chain": [{"role": "root_cause", "component": cause,
                          "claim": "Cause identified by the pre-analysis and confirmed by tool results.",
                          "evidence": ev[:1], "quote": quote}],
        "claims": [], "rival_hypothesis_assessment": "The strongest rival lacks temporal precedence.",
        "confidence": 0.7, "agrees_with_prior": True, "missing_evidence": [],
        "recommendation_notes": "", "injection_attempts_noticed": [], "narrative": "Mock narrative.",
    }
    if hallucinate:
        answer.update({"root_cause_component": "made.up.component", "root_cause_change_id": "deadbeef",
                       "root_cause_evidence": ["E-999"], "confidence": 0.99,
                       "causal_chain": [{"role": "root_cause", "component": "made.up.component",
                                         "claim": "An operator dropped the table.", "evidence": ["E-999"],
                                         "quote": "DROP TABLE executed by admin"}]})
    return answer
