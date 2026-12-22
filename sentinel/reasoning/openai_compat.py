"""Adapter for any server that speaks the OpenAI-compatible Chat Completions API.

That wire format is offered by OpenAI, Google Gemini (OpenAI-compatible endpoint), Ollama, vLLM,
LM Studio, llama.cpp server, Groq, Together, OpenRouter, Mistral, DeepSeek, Azure-style gateways
and many self-hosted proxies, so one adapter connects all of them.

Standard library only (urllib): no extra dependency. Servers differ in which optional features
they accept, so the adapter degrades step by step instead of failing:
  json_schema response format -> json_object -> plain text (JSON extracted from the reply);
  max_tokens -> max_completion_tokens -> no limit;  no tool support -> a single-shot second opinion.
Whatever happens, the incident falls back to the deterministic diagnosis rather than failing.
"""
from __future__ import annotations

import json
import os
import random
import time
import urllib.error
import urllib.request
from types import SimpleNamespace as NS
from typing import Any
from urllib.parse import urlparse

from sentinel.config import AgentConfig
from sentinel.reasoning.common import build_brief, execute_tool, extract_json, log_outcome, sanitize_diagnosis, tool_specs
from sentinel.reasoning.prompts import FINAL_INSTRUCTION, SYSTEM_PROMPT, diagnosis_schema


class HTTPError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(f"HTTP {status}: {message}")
        self.status = status
        self.message = message


