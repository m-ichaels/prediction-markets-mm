import numpy as np
import pandas as pd

from pmm import calibration as cal
from pmm.stats import boot_ci, logistic_fit, logit, wmean


def _panel(n=6000, beta=1.0, seed=1):
    rng = np.random.default_rng(seed)
    p = rng.uniform(0.02, 0.98, n)
    q = 1 / (1 + np.exp(-beta * logit(p)))
    y = (rng.uniform(size=n) < q).astype(int)
    return pd.DataFrame({"market_id": np.arange(n).astype(str), "event_id": (np.arange(n) // 2).astype(str),
                         "category": "x", "neg_risk": False, "horizon_h": 24, "p": p, "y": y, "volume": 1.0})


def test_calibrated_prices_have_unit_slope_and_zero_gap():
    m = cal.metrics(_panel(beta=1.0), n_boot=300)
    lo, hi = m["slope"][1], m["slope"][2]
    assert lo < 1.0 < hi
    rel = cal.reliability(_panel(beta=1.0), n_boot=300)
    # the gap's interval covers zero in nearly every bucket
    covered = ((rel.gap_lo <= 0) & (rel.gap_hi >= 0)).mean()
    assert covered >= 0.8


def test_planted_favourite_longshot_bias_is_found():
    g = _panel(beta=1.5, n=20000)
    m = cal.metrics(g, n_boot=300)
    assert m["slope"][1] > 1.3 and m["slope"][2] < 1.7
    flb = cal.favourite_longshot(g, n_boot=300)
    assert flb["longshot_lt_0.10"]["gap"][2] < 0          # longshots win less often than priced
    assert flb["favourite_gt_0.90"]["gap"][1] > 0         # favourites more often
    # mirror: the two gaps are equal and opposite
    assert abs(flb["longshot_lt_0.10"]["gap"][0] + flb["favourite_gt_0.90"]["gap"][0]) < 1e-9


def test_scores_on_known_values():
    w = np.ones(4)
    assert cal.brier(np.array([1, 0, 1, 0.0]), np.array([1, 0, 1, 0]), w) == 0
    assert abs(cal.brier(np.full(4, 0.5), np.array([1, 0, 1, 0]), w) - 0.25) < 1e-12
    assert abs(cal.logloss(np.full(4, 0.5), np.array([1, 0, 1, 0]), w) - np.log(2)) < 1e-12


def test_price_at_uses_nothing_after_the_cutoff():
    ts = np.array([0.0, 100.0, 200.0])
    px = np.array([0.1, 0.2, 0.3])
    assert cal.price_at(ts, px, 199.0, 1000) == 0.2
    assert cal.price_at(ts, px, 200.0, 1000) == 0.3
    assert np.isnan(cal.price_at(ts, px, -1.0, 1000))
    assert np.isnan(cal.price_at(ts, px, 150.0, 10))       # the last point is too old


def test_panel_horizons_from_the_earlier_of_close_and_end():
    uni = pd.DataFrame([{"market_id": "m", "event_id": "e", "category": "Sports", "neg_risk": False, "y0": 1,
                         "volume": 1e5, "close_ts": 10 * 86400.0, "end_ts": 12 * 86400.0}])
    pts = [(int(d * 86400), 0.1 * d) for d in range(0, 11)]
    panel = cal.build_panel(uni, {"m": pts}, horizons=(24, 168, 720))
    got = dict(zip(panel.horizon_h, panel.p))
    assert abs(got[24] - 0.9) < 1e-12 and abs(got[168] - 0.3) < 1e-12 and 720 not in got


def test_logistic_fit_and_weights():
    rng = np.random.default_rng(3)
    x = rng.normal(size=20000)
    y = (rng.uniform(size=x.size) < 1 / (1 + np.exp(-(0.3 + 2.0 * x)))).astype(float)
    a, b = logistic_fit(x, y)
    assert abs(a - 0.3) < 0.08 and abs(b - 2.0) < 0.1
    # integer weights equal duplication
    a2, b2 = logistic_fit(np.r_[x, x[:100]], np.r_[y, y[:100]])
    w = np.ones_like(x)
    w[:100] = 2
    a3, b3 = logistic_fit(x, y, w)
    assert abs(a2 - a3) < 1e-8 and abs(b2 - b3) < 1e-8


def test_cluster_bootstrap_interval_covers_the_mean():
    rng = np.random.default_rng(5)
    cl = np.repeat(np.arange(400), 5)
    x = rng.normal(size=400)[cl] + rng.normal(size=cl.size)
    est, lo, hi = boot_ci(lambda w: wmean(x, w), cl, 500, 0)
    assert lo < 0 < hi and lo < est < hi
    # clustering widens the interval relative to treating rows as independent
    _, lo2, hi2 = boot_ci(lambda w: wmean(x, w), np.arange(cl.size), 500, 0)
    assert (hi - lo) > 1.3 * (hi2 - lo2)
