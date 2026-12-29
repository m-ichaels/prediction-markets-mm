"""Clustered bootstrap and a weighted logistic regression, in numpy."""
from __future__ import annotations

import numpy as np


def cluster_weights(clusters, n_boot: int, seed: int = 0):
    """Yield observation weights for `n_boot` cluster-bootstrap draws: each cluster's weight is the number of times it
    is drawn when the clusters are resampled with replacement."""
    codes, uniq = _codes(clusters)
    k = len(uniq)
    rng = np.random.default_rng(seed)
    for _ in range(n_boot):
        counts = np.bincount(rng.integers(0, k, k), minlength=k)
        yield counts[codes].astype(float)


def _codes(clusters):
    uniq, codes = np.unique(np.asarray(clusters), return_inverse=True)
    return codes, uniq


def boot_ci(stat, clusters, n_boot: int = 2000, seed: int = 0, level: float = 0.95):
    """Point estimate (unit weights) and percentile interval of `stat(weights)` under the cluster bootstrap."""
    n = len(np.asarray(clusters))
    est = stat(np.ones(n))
    draws = np.array([stat(w) for w in cluster_weights(clusters, n_boot, seed)], dtype=float)
    draws = draws[np.isfinite(draws)]
    if draws.size == 0:
        return est, float("nan"), float("nan")
    lo, hi = np.percentile(draws, [50 * (1 - level), 50 * (1 + level)])
    return est, float(lo), float(hi)


def wmean(x, w):
    w = np.asarray(w, float)
    s = w.sum()
    return float(np.dot(np.asarray(x, float), w) / s) if s > 0 else float("nan")


def logit(p):
    p = np.clip(np.asarray(p, float), 1e-6, 1 - 1e-6)
    return np.log(p / (1 - p))


def logistic_fit(x, y, w=None, iters: int = 50):
    """Weighted logistic regression y ~ a + b x by Newton's method; returns (a, b)."""
    x = np.asarray(x, float)
    y = np.asarray(y, float)
    w = np.ones_like(x) if w is None else np.asarray(w, float)
    X = np.column_stack([np.ones_like(x), x])
    beta = np.zeros(2)
    for _ in range(iters):
        eta = np.clip(X @ beta, -35.0, 35.0)
        p = 1 / (1 + np.exp(-eta))
        g = X.T @ (w * (y - p))
        H = (X * (w * p * (1 - p))[:, None]).T @ X + 1e-9 * np.eye(2)
        step = np.linalg.solve(H, g)
        beta += step
        if np.max(np.abs(step)) < 1e-10:
            break
    return float(beta[0]), float(beta[1])
