# FALSE ALARM — table_freshness_breach on bq.analytics.shipments_daily is consistent with expected behaviour

**Package** `PKG-INC-2007-9d9a03df` · **Incident** `INC-2007` · **Status** `PENDING_HUMAN_APPROVAL` · generated 2026-12-29T16:50:08Z

> The agent has stopped at the human approval gate. Nothing has been changed. Recommendation status: **PROPOSED — NOT APPLIED. Advisory only; requires human approval and the team's normal change process.**.

## Summary

| | |
|---|---|
| Initial signal | monitoring signal (signal.json) |
| Verdict | false_alarm |
| Severity | SEV4 — highest criticality among affected assets: tier2; signal breaches threshold (freshness_minutes=1768 vs 1440); downstream spread: 5 affected asset(s), 2 related alert(s), consumers: bq.analytics.shipments_daily, bq.raw.carrier_manifest, dash.ops.shipments, dbt.fct_shipments_daily, logistics ops; assessed as false alarm — no business impact expected |
| Failure class | False alarm (no failure) (Monitoring) |
| What broke | bq.analytics.shipments_daily: Table analytics.shipments_daily not updated for 1768 minutes (policy threshold 1440) |
| Where (root cause component) | n/a (no fault) |
| First affected component | job.carrier_manifest_load (onset 2026-12-19T02:03:44Z) |
| Why | No platform fault: the signal is consistent with expected behaviour (see detection evidence). |
| What to change | No remediation of the platform is recommended: the signal is consistent with expected behaviour. Tune the alert to avoid repeat false alarms. |
| Confidence | **0.95 (high)** — support 0.11 for 'auth_permission_connectivity/network_connectivity', margin 0.09 over sql_transformation_error/logic_change_wrong_results, 1 independent evidence type(s), 100% of key data sources available |

### Missing evidence

- Not available in bundle: Table schema metadata & history (metadata.json)
- Not available in bundle: Source data samples and baselines

### Evidence status: confirmed, assumed, unavailable

**Confirmed findings** (each backed by retrieved evidence)

- Signal fired, but weekly_pattern_consistent: bq.analytics.shipments_daily/freshness_minutes same-weekday z=0.0; bq.analytics.shipments_daily/row_count same-weekday z=-3.66; job.carrier_manifest_load/rows_loaded same-weekday z=0.0; no_error_logs: yes; runs_skipped: yes; monitoring_config_changed: mon [`E-005`, `E-006`, `E-007`]
- ruled out: Network connectivity to a dependency failed (firewall/VPC/DNS/TLS change or endpoint unreachable) [`E-010`]
- ruled out: A recent change to transformation logic (join/filter/aggregation) runs successfully but produces wrong results (e.g. join fan-out/duplicates) [`E-011`]
- ruled out: A transformation fails to compile or run (syntax, unknown name, bad cast, division by zero) after a code change [`E-011`]
- ruled out: A recent change on or upstream of the affected component caused the anomaly (change correlated by time, lineage and shared identifiers) [`E-010`]
- ruled out: An upstream producer changed the schema (field renamed/removed/retyped) without a coordinated consumer change, breaking the data contract [`E-011`]
- ruled out: An API/dependency was unavailable or changed its contract/version (5xx, unexpected payload, deprecated endpoint, library upgrade) [—]

**Assumptions** (not verified by the agent)

- The bundle is an accurate, complete-as-labelled snapshot of the platform at incident time.
- Timestamps from different systems are comparable (UTC, synchronised clocks); event order relies on this.

**Sources read:** Surrounding alerts (alerts.jsonl), Application/pipeline logs (logs.jsonl), Metric time series (metrics.jsonl), Pipeline run history (runs.jsonl), Dependency/lineage graph (lineage.json), Change/deploy/IAM audit history (changes.jsonl), Cloud/dependency status feed (status.jsonl), Past incident records, User/support tickets, Repository snapshot, Deployed configuration files  
**Sources not available:** Table schema metadata & history (metadata.json), Source data samples and baselines

