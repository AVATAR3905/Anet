# SEV1 API failures, rate limits, dependency issues — row_count_drop on bq.raw.carrier_rates

**Package** `PKG-INC-2004-f405e9be` · **Incident** `INC-2004` · **Status** `PENDING_HUMAN_APPROVAL` · generated 2026-12-29T17:18:59Z

> The agent has stopped at the human approval gate. Nothing has been changed. Recommendation status: **PROPOSED — NOT APPLIED. Advisory only; requires human approval and the team's normal change process.**.

## Summary

| | |
|---|---|
| Initial signal | monitoring signal (signal.json) |
| Verdict | incident |
| Severity | SEV1 — highest criticality among affected assets: tier1; signal breaches threshold (rows_loaded=4210 vs 11000); silent data-correctness impact: jobs report success while data is wrong/incomplete; downstream spread: 6 affected asset(s), 4 related alert(s), consumers: Checkout quote API, Pricing Ops dashboard |
| Failure class | API failures, rate limits, dependency issues (External/internal API dependency) |
| What broke | bq.raw.carrier_rates: raw.carrier_rates loaded 4,210 rows in latest batch (expected ~12,400, min 11,000) |
| Where (root cause component) | composer.carrier_rates_ingest |
| First affected component | composer.carrier_rates_ingest (onset 2026-12-17T12:00:04Z) |
| Why | Requests to an API dependency exceeded its rate limit (HTTP 429 / throttling), typically after a change that increased request concurrency or volume, leaving data partially loaded. Located at composer.carrier_rates_ingest (config change cf21d88). |
| What to change | Bring the request rate of composer.carrier_rates_ingest back under the API limit: revert/lower the concurrency change cf21d88 in config/carrier_rates_ingest.yaml, honour Retry-After, then backfill the missing data. |
| Confidence | **0.81 (high)** — support 0.81 for 'api_rate_limit_dependency/rate_limited_by_dependency', margin 0.61 over api_rate_limit_dependency/provider_quota_reduced, 3 independent evidence type(s), 100% of key data sources available |

### Missing evidence

- Not available in bundle: Source data samples and baselines

### Evidence status: confirmed, assumed, unavailable

**Confirmed findings** (each backed by retrieved evidence)

