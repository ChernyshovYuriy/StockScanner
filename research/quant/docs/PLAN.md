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

## Phase 4: cross-sectional statistical arbitrage (2026-12-01)

**Question.** After removing the market and sector (or statistical) factors, do stocks'
residual returns mean-revert at short horizons, or do related pairs converge, strongly enough
to survive multiple testing, stability checks and realistic costs, when trades happen no
earlier than the close (or open) of T+1?

**Data.** Phase 1 panel (in-sample, holdout guard on) for universe rows and outcomes; residuals
are estimated on the session grid of every ticker ever in the universe, plus XIU and 11
Canadian sector ETFs (XEG, XFN, XGD, XMA, XRE, XIT, XUT, XST, ZIN, PPLN, ZJG).

**Factor models (all point in time: estimates use data up to T-1, applied to T's return).**
- M0 raw: no factor removed (the stock's own return).
- M1 market: residual = r - beta * m; m = equal-weighted universe return; beta from a rolling
  120-session regression (min 60).
- M2 market + sector: two-factor rolling regression on m and (sector ETF - m); the sector ETF
  for a stock is the one with the highest correlation to it over the trailing 252 sessions,
  reassigned at each month-end (covers names without a BlackRock sector).
- M3 PCA: 5 statistical factors fitted at each month-end on the trailing 252 sessions of
  standardized returns of universe stocks with >= 200 returns; next month's residual = the
  part of each day's cross-section not explained by those loadings (Avellaneda-Lee style).

**Signal.** s(L) = -(sum of the last L residuals) / (60-session residual vol x sqrt(L)), for
L = 1 and 5: high s = the stock fell relative to its factors.

**Candidates (registered before computing): 26 -> cumulative 70.**
- C4-01..24: 4 models x 2 lookbacks x 3 outcomes: `fwd_oc_1` (open T+1 -> close T+1, copied
  opens dropped), `fwd_cc_1`, `fwd_cc_5` (from close T+1).
  Statistic: daily Spearman rank IC of s with the outcome across the universe (days with >= 30
  names), mean IC with Newey-West t (5 lags; 10 for fwd_cc_5).
  Economics: equal-weighted top-minus-bottom decile portfolio. fwd_oc_1: a full round trip
  every day on both legs. fwd_cc_h: rebalanced every h sessions (averaged over the h start
  offsets), cost = weight changes x each name's one-way cost (half its bucket round trip).
  Long-only view reported too: top decile minus the universe, net of its own costs.
- C4-25 pairs, distance method (Gatev et al.): at each month-end, among liquid names
  (>= $5M/day) in the same sector-ETF group with full 252-session histories, the 20 pairs with
  the smallest squared distance between normalized total-return indices; next month, open a
  pair when its spread is >= 2 formation std from its formation mean (signal at close T, trade
  at close T+1), close when the spread crosses its mean or at month-end; long the laggard,
  short the leader, half capital each; committed-capital daily returns; cost per round trip
  0.5 x (both names' round-trip bps).
- C4-26 pairs, cointegration: same, but pairs must also pass Engle-Granger on log indices
  (p < 0.05 in the formation window); the 20 smallest-distance pairs among those.

**Promotion (unchanged from Phase 3).** BH q = 0.10 over the whole registry (now 70); |t| >= 3;
same sign in >= 6 of 9 years and both halves; liquid sub-universe (>= $5M/day) same sign with
|t| >= 2 (pairs are liquid-only by construction); and the long-short portfolio positive after
costs. Shorting is research-only (borrow not modelled), so the long-only view is reported for
every candidate.

**Kill.** Anything failing a criterion is rejected. Lookbacks (1, 5), windows (120, 252, 60),
k = 5, thresholds (2 std, 20 pairs, $5M) are fixed now; no tuning after results.

**Output.** `reports/04_statarb.md`, figures, registry rows C4-01..26.

**Outcome (2026-12-01): 0 of 26 promoted** -> `reports/04_statarb.md`. Residual reversal from
T+1 on: mean rank IC -0.004..+0.011, best |t| = 2.38 (M2, 1 day, open->close T+1); decile L/S
gross 1-7 bps/day vs -13..-87 bps/day net. Pairs: distance and cointegrated both ~0 net
(gross 0.2-0.6 bps/day). Pipeline check (not a candidate, untradable): the same residual
signals vs the close T -> close T+1 return show IC +0.012/+0.013 (t 5.6/6.7, M2/M3), so the
signals are right and the reversal is real but spent before the first tradable moment.
Registry cumulative 70. Next: Phase 5 (HMM regimes). Stop for review.

## Phase 5: regime detection with a hidden Markov model (2026-12-01)

**Question.** Does a causally filtered market regime (a) predict the market itself, or (b)
change how well the Phase 3-4 signals work, enough to add value out of sample after costs?

**Regime model (all causal).**
- Daily market features known at the close of T: XIU return; log 20-session realized vol of
  XIU; 20-session mean breadth (share of universe stocks up); log 20-session mean
  cross-sectional dispersion (std of universe returns). Standardized with expanding mean/std.
- Gaussian HMM (hmmlearn, full covariance), refitted at every month-end on the expanding window
  of features up to that month-end (first fit 2016-12, features from 2015-07); K in {2, 3, 4}
  chosen at each refit by BIC; 3 random restarts, best likelihood kept; seeds fixed.
- Regime of day T = forward-filtered state probabilities (forward algorithm only, using the
  latest month-end parameters and features up to T; never smoothed, never Viterbi). States
  are ordered by their mean volatility feature; "stressed" = probability of the highest-vol
  state > 0.5. This binary label is comparable across refits with different K.

**Candidates (registered before computing): 49 -> cumulative 119.**
- C5-01 regime as market timing: market (EW universe) return from close T+1 to close T+2,
  stressed vs calm days (T's regime). C5-02: same over 5 sessions (close T+1 -> T+6).
- C5-03..49 regime x earlier signal, one each for: C3-21 (overnight minus intraday), C3-24..43
  (20 stock patterns), C4-01..24 (24 reversal ICs), C4-25..26 (pairs). Statistic: that
  candidate's own daily series (daily excess, daily IC or daily net pair return), stressed
  minus calm, Newey-West t (the candidate's own lags).
- Not tested (decided now): the 22 market-calendar dummies (C3-01..20, 22, 23): splitting rare
  effect days again by regime over 9 years has no power.

**Value out of sample.** For each candidate, a causal rule: on day T, act only if the
signal's expanding past mean in T's regime (using data that had fully resolved by T) is
positive (for C5-01/02: be long the market only in the regime whose past mean return beats
the other's); compare its mean net daily result with the unconditional signal's.

**Promotion (all required).** BH q = 0.10 over the whole registry (119); |t| >= 3 for the
regime difference; same sign in >= 2/3 of the years that contain both regimes and in both
halves; liquid version (where it exists) same sign with |t| >= 2; and the out-of-sample
conditional rule net positive after costs AND better than the unconditional signal.

**Kill.** Failing any criterion rejects; no change of features, K range, threshold 0.5 or
windows after results. Note: daily series of Phases 3-4 are persisted by rerunning those
phases unchanged (results must be identical; checked).

**Output.** `reports/05_regimes.md`, figures, registry rows C5-01..49.

**Outcome (2026-12-01): 0 of 49 promoted** -> `reports/05_regimes.md`. The HMM (K=4 chosen at
every refit) marks 7% of sessions stressed (XIU vol 36% vs 12.6%, mean -7.6 vs +5.8 bps/day).
The regime does not time the market (C5-01/02 t -0.5/-0.3). One interaction passes the
statistics: C5-41, the 5-day market+sector reversal (C4-18) has IC +0.049 in stress vs ~0 calm
(t=3.7, BH p=0.023, 4/4 years, liquid t=3.45), but its net result in stress is still -0.1
bps/day (calm -14.1), so trading it only in stress is break-even at best: rejected on the
pre-registered OOS economics. Registry cumulative 119. Next: Phase 6 (ML). Stop for review.

## Phase 6: machine-learning signal discovery (2026-12-01)

**Question.** Can a model that combines many weak price/volume features predict the
cross-section of next returns out of sample, enough to survive costs, and does LightGBM beat
a regularized linear model and a simple linear combination?

**Data.** Phase 1 panel (in-sample, holdout guard on). Nothing from earlier phases was
promoted, so the features are generic plus the earlier phases' raw signals:
- per stock (known at the close of T): mom_1/5/20/60/252, 12-1 momentum, vol_20/60, log dollar
  volume, volume_shock, dist_ma_50/200, overnight_ret, intraday_ret, cs_spread, down/up streak,
  ret_z, gap_z, residual-reversal signals M1-M3 x L1/L5 (Phase 4 code);
- per day (same for every stock): XIU return, EW 20-day market return, regime P(stressed)
  (Phase 5, causal).
Per-stock features are rank-normalized within each date to [-0.5, 0.5]; missing -> 0 (the
date's median rank). Per-day features enter raw (only trees can use them, via interactions).

**Targets.** Cross-sectionally demeaned `fwd_cc_1`, `fwd_cc_5`, `fwd_cc_20` (each day minus
the day's universe mean): predicting which stocks beat the others, from close T+1.

**Validation (no random CV).** Walk-forward, expanding: 14 semiannual test folds,
2019-01..2025-11. Each fold trains on all earlier rows whose label window ends before the
fold starts minus an embargo of 5 sessions (purging: label end = T+1+h). LightGBM uses early
stopping on the last 10% of its training dates (same purge between that slice and the rest).
Fixed hyperparameters, no tuning:
- Ridge: alpha = 1000 on the rank features (all rows equal weight).
- LightGBM: 31 leaves, learning rate 0.03, up to 1000 trees, min 2000 rows per leaf,
  feature/bagging fraction 0.8, lambda_l2 = 10, seed fixed.
- Linear combination baseline: each feature's sign from its training-period mean daily IC
  with the target, equal weights on the signed rank features.

**Candidates (registered before computing): 9 -> cumulative 128.**
C6-01..03 linear combination (h = 1, 5, 20); C6-04..06 ridge; C6-07..09 LightGBM.
Statistic: daily rank IC of the out-of-sample prediction with the raw `fwd_cc_h`, Newey-West
t (5 lags; 10 for h = 5; 25 for h = 20). Economics: decile long-short and long-only, rebalanced
every h sessions, turnover-based costs (Phase 4 code).

**Promotion (all required).** BH q = 0.10 over the registry (128); |t| >= 3; same sign in
>= 5 of the 7 out-of-sample years and both halves (2019-01..2022-05, 2022-06..2025-11);
liquid sub-universe (>= $5M/day) IC same sign with |t| >= 2; long-short positive after costs.
Also reported, not a criterion: whether ML beats the linear combination after costs.

**Feature importance.** Permutation importance on the out-of-sample folds only, for h = 5
(each feature shuffled within each date; drop in mean IC), ridge and LightGBM.

**Kill.** Failing any criterion rejects; no feature, target or hyperparameter changes after
results.

**Output.** `reports/06_ml.md`, figures, registry rows C6-01..09.

**Outcome (2026-12-01): 0 of 9 promoted** -> `reports/06_ml.md` (+ `06_ml_checks.md`).
Out of sample 2019-2025 the models reach rank IC +0.013..+0.023 (best t 2.91, ridge h=1; 5-7 of
7 years positive), the strongest of the program, but decile long-short spreads are only
0.5-2.6 bps/day gross and negative after costs (best LightGBM h=20: -0.7 L/S, +0.3 long-only).
Not significant after BH (p_bh >= 0.129). Diagnostics: portfolio code verified (oracle +395,
random 0 bps/day); the models lean on low volatility, which ranks well (IC 0.028) but pays
little (0.8 bps/day). 12-1 momentum alone (IC 0.023, 7.5 bps/day gross) was not a registered
candidate: HYPOTHESIS only. Registry cumulative 128. Next: Phase 7. Stop for review.

## Phase 7: unified model and portfolio simulation (2026-12-01)

**Decision (user, 2026-12-01).** No candidate was promoted in Phases 3-6. The user chose to
pre-register ONE hypothesis and spend the holdout on it. Chosen (by Claude, stated reason):
the Phase 6 LightGBM model with the 20-session target (C6-09): it came out of the full
registered pipeline, it is the brief's "one unified model" (it already combines all features,
12-1 momentum included), and it was the best after costs. 12-1 momentum alone is NOT chosen:
it was seen in a diagnostic after the results.

**Forecast.** C6-09 exactly (features, target, fixed parameters, early stopping). Phase 7
uses its walk-forward out-of-sample predictions 2019-01..2025-11 (regenerated with the Phase 6
code; must reproduce C6-09's mean IC). For Phase 8 one final model is trained on all in-sample
data (purged before the holdout) and never retrained.

**Portfolio construction (fixed now).**
- Long-only (realistic): 4 tranches, each rebalanced every 20 sessions (offsets 0/5/10/15);
  a tranche holds the 30 highest predictions of its rebalance day T, equal weight, bought at
  the close of T+1 (returns from T+2). Position limits: <= 5% of the tranche; <= 2% of the
  name's 60-day median dollar volume per trade (excess stays in cash). Holdings drift with
  their returns between rebalances.
- Long/short (research only, no borrow cost): long top 30, short bottom 30, same rules.
- Costs: bucket round trip (15/30/75 bps) per trade, plus slippage 5 bps per 1% of ADV traded.
- Capital: $1M (main), capacity checked at $10M and $100M.
- Benchmarks: XIU (total return) and the equal-weighted universe.

**Metrics.** Annualized return and vol, Sharpe with a 95% CI (Lo 2002), max drawdown,
turnover, capacity, excess return vs XIU with Newey-West t, deflated Sharpe ratio (Bailey &
Lopez de Prado) with N = 128 trials and the variance of Sharpe ratios across the registry's
persisted daily net series. No parameter here is changed after seeing results.

## Phase 8: the one-shot holdout (pre-registered 2026-12-01, before Phase 7 results)

**C8-01.** The Phase 7 long-only portfolio, driven by the final model, run once on
2025-12-01..2026-11-30 (labels inside the holdout only; nothing re-fitted, nothing tuned).
**Success requires both:** (1) holdout mean daily rank IC of the prediction with fwd_cc_20 > 0
with Newey-West t >= 2.0 (25 lags); (2) the long-only portfolio beats XIU after all costs over
the holdout (total return). Anything else = failure, reported as is. The deflated Sharpe ratio
is reported but not a criterion (12 months is too short for it to be decisive).

**Phase 7 outcome (2026-12-01)** -> `reports/07_portfolio.md`. C6-09 predictions regenerated
exactly (IC 0.01762). Long-only $1M after costs, 2019-2025 (walk-forward, inside the
in-sample period, so optimistic): 12.8%/yr, vol 24.4%, Sharpe 0.62 [-0.13, 1.36], max DD -51%,
turnover 17x/yr, costs 4.6%/yr; XIU 15.2%/yr, Sharpe 0.93, max DD -36%. Excess vs XIU -0.18
bps/day (t=-0.07). Deflated Sharpe 0.00 (pre-registered variance; null version 0.16).
Capacity: $10M similar, $100M only 37% invested. Long/short -3.2%/yr. Two simulator bugs found
and fixed before these numbers (leverage when ADV-capped sales left old positions; delisted
holdings never paid out), each with a test shown to fail without the fix. Final model saved
(trained 2017-01-03..2025-10-23, 117 trees). Next: Phase 8, C8-01 once. Stop for review.

**Phase 8 outcome (2026-12-01): C8-01 FAILS both criteria** -> `reports/08_holdout.md`.
Holdout IC +0.035 (t=1.12, needed >= 2); long-only -23.9% vs XIU +14.9% after costs (max DD
-41% vs -8%). Frozen model sha256 35fdd2c5998cac08...; the refactored builders reproduced the
in-sample panel and features exactly before the run. Post-mortem (after the verdict, changes
nothing, `08_holdout_postmortem.md`): the top-30 picks were extreme momentum, high-vol names
(median 12m +162%, vol 65%), mostly junior miners; deciles 2-9 ranked in order but the top
decile crashed. Program verdict: `reports/FINAL.md`. The holdout is spent.

## US replication (pre-registered 2026-12-01, before any US data is downloaded)

**Question.** Do the effects that were real in Canada but too small for Canadian costs pay in
US stocks, where trading costs are far lower and the universe ~10x larger? The US data has
never been used in this program, so this is an out-of-sample test of fixed hypotheses.

**Data.** EODHD US, prices from 2007 (2008 on usable), common stocks on NYSE, NASDAQ, NYSE
American (incl. "NYSE MKT"/"AMEX"), Cboe BZX ("BATS"), NYSE Arca, active AND delisted; plus
SPY, IWM, QQQ and the 11 sector SPDRs. Same raw store + clean layer + gate as Canada, adapted
only where markets differ: NYSE holiday calendar (incl. Juneteenth from 2022 and special
closures: 2012-10-29/30, 2018-12-05, 2025-01-09); independent checks against the earlier
Yahoo US cache (survivors) instead of BlackRock XIC.

**Fixed US substitutes (no other change to any hypothesis).**
- Benchmark XIU -> SPY. Sector ETFs -> the 11 sector SPDRs (nearest by trailing correlation).
- Universe: price >= $5 and 60-day median dollar volume >= $10M (US liquid floor), common
  stocks, USD. Liquid sub-universe check: >= $50M/day.
- Costs (round trip by 60-day median dollar volume): >= $500M 4 bps; $100-500M 6 bps;
  $25-100M 12 bps; $10-25M 25 bps; slippage 5 bps per 1% of ADV. Assumes a USD account
  (no currency conversion); a CAD account at a retail broker adds FX costs not modelled.
- Periods: US in-sample 2017-01-03..2025-11-28 (same as Canada); US holdout
  2025-12-01..2026-11-30, locked, one shot for anything promoted.

**Candidates (31), exact Canadian definitions:** U-01 = C3-21 (overnight minus intraday);
U-02..U-25 = C4-01..24 (residual reversal, 4 models x 2 lookbacks x 3 outcomes);
U-26/27 = C4-25/26 (pairs); U-28 = C5-41 (stressed-minus-calm of the 5-day market+sector
reversal, HMM on SPY features); U-29..31 = C6-07..09 (LightGBM walk-forward, h = 1/5/20).

**Promotion.** Same as Canada (|t| >= 3, years and halves, liquid sub-universe, positive after
costs) with Benjamini-Hochberg q = 0.10 over the 31 US tests (a fresh data set; the Canadian
registry's count is reported alongside). Anything promoted gets one shot on the US holdout with
the Phase 8 style rule written before it is run.

### US data gate result (2026-12-01)

Download: 18,258 tickers with prices (5,883 active, 12,375 delisted), 33.7M bars 2007-01-03..
2026-11-30; 4,350 delisted codes have no bars since 2007 (gone before the window). The first
clean build failed the gate; three US-specific defects were found and fixed in `build_clean.py`
before any research used the data (report: `reports/us/00_data_audit.md`):

1. **Volume basis is inconsistent.** EODHD's US volume is usually split-adjusted (AAPL 2020) but
   sometimes as traded (SOS 2022 1:50, confirmed 20x vs Yahoo for its 2026 split). Dollar
   volume was inflated by the split ratio for such names (SOS: "$40B/day" as a penny stock).
   Each verified split >= 1.5x is now judged from the volume jump across it: adjusted 3,271,
   as traded 293 (corrected), ambiguous 554 (liquidity takes the lower of the two readings).
2. **Another market's prices under US codes.** Delisted-only codes carrying foreign listings
   (VPI ~64,000 won-like, HSBA in pence, Kuwaiti/Colombian/Philippine names) or a future
   (GC.US gold): closes on whole units >= 10% of the time, or median > $1,000. 727 codes
   excluded (ticker-level foreign_mixed). Active codes trusted (BRK-A, NVR legitimately whole).
3. **Exchange test symbols** (ZVZZT, NTEST, ATEST...): 41 excluded.

Also: renamed companies are stored under both codes (BK/BNY, EQR/VMRK, FB_old/META); copies a
cent apart failed the 2bp month test, so a pair verified in one month is now tested at 0.2% in
its other months (residual double counting 0.025% of universe days, all genuine spin-off
splices). Gate after fixes: SPY/IWM/QQQ/XLK/AAPL/MSFT match the NYSE calendar exactly (2,995
sessions, none missing or extra); Yahoo price returns differ by > 0.5% on 0.022% of 4.4M liquid
ticker-days; universe 1,600-2,300 names a year, 33% of in-sample names later delisted.
Known limit: a recycled delisted code carrying another company's prices at ordinary US price
levels (e.g. Grand Casinos, gone in the 1990s, with bars to 2020) cannot be detected.
These rules also apply to any future Canadian rebuild (the restored Canadian files are unchanged).

### US replication outcome (2026-12-01)

0 of 31 promoted; the US holdout is not used. Closest: U-01 overnight-minus-intraday t = 2.60
(BH p 0.009, +4.5 bps/day after cost) below the |t| >= 3 bar; best reversal t = 2.89 but negative
after costs; Canada's near-misses weakened (C5-41 3.71 -> 1.94, C3-21 3.55 -> 2.60). Canadian vs
US t correlate 0.69, 28/31 US signs positive: weak common effects, none tradable.
Report: `reports/us/US_REPLICATION.md`.

## Phase 9: many weak signals, combined and traded cost-aware (pre-registered 2026-12-01, before any code or result)

**Question.** Phase 4 tested each reversal signal alone, as a decile book fully replaced every
session; gross edges of 1-6 bps/day were eaten by ~2 full turnovers a day. The approach in the
brief combines many weak signals and trades only when the change is worth its cost. Does a
combined signal, traded with no-trade bands, keep enough of the gross edge to be positive after
costs? US first (lower costs, unused holdout); then Canada in-sample.

**Signals (8, fixed, no selection).** Phase 4's reversal definitions, data up to close T:
reversal_signal (L = 1 and 5) of M0 raw returns, M1 market residual, M2 market + nearest sector
ETF residual, M3 PCA-5 residual (`src/signals/residuals.py`, unchanged).

**Combination (walk-forward, causal).** Each session T, each signal is ranked cross-sectionally
to (-0.5, 0.5) (missing -> 0, as `rank_normalize`). Weight b_k(T) = mean daily rank IC of signal k
against fwd_cc_1 (close T+1 -> close T+2) over the trailing 252 signal dates whose labels are
complete by close T (signal dates <= T-2); negative weights allowed. Composite S(T) = sum b_k x
rank_k. Scored from the first date with 252 IC days (~2018-01); in-sample evaluation 2018-01-02..
2025-11-28.

**Portfolio (decided at close T on S(T), traded at close T+1, earns from close T+1).**
Universe as `load.py`. Equal weight within each leg, resized daily (all |weight changes| pay
cost). A held name that leaves the universe or stops trading is sold at its last close.
- C9-01 (control, no band): long top decile of S, short bottom decile, fully reset each session.
- C9-02 (narrow band): enter long in the top 10%, hold until it falls out of the top 30%; shorts
  mirror (enter bottom 10%, exit above the bottom 30%).
- C9-03 (wide band): enter top 10%, hold until below the median; shorts mirror.
- C9-04 (long-only, wide band): the long leg of C9-03 only; statistic = daily net return minus
  SPY (or XIU for Canada).
Capital: $1M per leg. Costs: half the market's round-trip bucket cost (by 60-day median dollar
volume on T) per unit traded, plus slippage 5 bps per 1% of ADV traded; borrow 1%/yr on the
short notional. Quarantined/missing returns count as 0.

**Promotion (unchanged bar).** Newey-West (5 lags) t of the daily net return >= 3; BH q = 0.10
over the market's cumulative registry (US: 31 + 4; Canada: 129 + 4); same sign in >= 6 of 8
years and both halves (split 2022-01-01); the same rule run on the liquid sub-universe (US
>= $50M/day, Canada >= $5M/day) same sign with |t| >= 2; mean net > 0. Reported alongside:
gross, costs, turnover, average names per leg, and the cost saved vs the control.

**Holdout (US only; the Canadian holdout is spent).** If any of C9-01..04 is promoted on US
in-sample, the promoted one with the highest t gets one run on 2025-12-01..2026-11-30, the same
rules continuing causally (weights keep updating from trailing data). Pass: mean daily net
(C9-04: net minus SPY) > 0 with Newey-West t >= 2. Nothing else is run on the holdout.

**Canada.** The same four definitions with Canadian costs and universe, in-sample only. A
promotion there cannot be confirmed on spent data; it would justify only a forward paper record.

### Phase 9 outcome (2026-12-01)

0/4 promoted in both markets; the US holdout stays unused. US net (bps/day): C9-01 -23.4,
C9-02 -15.9, C9-03 -11.5, C9-04 -6.4; Canada -79.9 / -51.2 / -34.0 / -15.9. The composite is
negative even before costs (US -3.1, Canada -1.4 to -1.8 bps/day gross): walk-forward IC weights
estimated from daily rank ICs of ~0.003 are noise and flip sign. Bands work as designed (US costs
20.3 -> 8.8 bps/day), but on the best single US signal (post hoc) the widest band still nets
-1.0 bps/day (t -0.4). Reports: `reports/us/09_combine.md`, `reports/09_combine.md`.

## Phase 10: broad pattern mining, found in Canada, confirmed in the US (pre-registered 2026-12-01, before any download, code or result)

**Question.** Collect a much wider set of inputs (own price/volume transforms, cross-asset series,
sector-relative moves, dividend/split/listing facts), generate every feature mechanically, and
search them all. Does anything predict 5- or 20-day excess returns strongly enough to survive a
false-discovery correction, an untouched later Canadian period, the independent US market and a
long-only trade test with costs? Lower turnover (5-20 day holds) is required because every
1-day edge so far was smaller than its costs.

**New data (one download, ~50 EODHD requests).** Daily EODHD `eod` for these US-listed series
(returns from `adjusted_close`), stored in `research/quant/data/eodhd_xasset.duckdb`:
- commodities and miners: GLD, SLV, PPLT, USO, UNG, CPER, URA, DBA, DBC, GDX, GDXJ, SIL, XME,
  COPX, LIT, XOP, OIH
- rates and credit: TLT, IEF, SHY, TIP, LQD, HYG
- currencies: UUP, FXC, FXE, FXY, FXA
- volatility: VIX.INDX (index level; change in level)
- equity regions and styles: EEM, EFA, EWC, EWJ, FXI, IWM, QQQ, MTUM, USMV, IWD, IWF
- sectors: XLE, XLB, XLF, XLK, XLU, XLV, XLY, XLP, XLI, XLRE, XLC, KRE, SMH, XBI
A series that is unavailable, or fails its check (gaps > 3 NYSE sessions after 2015, or one-day
moves beyond 25% that reverse), is dropped and the drop is reported; none is replaced.
Series are aligned to each market's session calendar as of the last close <= T (a day the
series did not trade counts as a 0 return).

**Features (all from data up to close T; generated by code, not chosen).**
- A. Own price/volume: total return over 1, 2, 3, 5, 10, 20, 40, 60, 120, 252 sessions and
  252 skipping the last 21; volatility over 5, 10, 20, 60, 120; vol ratio 5/60 and 20/120;
  60-day skew and kurtosis; 20-day max and min daily return; distance to the 10/20/50/100/200-day
  average; distance to the 252-day high and low; position in the 252-day range; volume ratio
  1/20, 5/60, 20/120; Amihud illiquidity 20 and 60; log 60-day dollar volume; cumulative overnight
  and intraday return over 5 and 20; share of up days over 20; mean close location in the
  day's range over 5 and 20; 60 and 252-day beta to the equal-weighted universe; 60-day
  idiosyncratic volatility; market-residual return over 5, 20 and 60.
- B. Cross-asset: for each series X, the stock's 252-day beta to X (min 150 common days), and that
  beta times X's return over 1, 5 and 20 sessions.
- C. Sector-relative: return minus its sector's equal-weighted return over 5, 20, 60; the sector's
  own return over 20, 60, 120 (Canada: XIC sector; US: nearest sector SPDR by trailing
  correlation, as Phase 4).
- D. Corporate facts: trailing 12-month dividend yield; sessions since last dividend; sessions
  since last split; reverse split within 252 sessions; sessions since first bar (listing age).

**Labels.** fwd_cc_5_xs and fwd_cc_20_xs (close T+1 -> T+1+h, minus the benchmark), from the
existing panels.

**Stage 1, discovery: Canada 2017-01-03..2021-12-31 only.**
- Every feature x horizon: daily cross-sectional rank IC; Newey-West t with h lags.
- Survivor: BH q = 0.05 over all feature x horizon tests in this stage, and |t| >= 3. The sign
  found here is fixed from now on.
- Also two LightGBM models (Phase 6 fixed parameters) on all features, labels = per-date rank
  of fwd_cc_5_xs and fwd_cc_20_xs. Trained on 2017-01..2021-05 with early stopping on
  2021-07..2021-12, a 20-session purge between them. Frozen after Stage 1.

**Stage 2, validation (data Stage 1 never saw).** Each survivor and each frozen model must, in
BOTH:
- Canada 2022-01-03..2025-11-28,
- US 2017-01-03..2025-11-28 (identical feature definitions; the Canadian-trained models are
  applied to US features unchanged),

show the same sign with a one-sided Holm-adjusted p < 0.05, counted across all Stage-1 survivors
plus the models, each market separately. Passing both = confirmed.

**Stage 3, trade test.** Composite = equal-weighted average of the confirmed features' signed
per-date ranks (no fitted weights: Phase 9 showed estimated weights chase noise). If a model is
confirmed, its prediction is a separate composite.
- Each composite trades a long-only book: enter the top 10%, exit when it leaves the top 30%,
  equal weight, decided at close T and traded at close T+1, $1M.
- Costs as Phase 9: half the round-trip bucket + 5 bps per 1% ADV.
- Benchmark XIU / SPY. Pass: daily net excess > 0 with Newey-West t >= 2 in BOTH Canada
  2022-01..2025-11 and US 2017-01..2025-11.

**Stage 4, holdout (one shot).** The passing composite with the higher US t runs once on the US
holdout 2025-12-01..2026-11-30, same rules, features computed causally. Pass: net excess over
SPY > 0 with Newey-West t >= 2. A Canadian edge can only be confirmed by a forward paper record
(Canadian holdout spent).

**Registry.** Stage-1 tests are recorded as one family row per horizon (number of tests,
survivors) in `registry/candidates.csv`. Each Stage-2/3 test gets its own row in both
registries.

**Known weaknesses, stated in advance.** Canada 2017-2025 was used by Phases 3-9 (on far fewer
features); the 2022-2025 validation window was part of that, so the US confirmation is the
cleaner test. About 294 Canadian names a day makes single-feature ICs noisy.

### Phase 10 outcome (2026-12-01)

Stage 1: 31/512 survivors (low volatility / lottery family dominant). Stage 2: only illiquidity
(Amihud 20/60, 5 days) confirmed in both markets; low-vol faded in Canada after 2021; the frozen
LightGBM models were strong in the US (t 5.1/4.8) but failed in Canada 2022-2025. Stage 3: the
confirmed composite (most liquid stocks) earns +0.85 bps/day vs XIU (t 1.3) and -0.85 vs SPY
(t -1.5): fails. US holdout unused. Report: `reports/10_mining.md`.

## Phase 11 (pre-registered 2026-12-01): cross-asset trend on ETFs, as a diversifier next to XIU

**Question.** Does time-series trend following across asset classes (the documented core of
early Renaissance and of managed futures: Moskowitz, Ooi & Pedersen 2012; Hurst, Ooi & Pedersen
2017), run on liquid US-listed ETFs with retail costs, earn a positive return after costs, and
does adding it to XIU improve XIU's risk-adjusted return? Success is judged as a diversifier, not
as beating XIU outright.

**Data.** The 48 tradeable ETFs that passed the Phase 10 quality check (VIX.INDX is an index, not
tradeable, and is excluded), daily `adjusted_close` from `data/eodhd_xasset.duckdb`; XIU.TO from
`data/eodhd_canada.duckdb`; SPY from `data/eodhd_us.duckdb`. No new downloads. An ETF enters once
it has 260 sessions of history. Groups (equal risk per group): commodities (GLD SLV PPLT USO UNG
URA DBA DBC GDX SIL XME COPX LIT OIH), rates and credit (TLT IEF SHY TIP LQD HYG), currencies
(UUP FXC FXE FXY FXA), equity regions and styles (EEM EFA EWC EWJ FXI IWM QQQ MTUM USMV IWD
IWF), sectors (XLE XLB XLF XLK XLU XLV XLY XLP XLI KRE SMH XBI).

**Rules (fixed in advance, no parameter search).** Decided at the last close of each month T,
traded at the close of the next session, held to the next month end.
- Signal per ETF: s = mean of sign(return over 21, 63, 252 sessions), in [-1, 1].
- Risk scaling: weight = s x (1 / its 60-session volatility), each group's weights scaled so
  every group (with any ETF in it) has the same sum of |risk|; the whole book then scaled so its
  ex-ante volatility (60-session covariance) is 10% a year, gross exposure capped at 2x capital.
- Variants (Holm across 3):
  - T11-01 long/short (primary).
  - T11-02 long-only: negative signals are 0 (that capital sits in cash), gross cap 1x.
  - T11-03 12-month sign only (s = sign(252-session return)), long/short.

**Costs and financing (USD).** Trading cost one-way 5 bps for ETFs with trailing 60-session median
dollar volume >= $100M, 15 bps otherwise, plus 5 bps per 1% of ADV traded (book size $1M).
Cash earns the 1-3y Treasury rate proxied by SHY's daily total return; borrowed capital (long
exposure above 1x capital) pays that rate + 1% a year; short positions pay 1% a year borrow and
their proceeds earn nothing.

**Period.** 2008-01-02..2025-11-28 (first full year with 252-session signals). Halves: 2008-2016 and
2017-2025-11. Post-publication check: 2013-2025-11. The 2025-12-01..2026-11-30 year is reported
separately as a holdout (one year cannot reach t >= 2 at 10% vol; reported, not decisive).

**Pass (each variant, all of):**
1. Net return over cash (SHY) > 0 with Newey-West t >= 2 (21 lags, daily) over 2008-01..2025-11,
   one-sided Holm-adjusted p < 0.05 across the 3 variants.
2. Net excess over cash > 0 in both halves and in 2013-2025-11.
3. Diversifier test, monthly, in CAD (strategy USD returns converted with FXC): a 60% XIU / 40%
   strategy mix rebalanced monthly has a higher Sharpe than XIU alone over 2008-01..2025-11,
   one-sided p < 0.05 by stationary block bootstrap (mean block 6 months, 10,000 draws).
   Also reported, not decisive: correlation with XIU and with SPY; mix drawdown vs XIU's;
   behaviour in 2008, 2020 and 2022.

**Registry.** C11-01..03 in `registry/candidates.csv` (the test is on US-listed ETFs for a Canadian
holder, so it is recorded in the Canadian registry only).

**Known weaknesses, stated in advance.** Trend following is a published, well-known strategy; its
literature reports weaker results after about 2012, so a pass would likely be modest. Only 48
ETFs, most starting 2007-2011, and 14 equity-sector ETFs are highly correlated (the group-equal
risk rule limits that). ETF returns include the funds' fees and, for commodity ETFs, futures
roll costs, which is realistic for this holder. The Phase 10 quality check looked at these series
but no trend statistic was computed on them before this registration.

### Phase 11 outcome (2026-12-01)

0/3 pass. Net excess over cash 2008-2025: -2.7%/yr (t -1.5) long/short 1-3-12m, +0.8%/yr (t 0.6)
long-only, +0.0%/yr (t 0.0) 12-month; trading costs 1.2-3.1%/yr against a gross edge near zero.
The 60/40 XIU mix passed for two variants, but a post-hoc check shows that is the US-dollar
exposure (plain USD cash mixes better, Sharpe 0.96 vs 0.81-0.91); in USD terms trend adds
nothing over Treasuries. Report: `reports/11_trend.md`.
