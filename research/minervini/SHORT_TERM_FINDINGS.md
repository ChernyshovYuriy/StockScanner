# Minervini trigger as a short-term trade (days to a few weeks): findings

Owner's question, 2026-12-06. Descriptive study, not a pre-registered test: it measures, it does not choose a rule.
Everything here can be re-run with `python -m research.minervini.excursion_study` (about 35 seconds).

## 1. Verdict in plain words

- **The trigger is real in the short run.** Most entries rise a little soon after the pivot is crossed: 62% reach +2%
  within a week, 79% within four weeks. +2% usually comes in 1-2 sessions, +5% in about a week, +10% in about two.
- **It still does not make money as a short-term trade.** Taking the profit at +2% / +3% / +5% / +10% wins on 50-80% of
  trades, but the trades that never get there do not come back: they fall 3-7% on average, and one of them cancels several
  small wins. Over 2,650 entries since 2011, every take-profit rule averages between -0.3% and +0.6% a trade after costs,
  no interval is clearly above zero, and the best rows only match what XIU did over the same days.
- **A tight stop makes it worse, not better.** 46% of entries close below the entry on the entry day; a -0.5% or -1%
  stop sells exactly those, before most of them recover. Every stop of 2% or tighter loses money in every combination.
- **The live tab's first two weeks are normal, a bit better than average.** History at day 3: 53% above the entry,
  28% at +2% or more. The tab on 2026-12-04: 6 of 8 above, 5 of 8 at +2% or more. Eight trades in one strong fortnight
  are close to one observation, not eight.
- **About 3 entries in 10 are failed triggers** (never +2% within two weeks, often -7% to -12%). Nothing tested so far
  separates them from the winners in advance: tight stops, cutting at day 3, and the filters of the original study
  (market, rank >= 90, relative-strength high, EPS growth) all failed.

The long-run version (+20% target, stop at the rest low, at most 8%) remains the best exit tested, positive per trade
(+1.2% to +1.8%), but as a portfolio it trails XIU with dividends on survivorship-free data (PLAN.md, LIVE_PLAN.md).
**Nothing trades on this strategy.** The tab and the evening email are a watch list.

## 2. The strategy as implemented

