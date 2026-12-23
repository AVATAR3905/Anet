# Sentinel — design (4 pages)

## 1. Problem framing

The agent receives an incident bundle. It must decide whether the signal is real, find the first affected component and the root cause, and propose a minimal fix. Then it must **stop** for a human. Three properties matter more than raw accuracy:

1. **Trust.** Every statement is tied to retrieved evidence, and uncertainty is stated honestly.
2. **Safety.** The agent is read-only, injection-resistant and keeps secrets masked.
3. **Generality.** Hidden incidents of new classes must work without code changes.

We therefore designed Sentinel as a deterministic, auditable evidence engine. An LLM investigator can explore through it, but it cannot bypass it.

## 2. Architecture

```
          ┌──────────────── read-only TOOL GATEWAY (17 tools) ────────────────┐
bundle ─► │ read verbs only · budget · cache · redact · injection scan · E-### │ ─► evidence ledger (sha256)
          └────────────────────────────────────────────────────────────────────┘
                ▲ orchestrator calls            ▲ LLM tool calls (same gateway)
OBSERVE ─► DETECT ─► INVESTIGATE (playbook probes) ⇄ DIAGNOSE ─► GROUND ─► RECOMMEND ─► PACKAGE ─► GATE (stop)
                                  ▲    loop-back (widen windows, deepen lineage, more playbooks)
```

| Stage | What happens |
|---|---|
| **Observe** | The starting signal is a structured alert (`signal.json`) or a free-text report. For a report, the component (lineage names mentioned, most downstream wins) and the time are extracted and the derivation recorded; the report itself is never treated as evidence of a cause. Then come fixed, cheap opening moves: signal, lineage (both directions), alerts, a 48 h WARNING+ log window, runs and metrics on the upstream closure, changes (7 days), provider status, tickets, table metadata, source-data profiles against baselines, the top suspect changes and similar past incidents. |
| **Detect** | Generic features are computed from the evidence. Detection weighs incident signals (errors, failed runs, non-seasonal anomalies, silent-correctness signals, provider events) against false-alarm signals (same-weekday seasonality, no errors, skipped runs, recovery, a recently tightened monitoring rule). Alerts are grouped by lineage. Severity (SEV1–4) uses tier criticality, SLA breach, silent-correctness impact and downstream spread. |
| **Investigate** | The top 3 triage classes plus the generic fallback contribute hypotheses. Each hypothesis carries probes: parametrised read-only tool calls such as `search_logs` with mechanism patterns, `get_change`, `profile_source_data` and `get_service_status`. |
| **Diagnose** | Every hypothesis is scored. If confidence is below 0.65, the agent loops back (up to 2 times): it widens the change window to 14 days, widens logs to 7 days, deepens lineage, inspects more suspect changes and opens the next playbooks. Each loop is recorded with confidence before and after. |
| **Gate** | A package with status `PENDING_HUMAN_APPROVAL`. Decisions are approve, reject or request more investigation; the last re-runs the agent with the reviewer note as guidance. |

## 3. Evidence analysis (the core)

| Technique | How it works | Why |
|---|---|---|
| Robust anomaly detection | Median/MAD z-scores. A change point re-baselines the series. The onset must be **sustained**. A same-weekday comparison with relative tolerance flags weekly seasonality. | Fixed 24 h baselines fail on step changes and weekends (2007 false alarm). |
| Baseline-noise suppression | Log messages are normalised to signatures (numbers, IDs, quoted values and units stripped). A signature recurring early in the window, across days and long before the signal, is background. | Avoids "the slow-insert warning was here first" onset errors. |
| Earliest-onset criterion | The onset is the earliest non-noise abnormal event (errors, novel warnings, failed runs, non-seasonal metric onsets, grouped alerts) over the upstream closure of the signal. The first affected component is the most upstream node within 15 min of it. It is re-aligned so it never sits upstream of the located cause. | |
| Change ranking | score = prior × (0.30·time + 0.25·lineage + 0.45·identifier-overlap), where: <br>• time is exp-decay before the onset, or **effect-based**: hours until *new* failure signatures appear on or below the change; <br>• lineage is distance to the first affected component; <br>• overlap is IDF-weighted identifiers (columns, tables, keys, machine types) shared between the diff and the failure evidence, excluding platform words and node names; <br>• prior discounts docs-only changes. <br>An origin commit inherits the timing and lineage of the deploy that ships it (vehicle linkage). | Library bug (2008); decoy commits (2005). |
| Source-data profiling | Nulls, formats, negatives, missing or extra columns and duplicates versus `<dataset>.baseline.json`. Free-text cells are scanned for injection. | |
| Change semantics | `analysis/diffsem.py` reads each diff and names its *mechanism*: capacity or timeout lowered, rate raised, a value retyped or now formatted as text, a field removed, a join or filter changed, a dependency major bump, a credential rotated, a permission removed or only added, a network or endpoint change, additive-only. Playbooks weight these (`change_mech_*`), and a hypothesis blames a plausible change *of its kind* before a better-correlated change of the wrong kind. | "Workers 12 → 3" and "3 → 4" share every word. |
| Seasonality | Weekly: same-weekday comparison. Yearly: the same calendar date in earlier years, each compared with its own two-week baseline. A drop counts as expected only if every earlier year dipped the same way (within 1.5×). No history means "unknown", not "explained". | Holidays look like outages. |
| Provider-event relevance | A status event counts only if its service runs a node on the affected path (whole-segment and alias matching: "Cloud Storage" → `gcs.*`), or in-scope failures name the provider. | A vendor's maintenance elsewhere is context, not cause. |

