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
- installs the only optional dependency (`anthropic`, used by the LLM investigator);
- runs the test suite;
- investigates every bundle in `incidents/`.

Then open `out/index.html`, or review and decide in a browser with `python -m sentinel serve` (http://127.0.0.1:8765).

The core runs on the **Python 3.11+ standard library only**. With no credentials it runs the deterministic evidence reasoner (offline mode).

To enable the Claude investigator:

```
ant auth login        # or set ANTHROPIC_API_KEY
python -m sentinel run-all --mode llm
```

### Do I need an API key?

No. The default mode `auto` checks once at start-up (a free Models API call) and picks for you:

| Your machine | What runs |
|---|---|
| No `anthropic` package, or no key | Offline deterministic agent, with a one-line note. Same diagnoses, packages and approval gate. |
| A key that's invalid, out of credit, offline, or can't access the model | Same offline agent; the note says why. |
| A working key | Claude investigator on top of the deterministic agent. If an API call still fails mid-run, that incident falls back to offline and its package says `llm-fallback-offline`. |

`--mode offline` forces the deterministic agent (fully reproducible, no network). `--mode llm` refuses to start without a working key, instead of silently falling back.

## Commands

| Command | What it does |
|---|---|
| `python -m sentinel run --bundle incidents/INC-2001` | investigate one bundle → `out/INC-2001/` |
| `python -m sentinel run-all` | investigate every bundle; writes `out/index.html` and `out/usage_declaration.json` |
| `python -m sentinel decide INC-2001 approve --by "A. Reviewer" --note "..."` | record a decision; `more` re-runs the investigation with the note as guidance |
| `python -m sentinel serve` | local review UI with Approve / Reject / Request more investigation buttons |
| `python -m sentinel eval` | score against `incidents/_answers/` (practice set only) |
| `python -m sentinel validate-bundle <dir>` | check a bundle against [docs/BUNDLE_FORMAT.md](docs/BUNDLE_FORMAT.md) |
| `python -m unittest discover -s tests -v` | guardrail and generality tests |

Common flags: `--mode auto|llm|offline`, `--model`, `--effort`, `--playbooks <extra dir>`, `--config sentinel.toml`, `--out`, `--incidents`.

## Outputs, per incident

| File | Content |
|---|---|
| `approval_package.json` | machine-readable package (status `PENDING_HUMAN_APPROVAL`). Sections: detection, investigation, diagnosis, recommendation, guardrails, full evidence ledger and usage |
| `approval_package.html` / `.md` | human-readable package: one-screen summary (what broke, where, why, what to change, confidence, missing evidence), then expandable evidence |
| `trace.jsonl` / `trace.md` | step-by-step reasoning trace: every tool call, hypothesis update, decision, loop-back, guardrail event and gate stop |
| `usage.json` | tool calls, LLM calls, tokens and wall-clock time |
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
docs/  DESIGN.md · BUNDLE_FORMAT.md · RESEARCH.md · USAGE_DECLARATION.md · DEMO.md
incidents/  10 practice bundles (+ _answers/, used only by eval)
tests/      guardrails, generality, LLM-loop (mocked) tests
```

## Attribution

This is original work. It uses the Python standard library and, optionally, the Anthropic Python SDK (MIT). The design draws on published research cited in [docs/RESEARCH.md](docs/RESEARCH.md); no code was copied.
