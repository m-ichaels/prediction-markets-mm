"""Run the analyses and write results/.

    python -m pmm.run calibration    # resolved markets  -> results/calibration.json, results/reliability.csv
    python -m pmm.run tape           # recorded tape     -> results/tape.json and tables
    python -m pmm.run figures        # results/figures/*.png
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from . import calibration as cal
from . import kalshi, micro
from .http import GAMMA, Provenance, get_json
from .quoter import Params, evaluate, merge, simulate
from .stats import boot_ci, wmean
from .tape import checks, load as load_tape, top_series, yes_space_trades

RES = Path("results")
GZ = {"method": "gzip", "mtime": 0}   # byte-identical output for identical content


def _r(x, k=4):
    return None if x is None or (isinstance(x, float) and not np.isfinite(x)) else round(float(x), k)


def run_calibration(resolved: Path, n_boot: int) -> dict:
    panel = cal.load(resolved)
    f = resolved / "markets.csv.gz" if (resolved / "markets.csv.gz").exists() else resolved / "universe.csv.gz"
    uni = pd.read_csv(f, dtype={"event_id": str, "market_id": str})
    meta = json.loads((resolved / "universe_meta.json").read_text(encoding="utf-8"))
    out = {"universe": meta, "sample_by_category": uni.groupby("category").size().to_dict(),
           "panel_markets": int(panel.market_id.nunique()), "panel_events": int(panel.event_id.nunique()),
           "panel_by_category_horizon": {f"{c}|{h}": int(n) for (c, h), n in
                                         panel.groupby(["category", "horizon_h"]).size().items()}}
    out["by_horizon"] = {int(h): cal.metrics(g, n_boot) for h, g in panel.groupby("horizon_h")}
    # like with like: markets priced at every horizon
    full = panel.groupby("market_id").horizon_h.nunique()
    same = panel[panel.market_id.isin(full[full == len(cal.HORIZONS)].index)]
    out["same_markets_by_horizon"] = {int(h): cal.metrics(g, n_boot) for h, g in same.groupby("horizon_h")}
    p1 = panel[panel.horizon_h == 24]
    out["by_category_1d"] = {c: cal.metrics(g, n_boot) for c, g in p1.groupby("category")}
    p7 = panel[panel.horizon_h == 168]
    out["by_category_7d"] = {c: cal.metrics(g, n_boot) for c, g in p7.groupby("category")}
    # sports by league or sport, where at least 80 markets are priced one day out
    tags = uni.set_index("market_id").tags.reindex(p1.market_id).fillna("").values
    leagues = ["nba", "nfl", "nhl", "mlb", "cfb", "cbb", "tennis", "soccer", "epl", "ufc", "esports", "cricket"]
    sport = np.array([next((l for l in leagues if l in str(t).split("|")), "other") for t in tags])
    ps = p1.assign(sport=sport)
    ps = ps[ps.category == "Sports"]
    out["by_sport_1d"] = {s: cal.metrics(g, n_boot) for s, g in ps.groupby("sport") if g.market_id.nunique() >= 80}
    out["flb_1d"] = cal.favourite_longshot(p1, n_boot)
    out["flb_1d_by_category"] = {c: cal.favourite_longshot(g, n_boot) for c, g in p1.groupby("category")}
    rel = []
    for c, g in [("All", p1)] + list(p1.groupby("category")):
        t = cal.reliability(g, n_boot=n_boot)
        t.insert(0, "category", c)
        rel.append(t)
    rel = pd.concat(rel, ignore_index=True)
    RES.mkdir(exist_ok=True)
    rel.to_csv(RES / "reliability_1d.csv", index=False, float_format="%.4f")
    panel.to_csv(RES / "calibration_panel.csv.gz", index=False, float_format="%.5f", compression=GZ)
    (RES / "calibration.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    return out


def resolutions(condition_ids, prov) -> dict:
    """Resolved value of each market's first outcome (1 or 0) from Gamma, for markets closed by now."""
    out = {}
    ids = list(condition_ids)
    for k in range(0, len(ids), 20):
        page = get_json(f"{GAMMA}/markets", {"closed": "true", "limit": 100, "condition_ids": ids[k:k + 20]}, prov)
        for m in page or []:
            try:
                p = [float(x) for x in json.loads(m.get("outcomePrices") or "[]")]
            except ValueError:
                continue
            if len(p) == 2 and sorted(p) == [0.0, 1.0]:
                out[m["conditionId"]] = p[0]
    return out


