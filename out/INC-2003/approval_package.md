# SEV1 SQL or transformation error — metric_anomaly on bq.analytics.daily_revenue

**Package** `PKG-INC-2003-603121f4` · **Incident** `INC-2003` · **Status** `PENDING_HUMAN_APPROVAL` · generated 2026-12-23T09:51:37Z

> The agent has stopped at the human approval gate. Nothing has been changed. Recommendation status: **PROPOSED — NOT APPLIED. Advisory only; requires human approval and the team's normal change process.**.

## Summary

| | |
|---|---|
| Initial signal | monitoring signal (signal.json) |
| Verdict | incident |
| Severity | SEV1 — highest criticality among affected assets: tier1; signal breaches threshold (daily_revenue=806420 vs 449000); silent data-correctness impact: jobs report success while data is wrong/incomplete; downstream spread: 4 affected asset(s), 3 related alert(s), consumers: Exec Revenue dashboard, Finance close pack |
| Failure class | SQL or transformation error (Transformation logic (dbt/BigQuery SQL/Spark)) |
| What broke | bq.analytics.daily_revenue: daily_revenue for 2026-12-16 is 806,420 USD, +96% vs 7-day baseline 411,300 (upper band 449,000) |
| Where (root cause component) | dbt.fct_revenue |
| First affected component | dbt.fct_revenue (onset 2026-12-17T04:08:00Z) |
| Why | A recent change to transformation logic (join/filter/aggregation) runs successfully but produces wrong results (e.g. join fan-out/duplicates). Located at dbt.fct_revenue (commit change 3fa91bd). |
| What to change | Revert or correct the transformation change 3fa91bd in models/marts/fct_revenue.sql, then rebuild the affected models/partitions. |
| Confidence | **0.57 (medium)** — support 0.66 for 'sql_transformation_error/logic_change_wrong_results', margin 0.30 over application_code_defect/dependency_upgrade_regression, 2 independent evidence type(s), 100% of key data sources available |

### Missing evidence

- Not available in bundle: Cloud/dependency status feed (status.jsonl)
- Row counts per model before/after the change
- Uniqueness test results for the join keys
- Compiled SQL of the model before and after the change

### Evidence status: confirmed, assumed, unavailable

**Confirmed findings** (each backed by retrieved evidence)

- commit change 3fa91bd on dbt.fct_revenue (17.2 h before onset): Add promo campaign attribution to fct_revenue (campaign_id), simplify promos CTE — touches identifiers seen in failure evidence: campaign_id [`E-011`]
- First failure at dbt.fct_revenue: row_count deviation check: fct_revenue merged rows 160,944 vs 14-day mean 82,100 (+96.0%, limit 15%) [`E-004`]
- Impact propagates downstream along lineage: dbt.fct_revenue → bq.analytics.fct_revenue → bq.analytics.daily_revenue [`E-002`]
- Related alert row_count_anomaly on bq.analytics.fct_revenue [`E-003`]
- Related alert tile_value_anomaly on dash.exec_revenue [`E-003`]
- Observed symptom (the signal): daily_revenue for 2026-12-16 is 806,420 USD, +96% vs 7-day baseline 411,300 (upper band 449,000) [`E-001`]

**Assumptions** (not verified by the agent)

- The bundle is an accurate, complete-as-labelled snapshot of the platform at incident time.
- Timestamps from different systems are comparable (UTC, synchronised clocks); event order relies on this.
- The root cause is the leading hypothesis on the evidence retrieved, not a confirmed finding; the observations below it are confirmed, the causal link is not.

**Alternatives not ruled out**

- An upstream producer changed the schema (field renamed/removed/retyped) without a coordinated consumer change, breaking the data contract (inconclusive, 0.441)
- A dependency/library/runtime version upgrade changed behaviour and broke the application (inconclusive, 0.357)
- Requests to an API dependency exceeded its rate limit (HTTP 429 / throttling), typically after a change that increased request concurrency or volume, leaving data partially loaded (inconclusive, 0.255)
- A transformation fails to compile or run (syntax, unknown name, bad cast, division by zero) after a code change (inconclusive, 0.17)
- A recent change on or upstream of the affected component caused the anomaly (change correlated by time, lineage and shared identifiers) (inconclusive, 0.156)

