# Connecting any agent

Sentinel's core is a deterministic, offline investigator. Any AI agent can be added on top of it as a second investigator. Whichever agent you connect, it:
- sees the same **read-only** tools through the same gateway (masking, injection flags, evidence IDs, budget, audit trace);
- has its answer **sanitized and grounded** against the evidence that was actually retrieved;
- can lower confidence freely, but raise it at most 0.15 above the evidence score;
- **stops at the human gate**, because no agent can approve or apply anything.

If an agent is unavailable, fails, refuses or returns something unusable, that incident falls back to the deterministic diagnosis. Its package then says `llm-fallback-offline (reason)`.

There are three ways to connect an agent.

## 1. A model behind an API (one flag)

```
python -m sentinel run-all --provider <provider> --model <model-id>
```

| `--provider` | Endpoint (override with `--base-url`) | Key variable (override with `--api-key-env`) |
|---|---|---|
| `anthropic` | Anthropic Messages API, official SDK | `ANTHROPIC_API_KEY` or `ant auth login` |
| `openai` | `https://api.openai.com/v1` | `OPENAI_API_KEY` |
| `gemini` | `https://generativelanguage.googleapis.com/v1beta/openai` | `GEMINI_API_KEY` |
| `groq` | `https://api.groq.com/openai/v1` | `GROQ_API_KEY` |
| `openrouter` | `https://openrouter.ai/api/v1` | `OPENROUTER_API_KEY` |
| `mistral` | `https://api.mistral.ai/v1` | `MISTRAL_API_KEY` |
| `ollama` | `http://localhost:11434/v1` | none (local) |
| `lmstudio` | `http://localhost:1234/v1` | none (local) |
| `vllm` | `http://localhost:8000/v1` | none (local) |
| `openai-compatible` | any URL you give with `--base-url` | `--api-key-env NAME` if the server needs one |

Every provider except `anthropic` uses one adapter for the OpenAI-compatible Chat Completions format (`sentinel/reasoning/openai_compat.py`). It is standard library only, with nothing to install. Servers differ in which optional features they accept, so the adapter adjusts by itself:
- **Answer format:** strict JSON schema, then JSON mode, then plain text with the JSON extracted.
- **Token limit:** `max_tokens`, then `max_completion_tokens`, then no limit.
- **Models without tool support:** a single-shot second opinion from the brief alone.
- **Errors:** retries with backoff on 429/5xx.

Name the model yourself (`--model`); presets don't choose one. Keys are read from environment variables, never from files. `sentinel.toml` stores only the variable's *name*.

Naming a provider turns on `--mode auto`, which uses the agent if its start-up check passes and otherwise runs offline. Add `--mode llm` to require the agent instead. The same settings can live in `sentinel.toml` (`provider`, `model`, `base_url`, `api_key_env`).

Examples:
```
ollama pull <model> && python -m sentinel run-all --provider ollama --model <model>          # fully local
python -m sentinel run-all --provider openai --model <model>                                 # OPENAI_API_KEY set
python -m sentinel run-all --provider openai-compatible --base-url http://gpu-box:8000/v1 --model <model>
```

## 2. Your own agent class (any framework, any model)

```
python -m sentinel run-all --provider mypackage.module:MyAgent
```

The class needs two methods and three string attributes. There is no base class to inherit from.

```python
class MyAgent:
    provider = "my-agent"          # shown in packages and the usage declaration
    endpoint = "where data goes"   # e.g. "local", a hostname
    def __init__(self, config): self.model = "..."
    def preflight(self) -> str | None: ...       # None = usable; else a reason (Sentinel runs offline)
    def investigate(self, inv, det, tri, ranked, conf) -> dict: ...
        # return the structured diagnosis (keys of prompts.diagnosis_schema), or {"error": "..."}
```

`sentinel/reasoning/common.py` provides the rest:
- `build_brief`: the pre-analysis as text;
- `tool_specs`: the read-only tools as JSON schemas;
- `execute_tool`: runs a tool through the gateway;
- `sanitize_diagnosis` and `log_outcome`.

[`examples/agents/my_agent.py`](../examples/agents/my_agent.py) is a complete, runnable template. Wrap LangChain, LlamaIndex, CrewAI, an internal service or a local model inside `investigate`, and route every tool call through `execute_tool`.

## 3. An external agent over MCP (the agent drives)

```
python -m sentinel mcp --bundle /abs/path/incidents/INC-2001 --out /abs/path/out
```

This starts a Model Context Protocol server on stdio for one incident. Register it in any MCP client: Claude Code, Claude Desktop, Cursor, VS Code, Cline, Goose, or agent frameworks with MCP adapters. Install the package once (`pip install -e .`) so the `sentinel` command works from any directory.

- Claude Code: `claude mcp add sentinel -- sentinel mcp --bundle /abs/path/incidents/INC-2001 --out /abs/path/out`
- Clients configured with JSON:
  ```json
  {"mcpServers": {"sentinel": {"command": "sentinel",
     "args": ["mcp", "--bundle", "/abs/path/incidents/INC-2001", "--out", "/abs/path/out"]}}}
  ```

The agent sees:
- `get_brief`;
- the read-only tools, each marked `[read-only]` (anything else it calls is refused and counted as a blocked write);
- `submit_diagnosis`, with the same JSON schema as the built-in agents.

On submit, Sentinel reports which references it dropped. It then writes the approval package as `PENDING_HUMAN_APPROVAL`, and `get_result` returns the package's location. If the agent disconnects without submitting, the deterministic diagnosis is used.

## Testing a connection without keys

```
python -m sentinel selftest-llm
```

This runs the Anthropic adapter and the OpenAI-compatible adapter against local mock servers, with no network and no cost. The mocks reject requests that break each API's rules and reproduce how real servers differ, for example no JSON-schema support, `max_completion_tokens` only, no tools, fenced JSON, 429/500 errors and bad keys. That proves the plumbing and the fallbacks, not diagnostic quality. `tests/test_providers.py` and `tests/test_mcp.py` cover plugins and MCP the same way.

## Data protection

Whatever the agent, it receives only gateway output, which is already masked (`[REDACTED:kind#fp]`). The usage declaration (`out/usage_declaration.json`) lists every provider and endpoint that received data. Local providers (`ollama`, `lmstudio`, `vllm`, a plugin, or MCP on your machine) keep everything inside the approved environment.
