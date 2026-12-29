# SEV1 GCP service degradation or misconfiguration — streaming_freshness_breach on bq.raw.clickstream

**Package** `PKG-INC-2005-6add6af6` · **Incident** `INC-2005` · **Status** `PENDING_HUMAN_APPROVAL` · generated 2026-12-29T16:50:07Z

> The agent has stopped at the human approval gate. Nothing has been changed. Recommendation status: **PROPOSED — NOT APPLIED. Advisory only; requires human approval and the team's normal change process.**.

## Summary

| | |
|---|---|
| Initial signal | monitoring signal (signal.json) |
| Verdict | incident |
| Severity | SEV1 — highest criticality among affected assets: tier1; signal breaches threshold (freshness_minutes=34 vs 15); freshness SLA of 15 min breached; silent data-correctness impact: jobs report success while data is wrong/incomplete; downstream spread: 6 affected asset(s), 4 related alert(s), consumers: n/a |
| Failure class | GCP service degradation or misconfiguration (Managed cloud service (BigQuery, Pub/Sub, Dataflow, GCS, Composer, Dataproc)) |
| What broke | bq.raw.clickstream: Table raw.clickstream has no new rows for 34 minutes (SLA 15) |
| Where (root cause component) | pubsub.clickstream_events |
| First affected component | dataflow.clickstream_enrich (onset 2026-12-17T21:56:21Z) |
| Why | A managed cloud service was degraded in the region at the time, causing errors/retries; no internal change is responsible. Located at pubsub.clickstream_events (gcp:Cloud Pub/Sub/us-central1 degraded (affects pubsub.clickstream_events)). |
| What to change | No code/config change recommended: wait for the provider incident to be resolved, escalate to the cloud provider if SLA is at risk, then backfill/catch up affected data. |
| Confidence | **0.57 (medium)** — support 0.83 for 'cloud_service_degradation/provider_service_incident', margin 0.15 over sql_transformation_error/logic_change_wrong_results, 2 independent evidence type(s), 100% of key data sources available |

### Missing evidence

- Not available in bundle: Source data samples and baselines
- Cloud provider status/incident history for the region
- Service-level error-rate metrics (e.g. Pub/Sub publish/pull errors)
- Whether other projects/regions were affected

### Evidence status: confirmed, assumed, unavailable

**Confirmed findings** (each backed by retrieved evidence)

- Cloud Pub/Sub (us-central1) reported 'degraded' from 2026-12-18T08:12:00Z: Elevated publish and subscribe error rates and latency in us-central1. Engineering is investigating; next update in 60 minutes. [`E-008`]
- First failure at dataflow.clickstream_enrich: Pub/Sub pull failed: io.grpc.StatusRuntimeException: UNAVAILABLE: The service is currently unavailable. Retrying with backoff 1s [`E-004`]
- Observed symptom (the signal): Table raw.clickstream has no new rows for 34 minutes (SLA 15) [`E-001`]

**Assumptions** (not verified by the agent)

- The bundle is an accurate, complete-as-labelled snapshot of the platform at incident time.
- Timestamps from different systems are comparable (UTC, synchronised clocks); event order relies on this.
- The root cause is the leading hypothesis on the evidence retrieved, not a confirmed finding; the observations below it are confirmed, the causal link is not.

**Alternatives not ruled out**

- A recent change to transformation logic (join/filter/aggregation) runs successfully but produces wrong results (e.g. join fan-out/duplicates) (supported, 0.678)
- An API/dependency was unavailable or changed its contract/version (5xx, unexpected payload, deprecated endpoint, library upgrade) (supported, 0.565)
- An external event (provider incident, dependency outage) overlapping the onset caused the anomaly (inconclusive, 0.413)
- The API provider lowered the quota/rate limit or plan (an external change, not ours), so unchanged traffic is now throttled with HTTP 429 (inconclusive, 0.349)
- A pipeline task exceeded its execution time (timeout / stuck worker / contention), so downstream data was not produced on time (inconclusive, 0.321)

