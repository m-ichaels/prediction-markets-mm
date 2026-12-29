#!/usr/bin/env bash
# Rebuild everything from Polymarket's and Kalshi's public APIs. Every request is spaced at least one second from the
# last to the same host and logged with the server's Date header in the provenance files.
set -euo pipefail
cd "$(dirname "$0")/.."

if [[ "${1:-}" == "--download" ]]; then
  python -m pmm.download universe --start 2025-01-01 --end 2026-12-20     # Gamma: closed events and markets
  python -m pmm.download histories --per-category 600 --max-minutes 55   # data-api v2: price histories
  python -m pmm.record --out data/raw/tape_new --minutes 140 &            # market websocket (pass --tape to use it)
  python -m pmm.kalshi poll --out data/raw/kalshi_new --minutes 110       # Kalshi beside it (pass --kalshi)
  wait
fi

python -m pmm.run calibration      # on the committed price histories
python -m pmm.run tape             # needs the raw tape in data/raw/tape_20261229 (not committed)
python -m pmm.run figures
python -m pmm.report               # README.md from scripts/README.template.md and results/
python -m pmm.provenance           # data/PROVENANCE.md