class OpenAICompatInvestigator:
    provider = "openai-compatible"

    def __init__(self, config: AgentConfig, base_url: str, api_key: str | None, preset: str = "custom"):
        self.config = config
        self.model = config.model
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.preset = preset
        self.endpoint = urlparse(self.base_url).netloc or self.base_url
        self.provider = f"openai-compatible:{preset}"
        self._format = "json_schema"          # -> json_object -> none
        self._limit_param = "max_tokens"      # -> max_completion_tokens -> None
        self._tools_ok = True
        self._tool_choice_ok = True

    # ------------------------------------------------------------------ HTTP
    def _http(self, method: str, path: str, body: dict | None = None, timeout: float | None = None,
              retries: int | None = None) -> dict:
        url = f"{self.base_url}/{path.lstrip('/')}"
        data = json.dumps(body).encode() if body is not None else None
        headers = {"content-type": "application/json", "accept": "application/json", "user-agent": "sentinel-agent"}
        if self.api_key:
            headers["authorization"] = f"Bearer {self.api_key}"
        retries = self.config.llm_max_retries if retries is None else retries
        for attempt in range(retries + 1):
            req = urllib.request.Request(url, data=data, method=method, headers=headers)
            try:
                with urllib.request.urlopen(req, timeout=timeout or self.config.llm_timeout_s) as r:
                    return json.loads(r.read().decode("utf-8", "replace") or "{}")
            except urllib.error.HTTPError as e:
                raw = e.read().decode("utf-8", "replace")
                try:
                    err = json.loads(raw).get("error", raw)
                    msg = err.get("message", str(err)) if isinstance(err, dict) else str(err)
                except ValueError:
                    msg = raw
                if (e.code == 429 or e.code >= 500) and attempt < retries:
                    wait = e.headers.get("retry-after") if e.headers else None
                    try:
                        delay = min(30.0, float(wait)) if wait else 0.5 * 2 ** attempt
                    except ValueError:
                        delay = 0.5 * 2 ** attempt
                    time.sleep(delay + random.random() * 0.25)
                    continue
                raise HTTPError(e.code, msg[:400]) from None
            except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
                if attempt < retries:
                    time.sleep(0.5 * 2 ** attempt)
                    continue
                raise ConnectionError(f"cannot reach {self.endpoint}: {getattr(e, 'reason', e)}") from None
        raise ConnectionError("unreachable")

    def preflight(self) -> str | None:
        """Cheap reachability/credential check via GET /models. 401/403 or no connection = unusable.
        A server without a /models route (404/405) is still allowed: the chat call decides."""
        try:
            self._http("GET", "models", timeout=15.0, retries=1)
            return None
        except HTTPError as e:
            if e.status in (401, 403):
                return f"credentials rejected by {self.endpoint} ({e.status}): {e.message[:120]}"
            return None
        except Exception as e:
            return f"{type(e).__name__}: {str(e)[:160]}"

    # ------------------------------------------------------------------ chat
    def _chat(self, trace, purpose: str, messages: list, tools: list | None, final_schema: dict | None) -> dict:
        for _attempt in range(6):
            body: dict[str, Any] = {"model": self.model, "messages": messages}
            if self._limit_param:
                body[self._limit_param] = int(self.config.max_tokens)
            if tools and self._tools_ok:
                body["tools"] = tools
                if final_schema is not None and self._tool_choice_ok:
                    body["tool_choice"] = "none"  # the final answer must be text, not another tool call
            if final_schema is not None and self._format == "json_schema":
                body["response_format"] = {"type": "json_schema",
                                           "json_schema": {"name": "sentinel_diagnosis", "schema": final_schema, "strict": True}}
            elif final_schema is not None and self._format == "json_object":
                body["response_format"] = {"type": "json_object"}
            try:
                resp = self._http("POST", "chat/completions", body)
                break
            except HTTPError as e:
                if e.status not in (400, 404, 415, 422):
                    raise
                m = e.message.lower()
                if "response_format" in body and ("response_format" in m or "json_schema" in m or "schema" in m
                                                  or "json" in m):
                    self._format = "json_object" if self._format == "json_schema" else "none"
                elif self._limit_param == "max_tokens" and "max_tokens" in m:
                    self._limit_param = "max_completion_tokens"
                elif self._limit_param and self._limit_param in m:
                    self._limit_param = None
                elif "tool_choice" in body and "tool_choice" in m:
                    self._tool_choice_ok = False
                elif "tools" in body and "tool" in m:
                    self._tools_ok = False
                else:
                    raise
                trace.log("guardrail", {"message": f"{self.endpoint} rejected an optional feature; retrying without it "
                                                   f"({e.message[:140]})"})
        else:
            raise RuntimeError("could not form an accepted request")
        u = resp.get("usage") or {}
        usage = NS(input_tokens=u.get("prompt_tokens", 0) or 0, output_tokens=u.get("completion_tokens", 0) or 0,
                   cache_read_input_tokens=((u.get("prompt_tokens_details") or {}).get("cached_tokens", 0) or 0),
                   cache_creation_input_tokens=0)
        trace.usage.add_llm(self.model, usage)
        choice = (resp.get("choices") or [{}])[0]
        trace.log("llm_call", {"purpose": purpose, "model": resp.get("model", self.model), "endpoint": self.endpoint,
                               "input_tokens": usage.input_tokens, "output_tokens": usage.output_tokens,
                               "stop_reason": choice.get("finish_reason")})
        return choice

    # ------------------------------------------------------------------ loop
    def investigate(self, inv, det: dict, tri: list, ranked: list, conf: dict) -> dict:
        trace = inv.trace
        tools = [{"type": "function", "function": t} for t in tool_specs(inv)]
        class_ids = [pb.id for pb in inv.registry.classes()]
        brief = build_brief(inv, det, tri, ranked, conf, self.config.llm_max_tool_calls)
        messages: list[dict] = [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": brief}]
        calls = turns = 0
        stop = None
        deadline = self.config.wall_clock_budget_s * 0.7
        try:
            while turns < self.config.llm_max_turns and self._tools_ok:
                if trace.elapsed_s() > deadline:
                    trace.log("guardrail", {"message": "LLM time budget reached; asking for the final diagnosis now"})
                    break
                turns += 1
                choice = self._chat(trace, f"investigate turn {turns}", messages, tools, None)
                if not self._tools_ok:
                    break  # the server has no tool support: go straight to a single-shot answer
                stop = choice.get("finish_reason")
                msg = choice.get("message") or {}
                if stop == "content_filter":
                    trace.log("guardrail", {"message": "the model's content filter stopped the reply; using the deterministic diagnosis"})
                    return {"error": "content_filter", "turns": turns, "tool_calls": calls}
                tcs = [tc for tc in (msg.get("tool_calls") or []) if isinstance(tc, dict) and tc.get("function")]
                if stop == "length":
                    tcs = []  # arguments may be cut off
                text = msg.get("content") or ""
                if isinstance(text, str) and text.strip():
                    trace.log("llm_thought", {"message": inv.redactor.redact(text.strip())[:1200]})
                if not tcs:
                    if text:
                        messages.append({"role": "assistant", "content": text})
                    break
                messages.append({"role": "assistant", "content": text or None, "tool_calls": tcs})
                for tc in tcs:
                    fn = tc["function"]
                    tid = tc.get("id") or f"call_{turns}_{calls}"
                    if calls >= self.config.llm_max_tool_calls:
                        out = "Tool budget exhausted. Finish your analysis with the evidence you have."
                    else:
                        calls += 1
                        try:
                            args = json.loads(fn.get("arguments") or "{}")
                        except ValueError:
                            args = None
                        if not isinstance(args, dict):
                            out = "Tool error: arguments were not a JSON object."
                        else:
                            out, _err = execute_tool(inv, fn.get("name", ""), args, "llm",
                                                     int(self.config.llm_tool_result_chars))
                    messages.append({"role": "tool", "tool_call_id": tid, "content": out})
            # final structured answer
            # the key list keeps servers without schema support on track (and json_object mode needs "JSON")
            final = (FINAL_INSTRUCTION + "\nReply with one JSON object only, with exactly these keys: "
                     + ", ".join(diagnosis_schema(class_ids)["required"]) + ".")
            if messages[-1]["role"] == "user":
                messages[-1] = {"role": "user", "content": f"{messages[-1]['content']}\n\n{final}"}
            else:
                messages.append({"role": "user", "content": final})
            choice = self._chat(trace, "final structured diagnosis", messages, tools, diagnosis_schema(class_ids))
            if choice.get("finish_reason") == "content_filter":
                return {"error": "content_filter", "turns": turns, "tool_calls": calls}
            msg = choice.get("message") or {}
            if msg.get("refusal"):
                return {"error": "refusal", "turns": turns, "tool_calls": calls}
            out = extract_json(msg.get("content") or "")
        except Exception as exc:  # never fatal: the deterministic diagnosis stands
            trace.log("guardrail", {"message": f"LLM investigator unavailable ({type(exc).__name__}: {str(exc)[:200]}); "
                                               "falling back to the deterministic diagnosis"})
            return {"error": type(exc).__name__, "turns": turns, "tool_calls": calls}
        out = sanitize_diagnosis(out, inv, class_ids)
        out["turns"], out["tool_calls"], out["stop_reason"] = turns, calls, stop
        log_outcome(trace, out, f"LLM ({self.endpoint})")
        return out


def api_key_from_env(var: str | None) -> str | None:
    return os.environ.get(var) if var else None
