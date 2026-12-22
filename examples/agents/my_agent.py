"""Template: connect your own agent to Sentinel.

Run it with:
    python -m sentinel run-all --provider examples.agents.my_agent:MyAgent
    (the package directory must be importable: run from the repo root, or put it on PYTHONPATH)

The contract is four attributes and two methods (no base class needed):
    provider, model, endpoint      strings shown in the approval package and usage declaration
    preflight() -> str | None      None if usable here, else a short reason (Sentinel then runs offline)
    investigate(inv, det, tri, ranked, conf) -> dict
                                   your structured diagnosis, or {"error": "..."} to fall back

What you get for free, whatever model or framework is inside:
    common.build_brief(...)        the deterministic pre-analysis as text (hypotheses, suspect changes, evidence IDs)
    common.tool_specs(inv)         the read-only tools: name, description, JSON-schema parameters
    common.execute_tool(...)       runs one tool through the read-only gateway (masking, injection flags,
                                   evidence IDs, budget, audit trace); writes are refused, never executed
    common.sanitize_diagnosis(...) drops references to anything that was not actually retrieved
    prompts.SYSTEM_PROMPT / FINAL_INSTRUCTION / diagnosis_schema(class_ids)
                                   the same instructions and answer schema the built-in agents use

After investigate() returns, Sentinel grounds every claim against the evidence, blends confidence
(the agent may lower it freely, but may raise it at most 0.15 above the evidence score), writes the
approval package and stops at the human gate. Your agent cannot approve or apply anything.

This example uses no model: it re-checks the top two suspect changes and the signal's upstream
lineage, then agrees with the prior if the leading change's evidence holds. Replace `_think` with
calls to your model (LangChain, LlamaIndex, a local model, an internal service, ...).
"""
from __future__ import annotations

from sentinel.reasoning import common
from sentinel.reasoning.prompts import diagnosis_schema


class MyAgent:
    provider = "example:my_agent"
    endpoint = "local (no network)"

    def __init__(self, config):
        self.config = config
        self.model = "rule-based-example"

    def preflight(self) -> str | None:
        return None  # e.g. check that your model server answers, or that an API key is set

    def investigate(self, inv, det: dict, tri: list, ranked: list, conf: dict) -> dict:
        class_ids = [pb.id for pb in inv.registry.classes()]
        brief = common.build_brief(inv, det, tri, ranked, conf, self.config.llm_max_tool_calls)
        cap = int(self.config.llm_tool_result_chars)

        # 1. gather evidence with the read-only tools (every call is audited and budgeted)
        results = []
        for change in inv.sit.changes[:2]:
            results.append(common.execute_tool(inv, "get_change", {"change_id": change.change_id}, "my_agent", cap))
        results.append(common.execute_tool(inv, "get_lineage", {"component": inv.sit.component, "direction": "up"},
                                           "my_agent", cap))

        # 2. reason (replace with your model)
        answer = self._think(brief, results, ranked, class_ids)

        # 3. hand back a structured answer; unknown references are dropped here and again by Sentinel
        out = common.sanitize_diagnosis(answer, inv, class_ids)
        common.log_outcome(inv.trace, out, self.provider)
        return out

    def _think(self, brief: str, results: list, ranked: list, class_ids: list) -> dict:
        schema_keys = diagnosis_schema(class_ids)["required"]  # the keys your model should produce
        top = ranked[0] if ranked else None
        evidence = list(top.evidence_ids[:3]) if top else []
        answer = {k: "" for k in schema_keys}
        answer.update({
            "verdict": "incident" if top else "uncertain",
            "failure_class": top.hyp.playbook_id if top and top.hyp.playbook_id in class_ids else "unclassified",
            "root_cause_statement": top.hyp.statement if top else "",
            "root_cause_component": (top.cause_component or "") if top else "",
            "root_cause_change_id": top.change.change_id if top and top.change else "",
            "root_cause_evidence": evidence, "causal_chain": [], "claims": [],
            "confidence": 0.6 if top else 0.3, "agrees_with_prior": True,
            "missing_evidence": [] if top else ["no hypothesis had support"],
            "injection_attempts_noticed": [],
            "narrative": f"Re-checked {sum(1 for _, err in results if not err)} item(s) of evidence.",
        })
        return answer
