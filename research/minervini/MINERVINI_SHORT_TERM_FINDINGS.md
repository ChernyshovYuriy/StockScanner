# Minervini trigger as a short-term trade (days to a few weeks): findings

Owner's question, 2026-12-06. Descriptive study, not a pre-registered test: it measures, it does not choose a rule.
Everything here can be re-run with `python -m research.minervini.excursion_study` (about 35 seconds).
Corrected the same day after five external reviews (section 12; corrections listed in section 13).

## 1. Verdict in plain words

- **The short-term rises are volatility, not an edge.** 62% of entries reach +2% within a week and 79% within four
  weeks, but a random price with no upward tendency and these stocks' volatility (about 2% a day) gives the same
  shares within 1.3 points (Claude Web's check, section 12.5). "Most entries go up a few percent soon" is what any stock
  that moves 2% a day does; it does not show that the pivot rule adds anything.
- **There is no separate group of "failed triggers".** About 28% of entries never reach +2% within two weeks; the same
  random price gives 28.2%. They are the other side of the same random movement, which is why no filter has found them
  in advance (tight stops, day-3 exits, market regime, rank >= 90, relative-strength high, EPS growth, the VCP score).
- **Exit rules cannot make money from an entry with no tendency to rise.** If the price after entry has no drift,
  no combination of take profit, stop and time limit changes the average return before costs. That is why every
  take-profit rule averages -0.3% to +0.6% a trade after costs (section 5.2) and every tight stop loses (5.4).
- **The pivot adds nothing clear over the trend template.** Compared with the 10 trend-template stocks of nearest
  volatility on the same day, bought with the same stop and exit, the +20% method's excess is about zero
  (+0.1 / +0.5 / -0.0% a trade in the three periods on survivorship-free data, PLAN.md). On 10,243 US trades it is
  about -0.5% (`research/us/PLAN.md`).
- **Liquid names show no gross short-term edge.** The only return above XIU before costs is in illiquid names, where
  the cost tiers and the touch fills of this study are least realistic (section 5.3).
- **The live tab's first two weeks prove nothing yet.** 6 of 8 above the entry, 5 of 8 at +2% or more, but 7 of the 8
  filled 2-5 sessions after the setup was found (this study buys only on the next session), and they are related
  Canadian names bought in two days of one rising market.

The long-run version (+20% target, stop at the rest low, at most 8%) is the best exit tested, +1.2% to +1.8% a trade,
but it is the best of many tries, its excess over same-day peers is about zero, removing the top 5% of trades leaves
about +0.2% a trade (Claude Web's estimate), and as a portfolio it trails XIU with dividends on survivorship-free data
(PLAN.md, LIVE_PLAN.md). **Nothing trades on this strategy.** The tab and the evening email are a watch list.

## 2. The strategy as implemented

Same functions in the backtest (`method.py`, `backtest.py`) and in the live scan (`scan.py`, which reproduces the
backtest's candidates exactly).

**Setup at a close** (all must hold):
1. Trend template: close above the 150- and 200-day averages; 150 above 200; 200 higher than 21 sessions ago; 50 above
   150; close above 50; close at least 1.30 x the 52-week low and at least 0.75 x the 52-week high; 12-month strength
   rank at least 70 among the names eligible that day (price >= $1, 20-day dollar volume >= $1M, 252 sessions).
2. Tight rest: pivot P = highest high of the last 30 sessions, made 5-29 sessions ago; the lowest low since then is at
   most 10% under P, and that pullback is shallower than the deepest one of the 60 sessions before the pivot.
3. Dry volume: the last 5 sessions average less than the 50-day average (which includes those 5 days).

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

How close this is to Minervini's own method (from Claude Web's review, checked against PLAN.md):

| Element | Minervini | As implemented |
|---|---|---|
| Trend template | 8 criteria, RS >= 70 (prefers 80-90s) | All 8; RS = 12-month rank, last quarter double; rank >= 90 tested, no help |
| Contraction | 2-6 pullbacks, each tighter | One pullback <= 10%, shallower than the prior 60 sessions' deepest; a multi-contraction VCP score failed separately (`research/vcp/`) |
| Volume dry-up | very low in the final contraction | 5-day average < 50-day average |
| Breakout volume | heavy volume on the breakout day | buy-stop at the pivot; a volume-confirmed entry (close above P on >= 1.4x volume) was tested and lost |
| Fundamentals, catalyst | earnings and sales acceleration | EPS +25% filter tested, no help; sales and catalysts not tested (no point-in-time data) |
| Market filter | only in a confirmed uptrend | XIU above its rising 200-day tested, no help; breadth not tested |
| Exits | sell into strength, breakeven and trailing stops | +20% won against +10%, 2R, 3R, half-and-breakeven, 50- and 20-day trails, one month |
| Sizing, pyramiding | by risk, add to winners | backtest portfolio sized by risk (1%, 12.5% cap, 8 slots); no pyramiding |

## 3. What the tab shows now (scan of 2026-12-04)

16 setups found 2026-11-25..2026-12-03: 8 bought, 5 waiting for their entry, 3 expired. The 8 bought:

| Ticker | Found | Bought | Session of fill | Entry | Loss point | Take profit | Last (12-04) | Result |
|---|---|---|---|---|---|---|---|---|
| NPI.TO | 11-25 | 12-01 | 4th | 24.68 | 23.37 (-5.3%) | 29.62 | 25.62 | +3.8% |
| PPL.TO | 11-26 | 12-01 | 3rd | 72.20 | 67.24 (-6.9%) | 86.64 | 73.75 | +2.1% |
| CJT.TO | 11-27 | 12-01 | 2nd | 112.71 | 105.00 (-6.8%) | 135.25 | 115.31 | +2.3% |
| CNR.TO | 11-27 | 12-01 | 2nd | 183.80 | 175.16 (-4.7%) | 220.56 | 183.40 | -0.2% |
| ACO-X.TO | 11-25 | 12-02 | 5th | 90.01 | 86.45 (-4.0%) | 108.01 | 92.52 | +2.8% |
| BHC.TO | 11-27 | 12-02 | 3rd | 12.66 | 11.65 (-8.0%) | 15.19 | 13.18 | +4.1% |
| CP.TO | 11-27 | 12-02 | 3rd | 136.04 | 128.51 (-5.5%) | 163.25 | 136.61 | +0.4% |
| DRX.TO | 12-01 | 12-02 | next | 24.13 | 22.20 (-8.0%) | 28.96 | 23.69 | -1.8% |

6 of 8 above the entry, 5 of 8 at +2% or more, average +1.7% before costs, 2-3 sessions after entry. None has reached its
loss point or +20%. The owner's reading: "if I sold everything now I would be in profit, assuming the two negatives are
cut by a stop". Section 5 measures exactly that across history.

How these compare with history at the same age (close 3 sessions after entry, 2,650 entries):

| | History | Tab, 2026-12-04 |
|---|---|---|
| Above the entry | 53% | 6 of 8 (75%) |
| At +2% or more | 28% | 5 of 8 (62%) |

The comparison is loose: the history row is next-session fills at day 3, while 7 of the 8 tab fills came on the 2nd-5th
session after the setup and are 2 or 3 sessions old. If the 8 were independent, 6 of 8 above the entry would happen
about 19% of the time by chance and 5 of 8 at +2% about 5% (Claude Web's figures); they are not independent.

## 4. Data and method of this study

- **Data:** EODHD Canada (`research/quant/data/eodhd_canada.duckdb`, loaded through `eodhd_retest.load()`), every listed
  name including ~4,700 that later stopped trading, so no survivorship bias. Prices are split-adjusted, not
  dividend-adjusted; this study credits no dividends (short holds: a slight understatement).
- **Entries:** every setup whose pivot is crossed the next session, bought at max(open, pivot), not if the open is above
  1.05 x pivot; first trigger per pivot only; 2011-01-12..2026-11-25: **2,650 entries**. No portfolio limits: each entry
  counts once, whatever else was open.
- **Costs:** by liquidity (`eodhd_retest.tiered`), average **0.53%** a round trip; 0.15% for the 563 most liquid entries.
- **Same-day order:** daily bars do not show whether the low or the high came first. Where it matters, two bounds are
  given (pessimistic: the stop first; optimistic: the target first, and the entry day's low ignored when the day opened
  below the pivot). A gap through a level fills at the open.
- **Intervals:** 95% intervals of the mean per trade, resampling 13-week blocks (`breakouts.backtest.block_interval`).
- **Biases that favour the take-profit results** (section 10): targets fill on a touch of the high; the buy fills
  exactly at the pivot; in 5.2 the method's stop starts the session after the entry.

## 5. Results

### 5.1 How far entries go up (no stop)

Share of entries whose high reaches at least +X% above the entry within N sessions (entry day included):

| Within | +2% | +3% | +4% | +5% | +7% | +10% | +15% | +20% |
|---|---|---|---|---|---|---|---|---|
| 5 sessions | 62.0 | 46.7 | 36.1 | 27.7 | 16.2 | 8.4 | 2.6 | 1.1 |
| 20 sessions | 79.1 | 69.8 | 61.4 | 53.6 | 40.8 | 27.0 | 14.3 | 7.3 |
| 60 sessions | 87.2 | 82.2 | 76.7 | 72.2 | 62.4 | 49.2 | 33.8 | 23.7 |

**Reading (corrected):** these shares are set by volatility. A random price with zero expected change, median
volatility 2.0% a day, reproduces all 24 cells within 1.3 points (best-fit drift 0.000% a day; section 12.5). The owner's
observation that most entries rise a few percent soon is true, but it is true of any stock that moves this much.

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

**With the method's stop** (rest low, at most 8%, from the session after the entry: a stop placed with the fill could
also trigger on the entry day, so these rows are slightly flattering):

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
0.5% cost; 21 are sold at about -6.9%. 79 x 1.5 = +118 against 21 x 6.9 = -144: about -0.2% a trade. This is not a
special flaw of this trigger: with no drift after entry, any take-profit / stop / time-limit rule averages about minus
the cost plus what the market did meanwhile (the optional stopping theorem). The break-even arithmetic (Grok): with 28%
failures at about -8% and 0.53% costs, the other 72% would need to average about +3.9%.

### 5.3 Liquid names, and zero cost (reading corrected)

| Sell within | Target | Liquid: reached | Liquid: won | Liquid: avg net | Liquid 95% | All names, zero cost | XIU same days |
|---|---|---|---|---|---|---|---|
| 5 sessions | +2% | 54.9% | 62.0% | -0.19% | -0.45..+0.05 | +0.26% | +0.04% |
| 5 sessions | +5% | 20.4% | 51.3% | -0.06% | -0.37..+0.23 | +0.50% | +0.11% |
| 10 sessions | +3% | 52.8% | 61.5% | -0.09% | -0.40..+0.21 | +0.47% | +0.10% |
| 10 sessions | +5% | 32.0% | 53.5% | -0.07% | -0.50..+0.36 | +0.66% | +0.19% |
| 20 sessions | +2% | 74.1% | 75.7% | -0.20% | -0.64..+0.23 | +0.32% | +0.17% |
| 20 sessions | +5% | 44.2% | 57.2% | +0.02% | -0.68..+0.70 | +0.68% | +0.33% |
| 20 sessions | +10% | 21.0% | 52.4% | +0.53% | -0.38..+1.41 | +1.08% | +0.52% |

The first version said the zero-cost results were "about what XIU made over the same days". That was wrong: on short
holds they are 2-6 times XIU. The correct reading (Claude Web's back-calculation from these rows):
- **Liquid names (563, cost 0.15%) have no gross edge:** before costs they make -0.05% to +0.17% a trade on 6 of 7 rows.
- **The gross return above XIU is in illiquid names** (about +0.3% to +1.2% a trade before costs), where the touch fill
  on the target and the fill exactly at the pivot are least realistic. After their own costs (about 0.63%) and XIU over
  the same days they come to -0.38% to +0.04% a trade.

### 5.4 A tight stop (the owner's -0.5% / -1% idea)

Stop X% under the entry, target Y% above, at most 20 sessions, after costs (pessimistic..optimistic bound; the entry
day's low counts here, unlike 5.2):

| Stop | Target | Target first | Stopped | Avg / trade | Random price (target first / stopped) |
|---|---|---|---|---|---|
| -0.5% | +2% | 5..42% | 94..56% | -0.92..-0.23% | 25.0 / 74.9% |
| -0.5% | +5% | 3..22% | 96..76% | -0.89..-0.06% | 12.4 / 87.1% |
| -1% | +2% | 14..48% | 84..50% | -1.16..-0.25% | 35.6 / 64.3% |
| -1% | +3% | 11..38% | 87..60% | -1.12..-0.19% | 27.6 / 72.1% |
| -1% | +5% | 8..27% | 89..70% | -1.08..-0.05% | 18.7 / 80.1% |
| -2% | +5% | 22..34% | 73..60% | -0.90..-0.09% | 28.2 / 68.3% |
| -3% | +5% | 33..40% | 57..51% | -0.58..-0.06% | 35.1 / 58.5% |
| -5% | +10% | 22..23% | 44..43% | +0.01..+0.17% | 21.4 / 50.8% |
| -8% | +10% | 25% | 26% | +0.28..+0.32% | 24.8 / 32.8% |
| -8% | +20% | 7% | 28..27% | +0.43..+0.48% | 7.0 / 34.8% |

Right after a breakout the price usually dips back: 46% of entries close below the entry on the entry day and 72% have a
down close by the next day (`peak_study.py`). For stops of 2% or tighter the study matches the random price. **The one
place the data does better than random is wide stops:** with -3% to -8% stops, 1.5-8 points fewer trades are stopped
than the random price predicts, i.e. deep drops are a little rarer than volatility alone implies. That is the only
departure from the null in this study.

### 5.5 Acting on the first days

Entries grouped by their close 3 sessions in, and what the method's own trade (+20% / loss point) made in the end:

| Day 3 | Share | Won in the end | Avg final net | 95% interval |
|---|---|---|---|---|
| all | 100% | 29.7% | +1.19% | +0.18..+2.10 |
| below the entry | 45.9% | 17.4% | -1.96% | -2.74..-1.20 |
| 0..+2% | 25.8% | 30.3% | +1.47% | +0.18..+2.70 |
| +2% or more | 28.3% | 49.3% | +6.05% | +4.50..+7.45 |

A good start goes with a better end, but part of the +6% is the gain already made by day 3. Acting on it:

| Rule | Avg / trade | Won | 95% interval |
|---|---|---|---|
| method as is | +1.19% | 30% | +0.18..+2.10 |
| sell at day 3 if below the entry | +0.66% | 22% | -0.10..+1.36 |
| sell at day 3 if under +2% | +0.36% | 31% | -0.16..+0.84 |
| buy only at the day-3 close once +2% up (717 trades) | +1.53% | 49% | -0.01..+2.94 |

Cutting early sells the slow starters that later recover. Waiting for +2% before buying is not clearly better.

## 6. Case studies checked on Yahoo charts

Prices here are EODHD's, split-adjusted but not dividend-adjusted, and they match Yahoo's chart (ACO-X.TO 2026-07-08:
EODHD entry 74.73 inside Yahoo's range 74.23-75.30). The first version said they could differ by about 1% from dividend
adjustment; that difference was in the local Yahoo cache (`data/market_cache.db`), which is dividend-adjusted.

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
weakness, not a failed trigger. Single charts in either direction are anecdotes: the random-price check (5.1) says a
stock with this volatility does both often.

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
since); a gap through the loss point, sold below plan (AEM, ABX, ENB, the April 2025 tariff drop). ENB and ABX filled
beyond the 8% cap.

### 6.2 Entries that never reached +2% within 10 sessions

723 of 2,626 entries (**28%**; a random price with this volatility gives 28.2%). Liquid examples:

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

The pattern: the price touches the entry, barely goes above it, then falls. These are the "rest sold at" trades of 5.2.
Several are the same bet: CNQ, CVE and IMO triggered within three weeks of October 2026 and fell with oil; SU in July.

## 7. What it would take to make it work

An exit rule cannot do it (5.2, 5.4). It needs an **entry** that shows a tendency to rise after the trigger, measured
against a matched control (the same day's trend-template stocks of similar volatility that did not trigger), not
against nothing. Already tried at entry and failed: market regime, rank >= 90, relative-strength line high, EPS growth,
the VCP score, a volume-confirmed entry, the whole method on US stocks. Untested, each needing its rule and pass
condition written before its result:
- Minervini-faithful setup: two or more pullbacks, each tighter, a small final one with the stop at its low, a breakout
  close on heavy volume (daily bars suffice), liquid names only, judged against the matched control;
- market breadth / sector strength on the trigger day;
- fundamentals (sales and earnings acceleration): needs EODHD's fundamentals add-on (deferred 2026-12-03);
- intraday quality of the pivot crossing: needs 5- or 15-minute bars (EODHD intraday returns 403; Yahoo keeps about 2
  years of hourly bars, survivors only, with unreliable hourly volume).
The odds are low: every entry idea so far has failed, and the matched-control excess of the method is about zero.

## 8. How to read the tab, and the forward record

- "Result" is a paper result before costs; it says nothing yet about the end of the trade.
- A row up 2-5% after a few days is what these stocks' volatility produces; so is a row down 2-5%.
- Most live fills come 2-5 sessions after the setup was found, a population this study did not measure (the one-week
  order was measured for the +20% exit in LIVE_PLAN.md: 4.4% a year against XIU's 10.9% with dividends).
- **Forward record, sized honestly (Claude Web):** a +20%-method trade's result has a spread of about 9%. With 100
  independent trades the 95% interval on the mean is about +/-1.7%, so it cannot confirm +1.2% a trade; that needs
  about 200 independent trades, +0.5% about 1,200, and correlated fills need more. 50-100 trades can only catch a
  broken implementation or a very large edge. The tab follows every bought setup to its exit from 2026-11-25.

## 9. Changes made on 2026-12-06

| Commit | Change |
|---|---|
| db97b9e | A bought setup is followed until it exits (was frozen after its 5-session week: ACO-X.TO, NPI.TO, PPL.TO showed stale prices); new `time` exit state and `exit_price` column (actual fill, e.g. a gap through the stop); the tab keeps an exit 5 sessions. The three stale rows were refreshed on the Pi from the 12-04 bars (backup `data/minervini.db.bak-2026-12-06`). |
| 2b39661, 46f7340 | Clicking a row (or its ticker link) selects it. |
| 0030330 | The table's sort is remembered in the browser (opt-in `data-sort-key` in `static/dashboard.js`). |
| e74fe6b, 404859a | Yahoo links go to `ca.finance.yahoo.com` (Minervini and RBC tabs; the others already did). |
| 743add6 | `excursion_study.py` and the first version of this document. |

## 10. Limits of this study

- Daily bars: the order of the low and high within a day is unknown; bounds are given where it matters.
- Fills: targets fill on a touch of the high (a resting order on a thin name may not fill on one print); the buy fills
  exactly at the pivot (a buy-stop on a breakout usually fills above it); in 5.2 the stop starts the session after the
  entry. All three flatter the take-profit rows, most in illiquid names.
- Population: next-session fills only; the live order stands 5 sessions and most live fills are on sessions 2-5.
- No matched control in this study (the +20% method has one in PLAN.md, about zero excess); XIU over the same days is
  shown beside each row without an interval for the difference, and without a beta adjustment.
- Descriptive, many rows looked at, nothing pre-registered: across this study and the earlier ones (PLAN.md, bracket,
  peak, hold, VCP) there have been about 70 looks, so a single good row is not evidence.
- No portfolio: overlapping trades count separately; entries cluster by sector and week (oil, gold, banks), so the
  13-week block intervals are, if anything, too narrow.
- No dividends credited (short holds; a slight understatement). Data from 2011: 2000-02 and 2008 cannot be tested.
- Not checked yet: delisted names open at their last bar, ticker reuse and joined histories (the EODHD clean layer
  quarantines suspect spikes, 0.1% of bars), interlisted names breaking out on USD/CAD moves.

## 11. Reproduce

```bash
python -m research.minervini.excursion_study     # sections 1-7 of the output = sections 5-6 here
python -m research.minervini.bracket_study       # earlier stop/target grid within 10 sessions
python -m research.minervini.peak_study          # day of the peak, entry-day closes
python -m research.minervini.hold_study          # fixed holding periods
```

## 12. External reviews (2026-12-06)

The owner gave the first version of this document to four assistants. None had the code, PLAN.md or the data; their
code-level points were checked here. Status: **right** (accepted), **done** (already tested elsewhere), **wrong**,
**open** (untested).

### 12.1 Gemini, adversarial review

Verdict: broken as a short-term strategy, unverified as a portfolio engine. Same as this document.

| Point | Status |
|---|---|
| No breakout-volume confirmation | done: a volume-confirmed entry lost to the buy-stop (PLAN.md) |
| No fundamentals | done in part: EPS +25% no help; catalysts and sales open |
| Single pullback, not a VCP | done: VCP score failed (`research/vcp/`) |
| No walk-forward | done for the method: chosen on 2011-18, failed on 2019-23 and 2024-26 (PLAN.md); this study is descriptive |
| No portfolio limits | done for the method (1% risk, 8 slots, 12.5% cap); right for this study |
| Live 5-session order never tested | done: LIVE_PLAN.md (4.4% a year vs XIU 10.9%) |
| Removing the top 5-10% collapses the averages | right for the +20% exit; wrong for take-profit rules, whose wins are capped |
| Gaps through stops, correlated positions | right (6.1, 10) |
| Buy-stop slippage at the pivot | right (10) |
| No per-period breakdown | right, open |
| Stale-row bug | right, fixed (db97b9e) |
| EODHD vs Yahoo price drift | wrong: EODHD matches Yahoo's raw chart (6) |
| Multiple comparisons | right (10) |

### 12.2 Grok, adversarial review

Verdict: fragile/broken short-term; long run thin and trailing XIU. It called the study unusually honest.

| Point | Status |
|---|---|
| Market-breadth filter | open (only XIU above its rising 200-day was tested) |
| Parameter sensitivity | done: every setting +/-20%, still positive per trade, book still behind XIU (PLAN.md) |
| Random trend-template benchmark | done: same-day template peers, excess about zero (PLAN.md); template-only monthly book |
| Walk-forward, VCP, portfolio | as 12.1 |
| The tab presents short-term as viable | wrong: the tab's take profit is +20% and its banner says the method trails XIU |
| Over-reading 6 of 8 green | right |

### 12.3 Gemini, how to make it profitable

| Suggestion | Status |
|---|---|
| Drop +2-5% scalps | right (this document) |
| No stops tighter than 3-5%; size by risk | done: the method's stop and the backtest's sizing |
| Runner / trailing exits | done: lost to all at +20% (PLAN.md) |
| Backtest the 5-session order | done (LIVE_PLAN.md) |
| True VCP, breakout conviction | done, failed |
| Market or sector alignment | market done (no help); sector/breadth open |
| Sector caps | open; in the core sleeve a sector cap gave no return but a smaller drawdown |
| Earnings/sales acceleration, catalysts | EPS done; the rest open (no data) |
| Walk-forward, XIU with dividends | done |
| Size for gaps | right as an operating rule; creates no edge |
| Forward lab | in place (db97b9e) |

### 12.4 Grok, what it would take

Its arithmetic is right (5.2): with 28% failures at about -8%, winners must average about +3.9% to break even; at 15%
failures and -6.5%, about +1.8%. Suggested tests: trigger-day market and sector strength (open), breakout-day volume as a
filter on short-term targets (tested only as an entry for the +20% exit), multi-stage VCP (done), scaled exits (done
in close variants), intraday crossing quality (open, needs data). After 12.5, the premise needs restating: the "failures"
are not a separate population to filter out, so a filter has to show drift against a control, not just fewer failures.

### 12.5 Claude Web, adversarial audit

The strongest review. Its own document: `/home/yurii/Documents/Minervini TSX system adversarial audit.md` (local, with
its `rw_check.py` attached in that chat). Verdict: broken as a short-term trade, unproven as a long-term one; data
handling sound, headline reading wrong.

| Point | Status |
|---|---|
| A driftless random price (median volatility 2.0% a day) reproduces table 5.1 within 1.3 points and the 28% never-+2% rate | right; sections 1, 5.1, 6.2 rewritten |
| "Failed triggers" are not a population | right; framing dropped |
| Exit rules cannot create edge without drift (optional stopping) | right; section 7 rewritten |
| Zero-cost reading of 5.3 wrong; liquid names have no gross edge | right; 5.3 rewritten |
| Only departure from random: fewer deep stops with wide stops | right; noted in 5.4 |
| Removing the top 5% of +20% trades leaves about +0.2%, top 10% about -0.8% | accepted (its computation) |
| No matched control | wrong for the method (PLAN.md has same-day template peers, excess about zero, which supports its thesis); right for this study |
| Breakeven and trailing exits untested | wrong: tested (PLAN.md) |
| Live fills mostly outside the studied population | right (3, 8) |
| Stop ignored on the entry day | right for 5.2 (noted) |
| Targets fill on a touch; buy fills at the pivot | right (10) |
| Dividend-adjusted bars against raw live prices | wrong: EODHD bars are split-adjusted only, dividends credited separately in the method's re-test |
| Rank universe may leak | checked: ranked among names eligible that day; no leak |
| 5-day volume inside the 50-day average | confirmed, but it makes the dry test slightly harder, not easier; negligible |
| Delisted trades, ticker reuse, bad prints | open checks (10) |
| Interlisted names breaking out on USD/CAD | open, probably small |
| Run on US data | done: 10,243 trades, +0.12% a trade (-0.7..+0.9), excess vs template peers about -0.5%, failed every check (`research/us/PLAN.md`) |
| Forward record: about 200 independent trades to confirm +1.2% | right; section 8 |
| Probabilities: short-term edge under 5%, the +20% method about 10% | consistent with everything here |

### 12.6 Where the reviews leave it

All five agree: no short-term edge; the +20% method is thin and behind XIU. Since the matched-control excess is about
zero on Canadian and US stocks and the short-term rises match random movement, no further exit or filter work is
planned on this method. The forward record continues. A new entry hypothesis (section 7) would be run once, written down
first, against the matched control.

## 13. Corrections to the first version (743add6)

1. Headline "the trigger is real in the short run" replaced: the short-term rises match random movement at these
   stocks' volatility.
2. "About 3 in 10 failed triggers ... nothing separates them" reframed: they are not a separate group.
3. 5.3: zero-cost results are 2-6 times XIU on short holds, not "about the same"; liquid names show no gross edge.
4. 6: EODHD prices match Yahoo's raw chart; the ~1% difference was the local dividend-adjusted Yahoo cache.
5. 5.2 / 10: the entry-day stop, touch fills and pivot fills flatter the results.
6. 1 / 7: the method's matched-control excess (about zero) and the US result added.
7. 8: the forward record needs about 200 independent trades to confirm +1.2% a trade, not 50-100.
8. 3: the session of each live fill added; 7 of 8 are outside the studied population.
