# Minervini's method on Canadian stocks: entry, exit, profit taking

Owner's request, 2026-11-25. Written before any result. Research only: no capital, nothing scheduled.
The method as published (trend template, tight rest, pivot, small stop, let winners run). Their own chart reading,
news and fundamentals judgment are not reproduced; what is tested is a mechanical copy.

## Data
`cache/breakout_prices.db` (513 TSX/TSXV/CSE names, 2011-11..2026-11, split- but not dividend-adjusted, survivors only).
Eligible as in the breakout study: close >= $1, 20-day dollar volume >= $1M, 252 sessions. 0.5% a round trip.
Periods by entry date: **A** to 2018-11-30 (choose), **B** 2019-01-02..2023-06-30, **C** 2024-01-02.. (check). These years
were already used for other ideas (VCP score, breakouts), so B and C are fresh only for these rules.

## Entry (at the close of day t; all must hold)
1. Trend template: close > 150- and 200-day averages; 150 > 200; 200 higher than 21 sessions ago; 50 > 150; close > 50;
   close >= 1.30 x 52-week low; close >= 0.75 x 52-week high; strength rank >= 70 (12-month return, last quarter
   double, percentile among eligible names).
2. Rest: pivot P = the highest high of the last 30 sessions, made 5 to 29 sessions ago; since then the lowest low is at
   most 10% under P; that depth is smaller than the deepest fall of the 60 sessions before the pivot (it contracts).
3. Dry volume: the last 5 sessions average less than the 50-day average.
**Buy:** "stop" entry: next session, as price passes P: fill max(open, P), not if the open is above 1.05 P. "volume" entry:
a close above P on >= 1.4x the 50-day volume; next open, not above 1.05 P. One position per name at a time.
The owner's example (TGTX, pivot 68.03, bought 2026-11-24) must be found by the rules. It was seen first; 10%, 1.4x, 30% and
70 are the published numbers.

