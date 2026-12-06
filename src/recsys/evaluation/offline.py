"""Full-catalogue evaluation with previously consumed items removed."""
import numpy as np

from . import metrics


def top_k(scores: np.ndarray, seen: set, k: int) -> list:
    s = scores.astype(np.float64, copy=True)
    s[0] = -np.inf
    if seen:
        s[list(seen)] = -np.inf
    order = np.argsort(-s, kind="stable")[:k]
    return [int(i) for i in order if np.isfinite(s[i])]


def evaluate(model, data, target, seen_frames, k=10) -> dict:
    """Warm users are scored by the model; unknown users get the popularity fallback."""
    u_map = {v: i + 1 for i, v in enumerate(data.user_ids)}
    i_map = {v: i + 1 for i, v in enumerate(data.item_ids)}
    seen: dict = {}
    for frame in seen_frames:
        for u, i in zip(frame.user_id, frame.item_id):
            seen.setdefault(u, set()).add(i_map.get(i, 0))
    relevant: dict = {}
    for u, i in zip(target.user_id, target.item_id):
        if i in i_map:
            relevant.setdefault(u, set()).add(i_map[i])
    users = sorted(relevant)
    warm = [u for u in users if u in u_map]
    lists, rows = [], []
    for start in range(0, len(warm), 256):
        batch = warm[start:start + 256]
        scores = model.score(np.array([u_map[u] for u in batch]))
        for u, s in zip(batch, scores):
            lists.append(top_k(s, seen.get(u, set()), k))
            rows.append(metrics.ranking_metrics(lists[-1], relevant[u], k))
    cold = [u for u in users if u not in u_map]
    for u in cold:
        lists.append(top_k(data.item_pop, seen.get(u, set()), k))
        rows.append(metrics.ranking_metrics(lists[-1], relevant[u], k))
    if not rows:
        raise ValueError("no users to evaluate")
    out = {f"{name}_at_{k}": float(np.mean([r[name] for r in rows])) for name in rows[0]}
    out.update(coverage=metrics.coverage(lists, data.n_items - 1),
               diversity=metrics.diversity(lists, data.item_category),
               novelty=metrics.novelty(lists, data.item_pop, float(data.item_pop.sum())),
               warm_users=len(warm), cold_users=len(cold))
    return out
