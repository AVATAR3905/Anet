resource "google_bigquery_table" "ledger_entries" {
  project    = var.project
  dataset_id = "raw"
  table_id   = "ledger_entries"
  description = "Raw ledger entries replicated by Datastream (ledger-core)"
  labels = {
    domain      = "finance"
    owner       = "data-platform"
    cost_center = "cc-4410"
    pii         = "none"
  }
  time_partitioning {
    type          = "DAY"
    field         = "posted_at"
    expiration_ms = local.default_raw_partition_expiration_ms # 30d
  }
  deletion_protection = true
}
