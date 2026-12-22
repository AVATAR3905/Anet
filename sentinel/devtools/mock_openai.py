"""A local, offline stand-in for an OpenAI-compatible Chat Completions server (OpenAI, Gemini's
compatible endpoint, Ollama, vLLM, LM Studio, ...), to test the OpenAI-compatible adapter without a key.

Like mock_api.py it (1) validates every request against the wire format and answers violations
with HTTP 400, and (2) scripts a model that calls the tools offered and cites evidence it received.
Scenarios reproduce how real servers differ, so the adapter's step-by-step degradation is tested.
"""
from __future__ import annotations

import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from sentinel.devtools import mock_brain as brain
from sentinel.devtools.mock_api import _strict_schema_problems

SCENARIOS = {
    "normal": "tool calls, a blocked write attempt, then a strict json_schema answer",
    "json_schema_unsupported": "server rejects json_schema response_format; adapter must fall back to json_object",
    "max_tokens_rejected": "server wants max_completion_tokens; adapter must switch parameter",
    "no_tool_support": "model has no tool support (400); adapter must give a single-shot second opinion",
    "fenced_json": "final answer wrapped in ```json fences and prose; adapter must extract it",
    "rate_limited_then_ok": "first request gets HTTP 429 with retry-after; adapter must retry",
    "malformed_final": "final answer is not JSON; must fall back to offline",
    "hallucinated_citations": "final answer cites unknown evidence and an invented component",
    "server_error": "every chat request fails with HTTP 500; must fall back to offline",
    "auth_error": "the key is rejected (401); the start-up check must catch it",
}
TOOL_NAME = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")
FINAL_MARK = "exactly these keys"


