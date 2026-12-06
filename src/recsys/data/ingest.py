"""Bronze (raw CSV) -> Silver (validated Parquet). MovieLens or synthetic data."""
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

REQUIRED = ["user_id", "item_id", "rating", "timestamp"]


class DataQualityError(ValueError):
    pass


def synthetic(users=600, items=400, interactions=30000, seed=42):
    """Latent-factor interactions with popularity skew. NOT real behaviour."""
    rng = np.random.default_rng(seed)
    n_cat = 8
    centers = rng.normal(0, 1, (n_cat, 8))
    item_cat = rng.integers(0, n_cat, items)
    item_vec = centers[item_cat] + rng.normal(0, 0.5, (items, 8))
    user_vec = centers[rng.integers(0, n_cat, users)] + rng.normal(0, 0.5, (users, 8))
    pop = rng.zipf(1.8, items).clip(max=200).astype(float)
    score = user_vec @ item_vec.T / 3 + 0.5 * np.log(pop)
    prob = np.exp(score - score.max(1, keepdims=True))
    prob /= prob.sum(1, keepdims=True)
    per_user = rng.multinomial(interactions, rng.dirichlet(np.ones(users) * 2))
    rows = []
    for u, n in enumerate(per_user):
        n = min(int(n), items // 2)
        for i in rng.choice(items, n, replace=False, p=prob[u]):
            rating = float(np.clip(round(3.8 + 0.4 * score[u, i] / 3 + rng.normal(0, 0.7)), 1, 5))
            rows.append((u + 1, int(i) + 1, rating, int(rng.integers(1_600_000_000, 1_700_000_000))))
    ratings = pd.DataFrame(rows, columns=REQUIRED)
    products = pd.DataFrame({"item_id": np.arange(1, items + 1),
                             "category": [f"cat_{c}" for c in item_cat]})
    return ratings, products


def write_bronze(root: Path, cfg: dict) -> Path:
    bronze = root / "bronze"
    bronze.mkdir(parents=True, exist_ok=True)
    source = cfg["data"]["source"]
    if source == "synthetic":
        ratings, products = synthetic(seed=cfg["seed"], **cfg["synthetic"])
    elif source == "movielens":
        raw = root / "external" / "ml-latest-small"
        if not (raw / "ratings.csv").exists():
            raise FileNotFoundError(f"{raw} missing: run scripts/download_movielens.py")
        ratings = pd.read_csv(raw / "ratings.csv").rename(
            columns={"userId": "user_id", "movieId": "item_id"})
        movies = pd.read_csv(raw / "movies.csv").rename(columns={"movieId": "item_id"})
        products = pd.DataFrame({"item_id": movies.item_id,
                                 "category": movies.genres.str.split("|").str[0]})
    else:
        raise ValueError(f"unknown data source {source!r}")
    ratings.to_csv(bronze / "ratings.csv", index=False)
    products.to_csv(bronze / "products.csv", index=False)
    return bronze


def validate(df: pd.DataFrame, max_bad_fraction=0.05) -> tuple[pd.DataFrame, dict]:
    """Enforce schema, drop invalid and duplicate rows, fail if too much is bad."""
    missing = [c for c in REQUIRED if c not in df.columns]
    if missing:
        raise DataQualityError(f"missing columns: {missing}")
    if df.empty:
        raise DataQualityError("dataset is empty")
    out = df[REQUIRED].apply(pd.to_numeric, errors="coerce")
    ok = (out.notna().all(axis=1) & out.rating.between(0.5, 5) & (out.timestamp > 0)
          & (out.user_id > 0) & (out.item_id > 0))
    bad = int((~ok).sum())
    if bad / len(out) > max_bad_fraction:
        raise DataQualityError(f"{bad}/{len(out)} invalid rows exceeds {max_bad_fraction:.0%}")
    out = out[ok].astype({"user_id": "int64", "item_id": "int64", "timestamp": "int64"})
    before = len(out)
    out = (out.sort_values("timestamp", kind="stable")
           .drop_duplicates(["user_id", "item_id"], keep="last").reset_index(drop=True))
    return out, {"input_rows": len(df), "invalid_rows": bad,
                 "duplicates_removed": before - len(out), "output_rows": len(out), "passed": True}


def ingest(root: Path, cfg: dict) -> dict:
    bronze = write_bronze(root, cfg)
    ratings, report = validate(pd.read_csv(bronze / "ratings.csv"))
    products = pd.read_csv(bronze / "products.csv").drop_duplicates("item_id")
    products["category"] = products.category.fillna("unknown")
    silver = root / "silver"
    silver.mkdir(parents=True, exist_ok=True)
    ratings.to_parquet(silver / "interactions.parquet", index=False)
    products.to_parquet(silver / "products.parquet", index=False)
    report["dataset_version"] = hashlib.sha256(
        pd.util.hash_pandas_object(ratings, index=False).values.tobytes()).hexdigest()[:12]
    report["source"] = cfg["data"]["source"]
    (silver / "quality_report.json").write_text(json.dumps(report, indent=2))
    return report
