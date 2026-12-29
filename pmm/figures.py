"""Figures from results/ (static PNGs, light background)."""
from __future__ import annotations

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

RES = Path("results")
FIG = RES / "figures"
BLUE, ORANGE, AQUA = "#257de0", "#f47230", "#00b894"
INK, INK2, GRID = "#191919", "#666666", "#e6e6e6"

plt.rcParams.update({
    "font.size": 9, "axes.edgecolor": INK2, "axes.labelcolor": INK, "xtick.color": INK2, "ytick.color": INK2,
    "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True, "grid.color": GRID,
    "grid.linewidth": 0.6, "axes.titlesize": 9.5, "axes.titleweight": "bold", "axes.titlecolor": INK,
    "legend.frameon": False, "savefig.dpi": 150, "savefig.bbox": "tight", "axes.axisbelow": True})


def calibration_fig():
    rel = pd.read_csv(RES / "reliability_1d.csv")
    cal = json.loads((RES / "calibration.json").read_text(encoding="utf-8"))
    cats = ["All"] + [c for c in ["Sports", "Politics", "Crypto", "Economics & finance", "Culture & other"]
                      if c in set(rel.category)]
    fig, axes = plt.subplots(2, 3, figsize=(10, 6.6), sharex=True, sharey=True)
    for ax, c in zip(axes.flat, cats):
        r = rel[rel.category == c]
        ax.plot([0, 1], [0, 1], color=INK2, lw=1, ls="--", zorder=1)
        ax.errorbar(r.mean_price, r.yes_rate, yerr=[r.yes_rate - r.yes_lo, r.yes_hi - r.yes_rate], fmt="o",
                    color=BLUE, ms=4.5, lw=1.4, capsize=0, zorder=3)
        m = cal["by_horizon"]["24"] if c == "All" else cal["by_category_1d"].get(c)
        if m:
            ax.text(0.03, 0.97, f"{m['markets']:,} markets\nBrier {m['brier'][0]:.3f}\nslope {m['slope'][0]:.2f} "
                    f"[{m['slope'][1]:.2f}, {m['slope'][2]:.2f}]", transform=ax.transAxes, va="top", ha="left",
                    color=INK, fontsize=8, zorder=5,
                    bbox=dict(facecolor="white", edgecolor="none", alpha=0.85, pad=1.5))
        ax.set_title(c)
        ax.set_xlim(-0.02, 1.02)
        ax.set_ylim(-0.03, 1.03)
    for ax in axes[-1]:
        ax.set_xlabel("price one day before resolution")
    for ax in axes[:, 0]:
        ax.set_ylabel("share resolved YES")
    for ax in axes.flat[len(cats):]:
        ax.axis("off")
    fig.suptitle("Calibration one day before resolution (95 % intervals resample events)", x=0.01, ha="left",
                 fontsize=10.5, fontweight="bold", color=INK)
    fig.savefig(FIG / "calibration.png")
    plt.close(fig)


def horizons_fig():
    cal = json.loads((RES / "calibration.json").read_text(encoding="utf-8"))
    rel = pd.read_csv(RES / "reliability_1d.csv")
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(10, 3.6))
    same = cal["same_markets_by_horizon"]
    hs = sorted(same, key=int, reverse=True)   # time runs towards resolution
    x = np.arange(len(hs))
    b = [same[h]["brier"] for h in hs]
    a1.errorbar(x, [v[0] for v in b], yerr=[[v[0] - v[1] for v in b], [v[2] - v[0] for v in b]], fmt="o",
                color=BLUE, ms=6, lw=1.6)
    names = {"6": "6 hours", "24": "1 day", "168": "7 days", "720": "30 days"}
    a1.set_xticks(x, [names.get(h, f"{h} h") for h in hs])
    a1.set_xlim(-0.5, len(hs) - 0.5)
    a1.set_ylabel("Brier score (lower is better)")
    a1.set_title(f"Same {same[hs[0]]['markets']:,} markets at each horizon")
    r = rel[rel.category == "All"]
    w = (r.hi - r.lo).values
    a2.axhline(0, color=INK2, lw=1)
    a2.bar(r.lo + w / 2, 100 * r.gap, width=w * 0.92, color=BLUE, alpha=0.85)
    a2.errorbar(r.lo + w / 2, 100 * r.gap, yerr=[100 * (r.gap - r.gap_lo), 100 * (r.gap_hi - r.gap)], fmt="none",
                ecolor=INK, lw=1)
    a2.set_xlim(0, 1)
    a2.set_xlabel("price one day before resolution")
    a2.set_ylabel("resolved YES minus price (cents per share)")
    a2.set_title("Gap by price bucket, all markets")
    fig.savefig(FIG / "horizons.png")
    plt.close(fig)


