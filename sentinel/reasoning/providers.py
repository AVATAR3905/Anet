"""Which agent investigates alongside the deterministic reasoner: one switch, any provider.

    provider = "anthropic"                      Claude via the official SDK (default when enabled)
    provider = "openai" | "gemini" | "ollama" | "lmstudio" | "vllm" | "groq" | "openrouter" | "mistral"
                                                presets of the OpenAI-compatible adapter
    provider = "openai-compatible"              any other compatible server: set base_url (+ api_key_env)
    provider = "mypackage.module:MyAgent"       your own agent class (see docs/AGENTS.md)

External agents that prefer to drive the investigation themselves connect over MCP instead:
`python -m sentinel mcp --bundle <dir>` (see sentinel/mcp_server.py).

The presets only fill in a base URL and the usual key variable; every value can be overridden
with --base-url / --api-key-env or in sentinel.toml. No preset picks a model for you: name one.
"""
from __future__ import annotations

import importlib
import os
from typing import Any

from sentinel.config import AgentConfig

# name: (base_url, api-key environment variable or None for local servers)
PRESETS: dict[str, tuple[str, str | None]] = {
    "openai": ("https://api.openai.com/v1", "OPENAI_API_KEY"),
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/openai", "GEMINI_API_KEY"),
    "ollama": ("http://localhost:11434/v1", None),
    "lmstudio": ("http://localhost:1234/v1", None),
    "vllm": ("http://localhost:8000/v1", None),
    "groq": ("https://api.groq.com/openai/v1", "GROQ_API_KEY"),
    "openrouter": ("https://openrouter.ai/api/v1", "OPENROUTER_API_KEY"),
    "mistral": ("https://api.mistral.ai/v1", "MISTRAL_API_KEY"),
}
DEFAULT_MODEL = "claude-opus-5-5"


class ProviderError(Exception):
    """The configured agent cannot be used here (reason is user-facing)."""


# The interface every agent implements (duck-typed; no base class needed).
#   provider: str                 short name shown in packages and the usage declaration
#   model: str                    model or agent identifier
#   endpoint: str                 where data is sent ("local", a hostname, ...), for the usage declaration
#   preflight() -> str | None     None when usable, else a short reason; must not raise
#   investigate(inv, det, tri, ranked, conf) -> dict
#       the structured diagnosis (keys of prompts.diagnosis_schema), or {"error": "..."} to fall back.
#       Use reasoning.common.execute_tool for every tool call and sanitize_diagnosis on the answer.
REQUIRED = ("preflight", "investigate")


def describe() -> str:
    return ("anthropic, " + ", ".join(PRESETS) + ", openai-compatible (with --base-url), or module:Class")


def create(config: AgentConfig) -> Any:
    """Build the configured agent or raise ProviderError with a user-facing reason."""
    name = (config.provider or "anthropic").strip()
    if name == "anthropic":
        from sentinel.reasoning.llm import ClaudeInvestigator, llm_available
        if not llm_available():
            raise ProviderError("install `anthropic` and run `ant auth login` or set ANTHROPIC_API_KEY")
        try:
            return ClaudeInvestigator(config)
        except Exception as exc:
            raise ProviderError(f"{type(exc).__name__}: {str(exc)[:160]}") from None

    if name in PRESETS or name in ("openai-compatible", "openai_compat", "custom"):
        from sentinel.reasoning.openai_compat import OpenAICompatInvestigator
        base, key_var = PRESETS.get(name, ("", None))
        base = config.base_url or base
        key_var = config.api_key_env or key_var
        if not base:
            raise ProviderError("provider 'openai-compatible' needs --base-url (e.g. http://localhost:8000/v1)")
        if config.model == DEFAULT_MODEL:
            raise ProviderError(f"choose a model for provider '{name}' with --model (or `model` in sentinel.toml)")
        key = os.environ.get(key_var) if key_var else None
        if key_var and not key:
            raise ProviderError(f"set {key_var} (the API key for {name}), or pass --api-key-env NAME")
        return OpenAICompatInvestigator(config, base, key, preset=name if name in PRESETS else "custom")

    if ":" in name:
        mod_name, _, cls_name = name.partition(":")
        try:
            cls = getattr(importlib.import_module(mod_name), cls_name)
        except (ImportError, AttributeError) as exc:
            raise ProviderError(f"cannot load agent '{name}': {exc}") from None
        try:
            agent = cls(config)
        except Exception as exc:
            raise ProviderError(f"agent '{name}' failed to start: {type(exc).__name__}: {str(exc)[:160]}") from None
        missing = [m for m in REQUIRED if not callable(getattr(agent, m, None))]
        if missing:
            raise ProviderError(f"agent '{name}' lacks {', '.join(missing)}() (see docs/AGENTS.md)")
        for attr, default in (("provider", name), ("model", getattr(agent, "model", None) or cls_name),
                              ("endpoint", "unspecified")):
            if not getattr(agent, attr, None):
                setattr(agent, attr, default)
        return agent

    raise ProviderError(f"unknown provider '{name}'. Use one of: {describe()}")
