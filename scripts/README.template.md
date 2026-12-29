# prediction-markets-mm

Calibration, microstructure, and passive quoting on Polymarket, from its free public APIs, in a Python package (`pmm`): {cal_markets} resolved markets from {uni_start} to {uni_end} scored against their outcomes, and {tape_hours} hours of {tape_markets} live order books ({tape_messages} websocket messages, {tape_start} to {tape_end} UTC) replayed for spreads, sum-to-one violations, mark-outs, a one-lot quoter, and a cross-venue check against Kalshi.

The question: how well do prediction-market prices forecast outcomes, by category and by time to resolution; are multi-outcome and cross-venue prices coherent after fees; and what does a passive quoter earn once adverse selection is charged?

## Results

- **Prices are calibrated, with no favourite-longshot bias.** One day before resolution, over {h24_markets} markets in {h24_events} events, the calibration slope is {h24_slope}, where 1 is calibrated, and {h24_slope_mid} without prices under 2c or over 98c. Outcomes priced under 10c resolved YES {ls_rate} % of the time against an average price of {ls_price}c, a gap of {ls_gap}c a share: no bias either way.
- **Accuracy rises as resolution nears.** On the same {same24_markets} markets, the Brier score falls from {same720_brier_pt} at 30 days to {same168_brier_pt} at 7 days, {same24_brier_pt} at 1 day, and {same6_brier_pt} at 6 hours. Across all {h6_markets} markets priced six hours out, prices are slightly too extreme (slope {h6_slope}).
- **Sports prices are the least accurate and too confident.** One day out, sports markets score a Brier of {sports_brier} against {politics_brier} for politics, partly because most games are close to coin flips, and their slope of {sports_slope} is below 1: prices a day out are more extreme than the results bear out, the reverse of the favourite-longshot bias. Soccer alone ({sport_soccer_markets} markets) has a slope of {sport_soccer_slope}; every other category's interval contains 1.
- **Spreads narrow with volume.** Across the {sp_reg_markets} recorded markets priced between 5c and 95c, a tenfold rise in 24-hour volume narrows the time-weighted quoted spread by {sp_ten_x} % (log-log slope {sp_vol_b}, s.e. {sp_vol_se}) and multiplies the depth within 5c of the mid by {dp_ten_x} (slope {dp_vol_b}, s.e. {dp_vol_se}). Spreads also widen as resolution nears: a tenfold shorter time to resolution widens them by {sp_days_x} % (slope {sp_days_b}, s.e. {sp_days_se}). Median spreads are {sp_low_spread}c, {sp_mid_spread}c, and {sp_high_spread}c from the least to the most traded third.
- **Multi-outcome books are coherent after fees almost all the time.** In {co_events} complete events, the YES asks summed to {co_sum_ask} on average, and the bids to {co_sum_bid} in the {co_events_all_bids} where every outcome had one. Buying every outcome for less than 1 after fees was possible {co_buy_net_pct} % of the time, in {co_buy_net_n} episodes in {co_buy_net_events} of the events (median {co_buy_net_dur_med} s, longest {co_buy_net_dur_max} s), worth at most ${co_buy_net_usd_max} at the sizes shown; buying every NO for less than it pays never cleared the fees ({co_sell_net_n} episodes).
- **Kalshi and Polymarket price the same Fed decisions about a cent apart.** Of {cv_outcomes} outcomes polled {cv_polls} times each, the {cv_two_sided_outcomes} quoted on both sides of both venues have mids {cv_mad}c apart on average. Buying YES on Polymarket and NO on Kalshi cleared both venues' taker fees in {cv_net_pk_pct} % of polls, all on {cv_net_pk_outcomes} outcomes whose gap held on every poll, by at most {cv_net_pk_max}c a contract and ${cv_net_pk_usd} at the size shown: at most {cv_net_pk_ann_max} % a year on the capital tied up until the meeting. The reverse trade never cleared its fees ({cv_net_kp_polls} polls).
- **The back of the queue is adversely selected.** Over {mo_prints} prints, the passive side earns {mo_spread}c a share against the mid before the print and still has {mo_60s}c after 60 s: on average, resting orders are not picked off. A one-lot quoter at the back of the queue is filled only when a print clears its level, and those prints move the price: over {q_fills} fills in {q_markets_fills} markets it captured {q_spread}c a share at the fill but was at {q_mo1}c after 1 s and {q_mo60}c after 60 s, and made {q_pps}c a share in all ({q_pnl} USD). Without the inventory skew it made {q0_pps}c a share.

One day before resolution, by category (95 % intervals resample events):

| category | markets | events | Brier | log loss | calibration slope | outcomes under 10c | resolved YES minus price under 10c (cents) |
|---|---|---|---|---|---|---|---|
{cal_table}

![Calibration one day before resolution](results/figures/calibration.png)
![Brier score by horizon and the gap by price bucket](results/figures/horizons.png)
![Spreads, mark-outs, and the quoter on the tape](results/figures/tape.png)

All numbers are in `results/calibration.json` and `results/tape.json`; the tables behind them are the CSV files in `results/`.

## How it works

