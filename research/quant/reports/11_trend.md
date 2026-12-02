# Phase 11: cross-asset trend on ETFs, as a diversifier next to XIU

Pre-registered in `docs/PLAN.md` (Phase 11, commit 67f9e6e). Code: `src/phase11_trend.py`.
Data: 48 US-listed ETFs (5 groups, equal risk per group), XIU.TO, SPY; no new downloads.
Main period 2008-01..2025-11 (4,534 sessions, 215 months). Costs: 5/15 bps one-way by liquidity
plus 5 bps per 1% of ADV on a $1M book; cash earns SHY; borrowing SHY + 1%; shorts 1%/yr.

## Result: 0 of 3 pass

| | C11-01 long/short 1-3-12m | C11-02 long-only 1-3-12m | C11-03 long/short 12m |
|---|---|---|---|
| Net excess over cash, %/yr | -2.7 | +0.8 | +0.0 |
| Volatility, %/yr | 7.8 | 5.2 | 7.3 |
| Sharpe of excess | -0.34 | 0.14 | 0.00 |
| Newey-West t (21 lags) | -1.50 | 0.64 | 0.02 |
| Holm p (one-sided) | 0.98 | 0.78 | 0.98 |
| 2008-2016 / 2017-2025 excess, %/yr | -1.2 / -4.2 | +0.8 / +0.7 | +0.9 / -0.8 |
| 2013-2025 excess, %/yr | -3.3 | +0.8 | +0.2 |
| Trading cost, %/yr | 3.1 | 1.2 | 1.3 |
| Turnover, x NAV/yr | 17.6 | 9.1 | 6.4 |
| 2008 / 2020 / 2022 excess | +2.9% / +2.4% / +5.6% | -6.4% / +3.9% / -3.3% | +0.2% / -8.7% / +12.1% |
| Mix 60% XIU / 40% strategy (CAD), Sharpe vs XIU 0.62 | 0.81 (p 0.091) | 0.86 (p 0.002) | 0.91 (p 0.015) |
| Holdout 2025-12..2026-11 excess (reported only) | -10.8% | -4.6% | +0.3% |
| Criterion 1 (t >= 2, Holm) / 2 (both halves, 2013+) / 3 (mix) | no / no / no | no / yes / yes | no / no / yes |

No variant earns a reliable return over cash. Criterion 1 fails for all three, so all three are
rejected. The 1-3-12 month long/short book loses money after costs: its signals flip often,
it trades about 17x its capital a year, and costs are about 3%/yr against a gross edge near zero.
The 12-month version made money in 2022 (+12%) but lost it in 2020 and later years.

## Why the mix test looked good (post-hoc check, not part of the decision)

Criterion 3 passed for C11-02 and C11-03, but the check below shows that comes from the
currency, not from trend. A Canadian holder of US-listed ETFs is long US dollars, and the US
dollar tends to rise against the Canadian dollar when Canadian stocks fall (2008, 2015, 2020).

| 40% of the mix held in | Corr. with XIU | Mix Sharpe (XIU alone 0.62) |
|---|---|---|
| US dollars in short Treasuries (SHY), CAD | -0.57 | **0.96** |
| C11-01, CAD | -0.57 | 0.81 |
| C11-02, CAD | -0.31 | 0.86 |
| C11-03, CAD | -0.48 | 0.91 |
| SHY kept in USD terms (no currency effect) | -0.12 | 0.71 |
| C11-01 / 02 / 03 in USD terms | -0.27 / +0.55 / -0.10 | 0.59 / 0.65 / 0.69 |

Plain US-dollar cash diversifies XIU better than any trend book. With the currency removed,
every trend mix is no better than mixing XIU with Treasuries. This US-dollar effect is a
post-hoc observation over one period. It lowers return (the mix compounds slower than XIU) and
it was not a pre-registered test.

## Conclusion

Retail cross-asset trend following on ETFs, the slow, published part of the Renaissance and
managed-futures toolkit, did not earn a return over cash after costs in 2008-2025, and it did not
diversify XIU better than holding US dollars. This matches the published finding that trend
returns were weak after about 2012. A futures-based version would cost less to trade, but the
gross edge before costs here is also near zero, so lower costs would not rescue it.
