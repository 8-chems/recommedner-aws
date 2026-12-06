"""Drift checks. PSI thresholds are common rules of thumb, not calibrated values."""
import json
from pathlib import Path

import numpy as np
import pandas as pd


def psi(reference, current, bins=10) -> float:
    ref, cur = np.asarray(reference, float), np.asarray(current, float)
    edges = np.unique(np.quantile(ref, np.linspace(0, 1, bins + 1)))
    if len(edges) < 3:
        edges = np.array([ref.min(), ref.min() + 0.5, ref.max() + 1])
    edges[0], edges[-1] = -np.inf, np.inf
    p = np.histogram(ref, edges)[0] / len(ref) + 1e-6
    q = np.histogram(cur, edges)[0] / len(cur) + 1e-6
    return float(np.sum((q - p) * np.log(q / p)))


def concentration(item_ids, top_fraction=0.1) -> float:
    """Share of recommendations taken by the most frequent items among those recommended."""
    counts = pd.Series(item_ids).value_counts()
    return float(counts.head(max(1, int(len(counts) * top_fraction))).sum() / counts.sum())


def monitor(root: Path, threshold=0.2) -> dict:
    """Compare the training period with the test period."""
    train = pd.read_parquet(root / "gold" / "train.parquet")
    recent = pd.read_parquet(root / "gold" / "test.parquet")
    pop = train.item_id.value_counts()
    values = {"psi_rating": psi(train.rating, recent.rating),
              "psi_item_popularity": psi(train.item_id.map(pop).fillna(0),
                                         recent.item_id.map(pop).fillna(0)),
              "unknown_user_rate": float((~recent.user_id.isin(train.user_id)).mean()),
              "unknown_item_rate": float((~recent.item_id.isin(train.item_id)).mean())}
    report = {**values, "retrain_recommended": any(v > threshold for v in values.values()),
              "threshold": threshold}
    out = root / "analytics"
    out.mkdir(exist_ok=True)
    (out / "drift_report.json").write_text(json.dumps(report, indent=2))
    return report
