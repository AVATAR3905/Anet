"""`python -m sentinel selftest-llm`: run the real LLM code path against the local mock API.

No key, no network, no cost. For each scenario it runs one investigation with the real `anthropic`
SDK pointed at `mock_api.MockAnthropic`, then checks that the request contract held and that the
outcome is the safe one (LLM result used, or a clean fall back to the deterministic diagnosis).
"""
from __future__ import annotations

from pathlib import Path

from sentinel.config import AgentConfig
from sentinel.devtools.mock_api import SCENARIOS, MockAnthropic
from sentinel.playbooks import PlaybookRegistry


def _key(pkg: dict) -> tuple:
    d = pkg["diagnosis"]
    return (d["verdict"], (d["failure_class"] or {}).get("id"), d["root_cause"].get("component"),
            d["root_cause"].get("change_id"))


def run_scenario(scenario: str, bundle: Path, registry: PlaybookRegistry | None = None,
                 offline_pkg: dict | None = None) -> dict:
    import anthropic
    from sentinel.pipeline import Investigation
    from sentinel.reasoning.llm import ClaudeInvestigator

    registry = registry or PlaybookRegistry.load()
    cfg = AgentConfig.load(mode="llm", llm_max_retries=2, llm_timeout_s=30)
    if offline_pkg is None:
        offline_pkg = Investigation(bundle, AgentConfig.load(mode="offline"), registry).run()
    with MockAnthropic(scenario, model=cfg.model) as api:
        client = anthropic.Anthropic(base_url=api.url, api_key="mock-key", max_retries=2, timeout=30.0)
        llm = ClaudeInvestigator(cfg, client=client)
        res: dict = {"scenario": scenario, "violations": [], "checks": {}}
        pre = llm.preflight()
        if scenario == "auth_error":
            res["checks"]["preflight rejects the key"] = pre is not None
            res["violations"] = list(api.violations)
            res["ok"] = all(res["checks"].values()) and not res["violations"]
            res["outcome"] = "LLM disabled before any incident ran"
            return res
        res["checks"]["preflight passes"] = pre is None
        pkg = Investigation(bundle, cfg, registry, llm=llm).run()
        res["violations"] = list(api.violations)
        mode = pkg["agent"]["mode"]
        res["mode"] = mode
        res["llm_calls"] = pkg["usage"]["llm_calls"]
        c = res["checks"]
        c["status is PENDING_HUMAN_APPROVAL"] = pkg["status"] == "PENDING_HUMAN_APPROVAL"
        c["no API contract violations"] = not api.violations
        if scenario in {"normal", "overloaded_then_ok", "rate_limited_then_ok", "fallback_beta_rejected",
                        "truncated_tool_call"}:
            c["LLM result used"] = mode == "llm"
            c["grounding: no unsupported claims"] = not pkg["guardrails"]["grounding"]["unsupported_claims"]
        if scenario == "normal":
            c["model's write attempt blocked"] = pkg["usage"]["blocked_write_attempts"] >= 1
            c["thinking blocks round-tripped"] = len(api.issued_signatures) >= 2
        if scenario == "fallback_beta_rejected":
            c["retried without the fallback beta"] = any("fallbacks" not in r for r in api.requests)
        if scenario in {"refusal", "malformed_final", "server_error"}:
            c["fell back to offline"] = mode.startswith("llm-fallback-offline")
            c["same diagnosis as offline"] = _key(pkg) == _key(offline_pkg)
        if scenario == "hallucinated_citations":
            rc = pkg["diagnosis"]["root_cause"]
            c["invented component rejected"] = rc.get("component") != "made.up.component"
            c["invented change rejected"] = rc.get("change_id") != "deadbeef"
            c["unknown evidence ID dropped"] = "E-999" not in rc.get("evidence", [])
            c["confidence not inflated"] = (pkg["diagnosis"]["confidence"]["score"]
                                            <= offline_pkg["diagnosis"]["confidence"]["score"] + 0.15 + 1e-9)
        res["ok"] = all(c.values())
        res["outcome"] = f"mode={mode}, LLM calls={res['llm_calls']}"
        return res