## 4. Hypothesis scoring and confidence

Each hypothesis is first **located**: a change of the right type whose files match `change_file_patterns`, a provider event mapped to the platform node it serves, a deviating source dataset, or an internal fault.

It then collects support from four places:
- mechanism patterns matched on non-noise evidence;
- *coverage*: the share of distinct failure signatures, in scope below the cause, that it explains;
- specific features;
- generic features, which are gated so that circumstantial evidence cannot saturate a score.

Patterns are matched with dates and times masked, so "UTC" in a timestamp does not suggest a timezone bug. Catch-all patterns (ones that also match a neutral generic error sentence) carry 0.4 weight and never count as explaining a failure.

Refutations (refute patterns and features), "no plausible change before onset" and missing localisation subtract from the score. Hypotheses that explain few observed failures are discounted. The result is squashed to a score between 0 and 1, and each hypothesis is marked supported, refuted or inconclusive.

**Confidence** follows a PACE-style approach: support × margin over the strongest *rival* × evidence sufficiency (independent evidence types, data sources present) × localisation. When the LLM runs, its self-assessment is blended in with weight 0.55. It may lower confidence freely but raise it by at most +0.15. Disagreement with the evidence reasoner multiplies confidence by 0.8. Grounding failures subtract up to 0.3.

The levels are high ≥ 0.75, medium ≥ 0.5 and low otherwise. Without a lineage graph the origin cannot be checked against topology, so confidence is capped below high. We fitted a Platt recalibration on development runs and **rejected it**: it lowered the dev Brier score but pushed wrong answers on degraded bundles to above 0.9. For a human gate, a conservative score is the safer error. Low produces an "INCONCLUSIVE" headline, a missing-evidence list and an escalation in which candidate actions are only conditional.

## 5. LLM investigator (optional, `--mode llm|auto`)

| Aspect | Design |
|---|---|
| Model | `claude-opus-5-5` with adaptive thinking (default), `effort=high`, prompt caching, and server-side refusal fallbacks (`fallbacks="default"`, beta `server-side-fallback-2026-07-01`). |
| Briefing | The model receives the deterministic analysis as a *prior*: ranked changes, hypotheses with evidence, onset and missing sources. Key evidence is spotlighted. |
| Tool loop | A manual Messages-API loop over **the same gateway**: same masking, injection scan, evidence IDs, budget and audit. Limits: 10 turns and 24 tool calls. Its instructions are to test the leading hypothesis *and its strongest rival* and to prefer discriminating evidence (precedence, lineage, mechanism). |
| Output | A JSON-schema structured diagnosis: claims with evidence IDs and verbatim quotes, causal chain, rival assessment, missing evidence, noticed injections. |
| Verification | Before merging, the answer is sanitized: unknown evidence IDs, components and change IDs are dropped, and an uncited statement cannot replace the evidence-backed one. The grounding verifier then removes any claim whose quote is not in the cited evidence. |
| Failure handling | A start-up check (one free Models API call) disables the LLM when the credentials or model access don't work. During a run, retries with backoff cover 429/5xx/overload. Refusals, malformed answers, cut-off tool calls and any unexpected error fall back to the deterministic diagnosis. The package records `llm-fallback-offline (reason)` and the trace logs why. If the API rejects an optional feature (the fallback beta or cache_control), the request is retried without it. |
| Testing without a key | `selftest-llm` and `tests/test_llm_contract.py` run the real SDK and loop against a local mock of the Messages API. The mock validates every request (no sampling parameters, no forced tool_choice, alternating roles ending on the user, tool calls answered first, thinking blocks returned unchanged, strict JSON schemas) and injects 10 failure modes. |
| Default | Offline. Claude is opt-in (`--mode auto` or `llm`), so a re-run is reproducible and never spends the reviewer's credits unexpectedly. |
| Any agent | The brief, tool execution, sanitising and logging are provider-neutral (`reasoning/common.py`); adapters only translate the wire format. Three ways in: (1) `--provider` with the Anthropic SDK, or one standard-library adapter for any OpenAI-compatible server (OpenAI, Gemini, Groq, OpenRouter, Mistral, Ollama, LM Studio, vLLM), which steps down when a server lacks JSON-schema output, `max_tokens` or tools; (2) `--provider module:Class` for your own agent; (3) `sentinel mcp`, an MCP server through which an external agent drives the read-only tools and submits a diagnosis. Every route ends in the same grounding, confidence cap and human gate. See [AGENTS.md](AGENTS.md). |
| Why not a hosted agent runtime | Every tool call must pass through our read-only gateway, the run must stop at a human gate, and judges must be able to re-run locally. A manual loop gives that control. |
| Data protection | Only redacted evidence leaves the machine. Prompts are versioned (`PROMPT_VERSION`) and hashed into each package. |

