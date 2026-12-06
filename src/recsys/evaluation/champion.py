"""Re-score a stored champion on the CURRENT validation data, so the comparison is like for like."""
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import torch

from ..serving.bundle import Recommender
from ..training.trainers import pad
from .offline import evaluate


def reevaluate(bundle: Path, lake: Path, serving: dict, k=10) -> dict:
    rec = Recommender(bundle, serving)
    vectors = torch.tensor(np.load(Path(bundle) / "arrays.npz")["item_vectors"])
    length = rec.meta["params"]["history"]

    class Scorer:
        @torch.no_grad()
        def score(self, users):
            u = torch.tensor(users)
            h = torch.tensor([pad(rec.histories.get(int(i), []), length) for i in users])
            return (rec.model.user_tower(u, h) @ vectors.T).numpy()

    user_ids = np.array(sorted(rec.u_map, key=lambda u: rec.u_map[u]))
    data = SimpleNamespace(user_ids=user_ids, item_ids=rec.item_ids, item_category=rec.category,
                           item_pop=rec.pop, n_items=len(rec.item_ids) + 1)
    train = pd.read_parquet(lake / "gold" / "train.parquet")
    val = pd.read_parquet(lake / "gold" / "val.parquet")
    return evaluate(Scorer(), data, val, [train], k)