def _window(tape) -> tuple[int, int]:
    firsts, lasts = [], []
    for ev in tape.events.values():
        if ev:
            firsts.append(ev[0][0])
            lasts.append(ev[-1][0])
    return int(np.median(firsts)) + 60_000, int(max(lasts))


def run_tape(tape_dir: Path, n_boot: int, kalshi_dir: Path | None = None) -> dict:
    mk = micro.markets(tape_dir)
    files = sorted(tape_dir.glob("*.tsv.gz"))
    tokens = set(mk.yes) | set(mk.no)
    tape = load_tape(files, tokens)
    t0, t1 = _window(tape)
    out = {"files": [f.name for f in files], "selected_at_utc": mk.attrs["selected_at_utc"],
           "start_utc": pd.Timestamp(t0, unit="ms", tz="UTC").isoformat(),
           "end_utc": pd.Timestamp(t1, unit="ms", tz="UTC").isoformat(), "hours": (t1 - t0) / 3.6e6,
           "markets": int(len(mk)), "markets_by_group": mk.group.value_counts().to_dict(), **tape.meta}
    tr = tape.trades[(tape.trades.t_ms >= t0) & (tape.trades.t_ms <= t1)]
    out["prints"] = int(len(tr))
    out["prints_usd"] = float((tr.price * tr["size"]).sum())
    out["fee_bps_values"] = {str(k): int(v) for k, v in tr.fee_bps.value_counts().items()}
    # top of book once per token; checks on the feed
    tops = {a: top_series(ev) for a, ev in tape.events.items()}
    out["checks"] = checks(tape, list(zip(mk.yes, mk.no)), tops)
    mism = n = 0
    for a, ts in tops.items():
        mism += ts.attrs["mismatch"]
        n += ts.attrs["checked"]
    out["checks"]["rebuilt_best_vs_feed"] = {"checked": int(n), "mismatch": int(mism)}

    # settlement values of markets resolved since
    prov = Provenance(tape_dir / "provenance_resolutions.jsonl")
    settle = resolutions(mk.condition_id, prov)
    out["resolved_markets"] = len(settle)

    # spreads and depth
    sp = micro.spreads(tape, mk, t0, t1)
    sp.to_csv(RES / "spreads.csv", index=False, float_format="%.5f")
    out["spreads"] = spreads_summary(sp)

    # sum-to-one in complete multi-outcome events
    ev, eps = micro.coherence(tape, mk, t0, t1, tops=tops)
    ev.to_csv(RES / "coherence_events.csv", index=False, float_format="%.5f")
    eps.to_csv(RES / "coherence_episodes.csv", index=False, float_format="%.5f")
    out["coherence"] = coherence_summary(ev, eps)

    # the same Fed decisions on Kalshi, polled beside the tape
    kp = Path(kalshi_dir) / "polls.jsonl.gz" if kalshi_dir else None
    if kp is not None and kp.exists():
        cv = kalshi.compare(kalshi.load_polls(kp), tops, mk, t0, t1)
        cv.to_csv(RES / "cross_venue.csv.gz", index=False, float_format="%.5f", compression=GZ)
        out["cross_venue"] = kalshi.summary(cv)

    # mark-outs of every print
    mo = micro.trade_markouts(tape, mk, t0, t1, settle=settle, tops=tops)
    mo.to_csv(RES / "markouts.csv.gz", index=False, float_format="%.5f", compression=GZ)
    out["markouts"] = markout_summary(mo, n_boot)

    # passive quoter
    out["quoter"] = {}
    rows_all = []
    for name, prm in (("skewed", dict(skew_ticks=1.0)), ("no_skew", dict(skew_ticks=0.0))):
        per, fills = [], []
        for r in mk.itertuples(index=False):
            ev_y = tape.events.get(r.yes)
            if not ev_y:
                continue
            tr_y = yes_space_trades(tape.trades, r.yes, r.no)
            tr_y = tr_y[(tr_y.t_ms >= t0) & (tr_y.t_ms <= t1)]
            stream = merge(ev_y, tr_y[["t_ms", "price", "size", "side"]].itertuples(index=False, name=None))
            res = simulate(stream, Params(tick=r.tick, **prm))
            top = tops[r.yes]
            tm = (0.5 * (top.bid + top.ask)).ffill().values   # a one-sided book keeps the last two-sided mid
            o, f = evaluate(res, top.t_ms.values, tm, t1, settle=settle.get(r.condition_id))
            o.update({"condition_id": r.condition_id, "group": r.group, "category": r.category,
                      "resolved": r.condition_id in settle})
            per.append(o)
            if f is not None:
                fd = pd.DataFrame(f)
                fd["condition_id"] = r.condition_id
                fd["group"] = r.group
                fills.append(fd)
        per = pd.DataFrame(per)
        per["variant"] = name
        rows_all.append(per)
        fills = pd.concat(fills, ignore_index=True) if fills else pd.DataFrame()
        out["quoter"][name] = quoter_summary(per, fills, n_boot, (t1 - t0) / 3.6e6)
    pd.concat(rows_all).to_csv(RES / "quoter_markets.csv", index=False, float_format="%.5f")
    (RES / "tape.json").write_text(json.dumps(out, indent=1, default=float), encoding="utf-8")
    return out


