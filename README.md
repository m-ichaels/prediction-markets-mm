# prediction-markets-mm

Calibration, microstructure, and passive quoting on Polymarket, from its free public APIs, in a Python package (`pmm`): 2,796 resolved markets from 2025-01-01 to 2026-12-20 scored against their outcomes, and 2.3 hours of 354 live order books (2,220,753 websocket messages, 2026-12-29 01:17 to 03:37 UTC) replayed for spreads, sum-to-one violations, mark-outs, a one-lot quoter, and a cross-venue check against Kalshi.

The question: how well do prediction-market prices forecast outcomes, by category and by time to resolution; are multi-outcome and cross-venue prices coherent after fees; and what does a passive quoter earn once adverse selection is charged?

## Results

- **Prices are calibrated, with no favourite-longshot bias.** One day before resolution, over 2,403 markets in 2,154 events, the calibration slope is 0.92 [0.84, 1.02], where 1 is calibrated, and 0.96 [0.87, 1.08] without prices under 2c or over 98c. Outcomes priced under 10c resolved YES 2.2 % of the time against an average price of 1.8c, a gap of 0.39 [-0.33, 1.16]c a share: no bias either way.
- **Accuracy rises as resolution nears.** On the same 557 markets, the Brier score falls from 0.098 at 30 days to 0.065 at 7 days, 0.055 at 1 day, and 0.042 at 6 hours. Across all 2,735 markets priced six hours out, prices are slightly too extreme (slope 0.89 [0.82, 0.97]).
- **Sports prices are the least accurate and too confident.** One day out, sports markets score a Brier of 0.208 [0.191, 0.225] against 0.069 [0.055, 0.084] for politics, partly because most games are close to coin flips, and their slope of 0.73 [0.57, 0.94] is below 1: prices a day out are more extreme than the results bear out, the reverse of the favourite-longshot bias. Soccer alone (208 markets) has a slope of 0.65 [0.45, 0.92]; every other category's interval contains 1.
- **Spreads narrow with volume.** Across the 163 recorded markets priced between 5c and 95c, a tenfold rise in 24-hour volume narrows the time-weighted quoted spread by 38 % (log-log slope -0.21, s.e. 0.06) and multiplies the depth within 5c of the mid by 7.5 (slope 0.88, s.e. 0.19). Spreads also widen as resolution nears: a tenfold shorter time to resolution widens them by 19 % (slope -0.07, s.e. 0.03). Median spreads are 2.9c, 2.0c, and 1.0c from the least to the most traded third.
- **Multi-outcome books are coherent after fees almost all the time.** In 20 complete events, the YES asks summed to 1.060 on average, and the bids to 0.954 in the 13 where every outcome had one. Buying every outcome for less than 1 after fees was possible 0.82 % of the time, in 23 episodes in 3 of the events (median 24 s, longest 302 s), worth at most $1.40 at the sizes shown; buying every NO for less than it pays never cleared the fees (0 episodes).
- **Kalshi and Polymarket price the same Fed decisions about a cent apart.** Of 15 outcomes polled 1,100 times each, the 10 quoted on both sides of both venues have mids 1.30c apart on average. Buying YES on Polymarket and NO on Kalshi cleared both venues' taker fees in 20.0 % of polls, all on 3 outcomes whose gap held on every poll, by at most 0.22c a contract and $217.70 at the size shown: at most 2.7 % a year on the capital tied up until the meeting. The reverse trade never cleared its fees (0 polls).
- **The back of the queue is adversely selected.** Over 6,734 prints, the passive side earns 0.50 [0.39, 0.58]c a share against the mid before the print and still has 0.21 [-0.14, 0.42]c after 60 s: on average, resting orders are not picked off. A one-lot quoter at the back of the queue is filled only when a print clears its level, and those prints move the price: over 959 fills in 69 markets it captured 0.48 [0.30, 0.71]c a share at the fill but was at -0.30 [-0.54, -0.13]c after 1 s and -0.41 [-0.68, -0.21]c after 60 s, and made -0.47 [-0.91, -0.10]c a share in all (-136.69 USD). Without the inventory skew it made -0.95 [-2.44, 0.07]c a share.

