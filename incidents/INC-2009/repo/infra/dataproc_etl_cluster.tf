resource "google_dataproc_cluster" "etl" {
  name   = "etl-batch-prod"
  region = "us-central1"

  cluster_config {
    master_config {
      num_instances = 1
      machine_type  = "n2-standard-4"
    }
    worker_config {
      num_instances = 8
      machine_type  = "n2-standard-4"
    }
    software_config {
      image_version = "2.2-debian12"
      override_properties = {
        "spark:spark.executor.memory"         = "8g"
        "spark:spark.executor.memoryOverhead" = "1g"
        "spark:spark.executor.cores"          = "4"
        "spark:spark.sql.shuffle.partitions"  = "400"
      }
    }
  }
}