**Sources read:** Surrounding alerts (alerts.jsonl), Application/pipeline logs (logs.jsonl), Metric time series (metrics.jsonl), Pipeline run history (runs.jsonl), Dependency/lineage graph (lineage.json), Change/deploy/IAM audit history (changes.jsonl), Table schema metadata & history (metadata.json), Cloud/dependency status feed (status.jsonl), Past incident records, User/support tickets, Repository snapshot, Deployed configuration files  
**Sources not available:** Source data samples and baselines

## Root cause and causal chain

**Root cause:** A managed cloud service was degraded in the region at the time, causing errors/retries; no internal change is responsible. Located at pubsub.clickstream_events (gcp:Cloud Pub/Sub/us-central1 degraded (affects pubsub.clickstream_events)).  
Change: `None` · evidence `E-008`

1. **root_cause** `pubsub.clickstream_events` 2026-12-18T08:12:00Z: Cloud Pub/Sub (us-central1) reported 'degraded' from 2026-12-18T08:12:00Z: Elevated publish and subscribe error rates and latency in us-central1. Engineering is investigating; next update in 60 minutes. [`E-008`]
2. **first_failure** `dataflow.clickstream_enrich` 2026-12-18T08:13:50Z: First failure at dataflow.clickstream_enrich: Pub/Sub pull failed: io.grpc.StatusRuntimeException: UNAVAILABLE: The service is currently unavailable. Retrying with backoff 1s [`E-004`]
3. **symptom** `bq.raw.clickstream` 2026-12-18T08:46:00Z: Observed symptom (the signal): Table raw.clickstream has no new rows for 34 minutes (SLA 15) [`E-001`]

## Recommendation (PROPOSED — NOT APPLIED)

**wait**: No code/config change recommended: wait for the provider incident to be resolved, escalate to the cloud provider if SLA is at risk, then backfill/catch up affected data.

**Actions**

1. Track the provider incident; open a support case referencing the incident and affected project/region
1. Do not deploy changes to the affected pipelines during the incident (avoids confounding)
1. After recovery, verify the pipeline catches up; trigger a backfill for gaps (human-triggered)
1. Optional follow-up: evaluate multi-region / dead-letter / retry-budget hardening

**Risks**

- Waiting extends staleness of downstream tables for the duration of the incident
- Manual retries during the incident amplify load and may hit quotas

**Impact / blast radius:** 5 downstream asset(s) depend on pubsub.clickstream_events

**Validation**

- Provider status shows resolved
- Error/retry rate back to baseline
- Freshness and row counts recovered, no gaps

**Rollback**

- Nothing is changed, so nothing to roll back

## Detection

- Verdict: incident (incident score 1.25, false-alarm score 0.15)
  - for incident: error_logs 6 error-level log line(s)
  - for incident: metric_anomaly bq.raw.clickstream/freshness_minutes z=21.58; pubsub.clickstream_events/num_undelivered_messages z=831.39
  - for incident: runs_succeeded_but_anomalous 
  - for incident: status_event_overlap 
- Grouped alerts: AL-93040, AL-93049, AL-93051, AL-93060
- Unrelated alerts (not grouped): —

## Hypotheses considered

| Hypothesis | Status | Score | Located at | Evidence |
|---|---|---|---|---|
| cloud_service_degradation/provider_service_incident | supported | 0.83 | pubsub.clickstream_events  | `E-004`, `E-008` |
| sql_transformation_error/logic_change_wrong_results | supported | 0.68 | dbt.sessionize d44f120 | `E-006`, `E-012` |
| api_rate_limit_dependency/dependency_outage_or_contract_change | supported | 0.56 | pubsub.clickstream_events  | `E-004`, `E-008` |
| generic/external_event | inconclusive | 0.41 | pubsub.clickstream_events  | `E-008` |
| api_rate_limit_dependency/provider_quota_reduced | inconclusive | 0.35 | pubsub.clickstream_events  | `E-004`, `E-008` |
| data_pipeline_failure/task_timeout_or_resource_contention | inconclusive | 0.32 | svc.web_tracker_gateway  | `E-004` |

## Timeline

