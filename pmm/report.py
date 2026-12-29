"""Render README.md from scripts/README.template.md and the numbers in results/, so that every number is the run's.

    python -m pmm.report
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pandas as pd

RES = Path("results")


def ci(x, k=2, scale=1.0, unit=""):
    """'est [lo, hi]' with k decimals."""
    if not x:
        return "n/a"
    a, b, c = (scale * float(v) for v in x)
    return f"{a:.{k}f}{unit} [{b:.{k}f}, {c:.{k}f}]"


def num(x, k=2, scale=1.0):
    return f"{scale * float(x):,.{k}f}"


def values() -> dict:
    cal = json.loads((RES / "calibration.json").read_text(encoding="utf-8"))
    tape = json.loads((RES / "tape.json").read_text(encoding="utf-8"))
    rel = pd.read_csv(RES / "reliability_1d.csv")
    v = {}
    u = cal["universe"]
    v["cal_markets"] = f"{cal['panel_markets']:,}"
    v["cal_events"] = f"{cal['panel_events']:,}"
    v["uni_events"] = f"{u['events']:,}"
    v["uni_markets"] = f"{u['markets']:,}"
    v["uni_start"], v["uni_end"] = u["start"], u["end"]
    v["uni_min_event_volume"] = f"{u['min_event_volume']:,.0f}"
    v["uni_min_volume"] = f"{u['min_market_volume']:,.0f}"
    for h, m in cal["by_horizon"].items():
        v[f"h{h}_markets"] = f"{m['markets']:,}"
        v[f"h{h}_events"] = f"{m['events']:,}"
        v[f"h{h}_brier"] = ci(m["brier"], 3)
        v[f"h{h}_logloss"] = ci(m["logloss"], 3)
        v[f"h{h}_slope"] = ci(m["slope"], 2)
        v[f"h{h}_slope_mid"] = ci(m.get("slope_2_98"), 2)
        v[f"h{h}_obs_mid"] = f"{m.get('obs_2_98', 0):,}"
    for h, m in cal["same_markets_by_horizon"].items():
        v[f"same{h}_markets"] = f"{m['markets']:,}"
        v[f"same{h}_brier"] = ci(m["brier"], 3)
        v[f"same{h}_brier_pt"] = f"{m['brier'][0]:.3f}"
        v[f"same{h}_slope"] = ci(m["slope"], 2)
    rows = []
    order = ["Sports", "Politics", "Crypto", "Economics & finance", "Culture & other"]
    for c in order:
        m = cal["by_category_1d"].get(c)
        if not m:
            continue
        f = cal["flb_1d_by_category"][c]["longshot_lt_0.10"]
        key = c.split()[0].lower()
        v[f"{key}_markets"] = f"{m['markets']:,}"
        v[f"{key}_brier"] = ci(m["brier"], 3)
        v[f"{key}_slope"] = ci(m["slope"], 2)
        v[f"{key}_ls_gap"] = ci(f["gap"], 1, 100)
        rows.append(f"| {c} | {m['markets']:,} | {m['events']:,} | {ci(m['brier'], 3)} | {ci(m['logloss'], 3)} | "
                    f"{ci(m['slope'], 2)} | {f['n']:,} | {ci(f['gap'], 1, 100)} |")
    m = cal["by_horizon"]["24"]
    f = cal["flb_1d"]["longshot_lt_0.10"]
    rows.append(f"| **All** | **{m['markets']:,}** | **{m['events']:,}** | **{ci(m['brier'], 3)}** | "
                f"**{ci(m['logloss'], 3)}** | **{ci(m['slope'], 2)}** | **{f['n']:,}** | **{ci(f['gap'], 1, 100)}** |")
    v["cal_table"] = "\n".join(rows)
    fl = cal["flb_1d"]
    v["ls_n"] = f"{fl['longshot_lt_0.10']['n']:,}"
    v["ls_price"] = num(fl["longshot_lt_0.10"]["mean_price"], 1, 100)
    v["ls_rate"] = num(fl["longshot_lt_0.10"]["yes_rate"], 1, 100)
    v["ls_gap"] = ci(fl["longshot_lt_0.10"]["gap"], 2, 100)
    v["fav_gap"] = ci(fl["favourite_gt_0.90"]["gap"], 2, 100)
    v["mid_gap"] = ci(fl["middle_0.10_0.90"]["gap"], 2, 100)
    sports = cal.get("by_sport_1d", {})
    for sp, m in sports.items():
        v[f"sport_{sp}_slope"] = ci(m["slope"], 2)
        v[f"sport_{sp}_markets"] = f"{m['markets']:,}"
    v["sport_rows"] = "; ".join(f"{s.upper()} {ci(m['slope'], 2)} ({m['markets']:,} markets)"
                                for s, m in sorted(sports.items(), key=lambda x: -x[1]["markets"]))
    allr = rel[rel.category == "All"]
    v["rel_rows"] = "\n".join(
        f"| {r.lo:.2f}-{r.hi:.2f} | {r.n:,} | {100 * r.mean_price:.1f} | {100 * r.yes_rate:.1f} "
        f"[{100 * r.yes_lo:.1f}, {100 * r.yes_hi:.1f}] | {100 * r.gap:+.1f} [{100 * r.gap_lo:+.1f}, {100 * r.gap_hi:+.1f}] |"
        for r in allr.itertuples())

    # tape
    t = tape
    v["tape_hours"] = f"{t['hours']:.1f}"
    v["tape_start"] = t["start_utc"][:16].replace("T", " ")
    v["tape_end"] = t["end_utc"][11:16]
    v["tape_markets"] = f"{t['markets']:,}"
    v["tape_tokens"] = f"{t['tokens']:,}"
    v["tape_messages"] = f"{t['messages']:,}"
    v["tape_disconnects"] = f"{t['disconnects']:,}"
    v["tape_prints"] = f"{t['prints']:,}"
    v["tape_prints_usd"] = f"{t['prints_usd']:,.0f}"
    g = t["markets_by_group"]
    v["g_negrisk"], v["g_cross"] = g.get("negrisk_event", 0), g.get("cross_section", 0)
    v["g_top"], v["g_sports"] = g.get("top_volume", 0), g.get("sports_game", 0)
    c = t["checks"]
    v["chk_mirror"] = f"{c['mirror_samples']:,}"
    v["chk_mirror_bad"] = f"{c['mirror_mismatch']:,}"
    v["chk_best"] = f"{c['rebuilt_best_vs_feed']['checked']:,}"
    v["chk_best_bad"] = f"{c['rebuilt_best_vs_feed']['mismatch']:,}"
    s = t["spreads"]
    v["sp_markets"] = s["markets"]
    v["sp_reg_markets"] = s["regression_markets"]
    v["sp_vol_b"] = f"{s['log_spread']['log_volume_24h'][0]:.2f}"
    v["sp_vol_se"] = f"{s['log_spread']['log_volume_24h'][1]:.2f}"
    v["sp_days_b"] = f"{s['log_spread']['log_days_to_end'][0]:.2f}"
    v["sp_days_se"] = f"{s['log_spread']['log_days_to_end'][1]:.2f}"
    v["sp_r2"] = f"{s['log_spread']['r2']:.2f}"
    v["dp_vol_b"] = f"{s['log_depth']['log_volume_24h'][0]:.2f}"
    v["dp_vol_se"] = f"{s['log_depth']['log_volume_24h'][1]:.2f}"
    v["sp_ten_x"] = f"{100 * (1 - 10 ** s['log_spread']['log_volume_24h'][0]):.0f}"
    v["dp_ten_x"] = f"{10 ** s['log_depth']['log_volume_24h'][0]:.1f}"
    v["sp_days_x"] = f"{100 * (10 ** (-s['log_spread']['log_days_to_end'][0]) - 1):.0f}"
    for k in ("low", "mid", "high"):
        b = s["by_volume_tercile"][k]
        v[f"sp_{k}_spread"] = f"{b['median_spread_cents']:.1f}"
        v[f"sp_{k}_depth"] = f"{b['median_depth_usd']:,.0f}"
        v[f"sp_{k}_vol"] = f"{b['median_volume_24h']:,.0f}"
    v["sp_median"] = f"{s['median_spread_cents_all']:.1f}"
    v["sp_one_tick"] = f"{100 * s['share_one_tick']:.0f}"
    co = t["coherence"]
    for k, x in co.items():
        v[f"co_{k}"] = x
    v["co_sum_ask"] = f"{co['sum_ask_mean']:.3f}"
    v["co_events_all_bids"] = f"{co['events_all_bids']}"
    v["co_sum_bid"] = f"{co['sum_bid_mean']:.3f}"
    v["co_buy_share"] = f"{100 * co['buy_gross_time_share']:.2f}"
    v["co_sell_share"] = f"{100 * co['sell_gross_time_share']:.2f}"
    mo = t["markouts"]["all"]
    v["mo_prints"] = f"{mo['prints']:,}"
    v["mo_markets"] = f"{mo['markets']:,}"
    v["mo_spread"] = ci(mo["maker_spread"], 2)
    for h in ("1s", "10s", "60s", "300s"):
        v[f"mo_{h}"] = ci(mo[f"mo_{h}"], 2)
    v["mo_settle"] = ci(mo["mo_settle"], 2) if mo.get("mo_settle") else "n/a"
    v["mo_settled"] = f"{mo['prints_settled']:,}"
    q = t["quoter"]
    for name in ("skewed", "no_skew"):
        x = q[name]
        p = "q" if name == "skewed" else "q0"
        v[f"{p}_fills"] = f"{x['fills']:,}"
        v[f"{p}_markets_fills"] = f"{x['markets_with_fills']:,}"
        v[f"{p}_shares"] = f"{x['shares']:,.0f}"
        v[f"{p}_pnl"] = f"{x['pnl_mid_usd']:,.2f}"
        v[f"{p}_pps"] = ci(x.get("pnl_per_share_cents"), 2)
        v[f"{p}_spread"] = ci(x.get("spread"), 2)
        v[f"{p}_mo1"] = ci(x.get("mo_1s"), 2)
        v[f"{p}_mo60"] = ci(x.get("mo_60s"), 2)
        v[f"{p}_mo300"] = ci(x.get("mo_300s"), 2)
        v[f"{p}_pos"], v[f"{p}_neg"] = x.get("markets_positive", 0), x.get("markets_negative", 0)
        v[f"{p}_maxinv"] = f"{x['max_inventory_shares']:,.0f}"
    v["resolved_markets"] = t["resolved_markets"]
    v["q_fph"] = f"{q['skewed']['fills_per_market_hour']:.3f}"
    # coherence, formatted
    for k in ("buy_gross", "sell_gross", "buy_net", "sell_net"):
        v[f"co_{k}_pct"] = f"{100 * (co.get(f'{k}_time_share') or 0):.2f}"
        v[f"co_{k}_n"] = f"{co.get(f'{k}_episodes', 0):,}"
        v[f"co_{k}_events"] = f"{co.get(f'{k}_events_with_any', 0):,}"
        v[f"co_{k}_dur_med"] = f"{co.get(f'{k}_duration_s_median', 0) or 0:.0f}"
        v[f"co_{k}_dur_max"] = f"{co.get(f'{k}_duration_s_max', 0) or 0:.0f}"
        v[f"co_{k}_edge_med"] = f"{co.get(f'{k}_edge_cents_median', 0) or 0:.2f}"
        v[f"co_{k}_edge_max"] = f"{co.get(f'{k}_edge_cents_max', 0) or 0:.2f}"
        v[f"co_{k}_usd_max"] = f"{co.get(f'{k}_usd_max', 0) or 0:,.2f}"
        v[f"co_{k}_usd_total"] = f"{co.get(f'{k}_usd_total', 0) or 0:,.2f}"
    # cross-venue
    cv = t.get("cross_venue") or {}
    if cv.get("rows"):
        v["cv_outcomes"] = cv["outcomes"]
        v["cv_polls"] = f"{cv['polls_per_outcome']:,}"
        v["cv_rows"] = f"{cv['rows']:,}"
        v["cv_mad"] = f"{cv['mean_abs_mid_diff_cents']:.2f}"
        for k in ("pk", "kp"):
            v[f"cv_gross_{k}_pct"] = f"{100 * cv[f'gross_{k}_share']:.1f}"
            v[f"cv_net_{k}_pct"] = f"{100 * cv[f'net_{k}_share']:.1f}"
            v[f"cv_net_{k}_max"] = f"{cv[f'net_{k}_max_cents']:.2f}" if cv.get(f"net_{k}_max_cents") is not None else "n/a"
            v[f"cv_net_{k}_usd"] = f"{cv[f'net_{k}_usd_at_best']:,.2f}"
            v[f"cv_net_{k}_polls"] = f"{cv[f'net_{k}_polls']:,}"
            v[f"cv_net_{k}_outcomes"] = f"{cv.get(f'net_{k}_outcomes', 0)}"
            w = cv.get(f"net_{k}_share_within_min")
            v[f"cv_net_{k}_within_min"] = f"{100 * w:.0f}" if w is not None else "n/a"
            a_max, a_med = cv.get(f"net_{k}_annual_max_pct"), cv.get(f"net_{k}_annual_median_pct")
            v[f"cv_net_{k}_ann_max"] = f"{a_max:.1f}" if a_max is not None else "n/a"
            v[f"cv_net_{k}_ann_med"] = f"{a_med:.1f}" if a_med is not None else "n/a"
        per = cv["per_outcome"]
        v["cv_two_sided_outcomes"] = len(per)
        v["cv_outcomes_net_pk"] = sum(1 for x in per.values() if x["mean_mid_diff_cents"] < 0)
        v["cv_rows_table"] = "\n".join(
            f"| {k.split('|')[0].replace('KXFEDDECISION-27', '')} {LABELS.get(k.split('|')[1], k.split('|')[1])} | "
            f"{100 * x['poly_mid']:.1f} | {100 * x['kalshi_mid']:.1f} | {x['mean_mid_diff_cents']:+.2f} | "
            f"{x['poly_spread_cents']:.1f} | {x['kalshi_spread_cents']:.1f} |" for k, x in sorted(per.items()))
    return v


LABELS = {"C26": "cut 50+ bp", "C25": "cut 25 bp", "H0": "no change", "H25": "hike 25 bp", "H26": "hike 50+ bp"}


def main():
    tpl = Path("scripts/README.template.md").read_text(encoding="utf-8")
    v = values()
    missing = sorted(set(re.findall(r"\{([a-z0-9_]+)\}", tpl)) - set(v))
    if missing:
        raise SystemExit(f"template keys without values: {missing}")
    text = tpl.format(**v)
    left = re.findall(r"\b[A-Z]{3,}_[A-Z_]{1,}\b", text)
    if left:
        raise SystemExit(f"unfilled markers in the template: {sorted(set(left))}")
    Path("README.md").write_text(text, encoding="utf-8")
    print("README.md written")


if __name__ == "__main__":
    main()
