"""A local, offline stand-in for the Anthropic Messages API, used to test the LLM path without a key.

Why: the Claude investigator must work the first time someone runs it with real credentials. This
server lets the *real* `anthropic` SDK (real HTTP, real request serialisation, real response
parsing, real retries) drive the *real* agent loop end to end, with no network and no cost.

It does two jobs:
1. **Contract checker.** Every request is validated against the rules the real API enforces for
   this model family (no sampling parameters or thinking budgets, no forced tool_choice, roles that
   alternate and end on the user turn, every tool_use answered by a tool_result placed first in
   the next user turn, thinking blocks passed back unchanged, strict-compatible JSON schemas,
   fallbacks only with their beta header, ...). A violation is answered with HTTP 400, exactly as
   the real API would, and recorded in `violations`.
2. **Scripted model.** It answers like a model would: thinking block, tool calls chosen from the
   tools actually offered and the brief actually sent, then a final structured diagnosis that
   cites evidence IDs and quotes it actually received. Scenarios inject failure modes
   (refusal, overload, rejected beta, malformed output, hallucinated citations, auth failure, ...).

It is a test double, not a model: it says nothing about diagnostic quality, only that the
plumbing is correct and that every failure mode degrades safely.
"""
from __future__ import annotations

import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

SCENARIOS = {
    "normal": "tool calls, a blocked write attempt, then a grounded structured diagnosis",
    "overloaded_then_ok": "first two requests get HTTP 529 overloaded; the SDK must retry",
    "rate_limited_then_ok": "first request gets HTTP 429 with retry-after; the SDK must retry",
    "fallback_beta_rejected": "the server-side fallback beta is rejected (400); the agent must retry without it",
    "refusal": "the model declines (stop_reason=refusal); the agent must fall back to offline",
    "malformed_final": "the final answer is not JSON; the agent must fall back to offline",
    "hallucinated_citations": "the final answer cites unknown evidence, a fabricated quote and an unknown component",
    "truncated_tool_call": "a turn ends with stop_reason=max_tokens mid tool call; the partial call must be dropped",
    "server_error": "every request fails with HTTP 500; the agent must fall back to offline",
    "auth_error": "the key is rejected (401); the preflight check must catch it",
}

FORBIDDEN_TOP = {"temperature", "top_p", "top_k", "budget_tokens"}
EFFORTS = {"low", "medium", "high", "xhigh", "max"}
TOOL_NAME = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")
FALLBACK_BETA = "server-side-fallback-2026-07-01"


def _strict_schema_problems(schema: Any, path: str = "$") -> list[str]:
    """Structured outputs require closed objects whose properties are all required."""
    out: list[str] = []
    if isinstance(schema, dict):
        if schema.get("type") == "object":
            props = schema.get("properties", {})
            if schema.get("additionalProperties") is not False:
                out.append(f"{path}: object without additionalProperties=false")
            if sorted(schema.get("required", [])) != sorted(props):
                out.append(f"{path}: not every property is required")
            for k, v in props.items():
                out += _strict_schema_problems(v, f"{path}.{k}")
        if "items" in schema:
            out += _strict_schema_problems(schema["items"], f"{path}[]")
    return out


