import yaml, pendulum
from airflow import DAG
from airflow.operators.python import ShortCircuitOperator, PythonOperator

CAL = yaml.safe_load(open("config/delivery_calendar.yaml"))
DAYS = {"MON": 0, "TUE": 1, "WED": 2, "THU": 3, "FRI": 4, "SAT": 5, "SUN": 6}


def is_delivery_day(logical_date, **_):
    d = pendulum.instance(logical_date)
    ok = d.weekday() in {DAYS[x] for x in CAL["delivery_days"]} and d.to_date_string() not in {str(h) for h in CAL["holidays"]}
    if not ok:
        print(f"No delivery expected for {d.to_date_string()} (calendar); skipping downstream")
    return ok


with DAG("carrier_manifest_daily", schedule="0 2 * * *", start_date=pendulum.datetime(2026, 1, 1), catchup=False) as dag:
    gate = ShortCircuitOperator(task_id="calendar_gate", python_callable=is_delivery_day)
    load = PythonOperator(task_id="load_manifest", python_callable=lambda: None)
    dbt = PythonOperator(task_id="dbt_run", python_callable=lambda: None)
    gate >> load >> dbt
