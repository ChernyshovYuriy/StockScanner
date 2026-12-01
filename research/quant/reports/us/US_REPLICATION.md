# US replication: the Canadian hypotheses on US stocks

Generated 2026-12-01. Plan, pre-registered before any US data was downloaded: `docs/PLAN.md`
("US replication"). Data gate: `reports/us/00_data_audit.md`; per-phase reports in `reports/us/`;
registry `registry/candidates_us.csv`.

## Question

Do the effects that were real in Canada but too small for Canadian costs pay in US stocks, where
costs are far lower (4-25 bps round trip vs 15-75) and the universe is larger (1,600-2,300 names a
day vs ~250)? The 31 hypotheses were fixed in advance with their exact Canadian definitions; only
the market substitutes changed (SPY for XIU, sector SPDRs, $5 / $10M universe, US costs).

## Method

- EODHD US, active and delisted common stocks, 2015-2026 clean layer (same rules as Canada, plus
  three US fixes found by the gate: volume basis across splits, foreign-priced codes, test symbols).
- In-sample 2017-01-03..2025-11-28 (2,240 sessions, 4.19M ticker-days). US holdout 2025-12..2026-11
  untouched.
- Same promotion rule as Canada: |t| >= 3 (Newey-West), Benjamini-Hochberg q = 0.10 over the 31 US
  tests, same sign in most years and both halves, holds in the liquid sub-universe (>= $50M/day),
  positive after costs.
- Commands: `QUANT_MARKET=us python -m research.quant.src.phase3_calendar` (QUANT_ONLY=C3-21),
  `phase4_statarb` (all 26), `phase5_regimes` (QUANT_ONLY=C5-41), `phase6_ml`
  (QUANT_ONLY=C6-07,C6-08,C6-09).

## Results

**0 of 31 promoted.** Nothing goes to the US holdout.

| US id   | test   |   t CA |   t US |   p_bh US |   net bps/day US | US result   |
|:--------|:-------|-------:|-------:|----------:|-----------------:|:------------|
| U-01    | C3-21  |  3.551 |  2.602 |     0.009 |              4.5 | rejected    |
| U-02    | C4-01  |  1.422 |  1.877 |     0.235 |            -27.1 | rejected    |
| U-03    | C4-02  | -0.227 |  0.508 |     0.759 |            -21.7 | rejected    |
| U-04    | C4-03  |  0.729 |  1.728 |     0.251 |             -1.9 | rejected    |
| U-05    | C4-04  | -0.885 |  0.993 |     0.577 |            -25.6 | rejected    |
| U-06    | C4-05  |  0.029 |  1.233 |     0.429 |             -5.7 | rejected    |
| U-07    | C4-06  |  1.298 |  1.582 |     0.256 |             -1.6 | rejected    |
| U-08    | C4-07  |  1.861 |  2.272 |     0.156 |            -27.1 | rejected    |
| U-09    | C4-08  | -0.578 | -0.162 |     0.89  |            -22.9 | rejected    |
| U-10    | C4-09  |  0.823 |  1.22  |     0.429 |             -2.6 | rejected    |
| U-11    | C4-10  | -0.758 |  0.405 |     0.759 |            -26.5 | rejected    |
| U-12    | C4-11  |  0.211 |  0.615 |     0.727 |             -7.1 | rejected    |
| U-13    | C4-12  |  1.715 |  1.634 |     0.251 |             -2.2 | rejected    |
| U-14    | C4-13  |  2.382 |  1.977 |     0.235 |            -27   | rejected    |
| U-15    | C4-14  | -0.219 |  0.138 |     0.89  |            -22.7 | rejected    |
| U-16    | C4-15  |  0.462 |  1.815 |     0.235 |             -2.5 | rejected    |
| U-17    | C4-16  | -0.932 |  0.453 |     0.759 |            -26.2 | rejected    |
| U-18    | C4-17  | -0.848 |  0.696 |     0.691 |             -6.7 | rejected    |
| U-19    | C4-18  |  0.887 |  1.678 |     0.251 |             -2.1 | rejected    |
| U-20    | C4-19  |  2.01  |  2.889 |     0.104 |            -25.2 | rejected    |
| U-21    | C4-20  | -0.243 |  0.888 |     0.587 |            -22.3 | rejected    |
| U-22    | C4-21  |  1.047 |  2.435 |     0.134 |             -3   | rejected    |
| U-23    | C4-22  | -1.905 |  0.878 |     0.587 |            -25.2 | rejected    |
| U-24    | C4-23  | -1.054 |  0.857 |     0.587 |             -6.9 | rejected    |
| U-25    | C4-24  |  1.741 |  1.821 |     0.235 |             -1.5 | rejected    |
| U-26    | C4-25  | -1.389 | -0.382 |     0.759 |             -0.1 | rejected    |
| U-27    | C4-26  |  0.088 |  0.389 |     0.759 |              0.1 | rejected    |
| U-28    | C5-41  |  3.705 |  1.94  |     0.216 |                  | rejected    |
| U-29    | C6-07  |  0.893 | -0.149 |     0.89  |            -19.6 | rejected    |
| U-30    | C6-08  |  2.565 |  0.619 |     0.725 |             -3   | rejected    |
| U-31    | C6-09  |  1.637 |  1.931 |     0.216 |              3.7 | rejected    |

`t` = Newey-West t of the pre-registered statistic (Canada from `registry/candidates.csv`);
`net bps/day` = decile long-short after costs (U-01: market overnight-minus-intraday edge after
cost; U-28 is a conditional difference, no stand-alone P&L).

