# Daily Minervini scan of Canadian stocks, by email

Alert only: no orders, no positions, no capital. The rules are exactly those backtested (PLAN.md), which did not pass their
check; every email says so.

## Every weekday evening
1. Reuse the bars the 17:45 breakout scan downloads (no extra Yahoo requests): that scan saves the session's bars to
   `cache/` when it finishes; this one reads them. Separate service, so neither can break the other.
2. Eligible names -> trend template (rank among all eligible names) -> tight rest -> dry volume. Same functions as the
   backtest (`method.py`).
3. Candidate: setup valid at tonight's close and price within 5% under the pivot (94% of past trades triggered from there).
4. Email only if at least one candidate is new (this name and pivot not emailed before). Nothing else is ever sent, except a
   failure notice. Expected: about 1 new candidate a day, no email on about half of days.

## Email, per candidate
Entry: buy above the pivot; do not pay more than pivot x 1.05. Loss: max(rest low x 0.999, entry x 0.92). Take profit: entry x 1.20.
Also: close and distance to the pivot, risk %, rest length and depth, strength rank, volume. Then earlier candidates that are
still valid, and those to cancel (rest broken / volume no longer dry / template lost). Footer: past odds.

## Phases
1. Test one question first, rule written before: an order left standing 5 sessions (how a person would use an email) against the
   tested one-session order. The email then states whichever rule was tested.
2. `scan.py`: candidates from bars; own SQLite `data/minervini.db` (candidates, runs); tests; equality with the backtest's setups.
3. Email text, new/valid/cancelled logic, failure notice; tests with injected bugs.
4. Dry run on the Pi against a known session; units `stockscanner-minervini.{service,timer}` (18:20, 21:40 if the first had no bars).
5. Commit, push, enable; CLAUDE.md and system/info lines.
6. Later, optional: record whether each candidate triggered, stopped or reached +20%, so the live record can be judged after
   50-100 trades.

## Failure handling
Breakout scan not finished or incomplete: wait for the second slot, then one failure email. Missed day: next run uses that
evening's setups only (yesterday's are stale).

## Owner's decisions (2026-11-25)
Within **3%** of the pivot. No cancel emails: a dashboard tab (`/minervini`) shows each setup's state for one week (5 sessions), then
drops it. The order therefore stands one week, which the backtest did not test. **Test, written before its result:** the first
evening a pivot is a valid setup within 3%, an order for the next 5 sessions, filled as before (not if the open is above 1.05 x
pivot: the order ends). *keep*: stands whatever happens. *cancel*: also ends when the day's low reaches the loss point before a fill
or the trend template / eligibility fails at a close. One setup per name in its week. Exit as chosen (+20%). Used live: the one with
the better mean net per trade in A (to 2018-11-30); B and C reported. Its numbers go into the email footer.
- **Result: keep** (A: +1.31% a trade against +1.23% with cancel). One-week order, all years: 2,702 emails (0.75 a day, none on 55% of
  days), 52% bought within the week; of those 1,401: 30% win, +19.4% / -6.1%, +1.54% a trade (+0.44..+2.65; A +1.31, B +0.98, C
  +2.80, each interval includes zero), book 8.1% a year (A 7.1, B 4.8, C 11.2) against XIU price 7.8% (4.1, 8.1, 17.9). Weaker than
  the tested fresh-every-evening order (11.9%): B and C trail XIU. States on the tab: waiting, bought, stopped, target, expired, ran.
- **Built 2026-11-25.** The live scan, run evening by evening on 3 years of bars, gives exactly the backtest's candidates
  and states (93 of 93 over two 40-session stretches). 45 + 3 tests; 23 injected bugs, caught but three duplicated safety checks.
