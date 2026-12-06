"""Build Parquet analytical tables (Gold) and run the KPI SQL locally with DuckDB."""
import json
from pathlib import Path

import duckdb
import pandas as pd

from .. import config
from ..monitoring.logs import pseudonym
from ..registry.local import Registry

EVENT_COLUMNS = ["event_id", "event_type", "user_pseudonym", "item_id", "timestamp", "value",
                 "experiment_id", "group", "model_version", "dt"]


def load_events(root: Path) -> pd.DataFrame:
    rows = []
    for f in sorted((root / "bronze" / "events").glob("dt=*/event_type=*/*.jsonl")):
        rows += [json.loads(line) for line in f.read_text().splitlines() if line]
    if not rows:
        return pd.DataFrame(columns=EVENT_COLUMNS)
    df = pd.DataFrame(rows).drop_duplicates("event_id")
    df["user_pseudonym"] = df.user_id.map(pseudonym)
    df["dt"] = pd.to_datetime(df.timestamp, unit="s", utc=True).dt.strftime("%Y-%m-%d")
    return df.reindex(columns=EVENT_COLUMNS)


def build_tables(root: Path, env="dev") -> dict:
    out = root / "analytics"
    out.mkdir(parents=True, exist_ok=True)
    events = load_events(root)
    interactions = pd.read_parquet(root / "silver" / "interactions.parquet")
    interactions["user_pseudonym"] = interactions.user_id.map(pseudonym)
    state = Registry(config.artifacts() / "registry.json", env).state()
    versions = [{"model_version": v, "stage": r["stage"], "dataset_version": r["dataset_version"],
                 "created_at": r["created_at"]} for v, r in state["versions"].items()]
    metrics = [{"model_version": v, "metric": m, "value": float(x)}
               for v, r in state["versions"].items() for m, x in r["metrics"].items()]
    tables = {
        "recommendation_events": events,
        "user_interactions": interactions.drop(columns="user_id"),
        "products": pd.read_parquet(root / "silver" / "products.parquet"),
        "users": interactions.groupby("user_pseudonym").size().rename("n_interactions").reset_index(),
        "model_versions": pd.DataFrame(versions, columns=["model_version", "stage",
                                                          "dataset_version", "created_at"]),
        "model_metrics": pd.DataFrame(metrics, columns=["model_version", "metric", "value"]),
        "experiments": pd.DataFrame([{k: str(v) for k, v in config.load("experiment").items()}]),
        "experiment_results": events.dropna(subset=["experiment_id"]).groupby(
            ["experiment_id", "group", "event_type"]).size().rename("events").reset_index(),
        "infrastructure_metrics": pd.DataFrame(columns=["timestamp", "metric", "value"]),
    }
    for name, frame in tables.items():
        (out / name).mkdir(exist_ok=True)
        frame.to_parquet(out / name / "data.parquet", index=False)
    return {name: len(frame) for name, frame in tables.items()}


def run_sql(root: Path, sql_file: Path) -> pd.DataFrame:
    db = duckdb.connect()
    for folder in (root / "analytics").iterdir():
        if folder.is_dir():
            path = str(folder / "data.parquet").replace("'", "''")
            db.execute(f"CREATE VIEW {folder.name} AS SELECT * FROM read_parquet('{path}')")
    return db.execute(sql_file.read_text()).df()
