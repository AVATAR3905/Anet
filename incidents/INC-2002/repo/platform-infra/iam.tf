resource "google_service_account" "bq_loader" {
  account_id   = "sa-bq-loader"
  display_name = "BigQuery loader (Composer)"
}

resource "google_project_iam_member" "bq_loader_job_user" {
  project = var.project_id
  role    = "roles/bigquery.jobUser"
  member  = "serviceAccount:${google_service_account.bq_loader.email}"
}

# Least-privilege cleanup: project-wide dataEditor removed.
# TODO(sec): add dataset-scoped dataEditor grants once the dataset IAM module lands.

resource "google_project_iam_member" "bq_loader_gcs_reader" {
  project = var.project_id
  role    = "roles/storage.objectViewer"
  member  = "serviceAccount:${google_service_account.bq_loader.email}"
}

resource "google_project_iam_member" "dbt_runner_data_editor" {
  project = var.project_id
  role    = "roles/bigquery.dataEditor"
  member  = "serviceAccount:sa-dbt-runner@acme-data-prod.iam.gserviceaccount.com"
}
