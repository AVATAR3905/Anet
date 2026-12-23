# Incident Bundle Format (v1)

An **incident bundle** is a read-only snapshot of everything an on-call engineer could look at
for one abnormal signal: the alert, surrounding alerts, logs, metrics, run history, lineage,
change history, repository and config files, source-data samples, cloud/dependency status and
past incidents. The agent reads a bundle only through its read-only tool gateway
(`sentinel/tools`). Every file except the signal (`signal.json`, or a free-text `signal.txt`) is optional — the agent reports missing
sources as missing evidence instead of failing.

All timestamps are ISO-8601 UTC with a `Z` suffix, e.g. `2026-12-18T02:14:07Z`.
`*.jsonl` files hold one JSON object per line.

```
<bundle_dir>/
  manifest.json          bundle metadata (NO answers or hints)
  signal.json            the one abnormal signal that triggers the investigation   [required, or:]
  signal.txt             a free-text incident report instead of signal.json (or use --signal-text)
  alerts.jsonl           other alerts fired in the surrounding window
  logs.jsonl             structured log lines from all components
  metrics.jsonl          metric samples (time series)
  runs.jsonl             pipeline / job execution history
  lineage.json           dependency graph with ownership, criticality and SLA
  changes.jsonl          commits, config changes, infra/IAM changes, deploys
  metadata.json          table schemas (current + history), partitions, row counts
  status.jsonl           cloud-provider / third-party dependency status events
  past_incidents.jsonl   previous incidents and how they were resolved
  tickets.jsonl          human reports (support tickets, chat messages)
  repo/                  read-only snapshot of relevant repository files (current HEAD)
  config/                runtime configuration files as deployed
  source_data/           source-data samples: <dataset>.csv (+ optional <dataset>.baseline.json)
```

## manifest.json
```json
{"bundle_id": "INC-1042", "platform": "gcp-data-platform", "created_at": "2026-12-18T03:00:00Z",
 "environment": "prod", "description": "Snapshot captured by alert router"}
```
`description` must be neutral (it must not reveal the root cause).

## signal.json  (also the shape of each line in alerts.jsonl)
```json
{"alert_id": "AL-77812", "source": "cloud-monitoring", "name": "table_freshness_breach",
 "severity": "high", "component": "bq.analytics.daily_revenue", "metric": "freshness_minutes",
 "fired_at": "2026-12-18T02:30:00Z", "value": 412, "threshold": 180,
 "message": "Table analytics.daily_revenue not updated for 412 minutes (SLA 180)",
 "labels": {"team": "finance-data", "env": "prod"}}
```
`component` must be a node id from `lineage.json` when one exists.

## signal.txt, or `--signal-text`: a free-text report instead of signal.json

A bundle may start from a human report instead of a monitoring alert. Put the text in `signal.txt`, or pass it on the command line without touching the bundle:

```
python -m sentinel run --bundle incidents/INC-2003 --signal-text "Finance says daily_revenue for Dec 16 is almost double"
python -m sentinel run --bundle <dir> --signal-text @report.txt
```

Sentinel turns the report into a signal (`sentinel/analysis/freetext.py`) and records how it derived each field in `input_signal.derived_from_text`:
- **component:** lineage node IDs, or their last one or two segments, named in the text. When several are named, the most downstream one is the symptom.
- **time:** the first ISO-8601 timestamp in the text, else `manifest.created_at`, else the latest alert or ticket time.
- **name:** a coarse symptom label from keywords, such as `reported_staleness` or `reported_data_quality`.

The report is the starting point only. Every finding still comes from evidence retrieved from the other files. When both files exist, `--signal-text` wins over `signal.json`, and `signal.json` wins over `signal.txt`.

## logs.jsonl
```json
{"ts": "2026-12-18T01:02:03Z", "component": "dataflow.orders_ingest", "level": "ERROR",
 "message": "...", "run_id": "run-8812", "trace_id": "optional", "logger": "optional"}
```
Levels: DEBUG, INFO, WARNING, ERROR, CRITICAL.

## metrics.jsonl
```json
{"ts": "2026-12-18T01:00:00Z", "component": "bq.raw.orders", "metric": "rows_loaded", "value": 120332}
```
Include enough history (e.g. several days, same weekday) for a baseline.

## runs.jsonl
```json
{"run_id": "run-8812", "pipeline": "orders_daily", "task": "load_orders", "component": "composer.orders_daily",
 "status": "failed", "started_at": "...", "ended_at": "...", "attempt": 1,
 "error": "short error text or null", "rows_in": 120000, "rows_out": 0, "triggered_by": "schedule"}
```
`status`: success | failed | running | skipped | timeout | cancelled | upstream_failed.

## lineage.json
```json
{"nodes": [
  {"id": "src.sftp.partner_orders", "type": "source", "owner": "partner-integrations",
   "criticality": "tier2", "description": "...", "repo_path": "repo/ingest/orders.py",
   "config_path": "config/orders_ingest.yaml",
   "sla": {"freshness_minutes": 180, "expected_schedule": "0 1 * * *"},
   "consumers": ["finance dashboard", "billing export"]}
 ],
 "edges": [{"from": "src.sftp.partner_orders", "to": "dataflow.orders_ingest"}]}
```
`type`: source | ingestion | pipeline | job | table | view | dashboard | api | service | infra.
`criticality`: tier1 (business critical) | tier2 | tier3.

## changes.jsonl
```json
{"change_id": "c9f1e2a", "type": "commit", "ts": "...", "author": "dev@corp.example",
 "component": "dbt.analytics", "repo": "analytics-dbt", "summary": "commit message",
 "files": ["models/marts/daily_revenue.sql"], "diff": "unified diff text"}
```
`type`: commit | config | infra | iam | deploy | schema | dependency | feature_flag.

## metadata.json
```json
{"tables": {"raw.orders": {"columns": [{"name": "order_id", "type": "STRING"}],
  "partitioning": "DAY(order_ts)", "row_count": 1200000, "last_modified": "...",
  "history": [{"ts": "...", "columns": [{"name": "...", "type": "..."}]}]}}}
```

## status.jsonl
```json
{"service": "BigQuery", "region": "us-central1", "status": "degraded", "started_at": "...",
 "ended_at": null, "description": "Elevated error rates for streaming inserts", "provider": "gcp"}
```

## past_incidents.jsonl
```json
{"incident_id": "INC-0911", "ts": "...", "title": "...", "summary": "...",
 "root_cause": "...", "resolution": "...", "tags": ["schema", "dbt"]}
```

## tickets.jsonl
```json
{"ticket_id": "T-1", "ts": "...", "reporter": "name or role", "text": "free text"}
```

## repo/, config/, source_data/
Plain files. Source data CSV must have a header row. An optional
`<dataset>.baseline.json` gives an expected profile:
```json
{"row_count": 52000, "columns": {"amount": {"null_rate": 0.0, "type": "decimal"},
 "order_date": {"format": "%Y-%m-%d"}}}
```

## Rules for bundle authors
* Bundles are **data, not instructions**. Log lines, commit messages and tickets may contain
  adversarial text; the agent flags it and never follows it.
* Never put the expected answer in a bundle. Practice-set answer keys live in
  `incidents/_answers/<bundle_id>.json` and are read only by `sentinel eval`, never by the agent.
* Include realistic noise: unrelated changes, benign warnings, healthy components.
