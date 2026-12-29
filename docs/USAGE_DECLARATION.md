# Usage declaration

| Item | Value |
|---|---|
| Agent | Anet 1.0.0 (`anet/__init__.py`) |
| Reasoning modes | `offline` (default): deterministic evidence reasoner, no model, no network. `llm`: Claude investigator plus the deterministic reasoner; refuses to start without working credentials. `auto`: `llm` if a start-up check of the credentials succeeds, else `offline`. |
| Model | Default agent: `claude-opus-5-5` (configurable via `anet.toml`, `--model` or `ANET_MODEL`), with adaptive thinking (API default) and `output_config.effort = "high"`. Other agents: any OpenAI-compatible model (`--provider` plus `--model`), your own agent class, or an external agent over MCP (see [AGENTS.md](AGENTS.md)). Each package records `agent.provider`, `agent.model` and `agent.endpoint`. `out/usage_declaration.json` lists every endpoint that received (masked) data. |
| Refusal fallback | Server-side, `fallbacks="default"` with beta header `server-side-fallback-2026-07-01`. The model actually used is recorded per call in `trace.jsonl` (`llm_call.model`). |
| Prompts | `anet/reasoning/prompts.py`, with `PROMPT_VERSION` and a hash. The output JSON schema is in the same file. |
| Seeds / determinism | The deterministic reasoner is fully deterministic: same bundle and config give the same package, except timestamps. `seed = 7` is recorded. The Claude API exposes no sampling seed on this model; LLM-mode variance is bounded by evidence-anchored confidence blending (the LLM can raise confidence by at most +0.15). |
| Configuration | `anet.toml`. The effective config is embedded in every package (`agent.config`) together with playbook file hashes. |
| External services | **Offline mode: none.** With an agent: only the endpoint of the provider you chose (Anthropic Messages API by default; an OpenAI-compatible server, a local model or your own agent otherwise). It receives only redacted evidence; secrets and personal data are masked at the tool gateway before any model call. `out/usage_declaration.json` lists every endpoint actually used. |
| Libraries | Python standard library. Optional: `anthropic` Python SDK (MIT). |
| Token, tool-call and compute totals | Generated per run in `out/usage_declaration.json` (aggregate and per incident) and `out/<id>/usage.json`. Fields: total investigation time (wall clock), AI model invocations (`llm_calls`, per model), tool calls (total, by tool, by actor), blocked write attempts, input/output/cache tokens, and compute (`cpu_seconds` per incident, process peak memory, CPU count, Python version, platform). |

## Totals for the practice set (offline run)

These are reproduced by `python -m anet run-all --mode offline`. The authoritative numbers are in `out/usage_declaration.json`.

| Metric | Value |
|---|---|
| Incidents | 10 |
| Tool calls | 228 in total (about 23 per incident) |
| LLM calls / tokens | 0 / 0 |
| Investigation time | about 1.4 s in total on a laptop (about 0.14 s per incident) |
| Compute | about 1.3 s of CPU in total, about 31 MB peak memory |

For an LLM-mode submission, run `python -m anet run-all --mode llm` and attach the generated `out/usage_declaration.json`. It lists the models and per-incident token counts.
