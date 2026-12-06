"""Needs Airflow (requirements-airflow in its own environment); skipped otherwise."""
from pathlib import Path

import pytest

pytest.importorskip("airflow.models")


def test_dags_import():
    from airflow.models import DagBag
    bag = DagBag(str(Path(__file__).resolve().parents[2] / "airflow" / "dags"), include_examples=False)
    assert not bag.import_errors
    assert set(bag.dags) == {"data_ingestion_dag", "feature_engineering_dag", "model_training_dag",
                             "model_evaluation_dag", "analytics_dag", "model_monitoring_dag"}
    for dag in bag.dags.values():
        assert all(t.retries == 2 and t.execution_timeout for t in dag.tasks)