## Exit
Initial stop: just under the rest's low, never more than 8% below the entry. Touched = sold (gap: the open); if stop and target
fall in one bar, the stop. At most 252 sessions. Profit taking, all reported:
| x | rule |
|---|---|
| t10 / t20 | all at +10% / +20% |
| 2R / 3R | all at 2 / 3 times the risk |
| half2R / half20 | half at 2R / +20%, then stop to breakeven, the rest on a close under the 50-day average |
| ma50 / ma20 | stop to breakeven after 2R; out on a close under the 50 / 20-day average (next open) |
| m21 | sold at the close of session 21 |
| m21t10 | all at +10%, else the close of session 21 (the owner's month) |

## Judging
Portfolio: 1% of equity risked per trade, at most 12.5% and 8 positions, strongest rank first, idle cash 0%.
**Choice on A only:** the entry x exit (2 x 10) with the best portfolio growth rate, at least 100 trades.
Then, for that choice, one filter at a time (kept only if A's growth rate rises with >= 100 trades): market (XIU above its rising
200-day average), strength rank >= 90, strength line (stock/XIU) at a 252-session high, latest quarter's EPS up >= 25% on the
year before (Yahoo cache; 2016 on).
**Passes** if in B and in C: mean net return per trade > 0 with a 95% interval (13-week blocks) above zero; the same for its
excess over the 10 same-day trend-template names of nearest ATR% bought at that day's open with the same % stop and exit; and
the portfolio grows faster than XIU.TO (price) over the period. All 20 and all filters are reported whatever they say.

## Log
- **2026-11-25, data and tests.** 72 tests; 62 injected bugs, caught except six that cannot change a result (two template
  conditions implied by the others, and the like). TGTX 2026-11-24 is found (pivot 68.03).
- **Result of the 20 (run once): chosen on A: stop entry, sell at +20%.** Verdict by the rule above: **does not pass** (the
  intervals of mean net per trade include zero in B and C). Portfolio CAGR: A 13.6% (XIU 4.1%), B 8.4% (8.1%), C 21.7% (17.9%).
  No filter raised A.
- Checks added afterwards (not part of the rule): survivor benchmarks, random slot choice, slippage, +/-20% of each setting, years.
- **Checks (after the verdict).** Every one of 1,253 trades recomputed separately: no difference. Survivors: the same eligible
  names held equally (no method) made 7.2 / 11.6 / 20.5% a year in A/B/C (XIU 4.1 / 8.1 / 17.9), so the data itself adds 2.6-3.5
  points; all trend-template names, monthly, no stops or pivots, no costs: 13.4 / 21.7 / 23.5%. Book with random choice among
  signals: 12 / 8.5 / 22.5% (5-95%: 9-14 / 7-10 / 20-26). Extra 0.5% cost on exits: 11.0 / 5.4 / 17.4%. All +/-20% settings
  stay positive per trade; book A 7.6-17.0%, B 5.8-11.7%, C 17.3-24.8%. XIU's dividends (~3%) are not in these figures.
- **All years together** (1,253 trades, includes the years the exit was chosen on): stop entry, sell at +20%: 32% win, +19.4% /
  -6.6%, +1.82% a trade (+0.59..+3.00), winners take a median 39 sessions, losers 14; over same-day trend-template names +0.58%
  (-0.05..+1.23); book 11.9% a year (max drawdown -25%), XIU price 7.8% (-36%; about 11% with dividends), equal-weight survivors
  10.8%. Shorter profit taking is worse: +10% 5.6% a year, 2R 5.6%, one month 6.2%, one month or +10% 6.8%.

## Re-test on survivorship-free data (pre-registered 2026-12-01, before any result)

Why: the test above used 513 names that still trade (Yahoo keeps no delisted names), a flat 0.5% round
trip, and XIU's price without dividends. The quant program (research/quant) has since built a clean
EODHD Canada database with every listed name since 2008, including about 4,700 that stopped trading.
Rules are NOT changed: the chosen stop entry, all sold at +20%, the 8% stop cap, the portfolio
(1% risk, 12.5% cap, 8 slots, strongest rank first), periods A/B/C, peers, the 13-week block interval.

**Data.** `research/quant/data/derived/bars.parquet` (EODHD, clean layer), classes common and
trust_unit, CAD, not a duplicate history, not foreign_mixed (the quant universe's class rules).
Prices split-adjusted, not dividend-adjusted (OHLC x split_adj_close / close; volume / that factor).
Quarantined bars (suspect spikes, 0.1%) are dropped. A name that stops trading is sold at its last
close (bankruptcy near zero, takeover at the deal price), as the method code already does at a data end.
Eligibility as before ($1M 20-day average dollar volume, 252 sessions) except the $1 price floor is
on the as-traded close (split-adjusted prices of later reverse-split pennies would otherwise pass).

**Runs (all reported).**
- R1: EODHD, flat 0.5% cost, XIU price: the data change alone.
- R1s: R1 on names still trading at 2026-11-30 only: survivorship measured inside one source.
- **R2 (decisive):** EODHD, all names, cost by the signal day's 60-day median dollar volume:
  0.15% round trip >= $20M, 0.30% $5-20M, 0.75% below $5M, plus 5 bps per side per 1% of that
  volume traded, on a $100k book (position = min(1% / risk, 12.5%) of it). Peers pay their own tier.
- **R3 (decisive, one variant):** R2 taking only setups whose 20-day average dollar volume at the
  signal is >= $5M (rank still computed among $1M-eligible names).

**Pass (R2 and R3 separately), as before but against XIU with dividends:** in B and in C, mean net
per trade > 0 with its 95% interval above zero; the same for the excess over peers; and the book
grows faster than XIU.TO total return (EODHD adjusted_close) over the period.

**What follows.** Nothing changes in the live scan by itself. If R2 fails, I propose replacing the
email footer's odds with R2's. If R3 passes where R2 fails, I propose the $5M floor for the scan.
The owner decides both.
- **Re-test result (2026-12-01, `eodhd_retest.py`): fails, R2 and R3.** 1,312 names were ever eligible since 2010; 549 of
  them stopped trading. Book a year A / B / C, against XIU with dividends 7.1 / 11.4 / 21.0%:
  | run | trades A/B/C | net a trade A / B / C | book A / B / C |
  |---|---|---|---|
  | original (Yahoo survivors, flat 0.5%) | | | 13.6 / 8.4 / 21.7% |
  | R1s EODHD survivors, flat 0.5% | 520 / 354 / 337 | +1.5 / +1.1 / +3.1% | 11.4 / 13.6 / 18.9% |
  | R1 EODHD all names, flat 0.5% | 755 / 477 / 387 | +1.1 / +0.8 / +2.7% | 4.4 / 10.8 / 17.5% |
  | **R2 all names, tiered costs** | 755 / 477 / 387 | +1.0 / +0.8 / +2.7% (intervals include 0) | **3.9 / 10.6 / 17.3%** |
  | **R3 R2 with >= $5M dollar volume** | 394 / 295 / 251 | +1.6 / +1.1 / +2.5% (include 0) | **7.8 / 11.3 / 9.2%** |
  Excess over same-day template peers is about zero in every run (+0.1 / +0.5 / -0.0% in R2). Tiered costs average
  0.55% a round trip, about the flat 0.5%: costs were not the problem; survivorship was (it added 7 / 3 / 1.4 points
  a year to the book). With the names that later died included, the method trails XIU with dividends in every
  period, and the $5M floor does not rescue it. Trade-level file `reports/minervini/eodhd_trades.csv` is kept local
  (gitignored: EODHD prices).
- **Correction, same day: dividends.** Prices are not dividend-adjusted and the runs above credited no dividends, so a
  special distribution read as a crash (FEC.TO 2026-06-24: $8.34 paid, -49% recorded; the Yahoo test had the same blind
  spot). `credit()` now adds dividends paid while held (627 trades, +0.38% a trade on average; peers still get none,
  which favours the method). Corrected, verdict unchanged (**fails**, R2 and R3), but the books are higher:
  | run | net a trade A / B / C | book A / B / C (XIU with dividends 7.1 / 11.4 / 21.0%) |
  |---|---|---|
  | R1s survivors, flat | +1.9 / +1.4 / +3.5% | 12.9 / 15.4 / 23.7% |
  | R1 all names, flat | +1.4 / +1.2 / +3.1% | 6.0 / 13.4 / 22.8% |
  | **R2 all names, tiered** | +1.3 / +1.2 / +3.1% (B's interval includes 0) | **5.4 / 13.2 / 22.6%** |
  | **R3 >= $5M** | +1.9 / +1.4 / +2.7% (B, C include 0) | **9.1 / 12.5 / 10.6%** |
  R2's book beats XIU with dividends in B and C, but per-trade net in B and the excess over peers in B and C are not
  above zero, so it fails the rule. Survivorship still adds 7 / 2 / 1 points a year.
- **The emailed one-week order on the same data (`eodhd_retest.py week`, 2012-11..2026-11):** 3,672 emails, 51% bought,
  30% won, +19.0% / -5.8%, +1.58% a trade (+0.62..+2.54%), winners a median 43 sessions; book 4.4% a year (max drawdown
  -28%) against XIU 7.8% price, 10.9% with dividends (A 1.9 / B 7.7 / C 7.1%). Owner decision 2026-12-01: the email
  footer and the /minervini banner now quote these numbers instead of the survivors-only ones.
- **Holding time and brackets (2026-12-01, descriptive, owner's questions; EODHD, all names, 2,650 triggered entries
  2011-2026, first trigger per pivot, no portfolio limit).**
  - `hold_study.py`, fixed holds after costs: same-day close -0.25% a trade (36% gained), 1 day -0.11%, 2 days -0.02%,
    5 days +0.16%, 10 days +0.51% (+0.05% vs XIU with dividends), 60 days +2.58% (+0.63% vs XIU, beat it 48%). The
    method's stop makes every hold equal or worse. Short holds lose in nearly every year.
  - `peak_study.py`, day of the highest close within 10 sessions: never above the entry 11.7%, entry day 9.4%, days
    1-9 5.5-9.0% each, still rising at day 10 18.4%. 46% close below the entry on the entry day and 72% have a down
    close by day 1, but most of those go higher later; early peakers (days 0-2) end day 10 at -2..-6%.
  - `bracket_study.py`, stop/target within 10 sessions (bounds: entry-day low counts / not): -1% / +5% averages
    -1.07% / -0.06% a trade (68-88% stopped). Tighter stops are always worse; the best cell, -8% / +20%, is +0.28..+0.32%
    with intervals including zero, about holding 10 days. No bracket shows an edge.
  - Intraday check: EODHD intraday (5m/1h from Oct 2020) returned HTTP 403 for AIF.TO 2020-10-22: not in the current
    plan. Owner leaning: 15-minute bars (built from 5m) if intraday is ever added.
- **Short-term reading (2026-12-06, descriptive, owner's question): `MINERVINI_SHORT_TERM_FINDINGS.md`, `excursion_study.py`.** Most
  entries rise soon (62% reach +2% within 5 sessions, 79% within 20), but taking the profit at +2..+10% within 1-4 weeks
  averages -0.3..+0.6% a trade after costs, no interval above zero, about XIU over the same days; liquid names and zero
  cost do not change that. Tight stops (-0.5/-1%) lose in every combination. 28% of entries never reach +2% within 10
  sessions (often -7..-12%) and nothing tested separates them in advance.
- **Corrected the same day after five external reviews (Gemini x2, Grok x2, Claude Web).** A driftless random price with
  these stocks' volatility reproduces the reach rates within 1.3 points and the 28% never-+2% rate, so the short-term rises
  are volatility, not an edge; exit rules cannot add return without drift; liquid names show no gross short-term edge.
  Each review point is marked right / done / wrong / open in the findings document, section 12.
