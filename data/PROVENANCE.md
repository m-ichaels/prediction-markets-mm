# Data provenance

Every request was spaced at least one second from the previous request to the same host and logged with its HTTP status and the server's Date header. No key, login, or paid source was used. Gamma answers from a cache of up to five minutes (`Cache-Control: public, max-age=300`), so its Date header can be up to five minutes older than the request.

| log | what | host | requests | non-200 | first server date | last server date |
|---|---|---|---|---|---|---|
| `data/resolved/provenance.jsonl` | resolved markets (Gamma events) and price histories (data API v2) | gamma-api.polymarket.com | 969 | 0 | Tue, 29 Dec 2026 01:32:39 GMT | Tue, 29 Dec 2026 01:50:12 GMT |
| `data/resolved/provenance.jsonl` | resolved markets (Gamma events) and price histories (data API v2) | data-api.polymarket.com | 3,000 | 0 | Tue, 29 Dec 2026 01:51:11 GMT | Tue, 29 Dec 2026 02:44:06 GMT |
| `data/raw/tape_20261229/provenance.jsonl` | market selection for the tape (Gamma events) | gamma-api.polymarket.com | 10 | 0 | Tue, 29 Dec 2026 01:11:57 GMT | Tue, 29 Dec 2026 01:15:07 GMT |
| `data/raw/tape_20261229/provenance_resolutions.jsonl` | resolutions of the tape's markets (Gamma markets) | gamma-api.polymarket.com | 18 | 0 | Tue, 29 Dec 2026 03:38:18 GMT | Tue, 29 Dec 2026 03:38:36 GMT |
| `data/raw/kalshi_20261229/provenance.jsonl` | Kalshi Fed decision polls (Kalshi trade API v2) | api.elections.kalshi.com | 3,301 | 0 | Tue, 29 Dec 2026 01:45:29 GMT | Tue, 29 Dec 2026 03:35:23 GMT |

The websocket tape (`wss://ws-subscriptions-clob.polymarket.com/ws/market`) is not committed: 3 hourly gzip files, 165 MB. Its market list, and the requests that chose it, are.

| file | bytes | sha256 |
|---|---|---|
| `data/raw/tape_20261229/20261229T01.tsv.gz` (not committed) | 43,922,899 | `b9ce2558ce4b08d57742dd0ce8fa63f8bd0daeebad41fa91159c819a39bccbf1` |
| `data/raw/tape_20261229/20261229T02.tsv.gz` (not committed) | 66,543,300 | `bc77eeeffb48842ca639a811c12f9235613675eedfba7347673552bc33986a78` |
| `data/raw/tape_20261229/20261229T03.tsv.gz` (not committed) | 54,989,286 | `87a6b3e4a153b5d1be09bf8cdf860402f5dafbcccff0d8035188ffec90ca18af` |
| `data/resolved/markets.csv.gz` | 480,502 | `ba8697460ccfb587be1c300b94115ba39b2cf8ca859b1d19f8fa4d3a439f2581` |
| `data/resolved/histories.jsonl.gz` | 1,104,714 | `833cf37e92a358e5f0c8d94f5d2e24deaa025237a199f083bcd939b571a00b22` |
| `data/resolved/universe_meta.json` | 476 | `557a9a386d657e6ab123574545bfdba21926ede9e524a24b1799ad5ed946927a` |
| `data/resolved/sample_order.csv` | 26,134 | `2f9d4433cffd8a24708c91ab36b616ac324d03389c14cc83d35d09d405b4edfa` |
| `data/raw/tape_20261229/markets.json` | 411,921 | `3289dc1f5da4a4fecf69d2cf2a832692e6c073464d26d3e24ddb8dac039ca87c` |
| `data/raw/kalshi_20261229/polls.jsonl.gz` | 58,944 | `df30c13a24d738bb58cfbcb920098e94f227306a0e66d24cb4bf6e39e0cca8e3` |
| `data/raw/kalshi_20261229/series.json` | 918 | `32f6105e4f207f283676b832021806f5cb1e499a821039c5993598a133d1dd4e` |
