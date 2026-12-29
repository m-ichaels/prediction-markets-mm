"""The same Fed decisions on two venues: Kalshi's top of book polled beside the Polymarket tape.

    python -m pmm.kalshi poll --out data/raw/kalshi_20261229 --minutes 100

Kalshi's public REST API answers without a key. Every `every` seconds the poller asks
`/trade-api/v2/markets?event_ticker=<event>` for each event, which returns every outcome's best bid and ask with sizes,
and writes the receive time, the server's Date header and those fields. Requests to the host are at least one second
apart.

Matching outcomes (both venues settle on the FOMC statement's change to the target range):
    Polymarket "decrease ... by 50+ bps"  = Kalshi "Cut >25bps"   (C26)
    Polymarket "decrease ... by 25 bps"   = Kalshi "Cut 25bps"    (C25)
    Polymarket "no change"                = Kalshi "Fed maintains rate" (H0)
    Polymarket "increase ... by 25 bps"   = Kalshi "Hike 25bps"   (H25)
    Polymarket "increase ... by 50+ bps"  = Kalshi "Hike >25bps"  (H26)

A cross-venue arbitrage buys YES where it is cheap and NO where YES is dear: buying YES at one venue's ask and NO at
the other's (1 - bid) pays exactly 1 whatever happens, so bid(B) - ask(A) is a riskless profit per contract before fees.
Fees are both venues' taker fees: Kalshi 0.07 x P (1 - P) per contract for this series (fee type quadratic, multiplier
1), Polymarket its market's rate x P (1 - P).
"""
from __future__ import annotations

import argparse
import gzip
import json
import re
import time
from pathlib import Path

import numpy as np
import pandas as pd

from .http import Provenance, get_json

KALSHI = "https://api.elections.kalshi.com/trade-api/v2"
EVENTS = {"KXFEDDECISION-27JAN": "Fed Decision in January?", "KXFEDDECISION-27MAR": "Fed Decision in March?",
          "KXFEDDECISION-27APR": "Fed Decision in April?"}
KALSHI_TAKER = 0.07


def poll(out: Path, minutes: float, every: float = 6.0):
    prov = Provenance(out / "provenance.jsonl")
    series = get_json(f"{KALSHI}/series/KXFEDDECISION", None, prov)
    (out / "series.json").write_text(json.dumps(series, indent=1), encoding="utf-8")
    stop = time.monotonic() + 60 * minutes
    with gzip.open(out / "polls.jsonl.gz", "at", encoding="utf-8") as fh:
        n = 0
        while time.monotonic() < stop:
            t_start = time.monotonic()
            for ev in EVENTS:
                d = get_json(f"{KALSHI}/markets", {"event_ticker": ev, "limit": 50}, prov)
                rows = [{k: m.get(k) for k in ("ticker", "yes_sub_title", "yes_bid_dollars", "yes_ask_dollars",
                                               "yes_bid_size_fp", "yes_ask_size_fp", "last_price_dollars",
                                               "volume_24h_fp", "status")} for m in (d or {}).get("markets", [])]
                fh.write(json.dumps({"rx_ns": time.time_ns(), "event": ev, "markets": rows}) + "\n")
            n += 1
            if n % 20 == 0:
                fh.flush()
            time.sleep(max(0.0, every - (time.monotonic() - t_start)))


def _poly_key(question: str) -> str | None:
    q = question.lower()
    if "no change" in q:
        return "H0"
    m = re.search(r"(increase|decrease)[^0-9]*(\d+)(\+?) bps", q)
    if not m:
        return None
    big = m.group(2) == "50" and m.group(3) == "+"
    return ("H" if m.group(1) == "increase" else "C") + ("26" if big else "25")


def load_polls(path: Path) -> pd.DataFrame:
    rows = []
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        try:
            for line in fh:
                d = json.loads(line)
                for m in d["markets"]:
                    key = m["ticker"].rsplit("-", 1)[-1]
                    rows.append((d["rx_ns"] // 1_000_000, d["event"], key, float(m["yes_bid_dollars"] or 0),
                                 float(m["yes_ask_dollars"] or 0), float(m["yes_bid_size_fp"] or 0),
                                 float(m["yes_ask_size_fp"] or 0)))
        except (EOFError, OSError, ValueError):
            pass
    return pd.DataFrame(rows, columns=["t_ms", "event", "key", "k_bid", "k_ask", "k_bid_size", "k_ask_size"])