def spreads_summary(sp: pd.DataFrame) -> dict:
    import statsmodels.api as sm

    out = {"markets": int(len(sp))}
    m = sp[(sp.mid >= 0.05) & (sp.mid <= 0.95) & (sp.days_to_end > 0) & (sp.volume_24h > 0)].copy()
    out["regression_markets"] = int(len(m))
    X = pd.DataFrame({"log_volume_24h": np.log10(m.volume_24h), "log_days_to_end": np.log10(m.days_to_end)})
    X = sm.add_constant(X)
    for ycol, name in (("spread", "log_spread"), ("depth_usd", "log_depth")):
        y = np.log10(m[ycol].clip(lower=1e-6))
        fit = sm.OLS(y, X).fit(cov_type="HC1")
        out[name] = {k: [_r(fit.params[k]), _r(fit.bse[k])] for k in fit.params.index}
        out[name]["r2"] = _r(fit.rsquared)
    # by volume tercile
    m["vol_tercile"] = pd.qcut(m.volume_24h, 3, labels=["low", "mid", "high"])
    out["by_volume_tercile"] = {str(k): {"markets": int(len(g)), "median_spread_cents": _r(100 * g.spread.median(), 2),
                                         "median_depth_usd": _r(g.depth_usd.median(), 0),
                                         "median_volume_24h": _r(g.volume_24h.median(), 0)}
                                for k, g in m.groupby("vol_tercile", observed=True)}
    out["median_spread_cents_all"] = _r(100 * m.spread.median(), 2)
    out["share_one_tick"] = _r(m.one_tick.mean(), 3)
    return out


def coherence_summary(ev: pd.DataFrame, eps: pd.DataFrame) -> dict:
    if ev.empty:
        return {"events": 0}
    def avg(col, wcol):
        d = ev[np.isfinite(ev[col]) & (ev[wcol] > 0)]
        return _r(np.average(d[col], weights=d[wcol]), 5) if len(d) else None

    out = {"events": int(len(ev)), "outcomes_median": _r(ev.outcomes.median(), 1),
           "outcomes_min": int(ev.outcomes.min()), "outcomes_max": int(ev.outcomes.max()),
           "hours_per_event": _r(ev.hours.mean(), 2), "events_all_bids": int((ev.hours_all_bids > 0).sum()),
           "sum_ask_mean": avg("sum_ask", "hours_all_asks"), "sum_bid_mean": avg("sum_bid", "hours_all_bids"),
           "sum_mid_mean": avg("sum_mid", "hours"), "events_with_fees": int((ev.fee_rate_max > 0).sum())}
    for k in ("buy_gross", "sell_gross", "buy_net", "sell_net"):
        out[f"{k}_time_share"] = avg(f"{k}_time_share", "hours_all_asks" if k.startswith("buy") else "hours_all_bids")
        e = eps[eps.kind == k] if not eps.empty else eps
        out[f"{k}_episodes"] = int(len(e))
        out[f"{k}_events_with_any"] = int(e.event_id.nunique()) if len(e) else 0
        if len(e):
            out[f"{k}_duration_s_median"] = _r(e.duration_ms.median() / 1000, 2)
            out[f"{k}_duration_s_p90"] = _r(e.duration_ms.quantile(0.9) / 1000, 2)
            out[f"{k}_duration_s_max"] = _r(e.duration_ms.max() / 1000, 1)
            out[f"{k}_edge_cents_median"] = _r(100 * e.max_edge.median(), 3)
            out[f"{k}_edge_cents_max"] = _r(100 * e.max_edge.max(), 3)
            out[f"{k}_usd_max"] = _r((e.max_edge * e.size_at_max).max(), 2)
            out[f"{k}_usd_total"] = _r((e.max_edge * e.size_at_max).sum(), 2)
    return out