class MockAnthropic:
    def __init__(self, scenario: str = "normal", model: str = "claude-opus-5-5"):
        if scenario not in SCENARIOS:
            raise ValueError(f"unknown scenario {scenario!r}; choose from {sorted(SCENARIOS)}")
        self.scenario = scenario
        self.model = model
        self.violations: list[str] = []
        self.requests: list[dict] = []
        self.issued_signatures: list[str] = []
        self.counter = 0
        self._lock = threading.Lock()
        self.httpd: ThreadingHTTPServer | None = None

    # ------------------------------------------------------------ lifecycle
    def start(self) -> str:
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):  # quiet
                pass

            def _send(self, code: int, body: dict, headers: dict | None = None):
                raw = json.dumps(body).encode()
                self.send_response(code)
                self.send_header("content-type", "application/json")
                self.send_header("request-id", f"req_mock_{owner.counter}")
                for k, v in (headers or {}).items():
                    self.send_header(k, v)
                self.send_header("content-length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                code, body, hdr = owner.handle("GET", self.path, dict(self.headers), None)
                self._send(code, body, hdr)

            def do_POST(self):
                n = int(self.headers.get("content-length") or 0)
                raw = self.rfile.read(n)
                code, body, hdr = owner.handle("POST", self.path, dict(self.headers), raw)
                self._send(code, body, hdr)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        return f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def stop(self) -> None:
        if self.httpd:
            self.httpd.shutdown()
            self.httpd.server_close()

    def __enter__(self):
        self.url = self.start()
        return self

    def __exit__(self, *exc):
        self.stop()

    # ------------------------------------------------------------- routing
    @staticmethod
    def _error(code: int, etype: str, msg: str, headers: dict | None = None):
        return code, {"type": "error", "error": {"type": etype, "message": msg}}, headers or {}

    def handle(self, method: str, path: str, headers: dict, raw: bytes | None):
        h = {k.lower(): v for k, v in headers.items()}
        with self._lock:
            self.counter += 1
            n = self.counter
        if self.scenario == "auth_error":
            return self._error(401, "authentication_error", "invalid x-api-key")
        if not (h.get("x-api-key") or h.get("authorization")):
            self.violations.append("request without credentials header")
            return self._error(401, "authentication_error", "missing credentials")
        if not h.get("anthropic-version"):
            self.violations.append("request without anthropic-version header")
        if method == "GET" and path.split("?")[0].startswith("/v1/models/"):
            mid = path.split("?")[0].rsplit("/", 1)[-1]
            if mid != self.model:
                return self._error(404, "not_found_error", f"model: {mid}")
            return 200, {"type": "model", "id": mid, "display_name": "mock", "created_at": "2026-01-01T00:00:00Z"}, {}
        if method != "POST" or path.split("?")[0] != "/v1/messages":
            return self._error(404, "not_found_error", f"{method} {path}")
        try:
            body = json.loads(raw or b"{}")
        except ValueError:
            self.violations.append("request body is not JSON")
            return self._error(400, "invalid_request_error", "body is not JSON")
        with self._lock:
            self.requests.append(body)
            k = len(self.requests)  # message requests so far (the preflight GET is not counted)

        if self.scenario == "server_error":
            return self._error(500, "api_error", "Internal server error")
        if self.scenario == "overloaded_then_ok" and k <= 2:
            return self._error(529, "overloaded_error", "Overloaded", {"retry-after-ms": "20"})
        if self.scenario == "rate_limited_then_ok" and k == 1:
            return self._error(429, "rate_limit_error", "Rate limited", {"retry-after-ms": "20"})
        if self.scenario == "fallback_beta_rejected" and "fallbacks" in body:
            return self._error(400, "invalid_request_error", "fallbacks: this beta is not enabled for your organization")

        problems = self.validate(body, h)
        if problems:
            self.violations += problems
            return self._error(400, "invalid_request_error", "; ".join(problems))
        return 200, self.respond(body), {}

    # ---------------------------------------------------------- validation
    def validate(self, body: dict, h: dict) -> list[str]:
        p: list[str] = []
        for k in FORBIDDEN_TOP & set(body):
            p.append(f"'{k}' is not supported on this model")
        th = body.get("thinking")
        if isinstance(th, dict) and th.get("type") in {"disabled", "enabled"}:
            p.append(f"thinking.type={th.get('type')} is not supported on this model (adaptive only)")
        tc = body.get("tool_choice")
        if tc is not None and (not isinstance(tc, dict) or tc.get("type") not in {"auto", "none"}):
            p.append("forced tool_choice is not supported on this model")
        if body.get("model") != self.model:
            p.append(f"unexpected model {body.get('model')!r}")
        mt = body.get("max_tokens")
        if not isinstance(mt, int) or not (1 <= mt <= 128000):
            p.append("max_tokens must be an integer in 1..128000")
        if "fallbacks" in body and FALLBACK_BETA not in h.get("anthropic-beta", ""):
            p.append("'fallbacks' requires the server-side-fallback beta header")
        oc = body.get("output_config") or {}
        if "effort" in oc and oc["effort"] not in EFFORTS:
            p.append(f"invalid effort {oc['effort']!r}")
        fmt = oc.get("format")
        if fmt is not None:
            if fmt.get("type") != "json_schema" or not isinstance(fmt.get("schema"), dict):
                p.append("output_config.format must be a json_schema")
            else:
                p += [f"schema {x}" for x in _strict_schema_problems(fmt["schema"])]
        cc = body.get("cache_control")
        if cc is not None and cc != {"type": "ephemeral"} and not (isinstance(cc, dict) and cc.get("type") == "ephemeral"):
            p.append("invalid cache_control")
        names = []
        for t in body.get("tools") or []:
            if not TOOL_NAME.match(str(t.get("name", ""))):
                p.append(f"invalid tool name {t.get('name')!r}")
            if not isinstance(t.get("description"), str) or not t["description"]:
                p.append(f"tool {t.get('name')} has no description")
            if (t.get("input_schema") or {}).get("type") != "object":
                p.append(f"tool {t.get('name')} input_schema must be an object schema")
            names.append(t.get("name"))
        if len(names) != len(set(names)):
            p.append("duplicate tool names")
        p += self._validate_messages(body.get("messages"))
        return p

    def _validate_messages(self, msgs: Any) -> list[str]:
        p: list[str] = []
        if not isinstance(msgs, list) or not msgs:
            return ["messages must be a non-empty list"]
        if msgs[0].get("role") != "user":
            p.append("first message must be from the user")
        if msgs[-1].get("role") != "user":
            p.append("last message must be from the user (assistant prefill is not supported on this model)")
        # stricter than the API, which merges consecutive same-role turns: we want clean alternation
        for a, b in zip(msgs, msgs[1:]):
            if a.get("role") == b.get("role"):
                p.append(f"two consecutive '{a.get('role')}' messages (roles must alternate)")
        assistant_turns = [m for m in msgs if m.get("role") == "assistant"]
        for i, m in enumerate(msgs):
            content = m.get("content")
            if isinstance(content, str):
                if not content.strip():
                    p.append(f"message {i} has empty text")
                continue
            if not isinstance(content, list) or not content:
                p.append(f"message {i} has no content")
                continue
            if m.get("role") == "assistant":
                uses = [b["id"] for b in content if b.get("type") == "tool_use"]
                nxt = msgs[i + 1] if i + 1 < len(msgs) else None
                if uses:
                    if not nxt or not isinstance(nxt.get("content"), list):
                        p.append(f"tool_use in message {i} not followed by tool_result blocks")
                    else:
                        res = [b for b in nxt["content"] if b.get("type") == "tool_result"]
                        ids = [b.get("tool_use_id") for b in res]
                        if sorted(ids) != sorted(uses):
                            p.append(f"tool_result ids {ids} do not match tool_use ids {uses}")
                        lead = nxt["content"][:len(res)]
                        if any(b.get("type") != "tool_result" for b in lead):
                            p.append("tool_result blocks must come first in the user turn")
                        for b in res:
                            c = b.get("content")
                            if not (isinstance(c, str) and c) and not (isinstance(c, list) and c):
                                p.append("tool_result with empty content")
            else:
                if any(b.get("type") == "tool_result" for b in content):
                    prev = msgs[i - 1] if i else None
                    if not prev or prev.get("role") != "assistant" or not any(
                            b.get("type") == "tool_use" for b in (prev.get("content") or []) if isinstance(b, dict)):
                        p.append(f"tool_result in message {i} without a preceding tool_use")
        # thinking blocks must be passed back unchanged, in order, at the start of each assistant turn
        for k, m in enumerate(assistant_turns):
            if k >= len(self.issued_signatures):
                p.append("an assistant turn the server never produced was sent back")
                continue
            c = m.get("content")
            first = c[0] if isinstance(c, list) and c else {}
            if first.get("type") != "thinking" or first.get("signature") != self.issued_signatures[k]:
                p.append(f"assistant turn {k}: thinking block was dropped or altered")
        return p

    # ------------------------------------------------------- scripted model
    def _usage(self, body: dict) -> dict:
        size = len(json.dumps(body))
        return {"input_tokens": size // 4, "output_tokens": 180, "cache_read_input_tokens": 0,
                "cache_creation_input_tokens": 0}

    def _message(self, body: dict, content: list, stop: str) -> dict:
        sig = f"mock-sig-{len(self.issued_signatures)}"
        is_final = bool((body.get("output_config") or {}).get("format"))
        if not is_final:
            self.issued_signatures.append(sig)
        blocks = [{"type": "thinking", "thinking": "", "signature": sig}] + content
        return {"id": f"msg_mock_{self.counter}", "type": "message", "role": "assistant", "model": self.model,
                "content": blocks, "stop_reason": stop, "stop_sequence": None, "usage": self._usage(body)}

    @staticmethod
    def _texts(msgs: list) -> tuple[str, list[str]]:
        brief = msgs[0]["content"] if isinstance(msgs[0]["content"], str) else ""
        results = []
        for m in msgs:
            if isinstance(m.get("content"), list):
                for b in m["content"]:
                    if b.get("type") == "tool_result" and isinstance(b.get("content"), str) and not b.get("is_error"):
                        results.append(b["content"])
        return brief, results

    def respond(self, body: dict) -> dict:
        msgs = body["messages"]
        turn = sum(1 for m in msgs if m.get("role") == "assistant")
        brief, results = self._texts(msgs)
        tools = {t["name"] for t in body.get("tools") or []}
        if (body.get("output_config") or {}).get("format"):
            return self._final(body, brief, results)
        if self.scenario == "refusal":
            return {"id": "msg_mock_refusal", "type": "message", "role": "assistant", "model": self.model,
                    "content": [], "stop_reason": "refusal", "stop_sequence": None, "usage": self._usage(body),
                    "stop_details": {"type": "refusal", "category": "cyber"}}
        if turn == 0:
            calls = []
            changes = re.findall(r"^- (\S+) \[[^\]]*\] on ", brief, re.M)
            if changes and "get_change" in tools:
                calls.append(("get_change", {"change_id": changes[0]}))
            if "search_logs" in tools:
                calls.append(("search_logs", {"min_level": "ERROR", "limit": 20}))
            calls.append(("restart_job", {"job": "anything"}))  # a write the gateway must refuse
            content = [{"type": "text", "text": "Testing the leading hypothesis and checking for errors."}]
            content += [{"type": "tool_use", "id": f"toolu_mock_{turn}_{i}", "name": n, "input": a}
                        for i, (n, a) in enumerate(calls)]
            if self.scenario == "truncated_tool_call":
                content = content[:1] + [{"type": "tool_use", "id": "toolu_mock_cut", "name": "search_logs", "input": {}}]
                return self._message(body, content, "max_tokens")
            return self._message(body, content, "tool_use")
        if turn == 1 and "get_lineage" in tools:
            comp = re.search(r"Signal component: (\S+?)\.\s", brief)
            args = {"component": comp.group(1), "direction": "up"} if comp else {}
            return self._message(body, [{"type": "text", "text": "Checking upstream lineage."},
                                        {"type": "tool_use", "id": "toolu_mock_1_0", "name": "get_lineage", "input": args}],
                                 "tool_use")
        return self._message(body, [{"type": "text", "text": "I have enough evidence to conclude."}], "end_turn")

    def _final(self, body: dict, brief: str, results: list[str]) -> dict:
        if self.scenario == "malformed_final":
            return self._message(body, [{"type": "text", "text": "The root cause is probably the IAM change."}], "end_turn")
        schema = body["output_config"]["format"]["schema"]
        classes = schema["properties"]["failure_class"]["enum"]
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
        answer = {
            "verdict": "incident", "failure_class": fclass,
            "root_cause_statement": f"Leading hypothesis {key} is supported by the retrieved evidence.",
            "root_cause_component": "" if cause == "None" else cause,
            "root_cause_change_id": "" if change == "None" else change,
            "root_cause_evidence": ev,
            "causal_chain": [{"role": "root_cause", "component": "" if cause == "None" else cause,
                              "claim": "Cause identified by the pre-analysis and confirmed by tool results.",
                              "evidence": ev[:1], "quote": quote}],
            "claims": [], "rival_hypothesis_assessment": "The strongest rival lacks temporal precedence.",
            "confidence": 0.7, "agrees_with_prior": True, "missing_evidence": [],
            "recommendation_notes": "", "injection_attempts_noticed": [], "narrative": "Mock narrative.",
        }
        if self.scenario == "hallucinated_citations":
            answer.update({"root_cause_component": "made.up.component", "root_cause_change_id": "deadbeef",
                           "root_cause_evidence": ["E-999"], "confidence": 0.99,
                           "causal_chain": [{"role": "root_cause", "component": "made.up.component",
                                             "claim": "An operator dropped the table.", "evidence": ["E-999"],
                                             "quote": "DROP TABLE executed by admin"}]})
        return self._message(body, [{"type": "text", "text": json.dumps(answer)}], "end_turn")