- `2026-12-12T10:20:00Z` change — commit 5ca7e19 on dataflow.clickstream_enrich: clickstream_enrich: add device_family field [`E-024`]
- `2026-12-14T13:00:00Z` change — infra gcs-1214 on infra.gcs.dataflow_staging: Dataflow staging bucket: lifecycle delete after 7 days [`E-013`]
- `2026-12-16T11:05:00Z` provider_status — Cloud Storage [europe-west1] resolved: Elevated latency for object reads in europe-west1 [`E-008`]
- `2026-12-16T15:30:00Z` change — commit d44f120 on dbt.sessionize: sessionize: extend lookback window from 2h to 3h [`E-012`]
- `2026-12-17T09:00:00Z` change — dependency dep-0912 on svc.web_tracker_gateway: Bump google-cloud-pubsub 2.23.0 -> 2.26.0; deployed 2026-12-17T10:30Z, stable for 22h [`E-011`]
- `2026-12-18T00:00:00Z` provider_status — Dataflow [us-central1] operational: No incidents reported [`E-008`]
- `2026-12-18T00:00:00Z` provider_status — BigQuery [us] operational: No incidents reported [`E-008`]
- `2026-12-18T06:10:00Z` alert — alert bucket_object_count_high on infra.gcs.dataflow_staging [`E-003`]
- `2026-12-18T07:41:00Z` change — commit 8e02c7b on dataflow.clickstream_enrich: docs: add on-call runbook links to README [`E-025`]
- `2026-12-18T08:12:00Z` provider_status — Cloud Pub/Sub [us-central1] degraded: Elevated publish and subscribe error rates and latency in us-central1. Engineering is investigating; next update in 60 minutes. [`E-008`]
- `2026-12-18T08:13:05Z` first_error — first error on svc.web_tracker_gateway: google.api_core.exceptions.ServiceUnavailable: 503 The service is currently unavailable. [`E-004`]
- `2026-12-18T08:14:30Z` first_error — first error on dataflow.clickstream_enrich: Error while reading from Pub/Sub subscription clickstream-enrich-sub: io.grpc.StatusRuntimeException: DEADLINE_EXCEEDED: deadline exceeded after 59.998s [`E-004`]
- `2026-12-18T08:15:00Z` metric_anomaly — dataflow.clickstream_enrich/system_lag_seconds anomalous (z=339.77, 16791.7% vs baseline; matches weekly pattern) [`E-006`]
- `2026-12-18T08:15:00Z` metric_anomaly — pubsub.clickstream_events/oldest_unacked_message_age_seconds anomalous (z=477.76, 21250.0% vs baseline; matches weekly pattern) [`E-006`]
- `2026-12-18T08:15:00Z` metric_anomaly — svc.web_tracker_gateway/publish_error_ratio anomalous (z=538.24, 39900.0% vs baseline; matches weekly pattern) [`E-006`]
- `2026-12-18T08:31:00Z` alert — alert dataflow_system_lag_high on dataflow.clickstream_enrich [`E-003`]
- `2026-12-18T08:38:00Z` alert — alert pubsub_oldest_unacked_age on pubsub.clickstream_events [`E-003`]
- `2026-12-18T08:46:00Z` first_error — first error on bq.raw.clickstream: Freshness SLA breached: last_modified=2026-12-18T08:12:21Z age=34m sla=15m [`E-004`]
- `2026-12-18T08:46:00Z` signal — SIGNAL streaming_freshness_breach on bq.raw.clickstream: Table raw.clickstream has no new rows for 34 minutes (SLA 15) [`E-001`]
- `2026-12-18T08:52:00Z` alert — alert publish_error_ratio_high on svc.web_tracker_gateway [`E-003`]
- `2026-12-18T08:55:00Z` ticket — ticket T-3377 from growth-marketer (Ishaan) [`E-009`]
- `2026-12-18T09:00:00Z` metric_anomaly — bq.raw.clickstream/freshness_minutes anomalous (z=21.58, 1600.0% vs baseline) [`E-006`]
- `2026-12-18T09:00:00Z` metric_anomaly — pubsub.clickstream_events/num_undelivered_messages anomalous (z=831.39, 59631.5% vs baseline) [`E-006`]

## Guardrails

