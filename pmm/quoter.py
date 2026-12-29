"""A passive quoter replayed on a recorded book: one lot a side around the mid, skewed by inventory, with queue-position
fills from the recorded prints.

Rules (fixed before the replay, not tuned on it):
  * fair value is the mid of the recorded YES book (the quoter's own orders are not in it);
  * the bid is the best bid and the ask the best ask, both moved down by `skew_ticks` ticks per lot held (up when short):
    a long quoter steps its bid back and improves its offer, never crossing the book (post-only);
  * no bid when long `max_lots` lots, no offer when short `max_lots` lots;
  * a new or moved quote joins the back of the queue at its price and becomes live `latency_ms` after the event that
    triggered it, and a cancel also lands `latency_ms` later, so a stale quote can still be filled in between;
    cancellations by others at its price are assumed to come from ahead of it (queue ahead = min(queue ahead, level
    size));
  * a print at the quote's price fills it once the queue ahead has traded; a print through its price fills it at its own
    price; a fill is at most the lot left;
  * makers pay no fee on Polymarket; liquidity rewards and maker rebates are not counted.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from .tape import LEVEL, SNAP, TRADE, Book


@dataclass
class Params:
    lot: float = 100.0
    max_lots: int = 5
    skew_ticks: float = 1.0
    latency_ms: int = 500
    tick: float = 0.01


@dataclass
class Quote:
    price: float
    ahead: float
    left: float
    live_at: int
    die_at: int | None = None   # set on cancellation: the quote can still be filled until then


@dataclass
class Result:
    fills: list = field(default_factory=list)   # (t, side +1 bought / -1 sold, price, size, mid before)
    inv: float = 0.0
    cash: float = 0.0
    max_inv: float = 0.0


def _down(x, tick):
    return round(math.floor(x / tick + 1e-9) * tick, 4)


def _up(x, tick):
    return round(math.ceil(x / tick - 1e-9) * tick, 4)


def merge(yes_events, trades_yes):
    """YES-book events and YES-space prints in one stream; at equal times prints come first."""
    out = [(t, 1, kind, pl) for t, kind, pl in yes_events if kind != TRADE]
    out += [(int(t), 0, TRADE, (int(s), float(p), float(q))) for t, p, q, s in trades_yes]
    out.sort(key=lambda x: (x[0], x[1]))
    return [(t, kind, pl) for t, _, kind, pl in out]


def _fill(q: Quote, taker_side: int, p: float, size: float) -> float:
    """Shares of a resting quote filled by a print of `size` at `p` that hits its side of the book."""
    through = p < q.price - 1e-9 if taker_side == -1 else p > q.price + 1e-9
    if through:
        return min(size, q.left)
    if abs(p - q.price) < 1e-9:
        q.ahead -= size
        f = min(-q.ahead, q.left) if q.ahead < 0 else 0.0
        q.ahead = max(q.ahead, 0.0)
        return f
    return 0.0


def _alive(q: Quote, t: int) -> bool:
    return t >= q.live_at and (q.die_at is None or t < q.die_at)


def _requote(quotes: list, want: bool, price: float, ahead: float, prm: Params, t: int):
    """Cancel the working quote if it is no longer wanted or its price changed (the cancel lands `latency_ms` later)
    and send a new one at the back of the queue (live `latency_ms` later)."""
    cur = next((q for q in quotes if q.die_at is None), None)
    if cur is not None and (not want or abs(cur.price - price) > 1e-9):
        cur.die_at = t + prm.latency_ms
        cur = None
    if want and cur is None:
        quotes.append(Quote(price, ahead, prm.lot, t + prm.latency_ms))


def simulate(stream, prm: Params) -> Result:
    bk = Book()
    res = Result()
    sides = {1: [], -1: []}      # our bids (+1) and asks (-1), working and cancelled-but-not-yet-gone
    tick = prm.tick
    for t, kind, pl in stream:
        for k in (1, -1):        # drop quotes that are filled or whose cancel has landed
            sides[k] = [q for q in sides[k] if q.left > 1e-9 and (q.die_at is None or t < q.die_at)]
        if kind == TRADE:
            s, p, q_size = pl
            b0, a0 = bk.best()
            mid = 0.5 * (b0 + a0) if b0 == b0 and a0 == a0 else float("nan")
            ours = 1 if s == -1 else -1          # a taker sell hits our bids, a taker buy our asks
            for q in sides[ours]:
                if not _alive(q, t):
                    continue
                f = _fill(q, s, p, q_size)
                if f > 0:
                    res.fills.append((t, ours, q.price, f, mid))
                    res.inv += ours * f
                    res.cash -= ours * f * q.price
                    q.left -= f
            res.max_inv = max(res.max_inv, abs(res.inv))
            continue
        if kind == SNAP:
            bk.snap(*pl)
        else:
            bk.level(pl[0], pl[1], pl[2])
        for q in sides[1]:       # cancellations at our price come from ahead of us
            q.ahead = min(q.ahead, bk.bids.get(q.price, 0.0))
        for q in sides[-1]:
            q.ahead = min(q.ahead, bk.asks.get(q.price, 0.0))
        b, a = bk.best()
        if not (b == b and a == a and a > b):  # one-sided or crossed book: pull both quotes
            _requote(sides[1], False, 0.0, 0.0, prm, t)
            _requote(sides[-1], False, 0.0, 0.0, prm, t)
            continue
        shift = prm.skew_ticks * tick * res.inv / prm.lot
        tb = min(_down(b - shift, tick), _down(a - tick, tick))
        ta = max(_up(a - shift, tick), _up(b + tick, tick))
        want_bid = res.inv < prm.max_lots * prm.lot - 1e-9 and tb >= tick
        want_ask = res.inv > -prm.max_lots * prm.lot + 1e-9 and ta <= 1 - tick
        _requote(sides[1], want_bid, tb, bk.bids.get(tb, 0.0), prm, t)
        _requote(sides[-1], want_ask, ta, bk.asks.get(ta, 0.0), prm, t)
    return res


def mid_at(top_t: np.ndarray, top_mid: np.ndarray, t: np.ndarray) -> np.ndarray:
    """Mid in force at each time t (last top-of-book change at or before t)."""
    i = np.searchsorted(top_t, t, side="right") - 1
    out = np.full(len(t), np.nan)
    ok = i >= 0
    out[ok] = top_mid[i[ok]]
    return out


def evaluate(res: Result, top_t, top_mid, end_t: int, horizons_s=(1, 10, 60, 300), settle: float | None = None):
    """P&L of a replay: marked at the mid at `end_t` (and at `settle`, the resolution value, if known), the spread
    captured against the mid before each fill, and each fill's mark-out at the horizons (per share, maker's view)."""
    out = {"fills": len(res.fills), "shares": float(sum(f[3] for f in res.fills)), "max_inv": res.max_inv}
    mid_end = mid_at(top_t, top_mid, np.array([end_t]))[0]
    out["pnl_mid"] = res.cash + res.inv * mid_end if mid_end == mid_end else float("nan")
    out["pnl_settle"] = res.cash + res.inv * settle if settle is not None else float("nan")
    out["inv_end"] = res.inv
    if not res.fills:
        return out, None
    f = np.array([(t, s, p, q, m) for t, s, p, q, m in res.fills], dtype=float)
    t, s, p, q, m0 = f.T
    rows = {"t": t, "side": s, "price": p, "size": q, "spread": s * (m0 - p)}
    for h in horizons_s:
        mh = mid_at(top_t, top_mid, t + 1000 * h)
        mh = np.where(t + 1000 * h <= end_t, mh, np.nan)
        rows[f"mo_{h}s"] = s * (mh - p)
    return out, rows
