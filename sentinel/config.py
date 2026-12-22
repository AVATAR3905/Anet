"""Agent configuration (documented for reproducibility).

Load order: built-in defaults -> ``sentinel.toml`` (repo root or --config) -> environment
variables ``SENTINEL_<FIELD>`` -> CLI flags. The effective configuration is written into
every approval package and usage declaration.
"""
from __future__ import annotations

import os
import tomllib
from dataclasses import asdict, dataclass, fields
from pathlib import Path


@dataclass
class AgentConfig:
    # reasoning backend: "offline" (default: deterministic evidence-scoring reasoner, no network),
    # "auto" (add the Claude investigator if working credentials exist, else offline),
    # "llm" (require the Claude investigator; refuse to start without working credentials)
    mode: str = "offline"
    # which agent: "anthropic" | a preset (openai, gemini, ollama, lmstudio, vllm, groq, openrouter, mistral)
    # | "openai-compatible" (+ base_url) | "package.module:Class" (your own agent). See docs/AGENTS.md
    provider: str = "anthropic"
    base_url: str = ""                 # overrides the preset's URL (OpenAI-compatible providers)
    api_key_env: str = ""              # name of the env var holding the key (never the key itself)
    model: str = "claude-opus-5-5"
    effort: str = "high"
    max_tokens: int = 16000
    use_server_fallbacks: bool = True
    llm_timeout_s: int = 180           # per API request
    llm_max_retries: int = 3           # SDK retries on 429/5xx/connection errors (with backoff)
    llm_tool_result_chars: int = 12000  # cap on one tool result sent to the model (context hygiene)

    # budgets (rule 9: time and cost)
    max_tool_calls: int = 60           # hard cap across the whole investigation
    llm_max_turns: int = 10            # agentic tool-use turns for the LLM investigator
    llm_max_tool_calls: int = 24       # of max_tool_calls, how many the LLM may spend
    max_investigation_loops: int = 2   # diagnose -> investigate loop-backs
    wall_clock_budget_s: int = 900

    # investigation windows
    change_lookback_hours: int = 168
    widened_lookback_hours: int = 336
    lineage_depth: int = 4
    log_window_hours: int = 24

    # confidence calibration
    high_confidence: float = 0.75
    medium_confidence: float = 0.50
    loop_back_below: float = 0.65
    llm_weight: float = 0.55           # blend of LLM self-assessment vs evidence score

    # guardrails
    redact: bool = True
    seed: int = 7                      # used only for deterministic tie-breaking/ordering

    @classmethod
    def load(cls, path: str | None = None, **overrides) -> "AgentConfig":
        cfg = cls()
        candidates = [Path(path)] if path else [Path.cwd() / "sentinel.toml",
                                                 Path(__file__).resolve().parent.parent / "sentinel.toml"]
        for p in candidates:
            if p.is_file():
                with open(p, "rb") as fh:
                    data = tomllib.load(fh)
                cfg._apply(data.get("agent", data))
                break
        env = {f.name: os.environ[f"SENTINEL_{f.name.upper()}"] for f in fields(cls)
               if f"SENTINEL_{f.name.upper()}" in os.environ}
        cfg._apply(env)
        cfg._apply({k: v for k, v in overrides.items() if v is not None})
        return cfg

    def _apply(self, data: dict) -> None:
        for f in fields(self):
            if f.name not in data:
                continue
            raw = data[f.name]
            cur = getattr(self, f.name)
            try:
                if isinstance(cur, bool):
                    val = raw if isinstance(raw, bool) else str(raw).lower() in {"1", "true", "yes", "on"}
                elif isinstance(cur, int):
                    val = int(raw)
                elif isinstance(cur, float):
                    val = float(raw)
                else:
                    val = str(raw)
            except (TypeError, ValueError):
                continue
            setattr(self, f.name, val)

    def to_dict(self) -> dict:
        return asdict(self)
