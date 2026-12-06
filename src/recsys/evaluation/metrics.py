"""Ranking and beyond-accuracy metrics."""
import numpy as np


def ranking_metrics(recommended: list, relevant: set, k: int) -> dict:
    top = recommended[:k]
    hits = np.array([1.0 if i in relevant else 0.0 for i in top])
    n_rel = min(len(relevant), k)
    if n_rel == 0:
        raise ValueError("relevant set is empty")
    discounts = 1 / np.log2(np.arange(2, len(top) + 2))
    idcg = (1 / np.log2(np.arange(2, n_rel + 2))).sum()
    precision_at = np.cumsum(hits) / np.arange(1, len(top) + 1)
    return {"recall": float(hits.sum() / len(relevant)), "precision": float(hits.sum() / k),
            "ndcg": float((hits * discounts).sum() / idcg),
            "map": float((precision_at * hits).sum() / n_rel), "hit_rate": float(hits.any())}


def coverage(lists: list, catalogue_size: int) -> float:
    return len({i for lst in lists for i in lst}) / catalogue_size


def diversity(lists: list, category) -> float:
    """Mean fraction of item pairs in a list that have different categories."""
    values = []
    for lst in lists:
        n = len(lst)
        if n > 1:
            _, counts = np.unique([category[i] for i in lst], return_counts=True)
            values.append(1 - (counts * (counts - 1)).sum() / (n * (n - 1)))
    return float(np.mean(values)) if values else 0.0


def novelty(lists: list, popularity, total: float) -> float:
    """Mean self-information -log2 p(item), add-one smoothed."""
    p = (np.asarray(popularity) + 1) / (total + len(popularity))
    return float(np.mean([-np.log2(p[i]) for lst in lists for i in lst]))
