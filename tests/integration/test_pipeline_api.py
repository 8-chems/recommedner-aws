import logging
from pathlib import Path

from fastapi.testclient import TestClient

from recsys import config, pipelines
from recsys.serving.app import create_app
from recsys.serving.bundle import Recommender
from recsys.streaming.schema import new_event


def load(workspace):
    return Recommender(Path(workspace["report"]["bundle"]), workspace["cfg"]["serving"])


def test_training_outputs_and_mlflow(workspace):
    import mlflow
    assert set(workspace["report"]["models"]) == {"popularity", "item_item", "mf", "two_tower"}
    mlflow.set_tracking_uri(f"sqlite:///{config.artifacts() / 'mlflow.db'}")
    runs = mlflow.search_runs(experiment_names=["recsys"])
    assert len(runs) == 4 and "params.dataset_version" in runs


def test_bundle_reload_filters_history(workspace):
    rec = load(workspace)
    uid = next(iter(rec.u_map))
    out = rec.recommend(uid, 10)
    ids = [i["item_id"] for i in out["items"]]
    seen = {int(rec.item_ids[i - 1]) for i in rec.histories[rec.u_map[uid]]}
    assert len(ids) == len(set(ids)) == 10 and not set(ids) & seen
    assert rec.recommend(uid, 10) == out
    assert rec.recommend(10**9, 5)["strategy"] == "popularity_fallback"
    assert ids[0] not in [i["item_id"] for i in rec.recommend(uid, 10, unavailable=[ids[0]])["items"]]


def test_api_and_realtime_features(workspace, caplog, monkeypatch):
    rec = load(workspace)
    app = create_app(champion=rec, experiment={**config.load("experiment"), "enabled": False})
    client = TestClient(app)
    assert client.get("/health").status_code == 200
    first = client.get("/recommendations/999999").json()
    assert first["strategy"] == "popularity_fallback"
    item = first["items"][0]["item_id"]
    assert client.post("/events", json=new_event("click", 999999, item)).status_code == 202
    assert client.post("/events", json={"bad": 1}).status_code == 422
    assert pipelines.consume_events()["processed"] == 1
    after = client.get("/recommendations/999999").json()
    assert after["strategy"] == "two_tower" and item not in [i["item_id"] for i in after["items"]]
    assert client.post("/recommendations", json={"user_id": 1, "k": 0}).status_code == 422
    assert client.get("/models/current").json()["model_version"] == rec.version
    assert client.get("/experiments/exp-001").status_code == 200
    assert client.get("/experiments/zzz").status_code == 404
    monkeypatch.setenv("API_KEY", "secret")
    locked = TestClient(create_app(champion=rec))
    assert locked.get("/models/current").status_code == 401
    assert locked.get("/models/current", headers={"x-api-key": "secret"}).status_code == 200


def test_api_without_model_and_log_redaction():
    client = TestClient(create_app(champion=None, experiment={"enabled": False, "id": "e"}))
    from recsys.monitoring.logs import JsonFormatter
    record = logging.makeLogRecord({"msg": "m", "fields": {"user_id": 5}})
    assert '"[redacted]"' in JsonFormatter().format(record)
    if client.get("/health").status_code == 503:
        assert client.get("/recommendations/1").status_code == 503


def test_analytics_sql_and_monitoring(workspace):
    from recsys.streaming.local import publish
    events = [new_event("impression", 1, 1), new_event("impression", 2, 1), new_event("click", 1, 1),
              new_event("purchase", 1, 1, value=20.0)]
    publish(config.artifacts() / "queue" / "events.jsonl", events)
    pipelines.consume_events()
    pipelines.analytics("2026-01-01")
    import pandas as pd
    kpi = pd.read_csv(config.artifacts() / "reports" / "ds=2026-01-01" / "business_kpis.csv")
    assert kpi.revenue.sum() >= 20 and kpi.impressions.sum() >= 2
    assert "retrain_recommended" in pipelines.monitoring("2026-01-01")
    assert pipelines.upload_features("2026-01-01")["uploaded"] == 0
    assert pipelines.evaluate_and_register()["stage"] in {"VALIDATED", "REJECTED"}


def test_champion_is_rescored_on_new_data(workspace):
    from recsys.evaluation.champion import reevaluate
    cfg = workspace["cfg"]
    bundle = Path(workspace["report"]["bundle"])
    again = reevaluate(bundle, config.lake(cfg), cfg["serving"], 10)
    original = workspace["report"]["models"]["two_tower"]["val"]
    assert abs(again["recall_at_10"] - original["recall_at_10"]) < 1e-6
