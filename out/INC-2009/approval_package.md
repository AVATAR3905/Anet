# SEV2 Infrastructure or configuration change — table_freshness_breach on bq.curated.customer_sessions

**Package** `PKG-INC-2009-1d93eef9` · **Incident** `INC-2009` · **Status** `PENDING_HUMAN_APPROVAL` · generated 2026-12-29T17:19:00Z

> The agent has stopped at the human approval gate. Nothing has been changed. Recommendation status: **PROPOSED — NOT APPLIED. Advisory only; requires human approval and the team's normal change process.**.

## Summary

| | |
|---|---|
| Initial signal | monitoring signal (signal.json) |
| Verdict | incident |
| Severity | SEV2 — highest criticality among affected assets: tier1; signal breaches threshold (freshness_minutes=1561 vs 1560); freshness SLA of 1560 min breached; downstream spread: 6 affected asset(s), 4 related alert(s), consumers: bq.analytics.marketing_daily, bq.curated.customer_sessions, dash.marketing.attribution, dataproc.sessionize_events, dbt.fct_marketing_attribution, marketing leadership |
| Failure class | Infrastructure or configuration change (Infrastructure / runtime configuration) |
| What broke | bq.curated.customer_sessions: Table curated.customer_sessions not updated for 1561 minutes (SLA 1560) |
| Where (root cause component) | infra.dataproc.etl_cluster |
| First affected component | infra.dataproc.etl_cluster (onset 2026-12-15T04:00:00Z) |
| Why | An infrastructure/config change reduced compute resources (memory/CPU/workers) below what the workload needs, causing OOM/kill or timeouts. Located at infra.dataproc.etl_cluster (infra change tf-9b21c). |
| What to change | Restore the previous resource sizing changed in tf-9b21c (dataproc/etl_cluster.tf), or right-size it with headroom, via the IaC pipeline. |
| Confidence | **0.86 (high)** — support 0.86 for 'infra_config_change/resource_reduction', margin 0.37 over data_pipeline_failure/resource_exhaustion_from_growth, 4 independent evidence type(s), 100% of key data sources available |

### Missing evidence

- Not available in bundle: User/support tickets
- Not available in bundle: Source data samples and baselines

### Evidence status: confirmed, assumed, unavailable

**Confirmed findings** (each backed by retrieved evidence)

- root cause: An infrastructure/config change reduced compute resources (memory/CPU/workers) below what the workload needs, causing OOM/kill or timeouts. Located at infra.dataproc.etl_cluster (infra change tf-9b21c). [`E-010`]
- infra change tf-9b21c on infra.dataproc.etl_cluster (first new failure signature 15 min after this change): FINOPS-212: right-size etl-batch-prod workers (n2-highmem-8 -> n2-standard-4) and executor memory; est. saving $3.1k/month [`E-010`]
- First failure at infra.dataproc.etl_cluster: Container [pid=21044,containerID=container_1765980001234_0007_01_000006] is running beyond physical memory limits. Current usage: 9.2 GB of 9 GB physical memory used; 17.1 GB of 18.9 GB virtual memory [`E-004`]
- Impact propagates downstream along lineage: infra.dataproc.etl_cluster → dataproc.sessionize_events → bq.curated.customer_sessions [`E-002`]
- Related alert bigquery_slot_utilization_high on bq.analytics.marketing_daily [`E-003`]
- Observed symptom (the signal): Table curated.customer_sessions not updated for 1561 minutes (SLA 1560) [`E-001`]
- ruled out: The job ran out of memory/disk/time because its input grew past what its unchanged resources can handle (no change caused it) [`E-010`]
- ruled out: A recent change to application/framework code introduced a defect (logic, timezone, pagination, error handling) that corrupts or drops data or crashes the job [`E-004`, `E-011`, `E-011`]
- ruled out: A managed cloud service was degraded in the region at the time, causing errors/retries; no internal change is responsible [`E-011`]

**Assumptions** (not verified by the agent)

- The bundle is an accurate, complete-as-labelled snapshot of the platform at incident time.
- Timestamps from different systems are comparable (UTC, synchronised clocks); event order relies on this.
- Change tf-9b21c is linked to the failure by timing and dependency position; no shared identifier (column, table, field) ties them directly.

**Alternatives not ruled out**

- A required upstream input (file, partition, table or upstream task) was missing or late, so the pipeline failed or waited (inconclusive, 0.212)
- Network connectivity to a dependency failed (firewall/VPC/DNS/TLS change or endpoint unreachable) (inconclusive, 0.18)