def tape_fig():
    tape = json.loads((RES / "tape.json").read_text(encoding="utf-8"))
    sp = pd.read_csv(RES / "spreads.csv")
    sp = sp[(sp.mid >= 0.05) & (sp.mid <= 0.95) & (sp.volume_24h > 0)]
    fig, (a1, a2, a3) = plt.subplots(1, 3, figsize=(12, 3.7))
    a1.scatter(sp.volume_24h, 100 * sp.spread, s=14, color=BLUE, alpha=0.7, edgecolor="white", linewidth=0.5)
    a1.set_xscale("log")
    a1.set_yscale("log")
    a1.set_xlabel("24 h volume (USD)")
    a1.set_ylabel("time-weighted quoted spread (cents)")
    reg = tape["spreads"]["log_spread"]
    a1.set_title(f"Spread vs volume: slope {reg['log_volume_24h'][0]:.2f} (s.e. {reg['log_volume_24h'][1]:.2f})")
    xs = np.logspace(np.log10(sp.volume_24h.min()), np.log10(sp.volume_24h.max()), 50)
    mdays = np.log10(sp.days_to_end[sp.days_to_end > 0].median())
    ys = 10 ** (reg["const"][0] + reg["log_volume_24h"][0] * np.log10(xs) + reg["log_days_to_end"][0] * mdays)
    a1.plot(xs, 100 * ys, color=INK, lw=1.6, ls="--")

    mo = tape["markouts"]["all"]
    qs = tape["quoter"]["skewed"]
    hz = [("at the fill", "maker_spread", "spread"), ("1 s", "mo_1s", "mo_1s"), ("10 s", "mo_10s", "mo_10s"),
          ("60 s", "mo_60s", "mo_60s"), ("300 s", "mo_300s", "mo_300s")]
    x = np.arange(len(hz))
    a2.axhline(0, color=INK2, lw=1)
    for src, keys, col, lab, dx in ((mo, [h[1] for h in hz], BLUE, f"every print ({mo['prints']:,})", -0.06),
                                    (qs, [h[2] for h in hz], ORANGE, f"the quoter's fills ({qs['fills']:,})", 0.06)):
        v = [src.get(k) for k in keys]
        a2.errorbar(x + dx, [z[0] for z in v], yerr=[[z[0] - z[1] for z in v], [z[2] - z[0] for z in v]],
                    fmt="o-", color=col, ms=5, lw=1.6, label=lab)
    a2.set_xticks(x, [h[0] for h in hz])
    a2.set_ylabel("passive side's P&L per share (cents)")
    a2.set_title("Mark-outs from the passive side")
    a2.legend(loc="lower left", fontsize=8)

    q = tape["quoter"]
    names = [("skewed", "inventory skew"), ("no_skew", "no skew")]
    comps = [("spread", "spread\nat the fill"), ("mo_60s", "60 s\nmark-out"), ("pnl_per_share_cents", "P&L, marked\nat the end")]
    width = 0.38
    a3.axhline(0, color=INK2, lw=1)
    for j, (k, lab) in enumerate(names):
        if k not in q or "spread" not in q[k]:
            continue
        v = [q[k].get(c) for c, _ in comps]
        xs_ = np.arange(len(comps)) + (j - 0.5) * width
        a3.bar(xs_, [x_[0] if x_ else np.nan for x_ in v], width=width * 0.94, color=[BLUE, AQUA][j], label=lab)
        a3.errorbar(xs_, [x_[0] if x_ else np.nan for x_ in v],
                    yerr=[[x_[0] - x_[1] if x_ else 0 for x_ in v], [x_[2] - x_[0] if x_ else 0 for x_ in v]],
                    fmt="none", ecolor=INK, lw=1)
    a3.set_xticks(np.arange(len(comps)), [c[1] for c in comps])
    a3.set_ylabel("cents per filled share")
    a3.set_title("One-lot quoter replayed on the tape")
    a3.legend(loc="lower left", fontsize=8)
    fig.savefig(FIG / "tape.png")
    plt.close(fig)


def main():
    FIG.mkdir(parents=True, exist_ok=True)
    if (RES / "calibration.json").exists():
        calibration_fig()
        horizons_fig()
    if (RES / "tape.json").exists():
        tape_fig()


if __name__ == "__main__":
    main()
