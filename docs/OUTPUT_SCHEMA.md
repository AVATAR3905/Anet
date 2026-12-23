# Output schema (approval package v1.0)

Every investigation writes `out/<incident_id>/approval_package.json`, a machine-readable package, plus the same content as `approval_package.html` and `approval_package.md` for people. `schema_version` is `"1.0"`. All timestamps are ISO-8601 UTC. Evidence references are ledger IDs (`E-001`, `E-002`, ...) that resolve to entries in the package's own `evidence` array.

## Top level

| Field | Type | Meaning |
|---|---|---|
| `schema_version` | string | `"1.0"` |
| `package_id` | string | `PKG-<incident>-<hash of the signal>` |
| `incident_id` | string | from `manifest.json` (`bundle_id`), else the folder name |
| `generated_at` | string | when the package was written |
| `status` | string | `PENDING_HUMAN_APPROVAL` when emitted. After a human decision: `APPROVED_FOR_HUMAN_EXECUTION`, `REJECTED` or `MORE_INVESTIGATION_REQUESTED` |
| `approval_gate` | object | `state` (`pending` or `decided`), `allowed_decisions` (`approve`, `reject`, `request_more_investigation`), `decision`, `decided_by`, `decided_at`, `note`, `statement` |
| `summary` | object | the one-screen answer: `headline`, `verdict`, `severity`, `what_broke`, `where`, `why`, `what_to_change`, `change_status` (always "PROPOSED — NOT APPLIED ..."), `confidence` (0–1), `confidence_level` (`high`, `medium` or `low`), `insufficient_evidence` |
| `input_signal` | object | how the investigation started: `origin` (`structured` or `free_text`), `source` (`signal.json`, `signal.txt` or `--signal-text`), `evidence` (ledger ID of the signal), `derived_from_text` (for free text: how the component and time were extracted), `report_text` (masked) |
| `detection` | object | see below |
| `investigation` | object | see below |
| `diagnosis` | object | see below |
| `recommendation` | object | see below |
| `guardrails` | object | see below |
| `evidence` | array | the full evidence ledger |
| `agent` | object | `name`, `version`, `mode` (`offline`, `llm` or `llm-fallback-offline (reason)`), `model`, `provider`, `endpoint`, `config` (the effective configuration), `playbook_versions` (file hashes) |
| `usage` | object | see below |

## detection

| Field | Meaning |
|---|---|
| `verdict` | `incident`, `false_alarm` or `uncertain` |
| `real_score`, `false_alarm_score` | weighted evidence for each side |
| `signals_for_incident`, `signals_for_false_alarm` | `[{feature, detail, evidence}]`: why the verdict was reached |
| `evidence` | IDs behind the verdict |
| `classification` | failure class `{id, name, domain}` (`id` is a playbook ID) |
| `severity` | `{level (SEV1–SEV4), score, factors[] (the justification), affected_assets[], consumers[], sla_breached, evidence[]}` |
| `triage_scores` | `[{class, score}]` for every failure class |
| `first_affected_component`, `onset` | where and when the failure first appeared |
| `grouped_alerts` | other alerts grouped into this incident (same lineage), each with its evidence ID |
| `unrelated_alerts` | alerts in the window that were judged independent |

## investigation

| Field | Meaning |
|---|---|
| `playbooks_used` | failure-class playbooks whose probes ran |
| `loops` | `[{loop, reason, confidence_before, confidence_after}]`: loop-backs when evidence was thin |
| `dependencies` | `{signal_component, upstream{node: distance}, downstream{node: distance}, blast_radius, evidence}` |
| `ranked_changes` | suspect changes with `score` = time × lineage × shared identifiers, and each component of it |
| `features` | the generic features the detector and scorer computed |
| `llm_investigation` | when an agent ran: `narrative`, `tool_calls`, `turns`, `stop_reason` or `error` |
| `reviewer_note` | the note from a "request more investigation" decision, if this is a re-run |

## diagnosis

| Field | Meaning |
|---|---|
| `verdict` | as in detection |
| `failure_class` | `{id, name, domain}` |
| `root_cause` | `{statement, component, cause_kind, change_id, evidence[], grounded}` |
| `symptom` | the observed effect `{component, statement, evidence}` |
| `first_affected_component` | `{component, onset, evidence}` |
| `causal_chain` | `[{step, role, component, ts, claim, evidence[], quote?, grounded}]`: how the failure propagated, from cause to symptom |
| `hypotheses` | every hypothesis considered: `{id, playbook, statement, cause_kind, status (supported, refuted or inconclusive), score, cause_component, change_id, supporting[], refuting[], evidence_types}` |
| `timeline` | `[{ts, kind, text, evidence[], suspect, relative_to_onset}]` |
| `claims` | extra claims from a connected agent, each grounded like the rest (empty in offline mode) |
| `evidence_status` | `{available_sources[], unavailable_sources[], confirmed_findings[{finding, evidence[]}], assumptions[], open_alternatives[], missing_evidence[]}`: confirmed findings, assumptions and unavailable evidence, kept apart |
| `confidence` | `{score, level, evidence_score, llm_score, llm_agrees_with_evidence_reasoner, factors, explanation}` |
| `insufficient_evidence` | true when confidence is low; the headline then says INCONCLUSIVE |
| `missing_evidence` | what would confirm or refute the diagnosis |
| `evidence_assessment` | plain-language warning, present only when evidence is insufficient |