**Sources read:** Surrounding alerts (alerts.jsonl), Application/pipeline logs (logs.jsonl), Metric time series (metrics.jsonl), Pipeline run history (runs.jsonl), Dependency/lineage graph (lineage.json), Change/deploy/IAM audit history (changes.jsonl), Table schema metadata & history (metadata.json), Cloud/dependency status feed (status.jsonl), Past incident records, Repository snapshot, Deployed configuration files  
**Sources not available:** User/support tickets, Source data samples and baselines

## Root cause and causal chain

**Root cause:** An infrastructure/config change reduced compute resources (memory/CPU/workers) below what the workload needs, causing OOM/kill or timeouts. Located at infra.dataproc.etl_cluster (infra change tf-9b21c).  
Change: `tf-9b21c` · evidence `E-010`

1. **root_cause** `infra.dataproc.etl_cluster` 2026-12-16T14:20:00Z: infra change tf-9b21c on infra.dataproc.etl_cluster (first new failure signature 15 min after this change): FINOPS-212: right-size etl-batch-prod workers (n2-highmem-8 -> n2-standard-4) and executor memory; est. saving $3.1k/month [`E-010`]
2. **first_failure** `infra.dataproc.etl_cluster` 2026-12-17T02:11:27Z: First failure at infra.dataproc.etl_cluster: Container [pid=21044,containerID=container_1765980001234_0007_01_000006] is running beyond physical memory limits. Current usage: 9.2 GB of 9 GB physical memory used; 17.1 GB of 18.9 GB virtual memory [`E-004`]
3. **propagation** `infra.dataproc.etl_cluster → dataproc.sessionize_events → bq.curated.customer_sessions` : Impact propagates downstream along lineage: infra.dataproc.etl_cluster → dataproc.sessionize_events → bq.curated.customer_sessions [`E-002`]
4. **propagation** `bq.analytics.marketing_daily` 2026-12-16T18:40:00Z: Related alert bigquery_slot_utilization_high on bq.analytics.marketing_daily [`E-003`]
5. **symptom** `bq.curated.customer_sessions` 2026-12-17T05:15:00Z: Observed symptom (the signal): Table curated.customer_sessions not updated for 1561 minutes (SLA 1560) [`E-001`]

## Recommendation (PROPOSED — NOT APPLIED)

**infra_change**: Restore the previous resource sizing changed in tf-9b21c (dataproc/etl_cluster.tf), or right-size it with headroom, via the IaC pipeline.

**Actions**

1. Revert the sizing change in tf-9b21c (proposed patch below, NOT applied)
1. If cost reduction was the goal, right-size using observed peak memory + 30% headroom instead
1. Re-run failed jobs after the infrastructure change is applied by an authorised engineer

