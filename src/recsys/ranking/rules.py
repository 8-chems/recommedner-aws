"""Second stage: business rules over retrieved candidates."""
import math


def rank(candidates, k, *, seen=(), unavailable=(), category=None, popularity=None,
         max_per_category=None, popularity_penalty=0.0):
    """candidates: iterable of (item, score). Returns at most k unique, eligible pairs."""
    blocked = set(seen) | set(unavailable)
    best: dict = {}
    for item, score in candidates:
        if item in blocked:
            continue
        if popularity_penalty and popularity is not None:
            score -= popularity_penalty * math.log1p(popularity[item])
        best[item] = max(score, best.get(item, -math.inf))
    out, per_cat = [], {}
    for item, score in sorted(best.items(), key=lambda p: (-p[1], p[0])):
        if max_per_category and category is not None:
            c = category[item]
            if per_cat.get(c, 0) >= max_per_category:
                continue
            per_cat[c] = per_cat.get(c, 0) + 1
        out.append((item, score))
        if len(out) == k:
            break
    return out
