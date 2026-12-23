from airflow import DAG
from airflow.operators.python import PythonOperator

API_VERSION = "v13"

with DAG("marketing_spend_daily", schedule="0 5 * * *", catchup=False) as dag:
    exb = PythonOperator(task_id="extract_brightads", python_callable=pull_brightads, retries=2,
                         op_kwargs={"version": API_VERSION, "fields": ["spend", "impressions", "clicks"]})
    exs = PythonOperator(task_id="extract_searchly", python_callable=pull_searchly)
    bld = PythonOperator(task_id="build_channel_spend", python_callable=build_channel_spend, trigger_rule="all_done")
    [exb, exs] >> bld
