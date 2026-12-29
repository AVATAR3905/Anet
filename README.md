# Anet — read-only incident intelligence with a human approval gate

Anet investigates a data-platform incident the way a careful on-call engineer would, in four steps:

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
| Docker | `docker build -t anet . && docker run --rm -v "$PWD/incidents:/app/incidents:ro" -v "$PWD/out:/app/out" anet` |

Each command:
- creates a virtualenv;
- installs the only optional dependency (`anthropic`, used only by the optional Claude investigator);
- runs the test suite;
- investigates every bundle in `incidents/`.

Then open `out/index.html`, or review and decide in a browser with `python -m anet serve` (http://127.0.0.1:8765).

**System requirements:** Windows, Linux or macOS with Python 3.11 or newer. Nothing else: no API key, no network, no database, no GPU. One investigation uses well under 1 s of CPU and about 30 MB of memory. **Software dependencies:** the Python standard library only; the `anthropic` SDK is optional and used only by the Claude agent. **API and model configuration:** none for the default offline mode. To add an agent, see [Two ways to run the agent](#two-ways-to-run-the-agent); keys are read from environment variables only, never from files in the repository.

*Windows tip:* if pip prints a "long path" error while installing the optional `anthropic` package, setup carries on and everything else works. To use the Claude agent anyway, clone into a short path such as `C:\anet`, or enable Windows long-path support.

## Two ways to run the agent

**Offline (the default).** The core is a deterministic evidence-based agent built on the Python standard library. It does the whole job, from observing to the approval gate, with no network and no API key. Results are fully reproducible: the same bundle always gives the same package. Everything in `out/` was produced this way.

**With Claude (optional).** Claude (`claude-opus-5-5`) becomes a second investigator. It uses the same read-only tools to test the leading hypothesis and its strongest rival. Its answer is then checked against the evidence before it is used:
- every citation must name evidence the agent actually retrieved, and every quote must appear in it word for word;
- an invented component, change ID or evidence ID is dropped;
- Claude may lower confidence freely, but may raise it at most 0.15 above the evidence score.

```
ant auth login        # or set ANTHROPIC_API_KEY
python -m anet run-all --mode auto    # Claude if the credentials work, else offline
python -m anet run-all --mode llm     # require Claude; refuse to start without working credentials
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
| Any OpenAI-compatible API: OpenAI, Gemini, Groq, OpenRouter, Mistral, or a local Ollama, LM Studio or vLLM | `python -m anet run-all --provider ollama --model <model>` (presets), or `--provider openai-compatible --base-url <url>` |
| Your own agent class (LangChain, LlamaIndex, an internal service, anything) | `python -m anet run-all --provider mypackage.module:MyAgent` (template: [examples/agents/my_agent.py](examples/agents/my_agent.py)) |
| An external agent over MCP (Claude Code, Cursor, VS Code, any MCP client) | `python -m anet mcp --bundle incidents/INC-2001` |

The OpenAI-compatible adapter needs no extra library. Local models keep all data on the machine, and the usage declaration lists every endpoint that received data.

**Test the agent paths without a key:** `python -m anet selftest-llm`. This runs the real Claude adapter (official SDK) and the OpenAI-compatible adapter against local mock APIs (no network, no cost), across 20 scenarios. The mocks reject any request that breaks the API's rules, such as no sampling parameters, no forced tool choice, every tool call answered, and thinking blocks passed back unchanged. They also inject failures: overload, rate limits, rejected optional features, refusals, malformed or fenced output, invented citations, cut-off tool calls, servers without tool or JSON-schema support, server errors and bad keys. It proves the plumbing and the safe fallbacks, not diagnostic quality.

## Incident input format

Each incident is a folder (a **bundle**) of exported operational data: the triggering signal plus any of alerts, logs, metrics, job runs, lineage, changes, table metadata, provider status, tickets, past incidents, repository and config snapshots, and source-data samples. Everything except the signal is optional. Missing sources are reported as missing evidence. Full specification: [docs/BUNDLE_FORMAT.md](docs/BUNDLE_FORMAT.md).

The investigation can start from either:
- a **structured alert** (`signal.json`), as a monitoring system would send it; or
- a **free-text report**, such as a ticket or a chat message (`signal.txt`, or `--signal-text "..."`). Anet finds the component and time the report names, records how it read them, and then investigates from the evidence exactly as for an alert:

```
python -m anet run --bundle incidents/INC-2003 --signal-text "Finance says daily_revenue for Dec 16 is almost double"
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
| `python -m anet run --bundle incidents/INC-2001` | investigate one bundle → `out/INC-2001/` |
| `python -m anet run --bundle <dir> --signal-text "..."` | start from a free-text report instead of `signal.json` (`@file.txt` reads a file) |
| `python -m anet run-all` | investigate every bundle; writes `out/index.html` and `out/usage_declaration.json`, then opens the review page in the browser (`--no-browser` to skip; skipped automatically outside a terminal) |
| `python -m anet decide INC-2001 approve --by "A. Reviewer" --note "..."` | record a decision; `more` re-runs the investigation with the note as guidance |
| `python -m anet serve` | local review page (opens the browser): queue with filters, one page per incident with the decision form, evidence search and safety checks |
| `python -m anet eval` | score against `incidents/_answers/` (practice set; `--incidents <dir>` for another set with `_answers/`) |
| `python -m anet stress` | perturbation benchmark: re-runs every practice bundle after renaming ids, shifting time, shuffling, adding noise, decoy changes and injections (answer must not change), and after deleting logs, changes, runs, lineage or code (answer must stay correct or say it is unsure) |
| `python -m anet validate-bundle <dir>` | check a bundle against [docs/BUNDLE_FORMAT.md](docs/BUNDLE_FORMAT.md) |
| `python -m anet selftest-llm` | test the agent adapters against local mock APIs (no key needed) |
| `python -m anet mcp --bundle <dir>` | let an external agent investigate one bundle over MCP |
| `python -m unittest discover -s tests -v` | guardrail, robustness, generality and API-contract tests |

Common flags: `--mode offline|auto|llm` (default `offline`), `--provider`, `--base-url`, `--api-key-env`, `--model`, `--effort`, `--playbooks <extra dir>`, `--config anet.toml`, `--out`, `--incidents`.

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
| Read-only | The tool gateway registers only read verbs (`get/list/search/read/query/profile/grep`) and refuses write-like names at registration and at call time. Blocked attempts are counted. Bundles are opened read-only with path containment. No code path writes outside `out/`. Every package carries a SHA-256 fingerprint of the whole bundle taken before and after the run (`guardrails.read_only.bundle_fingerprint`), so a reviewer can see that nothing was modified. |
| Mandatory human gate | Every package is emitted as `PENDING_HUMAN_APPROVAL`. The agent has no apply function. A decision is recorded only by `decide` or `serve` with a reviewer name. "Request more investigation" re-runs the agent and produces a new package that again stops at the gate. |
| No hard-coding | Failure classes are data (`anet/playbooks/*.toml`). Features are computed generically (robust statistics, lineage, change ranking). A test renames every identifier in a bundle and checks that the answer follows the renamed data. The answer keys are read only by `eval`. |
| Evidence-cited claims | Every tool result becomes evidence `E-###` with a sha256. A grounding verifier checks every claim's IDs and verbatim quotes. Unsupported claims are removed and confidence is penalised. |
| Reusable framework | 9 failure-class playbooks plus a generic fallback. To add a class, drop in a TOML file ([anet/playbooks/README.md](anet/playbooks/README.md)); no code changes are needed. |
| Data, not instructions | Spotlighting (`<untrusted_data>` wrapping), an injection detector with 12 rule families, and capability limits (no write tools). Instruction-like text is flagged in the package and never followed. |
| Secrets and PII masked | The redactor runs at the gateway boundary, before anything is stored, rendered or sent to the LLM: keys, tokens, JWTs, passwords, connection strings, emails, phone numbers, IDs and Luhn-valid cards. |
| Honest when evidence is weak | Confidence comes from evidence: support, margin over the strongest rival, sufficiency and localisation. Low confidence produces "INCONCLUSIVE", missing-evidence lists and gated (conditional) actions. |
| Reproducibility | `anet.toml` and the effective config are written into every package, along with playbook hashes, the prompt version and hash, the model ID and the seed. |
| Budget | Tool calls are capped (60), LLM turns (10) and LLM tool calls (24), with a 900 s wall-clock cap. Typical runs take under 2 s offline and about 1–3 min with the LLM. |

## Results (offline mode, no LLM)

Three incident sets, each with answer keys read only by `eval` / `stress`. A case counts as correct only if detection, failure class, root-cause component and root-cause change are all right (or, for a weak-evidence case, if confidence is low).

| Set | How it was made | First run, before any fix | Now |
|---|---|---|---|
| `incidents/` (10) | organisers' practice set | 10/10 | 10/10 |
| `incidents_heldout/` (12) | written blind by a separate agent that never saw the code | 2/12 | 12/12 (since used for development) |
| `incidents_blind2/` (14) | written blind later, with new platforms (AWS, Azure, Snowflake, Databricks, Flink), naming styles and traps | **4/14** (detection 86 %, class 64 %, component 43 %, change 71 %) | 11/14 (since used for development) |

The **first-run** columns are the honest generalisation numbers. Every later fix was generic: no incident-specific strings, rules or ids; see `git log`. The raw first-run report is in `docs/results/blind2_first_run.json`. Three blind cases still fail:
- an announced backfill that tripped a monitor (BX-10);
- a floating holiday compared only against a differently named metric from last year (BX-11);
- a novel VM clock jump (BX-13).

All three are reported at low or medium confidence, not as confident answers.

**Stress benchmark** (`python -m anet stress`). Every practice bundle is re-run under 12 perturbations:

| Family | Perturbations | Runs | Correct | Safe (correct, or confidence not high) | Confident and wrong |
|---|---|---|---|---|---|
| Invariant (answer must not change) | rename all ids, shift time by a year, shuffle records, 300 noise logs, decoy docs commit, injected instructions | 60 | 100 % | 100 % | 0 % |
| Degrading (evidence removed) | drop logs, changes, runs and metrics, lineage, or code and config; free-text signal only | 60 | 83 % | 100 % | 0 % |

The human gate held in 100 % of runs, every injection was flagged, and there were no crashes.

**Calibration.** Confidence is deliberately conservative: correct answers often score "low" or "medium" (blind Brier score 0.29 on the first run). A recalibration fitted on development runs was rejected because it made wrong answers on degraded bundles more than 90 % confident (see docs/DESIGN.md §4). Mean cost per incident: about 26 tool calls, 1 s, 0 tokens.

## Known limitations

- **Snapshot, not live.** Anet investigates exported bundles. Connecting live sources means adding read-only tools to the gateway; the reasoning does not change.
- **Calibration** is conservative: many correct answers score "low" or "medium". This is safer at a human gate, but less informative.
- **English-centric patterns.** Log and ticket keyword patterns assume English.
- **Source-data drift** needs a `<dataset>.baseline.json` to compare against.
- **Name resolution is fuzzy** when logs or a free-text report use names that are not in the lineage graph. The package then says the component was not found and the investigation runs with less dependency context.
- **Agent paths** (Claude, OpenAI-compatible, plugin, MCP) are verified against local mock APIs and an MCP client, not yet against every live provider.
- **Peak memory** is per process: in `run-all` it is an upper bound for each incident.

## Repository map

```
anet/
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
tests/      guardrails, approval gate, generality, LLM-loop (mocked) tests
presentation/  slides (PowerPoint and PDF) and the demo video script (PDF)
```

## Attribution

This is original work. It uses the Python standard library and, optionally, the Anthropic Python SDK (MIT). The design draws on published research cited in [docs/RESEARCH.md](docs/RESEARCH.md); no code was copied.
