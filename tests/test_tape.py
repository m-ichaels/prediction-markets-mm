import gzip
import json

import numpy as np
import pandas as pd

from pmm.tape import LEVEL, SNAP, TRADE, Book, checks, depth_samples, iter_messages, load, top_series, yes_space_trades


def _write(path, msgs, truncate=False):
    lines = "".join(f"{1000 + i}\t0\t{json.dumps(m)}\n" for i, m in enumerate(msgs)).encode()
    data = gzip.compress(lines)
    path.write_bytes(data[:-12] if truncate else data)


def _book(asset, t, bids, asks):
    return {"event_type": "book", "asset_id": asset, "market": "c", "timestamp": str(t),
            "bids": [{"price": str(p), "size": str(s)} for p, s in bids],
            "asks": [{"price": str(p), "size": str(s)} for p, s in asks]}


def _pc(t, *changes):
    return {"event_type": "price_change", "market": "c", "timestamp": str(t),
            "price_changes": [{"asset_id": a, "price": str(p), "size": str(s), "side": sd,
                               "best_bid": str(bb), "best_ask": str(ba)} for a, p, s, sd, bb, ba in changes]}


def _trade(asset, t, p, s, side, tx):
    return {"event_type": "last_trade_price", "asset_id": asset, "market": "c", "timestamp": str(t), "price": str(p),
            "size": str(s), "side": side, "fee_rate_bps": "0", "transaction_hash": tx}


def test_book_rebuild_and_mirror(tmp_path):
    msgs = [
        _book("Y", 1, [(0.40, 100), (0.39, 50)], [(0.42, 80)]),
        _book("N", 1, [(0.58, 80)], [(0.60, 100), (0.61, 50)]),
        # a NO bid at 0.59 is a YES ask at 0.41: both books change in one message
        _pc(2, ("N", 0.59, 30, "BUY", 0.59, 0.60), ("Y", 0.41, 30, "SELL", 0.40, 0.41)),
        _pc(3, ("Y", 0.40, 0, "BUY", 0.39, 0.41), ("N", 0.60, 0, "SELL", 0.59, 0.61)),
        _trade("N", 4, 0.59, 10, "SELL", "0xa"),
        _trade("N", 4, 0.59, 10, "SELL", "0xa"),   # delivered twice: kept once
    ]
    _write(tmp_path / "a.tsv.gz", msgs)
    tape = load([tmp_path / "a.tsv.gz"])
    ty = top_series(tape.events["Y"])
    assert list(ty.bid) == [0.40, 0.40, 0.39] and list(ty.ask) == [0.42, 0.41, 0.41]
    assert ty.attrs["mismatch"] == 0 and ty.attrs["checked"] == 2
    assert len(tape.trades) == 1
    assert checks(tape, [("Y", "N")])["mirror_mismatch"] == 0
    # a taker selling NO at 0.59 is a taker buying YES at 0.41
    yt = yes_space_trades(tape.trades, "Y", "N")
    assert yt.price.tolist() == [0.41] and yt.side.tolist() == [1]


def test_truncated_file_is_read_up_to_the_cut(tmp_path):
    _write(tmp_path / "b.tsv.gz", [_book("Y", 1, [(0.5, 1)], [(0.6, 1)])] * 50, truncate=True)
    n = sum(1 for _ in iter_messages([tmp_path / "b.tsv.gz"]))
    assert 0 <= n <= 50


def test_times_stay_in_arrival_order_and_never_decrease(tmp_path):
    msgs = [_book("Y", 10, [(0.40, 100)], [(0.42, 80)]),
            _pc(12, ("Y", 0.41, 5, "BUY", 0.41, 0.42)),
            _pc(11, ("Y", 0.41, 0, "BUY", 0.40, 0.42))]   # stamped earlier, arrives later
    _write(tmp_path / "c.tsv.gz", msgs)
    tape = load([tmp_path / "c.tsv.gz"])
    ts = [e[0] for e in tape.events["Y"]]
    assert ts == [10, 12, 12]
    top = top_series(tape.events["Y"])
    assert top.bid.iloc[-1] == 0.40 and top.attrs["mismatch"] == 0


def test_depth_samples():
    ev = [(0, SNAP, ([(0.50, 100), (0.40, 100)], [(0.52, 50), (0.60, 10)])),
          (40_000, LEVEL, (1, 0.50, 0, np.nan, np.nan)),
          (70_000, LEVEL, (1, 0.40, 100, np.nan, np.nan))]
    d = depth_samples(ev, every_ms=30_000, band=0.05)
    first = d.iloc[0]
    assert abs(first.mid - 0.51) < 1e-12
    assert abs(first.depth_bid_usd - 50.0) < 1e-9 and abs(first.depth_ask_usd - 26.0) < 1e-9
    assert d.iloc[1].bid == 0.40


def test_book_depth_counts_levels_in_band():
    bk = Book()
    bk.snap([(0.5, 10), (0.3, 10)], [(0.55, 10)])
    assert bk.best() == (0.5, 0.55)
    b, a = bk.depth(0.45, 0.60)
    assert abs(b - 5.0) < 1e-12 and abs(a - 5.5) < 1e-12
