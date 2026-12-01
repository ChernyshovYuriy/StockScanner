# Canadian market quant research: plan (draft, awaiting decisions)

Brief: `~/Downloads/CLAUDE.md` ("Medallion-style methods, adapted"). The goal is to find out
whether any statistically robust, cost-surviving, out-of-sample edge exists in Canadian daily
data. "Nothing survives" is a valid result. Nothing below has been built yet.

Status 2026-11-30: data audit done (read-only), plan written, **waiting on the decisions at the
end**. Environment: the project `.venv` (rebuilt 2026-11-30 on Python 3.14.4 with the root
`requirements.txt` plus statsmodels, scikit-learn, lightgbm, hmmlearn, pyarrow, matplotlib).
Pin the research packages in `research/quant/requirements.txt` when work starts.

## 1. Data audit (2026-11-30)

Audit script and outputs (scratchpad, may be cleared): `audit.py`, `vcp.txt`, `mc.txt`.
Re-create from this section if needed.

**No signal history exists.** Every DB holds daily OHLCV only. Stored signals start 2026-05
(`trading.db`) or 2026-09 (`scanner_board.db`). The brief's "existing signals" must be
recomputed from prices, using only data up to each day.

Best existing source: `cache/vcp_prices.db`, 2,398 TSX/TSXV/CSE names, 2018-01-02..2026-11-20,
one-shot download, adjusted for splits and dividends. `data/market_cache.db` is worse on every
check (958 names, ends 2026-10-02, incremental top-ups leave split seams, 12 bars on holidays).

| Check (vcp_prices.db, 2021+) | Result |
|---|---|
| Duplicate days / NULLs / prices <= 0 / high < low | 0 |
| Weekend or holiday bars | 0; a rule-based 2021-26 TSX calendar matches XIU's 1,478 sessions exactly |
| Internal gaps | 0.07%, 14 names |
| Month-end close vs BlackRock XIC files (independent), 10,280 pairs | 99.3% within 2%; the worst cases inspected were splits or BlackRock errors |
| Unadjusted splits, liquid names | FAIL: TSLA.TO +198% 2022-08-25, RFA.TO +237% 2026-02-04 |
| Special distributions adjusted wrongly | FAIL: TCL-A +44% 2026-03-23 (raw 23.35 -> 4.82); ratio breaks to check: POU, SCR, SDE, DII-B, FEC |
| Missing names | FAIL: ARX.TO "no_data"; REITs/trusts (-UN) excluded by the download filter |
| Wrong instrument types | FAIL: CDRs (AAPL.TO, NVDA.TO, TSLA.TO, ...) and ETFs (XIU, HODL) mixed in |
| Penny names (< $2 or < $1M/day) | unusable: 53% opens = prior close, 46% flat bars, 25% zero volume |
| Liquid names (>= $2, >= $1M median $vol) | clean; ~250/day (222-359); copied-open rate 7.6% at $2-5, 0.5% above $50 |
| Price levels | dividend-adjusted, so $ filters need raw prices too |
| Survivorship | NOT fixable from Yahoo: 3 names end early; ~45 XIC members that left 2022-26 (KL, YRI, ERF, MEG, PKI, CWB, NVEI, ...) have no daily bars |

Confirmed real moves: GSY -57% 2026-03-10 (BlackRock 107.38 Feb -> 34.01 Mar), SSRM, BHC, LAC.

Size of the verification queue (2022+, |close-to-close| moves): >= $2/$1M: 278 bars > 20%,
115 > 25%, 26 > 40%. >= $1/$250k: 539 > 20%.

## 2. Data source decision (open)

Yahoo cannot meet "no exceptions" because it drops delisted names. Options:

| Source | Canada | Delisted | Notes |
|---|---|---|---|
| Yahoo re-download (free) | TSX/TSXV/CSE | no | raw + adj + dividends + splits, ~2,600 paced requests (~2 h); survivorship measured via BlackRock month-ends, not fixed |
| Norgate Data (paid) | TSX + TSXV (TSXV delisted coverage to confirm) | yes, Canada daily from ~1990 (2022 claim) | historical index constituents; US package ~$35/mo; Canadian price unconfirmed; free trial (~2 years of history) |
| EODHD (paid) | exchanges TO, V | yes, via the Exchanges API `delisted` flag | delisted before 2018: EOD only; reused symbols marked "old"; confirm TSX/TSXV coverage with support |
| CFMRC/TSX (academic) | TSX only, daily since 1975, dividends/splits | to confirm | university access only (U of T CHASS etc.) |
| Bloomberg / LSEG / FactSet / TMX Datalinx | yes | yes | institutional pricing |

Norgate: Python access is Windows-only; its ASCII export carries prices but no events
(dividends, index membership). Its trial covers only the last 2 years.

### EODHD free-tier verification (2026-12-01, 19 requests, token `EODHD_TOKEN` in `.env`)

Free tier = 1 year of history (2025-12-01 on), 20 requests/day + 500 bonus.

| Check | Result |
|---|---|
| Delisted ticker lists | TSX 911 common (+ ETFs/prefs/funds), TSXV 2,058, CSE (`CN`) 831. Contains KL, YRI, ERF, MEG, PKI, CWB, NVEI, CPG/VRN, SJR-B, BAM-A, REITs |
| Delisted name prices | SES.TO to 2026-09-02, ARX.TO to 2026-09-04 (both missing or dropped by Yahoo) |
| XIU, RY, UCU.V, GTII.CN vs Yahoo | identical open/close/volume/dates; adjusted returns identical |
| Raw prices | genuinely raw: TLRY.TO 1.10 -> 10.78 on 2025-12-02, split event 1:10 recorded |
| Special distributions | TCL-A $20 on 2026-03-23 recorded as an event. EODHD's own adjusted_close ignores it (fake -79%), so the adjustment must be built from raw + events |
| RFA.TO | no fake +237% jump; split 0.917 on 2026-01-30 |
| GSY.TO | real -57% crash kept |
| CSE | not in the exchange list, but `.CN` symbols and the `CN` delisted list work |

Not testable on free: history before 2025-12, e.g. whether KL (2022) has full bars. Same
upstream as Yahoo for live names, so illiquid copied opens remain; irrelevant for the liquid
universe.

### EODHD paid-plan history check (2026-12-01, Historian $19.99/mo, 100k requests/day)

- Delisted XIC members from 2018: KL, YRI, ERF, MEG, CPG/VRN, PKI. 569 BlackRock month-ends
  matched, raw close exact in all 569. Each series ends at its delisting (KL 2022-02-09,
  YRI 2023-04-03, ERF 2024-06-03, PKI 2025-11-04, MEG 2025-11-14). No calendar gaps except
  2023-04-06 missing in ERF and PKI. Only extreme moves are 2018-2020 real ones (2020-03-09).
- RY.TO 2018-2026: 0 gaps, BlackRock 106/106 exact, adjusted returns = Yahoo on all 2,231 days.
- Random 20 delisted per exchange: 60/60 have prices. TO median 2,617 bars, V 2,300, CN 1,718;
  history back to 1987-1999. CSE/TSXV dead names are mostly illiquid (zero-volume share up to 0.9).
- To handle in Phase 0: renames keep both symbols with overlapping history (CPG.TO to 2024-07
  and VRN.TO from 2018 both hold the CPG history), so dedupe; reused symbols get `_old`
  (CORE_old.V); the "Common Stock" lists include preferreds/rights (BMO-PZ, SVX-RT-U), so
  classify ourselves; EODHD's TSLA.TO starts 2025 (a different instrument from Yahoo's 2022
  one; CDRs are excluded anyway).

