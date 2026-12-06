"""Silver -> Gold: temporal split and features computed from the training period only."""
from pathlib import Path

import pandas as pd


def temporal_split(df: pd.DataFrame, val_fraction=0.1, test_fraction=0.1):
    """Global time cut-offs, so nothing from the future is visible during training."""
    t1 = df.timestamp.quantile(1 - val_fraction - test_fraction, interpolation="lower")
    t2 = df.timestamp.quantile(1 - test_fraction, interpolation="lower")
    return (df[df.timestamp <= t1].copy(),
            df[(df.timestamp > t1) & (df.timestamp <= t2)].copy(),
            df[df.timestamp > t2].copy())


def user_features(df: pd.DataFrame) -> pd.DataFrame:
    as_of = df.timestamp.max()
    g = df.groupby("user_id").agg(n_interactions=("item_id", "size"), mean_rating=("rating", "mean"),
                                  last_ts=("timestamp", "max")).reset_index()
    g["days_since_last"] = (as_of - g.last_ts) / 86400
    return g


def item_features(df: pd.DataFrame, products: pd.DataFrame) -> pd.DataFrame:
    as_of = df.timestamp.max()
    g = df.groupby("item_id").agg(popularity=("user_id", "size"),
                                  mean_rating=("rating", "mean")).reset_index()
    recent = df[df.timestamp > as_of - 30 * 86400].groupby("item_id").size()
    g["popularity_30d"] = g.item_id.map(recent).fillna(0).astype(int)
    return products.merge(g, on="item_id", how="left").fillna(
        {"popularity": 0, "popularity_30d": 0, "mean_rating": 0})


def interaction_features(df: pd.DataFrame) -> pd.DataFrame:
    out = df.sort_values(["user_id", "timestamp"]).copy()
    out["user_prior_count"] = out.groupby("user_id").cumcount()
    out["seconds_since_prev"] = out.groupby("user_id").timestamp.diff().fillna(-1)
    dt = pd.to_datetime(out.timestamp, unit="s", utc=True)
    out["hour"], out["weekday"] = dt.dt.hour, dt.dt.dayofweek
    return out


def build(root: Path, cfg: dict) -> dict:
    df = pd.read_parquet(root / "silver" / "interactions.parquet")
    products = pd.read_parquet(root / "silver" / "products.parquet")
    positives = df[df.rating >= cfg["data"]["positive_rating"]]
    train, val, test = temporal_split(positives, cfg["data"]["val_fraction"],
                                      cfg["data"]["test_fraction"])
    if min(len(train), len(val), len(test)) == 0:
        raise ValueError("temporal split produced an empty period")
    gold = root / "gold"
    gold.mkdir(parents=True, exist_ok=True)
    history = df[df.timestamp <= train.timestamp.max()]
    for name, frame in {"train": train, "val": val, "test": test,
                        "user_features": user_features(history),
                        "item_features": item_features(history, products),
                        "interaction_features": interaction_features(history)}.items():
        frame.to_parquet(gold / f"{name}.parquet", index=False)
    return {"train": len(train), "val": len(val), "test": len(test)}
