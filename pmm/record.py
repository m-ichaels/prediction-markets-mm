"""Record Polymarket's public market websocket for a chosen set of markets.

    python -m pmm.record --out data/raw/tape --minutes 140

Selection (written to <out>/markets.json before recording starts), from Gamma's active events:
  * complete multi-outcome events: neg-risk, not augmented (no placeholder outcomes), every market active and accepting
    orders, 3 to 30 outcomes, ending at least 4 h after the start; the 20 with the most 24 h volume;
  * single markets for the cross-section: from each of the first 1,000 events by 24 h volume, its most traded open
    market, ending at least 4 h after the start; 15 drawn at random (seed 7) from each decile of 24 h volume;
  * sports games: the moneyline market of every game event ending in the next 12 h;
  * the 40 most traded other open markets by 24 h volume, ending at least 30 minutes after the start.
Both outcome tokens of every market are subscribed, because a trade is reported on the token the taker traded.

Output: hourly gzip files of lines `<receive time, ns>\t<connection>\t<raw message>`; nothing is parsed while recording.
"""
from __future__ import annotations

import argparse
import asyncio
import gzip
import json
import random
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .http import GAMMA, Provenance, get_json

WS_URL = "wss://ws-subscriptions-clob.polymarket.com/ws/market"
PER_CONN = 150


