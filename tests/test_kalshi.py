import numpy as np
import pandas as pd

from pmm import kalshi


def test_outcome_matching():
    q = "Will the Fed {} after the January 2027 meeting?"
    assert kalshi._poly_key(q.format("decrease interest rates by 50+ bps")) == "C26"
    assert kalshi._poly_key(q.format("decrease interest rates by 25 bps")) == "C25"
    assert kalshi._poly_key("Will there be no change in Fed interest rates after the January 2027 meeting?") == "H0"
    assert kalshi._poly_key(q.format("increase interest rates by 25 bps")) == "H25"
    assert kalshi._poly_key(q.format("increase interest rates by 50+ bps")) == "H26"


def test_cross_venue_edges_and_fees():
    top = pd.DataFrame({"t_ms": [0, 10_000], "bid": [0.10, 0.12], "ask": [0.11, 0.13],
                        "bid_size": [500.0, 500.0], "ask_size": [400.0, 400.0]})
    mk = pd.DataFrame([{"event_title": "Fed Decision in January?", "yes": "y", "fee_rate": 0.01, "end_ts": 365 * 86400.0,
                        "question": "Will there be no change in Fed interest rates after the January 2027 meeting?"}])
    polls = pd.DataFrame([
        (5_000, "KXFEDDECISION-27JAN", "H0", 0.12, 0.13, 100.0, 100.0),   # Kalshi bid 12 > Polymarket ask 11
        (15_000, "KXFEDDECISION-27JAN", "H0", 0.11, 0.12, 100.0, 0.0),    # no Kalshi ask shown
    ], columns=["t_ms", "event", "key", "k_bid", "k_ask", "k_bid_size", "k_ask_size"])
    c = kalshi.compare(polls, {"y": top}, mk, 0, 20_000).sort_values("t_ms").reset_index(drop=True)
    assert np.isclose(c.edge_pk[0], 0.01) and np.isclose(c.edge_kp[0], 0.10 - 0.13)
    fee = 0.01 * 0.11 * 0.89 + 0.07 * 0.12 * 0.88
    assert np.isclose(c.net_pk[0], 0.01 - fee)
    assert c.size_pk[0] == 100
    assert np.isnan(c.k_ask[1]) and np.isclose(c.mid_diff[0], 0.105 - 0.125)
    s = kalshi.summary(c)
    # 1c gross less 0.84c of fees leaves 0.16c on 100 contracts
    assert s["gross_pk_share"] == 0.5 and s["net_pk_polls"] == 1
    assert np.isclose(s["net_pk_max_cents"], 100 * (0.01 - fee), atol=1e-3)
    assert np.isclose(s["net_pk_usd_at_best"], round(100 * (0.01 - fee), 2))
    # a year to resolution: the yearly return is the net edge over the pair's cost, 0.11 + 0.88
    assert np.isclose(c.ann_pk[0], (0.01 - fee) / 0.99 * 365 / (365 - 5 / 86400), rtol=1e-9)
