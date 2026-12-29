"""Step-by-step reasoning trace (deliverable 4) and usage accounting (deliverable 6)."""
from __future__ import annotations

import json
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class Usage:
    tool_calls: int = 0
    tool_calls_by_name: Counter = field(default_factory=Counter)
    blocked_calls: int = 0
    llm_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    models: Counter = field(default_factory=Counter)

    def add_llm(self, model: str, usage: Any) -> None:
        self.llm_calls += 1
        self.models[model] += 1
        if usage is None:
            return
        self.input_tokens += int(getattr(usage, "input_tokens", 0) or 0)
        self.output_tokens += int(getattr(usage, "output_tokens", 0) or 0)
        self.cache_read_tokens += int(getattr(usage, "cache_read_input_tokens", 0) or 0)
        self.cache_write_tokens += int(getattr(usage, "cache_creation_input_tokens", 0) or 0)

    def to_dict(self) -> dict:
        return {
            "tool_calls": self.tool_calls,
            "tool_calls_by_name": dict(sorted(self.tool_calls_by_name.items())),
            "blocked_write_attempts": self.blocked_calls,
            "llm_calls": self.llm_calls,
            "llm_models": dict(self.models),
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "cache_read_input_tokens": self.cache_read_tokens,
            "cache_creation_input_tokens": self.cache_write_tokens,
        }


class Trace:
    def __init__(self, incident_id: str) -> None:
        self.incident_id = incident_id
        self.steps: list[dict] = []
        self._t0 = time.monotonic()
        self.stage = "init"
        self.usage = Usage()

    def elapsed_s(self) -> float:
        return time.monotonic() - self._t0

    def set_stage(self, stage: str, note: str = "") -> None:
        self.stage = stage
        self.log("stage", {"stage": stage, "note": note})

    def log(self, kind: str, detail: dict) -> dict:
        step = {
            "seq": len(self.steps) + 1,
            "t_ms": int(self.elapsed_s() * 1000),
            "stage": self.stage,
            "kind": kind,
            **detail,
        }
        self.steps.append(step)
        return step

    # ------------------------------------------------------------- exports
    def write_jsonl(self, path: Path) -> None:
        with open(path, "w", encoding="utf-8") as fh:
            for s in self.steps:
                fh.write(json.dumps(s, default=str, ensure_ascii=False) + "\n")

    def to_markdown(self) -> str:
        icons = {"stage": "##", "tool_call": "-", "tool_blocked": "- **BLOCKED**",
                 "hypothesis_open": "- (H+)", "hypothesis_update": "- (H~)", "hypothesis_close": "- (H-)",
                 "decision": "- **DECISION**", "loop_back": "- **LOOP-BACK**", "llm_call": "- (LLM)",
                 "llm_thought": "- (LLM note)", "guardrail": "- **GUARDRAIL**", "gate": "- **GATE**",
                 "note": "-"}
        lines = [f"# Reasoning trace — {self.incident_id}", ""]
        for s in self.steps:
            k = s["kind"]
            if k == "stage":
                lines += ["", f"## [{s['t_ms'] / 1000:.1f}s] Stage: {s['stage']}" + (f" — {s['note']}" if s.get("note") else ""), ""]
                continue
            prefix = icons.get(k, "-")
            if k == "tool_call":
                arg = json.dumps(s.get("args", {}), ensure_ascii=False)
                lines.append(f"{prefix} `{s['tool']}({arg})` → **{s.get('evidence_id')}** {s.get('summary', '')}"
                             + (f"  ⚠ injection flags: {len(s['injection_flags'])}" if s.get("injection_flags") else ""))
            elif k.startswith("hypothesis"):
                lines.append(f"{prefix} **{s.get('hypothesis_id')}** {s.get('statement', '')} "
                             f"{('— ' + s['status']) if s.get('status') else ''} "
                             f"{('(score ' + format(s['score'], '.2f') + ')') if 'score' in s else ''} "
                             f"{('evidence ' + ', '.join(s['evidence'])) if s.get('evidence') else ''}".rstrip())
            elif k == "llm_call":
                lines.append(f"{prefix} {s.get('purpose', '')}: in={s.get('input_tokens')} out={s.get('output_tokens')} "
                             f"stop={s.get('stop_reason')}")
            else:
                body = s.get("message") or s.get("summary") or json.dumps(
                    {k2: v for k2, v in s.items() if k2 not in {"seq", "t_ms", "stage", "kind"}},
                    ensure_ascii=False, default=str)
                lines.append(f"{prefix} {body}")
        return "\n".join(lines) + "\n"
