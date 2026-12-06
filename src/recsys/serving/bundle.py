"""Self-contained serving artefact and the two-stage recommender that loads it."""
import json
from pathlib import Path

import numpy as np
import torch

from ..models.neural import TwoTower
from ..ranking.rules import rank
from ..retrieval.index import ItemIndex
from ..training.trainers import pad


def save_bundle(path: Path, scorer, data, meta: dict):
    path.mkdir(parents=True, exist_ok=True)
    torch.save({k: v.cpu() for k, v in scorer.model.state_dict().items()}, path / "model.pt")
    h = data.histories()
    (path / "histories.json").write_text(json.dumps({str(k): v for k, v in h.items()}))
    np.savez(path / "arrays.npz", user_ids=data.user_ids, item_ids=data.item_ids,
             item_category=data.item_category, item_pop=data.item_pop,
             item_vectors=scorer.item_vectors().cpu().numpy())
    (path / "meta.json").write_text(json.dumps(
        {**meta, "n_users": data.n_users, "n_items": data.n_items,
         "n_categories": len(data.categories)}, indent=2))


class Recommender:
    def __init__(self, path: Path, serving: dict):
        path = Path(path)
        self.meta = json.loads((path / "meta.json").read_text())
        a = np.load(path / "arrays.npz", allow_pickle=False)
        self.item_ids = a["item_ids"]
        self.u_map = {int(v): i + 1 for i, v in enumerate(a["user_ids"])}
        self.i_map = {int(v): i + 1 for i, v in enumerate(a["item_ids"])}
        self.category, self.pop = a["item_category"], a["item_pop"]
        self.histories = {int(k): v for k, v in
                          json.loads((path / "histories.json").read_text()).items()}
        self.model = TwoTower(self.meta["n_users"], self.meta["n_items"],
                              self.meta["n_categories"], self.meta["params"]["dim"])
        self.model.load_state_dict(torch.load(path / "model.pt", weights_only=True))
        self.model.eval()
        self.index = ItemIndex(a["item_vectors"])
        self.serving = serving
        self.popular = [int(i) for i in np.argsort(-self.pop, kind="stable") if i != 0]
        self.version = self.meta["model_version"]

    def recommend(self, user_id: int, k=10, recent_items=(), unavailable=()):
        """recent_items: raw ids from the online feature store, oldest first."""
        uidx = self.u_map.get(user_id, 0)
        recent = [self.i_map[i] for i in recent_items if i in self.i_map]
        history = self.histories.get(uidx, []) + recent
        blocked = {self.i_map[i] for i in unavailable if i in self.i_map}
        rules = {"seen": history, "unavailable": blocked, "category": self.category,
                 "popularity": self.pop, "max_per_category": self.serving["max_per_category"]}
        ranked, strategy, n_candidates = [], "popularity_fallback", 0
        if history:
            h = torch.tensor([pad(history, self.meta["params"]["history"])])
            with torch.no_grad():
                query = self.model.user_tower(torch.tensor([uidx]), h).numpy()[0]
            n = max(self.serving["candidates"], k) + len(set(history)) + len(blocked)
            ids, scores = self.index.search(query, n)
            n_candidates = len(ids)
            ranked = rank(zip(ids, scores), k,
                          popularity_penalty=self.serving["popularity_penalty"], **rules)
            strategy = "two_tower"
        if len(ranked) < k:  # top up from popular items; relax the category cap
            have = [i for i, _ in ranked]
            rules.update(seen=history + have, max_per_category=None)
            ranked += rank(((i, float(self.pop[i])) for i in self.popular), k - len(ranked), **rules)
        items = [{"item_id": int(self.item_ids[i - 1]), "score": round(float(s), 6)} for i, s in ranked]
        return {"items": items, "strategy": strategy, "candidate_count": n_candidates}