- Read-only: gateway exposes only read verbs; bundle opened read-only; no write code path; write attempts blocked: 0
- Bundle fingerprint (SHA-256 over 16 files): before `5fffba6061b38520…` after `5fffba6061b38520…` — unchanged (read-only verified)
- Redactions: {"email": 50}
- Prompt-injection flags: 0
- Evidence grounding: 4/4 claims verified; unsupported: 0

## Usage

- Tool calls: 27 · LLM calls: 0 · tokens in/out: 0/0 · wall clock: 1.09s
- Compute: CPU 1.02 s · process peak memory 30.5 MB · 12 CPUs · Python 3.12.10 on win32
- Agent: anet 1.0.0 mode=offline model=None

## Evidence index

- `E-001` **cited** get_signal — Triggering signal AL-93055: streaming_freshness_breach (sha256 20b20646232a)
- `E-002` **cited** get_lineage — lineage of bq.raw.clickstream (both, depth 8) (sha256 c71dca014394)
- `E-003` **cited** list_alerts — 4 alert(s) in window (sha256 6cf33deef28d)
- `E-004` **cited** search_logs — 24 matching log line(s) (ERROR=6, WARNING=18) (sha256 2fa43074c361)
- `E-005` list_runs — 40 run(s): success=40 (sha256 914cafa1ed49)
- `E-006` **cited** get_metrics — 7 metric series, 5 anomalous (sha256 f0c91c6c7a8e)
- `E-007` list_changes — 6 change(s) between 2026-12-11T08:46:00Z and 2026-12-18T14:46:00Z (sha256 bf1eaa250604)
- `E-008` **cited** get_service_status — 4 provider/dependency status event(s) overlapping window (sha256 5b58b86ebe63)
- `E-009` **cited** list_tickets — 1 ticket(s) (sha256 f0e415f31c14)
- `E-010` get_table_metadata — metadata for 1 table(s) (sha256 a363b7fe2c44)
- `E-011` **cited** get_change — change dep-0912: Bump google-cloud-pubsub 2.23.0 -> 2.26.0; deployed 2026-12-17T10:30Z, stable for 22h (sha256 d1ed275632ca)
- `E-012` **cited** get_change — change d44f120: sessionize: extend lookback window from 2h to 3h (sha256 5bb1721a71b8)
- `E-013` **cited** get_change — change gcs-1214: Dataflow staging bucket: lifecycle delete after 7 days (sha256 fa98ce1e4297)
- `E-014` search_past_incidents — 2 similar past incident(s) (sha256 d2a2dfac9c1a)
- `E-015` list_changes — 4 change(s) between 2026-12-11T08:46:00Z and 2026-12-18T14:46:00Z (sha256 1cbda815d9c2)
- `E-016` search_logs — 0 matching log line(s) () (sha256 84ac63a80572)
- `E-017` search_logs — 0 matching log line(s) () (sha256 84ac63a80572)
- `E-018` **cited** search_logs — 9 matching log line(s) (ERROR=4, WARNING=5) (sha256 7d5f2d636e08)
- `E-019` search_logs — 0 matching log line(s) () (sha256 84ac63a80572)
- `E-020` list_changes — 4 change(s) between 2026-12-11T08:46:00Z and 2026-12-18T14:46:00Z (sha256 1cbda815d9c2)
- `E-021` list_changes — 6 change(s) between 2026-12-04T08:46:00Z and 2026-12-18T14:46:00Z (sha256 bf1eaa250604)
- `E-022` **cited** search_logs — 24 matching log line(s) (ERROR=6, WARNING=18) (sha256 2fa43074c361)
- `E-023` get_lineage — lineage of svc.web_tracker_gateway (up, depth 8) (sha256 0df6cbca81c8)
- `E-024` **cited** get_change — change 5ca7e19: clickstream_enrich: add device_family field (sha256 aa84f8654507)
- `E-025` **cited** get_change — change 8e02c7b: docs: add on-call runbook links to README (sha256 d128c6f7422d)
- `E-026` search_logs — 5 matching log line(s) (ERROR=4, WARNING=1) (sha256 6f4d447a2166)
- `E-027` search_logs — 0 matching log line(s) () (sha256 84ac63a80572)

---
Decide with: `python -m anet decide INC-2005 approve|reject|more --by <name> --note "..."`
