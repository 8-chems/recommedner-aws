"""Idempotent steps called by Airflow (and usable without it). Return small JSON-able dicts."""
import json
import shutil
from pathlib import Path

from . import config
from .analytics.build import build_tables, load_events, run_sql
from .data.ingest import ingest
from .evaluation.champion import reevaluate
from .experiments.report import analyse
from .features.build import build
from .monitoring.drift import concentration, monitor
from .registry.local import Registry
from .streaming.local import consume
from .streaming.store import SQLiteStore


def _reports(ds: str) -> Path:
    path = config.artifacts() / "reports" / f"ds={ds}"  # overwritten on re-run / backfill
    path.mkdir(parents=True, exist_ok=True)
    return path


def detect_data() -> dict:
    cfg = config.load()
    source = cfg["data"]["source"]
    if source == "movielens" and not (config.lake(cfg) / "external" / "ml-latest-small").exists():
        raise FileNotFoundError("MovieLens not downloaded")
    return {"source": source}


def consume_events() -> dict:
    return consume(config.artifacts() / "queue" / "events.jsonl",
                   SQLiteStore(config.artifacts() / "features.db"), config.lake())


def ingest_batch(ds: str) -> dict:
    """Ingestion validates schema, quality and duplicates; it raises on failure."""
    report = ingest(config.lake(), config.load())
    (_reports(ds) / "ingestion.json").write_text(json.dumps(report, indent=2))
    return report


def build_features() -> dict:
    return build(config.lake(), config.load())


def upload_features(ds: str) -> dict:
    """Copy gold features to s3://$LAKE_BUCKET/features/ds=.../ when a bucket is configured."""
    import os
    bucket = os.getenv("LAKE_BUCKET")
    if not bucket:
        return {"uploaded": 0, "reason": "LAKE_BUCKET not set; local run"}
    import boto3
    s3 = boto3.client("s3")
    files = sorted((config.lake() / "gold").glob("*features.parquet"))
    for f in files:
        s3.upload_file(str(f), bucket, f"features/ds={ds}/{f.name}")
    return {"uploaded": len(files)}


def train(models=("popularity", "item_item", "mf", "two_tower")) -> dict:
    from .training.pipeline import run
    report = run(models=tuple(models))
    return {"run_id": report["run_id"], "bundle": report["bundle"]}


def validate_dataset() -> dict:
    report = json.loads((config.lake() / "silver" / "quality_report.json").read_text())
    if not report["passed"]:
        raise ValueError("data quality failed")
    return {"dataset_version": report["dataset_version"]}


def evaluate_and_register(env="dev") -> dict:
    """Gates decide VALIDATED/REJECTED. Promotion stays a manual, approved action."""
    latest = Path(json.loads((config.artifacts() / "latest.json").read_text())["run"])
    record = register_bundle(latest / "bundle", env)
    return {"version": record["model_version"], "stage": record["stage"],
            "failed_gates": record["failed_gates"]}


def register_bundle(bundle: Path, env="dev") -> dict:
    cfg = config.load()

    def again(champion):
        metrics = reevaluate(champion["artifact"], config.lake(cfg), cfg["serving"], cfg["eval"]["k"])
        return metrics, validate_dataset()["dataset_version"]

    return Registry(config.artifacts() / "registry.json", env).evaluate_and_register(
        bundle, config.load("promotion"), reevaluate=again)


def analytics(ds: str) -> dict:
    counts = build_tables(config.lake())
    out = _reports(ds)
    for sql in sorted((config.ROOT / "analytics" / "sql").glob("*.sql")):
        run_sql(config.lake(), sql).to_csv(out / f"{sql.stem}.csv", index=False)
    events = load_events(config.lake())
    experiment = config.load("experiment")
    if (events.experiment_id == experiment["id"]).any():
        try:
            (out / "experiment.json").write_text(json.dumps(
                analyse(events, experiment), indent=2, default=float))
        except ValueError as err:
            (out / "experiment.json").write_text(json.dumps({"not_analysable": str(err)}))
    quicksight = out / "quicksight"
    shutil.rmtree(quicksight, ignore_errors=True)
    shutil.copytree(config.lake() / "analytics", quicksight)
    return counts


def monitoring(ds: str) -> dict:
    report = monitor(config.lake())
    events = load_events(config.lake())
    shown = events[events.event_type == "impression"].item_id
    if len(shown):
        report["popularity_concentration"] = concentration(shown)
    (_reports(ds) / "monitoring.json").write_text(json.dumps(report, indent=2))
    return report
