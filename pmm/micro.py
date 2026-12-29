"""Microstructure on a recorded tape: spreads and depth across markets, sum-to-one violations in multi-outcome events,
and mark-outs of every print from the passive side."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from .download import category
from .quoter import mid_at
from .tape import Tape, depth_samples, top_series, yes_space_trades


def markets(tape_dir: Path) -> pd.DataFrame:
    meta = json.loads((Path(tape_dir) / "markets.json").read_text(encoding="utf-8"))
    rows = []
    for r in meta["markets"]:
        fs = r.get("fee_schedule") or {}
        rows.append({
            "group": r["group"], "event_id": str(r["event_id"]), "event_title": r["event_title"],
            "category": category(r["tags"]), "neg_risk": r["neg_risk"], "condition_id": r["condition_id"],
            "question": r["question"], "yes": r["tokens"][0], "no": r["tokens"][1],
            "end_ts": pd.Timestamp(r["end_date"]).timestamp() if r.get("end_date") else np.nan,
            "volume_24h": r["volume_24h"], "tick": float(r.get("tick") or 0.01),
            "fee_rate": float(fs.get("rate") or 0.0) if r.get("fees_enabled") else 0.0,
            "fee_exp": float(fs.get("exponent") or 1.0)})
    df = pd.DataFrame(rows)
    df.attrs["selected_at_utc"] = meta["selected_at_utc"]
    return df


def taker_fee(p, rate, exponent=1.0):
    """Polymarket's taker fee per share: rate x (p (1 - p))^exponent (makers pay none)."""
    p = np.asarray(p, float)
    return rate * (p * (1 - p)) ** exponent


def spreads(tape: Tape, mk: pd.DataFrame, t0: int, t1: int, band: float = 0.05) -> pd.DataFrame:
    """Per market, from 30-second samples of the YES book: time-weighted spread, depth within `band` of the mid."""
    rows = []
    for r in mk.itertuples(index=False):
        ev = tape.events.get(r.yes)
        if not ev:
            continue
        d = depth_samples(ev, 30_000, band)
        d = d[(d.t_ms >= t0) & (d.t_ms <= t1)]
        if len(d) < 10:
            continue
        mid_t = 0.5 * (t0 + t1) / 1000.0
        rows.append({"condition_id": r.condition_id, "group": r.group, "category": r.category,
                     "neg_risk": r.neg_risk, "tick": r.tick, "volume_24h": r.volume_24h,
                     "days_to_end": (r.end_ts - mid_t) / 86400.0, "samples": len(d),
                     "spread": float((d.ask - d.bid).mean()), "spread_med": float((d.ask - d.bid).median()),
                     "mid": float(d.mid.median()), "one_tick": float(((d.ask - d.bid) <= r.tick + 1e-9).mean()),
                     "depth_usd": float((d.depth_bid_usd + d.depth_ask_usd).mean())})
    return pd.DataFrame(rows)


def _top(tape: Tape, token: str, tops: dict | None):
    if tops is not None and token in tops:
        return tops[token]
    return top_series(tape.events[token])