One day before resolution, by category (95 % intervals resample events):

| category | markets | events | Brier | log loss | calibration slope | outcomes under 10c | resolved YES minus price under 10c (cents) |
|---|---|---|---|---|---|---|---|
| Sports | 464 | 459 | 0.208 [0.191, 0.225] | 0.595 [0.553, 0.636] | 0.73 [0.57, 0.94] | 63 | 3.0 [-2.1, 8.9] |
| Politics | 546 | 481 | 0.069 [0.055, 0.084] | 0.227 [0.181, 0.275] | 1.08 [0.88, 1.43] | 380 | 0.3 [-0.9, 1.8] |
| Crypto | 317 | 310 | 0.108 [0.088, 0.128] | 0.322 [0.265, 0.384] | 0.86 [0.71, 1.12] | 196 | 1.1 [-1.0, 3.5] |
| Economics & finance | 549 | 408 | 0.066 [0.052, 0.081] | 0.211 [0.169, 0.258] | 0.94 [0.80, 1.18] | 411 | -0.1 [-1.1, 1.1] |
| Culture & other | 527 | 496 | 0.087 [0.072, 0.103] | 0.284 [0.234, 0.339] | 0.99 [0.78, 1.34] | 323 | 0.2 [-1.2, 2.0] |
| **All** | **2,403** | **2,154** | **0.104 [0.097, 0.112]** | **0.319 [0.298, 0.342]** | **0.92 [0.84, 1.02]** | **1,373** | **0.4 [-0.3, 1.2]** |

![Calibration one day before resolution](results/figures/calibration.png)
![Brier score by horizon and the gap by price bucket](results/figures/horizons.png)
![Spreads, mark-outs, and the quoter on the tape](results/figures/tape.png)

All numbers are in `results/calibration.json` and `results/tape.json`; the tables behind them are the CSV files in `results/`.

## How it works

- **Resolved markets.** Gamma's `/events` lists every closed event. The universe is every event ending between 2025-01-01 and 2026-12-20 with at least $100,000 of volume, and in it every binary market with at least $10,000 that resolved cleanly to one outcome: 86,496 events and 266,852 markets. The category comes from the event's tags, in the order sports, crypto, economics and finance, politics, then everything else. A random sample of up to 600 markets per category, at most two per event, gets its full price history from the data API, one request each: 12-hour points before July 2026 and 3-hour points after. Each point is the price at its timestamp (checked on a live market against its one-minute series), so nothing after a cut-off is used.
- **Scores.** The price at horizon h is the last point at least h before the earlier of the market's close and its scheduled end, and no more than a day old. Brier score and log loss are against the first outcome; reliability is by price bucket; the calibration slope is the logistic regression of the outcome on the price's log-odds, where 1 is calibrated and above 1 means longshots are overpriced and favourites underpriced. Every interval resamples whole events, because the markets of one event resolve together.
- **Recording.** `pmm.record` picks markets from Gamma's active events and subscribes to the CLOB's public market websocket: 157 markets making up 20 complete multi-outcome events (every outcome listed and trading), 150 markets drawn across the deciles of 24-hour volume, the 40 most traded other markets, and 7 games. It records both tokens of every market, 708 in all, over five connections; one of them dropped twice (the server shutting down at 02:52 UTC and a lost connection at 03:32), and each time it resubscribed and had fresh snapshots within 3.2 seconds.
- **Books.** Each token's book is rebuilt from snapshots and level changes in arrival order. The rebuilt best bid and ask differ from the feed's own on 2 of 4,003,030 checks, and the YES and NO books mirror each other at all 2,170,372 one-second samples (0 mismatches). So the YES book holds the whole market, and a NO print at q is a YES print at 1 − q with the side reversed.
- **Sum-to-one.** In a complete multi-outcome event, whose listed outcomes cover every result, exactly one outcome pays 1. Buying every YES at the asks is riskless when they sum below 1; buying every NO, the mirror of selling every YES at the bids, is riskless when the bids sum above 1. Edges are net of each leg's taker fee, rate × p(1 − p) from the market's fee schedule, and an episode is a stretch over which the edge stays positive.
- **Mark-outs.** Every print is seen from the passive side: the half-spread earned against the mid before it, and the P&L against the mid 1, 10, 60, and 300 seconds later, in cents per share, weighted by size, with intervals that resample markets. Prints after a spread wider than 10c are left out, because the mid means little there.
- **Quoter.** One lot of 100 shares a side at the best bid and ask of the YES book, moved one tick per lot of inventory (a long quoter steps its bid back and improves its offer), never crossing the book and capped at five lots. A new or moved quote takes 500 ms to go live and joins the back of the queue, and a cancel takes 500 ms to land, so a stale quote can still be hit; the recorded prints fill a quote once the queue ahead of it has traded. Makers pay no fee on Polymarket; liquidity rewards and maker rebates are not counted. The same replay without the skew is the comparison.
- **Kalshi.** Kalshi's public REST API, polled every 6 seconds beside the tape, gives the top of book of the January, March, and April 2027 Fed decisions, five outcomes each, which the tape also holds on Polymarket. Buying YES on one venue and NO on the other pays exactly 1 at resolution, so one venue's bid less the other's ask is a riskless edge before fees; the net edge deducts Kalshi's taker fee for the series, 0.07 × P(1 − P), and Polymarket's.