- **Per-ticker record (2026-12-06, owner's request: `record.py`).** Every candidate is stored with its snapshot at the signal,
  the emailed order's lifecycle, the +20% exit, outcomes at 5/10/20/60 sessions after the fill, its 10 matched same-day
  template peers (nearest 20-day ATR%, entered at the next open) and 60/65 sessions of bars around the signal for it and
  its peers. Refreshed by each evening scan until complete. Backfilled for every setup the live rule would have emailed
  since 2011 (EODHD, all names): 4,126 setups on 542 names, `data/minervini_history.db` (local). First look: after 20
  sessions the bought setups beat their peers by +0.04% on average (20,198 pairs).
- **Sector added (2026-12-06).** `sector`/`sector_source` on setups and peers: GICS from BlackRock's dated XIC holdings
  (point in time while a member: 'xic'; the name's XIC sector from another month: 'xic_other'), else Yahoo's today
  ('yahoo', mapped to GICS names, paced). History: XIC alone covers 3,633 of 4,126 setups.
- **Odds per setup (2026-12-06, owner's request: evidence with a probability, not BUY/SELL; `odds.py`).** Outcomes the
  owner chose: +2/+3/+5/+10% (+3% "watch closely", +5% "solid") touched before the loss point within 5 and 10 sessions
  of the fill. Rules fixed before results (docstring). History, 2,050 filled setups: within 5 sessions +2% 59%, +3% 43%,
  +5% 25%, +10% 7% (peers 54/39/19/5%); within 10: 68/55/37/13% (peers 63/51/31/10%). Volatility is the one feature
  that passed (e.g. +5%/5 sessions: high third 42%, low third 11%); market trend failed. Out-of-sample calibration
  within a few points. Caveat: setups are entered on a buy-stop through the pivot, peers at the next open, so part of
  the gap to peers is the entry mechanic; a touch is not a sale after costs. Live odds are issued once per setup and
  scored as the forward record.
- **Hourly watch (2026-12-06, owner's request: `watch.py`).** Weekdays 10:00-15:00 hourly, one batched intraday
  snapshot of the setups in play; one email per new event (near = within 1% of the entry, entry hit, +3%, +5%, loss
  point), ticker in the subject, odds in the body. 0.5% was considered: a median setup moves ~0.9% an hour (20-day
  ATR ~2.3% a day), so a 0.5% band would often be jumped over between checks. Alerts only; the evening scan stays the record.
- **Odds model corrected (2026-12-23; planned and reviewed with Codex, approved by the owner).** Rules fixed before the new odds were seen:
  sessions are the `market` table's and nothing is read past one the name lacks; a test year trains only on setups whose window (fill + 10) was over
  before it (93 had trained their own test year); sectors only from an XIC file of the two months before; unknown values tested as deployed; the fill
  session is no longer a feature (unknown when the odds are given). 2,055 filled setups, 2,041 used (9 lack a session before the fill, 5 windows are cut).
  Setups' odds before -> after, 5 sessions: 58.8 -> 58.9, 43.1 -> 43.2, 25.3 -> 25.3, 7.2 -> 7.3%; 10: 67.6 -> 67.8, 54.8 -> 54.9, 36.6 -> 36.6, 13.1 -> 13.3%.
  Volatility again chosen on all eight; sector passes four, with smaller gains; market trend none. Brier +5%/5: 0.1770 against 0.1936 plain (was 0.1764 against 0.1933); calibration alike.
- **The similar-stocks comparison was unfair and is replaced (2026-12-23).** The peer rates above (54/39/19/5%, 63/51/31/10%) are of the peers of ALL
  setups, against filled setups only; peers of filled setups had 59.5% for +2%/5, of unfilled ones 48.1% (an association with later fills; it does not
  measure the bias). Peers of filled setups alone would be unfair the other way: they are bought before the rise that fills the setup. Now, chosen after
  seeing this: all bought at the open after the fill session, same loss distance, same setups in both averages, peers averaged per setup, 90% range from
  signal months resampled (2,000, seed 1). Lead in points, 5 sessions: +1.1 (-0.5..+2.8), +0.7 (-1.0..+2.5), +1.1 (-0.3..+2.5), +0.7 (-0.0..+1.5);
  10: +0.6 (-1.0..+2.4), +0.5 (-1.4..+2.5), +1.3 (-0.4..+3.0), +0.5 (-0.5..+1.5), 1,996-2,011 setups: every range includes zero. It leaves the fill
  session out, so it says nothing on buying at the pivot itself. The bracketed peer rate is gone from the emails and tooltips (stored rows keep it).
- **Live scoring waits (2026-12-23).** `score_live()` stops at a session the name lacks, and scores nothing while one before the fill, or before the
  order's end, is missing: a result is never changed. Replayed on a copy of the live database: all 192 rows the same.
