"""Read a recorded market-websocket tape into per-token event lists, top-of-book series and trades.

Facts about the feed that the code relies on:
  * every outcome token's book already holds the other outcome's orders, mirrored: a NO bid at q is a YES ask at 1 - q,
    so the YES book is the whole market (`checks()` compares the two books every second);
  * a trade (`last_trade_price`) is reported on the token the taker traded, with the taker's side; a taker buying NO at
    q is a taker selling YES at 1 - q (`checks()` counts transactions with prints on both tokens);
  * a `price_change` message carries the exchange's best bid and ask after all of its changes to a token (`top_series`
    counts mismatches with the rebuilt book).
"""
from __future__ import annotations

import gzip
import json
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

SNAP, LEVEL, TRADE = 0, 1, 2


def _f(x) -> float:
    return float(x) if x not in (None, "") else float("nan")


def iter_messages(files):
    """Yield (receive time ns, connection, message dict) from `<rx>\\t<conn>\\t<raw>` gzip lines."""
    for f in sorted(Path(p) for p in files):
        try:
            with gzip.open(f, "rt", encoding="utf-8") as fh:
                for line in fh:
                    parts = line.rstrip("\n").split("\t", 2)
                    if len(parts) != 3:
                        continue
                    try:
                        obj = json.loads(parts[2])
                    except ValueError:
                        continue
                    for it in obj if isinstance(obj, list) else [obj]:
                        if isinstance(it, dict):
                            yield int(parts[0]), int(parts[1]), it
        except (EOFError, OSError):  # the last file of a recording still being written ends mid-stream
            continue


@dataclass
class Tape:
    events: dict = field(default_factory=dict)      # token -> list of (t_ms, kind, payload)
    trades: pd.DataFrame | None = None              # t_ms, token, price, size, side (+1 taker buy), fee_bps
    resolved: dict = field(default_factory=dict)    # condition id -> winning token
    meta: dict = field(default_factory=dict)


def load(files, tokens: set[str] | None = None) -> Tape:
    tape = Tape()
    ev = tape.events
    trades = []
    n_msg = n_disc = 0
    seen_trade = set()
    for rx, conn, m in iter_messages(files):
        n_msg += 1
        if "meta" in m:
            n_disc += m["meta"] == "disconnect"
            continue
        et = m.get("event_type")
        if et == "book":
            a = m["asset_id"]
            if tokens is not None and a not in tokens:
                continue
            bids = [(round(_f(x["price"]), 4), _f(x["size"])) for x in m.get("bids") or []]
            asks = [(round(_f(x["price"]), 4), _f(x["size"])) for x in m.get("asks") or []]
            ev.setdefault(a, []).append((int(m["timestamp"]), SNAP, (bids, asks)))
        elif et == "price_change":
            t = int(m["timestamp"])
            chs = m.get("price_changes") or []
            # the best bid and ask a message carries describe the book after all of its changes to that token, so
            # they are kept on the token's last change in the message only
            last = {c["asset_id"]: k for k, c in enumerate(chs)}
            for k, c in enumerate(chs):
                a = c["asset_id"]
                if tokens is not None and a not in tokens:
                    continue
                side = 1 if c["side"] == "BUY" else -1
                bb, ba = (_f(c.get("best_bid")), _f(c.get("best_ask"))) if last[a] == k else (np.nan, np.nan)
                ev.setdefault(a, []).append((t, LEVEL, (side, round(_f(c["price"]), 4), _f(c["size"]), bb, ba)))
        elif et == "last_trade_price":
            a = m["asset_id"]
            if tokens is not None and a not in tokens:
                continue
            key = (m.get("transaction_hash"), a, m.get("price"), m.get("size"), m.get("side"), m.get("timestamp"))
            if key in seen_trade:  # the same print delivered twice (reconnects)
                continue
            seen_trade.add(key)
            t = int(m["timestamp"])
            side = 1 if m["side"] == "BUY" else -1
            p, s = round(_f(m["price"]), 4), _f(m["size"])
            ev.setdefault(a, []).append((t, TRADE, (side, p, s)))
            trades.append((t, a, p, s, side, _f(m.get("fee_rate_bps")), m.get("transaction_hash")))
        elif et == "market_resolved":
            tape.resolved[m.get("market")] = m.get("winning_asset_id")
    for a in ev:
        # Keep arrival order, which is the feed's sequence order for a token (re-sorting by timestamp breaks the book
        # on the few messages stamped earlier than their predecessor); make the times non-decreasing instead.
        lst, tmax = ev[a], -1
        for k, (t, kind, pl) in enumerate(lst):
            if t < tmax:
                lst[k] = (tmax, kind, pl)
            else:
                tmax = t
    tape.trades = pd.DataFrame(trades, columns=["t_ms", "token", "price", "size", "side", "fee_bps", "tx"])
    tape.meta = {"messages": n_msg, "disconnects": n_disc, "tokens": len(ev)}
    return tape


