"""Summarise where every committed data file came from: data/PROVENANCE.md, from the request logs.

    python -m pmm.provenance
"""
from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from pathlib import Path
from urllib.parse import urlsplit

LOGS = {
    "data/resolved/provenance.jsonl": "resolved markets (Gamma events) and price histories (data API v2)",
    "data/raw/tape_20261229/provenance.jsonl": "market selection for the tape (Gamma events)",
    "data/raw/tape_20261229/provenance_resolutions.jsonl": "resolutions of the tape's markets (Gamma markets)",
    "data/raw/kalshi_20261229/provenance.jsonl": "Kalshi Fed decision polls (Kalshi trade API v2)",
}
FILES = ["data/resolved/markets.csv.gz", "data/resolved/histories.jsonl.gz", "data/resolved/universe_meta.json",
         "data/resolved/sample_order.csv", "data/raw/tape_20261229/markets.json",
         "data/raw/kalshi_20261229/polls.jsonl.gz", "data/raw/kalshi_20261229/series.json"]


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    lines = ["# Data provenance", "",
             "Every request was spaced at least one second from the previous request to the same host and logged with "
             "its HTTP status and the server's Date header. No key, login, or paid source was used. Gamma answers from a "
             "cache of up to five minutes (`Cache-Control: public, max-age=300`), so its Date header can be up to five "
             "minutes older than the request.", "",
             "| log | what | host | requests | non-200 | first server date | last server date |", "|---|---|---|---|---|---|---|"]
    for log, what in LOGS.items():
        p = Path(log)
        if not p.exists():
            continue
        per = defaultdict(lambda: {"n": 0, "bad": 0, "first": None, "last": None})
        for line in p.read_text(encoding="utf-8").splitlines():
            r = json.loads(line)
            h = urlsplit(r["url"]).netloc
            d = per[h]
            d["n"] += 1
            d["bad"] += r.get("status") != 200
            if r.get("date"):
                d["first"] = d["first"] or r["date"]
                d["last"] = r["date"]
        for h, d in per.items():
            lines.append(f"| `{log}` | {what} | {h} | {d['n']:,} | {d['bad']:,} | {d['first']} | {d['last']} |")
    tape = sorted(Path("data/raw/tape_20261229").glob("*.tsv.gz"))
    size = sum(p.stat().st_size for p in tape) / 1e6
    lines += ["", f"The websocket tape (`wss://ws-subscriptions-clob.polymarket.com/ws/market`) is not committed: "
              f"{len(tape)} hourly gzip files, {size:,.0f} MB. Its market list, and the requests that chose it, are.", "",
              "| file | bytes | sha256 |", "|---|---|---|"]
    for p in tape:
        lines.append(f"| `{p.as_posix()}` (not committed) | {p.stat().st_size:,} | `{sha256(p)}` |")
    for f in FILES:
        p = Path(f)
        if p.exists():
            lines.append(f"| `{f}` | {p.stat().st_size:,} | `{sha256(p)}` |")
    Path("data/PROVENANCE.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("data/PROVENANCE.md written")


if __name__ == "__main__":
    main()