## Root cause and causal chain

**Root cause:** No platform fault: the signal is consistent with expected behaviour (see detection evidence).  
Change: `None` · evidence `E-005`, `E-006`, `E-007`

1. **assessment** `bq.analytics.shipments_daily` 2026-12-20T08:00:00Z: Signal fired, but weekly_pattern_consistent: bq.analytics.shipments_daily/freshness_minutes same-weekday z=0.0; bq.analytics.shipments_daily/row_count same-weekday z=-3.66; job.carrier_manifest_load/rows_loaded same-weekday z=0.0; no_error_logs: yes; runs_skipped: yes; monitoring_config_changed: mon-7a21c [`E-005`, `E-006`, `E-007`]

## Recommendation (PROPOSED — NOT APPLIED)

**no_action**: No remediation of the platform is recommended: the signal is consistent with expected behaviour. Tune the alert to avoid repeat false alarms.

**Actions**

1. Close the alert as a false alarm after reviewer confirmation (no platform change needed)
1. Make the alert rule seasonality/calendar-aware (compare against the same weekday or the delivery schedule)
1. Review the recent monitoring change (mon-7a21c) that introduced or tightened this rule

**Risks**

- If the assessment is wrong, a real outage would go unhandled — reviewer should confirm the expected-behaviour evidence
- Loosening the alert too much can hide real future incidents

**Impact / blast radius:** None expected

**Validation**

- Next scheduled delivery/run arrives as expected and the metric returns to its usual level
- The tuned alert does not fire on the next expected quiet period but still fires in a replay of a real outage

**Rollback**

- Nothing is changed by closing the alert; revert the alert-rule tuning if it hides a real incident

## Detection

- Verdict: false_alarm (incident score 0.2, false-alarm score 1.15)
  - for false alarm: weekly_pattern_consistent bq.analytics.shipments_daily/freshness_minutes same-weekday z=0.0; bq.analytics.shipments_daily/row_count same-weekday z=-3.66; job.carrier_manifest_load/rows_loaded same-weekday z=0.0
  - for false alarm: no_error_logs 
  - for false alarm: runs_skipped 
  - for false alarm: monitoring_config_changed mon-7a21c
- Grouped alerts: AL-91860, AL-91876
- Unrelated alerts (not grouped): AL-91851

## Hypotheses considered

| Hypothesis | Status | Score | Located at | Evidence |
|---|---|---|---|---|
| auth_permission_connectivity/network_connectivity | refuted | 0.11 | composer.carrier_manifest_daily tf-88e0d | `E-010` |
| sql_transformation_error/logic_change_wrong_results | refuted | 0.02 | dbt.fct_shipments_daily d4410ab | `E-011` |
| sql_transformation_error/sql_compile_or_runtime_error | refuted | 0.02 | dbt.fct_shipments_daily d4410ab | `E-011` |
| generic/recent_change_regression | refuted | 0.02 | composer.carrier_manifest_daily tf-88e0d | `E-010` |
| schema_contract_change/upstream_schema_change | refuted | 0.01 | dbt.fct_shipments_daily d4410ab | `E-011` |
| api_rate_limit_dependency/dependency_outage_or_contract_change | refuted | 0.00 | job.carrier_manifest_load  | — |

## Timeline

