"""Demo shop logic (no Streamlit here, so it can be tested). Product names and prices are invented."""
import json
import random
import time
from pathlib import Path

import numpy as np
import pandas as pd

from . import config
from .registry.local import Registry
from .serving.bundle import Recommender
from .streaming.local import consume, publish
from .streaming.schema import new_event
from .streaming.store import SQLiteStore

THEMES = [("Audio", "🎧"), ("Books", "📚"), ("Kitchen", "🍳"), ("Sport", "⚽"),
          ("Garden", "🌱"), ("Games", "🎲"), ("Fashion", "👟"), ("Office", "💼")]
ADJECTIVES = ["Compact", "Classic", "Premium", "Eco", "Smart", "Travel", "Studio", "Everyday"]


def product(item_id: int, category: str) -> dict:
    """Stable display data. Synthetic categories (cat_N) get a shop theme."""
    if category.startswith("cat_"):
        name, icon = THEMES[int(category[4:]) % len(THEMES)]
    else:
        name, icon = category, "📦"
    return {"item_id": item_id, "category": name, "icon": icon,
            "name": f"{ADJECTIVES[item_id % len(ADJECTIVES)]} {name} #{item_id}",
            "price": round(5 + (item_id * 37 % 950) / 10, 2)}


def find_bundle() -> Path | None:
    """Champion if there is one, otherwise the latest trained model."""
    champion = Registry(config.artifacts() / "registry.json").champion()
    if champion:
        return Path(champion["artifact"])
    latest = config.artifacts() / "latest.json"
    if latest.exists():
        path = Path(json.loads(latest.read_text())["run"]) / "bundle"
        return path if path.exists() else None
    return None


def build_model():
    """First-run setup: data, features, training, then registry gates. Never auto-promotes
    over an existing champion."""
    from .data.ingest import ingest
    from .features.build import build
    from .pipelines import register_bundle
    from .training.pipeline import run

    cfg = config.load()
    ingest(config.lake(cfg), cfg)
    build(config.lake(cfg), cfg)
    report = run(cfg)
    register_bundle(Path(report["bundle"]))
    return report


class Shop:
    def __init__(self, bundle: Path):
        cfg = config.load()
        self.model = Recommender(bundle, cfg["serving"])
        self.store = SQLiteStore(config.artifacts() / "features.db")
        self.queue = config.artifacts() / "queue" / "events.jsonl"
        self.lake = config.lake(cfg)
        products = pd.read_parquet(self.lake / "silver" / "products.parquet")
        self.catalogue = {int(i): product(int(i), c) for i, c in zip(products.item_id, products.category)}
        self.users = sorted(self.model.u_map)

    def recommend(self, user_id: int, k=8, dismissed=()) -> dict:
        recent = self.store.recent_items(user_id, self.model.meta["params"]["history"])
        out = self.model.recommend(user_id, k, recent, unavailable=dismissed)
        out["products"] = [{**self.catalogue[i["item_id"]], "score": i["score"]} for i in out["items"]]
        return out

    def history(self, user_id: int, n=8) -> list:
        """Most recent first: shop activity, then the training history."""
        idx = self.model.u_map.get(user_id, 0)
        trained = [int(self.model.item_ids[i - 1]) for i in self.model.histories.get(idx, [])]
        ids = trained + self.store.recent_items(user_id, n)
        return [self.catalogue[i] for i in list(dict.fromkeys(reversed(ids)))[:n]]

    def event(self, kind: str, user_id: int, item_id=None, **extra) -> dict:
        return new_event(kind, user_id, item_id, model_version=self.model.version, **extra)

    def send(self, events: list) -> dict:
        publish(self.queue, events)
        return consume(self.queue, self.store, self.lake)

    def simulate(self, shoppers: int, days: int, click_rate=0.08, seed=None) -> dict:
        """SYNTHETIC shoppers. They click more often inside categories they already bought from;
        that rule is an assumption, so these numbers do not measure model quality."""
        rng = random.Random(seed)
        events: list = []
        now = time.time()
        for _ in range(shoppers):
            user = rng.choice(self.users)
            liked = {p["category"] for p in self.history(user)}
            start = now - rng.random() * days * 86400 - 60
            shown = self.recommend(user)["products"]

            def add(kind, item=None, offset=0.0, user=user, start=start, **extra):
                events.append({**self.event(kind, user, item, **extra), "timestamp": start + offset})

            add("recommendation_generated")
            for p in shown:
                add("impression", p["item_id"])
                if rng.random() < click_rate * (1.5 if p["category"] in liked else 0.5):
                    add("click", p["item_id"], 5)
                    if rng.random() < 0.35:
                        add("add_to_cart", p["item_id"], 10)
                        if rng.random() < 0.5:
                            add("purchase", p["item_id"], 30, value=p["price"])
        events.sort(key=lambda e: e["timestamp"])
        return self.send(events)


def summarise(events: pd.DataFrame, catalogue: dict) -> dict:
    """Dashboard numbers from the stored events."""
    counts = events.event_type.value_counts()
    n = {k: int(counts.get(k, 0)) for k in ("impression", "click", "add_to_cart", "purchase")}
    revenue = float(events.loc[events.event_type == "purchase", "value"].sum())
    daily = (events.pivot_table(index="dt", columns="event_type", values="event_id", aggfunc="count")
             .fillna(0).sort_index())
    bought = events[events.event_type == "purchase"]
    category = bought.item_id.map(lambda i: catalogue.get(int(i), {}).get("category", "unknown"))
    by_category = bought.value.astype(float).groupby(category).sum().sort_values(ascending=False)
    clicked = events[events.event_type == "click"].item_id.value_counts().head(10)
    top = pd.DataFrame({"product": [catalogue.get(int(i), {}).get("name", str(i)) for i in clicked.index],
                        "clicks": clicked.to_numpy()})
    shown = events[events.event_type == "impression"].item_id.dropna()
    return {**n, "revenue": revenue,
            "ctr": n["click"] / n["impression"] if n["impression"] else 0.0,
            "order_value": revenue / n["purchase"] if n["purchase"] else 0.0,
            "coverage": float(np.unique(shown).size / len(catalogue)),
            "daily": daily, "revenue_by_category": by_category, "top_products": top}
