"""Claude adapter: Claude drives the shared read-only tool gateway in a bounded agentic loop.

Why a manual Messages-API loop (and not a hosted agent runtime): every tool call must pass
through our own read-only gateway (masking, injection flags, evidence IDs, budget, audit
trace), and the run must stop at a human gate. The manual loop gives us that control.

Only the Anthropic-specific wire format lives here; the brief, tool execution, output
sanitising and logging are shared with every other provider (see `common.py`).
Data protection: the model only ever sees gateway output, which is already redacted.
"""
from __future__ import annotations

import json
import os
from typing import Any

from sentinel.config import AgentConfig
from sentinel.reasoning.common import (build_brief, execute_tool, log_outcome,  # noqa: F401  (re-exported)
                                       sanitize_diagnosis)
from sentinel.reasoning.prompts import FINAL_INSTRUCTION, SYSTEM_PROMPT, diagnosis_schema

FALLBACK_BETA = "server-side-fallback-2026-07-01"


def llm_available() -> bool:
    try:
        import anthropic  # noqa: F401
    except ImportError:
        return False
    if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN") or os.environ.get("ANTHROPIC_PROFILE"):
        return True
    # `ant auth login` profiles live on disk; the SDK resolves them without env vars
    home = os.path.expanduser("~")
    return any(os.path.isdir(os.path.join(home, p)) for p in (".config/anthropic", ".anthropic"))