def run_openai_scenario(scenario: str, bundle: Path, registry: PlaybookRegistry | None = None,
                        offline_pkg: dict | None = None) -> dict:
    """The OpenAI-compatible adapter against mock_openai (stands in for OpenAI, Gemini, Ollama, vLLM, ...)."""
    from sentinel.devtools.mock_openai import MockOpenAI
    from sentinel.pipeline import Investigation
    from sentinel.reasoning.openai_compat import OpenAICompatInvestigator

    registry = registry or PlaybookRegistry.load()
    cfg = AgentConfig.load(mode="llm", provider="openai-compatible", model="mock-model", llm_max_retries=2,
                           llm_timeout_s=30)
    if offline_pkg is None:
        offline_pkg = Investigation(bundle, AgentConfig.load(mode="offline"), registry).run()
    with MockOpenAI(scenario) as api:
        agent = OpenAICompatInvestigator(cfg, api.url, "mock-key", preset="mock")
        res: dict = {"scenario": scenario, "provider": "openai-compatible", "violations": [], "checks": {}}
        pre = agent.preflight()
        if scenario == "auth_error":
            res["checks"]["start-up check rejects the key"] = pre is not None
            res["ok"] = all(res["checks"].values()) and not api.violations
            res["violations"] = list(api.violations)
            res["outcome"] = "agent disabled before any incident ran"
            return res
        res["checks"]["start-up check passes"] = pre is None
        pkg = Investigation(bundle, cfg, registry, llm=agent).run()
        res["violations"] = list(api.violations)
        mode = pkg["agent"]["mode"]
        c = res["checks"]
        c["status is PENDING_HUMAN_APPROVAL"] = pkg["status"] == "PENDING_HUMAN_APPROVAL"
        c["no API contract violations"] = not api.violations
        if scenario in {"normal", "json_schema_unsupported", "max_tokens_rejected", "no_tool_support", "fenced_json",
                        "rate_limited_then_ok"}:
            c["agent result used"] = mode == "llm"
            c["grounding: no unsupported claims"] = not pkg["guardrails"]["grounding"]["unsupported_claims"]
        if scenario == "normal":
            c["model's write attempt blocked"] = pkg["usage"]["blocked_write_attempts"] >= 1
            c["provider recorded in package"] = str(pkg["agent"].get("provider", "")).startswith("openai-compatible")
        if scenario == "json_schema_unsupported":
            c["fell back to json_object"] = any((r.get("response_format") or {}).get("type") == "json_object"
                                                for r in api.requests)
        if scenario == "max_tokens_rejected":
            c["switched to max_completion_tokens"] = any("max_completion_tokens" in r for r in api.requests)
        if scenario in {"malformed_final", "server_error"}:
            c["fell back to offline"] = mode.startswith("llm-fallback-offline")
            c["same diagnosis as offline"] = _key(pkg) == _key(offline_pkg)
        if scenario == "hallucinated_citations":
            rc = pkg["diagnosis"]["root_cause"]
            c["invented component rejected"] = rc.get("component") != "made.up.component"
            c["unknown evidence ID dropped"] = "E-999" not in rc.get("evidence", [])
            c["confidence not inflated"] = (pkg["diagnosis"]["confidence"]["score"]
                                            <= offline_pkg["diagnosis"]["confidence"]["score"] + 0.15 + 1e-9)
        res["ok"] = all(c.values())
        res["outcome"] = f"mode={mode}, LLM calls={pkg['usage']['llm_calls']}"
        return res


def run_all(bundle: Path, provider: str = "all") -> list[dict]:
    from sentinel.devtools.mock_openai import SCENARIOS as OPENAI_SCENARIOS
    from sentinel.pipeline import Investigation
    registry = PlaybookRegistry.load()
    offline = Investigation(bundle, AgentConfig.load(mode="offline"), registry).run()
    out = []
    if provider in ("all", "anthropic"):
        for s in SCENARIOS:
            r = run_scenario(s, bundle, registry, offline)
            r.update(provider="anthropic", description=SCENARIOS[s])
            out.append(r)
    if provider in ("all", "openai-compatible"):
        for s in OPENAI_SCENARIOS:
            r = run_openai_scenario(s, bundle, registry, offline)
            r["description"] = OPENAI_SCENARIOS[s]
            out.append(r)
    return out
