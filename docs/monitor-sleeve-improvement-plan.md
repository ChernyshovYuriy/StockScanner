# Core Monitor sleeve improvement plan

## Diagnosis

The strongest evidence points to weak trade selection and payoff. The effect of buying at 9:45 a.m. or evaluating sells at 3:50 p.m. Eastern remains unmeasured.

- The dashboard screenshot showed $9,615.69 of equity on $9,999.99 of starting capital, a loss of $384.30, with $180.61 of unrealized stock gains. That leaves a negative $564.91 contribution outside open-stock P&L. The current paper ledger is needed to split that residual among closed stock trades, parked XIU, and valuation differences.
- The local paper ledger had transactions through October 26, 2026, before the positions shown in the screenshot. Its 45 closed trades netted −$208.67. The 22 stop exits lost $831.17, the six time stops lost $123.14, 13 giveback exits made $664.53, and four manual exits made $81.11. EMA21 pullbacks accounted for 36 exits and lost $320.04. Base breakouts made $82.75 across eight exits, a small sample.
- In the historical study, including open positions, the stock trades averaged −0.41% versus XIU over matched holding periods after modeled costs. The older paper sample averaged −0.71%. Both confidence intervals crossed zero. In the portfolio simulation, the strategy with cash parked in XIU returned +76.5% versus +104.6% for XIU buy-and-hold, with similar maximum drawdowns during that window. The period has been studied repeatedly and should be treated as development data. [Matched-trade results](../reports/idle_cash/01_trade_vs_xiu/summary.md) · [Portfolio results](../reports/idle_cash/FINAL_REPORT.md)

## Proposed work

### 1. Reconcile the paper account and fix execution bugs

Use a read-only copy of the current ledger to reconcile starting capital, realized and unrealized stock P&L, realized and unrealized XIU P&L, cash flows, and equity. Record the price and timestamp behind every holding mark. Use the latest valid daily close for off-hours XIU valuation. Keep unpriced holdings visible and clearly mark equity as incomplete or identify the fallback mark used.

Preserve quote timestamps and enforce a documented freshness limit before recording virtual fills. Recheck the exchange session at execution, including immediately before parking cash. Consume portfolio and sector slots only after a candidate passes quote, stop, sizing, and buying-power checks. These fixes address incorrect fills and skipped candidates. Measure their effect independently of strategy changes. [Dashboard valuation](../dashboard_positions.py) · [Buy candidate allocation](../virtual_buy.py) · [Monitor execution](../position_monitor.py)

### 2. Rebuild the baseline with EODHD daily data

Replay the current end-of-day screener and entry queue, eight-position limit, sector cap, position sizing, planned stops, giveback and time stops, and idle-cash parking. Record both checked-in rules and proposed bug fixes explicitly so their impact can be attributed. Use the exchange calendar and the listings eligible on each date, including delisted names where reliable data exists. Flag stale or unresolved marks and quantify their impact rather than assuming a flat exit.

Use next-session open fills as the daily approximation for morning buys. A sell decision based on the completed daily close can first fill at the next executable price, modeled as the following open on daily data. Use consistent split handling for historical signals, stored stops, shares, and fills. Credit cash dividends consistently in portfolio total return and run a price-only reconciliation for the existing paper ledger. Include open positions at period boundaries and run realistic and adverse cost scenarios. [Existing backtest runner](../backtest_runner.py) · [Price-basis replay tests](../tests/test_monitor_eodhd.py)

### 3. Test candidate selection before tuning the clock

Run two independent comparisons against the baseline with sizing and exits held fixed.

1. Replace screener-days priority with a predefined ranking based on relative strength versus XIU and a minimum liquidity requirement. The current queue favors time on the screener, which can consume scarce slots without measuring whether the candidate has stronger relative performance.
2. Exclude EMA21 pullbacks in a separate variant. Report what happens to trade count, exposure, and spare cash as well as returns. The older losses justify testing the setup, while the small breakout sample limits conclusions about a replacement.

Track shortfall versus the planned trigger and remaining reward relative to risk at the actual fill. The existing 2R estimate can be a projection that ignores nearer resistance, and the Core monitor does not use it as a profit target. Treat any fill-time reward filter as a separate hypothesis. Prior fixed gap caps reduced returns in the historical comparison, so leave the cap disabled in the baseline. [Setup and intent generation](../auto_pipeline.py)

### 4. Test exit rules on identical entries