**Sources read:** Surrounding alerts (alerts.jsonl), Application/pipeline logs (logs.jsonl), Metric time series (metrics.jsonl), Pipeline run history (runs.jsonl), Dependency/lineage graph (lineage.json), Change/deploy/IAM audit history (changes.jsonl), Table schema metadata & history (metadata.json), Past incident records, User/support tickets, Repository snapshot, Deployed configuration files, Source data samples and baselines  
**Sources not available:** Cloud/dependency status feed (status.jsonl)

## Root cause and causal chain

**Root cause:** A recent change to transformation logic (join/filter/aggregation) runs successfully but produces wrong results (e.g. join fan-out/duplicates). Located at dbt.fct_revenue (commit change 3fa91bd).  
Change: `3fa91bd` · evidence `E-011`

1. **root_cause** `dbt.fct_revenue` 2026-12-16T10:30:00Z: commit change 3fa91bd on dbt.fct_revenue (17.2 h before onset): Add promo campaign attribution to fct_revenue (campaign_id), simplify promos CTE — touches identifiers seen in failure evidence: campaign_id [`E-011`]
2. **first_failure** `dbt.fct_revenue` 2026-12-17T04:08:00Z: First failure at dbt.fct_revenue: row_count deviation check: fct_revenue merged rows 160,944 vs 14-day mean 82,100 (+96.0%, limit 15%) [`E-004`]
3. **propagation** `dbt.fct_revenue → bq.analytics.fct_revenue → bq.analytics.daily_revenue` : Impact propagates downstream along lineage: dbt.fct_revenue → bq.analytics.fct_revenue → bq.analytics.daily_revenue [`E-002`]
4. **propagation** `bq.analytics.fct_revenue` 2026-12-17T04:08:00Z: Related alert row_count_anomaly on bq.analytics.fct_revenue [`E-003`]
5. **propagation** `dash.exec_revenue` 2026-12-17T05:20:00Z: Related alert tile_value_anomaly on dash.exec_revenue [`E-003`]
6. **symptom** `bq.analytics.daily_revenue` 2026-12-17T05:10:00Z: Observed symptom (the signal): daily_revenue for 2026-12-16 is 806,420 USD, +96% vs 7-day baseline 411,300 (upper band 449,000) [`E-001`]

## Recommendation (PROPOSED — NOT APPLIED)

**code_change**: Revert or correct the transformation change 3fa91bd in models/marts/fct_revenue.sql, then rebuild the affected models/partitions.

**Actions**

1. Revert the logic change in 3fa91bd (proposed patch below, NOT applied) or fix the join to use a unique key / dedupe
1. Rebuild the affected model(s) and every downstream model for partitions since 2026-12-17 04:08 UTC
1. Add a uniqueness/row-count regression test on the join key