## Tests

`python -m pytest` runs 27 tests on synthetic data with known answers: a calibrated forecaster has a slope of 1 and gaps whose intervals cover zero, a planted favourite-longshot bias of slope 1.5 is recovered, the event-clustered bootstrap widens intervals as it should, and a price history never leaks a point after its cut-off. Books are rebuilt from hand-written feed messages, including a NO order mirrored into the YES book, a print delivered twice, and a message stamped out of order; the quoter's queue position, cancellations ahead of it, the latency of new quotes and of cancels, inventory skew, cap, and post-only rule each have a case with the fill worked out by hand; and the sum-to-one and cross-venue edges are checked with and without fees. `.github/workflows/tests.yml` runs the tests and the calibration on every push.

## Limitations

- The tape is one recording of 2.3 hours, on a holiday-week night in London and evening in the US, with 6,761 prints, so its results may not hold in busier hours. Only 2 of its markets had resolved when it was analysed, too few to mark the fills to resolution.
- The quoter is a replay. Its orders are not in the recorded book, nobody reacts to them, and cancellations at its price are assumed to come from ahead of it, which flatters its place in the queue.
- Price histories before July 2026 are 12-hour points, so the one-day price was set between 24 and 36 hours before resolution. The series is the price Polymarket charts, not an executable quote, so a gap in the calibration table is an edge before the spread and the taker fee.
- The universe is events with at least $100,000 of volume, sampled up to 600 markets per category; small markets may be priced worse. Categories come from Polymarket's tags.
- Fees are the schedules in force in December 2026, read from each market's fee schedule when the tape began; the calibration gaps are before any fee.
- The sum-to-one trade is riskless only if an event's listed outcomes cover every result, which rests on each event's rules; and like the cross-venue trade it ties up capital until resolution.
- A cross-venue trade needs an account and capital on each venue, which serve different jurisdictions, and the two contracts are separate legal agreements that settle on the same FOMC statement.

## Run

```
pip install -e .[test]
python -m pytest
python -m pmm.run calibration          # on the committed price histories
python -m pmm.run tape                 # needs the raw tape (not committed)
python -m pmm.run figures
python -m pmm.report                   # this README, from scripts/README.template.md and results/
python -m pmm.provenance               # data/PROVENANCE.md: requests, server dates, and file hashes
```

`scripts/run_all.sh --download` rebuilds the data from the APIs: the market universe (about 25 minutes), the price histories (about 55 minutes at one request a second), a new 140-minute tape, and the Kalshi polls beside it.
