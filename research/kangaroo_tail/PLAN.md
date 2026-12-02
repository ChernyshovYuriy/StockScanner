# Kangaroo Tail — re-test on survivorship-free data (pre-registered 2026-12-02)

## Why

The 2026-09 breakout-entry result (KANGAROO_TAIL_VERIFICATION_FINDINGS.md: n=143, win 56.6%, avg_R +0.246,
p=0.033 at rr=1.5) is the only positive result in this system. It was measured on Yahoo bars of today's
134-name list (survivors only, look-ahead universe), with no costs, fills exactly at the trigger, over one
rising 4-year window, and it was the best of several settings tried. The Minervini method lost 1-7 points a
year when the same kind of result was re-run on the delisting-inclusive EODHD data. This re-test asks whether
the Kangaroo Tail edge survives the same treatment. Rules are fixed below before any number is seen.

## Data and universe

- research/quant/data/derived/bars.parquet via `research.minervini.eodhd_retest.load()`: CAD common shares and
  trust units, every name including those that stopped trading, split-adjusted OHLCV, quarantined bars dropped,
  2010 onward. Same loader as the Minervini re-test, unchanged.
- A signal counts only if the name is eligible that day (`eodhd_retest.market()`: as-traded close >= $1,
  20-day dollar volume >= $1M, >= 252 sessions of history).

## Rules (the live sleeve's, as shipped)

- Detection: `scan_history()` with `TailConfig()` shipped defaults (sweet_spot), on split-adjusted bars.
- Pending buy-stop at the tail's high, valid for the next 10 sessions (KANGAROO_MAX_HOLD_DAYS). One setup or
  position per name at a time: a new tail while one is pending or held is ignored.
- Entry: first session whose high >= trigger, filled at max(open, trigger) (a gap above the trigger fills at
  the open, not the trigger).
- Stop = tail low; target = trigger + 1.5 x (trigger - stop) (KANGAROO_RR_TARGET), both fixed from the trigger.
- Exit, checked each session from the entry day on, stop before target (as kangaroo_monitor.py):
  open <= stop -> sell at the open; low <= stop -> sell at the stop; open >= target -> the open;
  high >= target -> the target; else on the 10th session after entry -> that close. A name that stops trading
  is sold at its last close.
- Entry day: the live monitor runs at 15:50 on the entry day and sells if the day's low is at or below the
  stop, even if that low came before the trigger. The primary run does the same (pessimistic). A bound run
  checks the stop on the entry day only against the close.
- Costs: liquidity-tiered round trip (`eodhd_retest.tiered`, as in the Minervini re-test). Dividends with an
  ex-date after the entry day up to the exit day are credited.
- R per trade = net return / (1 - stop / entry).

## Tests (all must hold in each of periods A 2012-11..2018-11, B 2019-01..2023-06, C 2024-01..2026-11)

1. Per trade: mean net return > 0 and its 95% interval (13-week block bootstrap, `bt.block_interval`) above 0.
2. Versus the index: mean of (net return - XIU return with dividends over the same entry-to-exit days) > 0
   with its 95% interval above 0.
3. Portfolio, the live sizing: $1 book, 2% risk a trade (KANGAROO_RISK_PER_TRADE_PCT), at most 5 positions,
   each at most cash / remaining free slots, marked at closes. CAGR above XIU with dividends over the period.

Pass = 1, 2 and 3 in A, B and C. Anything less: the edge is not confirmed and the sleeve's description must
say so.

## Also reported (descriptive, no verdict)

- The same rules on survivors only (names still trading on 2026-11-25): how much survivorship adds.
- No costs and fills exactly at the trigger, 2022-07-29..2026-07-28: whether the original +0.25 R reappears.
- The entry-day bound run.
- A control: 50,000 eligible bars drawn at random (seed 0), each traded with the same breakout entry, stop
  and target from that bar's own high and low (no one-at-a-time rule).

## Result (run 2026-12-02, `python -m research.kangaroo_tail.eodhd_retest`): FAILS, 0 of 3 periods

1,312 names, 1,384 trades 2012-2026. Primary run (live rules, gap fills, costs by liquidity, dividends):

| period | trades | win | net a trade (95%) | vs XIU same days (95%) | book a year | max dd | XIU with dividends |
|---|---|---|---|---|---|---|---|
| A 2012-18 | 503 | 45% | -0.32% (-1.03..+0.29) | -0.91% (-1.51..-0.31) | -9.0% | -46% | 7.1% |
| B 2019-23 | 411 | 46% | +0.09% (-1.91..+1.86) | -0.40% (-1.58..+0.92) | -3.7% | -40% | 11.4% |
| C 2024-26 | 291 | 47% | -0.26% (-1.27..+0.79) | -1.06% (-1.90..-0.21) | -4.2% | -24% | 21.0% |

Mean cost 0.56-0.65% a round trip. About 22% of trades reach the target, 33% the stop, the rest time out.

- **The 2026-09 result reproduces under its own assumptions.** Same window 2022-07..2026-07, no costs, fills
  exactly at trigger/stop/target: 346 trades, win 55%, +0.92% a trade, +0.20 R (2026-09: win 57%, +0.25 R).
  So the edge was not a data or survivorship artefact; it was the fill and cost assumptions. A breakout often
  opens above the trigger and a stop often opens below the stop, and 0.6% costs take the rest.
- **Survivorship barely matters here:** survivors only gives about the same per trade (-0.24 / +0.54 / -0.27%).
- **Entry-day bound** (stop on the entry day only if the close is below it): -0.23 / +0.26 / -0.20%; still fails.
- **The shape carries some information:** random eligible bars with the same breakout mechanics lose -0.84 /
  -0.77 / -0.75% a trade (n 35,398), about 0.5% worse than the tails, with tight intervals. Not enough to pay
  for trading it.

Verdict: the Kangaroo Tail edge is not confirmed. As pre-registered, the live sleeve's description should no
longer call it a validated edge.