def _wci(df, col, n_boot, seed=0):
    d = df[np.isfinite(df[col])]
    if len(d) < 5 or d.condition_id.nunique() < 3:
        return None
    x, w0, cl = d[col].values, d["size"].values, d.condition_id.values
    est, lo, hi = boot_ci(lambda w: wmean(x, w * w0), cl, n_boot, seed)
    return [_r(100 * est, 3), _r(100 * lo, 3), _r(100 * hi, 3)]


def markout_summary(mo: pd.DataFrame, n_boot: int) -> dict:
    """Size-weighted means in cents per share with market-clustered intervals."""
    out = {}
    cols = ["maker_spread", "mo_1s", "mo_10s", "mo_60s", "mo_300s", "mo_settle"]
    groups = [("all", mo)] + [(f"group:{g}", d) for g, d in mo.groupby("group")] + \
             [(f"category:{c}", d) for c, d in mo.groupby("category")]
    for name, d in groups:
        rec = {"prints": int(len(d)), "markets": int(d.condition_id.nunique()), "shares": _r(d["size"].sum(), 0)}
        for c in cols:
            rec[c] = _wci(d, c, n_boot)
        rec["prints_settled"] = int(np.isfinite(d.mo_settle).sum())
        out[name] = rec
    return out


def quoter_summary(per: pd.DataFrame, fills: pd.DataFrame, n_boot: int, hours: float) -> dict:
    out = {"markets": int(len(per)), "markets_with_fills": int((per.fills > 0).sum()), "fills": int(per.fills.sum()),
           "shares": _r(per.shares.sum(), 0), "pnl_mid_usd": _r(per.pnl_mid.sum(), 2),
           "fills_per_market_hour": _r(per.fills.sum() / (len(per) * hours), 4)}
    if fills.empty:
        return out
    for c in ("spread", "mo_1s", "mo_10s", "mo_60s", "mo_300s"):
        out[c] = _wci(fills, c, n_boot)
    # P&L per filled share, marked at the mid at the end, clustered by market
    d = per[per.shares > 0]
    est, lo, hi = boot_ci(lambda w: np.dot(w, d.pnl_mid.values) / np.dot(w, d.shares.values),
                          d.condition_id.values, n_boot, 0)
    out["pnl_per_share_cents"] = [_r(100 * est, 3), _r(100 * lo, 3), _r(100 * hi, 3)]
    out["markets_positive"] = int((d.pnl_mid > 0).sum())
    out["markets_negative"] = int((d.pnl_mid < 0).sum())
    s = per[per.resolved & (per.shares > 0)]
    out["resolved_markets_with_fills"] = int(len(s))
    if len(s):
        out["pnl_settle_usd_resolved"] = _r(s.pnl_settle.sum(), 2)
        out["pnl_mid_usd_resolved"] = _r(s.pnl_mid.sum(), 2)
    out["by_group"] = {g: {"markets": int(len(x)), "fills": int(x.fills.sum()), "shares": _r(x.shares.sum(), 0),
                           "pnl_mid_usd": _r(x.pnl_mid.sum(), 2)} for g, x in per.groupby("group")}
    out["max_inventory_shares"] = _r(per.max_inv.max(), 0)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=["calibration", "tape", "figures"])
    ap.add_argument("--resolved", default="data/resolved")
    ap.add_argument("--tape", default="data/raw/tape_20261229")
    ap.add_argument("--kalshi", default="data/raw/kalshi_20261229")
    ap.add_argument("--boot", type=int, default=2000)
    ap.add_argument("--cpu", type=int, default=2)
    a = ap.parse_args(argv)
    try:
        import psutil
        psutil.Process().cpu_affinity([a.cpu])
    except Exception:
        pass
    RES.mkdir(exist_ok=True)
    if a.what == "calibration":
        print(json.dumps(run_calibration(Path(a.resolved), a.boot)["by_horizon"], indent=1))
    elif a.what == "tape":
        o = run_tape(Path(a.tape), a.boot, Path(a.kalshi))
        print(json.dumps({k: o[k] for k in ("hours", "prints", "checks", "resolved_markets")}, indent=1, default=float))
    else:
        from .figures import main as figs
        figs()


if __name__ == "__main__":
    main()
