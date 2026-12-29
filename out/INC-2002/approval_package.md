# SEV2 Authentication, permissions, connectivity — table_freshness_breach on bq.analytics.shipment_otd

**Package** `PKG-INC-2002-d252fb47` · **Incident** `INC-2002` · **Status** `PENDING_HUMAN_APPROVAL` · generated 2026-12-29T17:18:59Z

> The agent has stopped at the human approval gate. Nothing has been changed. Recommendation status: **PROPOSED — NOT APPLIED. Advisory only; requires human approval and the team's normal change process.**.

## Summary

| | |
|---|---|
| Initial signal | monitoring signal (signal.json) |
| Verdict | incident |
| Severity | SEV2 — highest criticality among affected assets: tier1; signal breaches threshold (freshness_minutes=1545 vs 1500); freshness SLA of 1500 min breached; downstream spread: 6 affected asset(s), 4 related alert(s), consumers: Carrier SLA report, Logistics Ops dashboard |
| Failure class | Authentication, permissions, connectivity (Identity & access / network) |
| What broke | bq.analytics.shipment_otd: Table analytics.shipment_otd not updated for 1545 minutes (SLA 1500) |
| Where (root cause component) | infra.iam.sa_bq_loader |
| First affected component | infra.iam.sa_bq_loader (onset 2026-12-18T01:00:02Z) |
| Why | A permission required by the job's identity was removed or never granted (IAM change), so calls fail with access denied. Located at infra.iam.sa_bq_loader (iam change e5b7a30). |
| What to change | Restore the minimal permission removed by e5b7a30 for the job identity (least privilege), via the IaC repository and its normal review. |
| Confidence | **0.88 (high)** — support 0.88 for 'auth_permission_connectivity/iam_permission_removed', margin 0.47 over data_pipeline_failure/upstream_dependency_missing, 3 independent evidence type(s), 100% of key data sources available |

### Missing evidence

- Not available in bundle: Cloud/dependency status feed (status.jsonl)
- Not available in bundle: Source data samples and baselines

### Evidence status: confirmed, assumed, unavailable

**Confirmed findings** (each backed by retrieved evidence)

