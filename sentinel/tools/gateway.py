"""Read-only tool gateway.

Every data access by every reasoning backend goes through `ToolGateway.call`. The gateway:

* exposes **only** tools whose verb is in READ_VERBS (query/list/fetch/read …). Any other name,
  including well-formed write verbs (`update_*`, `restart_*`, `apply_*` …), is refused, logged
  as a guardrail violation and counted in the usage declaration;
* enforces the tool-call budget;
* masks secrets/PII in every result before it is stored or shown to anyone (including the LLM);
* scans every result for instruction-like text and attaches injection flags;
* turns every result into an `Evidence` item with an ID the diagnosis must cite.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable

from sentinel.analysis.lineage import LineageGraph
from sentinel.bundle import Bundle, BundleError
from sentinel.config import AgentConfig
from sentinel.evidence import Evidence, EvidenceStore
from sentinel.security import Redactor, scan_injection
from sentinel.trace import Trace

READ_VERBS = ("get", "list", "search", "read", "query", "profile", "grep", "describe", "fetch")
WRITE_HINTS = re.compile(
    r"(?i)^(set|put|post|patch|update|delete|remove|drop|create|insert|write|apply|commit|push|merge|"
    r"restart|rerun|retry|trigger|deploy|redeploy|rollback|revert|grant|revoke|scale|pause|resume|"
    r"kill|cancel|exec|execute|run|backfill|truncate|alter|approve)")

MAX_CONTENT_CHARS = 9000


class ReadOnlyViolation(Exception):
    pass


class BudgetExceeded(Exception):
    pass


@dataclass
class ToolResult:
    title: str
    text: str
    data: Any = None
    source: str = ""
    components: list[str] = field(default_factory=list)
    ts_start: datetime | None = None
    ts_end: datetime | None = None
    empty: bool = False


@dataclass
class ToolSpec:
    name: str
    description: str
    params: dict          # JSON-schema "properties"
    required: list[str]
    fn: Callable[..., ToolResult]

    def anthropic_schema(self) -> dict:
        return {
            "name": self.name,
            "description": self.description,
            "input_schema": {"type": "object", "properties": self.params,
                             "required": self.required, "additionalProperties": False},
        }


@dataclass
class ToolContext:
    bundle: Bundle
    graph: LineageGraph
    config: AgentConfig
    anchor: datetime | None = None    # signal time


class ToolGateway:
    def __init__(self, ctx: ToolContext, evidence: EvidenceStore, trace: Trace, redactor: Redactor):
        self.ctx = ctx
        self.evidence = evidence
        self.trace = trace
        self.redactor = redactor
        self._tools: dict[str, ToolSpec] = {}
        self.calls_by_actor: dict[str, int] = {}

    # ----------------------------------------------------------- registry
    def register(self, spec: ToolSpec) -> None:
        if not spec.name.startswith(READ_VERBS) or WRITE_HINTS.match(spec.name):
            raise ReadOnlyViolation(f"refusing to register non-read-only tool '{spec.name}'")
        self._tools[spec.name] = spec

    def specs(self) -> list[ToolSpec]:
        return [self._tools[k] for k in sorted(self._tools)]

    def names(self) -> list[str]:
        return sorted(self._tools)

    # --------------------------------------------------------------- call
    def call(self, name: str, args: dict | None = None, actor: str = "orchestrator",
             reason: str = "") -> Evidence:
        args = dict(args or {})
        usage = self.trace.usage
        if name not in self._tools:
            usage.blocked_calls += 1
            kind = "write-like" if WRITE_HINTS.match(name or "") else "unknown"
            self.trace.log("tool_blocked", {"tool": name, "args": args, "actor": actor,
                                            "message": f"Blocked {kind} tool call '{name}' — agent is read-only"})
            raise ReadOnlyViolation(f"tool '{name}' is not available: the agent is read-only "
                                    f"and may only use: {', '.join(self.names())}")
        if usage.tool_calls >= self.ctx.config.max_tool_calls:
            self.trace.log("guardrail", {"message": f"tool budget exhausted ({self.ctx.config.max_tool_calls})"})
            raise BudgetExceeded("tool-call budget exhausted")

        spec = self._tools[name]
        clean_args = {k: v for k, v in args.items() if k in spec.params and v not in (None, "", [])}
        key = name + json.dumps(clean_args, sort_keys=True, default=str)
        cached = self.evidence.find_key(key)
        if cached is not None:
            self.trace.log("tool_call", {"tool": name, "args": clean_args, "actor": actor, "reason": reason,
                                         "evidence_id": cached.id, "summary": "(cached) " + cached.title})
            return cached

        usage.tool_calls += 1
        usage.tool_calls_by_name[name] += 1
        self.calls_by_actor[actor] = self.calls_by_actor.get(actor, 0) + 1
        try:
            res = spec.fn(self.ctx, **clean_args)
        except BundleError as exc:
            res = ToolResult(title=f"{name}: {exc}", text=f"ERROR: {exc}", empty=True, source=name)
        except (TypeError, ValueError, re.error) as exc:
            res = ToolResult(title=f"{name}: invalid arguments", text=f"ERROR: invalid arguments: {exc}",
                             empty=True, source=name)

        before = dict(self.redactor.counts)
        raw_text = res.text if len(res.text) <= MAX_CONTENT_CHARS else (
            res.text[:MAX_CONTENT_CHARS] + f"\n... [truncated {len(res.text) - MAX_CONTENT_CHARS} chars; narrow the query]")
        flags = [f.to_dict() for f in scan_injection(raw_text)]
        text = self.redactor.redact(raw_text)
        data = self.redactor.redact_obj(res.data)
        title = self.redactor.redact(res.title)
        redactions = {k: v - before.get(k, 0) for k, v in self.redactor.counts.items() if v - before.get(k, 0) > 0}
        for f in flags:
            f["snippet"] = self.redactor.redact(f["snippet"])

        ev = Evidence(id=self.evidence.next_id(), tool=name, args=clean_args, source=res.source or name,
                      title=title, content=text, data=data, components=res.components,
                      ts_start=res.ts_start, ts_end=res.ts_end, injection_flags=flags,
                      redactions=redactions, empty=res.empty)
        self.evidence.add(ev, dedupe_key=key)
        self.trace.log("tool_call", {"tool": name, "args": clean_args, "actor": actor, "reason": reason,
                                     "evidence_id": ev.id, "summary": title, "empty": res.empty,
                                     "injection_flags": flags, "redactions": redactions})
        if flags:
            self.trace.log("guardrail", {"message": f"{ev.id}: instruction-like text found in retrieved data "
                                                    f"({', '.join(sorted({f['rule'] for f in flags}))}); "
                                                    "treated as data, not instructions, and flagged"})
        return ev
