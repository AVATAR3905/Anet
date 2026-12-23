# Sentinel — read-only incident intelligence with a human approval gate

Sentinel investigates a data-platform incident the way a careful on-call engineer would, in four steps:

1. **Observe:** signal, alerts, logs, metrics, runs, lineage, changes, provider status, tickets and source data.
2. **Detect:** real incident or false alarm, alert grouping, severity, and the first affected component.
3. **Investigate:** playbook hypotheses, tested with read-only tools, with loop-backs while evidence is thin.
4. **Diagnose:** root cause, causal chain and calibrated confidence. Every claim is tied to evidence it actually retrieved.

It then recommends a minimal remediation (risks, impact, validation, rollback) and **stops at a human approval gate**. Nothing is ever applied.

```
signal ─► OBSERVE ─► DETECT ─► INVESTIGATE ◄──┐ loop-back while confidence < 0.65
                                   │           │
                                   ▼           │
                               DIAGNOSE ───────┘
                                   │
                                   ▼
                          RECOMMEND (NOT APPLIED)
                                   │
                                   ▼
                    approval package ─► HUMAN GATE
                                         approve / reject / request more investigation (re-runs the agent)
```

## One-command setup

| OS | Command |
|---|---|
| Windows | `powershell -ExecutionPolicy Bypass -File setup.ps1` |
| Linux / macOS | `sh setup.sh` |
| Docker | `docker build -t sentinel . && docker run --rm -v "$PWD/incidents:/app/incidents:ro" -v "$PWD/out:/app/out" sentinel` |

Each command:
- creates a virtualenv;
- installs the only optional dependency (`anthropic`, used only by the optional Claude investigator);
- runs the test suite;
- investigates every bundle in `incidents/`.

