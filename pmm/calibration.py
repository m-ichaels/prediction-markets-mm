"""Calibration of resolved markets: Brier score, log loss, reliability by price bucket and the calibration slope.

A market's price at horizon h is the last price-history point at or before T - h, where T is the earlier of the market's
close time and its scheduled end, and the point must be at most one day old. A point at time t is the price observed at t
(checked against the one-minute series), so nothing after the cut-off is used. The outcome y is 1 if the market's first
outcome won. Intervals resample events (all of an event's markets together), because outcomes within an event are
dependent: in a multi-outcome event exactly one market resolves YES.

Calibration slope: the logistic regression logit P(y = 1) = a + b logit(p). b = 1 is calibrated; b > 1 means outcomes are
more extreme than prices say (longshots overpriced and favourites underpriced, the favourite-longshot bias); b < 1 means
prices are too extreme.
"""
from __future__ import annotations

import gzip
import json
from pathlib import Path

import numpy as np
import pandas as pd

from .stats import boot_ci, logistic_fit, logit, wmean

HORIZONS = (6, 24, 168, 720)   # hours: 6 hours, 1 day, 7 days and 30 days
BINS = np.array([0, 0.05, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 0.95, 1.0 + 1e-9])
EPS = 1e-3


def price_at(ts: np.ndarray, px: np.ndarray, cutoff: float, max_age: float) -> float:
    """Last price at or before `cutoff`, if it is at most `max_age` seconds old; else NaN."""
    i = np.searchsorted(ts, cutoff, side="right") - 1
    if i < 0 or cutoff - ts[i] > max_age:
        return float("nan")
    return float(px[i])


def build_panel(universe: pd.DataFrame, histories: dict, horizons=HORIZONS, max_age_h: float = 24.0) -> pd.DataFrame:
    """One row per market and horizon (in hours) at which the market has a price."""
    rows = []
    for r in universe.itertuples(index=False):
        pts = histories.get(r.market_id)
        if not pts:
            continue
        ts = np.array([p[0] for p in pts], dtype=float)
        px = np.array([p[1] for p in pts], dtype=float)
        o = np.argsort(ts, kind="stable")
        ts, px = ts[o], px[o]
        ends = [t for t in (r.close_ts, r.end_ts) if t == t and t is not None]
        if not ends:
            continue
        T = min(ends)
        for h in horizons:
            c = T - 3600.0 * h
            if ts[0] > c:
                continue
            p = price_at(ts, px, c, 3600.0 * max_age_h)
            if p != p:
                continue
            rows.append((r.market_id, r.event_id, r.category, bool(r.neg_risk), h, p, int(r.y0), float(r.volume)))
    return pd.DataFrame(rows, columns=["market_id", "event_id", "category", "neg_risk", "horizon_h", "p", "y", "volume"])


def load(resolved_dir: Path, horizons=HORIZONS) -> pd.DataFrame:
    d = Path(resolved_dir)
    f = d / "markets.csv.gz" if (d / "markets.csv.gz").exists() else d / "universe.csv.gz"
    uni = pd.read_csv(f, dtype={"event_id": str, "market_id": str, "token0": str})
    hist = {}
    with gzip.open(d / "histories.jsonl.gz", "rt", encoding="utf-8") as fh:
        try:
            for line in fh:
                try:
                    x = json.loads(line)
                except ValueError:
                    continue
                hist[x["market_id"]] = x["points"]
        except EOFError:  # a download still being written
            pass
    return build_panel(uni[uni.market_id.isin(hist.keys())], hist, horizons)


def brier(p, y, w):
    return wmean((np.asarray(p) - np.asarray(y)) ** 2, w)


def logloss(p, y, w):
    p = np.clip(np.asarray(p, float), EPS, 1 - EPS)
    y = np.asarray(y, float)
    return wmean(-(y * np.log(p) + (1 - y) * np.log(1 - p)), w)


def slope(p, y, w):
    return logistic_fit(logit(np.clip(p, EPS, 1 - EPS)), y, w)[1]


