"""Fixed-horizon A/B analysis. The unit of analysis is the user (the unit of randomisation)."""
import math

import numpy as np
from scipy import stats


def sample_size(baseline: float, mde: float, alpha=0.05, power=0.8) -> int:
    """Users per group for a two-sided two-proportion test (equal allocation)."""
    p1, p2 = baseline, baseline + mde
    za, zb = stats.norm.ppf(1 - alpha / 2), stats.norm.ppf(power)
    pbar = (p1 + p2) / 2
    n = (za * math.sqrt(2 * pbar * (1 - pbar))
         + zb * math.sqrt(p1 * (1 - p1) + p2 * (1 - p2))) ** 2 / mde**2
    return math.ceil(n)


def minimum_detectable_effect(baseline: float, n_per_group: int, alpha=0.05, power=0.8) -> float:
    """Normal approximation using the baseline variance."""
    z = stats.norm.ppf(1 - alpha / 2) + stats.norm.ppf(power)
    return float(z * math.sqrt(2 * baseline * (1 - baseline) / n_per_group))


def two_proportions(x_c, n_c, x_t, n_t, alpha=0.05) -> dict:
    p_c, p_t = x_c / n_c, x_t / n_t
    pooled = (x_c + x_t) / (n_c + n_t)
    se0 = math.sqrt(pooled * (1 - pooled) * (1 / n_c + 1 / n_t))
    p = 2 * stats.norm.sf(abs(p_t - p_c) / se0) if se0 else 1.0
    se = math.sqrt(p_c * (1 - p_c) / n_c + p_t * (1 - p_t) / n_t)
    half = stats.norm.ppf(1 - alpha / 2) * se
    return {"control": p_c, "treatment": p_t, "difference": p_t - p_c,
            "ci": [p_t - p_c - half, p_t - p_c + half], "p_value": float(p)}


def srm(observed: dict, allocation: dict, threshold=0.001) -> dict:
    """Sample-ratio mismatch: chi-square against the planned allocation."""
    total = sum(observed.values())
    obs = [observed.get(g, 0) for g in allocation]
    p = float(stats.chisquare(obs, [total * s for s in allocation.values()]).pvalue)
    return {"p_value": p, "mismatch": p < threshold}


def bootstrap_diff(control, treatment, n=4000, alpha=0.05, seed=42) -> dict:
    """Percentile bootstrap CI of the difference in mean revenue per user."""
    rng = np.random.default_rng(seed)
    c, t = np.asarray(control, float), np.asarray(treatment, float)
    diffs = np.array([rng.choice(t, len(t)).mean() - rng.choice(c, len(c)).mean() for _ in range(n)])
    lo, hi = np.quantile(diffs, [alpha / 2, 1 - alpha / 2])
    return {"difference": float(t.mean() - c.mean()), "ci": [float(lo), float(hi)]}