**Proposed patch** (PROPOSED — NOT APPLIED. Advisory only; requires human approval and the team's normal change process.): Reverse of 3fa91bd restricted to the hunks it introduced (minimal revert). Review for intentional parts of the change before use.

```diff
--- b/models/marts/fct_revenue.sql
+++ a/models/marts/fct_revenue.sql
@@ -9,7 +9,8 @@ with lines as (
 ),

 promos as (
+    select promo_code, discount_pct
+    from {{ source('raw', 'promotions') }}
+    qualify row_number() over (partition by promo_code order by valid_from desc) = 1
-    select promo_code, discount_pct, campaign_id
-    from {{ source('raw', 'promotions') }}
 )

 select
@@ -18,7 +19,6 @@ select
     l.order_date,
     l.sku,
     l.quantity * l.unit_price * (1 - coalesce(p.discount_pct, 0)) as net_revenue,
-    p.campaign_id
 from lines l
 left join promos p on p.promo_code = l.promo_code
```

**Risks**

- Rebuilding re-publishes numbers already seen by business users — communicate the correction
- Reverting may also undo an intended part of the change

**Impact / blast radius:** 3 downstream asset(s) depend on dbt.fct_revenue — consumers: Exec Revenue dashboard, Finance close pack

**Validation**

- Row count and key metric (e.g. totals) return to within baseline range
- Uniqueness test on the grain key passes
- Spot-check reconciliation against the source system

**Rollback**

- git revert of the fix
- Restore model tables via time-travel snapshot

## Detection

- Verdict: incident (incident score 0.817, false-alarm score 0.15)
  - for incident: error_logs 1 error-level log line(s)
  - for incident: metric_anomaly bq.analytics.daily_revenue/daily_revenue z=14.96; bq.analytics.fct_revenue/rows_out z=38.98; bq.analytics.fct_revenue/rows_per_order_line z=18.96; dbt.fct_revenue/bytes_processed_gib z=51.6
  - for incident: runs_succeeded_but_anomalous 
- Grouped alerts: AL-91019, AL-91022, AL-91031
- Unrelated alerts (not grouped): —

## Hypotheses considered

| Hypothesis | Status | Score | Located at | Evidence |
|---|---|---|---|---|
| sql_transformation_error/logic_change_wrong_results | supported | 0.66 | dbt.fct_revenue 3fa91bd | `E-006`, `E-011` |
| schema_contract_change/upstream_schema_change | inconclusive | 0.44 | dbt.fct_revenue 3fa91bd | `E-004`, `E-009`, `E-011` |
| application_code_defect/dependency_upgrade_regression | inconclusive | 0.36 | dbt.fct_revenue 9a4be77 | `E-013` |
| api_rate_limit_dependency/rate_limited_by_dependency | inconclusive | 0.26 | dbt.fct_revenue 3fa91bd | `E-003`, `E-004`, `E-011` |
| sql_transformation_error/sql_compile_or_runtime_error | inconclusive | 0.17 | dbt.fct_revenue 3fa91bd | `E-004`, `E-011` |
| generic/recent_change_regression | inconclusive | 0.16 | dbt.fct_revenue 3fa91bd | `E-004`, `E-011` |

## Timeline

- `2026-12-10T11:15:00Z` change — commit b71c0de on bq.raw.promotions: Promotions loader: keep expired promo versions instead of overwriting [`E-007`]
- `2026-12-12T09:40:00Z` change — commit e90a3c4 on bq.analytics.daily_revenue: Docs: clarify net_revenue definition in daily_revenue [`E-023`]
- `2026-12-14T16:05:00Z` change — commit lk-7731 on dash.exec_revenue: Exec Revenue: add YoY comparison tile [`E-024`]
- `2026-12-15T13:20:00Z` change — config cfg-1215 on composer.orders_cdc_load: orders_cdc_load: batch_size 5000 -> 10000 [`E-012`]
- `2026-12-16T10:30:00Z` change (SUSPECT) — commit 3fa91bd on dbt.fct_revenue: Add promo campaign attribution to fct_revenue (campaign_id), simplify promos CTE [`E-011`]
- `2026-12-16T17:45:00Z` change — dependency 9a4be77 on dbt.fct_revenue: Bump dbt-bigquery 1.8.1 -> 1.8.2 [`E-013`]
- `2026-12-17T03:40:00Z` alert — alert worker_cpu_high on composer.orders_cdc_load [`E-003`]
- `2026-12-17T04:08:00Z` alert — alert row_count_anomaly on bq.analytics.fct_revenue [`E-003`]
- `2026-12-17T04:30:00Z` metric_anomaly — bq.analytics.daily_revenue/daily_revenue anomalous (z=14.96, 97.6% vs baseline) [`E-006`]
- `2026-12-17T04:30:00Z` metric_anomaly — bq.analytics.fct_revenue/rows_out anomalous (z=38.98, 97.8% vs baseline) [`E-006`]
- `2026-12-17T04:30:00Z` metric_anomaly — bq.analytics.fct_revenue/rows_per_order_line anomalous (z=18.96, 94.8% vs baseline) [`E-006`]
- `2026-12-17T04:30:00Z` metric_anomaly — dbt.fct_revenue/bytes_processed_gib anomalous (z=51.6, 81.8% vs baseline) [`E-006`]
- `2026-12-17T04:30:00Z` metric_anomaly — dbt.fct_revenue/run_duration_seconds anomalous (z=9.08, 71.3% vs baseline) [`E-006`]
- `2026-12-17T05:10:00Z` first_error — first error on bq.analytics.daily_revenue: Metric anomaly: daily_revenue(2026-12-16)=806420.0 outside band [373700, 449000] [`E-004`]
- `2026-12-17T05:10:00Z` signal — SIGNAL metric_anomaly on bq.analytics.daily_revenue: daily_revenue for 2026-12-16 is 806,420 USD, +96% vs 7-day baseline 411,300 (upper band 449,000) [`E-001`]
- `2026-12-17T05:20:00Z` alert — alert tile_value_anomaly on dash.exec_revenue [`E-003`]
- `2026-12-17T05:40:00Z` ticket — ticket T-3240 from finance-analyst (Deepak) [`E-008`]

## Guardrails

- Read-only: gateway exposes only read verbs; bundle opened read-only; no write code path; write attempts blocked: 0
- Redactions: {"email": 54}
- Prompt-injection flags: 0
- Evidence grounding: 7/7 claims verified; unsupported: 0

## Usage

- Tool calls: 28 · LLM calls: 0 · tokens in/out: 0/0 · wall clock: 0.55s
- Compute: CPU 0.53 s · process peak memory 29.4 MB · 12 CPUs · Python 3.12.10 on win32
- Agent: sentinel 1.0.0 mode=offline model=None

## Evidence index

- `E-001` **cited** get_signal — Triggering signal AL-91027: metric_anomaly (sha256 75b59e37727a)
- `E-002` **cited** get_lineage — lineage of bq.analytics.daily_revenue (both, depth 8) (sha256 e17c03f662c5)
- `E-003` **cited** list_alerts — 3 alert(s) in window (sha256 5e0ad913e252)
- `E-004` **cited** search_logs — 5 matching log line(s) (ERROR=1, WARNING=4) (sha256 c9591b768836)
- `E-005` list_runs — 21 run(s): success=21 (sha256 31d362c020ef)
- `E-006` **cited** get_metrics — 7 metric series, 5 anomalous (sha256 6ab915b06853)
- `E-007` **cited** list_changes — 6 change(s) between 2026-12-10T05:10:00Z and 2026-12-17T11:10:00Z (sha256 d3e3f86a4c6a)
- `E-008` **cited** list_tickets — 1 ticket(s) (sha256 c1c8b8efe7a0)
- `E-009` **cited** get_table_metadata — metadata for 2 table(s) (sha256 6af559ea2051)
- `E-010` profile_source_data — profile of source_data/promotions.csv: 0 deviation(s) (sha256 e58191cd0b52)
- `E-011` **cited** get_change — change 3fa91bd: Add promo campaign attribution to fct_revenue (campaign_id), simplify promos CTE (sha256 f79f66f997d2)
- `E-012` **cited** get_change — change cfg-1215: orders_cdc_load: batch_size 5000 -> 10000 (sha256 f53718b5eca6)
- `E-013` **cited** get_change — change 9a4be77: Bump dbt-bigquery 1.8.1 -> 1.8.2 (sha256 9581a350f7f2)
- `E-014` search_past_incidents — 2 similar past incident(s) (sha256 4b8fb2ebab4f)
- `E-015` list_changes — 4 change(s) between 2026-12-10T05:10:00Z and 2026-12-17T11:10:00Z (sha256 f5e25bb91669)
- `E-016` search_logs — 0 matching log line(s) () (sha256 84ac63a80572)
- `E-017` search_logs — 0 matching log line(s) () (sha256 84ac63a80572)
- `E-018` search_logs — 0 matching log line(s) () (sha256 84ac63a80572)
- `E-019` search_logs — 0 matching log line(s) () (sha256 84ac63a80572)
- `E-020` list_changes — 6 change(s) between 2026-12-03T05:10:00Z and 2026-12-17T11:10:00Z (sha256 d3e3f86a4c6a)
- `E-021` **cited** search_logs — 11 matching log line(s) (ERROR=1, WARNING=10) (sha256 7c4a9a19e035)
- `E-022` get_lineage — lineage of composer.orders_cdc_load (up, depth 8) (sha256 bca54219ed58)
- `E-023` **cited** get_change — change e90a3c4: Docs: clarify net_revenue definition in daily_revenue (sha256 ef86af2f8cd4)
- `E-024` **cited** get_change — change lk-7731: Exec Revenue: add YoY comparison tile (sha256 cd981301fab9)
- `E-025` list_changes — 1 change(s) between 2026-12-10T05:10:00Z and 2026-12-17T11:10:00Z (sha256 f872c816fb5b)
- `E-026` search_logs — 0 matching log line(s) () (sha256 84ac63a80572)
- `E-027` search_logs — 0 matching log line(s) () (sha256 84ac63a80572)
- `E-028` list_changes — 5 change(s) between 2026-12-10T05:10:00Z and 2026-12-17T11:10:00Z (sha256 221aeddc7c76)

---
Decide with: `python -m sentinel decide INC-2003 approve|reject|more --by <name> --note "..."`