Verdict: EODHD gives what Yahoo can't (delisted names on all three exchanges, raw prices,
dated split/dividend events). Next step if approved: one month of Historian ($19.99), first
verify older delisted histories (KL 2022, YRI 2023, ERF 2024, TSLA.TO split 2022), then the
full download (~8k tickers x eod/div/splits, well under 100k requests/day).

## 2b. Phase 0 result: the database (2026-12-01)

Regenerate, in order (project `.venv`):
1. `python -m research.quant.src.data.eodhd_download lists && ... fetch` -> raw store
   `research/quant/data/eodhd_canada.duckdb` (EODHD as returned; 10,101 tickers TO/V/CN/NEO,
   active + delisted, 25.5M daily rows from 1990s, 193k dividends, 7k splits; mutual funds `0P*` skipped)
2. `python -m research.quant.src.data.build_clean` -> `research/quant/data/derived/*.parquet`
   (2008+; raw store opened read-only)
3. `python -m research.quant.src.data.verify_clean` -> `research/quant/reports/00_data_audit.md`
4. Later phases read only through `research/quant/src/data/load.py` (`load_bars`), the single
   universe definition. Tests: `python -m pytest research/quant/tests`.

Rules applied by build_clean (each found in the data, each tested):
- Non-session bars dropped (filler holiday rows 2008-15); 98 tickers with holiday *volume*
  (US prices mixed in, e.g. ACBFF.TO, TWMJF.TO, ECA.TO, PWF.TO) flagged `foreign_mixed` and
  excluded from the universe.
- Splits applied only where the raw price moves by the ratio within +-3 sessions (on that day);
  small ratios (< ~10%) decided by EODHD's adjusted series; splits already folded into raw
  history give `as_traded_close` (e.g. PDL x1/400).
- EODHD volume is split-adjusted while the close is as traded: dollar volume uses
  `split_adj_close * volume` (TLRY/WEED/ACB were 10x low before; now = Yahoo).