def _iso(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None


def _open(m: dict) -> bool:
    return bool(m.get("active")) and not m.get("closed") and bool(m.get("acceptingOrders")) and bool(
        m.get("enableOrderBook")) and bool(m.get("clobTokenIds"))


def _market_row(e: dict, m: dict, group: str) -> dict:
    toks = json.loads(m["clobTokenIds"])
    return {
        "group": group, "event_id": e["id"], "event_title": e.get("title"), "event_slug": e.get("slug"),
        "tags": [t.get("slug") for t in e.get("tags") or []], "neg_risk": bool(e.get("negRisk")),
        "neg_risk_augmented": bool(e.get("negRiskAugmented")), "market_id": m["id"], "condition_id": m["conditionId"],
        "question": m.get("question"), "outcomes": json.loads(m.get("outcomes") or "[]"), "tokens": toks,
        "end_date": m.get("endDate"), "volume_24h": float(m.get("volume24hr") or 0.0),
        "volume": float(m.get("volumeNum") or 0.0), "liquidity": float(m.get("liquidityNum") or 0.0),
        "tick": m.get("orderPriceMinTickSize"), "fee_schedule": m.get("feeSchedule"),
        "fees_enabled": m.get("feesEnabled"), "sports_market_type": m.get("sportsMarketType"),
        "game_start": m.get("gameStartTime"),
    }


def select(now: datetime, prov: Provenance, pages: int = 10, seed: int = 7) -> list[dict]:
    events = []
    for p in range(pages):
        page = get_json(f"{GAMMA}/events", {"active": "true", "closed": "false", "limit": 100, "offset": 100 * p,
                                            "order": "volume24hr", "ascending": "false"}, prov)
        if not page:
            break
        events.extend(page)
    soon = now + timedelta(hours=4)
    rows: list[dict] = []
    seen: set[str] = set()

    # complete neg-risk events
    nr = []
    for e in events:
        ms = e.get("markets") or []
        if not e.get("negRisk") or e.get("negRiskAugmented") or not 3 <= len(ms) <= 30:
            continue
        if not all(_open(m) for m in ms):
            continue
        ends = [_iso(m.get("endDate")) for m in ms]
        if any(t is None or t < soon for t in ends):
            continue
        nr.append(e)
    nr.sort(key=lambda e: -float(e.get("volume24hr") or 0.0))
    for e in nr[:20]:
        for m in e["markets"]:
            rows.append(_market_row(e, m, "negrisk_event"))
            seen.add(m["conditionId"])

    # sports games ending in the next 12 h: the moneyline market
    for e in events:
        tags = {t.get("slug") for t in e.get("tags") or []}
        end = _iso(e.get("endDate"))
        if "games" not in tags or end is None or not now < end < now + timedelta(hours=12):
            continue
        for m in e.get("markets") or []:
            if m.get("sportsMarketType") == "moneyline" and _open(m) and m["conditionId"] not in seen:
                rows.append(_market_row(e, m, "sports_game"))
                seen.add(m["conditionId"])
                break

    # the most traded open markets (for trade flow), ending at least 30 minutes after the start
    top = []
    for e in events:
        for m in e.get("markets") or []:
            end = _iso(m.get("endDate"))
            if _open(m) and m["conditionId"] not in seen and end is not None and end > now + timedelta(minutes=30):
                top.append((float(m.get("volume24hr") or 0.0), e, m))
    top.sort(key=lambda x: -x[0])
    for v, e, m in top[:40]:
        rows.append(_market_row(e, m, "top_volume"))
        seen.add(m["conditionId"])

    # cross-section: one market per event, stratified by 24 h volume
    cand = []
    for e in events:
        ms = [m for m in e.get("markets") or [] if _open(m) and m["conditionId"] not in seen]
        ms = [m for m in ms if (_iso(m.get("endDate")) or now) >= soon]
        if not ms:
            continue
        m = max(ms, key=lambda m: float(m.get("volume24hr") or 0.0))
        cand.append((float(m.get("volume24hr") or 0.0), e, m))
    cand.sort(key=lambda x: x[0])
    rng = random.Random(seed)
    n = len(cand)
    for d in range(10):
        chunk = cand[d * n // 10:(d + 1) * n // 10]
        for v, e, m in rng.sample(chunk, min(15, len(chunk))):
            rows.append(_market_row(e, m, "cross_section"))
            seen.add(m["conditionId"])
    return rows


async def _conn(i: int, tokens: list[str], queue: asyncio.Queue, stop_at: float):
    from websockets.asyncio.client import connect

    while time.monotonic() < stop_at:
        try:
            async with connect(WS_URL, max_size=2 ** 26, open_timeout=20, ping_interval=20) as ws:
                await ws.send(json.dumps({"assets_ids": tokens, "type": "market", "custom_feature_enabled": True}))
                await queue.put((time.time_ns(), i, json.dumps({"meta": "subscribe", "tokens": tokens})))

                async def heartbeat():
                    while True:
                        await asyncio.sleep(10)
                        await ws.send("PING")

                hb = asyncio.create_task(heartbeat())
                try:
                    while time.monotonic() < stop_at:
                        try:
                            raw = await asyncio.wait_for(ws.recv(), timeout=max(1.0, stop_at - time.monotonic()))
                        except asyncio.TimeoutError:
                            break
                        if raw == "PONG":
                            continue
                        await queue.put((time.time_ns(), i, raw if isinstance(raw, str) else raw.decode()))
                finally:
                    hb.cancel()
        except Exception as e:  # disconnect: note it and reconnect (fresh snapshots on resubscribe)
            await queue.put((time.time_ns(), i, json.dumps({"meta": "disconnect", "error": repr(e)[:200]})))
            await asyncio.sleep(3)


async def _writer(out: Path, queue: asyncio.Queue, stop_at: float):
    fh, hour = None, None
    n = 0
    while time.monotonic() < stop_at + 5 or not queue.empty():
        try:
            rx, i, raw = await asyncio.wait_for(queue.get(), timeout=1.0)
        except asyncio.TimeoutError:
            continue
        h = datetime.fromtimestamp(rx / 1e9, tz=timezone.utc).strftime("%Y%m%dT%H")
        if h != hour:
            if fh:
                fh.close()
            fh, hour = gzip.open(out / f"{h}.tsv.gz", "at", encoding="utf-8"), h
        fh.write(f"{rx}\t{i}\t{raw.replace(chr(10), ' ')}\n")
        n += 1
        if n % 5000 == 0:
            fh.flush()
    if fh:
        fh.close()


async def _record(tokens: list[str], out: Path, minutes: float):
    stop_at = time.monotonic() + 60 * minutes
    queue: asyncio.Queue = asyncio.Queue()
    chunks = [tokens[k:k + PER_CONN] for k in range(0, len(tokens), PER_CONN)]
    tasks = []
    for i, ch in enumerate(chunks):
        tasks.append(asyncio.create_task(_conn(i, ch, queue, stop_at)))
        await asyncio.sleep(1.5)  # stagger connections to the host
    w = asyncio.create_task(_writer(out, queue, stop_at))
    await asyncio.gather(*tasks)
    await w


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="data/raw/tape")
    ap.add_argument("--minutes", type=float, default=140)
    ap.add_argument("--cpu", type=int, default=2)
    a = ap.parse_args(argv)
    try:
        import psutil
        psutil.Process().cpu_affinity([a.cpu])
    except Exception:
        pass
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    prov = Provenance(out / "provenance.jsonl")
    now = datetime.now(timezone.utc)
    rows = select(now, prov)
    meta = {"selected_at_utc": now.isoformat(), "minutes": a.minutes, "ws_url": WS_URL, "markets": rows}
    (out / "markets.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    tokens = [t for r in rows for t in r["tokens"]]
    print(f"{len(rows)} markets, {len(tokens)} tokens", flush=True)
    asyncio.run(_record(tokens, out, a.minutes))
    print("done", flush=True)


if __name__ == "__main__":
    main()
