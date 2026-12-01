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
