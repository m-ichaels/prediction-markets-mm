"""Download resolved Polymarket markets and their price histories, recording provenance.

    python -m pmm.download universe   --start 2025-01-01 --end 2026-12-20      # Gamma: closed events and markets
    python -m pmm.download histories  --per-category 600 --max-minutes 55      # data-api v2: one price history per market

Universe: every closed event ending in the window with at least $100,000 of volume (Gamma `/events`, in 4-day windows), and
within it every binary market with at least $10,000 of volume that resolved cleanly to one outcome (`outcomePrices`
of ["1","0"] or ["0","1"]). Each market keeps its event id (for clustered intervals), the event's tags (for the
category), the close time and the first outcome's token.

Histories: a random sample, stratified by category (at most `per_category` markets each, at most two markets per event),
downloaded in random order so that a run stopped early still leaves a random sample. One request per market:
`/v2/prices-history?token_id=<first outcome>&interval=max&bucket_seconds=10800` (3-hour points from July 2026, 12-hour
points before). Every request goes to `provenance.jsonl` with its HTTP status and the server's Date header.
"""
from __future__ import annotations

import argparse
import gzip
import json
import random
import time
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from .http import DATA, GAMMA, Provenance, get_json

CATEGORIES = ["Sports", "Crypto", "Economics & finance", "Politics", "Culture & other"]
_SPORTS = {"sports", "games", "nba", "nfl", "nhl", "mlb", "soccer", "basketball", "football", "hockey", "baseball",
           "tennis", "cfb", "cbb", "ufc", "mma", "boxing", "golf", "f1", "formula1", "cricket", "esports", "epl",
           "premier-league", "champions-league", "la-liga", "serie-a", "bundesliga", "ligue-1", "mls", "wnba", "nascar"}
_CRYPTO = {"crypto", "crypto-prices", "bitcoin", "ethereum", "solana", "xrp", "ripple", "doge", "memecoins",
           "crypto-culture", "stablecoins", "airdrops", "token-sales"}
_ECON = {"economy", "economics", "finance", "fed", "fomc", "fed-rates", "inflation", "cpi", "jobs-report", "gdp",
         "stocks", "business", "earnings", "ipos", "interest-rates", "commodities", "recession", "tariffs", "equities"}
_POL = {"politics", "elections", "geopolitics", "us-presidential-election", "global-elections", "world", "trump",
        "congress", "us-politics", "midterms", "senate", "house", "governor", "uk-election", "world-elections"}


def category(tags) -> str:
    """Map an event's tag slugs to one category, in the priority order of CATEGORIES."""
    s = {str(t).lower() for t in tags or []}
    if s & _SPORTS:
        return "Sports"
    if s & _CRYPTO:
        return "Crypto"
    if s & _ECON:
        return "Economics & finance"
    if s & _POL:
        return "Politics"
    return "Culture & other"


def winner(outcome_prices) -> int | None:
    """Index of the winning outcome of a cleanly resolved binary market, else None."""
    try:
        p = [float(x) for x in json.loads(outcome_prices)] if isinstance(outcome_prices, str) else list(outcome_prices)
    except (TypeError, ValueError):
        return None
    if len(p) != 2:
        return None
    if p[0] == 1.0 and p[1] == 0.0:
        return 0
    if p[0] == 0.0 and p[1] == 1.0:
        return 1
    return None


def _ts(s) -> float | None:
    if not s:
        return None
    s = str(s).replace("Z", "+00:00").replace(" ", "T")
    if s.endswith("+00"):
        s += ":00"
    try:
        d = datetime.fromisoformat(s)
    except ValueError:
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.timestamp()