- **Resolved markets.** Gamma's `/events` lists every closed event. The universe is every event ending between {uni_start} and {uni_end} with at least ${uni_min_event_volume} of volume, and in it every binary market with at least ${uni_min_volume} that resolved cleanly to one outcome: {uni_events} events and {uni_markets} markets. The category comes from the event's tags, in the order sports, crypto, economics and finance, politics, then everything else. A random sample of up to 600 markets per category, at most two per event, gets its full price history from the data API, one request each: 12-hour points before July 2026 and 3-hour points after. Each point is the price at its timestamp (checked on a live market against its one-minute series), so nothing after a cut-off is used.
- **Scores.** The price at horizon h is the last point at least h before the earlier of the market's close and its scheduled end, and no more than a day old. Brier score and log loss are against the first outcome; reliability is by price bucket; the calibration slope is the logistic regression of the outcome on the price's log-odds, where 1 is calibrated and above 1 means longshots are overpriced and favourites underpriced. Every interval resamples whole events, because the markets of one event resolve together.
- **Recording.** `pmm.record` picks markets from Gamma's active events and subscribes to the CLOB's public market websocket: {g_negrisk} markets making up 20 complete multi-outcome events (every outcome listed and trading), {g_cross} markets drawn across the deciles of 24-hour volume, the {g_top} most traded other markets, and {g_sports} games. It records both tokens of every market, {tape_tokens} in all, over five connections; one of them dropped twice (the server shutting down at 02:52 UTC and a lost connection at 03:32), and each time it resubscribed and had fresh snapshots within 3.2 seconds.
- **Books.** Each token's book is rebuilt from snapshots and level changes in arrival order. The rebuilt best bid and ask differ from the feed's own on {chk_best_bad} of {chk_best} checks, and the YES and NO books mirror each other at all {chk_mirror} one-second samples ({chk_mirror_bad} mismatches). So the YES book holds the whole market, and a NO print at q is a YES print at 1 − q with the side reversed.
- **Sum-to-one.** In a complete multi-outcome event, whose listed outcomes cover every result, exactly one outcome pays 1. Buying every YES at the asks is riskless when they sum below 1; buying every NO, the mirror of selling every YES at the bids, is riskless when the bids sum above 1. Edges are net of each leg's taker fee, rate × p(1 − p) from the market's fee schedule, and an episode is a stretch over which the edge stays positive.
- **Mark-outs.** Every print is seen from the passive side: the half-spread earned against the mid before it, and the P&L against the mid 1, 10, 60, and 300 seconds later, in cents per share, weighted by size, with intervals that resample markets. Prints after a spread wider than 10c are left out, because the mid means little there.
- **Quoter.** One lot of 100 shares a side at the best bid and ask of the YES book, moved one tick per lot of inventory (a long quoter steps its bid back and improves its offer), never crossing the book and capped at five lots. A new or moved quote takes 500 ms to go live and joins the back of the queue, and a cancel takes 500 ms to land, so a stale quote can still be hit; the recorded prints fill a quote once the queue ahead of it has traded. Makers pay no fee on Polymarket; liquidity rewards and maker rebates are not counted. The same replay without the skew is the comparison.
- **Kalshi.** Kalshi's public REST API, polled every 6 seconds beside the tape, gives the top of book of the January, March, and April 2027 Fed decisions, five outcomes each, which the tape also holds on Polymarket. Buying YES on one venue and NO on the other pays exactly 1 at resolution, so one venue's bid less the other's ask is a riskless edge before fees; the net edge deducts Kalshi's taker fee for the series, 0.07 × P(1 − P), and Polymarket's.

## Tests

`python -m pytest` runs 27 tests on synthetic data with known answers: a calibrated forecaster has a slope of 1 and gaps whose intervals cover zero, a planted favourite-longshot bias of slope 1.5 is recovered, the event-clustered bootstrap widens intervals as it should, and a price history never leaks a point after its cut-off. Books are rebuilt from hand-written feed messages, including a NO order mirrored into the YES book, a print delivered twice, and a message stamped out of order; the quoter's queue position, cancellations ahead of it, the latency of new quotes and of cancels, inventory skew, cap, and post-only rule each have a case with the fill worked out by hand; and the sum-to-one and cross-venue edges are checked with and without fees. `.github/workflows/tests.yml` runs the tests and the calibration on every push.

## Limitations

- The tape is one recording of {tape_hours} hours, on a holiday-week night in London and evening in the US, with {tape_prints} prints, so its results may not hold in busier hours. Only {resolved_markets} of its markets had resolved when it was analysed, too few to mark the fills to resolution.
- The quoter is a replay. Its orders are not in the recorded book, nobody reacts to them, and cancellations at its price are assumed to come from ahead of it, which flatters its place in the queue.
- Price histories before July 2026 are 12-hour points, so the one-day price was set between 24 and 36 hours before resolution. The series is the price Polymarket charts, not an executable quote, so a gap in the calibration table is an edge before the spread and the taker fee.
- The universe is events with at least ${uni_min_event_volume} of volume, sampled up to 600 markets per category; small markets may be priced worse. Categories come from Polymarket's tags.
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