- `2026-12-16T10:15:00Z` change — infra tf-88e0d on composer.carrier_manifest_daily: composer: raise default pool slots 128 -> 160 [`E-010`]
- `2026-12-17T13:02:00Z` change — commit d4410ab on dbt.fct_shipments_daily: fct_shipments_daily: cast weight_kg to numeric(10,2) [`E-011`]
- `2026-12-19T02:30:00Z` metric_anomaly — job.carrier_manifest_load/rows_loaded anomalous (z=-11.67, -100.0% vs baseline; matches weekly pattern) [`E-006`]
- `2026-12-19T02:35:00Z` metric_anomaly — bq.analytics.shipments_daily/row_count anomalous (z=-13.29, -67.7% vs baseline; matches weekly pattern) [`E-006`]
- `2026-12-19T21:00:00Z` alert — alert gcs_storage_cost_anomaly on bq.raw.carrier_manifest [`E-003`]
- `2026-12-20T02:40:00Z` alert — alert rows_loaded_below_expected on job.carrier_manifest_load [`E-003`]
- `2026-12-20T08:00:00Z` metric_anomaly — bq.analytics.shipments_daily/freshness_minutes anomalous (z=60.03, 414.0% vs baseline; matches weekly pattern) [`E-006`]
- `2026-12-20T08:00:00Z` signal — SIGNAL table_freshness_breach on bq.analytics.shipments_daily: Table analytics.shipments_daily not updated for 1768 minutes (policy threshold 1440) [`E-001`]
- `2026-12-20T08:20:00Z` ticket — ticket T-5601 from logistics ops on-call [`E-009`]

## Guardrails

- Read-only: gateway exposes only read verbs; bundle opened read-only; no write code path; write attempts blocked: 0
- Bundle fingerprint (SHA-256 over 15 files): before `81eb1e934519afb1…` after `81eb1e934519afb1…` — unchanged (read-only verified)
- Redactions: {"email": 14}
- Prompt-injection flags: 0
- Evidence grounding: 2/2 claims verified; unsupported: 0

## Usage

- Tool calls: 20 · LLM calls: 0 · tokens in/out: 0/0 · wall clock: 0.34s
- Compute: CPU 0.31 s · process peak memory 31.6 MB · 12 CPUs · Python 3.12.10 on win32
- Agent: anet 1.0.0 mode=offline model=None

## Evidence index

- `E-001` **cited** get_signal — Triggering signal AL-91877: table_freshness_breach (sha256 ceb66abf7c6b)
- `E-002` **cited** get_lineage — lineage of bq.analytics.shipments_daily (both, depth 8) (sha256 d5913e32a87e)
- `E-003` **cited** list_alerts — 3 alert(s) in window (sha256 51698d6d061b)
- `E-004` **cited** search_logs — 1 matching log line(s) (WARNING=1) (sha256 073cb2499475)
- `E-005` **cited** list_runs — 21 run(s): skipped=3, success=18 (sha256 1aa405fab376)
- `E-006` **cited** get_metrics — 3 metric series, 3 anomalous (sha256 c54ec5433421)
- `E-007` **cited** list_changes — 3 change(s) between 2026-12-13T08:00:00Z and 2026-12-20T14:00:00Z (sha256 1ef39f65d38d)
- `E-008` get_service_status — 0 provider/dependency status event(s) overlapping window (sha256 b766b1184734)
- `E-009` **cited** list_tickets — 1 ticket(s) (sha256 62ae876fd31d)
- `E-010` **cited** get_change — change tf-88e0d: composer: raise default pool slots 128 -> 160 (sha256 9f308f085f83)
- `E-011` **cited** get_change — change d4410ab: fct_shipments_daily: cast weight_kg to numeric(10,2) (sha256 5aaae26a2b32)
- `E-012` search_past_incidents — 1 similar past incident(s) (sha256 b71f7d06c042)
- `E-013` list_changes — 2 change(s) between 2026-12-13T08:00:00Z and 2026-12-20T14:00:00Z (sha256 9ffc4c2e6ffb)
- `E-014` search_logs — 0 matching log line(s) () (sha256 84ac63a80572)
- `E-015` search_logs — 0 matching log line(s) () (sha256 84ac63a80572)
- `E-016` search_logs — 0 matching log line(s) () (sha256 84ac63a80572)
- `E-017` list_runs — 21 run(s): skipped=3, success=18 (sha256 1aa405fab376)
- `E-018` search_logs — 0 matching log line(s) () (sha256 84ac63a80572)
- `E-019` search_logs — 0 matching log line(s) () (sha256 84ac63a80572)
- `E-020` get_metrics — 3 metric series, 3 anomalous (sha256 c54ec5433421)

---
Decide with: `python -m anet decide INC-2007 approve|reject|more --by <name> --note "..."`