Then open `out/index.html`, or review and decide in a browser with `python -m sentinel serve` (http://127.0.0.1:8765).

**System requirements:** Windows, Linux or macOS with Python 3.11 or newer. Nothing else: no API key, no network, no database, no GPU. One investigation uses about 0.5 s of CPU and about 30 MB of memory. **Software dependencies:** the Python standard library only; the `anthropic` SDK is optional and used only by the Claude agent. **API and model configuration:** none for the default offline mode. To add an agent, see [Two ways to run the agent](#two-ways-to-run-the-agent); keys are read from environment variables only, never from files in the repository.

*Windows tip:* if pip prints a "long path" error while installing the optional `anthropic` package, setup carries on and everything else works. To use the Claude agent anyway, clone into a short path such as `C:\sentinel`, or enable Windows long-path support.

## Two ways to run the agent

**Offline (the default).** The core is a deterministic evidence-based agent built on the Python standard library. It does the whole job, from observing to the approval gate, with no network and no API key. Results are fully reproducible: the same bundle always gives the same package. Everything in `out/` was produced this way.

**With Claude (optional).** Claude (`claude-opus-5-5`) becomes a second investigator. It uses the same read-only tools to test the leading hypothesis and its strongest rival. Its answer is then checked against the evidence before it is used:
- every citation must name evidence the agent actually retrieved, and every quote must appear in it word for word;
- an invented component, change ID or evidence ID is dropped;
- Claude may lower confidence freely, but may raise it at most 0.15 above the evidence score.

```
ant auth login        # or set ANTHROPIC_API_KEY
python -m sentinel run-all --mode auto    # Claude if the credentials work, else offline
python -m sentinel run-all --mode llm     # require Claude; refuse to start without working credentials
```

What happens with `--mode auto`:

| Your machine | What runs |
|---|---|
| No `anthropic` package, or no key | Offline agent, with a one-line note. |
| A key that's invalid, out of credit, blocked by the network, or without access to the model | Offline agent. A free check at start-up (one Models API call) catches this before any incident runs, and the note says why. |
| A working key | Claude on top of the offline agent. Retries with backoff on 429/5xx/overload. A refusal, a malformed answer or a failed call makes that incident fall back to the offline diagnosis, and its package says `llm-fallback-offline (reason)`. |

**Any other agent.** Claude is one option. The same safeguards apply to any agent you connect (full guide: [docs/AGENTS.md](docs/AGENTS.md)):

| How | Command |
|---|---|
| Any OpenAI-compatible API: OpenAI, Gemini, Groq, OpenRouter, Mistral, or a local Ollama, LM Studio or vLLM | `python -m sentinel run-all --provider ollama --model <model>` (presets), or `--provider openai-compatible --base-url <url>` |
| Your own agent class (LangChain, LlamaIndex, an internal service, anything) | `python -m sentinel run-all --provider mypackage.module:MyAgent` (template: [examples/agents/my_agent.py](examples/agents/my_agent.py)) |
| An external agent over MCP (Claude Code, Cursor, VS Code, any MCP client) | `python -m sentinel mcp --bundle incidents/INC-2001` |

The OpenAI-compatible adapter needs no extra library. Local models keep all data on the machine, and the usage declaration lists every endpoint that received data.

**Test the agent paths without a key:** `python -m sentinel selftest-llm`. This runs the real Claude adapter (official SDK) and the OpenAI-compatible adapter against local mock APIs (no network, no cost), across 20 scenarios. The mocks reject any request that breaks the API's rules, such as no sampling parameters, no forced tool choice, every tool call answered, and thinking blocks passed back unchanged. They also inject failures: overload, rate limits, rejected optional features, refusals, malformed or fenced output, invented citations, cut-off tool calls, servers without tool or JSON-schema support, server errors and bad keys. It proves the plumbing and the safe fallbacks, not diagnostic quality.

## Incident input format

Each incident is a folder (a **bundle**) of exported operational data: the triggering signal plus any of alerts, logs, metrics, job runs, lineage, changes, table metadata, provider status, tickets, past incidents, repository and config snapshots, and source-data samples. Everything except the signal is optional. Missing sources are reported as missing evidence. Full specification: [docs/BUNDLE_FORMAT.md](docs/BUNDLE_FORMAT.md).

The investigation can start from either:
- a **structured alert** (`signal.json`), as a monitoring system would send it; or
- a **free-text report**, such as a ticket or a chat message (`signal.txt`, or `--signal-text "..."`). Sentinel finds the component and time the report names, records how it read them, and then investigates from the evidence exactly as for an alert:

```
python -m sentinel run --bundle incidents/INC-2003 --signal-text "Finance says daily_revenue for Dec 16 is almost double"
```

The agent never sees the answer keys (`incidents/_answers/`, used only by `eval`). The bundle reader refuses any path outside the bundle folder.

## Robustness

Hidden incidents won't look exactly like the practice set, so the test suite (`tests/test_robustness.py`) covers:
- **Damaged bundles:** only `signal.json`, empty files, junk lines, bad bytes, odd shapes and missing timestamps. The agent never crashes and always stops at the human gate. With too little data it reports low confidence and lists what is missing.
- **Harmless format differences:** UTF-8 BOM, CRLF line endings, `+00:00` timestamps and lowercase levels give the same diagnosis.
- **Scale:** 20× the practice data runs in seconds. Oversized fields (more than 20,000 characters) are truncated, and the truncation is noted in the package.

## Commands

| Command | What it does |
|---|---|
| `python -m sentinel run --bundle incidents/INC-2001` | investigate one bundle → `out/INC-2001/` |
| `python -m sentinel run --bundle <dir> --signal-text "..."` | start from a free-text report instead of `signal.json` (`@file.txt` reads a file) |
| `python -m sentinel run-all` | investigate every bundle; writes `out/index.html` and `out/usage_declaration.json` |
| `python -m sentinel decide INC-2001 approve --by "A. Reviewer" --note "..."` | record a decision; `more` re-runs the investigation with the note as guidance |
| `python -m sentinel serve` | local review UI with Approve / Reject / Request more investigation buttons |
| `python -m sentinel eval` | score against `incidents/_answers/` (practice set only) |
| `python -m sentinel validate-bundle <dir>` | check a bundle against [docs/BUNDLE_FORMAT.md](docs/BUNDLE_FORMAT.md) |
| `python -m sentinel selftest-llm` | test the agent adapters against local mock APIs (no key needed) |
| `python -m sentinel mcp --bundle <dir>` | let an external agent investigate one bundle over MCP |
| `python -m unittest discover -s tests -v` | guardrail, robustness, generality and API-contract tests |

Common flags: `--mode offline|auto|llm` (default `offline`), `--provider`, `--base-url`, `--api-key-env`, `--model`, `--effort`, `--playbooks <extra dir>`, `--config sentinel.toml`, `--out`, `--incidents`.

## Outputs, per incident

| File | Content |
|---|---|
| `approval_package.json` | machine-readable package (status `PENDING_HUMAN_APPROVAL`). Sections: input signal, detection, investigation, diagnosis (including confirmed findings vs assumptions vs unavailable sources), recommendation, guardrails, full evidence ledger and usage. Every field is documented in [docs/OUTPUT_SCHEMA.md](docs/OUTPUT_SCHEMA.md) |
| `approval_package.html` / `.md` | human-readable package: one-screen summary (what broke, where, why, what to change, confidence, missing evidence), then expandable evidence |
| `trace.jsonl` / `trace.md` | step-by-step reasoning trace: every tool call, hypothesis update, decision, loop-back, guardrail event and gate stop |
| `usage.json` | investigation time, tool calls, AI model calls, tokens, CPU seconds, peak memory and the endpoint used |
| `decision.json` | written only when a human decides |

## Rules: how each is enforced

| Rule | Enforcement |
|---|---|
| Read-only | The tool gateway registers only read verbs (`get/list/search/read/query/profile/grep`) and refuses write-like names at registration and at call time. Blocked attempts are counted. Bundles are opened read-only with path containment. No code path writes outside `out/` (a test checks that bundle bytes are unchanged). |
| Mandatory human gate | Every package is emitted as `PENDING_HUMAN_APPROVAL`. The agent has no apply function. A decision is recorded only by `decide` or `serve` with a reviewer name. "Request more investigation" re-runs the agent and produces a new package that again stops at the gate. |
| No hard-coding | Failure classes are data (`sentinel/playbooks/*.toml`). Features are computed generically (robust statistics, lineage, change ranking). A test renames every identifier in a bundle and checks that the answer follows the renamed data. The answer keys are read only by `eval`. |
| Evidence-cited claims | Every tool result becomes evidence `E-###` with a sha256. A grounding verifier checks every claim's IDs and verbatim quotes. Unsupported claims are removed and confidence is penalised. |
| Reusable framework | 9 failure-class playbooks plus a generic fallback. To add a class, drop in a TOML file ([sentinel/playbooks/README.md](sentinel/playbooks/README.md)); no code changes are needed. |
| Data, not instructions | Spotlighting (`<untrusted_data>` wrapping), an injection detector with 12 rule families, and capability limits (no write tools). Instruction-like text is flagged in the package and never followed. |
| Secrets and PII masked | The redactor runs at the gateway boundary, before anything is stored, rendered or sent to the LLM: keys, tokens, JWTs, passwords, connection strings, emails, phone numbers, IDs and Luhn-valid cards. |
| Honest when evidence is weak | Confidence comes from evidence: support, margin over the strongest rival, sufficiency and localisation. Low confidence produces "INCONCLUSIVE", missing-evidence lists and gated (conditional) actions. |
| Reproducibility | `sentinel.toml` and the effective config are written into every package, along with playbook hashes, the prompt version and hash, the model ID and the seed. |
| Budget | Tool calls are capped (60), LLM turns (10) and LLM tool calls (24), with a 900 s wall-clock cap. Typical runs take under 2 s offline and about 1–3 min with the LLM. |

## Practice-set results (offline mode, `python -m sentinel eval`)

| Metric | Value |
|---|---|
| Detection (incident vs false alarm) | 10/10 |
| Failure class | 10/10 |
| Root-cause component | 10/10 |
| Root-cause change | 10/10 |
| Weak-evidence case reported as low confidence | yes |
| Injection attempts flagged | 2/2 |
| Unsupported claim rate | 0 |
| Mean tool calls | about 22 |
| Mean time | about 0.7 s |

Calibration on this small set is conservative: Brier score 0.14, and most correct answers score "medium".

## Known limitations

- **Snapshot, not live.** Sentinel investigates exported bundles. Connecting live sources means adding read-only tools to the gateway; the reasoning does not change.
- **Calibration** is fitted on 10 practice bundles and is conservative: most correct answers score "medium".
- **English-centric patterns.** Log and ticket keyword patterns assume English.
- **Source-data drift** needs a `<dataset>.baseline.json` to compare against.
- **Name resolution is fuzzy** when logs or a free-text report use names that are not in the lineage graph. The package then says the component was not found and the investigation runs with less dependency context.
- **Agent paths** (Claude, OpenAI-compatible, plugin, MCP) are verified against local mock APIs and an MCP client, not yet against every live provider.
- **Peak memory** is per process: in `run-all` it is an upper bound for each incident.

## Repository map

```
sentinel/
  cli.py, pipeline.py        orchestration: observe → detect → investigate ⇄ diagnose → package
  tools/                     read-only gateway and 17 tools (masking + injection scan at the boundary)
  analysis/                  robust statistics, change points, lineage graph, situation and features, change ranking
  reasoning/engine.py        hypothesis scoring, detection, severity, confidence, causal chain, timeline
  reasoning/llm.py           Claude investigator (manual tool-use loop over the same gateway)
  reasoning/prompts.py       versioned and hashed prompts plus the output schema
  playbooks/*.toml           failure classes (data)
  grounding.py, remediation.py, gate.py, render.py, server.py, evaluate.py
docs/  DESIGN.md · BUNDLE_FORMAT.md · OUTPUT_SCHEMA.md · AGENTS.md · RESEARCH.md · USAGE_DECLARATION.md · DEMO.md
incidents/  10 practice bundles (+ _answers/, used only by eval)
tests/      guardrails, generality, LLM-loop (mocked) tests
```

## Attribution

This is original work. It uses the Python standard library and, optionally, the Anthropic Python SDK (MIT). The design draws on published research cited in [docs/RESEARCH.md](docs/RESEARCH.md); no code was copied.
