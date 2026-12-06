"""The six platform DAGs. Schedules are Airflow Variables named schedule_<dag_id>."""
from datetime import datetime, timedelta

from airflow.models import Variable
from airflow.operators.python import PythonOperator, ShortCircuitOperator

from airflow import DAG

DEFAULTS = {"owner": "ml-platform", "retries": 2, "retry_delay": timedelta(minutes=2),
            "execution_timeout": timedelta(minutes=45)}


def _call(fn, fn_args=None):
    # No **kwargs here: Airflow would pour its whole task context into it and on into the pipeline.
    import logging

    from recsys import pipelines  # imported at run time to keep DAG parsing fast
    result = getattr(pipelines, fn)(**(fn_args or {}))
    logging.getLogger("airflow.task").info("%s -> %s", fn, result)
    return result


def _failed(context):
    import logging
    ti = context["task_instance"]
    logging.getLogger("airflow.task").error("task failed: %s.%s run=%s",
                                            ti.dag_id, ti.task_id, context["run_id"])


def make_dag(dag_id, schedule):
    return DAG(dag_id, default_args={**DEFAULTS, "on_failure_callback": _failed},
               start_date=datetime(2026, 1, 1), catchup=False, max_active_runs=1,
               schedule=Variable.get(f"schedule_{dag_id}", default_var=schedule) or None,
               tags=["recsys"])


def task(dag, task_id, fn, **kwargs):
    return PythonOperator(dag=dag, task_id=task_id, python_callable=_call,
                          op_kwargs={"fn": fn, "fn_args": kwargs})


data_ingestion_dag = make_dag("data_ingestion_dag", "@daily")
(task(data_ingestion_dag, "detect_data", "detect_data")
 >> task(data_ingestion_dag, "ingest_events", "consume_events")
 >> task(data_ingestion_dag, "validate_dedupe_save_report", "ingest_batch", ds="{{ ds }}"))

feature_engineering_dag = make_dag("feature_engineering_dag", "30 1 * * *")
(task(feature_engineering_dag, "validate_input", "validate_dataset")
 >> task(feature_engineering_dag, "build_features", "build_features")
 >> task(feature_engineering_dag, "upload_to_s3", "upload_features", ds="{{ ds }}"))

model_training_dag = make_dag("model_training_dag", "@weekly")
(task(model_training_dag, "validate_dataset_version", "validate_dataset")
 >> task(model_training_dag, "train_and_track", "train"))

model_evaluation_dag = make_dag("model_evaluation_dag", "")  # triggered after training
task(model_evaluation_dag, "evaluate_gate_register", "evaluate_and_register")

analytics_dag = make_dag("analytics_dag", "@daily")
(task(analytics_dag, "consume_events", "consume_events")
 >> task(analytics_dag, "aggregate_kpis_reports", "analytics", ds="{{ ds }}"))


def _needs_retraining(ds):
    return _call("monitoring", {"ds": ds})["retrain_recommended"]


model_monitoring_dag = make_dag("model_monitoring_dag", "@daily")
gate = ShortCircuitOperator(dag=model_monitoring_dag, task_id="detect_drift",
                            python_callable=_needs_retraining, op_kwargs={"ds": "{{ ds }}"})
from airflow.operators.trigger_dagrun import TriggerDagRunOperator  # noqa: E402

gate >> TriggerDagRunOperator(dag=model_monitoring_dag, task_id="trigger_retraining",
                              trigger_dag_id="model_training_dag")
# Training chains into evaluation.
model_training_dag.get_task("train_and_track") >> TriggerDagRunOperator(
    dag=model_training_dag, task_id="trigger_evaluation", trigger_dag_id="model_evaluation_dag")