class ClaudeInvestigator:
    provider = "anthropic"

    def __init__(self, config: AgentConfig, client: Any = None):
        import anthropic
        self.anthropic = anthropic
        # The client honours ANTHROPIC_API_KEY / ANTHROPIC_AUTH_TOKEN / `ant auth login` profiles and
        # ANTHROPIC_BASE_URL. Retries with backoff cover 429, 5xx, 529 (overloaded) and connection errors.
        self.client = client or anthropic.Anthropic(timeout=float(config.llm_timeout_s),
                                                    max_retries=int(config.llm_max_retries))
        self.config = config
        self.model = config.model
        self.endpoint = "api.anthropic.com" if client is None and not os.environ.get("ANTHROPIC_BASE_URL") else "custom"
        self._use_fallbacks = config.use_server_fallbacks
        self._use_cache_control = True

    def preflight(self) -> str | None:
        """One free, fast check (Models API) that the credentials work and the model is reachable.
        Returns None when usable, else a short reason. Never raises."""
        try:
            self.client.with_options(timeout=15.0, max_retries=1).models.retrieve(self.model)
            return None
        except Exception as exc:  # auth, permission, network, unknown model: all mean "not usable here"
            return f"{type(exc).__name__}: {str(exc)[:160]}"

    # ----------------------------------------------------------------- API
    def _send(self, params: dict) -> Any:
        if self._use_fallbacks:
            return self.client.beta.messages.create(betas=[FALLBACK_BETA], fallbacks="default", **params)
        return self.client.messages.create(**params)

    def _create(self, trace, purpose: str, **kw) -> Any:
        params = dict(model=self.model, max_tokens=self.config.max_tokens,
                      output_config={**kw.pop("output_config", {}), "effort": self.config.effort}, **kw)
        if self._use_cache_control:
            params["cache_control"] = {"type": "ephemeral"}
        # Degrade optional features instead of failing: an account, platform or proxy that does not
        # offer the fallback beta or top-level cache_control still gets a plain, valid request.
        for _attempt in range(3):
            try:
                resp = self._send(params)
                break
            except self.anthropic.BadRequestError as exc:
                text = str(exc).lower()
                if self._use_fallbacks and ("fallback" in text or "beta" in text):
                    self._use_fallbacks = False
                elif "cache_control" in params and "cache_control" in text:
                    self._use_cache_control = False
                    params.pop("cache_control")
                else:
                    raise
                trace.log("guardrail", {"message": f"API rejected an optional feature; retrying without it ({str(exc)[:160]})"})
            except TypeError:
                # an older SDK without these keyword arguments
                if self._use_fallbacks:
                    self._use_fallbacks = False
                elif "cache_control" in params:
                    self._use_cache_control = False
                    params.pop("cache_control")
                else:
                    raise
        else:
            raise RuntimeError("could not form an accepted request")
        trace.usage.add_llm(self.model, getattr(resp, "usage", None))
        u = getattr(resp, "usage", None)
        trace.log("llm_call", {"purpose": purpose, "model": getattr(resp, "model", self.model),
                               "input_tokens": getattr(u, "input_tokens", None), "output_tokens": getattr(u, "output_tokens", None),
                               "cache_read_input_tokens": getattr(u, "cache_read_input_tokens", None),
                               "stop_reason": resp.stop_reason})
        return resp

    # ---------------------------------------------------------- the loop
    def investigate(self, inv, det: dict, tri: list, ranked: list, conf: dict) -> dict:
        trace = inv.trace
        tools = [s.anthropic_schema() for s in inv.gw.specs()]
        brief = build_brief(inv, det, tri, ranked, conf, self.config.llm_max_tool_calls)
        messages: list[dict] = [{"role": "user", "content": brief}]
        class_ids = [pb.id for pb in inv.registry.classes()]
        calls = 0
        turns = 0
        stop = None
        # leave room inside the per-incident wall-clock budget for the final call and packaging
        deadline = self.config.wall_clock_budget_s * 0.7
        try:
            while turns < self.config.llm_max_turns:
                if inv.trace.elapsed_s() > deadline:
                    trace.log("guardrail", {"message": "LLM time budget reached; asking for the final diagnosis now"})
                    break
                turns += 1
                resp = self._create(trace, f"investigate turn {turns}", system=SYSTEM_PROMPT, tools=tools, messages=messages)
                stop = resp.stop_reason
                if stop == "refusal":
                    trace.log("guardrail", {"message": "LLM declined the request; continuing with the deterministic diagnosis"})
                    return {"error": "refusal", "turns": turns, "tool_calls": calls}
                content = list(resp.content or [])
                uses = [b for b in content if getattr(b, "type", "") == "tool_use"]
                if stop == "max_tokens" and uses:
                    # a tool call cut off mid-way has incomplete input: drop the turn's tool calls
                    content = [b for b in content if getattr(b, "type", "") != "tool_use"]
                    uses = []
                if not content:
                    break
                # thinking blocks are passed back unchanged (required for multi-turn tool use)
                messages.append({"role": "assistant", "content": content})
                for b in content:
                    if getattr(b, "type", "") == "text" and (getattr(b, "text", "") or "").strip():
                        trace.log("llm_thought", {"message": inv.redactor.redact(b.text.strip())[:1200]})
                if stop == "pause_turn":
                    continue
                if not uses:
                    break
                results = []
                for b in uses:
                    if calls >= self.config.llm_max_tool_calls:
                        results.append({"type": "tool_result", "tool_use_id": b.id, "is_error": True,
                                        "content": "Tool budget exhausted. Finish your analysis with the evidence you have."})
                        continue
                    calls += 1
                    text, is_err = execute_tool(inv, b.name, b.input, "llm", int(self.config.llm_tool_result_chars))
                    block = {"type": "tool_result", "tool_use_id": b.id, "content": text}
                    if is_err:
                        block["is_error"] = True
                    results.append(block)
                messages.append({"role": "user", "content": results})
            # final structured answer
            if messages[-1]["role"] == "user" and isinstance(messages[-1]["content"], list):
                # tool results and the final instruction go in the same user turn (roles must alternate)
                messages[-1]["content"] = messages[-1]["content"] + [{"type": "text", "text": FINAL_INSTRUCTION}]
            elif messages[-1]["role"] == "user":
                messages[-1]["content"] = f"{messages[-1]['content']}\n\n{FINAL_INSTRUCTION}"
            else:
                messages.append({"role": "user", "content": FINAL_INSTRUCTION})
            resp = self._create(trace, "final structured diagnosis", system=SYSTEM_PROMPT, tools=tools, messages=messages,
                                output_config={"format": {"type": "json_schema", "schema": diagnosis_schema(class_ids)}})
            if resp.stop_reason == "refusal":
                return {"error": "refusal", "turns": turns, "tool_calls": calls}
            text = next((b.text for b in (resp.content or []) if getattr(b, "type", "") == "text"), "")
            out = json.loads(text)
            if not isinstance(out, dict):
                raise ValueError("final diagnosis is not a JSON object")
        except Exception as exc:  # API errors, malformed output, anything unexpected: never fatal
            trace.log("guardrail", {"message": f"LLM investigator unavailable ({type(exc).__name__}: {str(exc)[:200]}); "
                                               "falling back to the deterministic diagnosis"})
            return {"error": f"{type(exc).__name__}", "turns": turns, "tool_calls": calls}
        out = sanitize_diagnosis(out, inv, class_ids)
        out["turns"], out["tool_calls"], out["stop_reason"] = turns, calls, stop
        log_outcome(trace, out, "LLM")
        return out