def market_rows(e: dict, min_volume: float) -> list[dict]:
    out = []
    tags = [t.get("slug") for t in e.get("tags") or []]
    for m in e.get("markets") or []:
        w = winner(m.get("outcomePrices"))
        vol = float(m.get("volumeNum") or m.get("volume") or 0.0)
        if w is None or vol < min_volume or not m.get("clobTokenIds"):
            continue
        toks = json.loads(m["clobTokenIds"])
        outs = json.loads(m.get("outcomes") or "[]")
        if len(toks) != 2 or len(outs) != 2:
            continue
        out.append({
            "event_id": str(e["id"]), "event_title": e.get("title"), "tags": "|".join(t for t in tags if t),
            "category": category(tags), "neg_risk": bool(e.get("negRisk")), "market_id": str(m["id"]),
            "condition_id": m.get("conditionId"), "question": m.get("question"), "outcome0": outs[0],
            "token0": toks[0], "winner": w, "y0": 1 - w, "volume": vol,
            "start_ts": _ts(m.get("startDate")) or _ts(m.get("createdAt")),
            "end_ts": _ts(m.get("endDate")), "close_ts": _ts(m.get("closedTime")),
            "uma_status": m.get("umaResolutionStatus"), "fee_type": m.get("feeType"),
            "sports_market_type": m.get("sportsMarketType"),
        })
    return out


MAX_OFFSET = 1900  # Gamma refuses offsets above 2,000 (HTTP 422)


def _window(a, b, min_event_volume, prov):
    """All closed events ending in [a, b]; a window too large for offset paging is split in two."""
    events, offset = [], 0
    while True:
        page = get_json(f"{GAMMA}/events", {
            "closed": "true", "limit": 100, "offset": offset, "order": "endDate", "ascending": "true",
            "end_date_min": a.strftime("%Y-%m-%dT%H:%M:%SZ"), "end_date_max": b.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "volume_min": min_event_volume}, prov)
        events.extend(page or [])
        if not page or len(page) < 100:
            return events
        offset += 100
        if offset > MAX_OFFSET:
            mid = a + (b - a) / 2
            return _window(a, mid, min_event_volume, prov) + _window(mid, b, min_event_volume, prov)


