"""Polite HTTP for Polymarket's public APIs: at least one second between requests to a host, retries on 429 and 5xx,
and a provenance log of every request (URL, status, the server's Date header, bytes)."""
from __future__ import annotations

import json
import time
from pathlib import Path
from urllib.parse import urlencode, urlsplit

import requests

GAMMA = "https://gamma-api.polymarket.com"
DATA = "https://data-api.polymarket.com"
CLOB = "https://clob.polymarket.com"

_last: dict[str, float] = {}
_session = requests.Session()
_session.headers.update({"User-Agent": "prediction-markets-mm research client", "Accept-Encoding": "gzip"})


class Provenance:
    """Appends one JSON line per request to a log file."""

    def __init__(self, path: Path | None):
        self.path = Path(path) if path else None
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)

    def write(self, rec: dict) -> None:
        if self.path:
            with open(self.path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec) + "\n")


def get_json(url: str, params: dict | None = None, prov: Provenance | None = None, min_gap: float = 1.05,
             tries: int = 5, timeout: float = 30.0):
    """GET a JSON document, waiting until `min_gap` seconds have passed since the last request to the same host."""
    host = urlsplit(url).netloc
    full = url + ("?" + urlencode(params, doseq=True) if params else "")
    for attempt in range(tries):
        wait = _last.get(host, 0.0) + min_gap - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _last[host] = time.monotonic()
        try:
            r = _session.get(full, timeout=timeout)
        except requests.RequestException as e:  # network error: back off and retry
            if prov:
                prov.write({"url": full, "error": type(e).__name__, "attempt": attempt})
            time.sleep(2.0 * (attempt + 1))
            continue
        if prov:
            prov.write({"url": full, "status": r.status_code, "date": r.headers.get("Date"), "age": r.headers.get("Age"),
                        "bytes": len(r.content), "attempt": attempt})
        if r.status_code == 429 or r.status_code >= 500:
            time.sleep(float(r.headers.get("Retry-After", 2.0 * (attempt + 1))))
            continue
        r.raise_for_status()
        return r.json()
    raise RuntimeError(f"giving up on {full}")