**Proposed patch** (PROPOSED — NOT APPLIED. Advisory only; requires human approval and the team's normal change process.): Reverse of tf-9b21c restricted to the hunks it introduced (minimal revert). Review for intentional parts of the change before use.

```diff
--- b/dataproc/etl_cluster.tf
+++ a/dataproc/etl_cluster.tf
@@ -14,12 +14,12 @@ resource "google_dataproc_cluster" "etl" {
     worker_config {
+      num_instances = 6
+      machine_type  = "n2-highmem-8"
-      num_instances = 8
-      machine_type  = "n2-standard-4"
     }
     software_config {
       image_version = "2.2-debian12"
       override_properties = {
+        "spark:spark.executor.memory"         = "18g"
+        "spark:spark.executor.memoryOverhead" = "3g"
-        "spark:spark.executor.memory"         = "8g"
-        "spark:spark.executor.memoryOverhead" = "1g"
         "spark:spark.executor.cores"          = "4"
         "spark:spark.sql.shuffle.partitions"  = "400"
```

**Risks**

- Reverting restores the previous (higher) cost
- Cluster recreation may interrupt other jobs sharing it

**Impact / blast radius:** 5 downstream asset(s) depend on infra.dataproc.etl_cluster — consumers: bq.analytics.marketing_daily, bq.curated.customer_sessions, dash.marketing.attribution, dataproc.sessionize_events, dbt.fct_marketing_attribution, marketing leadership

**Validation**

- Next runs complete without OOM/exit 137
- Peak memory utilisation < 80%
- Downstream tables fresh

**Rollback**

- Re-apply the reduced sizing (terraform revert of the revert)

## Detection

- Verdict: incident (incident score 1.05, false-alarm score 0.0)
  - for incident: error_logs 8 error-level log line(s)
  - for incident: failed_runs 2 failed run(s)
  - for incident: metric_anomaly bq.curated.customer_sessions/rows_written z=-27.58; dataproc.sessionize_events/job_duration_min z=-10.12; infra.dataproc.etl_cluster/worker_count z=6.67; infra.dataproc.etl_cluster/worker_memory_gb z=-15.0
- Grouped alerts: AL-93270, AL-93299, AL-93291, AL-93297
- Unrelated alerts (not grouped): —

## Hypotheses considered

| Hypothesis | Status | Score | Located at | Evidence |
|---|---|---|---|---|
| infra_config_change/resource_reduction | supported | 0.86 | infra.dataproc.etl_cluster tf-9b21c | `E-004`, `E-005`, `E-006`, `E-010` |
| data_pipeline_failure/resource_exhaustion_from_growth | refuted | 0.49 | infra.dataproc.etl_cluster  | `E-004`, `E-005` |
| data_pipeline_failure/upstream_dependency_missing | inconclusive | 0.21 | infra.dataproc.etl_cluster  | `E-005`, `E-006` |
| auth_permission_connectivity/network_connectivity | inconclusive | 0.18 | infra.dataproc.etl_cluster tf-9b21c | `E-004`, `E-010` |
| application_code_defect/code_regression | refuted | 0.12 | dataproc.sessionize_events c20ae91 | `E-004`, `E-011` |
| cloud_service_degradation/provider_service_incident | refuted | 0.10 | infra.dataproc.etl_cluster  | `E-004`, `E-008` |

## Timeline

- `2026-12-12T09:10:00Z` change — commit c20ae91 on dataproc.sessionize_events: sessionize_events: log session count after write [`E-011`]
- `2026-12-14T08:45:00Z` change — iam iam-6120 on bq.analytics.marketing_daily: Grant dataViewer on marketing dataset to bi-readers group [`E-007`]
- `2026-12-15T04:00:00Z` metric_anomaly — infra.dataproc.etl_cluster/yarn_containers_killed anomalous (z=10.0, None% vs baseline) [`E-006`]
- `2026-12-15T11:00:00Z` change — commit b5e7d20 on dbt.fct_marketing_attribution: fct_marketing_attribution: document columns in schema.yml [`E-007`]
- `2026-12-16T14:20:00Z` change (SUSPECT) — infra tf-9b21c on infra.dataproc.etl_cluster: FINOPS-212: right-size etl-batch-prod workers (n2-highmem-8 -> n2-standard-4) and executor memory; est. saving $3.1k/month [`E-010`]
- `2026-12-16T14:35:00Z` metric_anomaly — infra.dataproc.etl_cluster/worker_count anomalous (z=6.67, 33.3% vs baseline) [`E-006`]
- `2026-12-16T14:35:00Z` metric_anomaly — infra.dataproc.etl_cluster/worker_memory_gb anomalous (z=-15.0, -75.0% vs baseline) [`E-006`]
- `2026-12-16T16:05:00Z` change — deploy dep-72f1a on composer.sessions_daily: Deploy DAG sessions_daily: add Slack on_failure_callback [`E-012`]
- `2026-12-16T18:40:00Z` alert — alert bigquery_slot_utilization_high on bq.analytics.marketing_daily [`E-003`]
- `2026-12-17T01:40:00Z` provider_status — Cloud Storage [us-central1] degraded: Elevated latency (503 SlowDown) for a small percentage of requests; resolved [`E-008`]
- `2026-12-17T02:00:10Z` run_failed — run sess-20261217 on dataproc.sessionize_events failed: Dataproc job failed: ExecutorLostFailure ... exit status: 137 (Container killed by YARN for exceeding memory limits) [`E-005`]
- `2026-12-17T02:12:05Z` first_error — first error on dataproc.sessionize_events: Exception in task 87.1 in stage 6.0 (TID 3461): java.lang.OutOfMemoryError: Java heap space [`E-004`]
- `2026-12-17T02:15:00Z` alert — alert dataproc_yarn_containers_killed on infra.dataproc.etl_cluster [`E-003`]
- `2026-12-17T02:20:41Z` first_error — first error on infra.dataproc.etl_cluster: etl-batch-prod-w-5: oom-killer invoked, killed process 21873 (java) total-vm:12844120kB; YARN container exit status 137 [`E-004`]
- `2026-12-17T02:31:40Z` first_error — first error on composer.sessions_daily: Dataproc job failed: state=ERROR; retrying in 5 minutes (try 1 of 3) [`E-004`]
- `2026-12-17T02:32:10Z` alert — alert task_failed on composer.sessions_daily [`E-003`]
- `2026-12-17T03:43:05Z` run_failed — run sess-20261217-dbt on dbt.fct_marketing_attribution upstream_failed:  [`E-005`]
- `2026-12-17T03:43:05Z` alert — alert task_failed on composer.sessions_daily [`E-003`]
- `2026-12-17T04:00:00Z` metric_anomaly — bq.curated.customer_sessions/rows_written anomalous (z=-27.58, -100.0% vs baseline) [`E-006`]
- `2026-12-17T04:00:00Z` metric_anomaly — dataproc.sessionize_events/job_duration_min anomalous (z=-10.12, -54.7% vs baseline) [`E-006`]
- `2026-12-17T04:00:00Z` metric_anomaly — infra.dataproc.etl_cluster/yarn_memory_utilization_max_pct anomalous (z=9.58, 55.0% vs baseline) [`E-006`]
- `2026-12-17T05:15:00Z` signal — SIGNAL table_freshness_breach on bq.curated.customer_sessions: Table curated.customer_sessions not updated for 1561 minutes (SLA 1560) [`E-001`]

## Guardrails

- Read-only: gateway exposes only read verbs; bundle opened read-only; no write code path; write attempts blocked: 0
- Bundle fingerprint (SHA-256 over 16 files): before `efe601bd60570a3d…` after `efe601bd60570a3d…` — unchanged (read-only verified)
- Redactions: {"email": 28}
- Prompt-injection flags: 0
- Evidence grounding: 6/6 claims verified; unsupported: 0

## Usage

- Tool calls: 23 · LLM calls: 0 · tokens in/out: 0/0 · wall clock: 0.12s
- Compute: CPU 0.11 s · process peak memory 31.0 MB · 12 CPUs · Python 3.12.10 on win32
- Agent: anet 1.0.0 mode=offline model=None

## Evidence index

- `E-001` **cited** get_signal — Triggering signal AL-93310: table_freshness_breach (sha256 248f56dfb9da)
- `E-002` **cited** get_lineage — lineage of bq.curated.customer_sessions (both, depth 8) (sha256 9bc92371eb64)
- `E-003` **cited** list_alerts — 4 alert(s) in window (sha256 0faccaf03b45)
- `E-004` **cited** search_logs — 13 matching log line(s) (ERROR=8, WARNING=5) (sha256 ea6d0ed6f2cc)
- `E-005` **cited** list_runs — 16 run(s): failed=3, success=12, upstream_failed=1 (sha256 9fa2de517b4a)
- `E-006` **cited** get_metrics — 8 metric series, 6 anomalous (sha256 c7a3c3349751)
- `E-007` **cited** list_changes — 5 change(s) between 2026-12-10T05:15:00Z and 2026-12-17T11:15:00Z (sha256 27754bee688b)
- `E-008` **cited** get_service_status — 1 provider/dependency status event(s) overlapping window (sha256 ef2179aab9c9)
- `E-009` get_table_metadata — metadata for 1 table(s) (sha256 04e4550eda84)
- `E-010` **cited** get_change — change tf-9b21c: FINOPS-212: right-size etl-batch-prod workers (n2-highmem-8 -> n2-standard-4) and executor (sha256 3ff76b8acc82)
- `E-011` **cited** get_change — change c20ae91: sessionize_events: log session count after write (sha256 b9d2d0bed88c)
- `E-012` **cited** get_change — change dep-72f1a: Deploy DAG sessions_daily: add Slack on_failure_callback (sha256 78e1886d220f)
- `E-013` search_past_incidents — 1 similar past incident(s) (sha256 4d93013a261b)
- `E-014` list_changes — 2 change(s) between 2026-12-10T05:15:00Z and 2026-12-17T11:15:00Z (sha256 e38ac10f11bd)
- `E-015` **cited** search_logs — 7 matching log line(s) (ERROR=4, WARNING=3) (sha256 cc1ec69f40c8)
- `E-016` list_changes — 1 change(s) between 2026-12-10T05:15:00Z and 2026-12-17T11:15:00Z (sha256 3c89dbdd8d50)
- `E-017` list_runs — 16 run(s): failed=3, success=12, upstream_failed=1 (sha256 9fa2de517b4a)
- `E-018` search_logs — 0 matching log line(s) () (sha256 84ac63a80572)
- `E-019` search_logs — 0 matching log line(s) () (sha256 84ac63a80572)
- `E-020` get_metrics — 8 metric series, 6 anomalous (sha256 c7a3c3349751)
- `E-021` list_changes — 3 change(s) between 2026-12-10T05:15:00Z and 2026-12-17T11:15:00Z (sha256 8028caba698e)
- `E-022` search_logs — 0 matching log line(s) () (sha256 84ac63a80572)
- `E-023` search_logs — 0 matching log line(s) () (sha256 84ac63a80572)

---
Decide with: `python -m anet decide INC-2009 approve|reject|more --by <name> --note "..."`