- Dividends < 3% of price accepted; larger ones need the price to drop >= 30% of the amount
  (rejects OVV $137.50, JE.TO 40-60% "dividends"; keeps TCL-A's $20 special).
- Renames/venue moves stored twice (1,259 pairs, identical close+volume) -> one canonical ticker.
- Liquid days where our total return and EODHD's adjusted return disagree by > 0.5% go to a third
  source: Yahoo daily (2018+) or BlackRock month-end; ours kept only if confirmed, else quarantined.
- Index members with a stable level gap vs BlackRock have `as_traded_close` anchored (39 tickers).

Added during Phase 1 (each found by checking the panel, each tested in tests/test_build_clean.py):
- Price-scale errors both EODHD series share (no return cross-check can see them):
  flips (>= 3x move reversed within 10 sessions, e.g. BCT.V 12 -> 0.04 -> 12) quarantined and
  their inside bars given no valid price; level breaks (>= 5x without split and without 2x
  volume, e.g. KML.TO 14.91 -> 1491 at zero volume) and any >= 20x day (RNX.TO -99.9% on a
  rename) quarantined. The ticker is kept: excluding it removed 79 real companies whose break
  was in a pre-listing junk era (NFI, Torex, Canopy), which would bias results.
- Prices above $10,000 (2x the highest TSX member price ever, CSU $4,993) have no valid level.
- Duplicates matched on returns, not levels (EODHD adjusts the same history differently:
  BAM-A/BN, CURA.CN/CURA.TO), and year by year (MOGO/ORIO share history only from 2020);
  share classes that trade identically (ATD-A/ATD) count as one company.
- Classes `index` (S&P/TSX index levels listed as tickers) and `fund` (split-share funds,
  physical/crypto trusts, closed-end funds) added; universe is CAD-only.
- Extremes left in the panel were each checked and are real events with heavy volume
  (VGCX, PAY, BLU, HCG, SONA crashes; MAXR, TRIL takeovers; BB/WEED/LAC rallies).

Gate results (00_data_audit.md):
- Universe: 155-392 names/day (median ~300); 30-40% of each pre-2020 year's names later
  delisted, i.e. survivors and the dead are both present.
- BlackRock month-ends 2017+: 93-99.95% exact before any correction, plus 1-5% level-anchored;
  2018+ unexplained member-months <= 1.4%/yr. Renamed members found under new symbols
  (Corus -> CORS.TO, old LAC -> LAR.TO).
- Yahoo daily returns (liquid, 2018-01..2026-11-20, 520k days): differ > 0.5% on 0.075%,
  > 10% on 4 days, where Yahoo is the one wrong (RFA, TCL-A).
- Liquid quarantined bars: 0.002-0.45% per year.

Known limits (state them in every later report):
- Opens: 5-11% of liquid bars have open == prior close (same in Yahoo, shared upstream).
  Use close-to-close as the primary return; open-based tests only as secondary.
- Pre-2017 BlackRock cross-check is weak (its old files use other tickers), so 2008-2016 is
  less verified than 2017+.
- Price levels of non-index names can be off where EODHD folded an unrecorded event into raw
  history (anchoring needs BlackRock); returns are unaffected, only the $2 filter at the margin.
- Westport (WPRT) is missing from EODHD (9 member-months in 2021). CSE has no exchange list
  entry but its `.CN` symbols and delisted list work.
- Dividend-date disagreements below 0.5% a day are not detected.
- Big moves without volume confirmation remain ("unverified", 2-70/yr, mostly 2008 and 2020
  crashes); they are not quarantined.

## 3. US data as the framework (open)

- The framework (data checks, no-look-ahead tests, registry, IC/NW evaluation, purged CV,
  backtester) is market-agnostic and transfers as code.
- Edges do not automatically transfer. The 2026-11 US test (`research/us/PLAN.md`) found the
  Canadian leaders collapsed in the US. Market structure differs too: TSX has ~250 liquid names
  vs ~3,000; it is ~65% financials/energy/materials; costs and tick sizes differ; interlisted
  names trade mostly in the US.
- Useful design: develop on survivorship-free US data (more power), then run every promoted
  signal once on Canada as an independent replication. A signal that works in both markets is
  far less likely to be overfit. `cache/us_prices.db` is survivors-only, so it has the same
  problem as Yahoo Canada.

## 4. Phases

**Phase 0: rebuild and verify the data (gate: nothing else starts until it passes).**
1. Fresh download into a new file (never overwrite `vcp_prices.db` / `market_cache.db`): raw
   OHLC, adj close, dividends, splits; REITs/trusts included; ARX retried; through 2026-11-30;
   0.4 req/s, stop on 429.
2. Instrument types (common, REIT/trust, ETF, CDR); keep the first two. Sectors from XIC for
   index names; the rest per decision 3.
3. Corporate-action reconciliation: adjusted return = raw return + dividends + splits, within
   0.5%; every break listed.
4. Every liquid day moving > 20% (278-539 days) classified real or bad using raw prices, volume,
   the opening gap and BlackRock month-ends; anything unresolved is excluded for that stretch,
   never guessed.
5. Gate: 0 unresolved breaks, all big moves classified, BlackRock agreement >= 99.5% with every
   exception explained; the survivorship gap reported by year.

**Phase 1: research dataset.**
- Universe: >= $2 raw price, >= $1M median daily dollar volume (~250 names); >= $1 / $250k only
  as a robustness check; TSXV/CSE penny names kept out of every estimate.
- Execution: signal at close T trades at close T+1; open T+1 only as a secondary test for
  names >= $5 (copied opens).
- Costs by size bucket, checked against a high-low spread estimate (Corwin-Schultz) per name.
- Tests: shift and future-row-shuffle tests prove no look-ahead; a date-guard test keeps the
  holdout out.

**Phase 2: the repo's signals, recomputed day by day.** Screener factors (Stage II, RS, MACD,
OBV, ADX, VAM, 52-week), the 3 pattern detectors, Kangaroo Tail, Elder board columns, Minervini
trend template, breakout events. Daily rank IC (Newey-West t), quintile spreads, decay; split
by year, exchange, sector and size.