- **Closest: U-01, overnight minus intraday.** t = 2.60 (Canada 3.55), BH-adjusted p = 0.009,
  same sign 7 of 9 years, both halves agree, +4.5 bps/day after cost — but below the t >= 3 bar and
  weaker in the liquid sub-universe (t = 2.03). Rejected by the rule fixed before the test.
- **Residual reversal (U-02..25)** is directionally present: 22 of 24 positive, best t = 2.89 (1-day
  PCA-5 residual, next open->close). Gross edge 1-6 bps/day; every long-short loses after costs
  (-1.5 to -27 bps/day). Even at US costs, daily turnover eats it.
- **Pairs (U-26/27):** no edge (t = -0.38 / 0.39).
- **Canada's best near-miss, the regime-conditioned reversal (U-28)**, fell from t = 3.71 to 1.94.
- **LightGBM (U-29..31):** no edge at 1 and 5 days; 20 days t = 1.93, +3.7 bps/day after costs,
  not significant.
- Across the 31 tests, Canadian and US t-statistics correlate 0.69 and 28 of 31 US signs are
  positive: the same weak effects exist in both markets, but none is large enough to clear the bar.
  The two Canadian near-misses (t >= 3.5) both weakened in the US, which is what selection on noise
  predicts.

Hypotheses:

- U-01 (C3-21): Market overnight (close->open) minus intraday (open->close) return
- U-02 (C4-01): 1-day raw return reversal -> open T+1 -> close T+1 (rank IC; decile L/S)
- U-03 (C4-02): 1-day raw return reversal -> close T+1 -> T+2 (rank IC; decile L/S)
- U-04 (C4-03): 1-day raw return reversal -> close T+1 -> T+6 (rank IC; decile L/S)
- U-05 (C4-04): 5-day raw return reversal -> open T+1 -> close T+1 (rank IC; decile L/S)
- U-06 (C4-05): 5-day raw return reversal -> close T+1 -> T+2 (rank IC; decile L/S)
- U-07 (C4-06): 5-day raw return reversal -> close T+1 -> T+6 (rank IC; decile L/S)
- U-08 (C4-07): 1-day market residual reversal -> open T+1 -> close T+1 (rank IC; decile L/S)
- U-09 (C4-08): 1-day market residual reversal -> close T+1 -> T+2 (rank IC; decile L/S)
- U-10 (C4-09): 1-day market residual reversal -> close T+1 -> T+6 (rank IC; decile L/S)
- U-11 (C4-10): 5-day market residual reversal -> open T+1 -> close T+1 (rank IC; decile L/S)
- U-12 (C4-11): 5-day market residual reversal -> close T+1 -> T+2 (rank IC; decile L/S)
- U-13 (C4-12): 5-day market residual reversal -> close T+1 -> T+6 (rank IC; decile L/S)
- U-14 (C4-13): 1-day market+sector residual reversal -> open T+1 -> close T+1 (rank IC; decile L/S)
- U-15 (C4-14): 1-day market+sector residual reversal -> close T+1 -> T+2 (rank IC; decile L/S)
- U-16 (C4-15): 1-day market+sector residual reversal -> close T+1 -> T+6 (rank IC; decile L/S)
- U-17 (C4-16): 5-day market+sector residual reversal -> open T+1 -> close T+1 (rank IC; decile L/S)
- U-18 (C4-17): 5-day market+sector residual reversal -> close T+1 -> T+2 (rank IC; decile L/S)
- U-19 (C4-18): 5-day market+sector residual reversal -> close T+1 -> T+6 (rank IC; decile L/S)
- U-20 (C4-19): 1-day PCA-5 residual reversal -> open T+1 -> close T+1 (rank IC; decile L/S)
- U-21 (C4-20): 1-day PCA-5 residual reversal -> close T+1 -> T+2 (rank IC; decile L/S)
- U-22 (C4-21): 1-day PCA-5 residual reversal -> close T+1 -> T+6 (rank IC; decile L/S)
- U-23 (C4-22): 5-day PCA-5 residual reversal -> open T+1 -> close T+1 (rank IC; decile L/S)
- U-24 (C4-23): 5-day PCA-5 residual reversal -> close T+1 -> T+2 (rank IC; decile L/S)
- U-25 (C4-24): 5-day PCA-5 residual reversal -> close T+1 -> T+6 (rank IC; decile L/S)
- U-26 (C4-25): Pairs, distance method: 20 closest same-sector pairs, open at 2 std, close at mean
- U-27 (C4-26): Pairs, distance + Engle-Granger p<0.05: 20 closest cointegrated same-sector pairs
- U-28 (C5-41): Regime x C4-18: its daily series, stressed minus calm
- U-29 (C6-07): LightGBM, fixed parameters, early stopping -> cross-sectional fwd_cc_1 (walk-forward, purged)
- U-30 (C6-08): LightGBM, fixed parameters, early stopping -> cross-sectional fwd_cc_5 (walk-forward, purged)
- U-31 (C6-09): LightGBM, fixed parameters, early stopping -> cross-sectional fwd_cc_20 (walk-forward, purged)

## Verdict

The approach does not find a tradable edge in US stocks either. The short-term reversal and
overnight effects are real but small, and the strongest Canadian results shrank out of sample.
As in Canada, holding the index (SPY) remains the benchmark nothing here beat.

## Limits

- US costs assume a USD account at a low-cost broker; a CAD retail account adds FX costs, which
  only makes every result worse.
- No point-in-time US sector source: sectors are the nearest sector SPDR by trailing correlation
  (as pre-registered).
- A delisted code reused for another company at ordinary US prices cannot be detected (see the
  data audit); its share of the universe is unknown but small next to 4.19M ticker-days.
