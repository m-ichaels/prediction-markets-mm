import numpy as np

from pmm.quoter import Params, evaluate, merge, mid_at, simulate
from pmm.tape import LEVEL, SNAP


def _snap(t, bids, asks):
    return (t, SNAP, (bids, asks))


def _lvl(t, side, p, s):
    return (t, LEVEL, (side, p, s, np.nan, np.nan))


P = Params(lot=100, max_lots=5, skew_ticks=1.0, latency_ms=0, tick=0.01)


def test_queue_position_fill():
    # quoter joins behind 100 shares at the 0.40 bid; 60 then 60 sold into it: the second print fills 20
    ev = [_snap(0, [(0.40, 100)], [(0.45, 100)])]
    stream = merge(ev, [(10, 0.40, 60, -1), (20, 0.40, 60, -1)])
    res = simulate(stream, P)
    assert [(f[1], f[2], f[3]) for f in res.fills] == [(1, 0.40, 20)]
    assert abs(res.inv - 20) < 1e-12 and abs(res.cash + 8.0) < 1e-12


def test_print_through_the_quote_fills_at_the_quote():
    ev = [_snap(0, [(0.40, 100)], [(0.45, 100)])]
    res = simulate(merge(ev, [(10, 0.39, 500, -1)]), P)
    assert [(f[2], f[3]) for f in res.fills] == [(0.40, 100)]


def test_cancellations_ahead_move_the_quote_forward():
    ev = [_snap(0, [(0.40, 100)], [(0.45, 100)]), _lvl(5, 1, 0.40, 30)]
    res = simulate(merge(ev, [(10, 0.40, 50, -1)]), P)
    assert [(f[2], f[3]) for f in res.fills] == [(0.40, 20)]


def test_latency_keeps_a_new_quote_out_until_live():
    ev = [_snap(0, [(0.40, 100)], [(0.45, 100)])]
    slow = Params(lot=100, max_lots=5, skew_ticks=1.0, latency_ms=50, tick=0.01)
    assert simulate(merge(ev, [(10, 0.39, 500, -1)]), slow).fills == []
    assert len(simulate(merge(ev, [(60, 0.39, 500, -1)]), slow).fills) == 1


def test_a_cancel_takes_the_latency_too():
    # the 0.40 bid level vanishes at t = 100; the quoter moves to 0.39, but its 0.40 bid stays live until t = 150,
    # so a print at 0.39 at t = 120 runs through it: a stale quote picked off
    ev = [_snap(0, [(0.40, 100), (0.39, 100)], [(0.45, 100)]), _lvl(100, 1, 0.40, 0)]
    trades = [(120, 0.39, 10, -1)]
    slow = Params(lot=100, max_lots=5, skew_ticks=1.0, latency_ms=50, tick=0.01)
    res = simulate(merge(ev, trades), slow)
    assert [(f[0], f[1], f[2], f[3]) for f in res.fills] == [(120, 1, 0.40, 10)]
    assert simulate(merge(ev, trades), P).fills == []      # instant cancel: the new 0.39 bid is behind 100 shares


def test_inventory_skew_and_cap():
    ev = [_snap(0, [(0.40, 100)], [(0.45, 100)])]
    # after buying one lot the quoter improves its offer by a tick (0.44) and steps its bid back (0.39)
    trades = [(10, 0.39, 100, -1)]
    ev2 = ev + [_lvl(20, 1, 0.40, 100)]   # any book event triggers a requote
    res = simulate(merge(ev2, trades + [(30, 0.44, 100, 1)]), P)
    assert [(f[1], f[2]) for f in res.fills] == [(1, 0.40), (-1, 0.44)]
    assert abs(res.inv) < 1e-12 and abs(res.cash - 4.0) < 1e-9
    # capped at max_lots: no more buying once long 2 lots
    cap = Params(lot=100, max_lots=2, skew_ticks=0.0, latency_ms=0, tick=0.01)
    many = [(10 + 10 * k, 0.30, 100, -1) for k in range(5)]
    ev3 = ev + [_lvl(15 + 10 * k, 1, 0.40, 100) for k in range(5)]
    res = simulate(merge(ev3, many), cap)
    assert abs(res.inv - 200) < 1e-12


def test_post_only_never_crosses():
    ev = [_snap(0, [(0.40, 100)], [(0.41, 100)])]
    res = simulate(merge(ev + [_lvl(5, 1, 0.40, 100)], [(1, 0.39, 1000, -1), (2, 0.39, 1000, -1)]), P)
    # long 1 lot, skew one tick: the offer cannot go below 0.41 in a one-tick market; it keeps its place behind the
    # 100 shown there, so a print of 150 fills 50
    res2 = simulate(merge(ev + [_lvl(5, 1, 0.40, 100)], [(1, 0.39, 100, -1), (6, 0.41, 150, 1)]), P)
    assert [(f[1], f[2], f[3]) for f in res2.fills][-1] == (-1, 0.41, 50)
    assert all(f[2] <= 0.40 for f in res.fills if f[1] == 1)


def test_evaluate_marks_and_markouts():
    ev = [_snap(0, [(0.40, 100)], [(0.42, 100)])]
    res = simulate(merge(ev, [(1000, 0.39, 100, -1)]), P)
    top_t = np.array([0, 1000, 61_000])
    top_mid = np.array([0.41, 0.41, 0.35])
    o, rows = evaluate(res, top_t, top_mid, end_t=120_000, horizons_s=(1, 60))
    assert abs(o["pnl_mid"] - (-40 + 100 * 0.35)) < 1e-9
    assert abs(rows["spread"][0] - 0.01) < 1e-12           # bought 1c under the mid
    assert abs(rows["mo_1s"][0] - 0.01) < 1e-12
    assert abs(rows["mo_60s"][0] - (-0.05)) < 1e-12        # the mid fell 6c after the fill
    o2, _ = evaluate(res, top_t, top_mid, end_t=120_000, settle=1.0)
    assert abs(o2["pnl_settle"] - 60.0) < 1e-9


def test_mid_at():
    t = np.array([0, 10, 20])
    m = np.array([0.1, 0.2, 0.3])
    assert list(mid_at(t, m, np.array([5, 10, 25]))) == [0.1, 0.2, 0.3]
    assert np.isnan(mid_at(t, m, np.array([-1]))[0])