Compare the current near-close stop and percentage giveback against two separate variants. First, test an intraday stop whose level is known before the triggering bar. Second, test a giveback based on multiples of initial risk, where 1R is the distance from the actual entry fill to the initial stop. This puts profit protection on the same basis as position sizing.

Measure stop overshoot, maximum favorable and adverse excursion, and how much of each trade's peak gain the exit captures. Check how often an intraday exit would have preceded a recovery above the stop. Stop fills must account for gaps and modeled slippage. Giveback exits were the largest positive bucket in the older ledger, so measure whether a proposed replacement improves the full distribution rather than just the worst trades. Rerun any promising variant with portfolio constraints because earlier exits change cash and slot availability. [Current exit logic](../position_monitor.py)

### 5. Test scheduled execution with EODHD intraday data

The locally verified Canadian daily parquet contains 20.8 million rows spanning January 2008 to November 2026, with OHLCV, splits, dividends, and data-quality flags. The existing EODHD Monitor replay supplies the full day's bar in place of the 3:50 p.m. snapshot. It supports rule validation and daily comparisons. [Existing replay provider](../tests/test_monitor_eodhd.py)

EODHD documents five-minute history from October 2020 for non-US exchanges, with one-minute coverage varying by ticker and exchange. Pilot XIU and a representative set of Core holdings before downloading the full universe. Check entitlement, missing bars, bar timestamp conventions, Eastern-time conversion, and regular-session coverage. Intraday bars are raw, so use corporate-action data to keep fills, stops, and position records on a consistent basis. [EODHD intraday documentation](https://eodhd.com/financial-apis/intraday-historical-data-api)

Compare the open, 9:45 a.m., and one later morning entry with the same signal list and exit rule. Then fix entries and compare the 3:50 p.m. exit evaluation with the predefined alternative. Use completed bars at decision time and the next available bar as a fill proxy, with explicit costs. For intraday stop bars with ambiguous event ordering, use a conservative convention and report sensitivity.

## Proposed tests

| Test | Expected result |
|---|---|
| Ledger and dashboard reconciliation | Cash, stock marks, and XIU marks reconcile to equity. A missing mark stays visible and has a labeled treatment. Off-hours XIU uses the latest valid daily mark or a flagged fallback. |
| Stale and unavailable quotes | A prior-session quote or an old quote from the current session cannot fill a buy, sell, or parking trade. Missing quotes are logged with a reason. |
| Run crosses the session close | A Monitor run starting during the session cannot record sells or park cash after the session closes. Cover an exchange early close and Eastern-time conversion. |
| Invalid top-ranked candidate | With one slot available, a high-ranked candidate with no fresh quote, an invalid stop, or zero affordable shares leaves the slot available for the next valid candidate. Sector and buying-power limits still apply. |
| Decision and fill chronology | A close-based daily decision cannot fill at that same close. An intraday decision cannot see an unfinished bar or fill before the decision. Cover a missing next bar and a gap through a stop. |
| Splits, dividends, and missing data | Splits preserve position economics and stop comparability. Later distributions cannot change an earlier signal. Dividends reconcile to portfolio total return. Delisted or stale names follow the documented valuation treatment. |
| Portfolio and benchmark parity | Current rules and variants use the same initial capital, data window, cost assumptions, and eligibility rules. Fold-end marks and trade P&L reconcile to equity. XIU is measured both over matched holding periods and as a standalone total-return portfolio. |
| Untouched-period evaluation | Freeze variants and acceptance criteria before evaluation. Report results by time block and show the impact of costs, exposure, drawdown, concentration in a few trades, and missing intraday data. |

## Deliverables and decision criteria

Deliver the baseline first, with an equity series, trade and skipped-intent logs, attribution by setup and exit reason, and a reconciliation to the paper ledger where dates overlap. Report per-trade excess return versus XIU and portfolio-level results versus both the current sleeve and XIU buy-and-hold. Include costs, turnover, exposure, drawdown, and how much of the result depends on the largest winners.

Advance a variant only if it improves net results on an untouched period, the gains are spread across multiple periods and trades, and the drawdown fits a limit defined before testing. Confirm promising results in forward paper trading. Use the existing daily data for the baseline and selection studies while checking intraday coverage on the pilot sample.

## Validation on the dedicated branch

The branch fixes two execution paths. The Core Monitor rechecks market hours after quote collection, before each sell, and after fetching the parking quote. The Core buy service reserves slots and sector capacity only when a candidate produces a valid buy record. Existing shared sell callers use their original execution behavior.

### EODHD daily exit replay

Run from the repository root with the local paper ledger and Canadian EODHD parquet available.

```bash
.venv/bin/python -m analysis.monitor_eodhd_exit_replay
```

The replay used recorded paper entries from June 29 onward, with the local ledger ending on October 26 and marks available through November 30, 2026. It included **32 of 33** entries. SES.TO was excluded because its usable data ended before the replay cutoff. The replay kept entry fills and share counts fixed, modeled 10 basis points per stock side and 2 per XIU side, and included dividends. Close-based sell signals filled at the next open. The resting stop could first trigger the session after entry because the paper entry was intraday and a daily low cannot establish whether a breach happened before the buy. For a resting-stop exit, the same-day XIU close was used as the benchmark proxy.

| Exit policy | Mean net trade return | Mean excess vs matched XIU | Aggregate net stock P&L |
|---|---:|---:|---:|
| Current close-based rules, next-open fill | −0.390% | −0.901% | −$1.55 |
| Resting stop, gap-aware daily fill | −0.274% | −0.849% | +$27.74 |
| Giveback arms at 1R and exits on a 0.5R retracement | −0.674% | −1.102% | −$82.23 |

The resting-stop variant improved aggregate modeled stock P&L by $29.28 on these entries. Its mean excess return remained negative. Under adverse costs of 20 bps per stock side and 4 per XIU side, all three lost money in aggregate. The resting stop lost $22.63 versus $51.88 for the close-based baseline and $132.48 for the R-based giveback. The tested R-based giveback performed worse. Neither test supports changing the live exit policy. This is a fixed-entry diagnostic over a short, previously inspected sample. It does not recycle released capital, regenerate candidates, or test portfolio exposure. The EMA21 group contained 27 entries and the base group only four. These counts reinforce the need for a separate selection study. [Replay implementation](../analysis/monitor_eodhd_exit_replay.py)

### Execution and data test status

Regression tests cover a bad top-ranked entry leaving room for a valid candidate, a Monitor run crossing the close during quote collection, a parking quote arriving after close, and a daily sell signal filling at the following EODHD open.

The EODHD five-minute pilot requested November 23, 2026 bars for XIU.TO, PSK.TO, and RY.TO. All three requests returned HTTP 403 with the configured credentials. Timing tests need an authorized source of intraday bars. The current-ledger reconciliation, timestamp-based quote freshness, early-close calendar, dashboard marks, full portfolio replay, ranking comparisons, and untouched-period evaluation remain pending.

### Core signal and execution freshness

The Core pipeline requires the latest daily bar to match the most recent completed TSX session and writes that session into each intent. The buy runner accepts intents from the preceding TSX session.

Core virtual fills require a completed, timestamped intraday bar. The maximum age from bar completion is five minutes for entries and their XIU funding trades, and ten minutes for Monitor sells and XIU parking. The buy runner rechecks the session before writing orders. Daily fallback prices can still produce informational sell signals, but cannot fill a virtual sale. A feed whose delay exceeds the age limit will cause trades to be skipped. The age limits were selected for paper execution and have not been calibrated against a live feed sample.

The targeted tests use pinned clocks, offline quote fixtures, and local EODHD daily replay. EODHD daily bars exercise the Monitor with simulated intraday timestamps and do not establish timing performance or live feed latency.

### Core pre-close exit consistency

The scheduled Core Monitor and its dashboard count holding days by TSX sessions through the evaluation date, including the entry session. A missing ticker bar does not remove a session from the holding count. Before the close, ATR, peak profit, and the chandelier use completed prior daily bars. The current intraday quote supplies the mark and stop evaluation. A new position can use its initial stop on the entry day before any daily bar exists for that position.

The Core pre-close loader removes today's partial daily row before writing its cache. The standard daily backtest still models decisions on completed daily closes. A pre-close replay can pass the evaluation session and an intraday snapshot to the shared signal calculation. EODHD regression tests use daily prices as snapshot fixtures, so they verify the cutoff and holding-count behavior.

Existing shared cache rows have no completion metadata. This change filters the current-session row and prevents new partial writes by the Core pre-close loader. It does not establish the provenance of older cached rows.

### Candidate-selection pilot on the recorded queues

Run `.venv/bin/python -m analysis.monitor_eodhd_entry_replay` from the repository root. The script uses the local Core intent ledger and EODHD daily bars. It compares one independently sized entry opportunity per signal date, using the next session's open and the same close-signal/next-open exit rule for every entry variant. It uses the stored intent priority as the baseline and checks the three proposed variants independently. Relative strength uses 63 XIU sessions and the existing 20-session dollar-volume minimum.

There were 30 recorded dates with competing candidates. October 12, 2026 had no XIU session, leaving 29 dates. Mean net return uses all 29 opportunities, with zero for a skipped date. Excess return compares each entered stock to XIU over the same holding period and averages only entered trades. The realistic case applies 10 basis points per stock side and 2 per XIU side. The adverse case doubles those costs.

| Entry rule | Realistic trades | Realistic mean net per date | Realistic mean excess vs XIU | Adverse mean excess vs XIU | Open positions with stale end marks |
|---|---:|---:|---:|---:|---:|
| Stored priority | 29 | +0.759% | −1.092% | −1.250% | 1 |
| Require the open at or above the planned trigger | 27 | +1.454% | +0.314% | +0.154% | 1 |
| Rank by relative strength versus XIU | 29 | +1.442% | −0.262% | −0.436% | 7 |
| Exclude EMA21 pullbacks | 12 | −0.353% | −3.800% | −3.956% | 0 |

The trigger screen is the first candidate for an untouched test. Its average net improvement was 0.695 percentage points per opportunity under realistic costs. Relative strength improved on stored priority on this sample, but lagged matched XIU and depended on more stale end marks. Review those marks before drawing conclusions. Excluding EMA21 reduced the number of opportunities and performed poorly on this sample.

This pilot reuses recorded queues from a previously reviewed paper period and uses the opening print as a proxy for entry. Opportunities may overlap. It has no shared portfolio cash, slot, sector, or XIU-parking constraints, and it cannot establish portfolio exposure or drawdown. No live rule is promoted from these numbers. [Entry replay](../analysis/monitor_eodhd_entry_replay.py)

### Exit replay rerun on main

The existing fixed-entry EODHD replay reproduced its results on 32 eligible entries. The resting-stop variant improved modeled stock P&L by $29.28 at realistic costs but still lagged matched XIU. The 1R giveback variant performed worse. These results do not support switching exits. The untouched portfolio comparison and precise 9:45 and 3:50 timing tests remain open. [Exit replay](../analysis/monitor_eodhd_exit_replay.py)

### Decisions on the strategy challenges (2026-12-07)

These respond to the three points in the strategy-choices note.

- **Missing regime data.** Both live regime gates (`main.py` and `auto_pipeline._is_market_in_uptrend()`) now treat missing, short or failed XIU.TO data as a downtrend, so no new buys. A missed evening only skips that evening's intents; open positions are unaffected.
- **XIU parking vs the regime filter.** The core sleeve is an XIU core with a stock-picking overlay. Parking stays independent of the 200-day filter, which gates only new stock buys. This is the backtested `xiu_always` mode (+8.9 points a year over idle cash, 14/16 folds). Leaving XIU below the 200-day average is market timing, which has not been tested here; it needs its own backtest before any change.
- **Sizing caps.** The stop overshoot is real: 19 of 29 live stop exits lost more than the planned risk (median −1.15R, worst −2.53R, WCP.TO 2026-11-02). An intraday stop was already rejected (2026-07 A/B). A per-name cap on total equity plus a cap on combined open risk is untested. It is worth one backtest on the point-in-time universe, judged on drawdown, and only if the sleeve is kept long term.
- **Ranking and EMA21.** Not pursued. Related ideas already failed (a stricter pullback confirmation in 2026-07, relative-strength rotation, the VCP score). The recorded-queue pilot does not change that: only 9 of 29 dates pick differently, and one swap (KEL.TO for KXS.TO, 2026-10-15) is 1.2 times the whole gain.

### Untouched test: skip buys below the trigger (pre-registered 2026-12-07, before any run)

One portfolio test, run once. Its result decides the rule, and the period is not reused for this rule.

- **Rule tested.** `BacktestConfig.skip_below_trigger=True`: a buy whose next-session open is below the intent's planned entry (the trigger: pivot × 1.005) is skipped. Every other setting is the live core sleeve: point-in-time universe (`swing_tickers.Thresholds()`), regime filter, live sizing (1% risk, `MAX_POSITIONS`, remaining slots), no gap filter, live exits, idle cash parked in XIU (`xiu_always`).
- **Data and period.** Survivorship-free EODHD Canadian bars (common shares and trust units, CAD, delisted names included), split-adjusted, 2012-01-03 to 2020-12-31. No core-sleeve rule was ever tuned or tested on this period; every earlier core test used 2021 onward. XIU is on its total-return basis (parking and benchmark earn its distributions); stock dividends are credited to each closed trade. The session calendar is XIU's own trading days.
- **Costs.** Realistic: 10 bps per stock side, 2 bps per XIU side. Adverse: 20 and 4. The decision uses realistic costs; adverse is reported.
- **Runs.** 36 quarterly folds, each starting fresh with $50,000, for both the current rule and the variant, plus one full 2012–2020 run of each.
- **Decision 1, the rule.** Adopt `skip_below_trigger` live only if either (a) its quarterly returns beat the current rule's (paired t-test p < 0.05, mean difference positive) and the full run's maximum drawdown is no more than 2 points deeper, or (b) its quarterly drawdowns are shallower (paired p < 0.05) and its quarterly returns are not significantly lower (p ≥ 0.05 or mean difference ≥ 0). Otherwise live is unchanged.
- **Decision 2, the overlay.** Take the better of the two rules (the adopted one, else the current). The overlay justifies itself only if its full-run annualized return after costs is at least XIU's total-return annualized return, or its maximum drawdown is at most half of XIU's and its Sharpe ratio is at least XIU's. If neither holds, the core sleeve stops being tuned and stays a paper research sleeve.
- **Known biases.** Old prices are split-adjusted, so the universe's $ price thresholds read old as-traded prices slightly differently. The open is the fill (live buys at 9:45). Stock dividends are credited as cash at the sell, not reinvested.

Script: [core_below_trigger_eodhd.py](../analysis/core_below_trigger_eodhd.py).

### Result of the untouched test (run 2026-12-07)

1,114 names, 452 weekly screens, 2,259 sessions. Results: `reports/core_below_trigger/`.

**Decision 1: the rule is not adopted.** Over 36 quarters, skipping buys below the trigger changed returns by +0.29 points a quarter (ahead in 20 of 36, p = 0.23), and drawdowns were slightly deeper (−0.22 points, shallower in only 10 of 36, p = 0.085). Over the full run it made fewer trades (578 vs 600) and less money. Live stays as it is.

| Full run, 2012–2020 | Return | Per year | Max drawdown | Sharpe | Trades |
|---|---:|---:|---:|---:|---:|
| Current rule, realistic costs | +151.0% | 10.8% | −31.0% | 0.81 | 600 |
| Current rule, adverse costs | +127.6% | 9.6% | −31.2% | 0.73 | 599 |
| Skip below trigger, realistic | +126.6% | 9.6% | −30.8% | 0.72 | 578 |
| Skip below trigger, adverse | +128.3% | 9.7% | −30.7% | 0.72 | 571 |
| XIU total return | +93.2% | 7.6% | −35.5% | 0.56 | |

The variant does slightly better under adverse costs than under realistic ones. A different cost changes which trades fit, and the paths diverge; that is a measure of how noisy a single full run is (about ±1 point a year).

**Decision 2: on this period the overlay justifies itself.** The current rule's annualized return after costs, 10.8% (9.6% with adverse costs), is above XIU's total return of 7.6%. Its drawdown and Sharpe ratio are also better. By quarter it was ahead of XIU in 23 of 36 (mean +2.84% vs +1.90%, p = 0.038). This was not a pre-registered test, so read it as descriptive. By year it led in 2012, 2014, 2017, 2018 and 2020, was level in 2013, 2015 and 2019, and lagged in 2016 (+16.7% vs +21.4%). It is not one trade: the top five trades are 37% of the profit, and all are ordinary names (EQB, SJ, BN, HSE, DOL). One bad-data trade (BIP.TO's 3-for-2 split, 2016-09) costs the sleeve about $1,300.

**How this fits the earlier evidence.** The same sleeve trailed XIU badly over 2022-10 to 2026-10 (+22% vs +110%, Yahoo point-in-time universe) and in the live paper record. So the overlay beat a weak index decade (XIU 7.6% a year) and lagged a strong large-cap run. That is period dependence, not a stable edge in either direction. The pre-registered rule says keep it, so the core sleeve keeps running unchanged as a paper sleeve, and no further entry tuning is planned.