def coherence(tape: Tape, mk: pd.DataFrame, t0: int, t1: int, tops: dict | None = None
              ) -> tuple[pd.DataFrame, pd.DataFrame]:
    """For each complete neg-risk event: the sum of the YES asks and of the YES bids over time.

    If the listed outcomes cover every result, buying every outcome's YES at the asks pays exactly 1 at resolution, so
    sum(asks) < 1 is a riskless profit of 1 - sum(asks) per set; buying every NO (the mirror of selling every YES at the
    bids) pays N - 1, so sum(bids) > 1 is a profit of sum(bids) - 1. Net means after each leg's taker fee. Episodes are
    the stretches over which an edge stays positive (gross and net each, so one gross episode can hold several net
    ones); the size is the smallest quantity shown at the best price across the legs."""
    ev_rows, episodes = [], []
    for eid, g in mk[mk.group == "negrisk_event"].groupby("event_id"):
        legs = []
        for r in g.itertuples(index=False):
            ev = tape.events.get(r.yes)
            if not ev:
                legs = None
                break
            ts = _top(tape, r.yes, tops)
            legs.append((ts, r.fee_rate, r.fee_exp))
        if not legs:
            continue
        grid = np.unique(np.concatenate([ts.t_ms.values for ts, _, _ in legs]))
        grid = grid[(grid >= t0) & (grid <= t1)]
        if len(grid) < 2:
            continue
        n = len(legs)
        A = np.full((len(grid), n), np.nan)
        B = np.full((len(grid), n), np.nan)
        AS = np.zeros((len(grid), n))
        BS = np.zeros((len(grid), n))
        fa = np.zeros((len(grid), n))
        fb = np.zeros((len(grid), n))
        for j, (ts, rate, ex) in enumerate(legs):
            i = np.searchsorted(ts.t_ms.values, grid, side="right") - 1
            ok = i >= 0
            A[ok, j] = ts.ask.values[i[ok]]
            B[ok, j] = ts.bid.values[i[ok]]
            AS[ok, j] = ts.ask_size.values[i[ok]]
            BS[ok, j] = ts.bid_size.values[i[ok]]
            fa[:, j] = taker_fee(np.nan_to_num(A[:, j], nan=0.5), rate, ex)
            fb[:, j] = taker_fee(np.nan_to_num(B[:, j], nan=0.5), rate, ex)
        # buying every YES needs an ask on every outcome; buying every NO needs a bid on every YES (its mirror)
        ok_a, ok_b = np.isfinite(A).all(1), np.isfinite(B).all(1)
        dt = np.diff(np.append(grid, t1)).astype(float)
        if np.dot(ok_a, dt) <= 0:
            continue
        sa, sb = np.where(ok_a, A.sum(1), np.nan), np.where(ok_b, B.sum(1), np.nan)
        buy_gross, sell_gross = 1 - sa, sb - 1
        buy_net, sell_net = buy_gross - fa.sum(1), sell_gross - fb.sum(1)
        Ta, Tb, Tab = np.dot(ok_a, dt), np.dot(ok_b, dt), np.dot(ok_a & ok_b, dt)
        rec = {"event_id": eid, "title": g.event_title.iloc[0], "category": g.category.iloc[0], "outcomes": n,
               "hours": dt.sum() / 3.6e6, "hours_all_asks": Ta / 3.6e6, "hours_all_bids": Tb / 3.6e6,
               "sum_ask": float(np.nansum(np.where(ok_a, sa, 0) * dt) / Ta),
               "sum_bid": float(np.nansum(np.where(ok_b, sb, 0) * dt) / Tb) if Tb > 0 else np.nan,
               "sum_mid": float(np.nansum(np.where(ok_a & ok_b, 0.5 * (sa + sb), 0) * dt) / Tab) if Tab > 0
               else np.nan,
               "fee_rate_max": float(max(r for _, r, _ in legs))}
        for name, edge in (("buy_gross", buy_gross), ("sell_gross", sell_gross), ("buy_net", buy_net),
                           ("sell_net", sell_net)):
            valid = ok_a if name.startswith("buy") else ok_b
            Tv = np.dot(valid, dt)
            on = valid & (np.nan_to_num(edge, nan=-1.0) > 1e-9)
            rec[f"{name}_time_share"] = float(np.dot(on, dt) / Tv) if Tv > 0 else np.nan
            # episodes: maximal runs of `on`
            k = 0
            while k < len(on):
                if not on[k]:
                    k += 1
                    continue
                j0 = k
                while k < len(on) and on[k]:
                    k += 1
                dur = float(dt[j0:k].sum())
                size = (AS if name.startswith("buy") else BS)[j0:k].min(1)
                episodes.append({"event_id": eid, "kind": name, "start_ms": int(grid[j0]), "duration_ms": dur,
                                 "max_edge": float(edge[j0:k].max()), "size_at_max": float(size[np.argmax(edge[j0:k])]),
                                 "outcomes": n})
        ev_rows.append(rec)
    return pd.DataFrame(ev_rows), pd.DataFrame(episodes)


def trade_markouts(tape: Tape, mk: pd.DataFrame, t0: int, t1: int, horizons_s=(1, 10, 60, 300),
                   settle: dict | None = None, max_spread: float = 0.10, tops: dict | None = None) -> pd.DataFrame:
    """Every print in YES space, from the passive side: the half-spread it paid the maker against the mid before it,
    and the maker's mark-out per share at each horizon (and at resolution where known). Prints with a spread wider than
    `max_spread` before them are dropped (no meaningful mid)."""
    out = []
    for r in mk.itertuples(index=False):
        ev = tape.events.get(r.yes)
        if not ev:
            continue
        top = _top(tape, r.yes, tops)
        if top.empty:
            continue
        tr = yes_space_trades(tape.trades, r.yes, r.no)
        tr = tr[(tr.t_ms >= t0) & (tr.t_ms <= t1)]
        if tr.empty:
            continue
        tt = top.t_ms.values
        mids = (0.5 * (top.bid + top.ask)).values
        spr = (top.ask - top.bid).values
        t = tr.t_ms.values.astype(np.int64)
        i = np.searchsorted(tt, t, side="left") - 1  # the book strictly before the print
        ok = i >= 0
        m0 = np.where(ok, mids[np.maximum(i, 0)], np.nan)
        s0 = np.where(ok, spr[np.maximum(i, 0)], np.nan)
        s = tr.side.values.astype(float)  # taker side; maker is -s
        p = tr.price.values
        d = pd.DataFrame({"condition_id": r.condition_id, "group": r.group, "category": r.category, "t_ms": t,
                          "price": p, "size": tr["size"].values, "taker_side": s, "spread_before": s0,
                          "maker_spread": s * (p - m0)})
        for h in horizons_s:
            th = t + 1000 * h
            mh = mid_at(tt, mids, th)
            d[f"mo_{h}s"] = np.where(th <= t1, s * (p - mh), np.nan)
        if settle and r.condition_id in settle:
            d["mo_settle"] = s * (p - settle[r.condition_id])
        else:
            d["mo_settle"] = np.nan
        out.append(d[(d.spread_before <= max_spread) & (d.spread_before > 0)])
    return pd.concat(out, ignore_index=True) if out else pd.DataFrame()