def metrics(g: pd.DataFrame, n_boot: int = 2000, seed: int = 0) -> dict:
    p, y, ev = g.p.values, g.y.values, g.event_id.values
    out = {"markets": int(g.market_id.nunique()), "events": int(g.event_id.nunique()), "obs": int(len(g))}
    for name, f in (("brier", brier), ("logloss", logloss), ("slope", slope)):
        est, lo, hi = boot_ci(lambda w, f=f: f(p, y, w), ev, n_boot, seed)
        out[name] = [round(float(est), 4), round(float(lo), 4), round(float(hi), 4)]
    out["intercept"] = round(logistic_fit(logit(np.clip(p, EPS, 1 - EPS)), y)[0], 4)
    # the slope without near-certain prices, which are almost always right and say little about the bias
    mid = (p >= 0.02) & (p <= 0.98)
    if mid.sum() >= 30 and len(set(ev[mid])) >= 10:
        pm, ym, em = p[mid], y[mid], ev[mid]
        est, lo, hi = boot_ci(lambda w: slope(pm, ym, w), em, n_boot, seed)
        out["slope_2_98"] = [round(float(est), 4), round(float(lo), 4), round(float(hi), 4)]
        out["obs_2_98"] = int(mid.sum())
    out["mean_price"] = round(float(p.mean()), 4)
    out["mean_outcome"] = round(float(y.mean()), 4)
    return out


def reliability(g: pd.DataFrame, bins=BINS, n_boot: int = 2000, seed: int = 0) -> pd.DataFrame:
    """Per price bucket: mean price, the share that resolved YES and the gap (outcome - price), with event-clustered
    intervals. The gap is the expected profit per share of buying at the price, before spread and fees."""
    b = np.digitize(g.p.values, bins) - 1
    p, y, ev = g.p.values, g.y.values.astype(float), g.event_id.values
    rows = []
    for k in range(len(bins) - 1):
        m = b == k
        if m.sum() == 0:
            continue

        def gap(w, m=m):
            ww = w * m
            return wmean(y, ww) - wmean(p, ww)

        def rate(w, m=m):
            return wmean(y, w * m)

        est, lo, hi = boot_ci(gap, ev, n_boot, seed)
        r, rlo, rhi = boot_ci(rate, ev, n_boot, seed)
        rows.append({"lo": bins[k], "hi": min(bins[k + 1], 1.0), "n": int(m.sum()), "events": int(len(set(ev[m]))),
                     "mean_price": float(p[m].mean()), "yes_rate": float(r), "yes_lo": float(rlo),
                     "yes_hi": float(rhi), "gap": float(est), "gap_lo": float(lo), "gap_hi": float(hi)})
    return pd.DataFrame(rows)


def favourite_longshot(g: pd.DataFrame, n_boot: int = 2000, seed: int = 0) -> dict:
    """Gap (outcome - price) for longshots (p < 0.10), favourites (p > 0.90) and the middle, on both sides of every
    market: the first outcome at p and the second at 1 - p, so a longshot is any outcome priced under 10c."""
    p = np.concatenate([g.p.values, 1 - g.p.values])
    y = np.concatenate([g.y.values, 1 - g.y.values]).astype(float)
    ev = np.concatenate([g.event_id.values, g.event_id.values])
    out = {}
    for name, m in (("longshot_lt_0.10", p < 0.10), ("middle_0.10_0.90", (p >= 0.10) & (p <= 0.90)),
                    ("favourite_gt_0.90", p > 0.90)):
        def gap(w, m=m):
            ww = w * m
            return wmean(y, ww) - wmean(p, ww)

        est, lo, hi = boot_ci(gap, ev, n_boot, seed)
        out[name] = {"n": int(m.sum()), "mean_price": round(float(p[m].mean()), 4),
                     "yes_rate": round(float(y[m].mean()), 4),
                     "gap": [round(float(est), 4), round(float(lo), 4), round(float(hi), 4)]}
    return out