Same functions in the backtest (`method.py`, `backtest.py`) and in the live scan (`scan.py`, which reproduces the
backtest's candidates exactly).

**Setup at a close** (all must hold):
1. Trend template: close above the 150- and 200-day averages; 150 above 200; 200 higher than 21 sessions ago; 50 above
   150; close above 50; close at least 1.30 x the 52-week low and at least 0.75 x the 52-week high; 12-month strength
   rank at least 70 among eligible names.
2. Tight rest: pivot P = highest high of the last 30 sessions, made 5-29 sessions ago; the lowest low since then is at
   most 10% under P, and that pullback is shallower than the deepest one of the 60 sessions before the pivot.
3. Dry volume: the last 5 sessions average less than the 50-day average.

**Live scan** (weekday evenings, 18:20 ET on the Pi): emails setups within 3% under the pivot. The tab `/minervini` shows:

| Column | Meaning |
|---|---|
| Entry | the pivot: buy when the price passes it; after a fill, the fill price (the open if it opened above the pivot) |
| Not above | pivot x 1.05: no buy if it opens above this ("Opened too high") |
| Loss point | max(rest low x 0.999, entry x 0.92), i.e. at most 8% under the entry |
| Take profit | entry x 1.20 |
| Good until | the order stands 5 sessions; unfilled after that = "Not reached in a week" |
| Last / Result | last close (or today's live price, marked •) and its % against the entry, before costs |

A bought setup now stays on the tab until it exits (loss point, +20% or 252 sessions), then 5 more sessions (fixed
2026-12-06, see section 9).

## 3. What the tab shows now (scan of 2026-12-04)

16 setups found 2026-11-25..2026-12-03: 8 bought, 5 waiting for their entry, 3 expired. The 8 bought:

| Ticker | Found | Bought | Entry | Loss point | Take profit | Last (12-04) | Result |
|---|---|---|---|---|---|---|---|
| NPI.TO | 11-25 | 12-01 | 24.68 | 23.37 (-5.3%) | 29.62 | 25.62 | +3.8% |
| PPL.TO | 11-26 | 12-01 | 72.20 | 67.24 (-6.9%) | 86.64 | 73.75 | +2.1% |
| CJT.TO | 11-27 | 12-01 | 112.71 | 105.00 (-6.8%) | 135.25 | 115.31 | +2.3% |
| CNR.TO | 11-27 | 12-01 | 183.80 | 175.16 (-4.7%) | 220.56 | 183.40 | -0.2% |
| ACO-X.TO | 11-25 | 12-02 | 90.01 | 86.45 (-4.0%) | 108.01 | 92.52 | +2.8% |
| BHC.TO | 11-27 | 12-02 | 12.66 | 11.65 (-8.0%) | 15.19 | 13.18 | +4.1% |
| CP.TO | 11-27 | 12-02 | 136.04 | 128.51 (-5.5%) | 163.25 | 136.61 | +0.4% |
| DRX.TO | 12-01 | 12-02 | 24.13 | 22.20 (-8.0%) | 28.96 | 23.69 | -1.8% |

6 of 8 above the entry, 5 of 8 at +2% or more, average +1.7% before costs, 2-3 sessions after entry. None has reached its
loss point or +20%. The owner's reading: "if I sold everything now I would be in profit, assuming the two negatives are
cut by a stop". Section 5 measures exactly that across history.

How these compare with history at the same age (close 3 sessions after entry, 2,650 entries):

| | History | Tab, 2026-12-04 |
|---|---|---|
| Above the entry | 53% | 6 of 8 (75%) |
| At +2% or more | 28% | 5 of 8 (62%) |

Better than average, but they are large, related Canadian names bought in the same two days of a rising market.

## 4. Data and method of this study

- **Data:** EODHD Canada (`research/quant/data/eodhd_canada.duckdb`, loaded through `eodhd_retest.load()`), every listed
  name including ~4,700 that later stopped trading, so no survivorship bias.
- **Entries:** every setup whose pivot is crossed the next session, bought at max(open, pivot), not if the open is above
  1.05 x pivot; first trigger per pivot only; 2011-01-12..2026-11-25: **2,650 entries**. No portfolio limits: each entry
  counts once, whatever else was open.
- **Costs:** by liquidity (`eodhd_retest.tiered`), average **0.53%** a round trip; 0.15% for the 563 most liquid entries.
- **Same-day order:** daily bars do not show whether the low or the high came first. Where it matters, two bounds are
  given (pessimistic: the stop first; optimistic: the target first, and the entry day's low ignored when the day opened
  below the pivot). A gap through a level fills at the open.
- **Intervals:** 95% intervals of the mean per trade, resampling 13-week blocks (`breakouts.backtest.block_interval`).

## 5. Results

### 5.1 How far entries go up (no stop)

Share of entries whose high reaches at least +X% above the entry within N sessions (entry day included):

| Within | +2% | +3% | +4% | +5% | +7% | +10% | +15% | +20% |
|---|---|---|---|---|---|---|---|---|
| 5 sessions | 62.0 | 46.7 | 36.1 | 27.7 | 16.2 | 8.4 | 2.6 | 1.1 |
| 20 sessions | 79.1 | 69.8 | 61.4 | 53.6 | 40.8 | 27.0 | 14.3 | 7.3 |
| 60 sessions | 87.2 | 82.2 | 76.7 | 72.2 | 62.4 | 49.2 | 33.8 | 23.7 |

The owner's observation holds: most entries rise a few percent soon.

### 5.2 Take profit when it is there (the owner's short-term strategy)

Sell when the high reaches +X% (at +X%, or the open if it gapped above); if it never does within N sessions, sell at that
session's close. After costs. "Rest sold at" = average result of the trades that did not reach the target.
"XIU" = XIU with dividends over each trade's own days.

**No stop:**

| Sell within | Target | Reached | Median days | Rest sold at | Won | Avg / trade | 95% interval | XIU same days |
|---|---|---|---|---|---|---|---|---|
| 5 sessions | +2% | 62.0% | 1 | -3.19% | 66.0% | **-0.27%** | -0.41..-0.14 | +0.04% |
| 5 sessions | +3% | 46.7% | 1 | -2.52% | 58.3% | **-0.18%** | -0.34..-0.01 | +0.07% |
| 5 sessions | +5% | 27.7% | 2 | -1.79% | 52.2% | **-0.03%** | -0.22..+0.15 | +0.11% |
| 5 sessions | +7% | 16.2% | 3 | -1.22% | 50.5% | **+0.05%** | -0.18..+0.26 | +0.12% |
| 5 sessions | +10% | 8.4% | 3 | -0.79% | 49.4% | **+0.09%** | -0.15..+0.31 | +0.11% |
| 10 sessions | +2% | 72.0% | 1 | -4.61% | 74.2% | **-0.18%** | -0.37..-0.01 | +0.06% |
| 10 sessions | +3% | 59.6% | 2 | -3.89% | 66.2% | **-0.06%** | -0.30..+0.15 | +0.10% |
| 10 sessions | +5% | 40.6% | 4 | -2.92% | 58.2% | **+0.12%** | -0.19..+0.41 | +0.19% |
| 10 sessions | +7% | 27.7% | 5 | -2.15% | 54.8% | **+0.29%** | -0.09..+0.65 | +0.22% |
| 10 sessions | +10% | 15.9% | 5 | -1.44% | 52.3% | **+0.33%** | -0.09..+0.73 | +0.24% |
| 20 sessions | +2% | 79.1% | 2 | -6.85% | 79.9% | **-0.21%** | -0.46..+0.01 | +0.17% |
| 20 sessions | +3% | 69.8% | 3 | -6.12% | 72.6% | **-0.08%** | -0.40..+0.20 | +0.23% |
| 20 sessions | +5% | 53.6% | 5 | -4.96% | 62.9% | **+0.15%** | -0.26..+0.53 | +0.33% |
| 20 sessions | +7% | 40.8% | 7 | -3.97% | 58.1% | **+0.36%** | -0.16..+0.85 | +0.42% |
| 20 sessions | +10% | 27.0% | 9 | -2.84% | 54.3% | **+0.55%** | -0.07..+1.16 | +0.52% |

**With the method's stop** (rest low, at most 8%, from the session after the entry):

| Sell within | Target | Reached | Stopped | Won | Avg / trade | 95% interval | XIU same days |
|---|---|---|---|---|---|---|---|
| 5 sessions | +2% | 61.0% | 12.5% | 65.0% | -0.26% | -0.38..-0.14 | +0.03% |
| 5 sessions | +5% | 27.1% | 16.0% | 51.3% | -0.03% | -0.20..+0.13 | +0.09% |
| 10 sessions | +3% | 57.1% | 22.3% | 62.9% | -0.15% | -0.32..+0.02 | +0.06% |
| 10 sessions | +5% | 38.7% | 25.9% | 54.7% | +0.03% | -0.20..+0.26 | +0.15% |
| 10 sessions | +10% | 15.1% | 28.2% | 48.9% | +0.21% | -0.15..+0.56 | +0.19% |
| 20 sessions | +2% | 73.3% | 22.0% | 73.7% | -0.28% | -0.46..-0.12 | +0.06% |
| 20 sessions | +5% | 48.8% | 35.3% | 55.6% | +0.01% | -0.26..+0.28 | +0.18% |
| 20 sessions | +10% | 24.2% | 40.9% | 46.3% | +0.28% | -0.21..+0.76 | +0.31% |

(All 30 rows are in the script's output, section 5.)

**Why many winners still add up to about zero** (+2% within 4 weeks, no stop): 79 trades in 100 make +2% minus about
0.5% cost; 21 are sold at about -6.9%. 79 x 1.5 = +118 against 21 x 6.9 = -144: about -0.2% a trade. A higher target lets
fewer trades win but leaves the others less time to fall; the averages drift toward what the market did meanwhile.

### 5.3 Is it the costs? Liquid names, and zero cost

| Sell within | Target | Liquid: reached | Liquid: won | Liquid: avg net | Liquid 95% | All names, zero cost |
|---|---|---|---|---|---|---|
| 5 sessions | +2% | 54.9% | 62.0% | -0.19% | -0.45..+0.05 | +0.26% |
| 5 sessions | +5% | 20.4% | 51.3% | -0.06% | -0.37..+0.23 | +0.50% |
| 10 sessions | +3% | 52.8% | 61.5% | -0.09% | -0.40..+0.21 | +0.47% |
| 10 sessions | +5% | 32.0% | 53.5% | -0.07% | -0.50..+0.36 | +0.66% |
| 20 sessions | +2% | 74.1% | 75.7% | -0.20% | -0.64..+0.23 | +0.32% |
| 20 sessions | +5% | 44.2% | 57.2% | +0.02% | -0.68..+0.70 | +0.68% |
| 20 sessions | +10% | 21.0% | 52.4% | +0.53% | -0.38..+1.41 | +1.08% |

Liquid names (cost 0.15%) move less, so fewer reach the target: about zero again. With no cost at all every row is
slightly positive, about what XIU made over the same days. Costs are not the whole problem.

### 5.4 A tight stop (the owner's -0.5% / -1% idea)

Stop X% under the entry, target Y% above, at most 20 sessions, after costs (pessimistic..optimistic bound):

| Stop | Target | Target first | Stopped | Avg / trade |
|---|---|---|---|---|
| -0.5% | +2% | 5..42% | 94..56% | -0.92..-0.23% |
| -0.5% | +5% | 3..22% | 96..76% | -0.89..-0.06% |
| -1% | +2% | 14..48% | 84..50% | -1.16..-0.25% |
| -1% | +3% | 11..38% | 87..60% | -1.12..-0.19% |
| -1% | +5% | 8..27% | 89..70% | -1.08..-0.05% |
| -2% | +5% | 22..34% | 73..60% | -0.90..-0.09% |
| -3% | +5% | 33..40% | 57..51% | -0.58..-0.06% |
| -5% | +10% | 22..23% | 44..43% | +0.01..+0.17% |
| -8% | +10% | 25% | 26% | +0.28..+0.32% |
| -8% | +20% | 7% | 28..27% | +0.43..+0.48% |

Right after a breakout the price usually dips back: 46% of entries close below the entry on the entry day and 72% have a
down close by the next day (`peak_study.py`), most of them recovering later. A tight stop sells that normal dip.
Every row with a stop of 2% or tighter is negative even at the optimistic bound. (Full 36-row grid: section 2 of the
script's output.)

### 5.5 Acting on the first days

Entries grouped by their close 3 sessions in, and what the method's own trade (+20% / loss point) made in the end:

| Day 3 | Share | Won in the end | Avg final net | 95% interval |
|---|---|---|---|---|
| all | 100% | 29.7% | +1.19% | +0.18..+2.10 |
| below the entry | 45.9% | 17.4% | -1.96% | -2.74..-1.20 |
| 0..+2% | 25.8% | 30.3% | +1.47% | +0.18..+2.70 |
| +2% or more | 28.3% | 49.3% | +6.05% | +4.50..+7.45 |

A good start is a good sign (half of them won), but part of the +6% is the gain already made by day 3. Acting on it:

| Rule | Avg / trade | Won | 95% interval |
|---|---|---|---|
| method as is | +1.19% | 30% | +0.18..+2.10 |
| sell at day 3 if below the entry | +0.66% | 22% | -0.10..+1.36 |
| sell at day 3 if under +2% | +0.36% | 31% | -0.16..+0.84 |
| buy only at the day-3 close once +2% up (717 trades) | +1.53% | 49% | -0.01..+2.94 |

Cutting early sells the slow starters that later recover. Waiting for +2% before buying is not clearly better.

## 6. Case studies checked on Yahoo charts

Prices here are EODHD's; Yahoo's chart can differ by up to about 1% (dividend adjustment). Dates and shape match.

### ACO-X.TO, July 2026 (owner's screenshot, 6-month chart)

Entry 2026-07-08 at 74.73 (Yahoo: open 74.46, high 75.30, close 74.81). Highs after entry:

| Session | Date | High | vs entry |
|---|---|---|---|
| 4 | 07-14 | ~76.1 | +1.8% |
| 5 | 07-15 | ~76.5 | +2.3% |
| 6 | 07-16 | ~77.5 | +3.7% |
| 7 | 07-17 | ~78.7 | +5.3% |
| 11 | 07-23 | ~80.3 | +7.4% |
| 17 | 07-30 | 81.41 | +8.9% (peak) |

Then August slid back; on **2026-09-02** the low (~72.15) went under the loss point 72.37 and the +20% method sold at
-3.2%. The jump from ~74 to ~81 came in early October, a month after the sale; 92.52 on 2026-12-04.
**With a short-term take profit this trade was a win** (+2% by day 5, +5% by day 7). Under the +20% rule it was a loss.
The chart plots closes, the loss point uses the intraday low, so the September dip looks smaller on the chart.

### CNQ.TO, October 2026 (owner's screenshot, 1-year chart)

Entry 2026-10-13 at 72.35; it closed 74.19 the same day (+2.5%) and peaked at 78.60 on 10-30 (+8.6%), then fell to the
loss point 66.56 on 11-10 (-8.0%); 67.00 on 2026-12-04. Same story as ACO-X: a short-term win, a +20%-rule loss.

### Lesson about the first list

The first ten "failures" given to the owner were trades the **+20% rule** lost. Several of them (ACO-X, CNQ, TECK-B,
SHOP, CM, NA, AEM, ABX) first rose 3-9%, so a short-term take profit would have won them. They show the +20% exit's
weakness, not a failed trigger. The second list (6.2) shows trigger failures.

### 6.1 Trades the +20% rule lost (stop hit)

| Ticker | Entry day | Entry | Peak (day, gain) | Sold (day, price) | Result | Close 2026-11 |
|---|---|---|---|---|---|---|
| ACO-X.TO | 2026-07-08 | 74.73 | 81.41 07-30, +8.9% | 09-02, 72.37 | -3.2% | 88.20 |
| SHOP.TO | 2025-02-11 | 176.99 | 183.53 02-18, +3.7% | 02-24, 162.83 | -8.0% | 196.02 |
| CNQ.TO | 2026-10-13 | 72.35 | 78.60 10-30, +8.6% | 11-10, 66.56 | -8.0% | 67.16 |
| TECK-B.TO | 2026-08-21 | 94.70 | 99.91 09-08, +5.5% | 10-21, 87.16 | -8.0% | 78.32 |
| CM.TO | 2026-10-27 | 163.50 | 169.30 11-05, +3.5% | 11-19, 152.61 | -6.7% | 148.90 |
| NA.TO | 2024-11-18 | 135.00 | 141.15 12-03, +4.6% | 12-06, 131.75 | -2.4% | 201.46 |
| AEM.TO | 2025-03-27 | 153.94 | 158.10 04-01, +2.7% | 04-03, gap 144.64 | -6.0% | 243.49 |
| ABX.TO | 2026-01-26 | 71.94 | 74.00 01-29, +2.9% | 01-30, gap 64.50 | -10.3% | 51.05 |
| ENB.TO | 2025-03-31 | 64.25 | 64.78 04-03, +0.8% | 04-07, gap 57.28 | -10.8% | 67.97 |
| MG.TO | 2026-10-16 | 95.84 | 96.16 10-16, +0.3% | 10-22, 88.18 | -8.0% | 90.13 |

Three patterns: up first and then the loss point (most); stopped on a normal dip before a large rise (NA +49%, AEM +58%
since); a gap through the loss point, sold below plan (AEM, ABX, ENB, the April 2025 tariff drop).

### 6.2 Trigger failures: never +2% within 10 sessions

723 of 2,626 entries (**28%**) never reached +2% within two weeks. Liquid examples:

| Ticker | Entry day | Entry | Best in 2 weeks | Lowest in 2 weeks | Close after 2 weeks |
|---|---|---|---|---|---|
| SHOP.TO | 2024-12-17 | 170.75 | 171.84 (+0.6%) | 150.37 on 12-20 (-11.9%) | 157.87 (-7.5%) |
| WPM.TO | 2024-05-21 | 78.15 | 78.95 (+1.0%) | 71.52 on 06-04 (-8.5%) | 72.20 (-7.6%) |
| TFII.TO | 2024-07-25 | 217.55 | 219.57 (+0.9%) | 196.89 on 08-09 (-9.5%) | 198.01 (-9.0%) |
| ENB.TO | 2025-03-31 | 64.25 | 64.78 (+0.8%) | 56.51 on 04-09 (-12.0%) | 61.05 (-5.0%) |
| LUG.TO | 2026-01-26 | 117.66 | 119.19 (+1.3%) | 94.41 on 02-05 (-19.8%) | 102.21 (-13.1%) |
| SU.TO | 2026-07-31 | 94.04 | 94.60 (+0.6%) | 83.59 on 08-07 (-11.1%) | 92.59 (-1.5%) |
| CM.TO | 2026-08-14 | 171.64 | 172.87 (+0.7%) | 155.80 on 08-27 (-9.2%) | 159.09 (-7.3%) |
| MG.TO | 2026-10-16 | 95.84 | 96.16 (+0.3%) | 86.62 on 10-23 (-9.6%) | 88.91 (-7.2%) |
| CVE.TO | 2026-10-20 | 47.45 | 47.46 (+0.0%) | 42.31 on 11-03 (-10.8%) | 43.03 (-9.3%) |
| IMO.TO | 2026-10-30 | 192.40 | 194.17 (+0.9%) | 170.40 on 11-10 (-11.4%) | 183.74 (-4.5%) |

The pattern: the price touches the entry, barely goes above it, then falls. These are the "rest sold at" trades of 5.2
and the reason the take-profit strategy comes out at about zero.

## 7. What it would take to make it work

The short-term trigger needs a way to tell, before the entry or within its first hours, the ~3 in 10 that fail from
the ~7 in 10 that rise. Already tried and failed: tight stops (5.4), day-3 exits (5.5), market regime, rank >= 90,
relative-strength line high and EPS growth (PLAN.md), the VCP score (`research/vcp/`). Untested ideas, each needing its
own rule written before its result:
- intraday data (5- or 15-minute bars) to see how the pivot is crossed: on volume, early in the day, holding above it.
  EODHD intraday is not in the current plan (HTTP 403);
- the strength of the sector or of the whole market on the trigger day;
- a forward record: the tab now follows every bought setup to its exit, so the live outcome of each trigger accumulates
  from 2026-11-25; after 50-100 trades it can be compared with these tables.

## 8. How to read the tab

- "Result" is a paper result before costs; it says nothing yet about the end of the trade.
- A row that is up 2-5% after a few days is normal (about 7 in 10); history says roughly 3 in 10 of the current
  setups will be trigger failures, and that +20% is reached by only about 1 in 4 within three months.
- Two good weeks with 8 related names is one observation; judge after many more trades.

## 9. Changes made on 2026-12-06

| Commit | Change |
|---|---|
| db97b9e | A bought setup is followed until it exits (was frozen after its 5-session week: ACO-X.TO, NPI.TO, PPL.TO showed stale prices); new `time` exit state and `exit_price` column (actual fill, e.g. a gap through the stop); the tab keeps an exit 5 sessions. The three stale rows were refreshed on the Pi from the 12-04 bars (backup `data/minervini.db.bak-2026-12-06`). |
| 2b39661, 46f7340 | Clicking a row (or its ticker link) selects it. |
| 0030330 | The table's sort is remembered in the browser (opt-in `data-sort-key` in `static/dashboard.js`). |
| e74fe6b, 404859a | Yahoo links go to `ca.finance.yahoo.com` (Minervini and RBC tabs; the others already did). |

## 10. Limits of this study

- Daily bars: the order of the low and high within a day is unknown; bounds are given where it matters.
- Descriptive, many rows looked at, nothing pre-registered: a single good row would not be evidence.
- No portfolio: overlapping trades count separately; entries cluster in strong markets, so trades are not independent
  (the block intervals allow for this partly).
- EODHD prices differ slightly from Yahoo's; the live tab uses Yahoo bars.
- The live order stands 5 sessions; this study uses the next-session trigger only (52% of one-week orders were bought,
  LIVE_PLAN.md).

## 11. Reproduce

```bash
python -m research.minervini.excursion_study     # sections 1-7 of the output = sections 5-6 here
python -m research.minervini.bracket_study       # earlier stop/target grid within 10 sessions
python -m research.minervini.peak_study          # day of the peak, entry-day closes
python -m research.minervini.hold_study          # fixed holding periods
```
