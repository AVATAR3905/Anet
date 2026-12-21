from airflow import DAG
from airflow.providers.google.cloud.operators.dataflow import DataflowStartFlexTemplateOperator
from airflow.operators.bash import BashOperator
import pendulum

with DAG("partner_txn_daily", schedule="0 1 * * *", start_date=pendulum.datetime(2026, 1, 1), catchup=False) as dag:
    ingest = DataflowStartFlexTemplateOperator(task_id="ingest", body={"launchParameter": {"jobName": "partner-txn-ingest"}}, location="us-central1")
    dq = BashOperator(task_id="dq_checks", bash_command="dq-runner run --suite partner_txn --severity-default warn")
    dbt = BashOperator(task_id="dbt_run", bash_command="dbt run --select stg_partner_txn+ ")
    ingest >> dq >> dbt
