# Phase plans (written before each phase's code)

Master plan, data decisions and known data limits: `../PLAN.md` (sections 2b, 4b).

## Phase 1: research dataset (2026-12-01)

**Question.** Can we build one canonical, look-ahead-free panel `(date, ticker) -> features,
forward returns` for the in-sample period, from the verified clean layer?

**Scope.**
- Rows: ticker-days in the research universe (`load.py`: common + trust units, CAD, >= $2 as
  traded, >= $1M median daily dollar volume, no duplicates, no foreign_mixed) from 2017-01-03
  to 2025-11-28. Feature lookback reads bars from 2015-06-01.
- Holdout 2025-12-01..2026-11-30 is never read: `config/research.yaml` holds the dates, and the
  loader raises if asked for anything after the in-sample end (Phase 8 alone may pass
  `allow_holdout=True`). Forward returns that would reach past 2025-11-28 are NaN.

**Timing convention (the core of this phase).**
- A feature on row T uses data up to and including the close of T.
- Trading happens on T+1 at the earliest. Labels:
  - `fwd_oc_1`: open T+1 -> close T+1 (secondary: opens are unreliable, see data limits)
  - `fwd_cc_h`, h = 1, 5, 10, 20: total return from close T+1 to close T+1+h (enter MOC T+1)
  - `xiu_fwd_cc_h` over the same window, and `fwd_cc_h_xs` = stock minus XIU
- Labels are computed on the TSX session calendar, so a missing bar or a quarantined return
  inside the window makes the label NaN; it is never stretched over a gap.

**Base features (generic, few; more come with the phases that need them).** Total-return
momentum 1/5/20/60/252 days, realized vol 20/60, dollar volume (60d median), volume shock
(volume / 20d median), distance from 50/200-day average, overnight gap and intraday return of T,
Corwin-Schultz spread estimate (cost check), XIU return of T, exchange, BlackRock sector
where known. Any window containing a NaN return gives NaN (no silent filling).

**Costs (config only, used from Phase 3).** Round trip by liquidity bucket of median dollar
volume: >= $20M 15 bps, $5-20M 30 bps, $1-5M 75 bps, plus slippage proportional to
participation. Checked here against the Corwin-Schultz spread per bucket.

**Outliers.** Stored raw. A `winsorize` helper (cross-sectional, per date) is for estimation
only. No extreme day is dropped.

**Tests (must pass before the report).**
1. Truncation: features of day T are identical when computed from data cut at T.
2. Shuffle: permuting all rows after T leaves features of T unchanged.
3. Labels: changing close T does not change `fwd_cc_h`; changing close T+1+h does.
4. Holdout guard: asking the loader for any date after 2025-11-28 raises.

**Pass / kill.**
- Pass: tests green; every universe ticker-day has a row; label coverage reported;
  liquidity survival grid reported.
- Kill (stop and report): any look-ahead test fails and can't be fixed, or label coverage in
  the universe is below 95% for `fwd_cc_1`.

**Registry delta:** 0 (no hypotheses are tested in this phase).

**Outcome (2026-12-01): PASS** -> `reports/01_dataset.md`. 674,378 rows, 741 companies,
279-347 per day; label coverage 96.7-99.9%; 27 tests green (planted leak and label shift both
caught). Checking the panel found four more EODHD error types, fixed in the clean layer
(../PLAN.md 2b, "Added during Phase 1"): price-scale flips/breaks, index levels and funds
posing as stocks, duplicate companies with differently adjusted histories, non-CAD lines.
Next: Phase 3 (Phase 2 skipped: no stored signals, user decision). Stop for review.

## Phase 3: calendar and sequence patterns (2026-12-01)

**Question.** Do calendar dates or short return sequences predict returns in the in-sample
Canadian universe (2017-01-03..2025-11-28), strongly enough to survive multiple testing,
stability checks and costs?

**Data.** Phase 1 panel only (in-sample; the holdout guard stays on). Phase 2 is skipped, so
the brief's "interactions with my signals" has nothing to interact with; not tested.