- root cause: Requests to an API dependency exceeded its rate limit (HTTP 429 / throttling), typically after a change that increased request concurrency or volume, leaving data partially loaded. Located at composer.carrier_rates_ingest (config change cf21d88). [`E-011`]
- config change cf21d88 on composer.carrier_rates_ingest (first new failure signature 20 min after this change): carrier_rates_ingest: raise concurrency to speed up runs (PR #311, run time was ~25 min) [`E-011`]
- First failure at composer.carrier_rates_ingest: HTTP 429 Too Many Requests lane=LAX-JFK-W2 retry_after=30 attempt=1/3 backoff=1s [`E-004`]
- Related alert row_count_anomaly on dbt.stg_carrier_rates [`E-003`]
- Related alert quote_fallback_rate_high on svc.checkout_quote_api [`E-003`]
- Observed symptom (the signal): raw.carrier_rates loaded 4,210 rows in latest batch (expected ~12,400, min 11,000) [`E-001`]
- ruled out: The API provider lowered the quota/rate limit or plan (an external change, not ours), so unchanged traffic is now throttled with HTTP 429 [`E-011`]
- ruled out: A platform quota or regional resource limit was exhausted, causing job failures [`E-003`, `E-004`]
- ruled out: The job ran out of memory/disk/time because its input grew past what its unchanged resources can handle (no change caused it) [`E-003`, `E-004`]
- ruled out: The source delivery was late, missing or empty, so downstream tables are stale or incomplete [`E-006`]
- ruled out: A recent change on or upstream of the affected component caused the anomaly (change correlated by time, lineage and shared identifiers) [`E-011`, `E-004`]

**Assumptions** (not verified by the agent)

- The bundle is an accurate, complete-as-labelled snapshot of the platform at incident time.
- Timestamps from different systems are comparable (UTC, synchronised clocks); event order relies on this.
- Change cf21d88 is linked to the failure by timing and dependency position; no shared identifier (column, table, field) ties them directly.

**Sources read:** Surrounding alerts (alerts.jsonl), Application/pipeline logs (logs.jsonl), Metric time series (metrics.jsonl), Pipeline run history (runs.jsonl), Dependency/lineage graph (lineage.json), Change/deploy/IAM audit history (changes.jsonl), Table schema metadata & history (metadata.json), Cloud/dependency status feed (status.jsonl), Past incident records, User/support tickets, Repository snapshot, Deployed configuration files  
**Sources not available:** Source data samples and baselines

## Root cause and causal chain

**Root cause:** Requests to an API dependency exceeded its rate limit (HTTP 429 / throttling), typically after a change that increased request concurrency or volume, leaving data partially loaded. Located at composer.carrier_rates_ingest (config change cf21d88).  
Change: `cf21d88` · evidence `E-011`

1. **root_cause** `composer.carrier_rates_ingest` 2026-12-17T11:40:00Z: config change cf21d88 on composer.carrier_rates_ingest (first new failure signature 20 min after this change): carrier_rates_ingest: raise concurrency to speed up runs (PR #311, run time was ~25 min) [`E-011`]
2. **first_failure** `composer.carrier_rates_ingest` 2026-12-17T12:00:04Z: First failure at composer.carrier_rates_ingest: HTTP 429 Too Many Requests lane=LAX-JFK-W2 retry_after=30 attempt=1/3 backoff=1s [`E-004`]
3. **propagation** `dbt.stg_carrier_rates` 2026-12-17T12:13:00Z: Related alert row_count_anomaly on dbt.stg_carrier_rates [`E-003`]
4. **propagation** `svc.checkout_quote_api` 2026-12-17T12:40:00Z: Related alert quote_fallback_rate_high on svc.checkout_quote_api [`E-003`]
5. **symptom** `bq.raw.carrier_rates` 2026-12-17T12:25:00Z: Observed symptom (the signal): raw.carrier_rates loaded 4,210 rows in latest batch (expected ~12,400, min 11,000) [`E-001`]

## Recommendation (PROPOSED — NOT APPLIED)

**config_change**: Bring the request rate of composer.carrier_rates_ingest back under the API limit: revert/lower the concurrency change cf21d88 in config/carrier_rates_ingest.yaml, honour Retry-After, then backfill the missing data.

**Actions**

1. Revert the concurrency/volume change in cf21d88 (proposed patch below, NOT applied)
1. Ensure the client honours Retry-After with exponential backoff and a client-side rate limiter
1. Backfill the records skipped during throttling (human-triggered)
1. If higher throughput is required, negotiate a higher quota with the API provider

**Proposed patch** (PROPOSED — NOT APPLIED. Advisory only; requires human approval and the team's normal change process.): Reverse of cf21d88 restricted to the hunks it introduced (minimal revert). Review for intentional parts of the change before use.

```diff
--- b/config/carrier_rates_ingest.yaml
+++ a/config/carrier_rates_ingest.yaml
@@ -6,5 +6,5 @@
 api_base_url: https://api.carrierhub.example/v2/rates
+concurrency: 4
-concurrency: 32
 request_timeout_seconds: 10
 max_retries: 3
 min_success_ratio: 0.25
```

**Risks**

- Lower concurrency lengthens the ingestion window; check it still fits the SLA
- Backfill bursts can trigger throttling again — rate-limit the backfill

**Impact / blast radius:** 5 downstream asset(s) depend on composer.carrier_rates_ingest — consumers: Checkout quote API, Pricing Ops dashboard

**Validation**

- 429 rate back to ~0
- Ingested row count matches source/expected volume
- Run duration within SLA

**Rollback**

- Restore the previous concurrency value

## Detection

- Verdict: incident (incident score 1.05, false-alarm score 0.15)
  - for incident: error_logs 3 error-level log line(s)
  - for incident: metric_anomaly api.carrierhub_rates/latency_p95_ms z=43.26; bq.raw.carrier_rates/rows_loaded z=-33.0; composer.carrier_rates_ingest/api_requests_total z=98.4; composer.carrier_rates_ingest/http_429_count z=10.0
  - for incident: runs_succeeded_but_anomalous 
- Grouped alerts: AL-92118, AL-92130, AL-92136, AL-92141
- Unrelated alerts (not grouped): —

## Hypotheses considered

| Hypothesis | Status | Score | Located at | Evidence |
|---|---|---|---|---|
| api_rate_limit_dependency/rate_limited_by_dependency | supported | 0.81 | composer.carrier_rates_ingest cf21d88 | `E-004`, `E-006`, `E-011` |
| api_rate_limit_dependency/provider_quota_reduced | refuted | 0.20 | bq.raw.lanes  | `E-004` |
| cloud_service_degradation/platform_quota_exhausted | refuted | 0.10 | bq.raw.lanes  | `E-003`, `E-004` |
| data_pipeline_failure/resource_exhaustion_from_growth | refuted | 0.10 | bq.raw.lanes  | `E-003`, `E-004` |
| data_quality_source/source_late_or_missing | refuted | 0.07 | bq.raw.lanes  | `E-006` |
| generic/recent_change_regression | refuted | 0.06 | composer.carrier_rates_ingest cf21d88 | `E-004`, `E-011` |

## Timeline

- `2026-12-11T10:00:00Z` change — commit 4be19a2 on dbt.stg_carrier_rates: stg_carrier_rates: cast rate to NUMERIC [`E-007`]
- `2026-12-13T15:30:00Z` change — commit 71d8c05 on composer.carrier_rates_ingest: carrier_rates: send descriptive User-Agent header [`E-007`]
- `2026-12-15T09:10:00Z` change — infra cfg-1215 on composer.carrier_rates_ingest: Composer scheduler CPU 2 -> 3 vCPU [`E-013`]
- `2026-12-16T14:00:00Z` change — commit lk-7802 on dash.pricing_ops: pricing_ops: update colour thresholds for margin tile [`E-012`]
- `2026-12-17T00:00:00Z` provider_status — CarrierHub Rates API [global] operational: All systems operational. Reminder: per-key limit of 600 requests/min enforced with HTTP 429 and Retry-After. [`E-008`]
- `2026-12-17T00:00:00Z` provider_status — Cloud Composer [us-central1] operational: No incidents [`E-008`]
- `2026-12-17T00:00:00Z` provider_status — BigQuery [us] operational: No incidents [`E-008`]
- `2026-12-17T08:00:00Z` alert — alert storage_growth_forecast on bq.raw.lanes [`E-003`]
- `2026-12-17T11:40:00Z` change (SUSPECT) — config cf21d88 on composer.carrier_rates_ingest: carrier_rates_ingest: raise concurrency to speed up runs (PR #311, run time was ~25 min) [`E-011`]
- `2026-12-17T12:00:09Z` first_error — first error on composer.carrier_rates_ingest: requests.exceptions.HTTPError: 429 Client Error: Too Many Requests for url: https://api.carrierhub.example/v2/rates?origin=LAX&dest=JFK&weight_class=W2 (Retry-A [`E-004`]
- `2026-12-17T12:03:00Z` metric_anomaly — api.carrierhub_rates/latency_p95_ms anomalous (z=43.26, 347.1% vs baseline) [`E-006`]
- `2026-12-17T12:03:00Z` metric_anomaly — bq.raw.carrier_rates/rows_loaded anomalous (z=-33.0, -66.0% vs baseline) [`E-006`]
- `2026-12-17T12:03:00Z` metric_anomaly — composer.carrier_rates_ingest/api_requests_total anomalous (z=98.4, 196.8% vs baseline) [`E-006`]
- `2026-12-17T12:03:00Z` metric_anomaly — composer.carrier_rates_ingest/http_429_count anomalous (z=10.0, None% vs baseline) [`E-006`]
- `2026-12-17T12:03:00Z` metric_anomaly — composer.carrier_rates_ingest/job_duration_seconds anomalous (z=-24.11, -85.2% vs baseline) [`E-006`]
- `2026-12-17T12:03:00Z` metric_anomaly — composer.carrier_rates_ingest/lanes_failed anomalous (z=5523.4, 818900.0% vs baseline) [`E-006`]
- `2026-12-17T12:04:00Z` alert — alert partial_load_ratio on composer.carrier_rates_ingest [`E-003`]
- `2026-12-17T12:13:00Z` alert — alert row_count_anomaly on dbt.stg_carrier_rates [`E-003`]
- `2026-12-17T12:25:00Z` first_error — first error on bq.raw.carrier_rates: Row count check failed: rows_loaded=4210 min_expected=11000 [`E-004`]
- `2026-12-17T12:25:00Z` signal — SIGNAL row_count_drop on bq.raw.carrier_rates: raw.carrier_rates loaded 4,210 rows in latest batch (expected ~12,400, min 11,000) [`E-001`]
- `2026-12-17T12:40:00Z` alert — alert quote_fallback_rate_high on svc.checkout_quote_api [`E-003`]
- `2026-12-17T12:45:00Z` ticket — ticket T-3302 from checkout-oncall (Farah) [`E-009`]

## Guardrails

- Read-only: gateway exposes only read verbs; bundle opened read-only; no write code path; write attempts blocked: 0
- Bundle fingerprint (SHA-256 over 14 files): before `32a02919172e415c…` after `32a02919172e415c…` — unchanged (read-only verified)
- Redactions: {"email": 30}
- Prompt-injection flags: 0
- Evidence grounding: 6/6 claims verified; unsupported: 0

## Usage

- Tool calls: 21 · LLM calls: 0 · tokens in/out: 0/0 · wall clock: 0.12s
- Compute: CPU 0.12 s · process peak memory 30.1 MB · 12 CPUs · Python 3.12.10 on win32
- Agent: anet 1.0.0 mode=offline model=None

## Evidence index

- `E-001` **cited** get_signal — Triggering signal AL-92133: row_count_drop (sha256 3ef2a92b14c6)
- `E-002` **cited** get_lineage — lineage of bq.raw.carrier_rates (both, depth 8) (sha256 1060d7f0585e)
- `E-003` **cited** list_alerts — 4 alert(s) in window (sha256 5a53a06a1b37)
- `E-004` **cited** search_logs — 21 matching log line(s) (ERROR=3, WARNING=18) (sha256 64d69cf8e8b0)
- `E-005` list_runs — 30 run(s): success=30 (sha256 d8b5a88e1306)
- `E-006` **cited** get_metrics — 6 metric series, 6 anomalous (sha256 358e58c8c0f9)
- `E-007` **cited** list_changes — 5 change(s) between 2026-12-10T12:25:00Z and 2026-12-17T18:25:00Z (sha256 cb90fad6f4f1)
- `E-008` **cited** get_service_status — 3 provider/dependency status event(s) overlapping window (sha256 1c2f3f4feca9)
- `E-009` **cited** list_tickets — 1 ticket(s) (sha256 dcd294e9bfd0)
- `E-010` get_table_metadata — metadata for 2 table(s) (sha256 6cb12e37b682)
- `E-011` **cited** get_change — change cf21d88: carrier_rates_ingest: raise concurrency to speed up runs (PR #311, run time was ~25 min) (sha256 a681c1d42251)
- `E-012` **cited** get_change — change lk-7802: pricing_ops: update colour thresholds for margin tile (sha256 71d074ea230a)
- `E-013` **cited** get_change — change cfg-1215: Composer scheduler CPU 2 -> 3 vCPU (sha256 c7241d1398e9)
- `E-014` search_past_incidents — 2 similar past incident(s) (sha256 60feafb8acdf)
- `E-015` **cited** search_logs — 8 matching log line(s) (ERROR=1, WARNING=7) (sha256 abf611a19ae7)
- `E-016` list_changes — 4 change(s) between 2026-12-10T12:25:00Z and 2026-12-17T18:25:00Z (sha256 3dcf087cf74d)
- `E-017` list_changes — 3 change(s) between 2026-12-10T12:25:00Z and 2026-12-17T18:25:00Z (sha256 ed2edf94ae3c)
- `E-018` **cited** search_logs — 1 matching log line(s) (ERROR=1) (sha256 8908234a9c26)
- `E-019` search_logs — 0 matching log line(s) () (sha256 84ac63a80572)
- `E-020` list_files — 0 file(s) (sha256 18185955f5bb)
- `E-021` search_logs — 0 matching log line(s) () (sha256 84ac63a80572)

---
Decide with: `python -m anet decide INC-2004 approve|reject|more --by <name> --note "..."`
