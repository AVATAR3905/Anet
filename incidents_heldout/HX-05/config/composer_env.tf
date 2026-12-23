resource "google_composer_environment" "dataplat_prod" {
  name   = "dataplat-prod"
  region = "us-central1"
  config {
    workloads_config {
      scheduler { cpu = 2  memory_gb = 7.5  count = 2 }
      worker {
        cpu       = 2
        memory_gb = 7.5
        min_count = 1
        max_count = 3
      }
    }
    software_config {
      airflow_config_overrides = {
        "celery-worker_concurrency"    = "12"
        "scheduler-task_queued_timeout" = "1800"
      }
    }
  }
}