def compare(polls: pd.DataFrame, poly_tops: dict, poly_markets: pd.DataFrame, t0: int, t1: int) -> pd.DataFrame:
    """At each Kalshi poll inside [t0, t1], the Polymarket top of book of the same outcome (its last state at or before
    the poll's receive time), the mid difference and both arbitrage edges, gross and net of taker fees. A Kalshi side
    showing no size is treated as absent."""
    out = []
    pm = poly_markets.assign(key=poly_markets.question.map(_poly_key))
    for ev, title in EVENTS.items():
        g = pm[pm.event_title == title]
        for r in g.itertuples(index=False):
            top = poly_tops.get(r.yes)
            if top is None or top.empty or r.key is None:
                continue
            k = polls[(polls.event == ev) & (polls.key == r.key) & (polls.t_ms >= t0) & (polls.t_ms <= t1)]
            if k.empty:
                continue
            i = np.searchsorted(top.t_ms.values, k.t_ms.values, side="right") - 1
            ok = i >= 0
            k = k[ok]
            i = i[ok]
            pb, pa = top.bid.values[i], top.ask.values[i]
            pbs, pas = top.bid_size.values[i], top.ask_size.values[i]
            kb = np.where(k.k_bid_size.values > 0, k.k_bid.values, np.nan)
            ka = np.where(k.k_ask_size.values > 0, k.k_ask.values, np.nan)
            d = pd.DataFrame({"t_ms": k.t_ms.values, "event": ev, "outcome": r.key, "p_bid": pb, "p_ask": pa,
                              "k_bid": kb, "k_ask": ka, "p_bid_size": pbs, "p_ask_size": pas,
                              "k_bid_size": k.k_bid_size.values, "k_ask_size": k.k_ask_size.values})
            d["mid_diff"] = 0.5 * (d.p_bid + d.p_ask) - 0.5 * (d.k_bid + d.k_ask)
            # buy YES on Polymarket, NO on Kalshi (at 1 - k_bid); and the reverse
            d["edge_pk"] = d.k_bid - d.p_ask
            d["edge_kp"] = d.p_bid - d.k_ask
            fee_p = lambda x: r.fee_rate * x * (1 - x)
            fee_k = lambda x: KALSHI_TAKER * x * (1 - x)
            d["net_pk"] = d.edge_pk - fee_p(d.p_ask) - fee_k(d.k_bid)
            d["net_kp"] = d.edge_kp - fee_k(d.k_ask) - fee_p(d.p_bid)
            d["size_pk"] = np.minimum(d.p_ask_size, d.k_bid_size)
            d["size_kp"] = np.minimum(d.k_ask_size, d.p_bid_size)
            # the pair ties up its cost (about 1 per contract) until resolution: the net edge as a yearly return
            days = (r.end_ts - d.t_ms / 1000.0) / 86400.0
            d["days_left"] = days
            d["ann_pk"] = d.net_pk / (d.p_ask + 1 - d.k_bid) * 365.0 / days
            d["ann_kp"] = d.net_kp / (d.k_ask + 1 - d.p_bid) * 365.0 / days
            out.append(d)
    return pd.concat(out, ignore_index=True) if out else pd.DataFrame()


def summary(cmp: pd.DataFrame) -> dict:
    if cmp.empty:
        return {"polls": 0}
    out = {"rows": int(len(cmp)), "outcomes": int(cmp.groupby(["event", "outcome"]).ngroups),
           "polls_per_outcome": int(cmp.groupby(["event", "outcome"]).size().median())}
    both = cmp.dropna(subset=["p_bid", "p_ask", "k_bid", "k_ask"])
    out["rows_two_sided"] = int(len(both))
    out["mean_abs_mid_diff_cents"] = round(float(100 * both.mid_diff.abs().mean()), 3)
    out["per_outcome"] = {f"{e}|{o}": {"polls": int(len(x)), "poly_mid": round(float((0.5 * (x.p_bid + x.p_ask)).mean()), 4),
                                       "kalshi_mid": round(float((0.5 * (x.k_bid + x.k_ask)).mean()), 4),
                                       "mean_mid_diff_cents": round(float(100 * x.mid_diff.mean()), 3),
                                       "poly_spread_cents": round(float(100 * (x.p_ask - x.p_bid).mean()), 3),
                                       "kalshi_spread_cents": round(float(100 * (x.k_ask - x.k_bid).mean()), 3)}
                          for (e, o), x in both.groupby(["event", "outcome"])}
    for k in ("pk", "kp"):
        e, n = cmp[f"edge_{k}"], cmp[f"net_{k}"]
        out[f"gross_{k}_share"] = round(float((e > 1e-9).mean()), 5)
        out[f"net_{k}_share"] = round(float((n > 1e-9).mean()), 5)
        out[f"gross_{k}_max_cents"] = round(float(100 * e.max()), 3) if e.notna().any() else None
        out[f"net_{k}_max_cents"] = round(float(100 * n.max()), 3) if n.notna().any() else None
        pos = cmp[n > 1e-9]
        out[f"net_{k}_polls"] = int(len(pos))
        out[f"net_{k}_outcomes"] = int(pos.groupby(["event", "outcome"]).ngroups) if len(pos) else 0
        if len(pos):  # share of each such outcome's polls on which the edge was there
            per = cmp.groupby(["event", "outcome"])[f"net_{k}"].apply(lambda x: float((x > 1e-9).mean()))
            out[f"net_{k}_share_within_min"] = round(float(per[per > 0].min()), 4)
        out[f"net_{k}_usd_at_best"] = round(float((pos[f"net_{k}"] * pos[f"size_{k}"]).max()), 2) if len(pos) else 0.0
        out[f"net_{k}_annual_max_pct"] = round(float(100 * pos[f"ann_{k}"].max()), 2) if len(pos) else None
        out[f"net_{k}_annual_median_pct"] = round(float(100 * pos[f"ann_{k}"].median()), 2) if len(pos) else None
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=["poll"])
    ap.add_argument("--out", default="data/raw/kalshi_20261229")
    ap.add_argument("--minutes", type=float, default=100)
    ap.add_argument("--every", type=float, default=6.0)
    ap.add_argument("--cpu", type=int, default=2)
    a = ap.parse_args(argv)
    try:
        import psutil
        psutil.Process().cpu_affinity([a.cpu])
    except Exception:
        pass
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    poll(out, a.minutes, a.every)


if __name__ == "__main__":
    main()