class MockOpenAI:
    def __init__(self, scenario: str = "normal", model: str = "mock-model", require_key: bool = True):
        if scenario not in SCENARIOS:
            raise ValueError(f"unknown scenario {scenario!r}")
        self.scenario, self.model, self.require_key = scenario, model, require_key
        self.violations: list[str] = []
        self.requests: list[dict] = []
        self._lock = threading.Lock()
        self.httpd: ThreadingHTTPServer | None = None
        self.url = ""

    def __enter__(self):
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _go(self, method):
                n = int(self.headers.get("content-length") or 0)
                raw = self.rfile.read(n) if n else b""
                code, body, hdr = owner.handle(method, self.path, {k.lower(): v for k, v in self.headers.items()}, raw)
                out = json.dumps(body).encode()
                self.send_response(code)
                self.send_header("content-type", "application/json")
                for k, v in hdr.items():
                    self.send_header(k, v)
                self.send_header("content-length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

            def do_GET(self):
                self._go("GET")

            def do_POST(self):
                self._go("POST")

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}/v1"
        return self

    def __exit__(self, *exc):
        self.httpd.shutdown()
        self.httpd.server_close()

    @staticmethod
    def _err(code: int, msg: str, etype: str = "invalid_request_error", hdr: dict | None = None):
        return code, {"error": {"message": msg, "type": etype, "param": None, "code": None}}, hdr or {}

    # ---------------------------------------------------------------- routing
    def handle(self, method: str, path: str, h: dict, raw: bytes):
        if self.scenario == "auth_error":
            return self._err(401, "Incorrect API key provided", "invalid_api_key")
        if self.require_key and not h.get("authorization", "").startswith("Bearer "):
            self.violations.append("request without a Bearer token")
            return self._err(401, "missing bearer token", "invalid_api_key")
        p = path.split("?")[0]
        if method == "GET" and p == "/v1/models":
            return 200, {"object": "list", "data": [{"id": self.model, "object": "model", "owned_by": "mock"}]}, {}
        if method != "POST" or p != "/v1/chat/completions":
            return self._err(404, f"{method} {path} not found", "not_found")
        try:
            body = json.loads(raw or b"{}")
        except ValueError:
            self.violations.append("body is not JSON")
            return self._err(400, "body is not JSON")
        with self._lock:
            self.requests.append(body)
            k = len(self.requests)
        if self.scenario == "server_error":
            return self._err(500, "internal error", "server_error")
        if self.scenario == "rate_limited_then_ok" and k == 1:
            return self._err(429, "rate limited", "rate_limit_exceeded", {"retry-after": "0"})
        rf = body.get("response_format") or {}
        if self.scenario == "json_schema_unsupported" and rf.get("type") == "json_schema":
            return self._err(400, "response_format.type 'json_schema' is not supported by this model")
        if self.scenario == "max_tokens_rejected" and "max_tokens" in body:
            return self._err(400, "Unsupported parameter: 'max_tokens' is not supported with this model. "
                                  "Use 'max_completion_tokens' instead.")
        if self.scenario == "no_tool_support" and "tools" in body:
            return self._err(400, f"{self.model} does not support tools")
        problems = self.validate(body)
        if problems:
            self.violations += problems
            return self._err(400, "; ".join(problems))
        return 200, self.respond(body), {}

    # ------------------------------------------------------------- validation
    def validate(self, b: dict) -> list[str]:
        p: list[str] = []
        if b.get("model") != self.model:
            p.append(f"unexpected model {b.get('model')!r}")
        for key in ("max_tokens", "max_completion_tokens"):
            if key in b and (not isinstance(b[key], int) or b[key] < 1):
                p.append(f"{key} must be a positive integer")
        tc = b.get("tool_choice")
        if tc is not None and tc not in ("auto", "none", "required") and not isinstance(tc, dict):
            p.append("invalid tool_choice")
        if tc is not None and not b.get("tools"):
            p.append("tool_choice given without tools")
        for t in b.get("tools") or []:
            fn = t.get("function") or {}
            if t.get("type") != "function" or not TOOL_NAME.match(str(fn.get("name", ""))):
                p.append(f"invalid tool definition {fn.get('name')!r}")
            if (fn.get("parameters") or {}).get("type") != "object":
                p.append(f"tool {fn.get('name')} parameters must be an object schema")
        rf = b.get("response_format")
        if rf is not None:
            if rf.get("type") == "json_schema":
                js = rf.get("json_schema") or {}
                if not TOOL_NAME.match(str(js.get("name", ""))) or not isinstance(js.get("schema"), dict):
                    p.append("json_schema needs a name and a schema")
                elif js.get("strict"):
                    p += [f"strict schema {x}" for x in _strict_schema_problems(js["schema"])]
            elif rf.get("type") == "json_object":
                if not any("json" in str(m.get("content", "")).lower() for m in b.get("messages", [])):
                    p.append("json_object mode needs the word JSON in the messages")
            elif rf.get("type") != "text":
                p.append("invalid response_format type")
        msgs = b.get("messages")
        if not isinstance(msgs, list) or not msgs:
            return p + ["messages must be a non-empty list"]
        roles = [m.get("role") for m in msgs]
        if any(r not in ("system", "developer", "user", "assistant", "tool") for r in roles):
            p.append("unknown message role")
        first = next((r for r in roles if r not in ("system", "developer")), None)
        if first != "user":
            p.append("first non-system message must be from the user")
        if roles[-1] not in ("user", "tool"):
            p.append("last message must be from the user or a tool")
        pending: list[str] = []
        for i, m in enumerate(msgs):
            if m.get("role") == "assistant":
                if pending:
                    p.append(f"tool_calls {pending} were not answered before message {i}")
                pending = []
                for tc in m.get("tool_calls") or []:
                    fn = tc.get("function") or {}
                    if not tc.get("id") or tc.get("type") != "function" or not isinstance(fn.get("arguments"), str):
                        p.append("malformed tool_call in history")
                        continue
                    try:
                        json.loads(fn["arguments"])
                    except ValueError:
                        p.append("tool_call arguments are not valid JSON")
                    pending.append(tc["id"])
                if m.get("content") is None and not m.get("tool_calls"):
                    p.append(f"assistant message {i} has neither content nor tool_calls")
            elif m.get("role") == "tool":
                if m.get("tool_call_id") not in pending:
                    p.append(f"tool message {i} answers an unknown tool_call_id {m.get('tool_call_id')!r}")
                else:
                    pending.remove(m["tool_call_id"])
                if not isinstance(m.get("content"), str):
                    p.append(f"tool message {i} content must be a string")
            else:
                if pending:
                    p.append(f"tool_calls {pending} were not answered before message {i}")
                    pending = []
        if pending:
            p.append(f"tool_calls {pending} were never answered")
        return p

    # ---------------------------------------------------------------- model
    def _reply(self, b: dict, message: dict, finish: str) -> dict:
        size = len(json.dumps(b))
        return {"id": f"chatcmpl-mock{len(self.requests)}", "object": "chat.completion", "created": int(time.time()),
                "model": self.model, "choices": [{"index": 0, "message": {"role": "assistant", **message},
                                                  "finish_reason": finish}],
                "usage": {"prompt_tokens": size // 4, "completion_tokens": 150, "total_tokens": size // 4 + 150}}

    def respond(self, b: dict) -> dict:
        msgs = b["messages"]
        brief = next((m["content"] for m in msgs if m.get("role") == "user"), "") or ""
        results = [m["content"] for m in msgs if m.get("role") == "tool" and "<untrusted_data" in str(m.get("content"))]
        tools = {t["function"]["name"] for t in b.get("tools") or []}
        last_user = next((m.get("content") or "" for m in reversed(msgs) if m.get("role") == "user"), "")
        if FINAL_MARK in last_user:
            rf = b.get("response_format") or {}
            if rf.get("type") == "json_schema":
                classes = rf["json_schema"]["schema"]["properties"]["failure_class"]["enum"]
            else:
                m = re.search(r"Failure class ids: (.+)", brief)
                classes = [c.strip() for c in m.group(1).split(",")] if m else []
            if self.scenario == "malformed_final":
                return self._reply(b, {"content": "I think it was probably the IAM change."}, "stop")
            ans = json.dumps(brain.final_answer(brief, results, classes, self.scenario == "hallucinated_citations"))
            if self.scenario == "fenced_json":
                ans = f"Here is my diagnosis.\n```json\n{ans}\n```\nLet me know if you need more."
            return self._reply(b, {"content": ans}, "stop")
        turn = sum(1 for m in msgs if m.get("role") == "assistant")
        calls = brain.first_calls(brief, tools) if turn == 0 else (
            [c] if turn == 1 and (c := brain.second_call(brief, tools)) else [])
        if not calls:
            return self._reply(b, {"content": "I have enough evidence."}, "stop")
        tcs = [{"id": f"call_{turn}_{i}", "type": "function", "function": {"name": n, "arguments": json.dumps(a)}}
               for i, (n, a) in enumerate(calls)]
        return self._reply(b, {"content": None, "tool_calls": tcs}, "tool_calls")