## recommendation (Level 2)

| Field | Meaning |
|---|---|
| `kind` | `code_change`, `config_change`, `infra_change`, `permission_change`, `data_correction`, `wait` (external provider), `escalate` (evidence too weak for a specific change) or `no_action` (false alarm) |
| `status` | always "PROPOSED — NOT APPLIED ..." |
| `summary` | the recommended remediation |
| `target` | `{component, repo, files[]}`: the affected repository, file, configuration or infrastructure |
| `actions` | ordered steps for a human to carry out |
| `proposed_patch` | `{format, label, description, diff, source_change, evidence}`: a proposed diff, never applied |
| `risks` | risks of the change |
| `impact` | `{components, by_tier, consumers, description}` |
| `validation` | how to confirm the fix worked |
| `rollback` | how to undo it |
| `evidence` | IDs justifying the action |
| `alternatives` | other remediations considered |

## guardrails

| Field | Meaning |
|---|---|
| `read_only` | `{tools_available[], write_attempts_blocked, enforcement}` |
| `redactions` | count of masked values by kind |
| `prompt_injection_flags` | `[{evidence, source, rule, snippet}]`: instruction-like text found in the data, flagged and not followed |
| `grounding` | `{claims_checked, claims_supported, unsupported_claims[], unknown_evidence_ids[], unverifiable_quotes[], unsupported_rate}` |
| `data_quality_notes` | malformed lines skipped, truncations, etc. |

## evidence[] (the ledger)

`{id, tool, args, source, title, components[], time_range, empty, sha256, injection_flags[], redactions, content (masked, capped at 4000 characters), cited}`. `cited` is true when a claim, chain step, detection signal or recommendation refers to the item.

## usage

| Field | Meaning |
|---|---|
| `wall_clock_seconds` | total investigation time |
| `tool_calls`, `tool_calls_by_name`, `tool_calls_by_actor` | number of tool calls, by tool and by caller (orchestrator, playbook, agent) |
| `blocked_write_attempts` | calls refused by the read-only gateway |
| `llm_calls`, `llm_models` | AI model invocations, per model |
| `input_tokens`, `output_tokens`, `cache_read_input_tokens`, `cache_creation_input_tokens` | token consumption |
| `evidence_items` | size of the ledger |
| `compute` | `{cpu_seconds, process_peak_memory_mb, cpu_count, python, platform}`. Peak memory is for the whole process, so in `run-all` it is an upper bound per incident |

## Other files

| File | Content |
|---|---|
| `usage.json` | the `usage` object plus `model`, `mode`, `provider`, `endpoint` |
| `trace.jsonl` / `trace.md` | the investigation trace: one record per step (stage, tool call with arguments and evidence ID, hypothesis opened or updated, decision, loop-back, guardrail event, gate stop) |
| `decision.json`, `decisions.jsonl` | the human decision `{package_id, incident_id, decision, decided_by, decided_at, note, recommendation_status}` |
| `out/usage_declaration.json` | totals over all incidents (including CPU seconds and peak memory), models used, and every external endpoint that received data |

## Mapping to the FAQ output lists

| FAQ Q59 / Q60 item | Field |
|---|---|
| Incident identification and summary | `incident_id`, `package_id`, `summary` |
| Initial abnormal signal | `input_signal`, `diagnosis.symptom`, ledger entry of `input_signal.evidence` |
| Classification and severity | `detection.classification`, `detection.severity` |
| Affected components | `detection.severity.affected_assets`, `recommendation.impact` |
| Investigation activities | `trace.jsonl`, `investigation`, `usage.tool_calls_by_name` |
| Evidence and references | `evidence[]`, the `evidence` IDs on every claim |
| Timeline | `diagnosis.timeline` |
| Evaluated hypotheses | `diagnosis.hypotheses` |
| Upstream and downstream dependencies | `investigation.dependencies` |
| Root cause and causal relationships | `diagnosis.root_cause`, `diagnosis.causal_chain` |
| Confidence | `diagnosis.confidence`, `summary.confidence_level` |
| Missing evidence and limitations | `diagnosis.missing_evidence`, `diagnosis.evidence_status` |
| Recommended remediation | `recommendation.kind`, `summary`, `actions` |
| Affected repository, file or configuration | `recommendation.target` |
| Proposed changes | `recommendation.proposed_patch` |
| Justification | `recommendation.evidence`, `diagnosis.root_cause` |
| Risks and impact | `recommendation.risks`, `recommendation.impact` |
| Validation | `recommendation.validation` |
| Rollback | `recommendation.rollback` |
| Human approval package and status | the package itself, `approval_gate`, `status` |