class Book:
    """One token's book: price -> size per side, rebuilt from snapshots and level changes."""

    def __init__(self):
        self.bids: dict[float, float] = {}
        self.asks: dict[float, float] = {}
        self._bb = self._ba = None   # cached best prices; None when that side is empty

    def snap(self, bids, asks):
        self.bids = {p: s for p, s in bids if s > 0}
        self.asks = {p: s for p, s in asks if s > 0}
        self._bb = max(self.bids) if self.bids else None
        self._ba = min(self.asks) if self.asks else None

    def level(self, side, p, s):
        if side == 1:
            if s > 0:
                self.bids[p] = s
                if self._bb is None or p > self._bb:
                    self._bb = p
            elif self.bids.pop(p, None) is not None and p == self._bb:
                self._bb = max(self.bids) if self.bids else None
        else:
            if s > 0:
                self.asks[p] = s
                if self._ba is None or p < self._ba:
                    self._ba = p
            elif self.asks.pop(p, None) is not None and p == self._ba:
                self._ba = min(self.asks) if self.asks else None

    def best(self):
        return (np.nan if self._bb is None else self._bb, np.nan if self._ba is None else self._ba)

    def depth(self, lo: float, hi: float) -> tuple[float, float]:
        """USD notional of bids priced in [lo, mid] and asks in [mid, hi], each level at its own price."""
        b = sum(p * s for p, s in self.bids.items() if p >= lo)
        a = sum(p * s for p, s in self.asks.items() if p <= hi)
        return b, a


def top_series(events) -> pd.DataFrame:
    """Best bid, best ask and the sizes there after every event that changes them (exchange time, ms)."""
    bk = Book()
    rows = []
    last = None
    mism = n_chk = 0
    for t, kind, pl in events:
        if kind == SNAP:
            bk.snap(*pl)
        elif kind == LEVEL:
            side, p, s, bb, ba = pl
            bk.level(side, p, s)
        else:
            continue
        b, a = bk.best()
        if kind == LEVEL and not np.isnan(pl[3]) and not np.isnan(pl[4]):
            n_chk += 1  # the feed reports an empty bid side as 0 and an empty ask side as 1
            mism += ((b if b == b else 0.0) != pl[3]) or ((a if a == a else 1.0) != pl[4])
        row = (b, a, bk.bids.get(b, 0.0) if b == b else 0.0, bk.asks.get(a, 0.0) if a == a else 0.0)
        if row != last:
            rows.append((t,) + row)
            last = row
    df = pd.DataFrame(rows, columns=["t_ms", "bid", "ask", "bid_size", "ask_size"])
    df.attrs["checked"] = n_chk
    df.attrs["mismatch"] = mism
    return df


def depth_samples(events, every_ms: int = 30_000, band: float = 0.05) -> pd.DataFrame:
    """Every `every_ms` of exchange time: spread, mid and USD depth within `band` of the mid on each side."""
    bk = Book()
    rows = []
    nxt = None
    for t, kind, pl in events:
        if nxt is not None:
            while t >= nxt:
                b, a = bk.best()
                if b == b and a == a and a > b:
                    mid = 0.5 * (a + b)
                    db, da = bk.depth(mid - band, mid + band)
                    rows.append((nxt, b, a, mid, db, da))
                nxt += every_ms
        if kind == SNAP:
            bk.snap(*pl)
            if nxt is None:
                nxt = t - t % every_ms + every_ms
        elif kind == LEVEL:
            bk.level(pl[0], pl[1], pl[2])
    return pd.DataFrame(rows, columns=["t_ms", "bid", "ask", "mid", "depth_bid_usd", "depth_ask_usd"])


def yes_space_trades(trades: pd.DataFrame, yes: str, no: str) -> pd.DataFrame:
    """A market's trades as YES trades: a NO print at q with taker side s is a YES print at 1 - q with side -s."""
    y = trades[trades.token == yes][["t_ms", "price", "size", "side"]].copy()
    n = trades[trades.token == no][["t_ms", "price", "size", "side"]].copy()
    n["price"] = (1.0 - n["price"]).round(4)
    n["side"] = -n["side"]
    out = pd.concat([y, n]).sort_values("t_ms", kind="stable").reset_index(drop=True)
    return out


def checks(tape: Tape, pairs: list[tuple[str, str]], tops: dict | None = None) -> dict:
    """Mirror check (YES ask = 1 - NO bid, YES bid = 1 - NO ask) at 1-second samples, and duplicate prints."""
    tops = tops if tops is not None else {}
    n = bad = 0
    for yes, no in pairs:
        if yes not in tape.events or no not in tape.events:
            continue
        ty = tops[yes] if yes in tops else top_series(tape.events[yes])
        tn = tops[no] if no in tops else top_series(tape.events[no])
        if ty.empty or tn.empty:
            continue
        grid = np.arange(max(ty.t_ms.iloc[0], tn.t_ms.iloc[0]), min(ty.t_ms.iloc[-1], tn.t_ms.iloc[-1]), 1000)
        if len(grid) == 0:
            continue
        iy = np.searchsorted(ty.t_ms.values, grid, side="right") - 1
        jn = np.searchsorted(tn.t_ms.values, grid, side="right") - 1
        ya, yb = ty.ask.values[iy], ty.bid.values[iy]
        na, nb = tn.ask.values[jn], tn.bid.values[jn]
        ok = np.isfinite(ya) & np.isfinite(nb) & np.isfinite(yb) & np.isfinite(na)
        n += int(ok.sum())
        bad += int((ok & ((np.abs(ya - (1 - nb)) > 1e-6) | (np.abs(yb - (1 - na)) > 1e-6))).sum())
    tr = tape.trades
    dup = 0
    if tr is not None and len(tr):
        k = tr.dropna(subset=["tx"]).groupby("tx").token.nunique()
        dup = int((k > 1).sum())
    return {"mirror_samples": n, "mirror_mismatch": bad, "tx_on_both_tokens": dup}
