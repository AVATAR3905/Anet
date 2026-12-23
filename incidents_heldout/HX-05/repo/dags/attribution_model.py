from airflow import DAG
from airflow.sensors.external_task import ExternalTaskSensor

LOOKBACK_DAYS = 30

with DAG('attribution_model', schedule='0 3 * * *', catchup=False) as dag:
    wait = ExternalTaskSensor(task_id='wait_ad_spend', external_dag_id='ad_spend_ingest')