**Phases 3-8** as in the brief, with these choices:
- Calendar effects: day of week, turn of month, holidays.
- Cross-sectional: residual reversal after market/sector removal (PCA, 1-5 factors); pairs
  within natural groups (banks, lifecos, pipelines, gold miners, producers, telcos, rails).
- Regimes: HMM on an expanding window, filtered probabilities only.
- Models: ridge, then LightGBM, purged walk-forward with an embargo.
- One combined forecast, then one long-only and one long/short simulation, with deflated Sharpe.
- Every idea goes into `registry/candidates.csv` with its full grid before it is tested.

**Holdout:** 2025-12-01..2026-11-30, locked in code. In-sample to 2025-11, 20-session embargo.
Caveat: earlier projects already looked at 2024-26 (VCP, breakout and swing-rank holdouts), so
the holdout is not fresh for those idea families. Add a forward paper record from 2026-12 as the
only truly clean test.

**Expectations.**
- HYPOTHESIS: the most likely outcome is that nothing survives costs; every OHLCV rule tested
  in this repo so far has failed. Best prior candidates: short-term residual reversal, the
  overnight/intraday split.
- Power estimate: ~250 names x ~980 in-sample days. If the daily IC has a SD of ~0.1, t = 3
  needs a mean IC >= ~0.011.

## 4b. Decisions taken (user, 2026-12-01)

- Data source: EODHD (Phase 0 done, section 2b). Canada only for now; US-first not pursued.
- Signals: NOT recomputed for now. Brief Phase 2 ("baseline of existing signals") has nothing
  to evaluate and is skipped; research starts at Phase 3 after Phase 1.
- Sectors: BlackRock XIC sectors where available + statistical clusters (PCA); no paid fundamentals.
- Outside series: Canadian-listed ETFs already in the DB (DLR USD/CAD, CGL gold, HUC oil,
  XSP/ZSP S&P 500, XLB/ZFL long bonds) and sector ETFs (XEG, XFN, XGD, XRE, XMA, XIT, XUT).
  No true Canada 10y yield; no "prior US session" effect (US closes with the TSX).
- Window: in-sample 2017-01-03..2025-11-28; locked holdout 2025-12-01..2026-11-30.
  2008-2016 kept for an optional out-of-period check later (less verified).

## 5. Decisions needed before Phase 0 (answered in 4b)

1. Signals: recompute the repo's signals from prices (no stored history exists)?
2. Data source: Yahoo re-download (survivorship measured only), or a paid source (Norgate trial
   first)? Develop on US data first, Canada as replication?
3. Sectors outside XIC: Yahoo info (~2,600 paced requests), TMX issuer list, or clusters only?
4. Start date: brief says 2022; clean data exists from 2018. Recommendation: 2019 on (2018
   lookback only) to cover more regimes incl. 2020.
5. Outside series (WTI, gold, CAD/USD, prior US session, Canada 10y): fetch (~10 requests) or
   leave out?
6. Location: this folder (`research/quant/`, the brief's layout inside it), or a separate repo?

### Reproducibility defect found 2026-12-01 (while adding the US market)

Rebuilding the Canadian clean layer to prove the multi-market refactor changed nothing showed
that duplicate marking was not deterministic: the duplicate pairs (28,752 pair-months) were
identical, but when a ticker duplicated several others in one month, which one was kept
depended on SQL row order. Effect between two builds: 10,887 of 20.8M bars (0.05%) with a
different `duplicate_of`, 349 changing duplicate status, 61 changing quarantine. Fixed
(`mark_duplicates`, sorted tie-break, tested with shuffled input; securities order sorted too).
The Canadian files the research used were restored from a backup, so every Canadian report
matches its data; a future Canadian rebuild with the fixed code will differ from them in those
~11k bars (negligible against the reported effects, but not zero). The US build uses the fixed code.
