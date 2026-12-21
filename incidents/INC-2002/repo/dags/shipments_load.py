from datetime import datetime, timedelta

from airflow import DAG
from airflow.providers.google.cloud.transfers.gcs_to_bigquery import GCSToBigQueryOperator

default_args = {
    "owner": "data-engineering",
    "retries": 2,
    "retry_delay": timedelta(minutes=15),
}

with DAG("shipments_load", start_date=datetime(2026, 1, 1), schedule="0 1 * * *", default_args=default_args, catchup=False) as dag:
    load_shipments = GCSToBigQueryOperator(
        task_id="load_shipments",
        bucket="acme-carrier-manifests",
        source_objects=["inbound/{{ ds }}/*.csv"],
        destination_project_dataset_table="acme-data-prod.raw.shipments",
        write_disposition="WRITE_APPEND",
        source_format="CSV",
        skip_leading_rows=1,
        impersonation_chain="sa-bq-loader@acme-data-prod.iam.gserviceaccount.com",
    )