def universe(out: Path, start: str, end: str, min_event_volume: float, min_volume: float) -> pd.DataFrame:
    """Closed events window by window (4 days on endDate), checkpointed so that a stopped run resumes."""
    prov = Provenance(out / "provenance.jsonl")
    edges = pd.date_range(start, end, freq="4D", tz="UTC").tolist()
    if edges[-1] < pd.Timestamp(end, tz="UTC"):
        edges.append(pd.Timestamp(end, tz="UTC"))
    parts = out / "universe_parts.jsonl"
    done = set()
    if parts.exists():
        for line in parts.read_text(encoding="utf-8").splitlines():
            done.add(json.loads(line)["window"])
    for a, b in zip(edges[:-1], edges[1:]):
        key = f"{a:%Y-%m-%d}/{b:%Y-%m-%d}"
        if key in done:
            continue
        evs = _window(a, b, min_event_volume, prov)
        rows = [r for e in evs for r in market_rows(e, min_volume)]
        with open(parts, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"window": key, "event_ids": [str(e["id"]) for e in evs], "rows": rows}) + "\n")
        print(f"{key}: {len(evs)} events, {len(rows)} markets", flush=True)
    rows, seen = [], set()
    for line in parts.read_text(encoding="utf-8").splitlines():
        rec = json.loads(line)
        seen.update(rec["event_ids"])
        rows.extend(rec["rows"])
    n_events = len(seen)
    df = pd.DataFrame(rows).drop_duplicates("market_id")
    df.to_csv(out / "universe.csv.gz", index=False)
    meta = {"downloaded_utc": datetime.now(timezone.utc).isoformat(), "start": start, "end": end,
            "min_event_volume": min_event_volume, "min_market_volume": min_volume, "events": n_events,
            "markets": int(len(df)), "by_category": {k: int(n) for k, n in df.groupby("category").size().items()},
            "source": f"{GAMMA}/events (closed=true, 4-day windows on endDate)"}
    (out / "universe_meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    return df


def sample(df: pd.DataFrame, per_category: int, per_event: int, seed: int) -> pd.DataFrame:
    """Random markets per category with at most `per_event` per event, in random download order."""
    rng = random.Random(seed)
    parts = []
    for cat, g in df.groupby("category"):
        idx = list(g.index)
        rng.shuffle(idx)
        taken, per = [], {}
        for i in idx:
            ev = g.at[i, "event_id"]
            if per.get(ev, 0) >= per_event:
                continue
            per[ev] = per.get(ev, 0) + 1
            taken.append(i)
            if len(taken) >= per_category:
                break
        parts.append(df.loc[taken])
    s = pd.concat(parts)
    order = list(s.index)
    rng.shuffle(order)
    return s.loc[order]


def histories(out: Path, per_category: int, per_event: int, seed: int, max_minutes: float) -> int:
    prov = Provenance(out / "provenance.jsonl")
    df = pd.read_csv(out / "universe.csv.gz", dtype={"event_id": str, "market_id": str, "token0": str})
    s = sample(df, per_category, per_event, seed)
    s[["market_id"]].to_csv(out / "sample_order.csv", index=False)
    path = out / "histories.jsonl.gz"
    done = set()
    if path.exists():
        with gzip.open(path, "rt", encoding="utf-8") as fh:
            for line in fh:
                try:
                    done.add(json.loads(line)["market_id"])
                except (ValueError, KeyError):
                    continue
    t0 = time.monotonic()
    n = 0
    with gzip.open(path, "at", encoding="utf-8") as fh:
        for _, r in s.iterrows():
            if r["market_id"] in done:
                continue
            if time.monotonic() - t0 > 60 * max_minutes:
                break
            d = get_json(f"{DATA}/v2/prices-history",
                         {"token_id": r["token0"], "interval": "max", "bucket_seconds": 10800}, prov)
            pts = [(int(x["timestamp"]), float(x["price"])) for x in (d or {}).get("data") or []]
            fh.write(json.dumps({"market_id": r["market_id"], "token0": r["token0"], "points": pts}) + "\n")
            n += 1
            if n % 100 == 0:
                fh.flush()
                print(f"{n} histories, {time.monotonic() - t0:.0f} s", flush=True)
    # the sampled markets that have a history, for the analysis (the full universe file is not committed)
    got = set()
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        for line in fh:
            try:
                got.add(json.loads(line)["market_id"])
            except (ValueError, KeyError):
                continue
    df[df.market_id.isin(got)].to_csv(out / "markets.csv.gz", index=False, compression={"method": "gzip", "mtime": 0})
    meta_path = out / "universe_meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    meta["by_category"] = {k: int(v) for k, v in df.groupby("category").size().items()}
    meta["sampled_markets"] = len(got)
    meta_path.write_text(json.dumps(meta, indent=1), encoding="utf-8")
    return n


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=["universe", "histories"])
    ap.add_argument("--out", default="data/resolved")
    ap.add_argument("--start", default="2025-01-01")
    ap.add_argument("--end", default="2026-12-20")
    ap.add_argument("--min-event-volume", type=float, default=100000)
    ap.add_argument("--min-volume", type=float, default=10000)
    ap.add_argument("--per-category", type=int, default=600)
    ap.add_argument("--per-event", type=int, default=2)
    ap.add_argument("--seed", type=int, default=11)
    ap.add_argument("--max-minutes", type=float, default=55)
    ap.add_argument("--cpu", type=int, default=2)
    a = ap.parse_args(argv)
    try:
        import psutil
        psutil.Process().cpu_affinity([a.cpu])
    except Exception:
        pass
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    if a.what == "universe":
        df = universe(out, a.start, a.end, a.min_event_volume, a.min_volume)
        print(df.groupby("category").size().to_string())
    else:
        print(histories(out, a.per_category, a.per_event, a.seed, a.max_minutes), "histories downloaded")


if __name__ == "__main__":
    main()
