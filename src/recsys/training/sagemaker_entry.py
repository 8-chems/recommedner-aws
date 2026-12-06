"""SageMaker Training container entrypoint: trains locally or from S3 input channel.

Reads gold/silver data from SM_CHANNEL_TRAINING when present (otherwise runs ingest + features),
writes the serving bundle into SM_MODEL_DIR (for model.tar.gz), and saves reports to SM_OUTPUT_DATA_DIR.
"""
import argparse
import os
import shutil
from pathlib import Path


def run_job(data_dir: Path, model_dir: Path, output_dir: Path, epochs: int | None = None) -> dict:
    """Execute training in a SageMaker-compatible directory layout."""
    os.environ["RECSYS_DATA_ROOT"] = str(data_dir)
    artifacts_dir = output_dir / "artifacts"
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    os.environ["RECSYS_ARTIFACTS"] = str(artifacts_dir)

    from .. import config
    from ..data.ingest import ingest
    from ..features.build import build
    from .pipeline import run

    cfg = config.load()
    if epochs is not None:
        cfg["two_tower"]["epochs"] = epochs
        cfg["mf"]["epochs"] = epochs
    lake = config.lake(cfg)
    if not (lake / "gold" / "train.parquet").exists():
        ingest(lake, cfg)
        build(lake, cfg)

    report = run(cfg, track=bool(os.getenv("MLFLOW_TRACKING_URI")))
    if report["bundle"]:
        model_dir.mkdir(parents=True, exist_ok=True)
        shutil.copytree(report["bundle"], model_dir, dirs_exist_ok=True)
    run_dir = Path(report["bundle"]).parent if report["bundle"] else artifacts_dir
    for name in ("report.json", "comparison.csv", "comparison.png"):
        src = run_dir / name
        if src.exists():
            output_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, output_dir / name)
    return report


def main(argv=None):
    p = argparse.ArgumentParser(description="SageMaker training entrypoint")
    p.add_argument("--epochs", type=int, default=None)
    args, _ = p.parse_known_args(argv)
    data_dir = Path(os.getenv("SM_CHANNEL_TRAINING", "/opt/ml/input/data/training"))
    model_dir = Path(os.getenv("SM_MODEL_DIR", "/opt/ml/model"))
    output_dir = Path(os.getenv("SM_OUTPUT_DATA_DIR", "/opt/ml/output/data"))
    run_job(data_dir, model_dir, output_dir, epochs=args.epochs)


if __name__ == "__main__":
    main()