**Two families, two timings.**
1. *Market-level calendar* (is the market up more on certain days?). The calendar is known in
   advance, so a position bought at the close of D-1 earns day D's close-to-close return.
   Outcome: day D's equal-weighted universe total return (primary); XIU's return of D is
   reported alongside, not counted as a separate test. Also split into overnight
   (close D-1 -> open D) and intraday (open D -> close D) parts.
   Test: OLS of the daily return on the effect dummy, Newey-West t (5 lags), 95% CI.
2. *Stock-level sequences* (does a stock's own recent pattern predict its next move vs the
   universe?). Pattern known at the close of T; trades at T+1 (brief section 6).
   Outcomes: `fwd_cc_1` (close T+1 -> close T+2, primary) and `fwd_oc_1` (open T+1 -> close
   T+1, rows whose T+1 open equals the prior close excluded); each counted as its own test.
   Test: daily mean of (pattern stocks' outcome minus the universe's mean outcome), on days
   with >= 5 pattern stocks; Newey-West t (5 lags) on that daily series, 95% CI.

**Candidates (registered in registry/candidates.csv before any is computed): 43.**
- C3-01..05 day of week: Mon, Tue, Wed, Thu, Fri, each vs the other days.
- C3-06 turn of month: last session of a month + first 3 sessions of the next.
- C3-07..18 month of year: Jan..Dec, each vs the other months (9 years: low power, stated).
- C3-19 pre-holiday session; C3-20 post-holiday session (TSX holiday calendar).
- C3-21 overnight part of the market's return differs from its intraday part (mean of
  overnight minus intraday, daily, equal-weighted).
- C3-22, C3-23 market sequences: equal-weighted universe down (up) 3 sessions in a row ->
  its next-day return (entered at the next close: close T+1 -> T+2).
- Stock sequences, each with both outcomes (2 tests each): C3-24/25 3 down days,
  C3-26/27 3 up days, C3-28/29 5 down days, C3-30/31 5 up days, C3-32/33 big down day
  (return below -2 x its 20-day daily vol), C3-34/35 big up day (above +2 x),
  C3-36/37 gap down at the open of T (overnight return below -2 x daily vol),
  C3-38/39 gap up, C3-40/41 down day on heavy volume (return < 0 and volume shock >= 2),
  C3-42/43 up day on heavy volume.

**Promotion (all required, brief section 5).**
- Benjamini-Hochberg FDR q = 0.10 across the whole registry (cumulative count).
- |t| >= 3.0 (Harvey-Liu-Zhu bar).
- Same sign in >= 6 of 9 years and in both halves (2017-01..2021-05, 2021-06..2025-11).
- Survives the liquid sub-universe (median dollar volume >= $5M): same sign, |t| >= 2.
- Survives costs: market-level effects net of a 15 bps round trip per entry into XIU
  (consecutive effect days count as one holding); stock sequences net of each row's
  configured round-trip cost (bucket 15/30/75 bps) for a one-day hold.

**Kill.** A candidate failing any criterion is rejected; if none passes, the phase verdict is
"no calendar or sequence effect survives", which is a valid outcome. Nothing is tuned after
seeing results: the thresholds above (3 and 5 days, 2x vol, volume shock 2) are fixed now.

**Output.** `reports/03_calendar.md` (+ figures in reports/figs/), registry rows for all 43.

*Amendment after the first run (2026-12-01, recorded before running it):* C3-44 POST HOC, "XIU
overnight minus intraday", added because C3-21 (EW basket) passed the statistics but failed the
15 bps cost bar, and XIU may be a cheaper vehicle. Same rules, counted in the BH denominator,
labelled post hoc; whatever it shows is a HYPOTHESIS for the holdout, not a finding.

**Outcome (2026-12-01): 0 of 44 promoted** -> `reports/03_calendar.md`. Only C3-21 (EW overnight
minus intraday, +8.8 bps/day, t=3.55, BH p=0.017, stable) passed the statistics; it fails the
15 bps cost bar (and per-stock costs are ~45 bps). Post hoc C3-44 (XIU): +3.6 bps/day, t=2.1,
not significant, below any realistic cost. Every day-of-week, month, holiday, market-streak
and stock-sequence pattern has |t| < 2.6. Verdict: no calendar or sequence effect survives.
Registry: 44 tested (cumulative 44). Next: Phase 4 (cross-sectional stat-arb). Stop for review.