- root cause: A permission required by the job's identity was removed or never granted (IAM change), so calls fail with access denied. Located at infra.iam.sa_bq_loader (iam change e5b7a30). [`E-010`]
- iam change e5b7a30 on infra.iam.sa_bq_loader (2.8 h before onset): terraform apply (PR #482 'IAM least-privilege cleanup') approved by sec-review [`E-010`]
- First failure at infra.iam.sa_bq_loader: AuditLog google.cloud.bigquery.v2.JobService.InsertJob principal=sa-bq-loader@acme-data-prod.iam.gserviceaccount.com status.code=7 PERMISSION_DENIED resource=projects/acme-data-prod/datasets/raw/table [`E-004`]
- Impact propagates downstream along lineage: infra.iam.sa_bq_loader → composer.shipments_load → bq.raw.shipments → dbt.stg_shipments → bq.analytics.shipment_otd [`E-002`]
- Related alert task_failed on composer.shipments_load [`E-003`]
- Related alert upstream_failed on dbt.stg_shipments [`E-003`]
- Related alert dashboard_stale_data on dash.logistics_ops [`E-003`]
- Observed symptom (the signal): Table analytics.shipment_otd not updated for 1545 minutes (SLA 1500) [`E-001`]
- ruled out: An infrastructure/config change reduced compute resources (memory/CPU/workers) below what the workload needs, causing OOM/kill or timeouts [`E-011`]
- ruled out: Network connectivity to a dependency failed (firewall/VPC/DNS/TLS change or endpoint unreachable) [`E-011`, `E-004`]

**Assumptions** (not verified by the agent)

- The bundle is an accurate, complete-as-labelled snapshot of the platform at incident time.
- Timestamps from different systems are comparable (UTC, synchronised clocks); event order relies on this.
- Change e5b7a30 is linked to the failure by timing and dependency position; no shared identifier (column, table, field) ties them directly.

**Alternatives not ruled out**

- A required upstream input (file, partition, table or upstream task) was missing or late, so the pipeline failed or waited (inconclusive, 0.403)
- A pipeline task exceeded its execution time (timeout / stuck worker / contention), so downstream data was not produced on time (inconclusive, 0.232)
- Credentials used by the job expired, were rotated or disabled, and the job still uses the old secret (inconclusive, 0.178)

**Sources read:** Surrounding alerts (alerts.jsonl), Application/pipeline logs (logs.jsonl), Metric time series (metrics.jsonl), Pipeline run history (runs.jsonl), Dependency/lineage graph (lineage.json), Change/deploy/IAM audit history (changes.jsonl), Table schema metadata & history (metadata.json), Past incident records, User/support tickets, Repository snapshot, Deployed configuration files  
**Sources not available:** Cloud/dependency status feed (status.jsonl), Source data samples and baselines

## Root cause and causal chain

**Root cause:** A permission required by the job's identity was removed or never granted (IAM change), so calls fail with access denied. Located at infra.iam.sa_bq_loader (iam change e5b7a30).  
Change: `e5b7a30` · evidence `E-010`

1. **root_cause** `infra.iam.sa_bq_loader` 2026-12-17T22:10:00Z: iam change e5b7a30 on infra.iam.sa_bq_loader (2.8 h before onset): terraform apply (PR #482 'IAM least-privilege cleanup') approved by sec-review [`E-010`]
2. **first_failure** `infra.iam.sa_bq_loader` 2026-12-18T01:00:12Z: First failure at infra.iam.sa_bq_loader: AuditLog google.cloud.bigquery.v2.JobService.InsertJob principal=sa-bq-loader@acme-data-prod.iam.gserviceaccount.com status.code=7 PERMISSION_DENIED resource=projects/acme-data-prod/datasets/raw/table [`E-004`]
3. **propagation** `infra.iam.sa_bq_loader → composer.shipments_load → bq.raw.shipments → dbt.stg_shipments → bq.analytics.shipment_otd` : Impact propagates downstream along lineage: infra.iam.sa_bq_loader → composer.shipments_load → bq.raw.shipments → dbt.stg_shipments → bq.analytics.shipment_otd [`E-002`]
4. **propagation** `composer.shipments_load` 2026-12-18T01:31:00Z: Related alert task_failed on composer.shipments_load [`E-003`]
5. **propagation** `dbt.stg_shipments` 2026-12-18T03:02:00Z: Related alert upstream_failed on dbt.stg_shipments [`E-003`]
6. **propagation** `dash.logistics_ops` 2026-12-18T05:30:00Z: Related alert dashboard_stale_data on dash.logistics_ops [`E-003`]
7. **symptom** `bq.analytics.shipment_otd` 2026-12-18T05:15:00Z: Observed symptom (the signal): Table analytics.shipment_otd not updated for 1545 minutes (SLA 1500) [`E-001`]

## Recommendation (PROPOSED — NOT APPLIED)

**permission_change**: Restore the minimal permission removed by e5b7a30 for the job identity (least privilege), via the IaC repository and its normal review.

**Actions**

1. Restore the specific role binding removed in e5b7a30 in terraform/iam.tf (proposed patch below, NOT applied)
1. Scope the grant to the affected resource (dataset/bucket), not project-wide
1. Re-run the failed loads after the change is applied by an authorised engineer

**Proposed patch** (PROPOSED — NOT APPLIED. Advisory only; requires human approval and the team's normal change process.): Reverse of e5b7a30 restricted to the hunks it introduced (minimal revert). Review for intentional parts of the change before use.

```diff
--- b/terraform/iam.tf
+++ a/terraform/iam.tf
@@ -41,10 +41,12 @@ resource "google_project_iam_member" "bq_loader_job_user" {
   member  = "serviceAccount:${google_service_account.bq_loader.email}"
 }

+resource "google_project_iam_member" "bq_loader_data_editor" {
+  project = var.project_id
+  role    = "roles/bigquery.dataEditor"
+  member  = "serviceAccount:${google_service_account.bq_loader.email}"
+}
-# Least-privilege cleanup: project-wide dataEditor removed.
-# TODO(sec): add dataset-scoped dataEditor grants once the dataset IAM module lands.

 resource "google_project_iam_member" "bq_loader_gcs_reader" {
   project = var.project_id
```

**Risks**

- Granting broader roles than before violates least privilege
- If the removal was intentional (security hardening), restoring it may conflict with policy — confirm with security owner

**Impact / blast radius:** 5 downstream asset(s) depend on infra.iam.sa_bq_loader — consumers: Carrier SLA report, Logistics Ops dashboard

**Validation**

- Policy troubleshooter / test-iam-permissions shows the permission granted
- Next load succeeds; table freshness restored
- No new PERMISSION_DENIED errors

**Rollback**

- Remove the restored binding (terraform revert) — returns to current (broken) state

## Detection

- Verdict: incident (incident score 1.15, false-alarm score 0.0)
  - for incident: error_logs 7 error-level log line(s)
  - for incident: failed_runs 2 failed run(s)
  - for incident: metric_anomaly bq.raw.shipments/rows_loaded z=-41.9; composer.shipments_load/bq_load_job_errors z=10.0
- Grouped alerts: AL-90398, AL-90401, AL-90405, AL-90420
- Unrelated alerts (not grouped): —

## Hypotheses considered

| Hypothesis | Status | Score | Located at | Evidence |
|---|---|---|---|---|
| auth_permission_connectivity/iam_permission_removed | supported | 0.88 | infra.iam.sa_bq_loader e5b7a30 | `E-004`, `E-005`, `E-010` |
| data_pipeline_failure/upstream_dependency_missing | inconclusive | 0.40 | infra.iam.sa_bq_loader  | `E-004`, `E-005`, `E-006` |
| data_pipeline_failure/task_timeout_or_resource_contention | inconclusive | 0.23 | infra.iam.sa_bq_loader  | `E-004`, `E-005` |
| auth_permission_connectivity/credential_expired_or_rotated | inconclusive | 0.18 | dbt.stg_shipments sec-1216 | `E-004`, `E-012` |
| infra_config_change/resource_reduction | refuted | 0.15 | src.gcs.carrier_manifests gcs-0417 | `E-004`, `E-005`, `E-011` |
| auth_permission_connectivity/network_connectivity | refuted | 0.12 | src.gcs.carrier_manifests gcs-0417 | `E-004`, `E-011` |

## Timeline

- `2026-12-12T08:30:00Z` change — commit 9c02ab4 on composer.shipments_load: shipments_load: set retries=2, retry_delay=15m [`E-007`]
- `2026-12-13T14:00:00Z` change — commit 5d7e1f0 on bq.analytics.shipment_otd: Document columns for shipment_otd [`E-007`]
- `2026-12-16T11:00:00Z` change — config sec-1216 on dbt.stg_shipments: Scheduled 90-day rotation of sa-dbt-runner key (Secret Manager dbt-runner-key v7); dbt run on 2026-12-17 verified OK [`E-012`]
- `2026-12-17T16:20:00Z` change — infra gcs-0417 on src.gcs.carrier_manifests: carrier-manifests bucket: add lifecycle rule delete after 90 days [`E-011`]
- `2026-12-17T22:10:00Z` change (SUSPECT) — iam e5b7a30 on infra.iam.sa_bq_loader: terraform apply (PR #482 'IAM least-privilege cleanup') approved by sec-review [`E-010`]
- `2026-12-18T01:00:02Z` run_failed — run run-6218 on composer.shipments_load failed: 403 Forbidden: Access Denied: Table acme-data-prod:raw.shipments: Permission bigquery.tables.updateData denied [`E-005`]
- `2026-12-18T01:00:11Z` first_error — first error on composer.shipments_load: google.api_core.exceptions.Forbidden: 403 POST https://bigquery.googleapis.com/bigquery/v2/projects/acme-data-prod/jobs?prettyPrint=false: Access Denied: Table  [`E-004`]
- `2026-12-18T01:00:12Z` first_error — first error on infra.iam.sa_bq_loader: AuditLog google.cloud.bigquery.v2.JobService.InsertJob principal=sa-bq-loader@acme-data-prod.iam.gserviceaccount.com status.code=7 PERMISSION_DENIED resource=pr [`E-004`]
- `2026-12-18T01:05:00Z` metric_anomaly — bq.raw.shipments/rows_loaded anomalous (z=-41.9, -100.0% vs baseline) [`E-006`]
- `2026-12-18T01:31:00Z` alert — alert task_failed on composer.shipments_load [`E-003`]
- `2026-12-18T02:40:00Z` alert — alert gcs_egress_spike on src.gcs.carrier_manifests [`E-003`]
- `2026-12-18T03:00:05Z` run_failed — run run-6318 on dbt.stg_shipments upstream_failed: upstream task load_shipments failed [`E-005`]
- `2026-12-18T03:02:00Z` alert — alert upstream_failed on dbt.stg_shipments [`E-003`]
- `2026-12-18T05:15:00Z` first_error — first error on bq.analytics.shipment_otd: Freshness SLA breached: last_modified=2026-12-17T03:31:20Z age=1545m sla=1500m [`E-004`]
- `2026-12-18T05:15:00Z` signal — SIGNAL table_freshness_breach on bq.analytics.shipment_otd: Table analytics.shipment_otd not updated for 1545 minutes (SLA 1500) [`E-001`]
- `2026-12-18T05:25:00Z` ticket — ticket T-3188 from control-tower-lead (Imran) [`E-008`]
- `2026-12-18T05:30:00Z` alert — alert dashboard_stale_data on dash.logistics_ops [`E-003`]

## Guardrails

- Read-only: gateway exposes only read verbs; bundle opened read-only; no write code path; write attempts blocked: 0
- Bundle fingerprint (SHA-256 over 14 files): before `17854a251e5385ae…` after `17854a251e5385ae…` — unchanged (read-only verified)
- Redactions: {"email": 30, "phone": 2, "secret_assignment": 2}
- Prompt-injection flags: 0
- Evidence grounding: 8/8 claims verified; unsupported: 0

## Usage

- Tool calls: 23 · LLM calls: 0 · tokens in/out: 0/0 · wall clock: 0.16s
- Compute: CPU 0.14 s · process peak memory 29.3 MB · 12 CPUs · Python 3.12.10 on win32
- Agent: anet 1.0.0 mode=offline model=None

## Evidence index

- `E-001` **cited** get_signal — Triggering signal AL-90412: table_freshness_breach (sha256 5798f85f6f25)
- `E-002` **cited** get_lineage — lineage of bq.analytics.shipment_otd (both, depth 8) (sha256 be13ee506323)
- `E-003` **cited** list_alerts — 4 alert(s) in window (sha256 1029def06cf6)
- `E-004` **cited** search_logs — 14 matching log line(s) (CRITICAL=1, ERROR=6, WARNING=7) (sha256 cb40b1e67945)
- `E-005` **cited** list_runs — 16 run(s): failed=3, success=12, upstream_failed=1 (sha256 7c708fed84c8)
- `E-006` **cited** get_metrics — 4 metric series, 2 anomalous (sha256 0a0b5886d80e)
- `E-007` **cited** list_changes — 5 change(s) between 2026-12-11T05:15:00Z and 2026-12-18T11:15:00Z (sha256 73da7da87487)
- `E-008` **cited** list_tickets — 1 ticket(s) (sha256 5a30385e4206)
- `E-009` get_table_metadata — metadata for 2 table(s) (sha256 4dd35a6d4ba2)
- `E-010` **cited** get_change — change e5b7a30: terraform apply (PR #482 'IAM least-privilege cleanup') approved by sec-review (sha256 0d3949870e5d)
- `E-011` **cited** get_change — change gcs-0417: carrier-manifests bucket: add lifecycle rule delete after 90 days (sha256 0949a20c42ae)
- `E-012` **cited** get_change — change sec-1216: Scheduled 90-day rotation of sa-dbt-runner key (Secret Manager dbt-runner-key v7); dbt run (sha256 9a38c62575f6)
- `E-013` search_past_incidents — 2 similar past incident(s) (sha256 cfb57a4e2ee8)
- `E-014` list_changes — 3 change(s) between 2026-12-11T05:15:00Z and 2026-12-18T11:15:00Z (sha256 cf0e1d312230)
- `E-015` **cited** search_logs — 5 matching log line(s) (ERROR=5) (sha256 7e054b3a1929)
- `E-016` search_logs — 0 matching log line(s) () (sha256 84ac63a80572)
- `E-017` list_runs — 16 run(s): failed=3, success=12, upstream_failed=1 (sha256 7c708fed84c8)
- `E-018` **cited** search_logs — 1 matching log line(s) (ERROR=1) (sha256 6c02f2e7afd9)
- `E-019` search_logs — 0 matching log line(s) () (sha256 84ac63a80572)
- `E-020` get_metrics — 4 metric series, 2 anomalous (sha256 0a0b5886d80e)
- `E-021` search_logs — 0 matching log line(s) () (sha256 84ac63a80572)
- `E-022` list_changes — 3 change(s) between 2026-12-11T05:15:00Z and 2026-12-18T11:15:00Z (sha256 96a09c98cf2b)
- `E-023` get_service_status — 0 provider/dependency status event(s) overlapping window (sha256 b766b1184734)

---
Decide with: `python -m anet decide INC-2002 approve|reject|more --by <name> --note "..."`