## 6. Guardrails (defence in depth)

| Guardrail | Mechanism |
|---|---|
| **Read-only** | Only read verbs can be registered. Unknown or write-like calls (restart, delete, apply, grant, …) are blocked and counted. The bundle is opened with mode `"r"` and path containment. Output is written only to `out/`. |
| **Injection** | Untrusted content is wrapped in `<untrusted_data evidence_id=…>`. The detector covers 12 rule families: override, AI-addressed, role hijack and markers, template tokens, verdict, approval and approval-bypass manipulation, suppression, command execution, privilege requests and exfiltration. Flagged evidence is down-weighted and listed in the package. A verdict never flips because of text in the data. Instruction-like lines are dropped from rendered change summaries. |
| **Masking** | Typed placeholders `[REDACTED:kind#fp]` with a fingerprint, so equal values stay correlatable without being revealed. Masking happens before storage, rendering or the LLM. |
| **Grounding** | Every causal step, root-cause claim and LLM claim needs at least one retrieved evidence ID, and quotes must match verbatim (after whitespace normalisation). |
| **Gate** | No apply function exists. Decisions require a named reviewer and are appended to `decisions.jsonl`. |
| **Proof of read-only** | A SHA-256 over every bundle file (path and bytes) is taken before and after each run and written into the package (`guardrails.read_only.bundle_fingerprint`). |

## 7. Generality: adding a failure class

A class is one TOML file with these parts:
- triage patterns;
- hypotheses, each with a statement, cause kind, change types and file patterns;
- support and refute patterns;
- specific features and their weights;
- missing-evidence hints;
- probes, with `{upstream}`, `{onset}` and similar placeholders;
- a remediation template: summary, actions, risks, validation and rollback.

The generic playbook (recent-change regression, external event, unexplained internal fault) catches the rest at reduced weight. `tests/test_guardrails.py::Generality` renames every identifier in a bundle and checks that the diagnosis follows the renamed data. A further test adds a new class from a temporary directory.

## 8. Evaluation and cost

Practice set, offline: 10/10 on detection, class, root-cause component and change.

**Blind sets.** Separate agents that never saw the code wrote two blind sets: 12 bundles, then 14 bundles on other platforms (AWS, Azure, Snowflake, Databricks, Flink) with new naming styles and traps. First runs, before any fix:
- first set: 2/12;
- second set, after the generic fixes driven by the first: 4/14, with detection 86 %, class 64 %, component 43 % and change 71 %.

No first-run answer was high-confidence and wrong. Each miss was then analysed and fixed only generically: change semantics, seasonality, relevance of provider events, the delivering source and required mechanisms. The sets are now at 12/12 and 11/14 and serve as development sets.

**Stress benchmark** (`sentinel stress`, a generator separate from the agent, FAQ Q27). The 6 invariant perturbations (renamed ids, a one-year time shift, shuffling, noise, a decoy commit, injections) keep 100 % of answers. The 6 degrading ones (drop logs, changes, runs/metrics, lineage, code/config, or use a free-text signal) keep 83 % correct and 100 % *safe*, meaning correct or not high-confidence, with 0 % confident-wrong.

Each run takes about 22 tool calls and under 1 s. A bundle with 20× the practice data (weeks of history) runs in a few seconds: change-point search computes each baseline once and scans long series on a coarse grid, then refines locally.

Robustness (`tests/test_robustness.py`) covers damaged bundles (no crash, always gated, low confidence plus a missing-data list when data is thin), harmless format differences (BOM, CRLF, timestamp offsets: same diagnosis) and scale. "No errors seen" counts towards a false alarm only when logs exist. A false-alarm verdict also needs a positive, evidence-backed sign of expected behaviour. With the LLM, each incident adds about 4–12 model calls; the tokens are reported per incident and in `out/usage_declaration.json`.

Limitations:
- Calibration is fitted on only 10 bundles and is conservative.
- Pattern libraries are English-centric.
- Source-data profiling needs a baseline file to detect drift.
- Lineage name resolution is fuzzy when logs or a free-text report use names that are not in the lineage graph.
- Bundles are snapshots. Live sources would be new read-only gateway tools; the reasoning layer would not change.
