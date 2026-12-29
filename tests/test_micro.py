import numpy as np
import pandas as pd

from pmm import micro
from pmm.download import category, winner
from pmm.tape import LEVEL, SNAP, Tape


def _mk(rows):
    base = {"group": "negrisk_event", "event_id": "e", "event_title": "E", "category": "Politics", "neg_risk": True,
            "end_ts": 1e12, "volume_24h": 1e4, "tick": 0.01, "fee_rate": 0.0, "fee_exp": 1.0}
    return pd.DataFrame([{**base, **r} for r in rows])


def test_taker_fee_matches_the_published_table():
    # 100 shares at 50c with rate 0.05 cost $1.25; at 10c, $0.45
    assert abs(100 * micro.taker_fee(0.5, 0.05) - 1.25) < 1e-12
    assert abs(100 * micro.taker_fee(0.10, 0.05) - 0.45) < 1e-12
    assert micro.taker_fee(0.3, 0.0) == 0


def test_sum_to_one_episode_length_edge_and_fees():
    # three outcomes; asks sum to 0.97 between t = 10 s and t = 12 s, otherwise 1.02
    ev = {
        "a": [(0, SNAP, ([(0.30, 50)], [(0.32, 50)])), (10_000, LEVEL, (-1, 0.27, 40, np.nan, np.nan)),
              (12_000, LEVEL, (-1, 0.27, 0, np.nan, np.nan))],
        "b": [(0, SNAP, ([(0.30, 50)], [(0.33, 50)]))],
        "c": [(0, SNAP, ([(0.30, 50)], [(0.37, 70)]))],
    }
    tape = Tape(events=ev, trades=pd.DataFrame())
    mk = _mk([{"yes": k, "no": k + "n", "condition_id": k, "question": k} for k in "abc"])
    evs, eps = micro.coherence(tape, mk, 0, 20_000)
    row = evs.iloc[0]
    assert row.outcomes == 3
    assert abs(row.buy_gross_time_share - 0.1) < 1e-12
    e = eps[eps.kind == "buy_gross"].iloc[0]
    assert e.duration_ms == 2000 and abs(e.max_edge - 0.03) < 1e-12 and e.size_at_max == 40
    assert len(eps[eps.kind.str.startswith("sell")]) == 0          # bids sum to 0.90
    # with a 0.05 fee rate, the legs cost 0.05 (0.27*0.73 + 0.33*0.67 + 0.37*0.63) = 0.0326 > 0.03: no net edge
    mk_fee = mk.assign(fee_rate=0.05)
    evs2, eps2 = micro.coherence(tape, mk_fee, 0, 20_000)
    assert evs2.iloc[0].buy_net_time_share == 0 and evs2.iloc[0].buy_gross_time_share > 0


def test_trade_markouts_signs():
    # mid 0.50 until t = 5 s, then 0.60. At t = 1 s a taker buys YES at 0.51 (the maker sold 1c over the mid) and a
    # taker sells NO at 0.50, which is a taker buying YES at 0.50; both makers are short YES when the mid rises 10c
    ev = {"y": [(0, SNAP, ([(0.49, 100)], [(0.51, 100)])), (5_000, LEVEL, (1, 0.59, 100, np.nan, np.nan)),
                (5_000, LEVEL, (-1, 0.61, 100, np.nan, np.nan)), (5_000, LEVEL, (1, 0.49, 0, np.nan, np.nan)),
                (5_000, LEVEL, (-1, 0.51, 0, np.nan, np.nan))]}
    trades = pd.DataFrame([(1000, "y", 0.51, 10.0, 1, 0.0, "t1"), (1000, "n", 0.50, 10.0, -1, 0.0, "t2")],
                          columns=["t_ms", "token", "price", "size", "side", "fee_bps", "tx"])
    tape = Tape(events=ev, trades=trades)
    mk = _mk([{"yes": "y", "no": "n", "condition_id": "c", "question": "q", "group": "x"}])
    mo = micro.trade_markouts(tape, mk, 0, 400_000, horizons_s=(1, 10), settle={"c": 1.0})
    a = mo.sort_values("price").reset_index(drop=True)
    assert list(a.taker_side) == [1, 1]
    assert np.allclose(a.maker_spread, [0.0, 0.01])
    assert np.allclose(a.mo_1s, [0.0, 0.01])
    assert np.allclose(a.mo_10s, [-0.10, -0.09])
    assert np.allclose(a.mo_settle, [-0.50, -0.49])


def test_category_and_winner():
    assert category(["sports", "nba"]) == "Sports"
    assert category(["crypto", "trump"]) == "Crypto"
    assert category(["fed", "politics"]) == "Economics & finance"
    assert category(["elections"]) == "Politics"
    assert category(["pop-culture"]) == "Culture & other"
    assert winner('["1", "0"]') == 0 and winner('["0", "1"]') == 1
    assert winner('["0.5", "0.5"]') is None and winner("bad") is None
