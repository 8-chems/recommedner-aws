"""Train baselines and neural models, evaluate, track in MLflow, save the serving bundle."""
import csv
import importlib
import json
import os
import platform
import time
import uuid
from typing import Any

import pandas as pd
import torch

from .. import config
from ..evaluation.offline import evaluate
from ..models.baselines import ItemItem, Popularity
from ..models.dataset import make_dataset
from ..serving.bundle import Recommender, save_bundle
from .trainers import train_mf, train_two_tower


def load_gold(root):
    frames = {n: pd.read_parquet(root / "gold" / f"{n}.parquet") for n in ("train", "val", "test")}
    products = pd.read_parquet(root / "silver" / "products.parquet")
    quality = json.loads((root / "silver" / "quality_report.json").read_text())
    return frames, products, quality


def latency_p95(rec: Recommender, users, k=10) -> float:
    times = []
    for u in users:
        t = time.perf_counter()
        rec.recommend(int(u), k)
        times.append((time.perf_counter() - t) * 1000)
    return float(pd.Series(times).quantile(0.95))


def run(cfg=None, models=("popularity", "item_item", "mf", "two_tower"), track=True) -> dict:
    cfg = cfg or config.load()
    frames, products, quality = load_gold(config.lake(cfg))
    train, val, test = frames["train"], frames["val"], frames["test"]
    data = make_dataset(train, products)
    k = cfg["eval"]["k"]
    run_id = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
    out = config.artifacts() / "runs" / run_id
    out.mkdir(parents=True)
    mlflow: Any = None
    if track:
        mlflow = importlib.import_module("mlflow")
        mlflow.set_tracking_uri(os.getenv("MLFLOW_TRACKING_URI",
                                          f"sqlite:///{config.artifacts() / 'mlflow.db'}"))
        if mlflow.get_experiment_by_name("recsys") is None:
            mlflow.create_experiment("recsys", artifact_location=os.getenv(
                "MLFLOW_ARTIFACT_ROOT", (config.artifacts() / "mlartifacts").as_uri()))
        mlflow.set_experiment("recsys")

    results: dict[str, Any] = {}
    bundle_meta: dict[str, Any] | None = None
    for name in models:
        start, history = time.time(), []
        params: dict[str, Any] = {}
        scorer: Any
        if name == "popularity":
            scorer = Popularity(data)
        elif name == "item_item":
            scorer = ItemItem(data)
        else:
            params = cfg[name]
            trainer = train_mf if name == "mf" else train_two_tower
            scorer, history = trainer(data, val, train, params, k, cfg["seed"], out / f"{name}.ckpt")
        duration = time.time() - start
        res: dict[str, Any] = {"val": evaluate(scorer, data, val, [train], k),
               "test": evaluate(scorer, data, test, [train, val], k),
               "train_seconds": round(duration, 2), "history": history}
        results[name] = res
        mlflow_id = None
        if mlflow:
            with mlflow.start_run(run_name=f"{name}-{run_id}") as active:
                mlflow_id = active.info.run_id
                mlflow.log_params({"architecture": name, "dataset_version": quality["dataset_version"],
                                   "data_source": quality["source"], "seed": cfg["seed"], **params})
                mlflow.set_tags({"git_commit": config.git_commit(), "pipeline_run": run_id,
                                 "python": platform.python_version(), "torch": torch.__version__})
                for split in ("val", "test"):
                    mlflow.log_metrics({f"{split}_{m}": v for m, v in res[split].items()})
                for h in history:
                    mlflow.log_metrics({"loss": h["loss"], "epoch_val_ndcg": h["val_ndcg"]}, h["epoch"])
                mlflow.log_metric("train_seconds", duration)
                if name == "two_tower":
                    mlflow.log_artifact(str(out / "two_tower.ckpt"))
        if name == "two_tower":
            bundle_meta = {"model_name": "two_tower", "model_version": run_id, "params": params,
                           "dataset_version": quality["dataset_version"],
                           "data_source": quality["source"], "git_commit": config.git_commit(),
                           "mlflow_run_id": mlflow_id, "metrics": res["val"],
                           "test_metrics": res["test"], "created_at": time.time(),
                           "data_quality_passed": quality["passed"]}
            save_bundle(out / "bundle", scorer, data, bundle_meta)
            rec = Recommender(out / "bundle", cfg["serving"])
            bundle_meta["p95_latency_ms"] = latency_p95(rec, data.user_ids[:200], k)
            meta = {**rec.meta, "p95_latency_ms": bundle_meta["p95_latency_ms"]}
            (out / "bundle" / "meta.json").write_text(json.dumps(meta, indent=2))
            if mlflow and mlflow_id:
                with mlflow.start_run(run_id=mlflow_id):
                    mlflow.log_artifacts(str(out / "bundle"), "bundle")

    report = {"run_id": run_id, "dataset": quality, "k": k, "models": results,
              "bundle": str(out / "bundle") if bundle_meta else None}
    (out / "report.json").write_text(json.dumps(report, indent=2))
    write_comparison(out, results)
    (config.artifacts() / "latest.json").write_text(json.dumps({"run": str(out)}))
    return report


def write_comparison(out, results):
    names = list(results)
    cols = list(results[names[0]]["test"])
    with open(out / "comparison.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["model", "split", *cols])
        for n in names:
            for split in ("val", "test"):
                w.writerow([n, split, *[results[n][split][c] for c in cols]])
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        return
    keys = [c for c in cols if c.startswith(("recall", "ndcg", "map"))]
    fig, axes = plt.subplots(1, len(keys), figsize=(4 * len(keys), 3.2))
    for ax, key in zip(axes, keys):
        ax.bar(names, [results[n]["test"][key] for n in names])
        ax.set_title(f"test {key}")
        ax.tick_params(axis="x", rotation=30)
    fig.tight_layout()
    fig.savefig(out / "comparison.png", dpi=120)
    plt.close(fig)
