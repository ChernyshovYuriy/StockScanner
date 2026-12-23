"""
core_stop_record.py

Side-by-side record for the core sleeve (owner's request, 2026-12-16): what would have happened if a position were
sold back at its buy price after having been up 2%, checked every 15 minutes while the TSX is open? It SELLS NOTHING:
data/trading.db is only ever read, and position_monitor.py keeps making every real sell at 15:50.

The rule (fixed before any result; one rule, two checking speeds):
- armed once the position has been up ARM_PCT: by the last price at a scan, or by the session's high on any day after
  the entry day (the entry day's high may have come before the 09:45 buy);
- once armed, sold at the first scan whose last price is at or under the buy price, AT THAT LAST PRICE (a scan cannot
  fill at a level the price has already left);
- otherwise the position ends exactly as the live rules end it. The money a sale frees goes into XIU until the live
  exit, as the sleeve parks its idle cash.
"hourly" is the same rule seeing only the first scan of each clock hour, so both speeds come from the same prices.

Only positions first scanned on their entry day count; the ones already open when the record began are listed apart,
because their earlier highs were not recorded. Judge the 15-minute row after JUDGE_AFTER closed trades, not before.
No trading costs, like the live paper book. Backtest 2012-2026 of a similar rule: no measurable change per year.

    python core_stop_record.py             # timer: weekdays every 15 minutes 10:00-15:45 ET, does nothing when the TSX is closed
    python core_stop_record.py --dry-run   # print the scan, write nothing
    python core_stop_record.py --report    # live exits vs the rule, so far
"""
from __future__ import annotations

import argparse
import sqlite3
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

import duckdb

from config import DATA_PATH
from time_utils import is_market_open, market_now

CORE_DB = DATA_PATH / "trading.db"
DB = DATA_PATH / "core_stop_record.db"
BENCHMARK = "XIU.TO"
ARM_PCT = 2.0
JUDGE_AFTER = 40
MAX_QUOTE_AGE = timedelta(minutes=20)

SCHEMA = """
CREATE TABLE IF NOT EXISTS positions (ticker TEXT NOT NULL, entry_date TEXT NOT NULL, entry_price REAL NOT NULL,
    shares REAL NOT NULL, first_scan TEXT NOT NULL, PRIMARY KEY (ticker, entry_date));
CREATE TABLE IF NOT EXISTS scans (ticker TEXT NOT NULL, entry_date TEXT NOT NULL, at TEXT NOT NULL, price REAL NOT NULL,
    low REAL NOT NULL, high REAL NOT NULL, PRIMARY KEY (ticker, entry_date, at));
"""  # the benchmark's scans carry entry_date ''

Scan = Tuple[datetime, float, float]  # at, last price, session high so far


def read_core(sql: str, path: Path, tries: int = 3, wait: float = 2.0) -> List[tuple]:
    """One short read-only query: the connection is closed before any network call, so a live service never waits on it."""
    for i in range(tries):
        try:
            conn = duckdb.connect(str(path), read_only=True)
            break
        except duckdb.IOException:  # a live service is writing
            if i == tries - 1:
                raise
            time.sleep(wait)
    try:
        return conn.execute(sql).fetchall()
    finally:
        conn.close()


def scan(path: Path = DB, core: Path = CORE_DB, dry_run: bool = False, snapshots: Optional[Callable[[List[str]], Dict]] = None) -> int:
    if not is_market_open():
        print("TSX closed: nothing to record")
        return 0
    held = read_core("SELECT ticker, entry_date, entry_price, shares FROM positions ORDER BY ticker", core)
    if not held:
        print("no open positions")
        return 0
    if snapshots is None:
        from market_data import DEFAULT_PROVIDER
        snapshots = DEFAULT_PROVIDER.get_intraday_snapshots
    bars = snapshots(sorted({t for t, *_ in held} | {BENCHMARK}))
    now = market_now()
    # a name that has not traded lately has no price to sell at
    bars = {t: b for t, b in bars.items() if b.completed_at is not None and now - b.completed_at <= MAX_QUOTE_AGE}
    at = now.isoformat(timespec="seconds")
    rows = [(t, str(d)[:10], at, bars[t].close, bars[t].low, bars[t].high) for t, d, _, _ in held if t in bars]
    for t, d, e, _ in held:
        print(f"{t:10s} entry {d} {e:9.2f}  " + (f"now {bars[t].close:9.2f} {bars[t].close / e - 1:+.1%}" if t in bars else "no recent price"))
    if not rows:
        print("no prices: nothing recorded")
        return 2
    if BENCHMARK in bars:
        b = bars[BENCHMARK]
        rows.append((BENCHMARK, "", at, b.close, b.low, b.high))
    if dry_run:
        return 0
    conn = sqlite3.connect(path)
    try:
        conn.executescript(SCHEMA)
        with conn:
            conn.executemany("INSERT OR IGNORE INTO positions VALUES (?, ?, ?, ?, ?)",
                             [(t, str(d)[:10], e, s, at) for t, d, e, s in held if t in bars])
            conn.executemany("INSERT INTO scans VALUES (?, ?, ?, ?, ?, ?)", rows)
    finally:
        conn.close()
    return 0


def hourly(scans: List[Scan]) -> List[Scan]:
    """The first scan of each clock hour."""
    out: List[Scan] = []
    for s in scans:
        if not out or (s[0].date(), s[0].hour) != (out[-1][0].date(), out[-1][0].hour):
            out.append(s)
    return out


def rule_exit(entry_date: str, entry: float, scans: List[Scan]) -> Optional[Tuple[datetime, float]]:
    """When and at what price the rule would have sold, or None."""
    armed, level = False, entry * (1 + ARM_PCT / 100)
    for at, price, high in scans:
        armed = armed or price >= level or (at.date().isoformat() > entry_date and high >= level)
        if armed and price <= entry:
            return at, price
    return None


def compare(path: Path = DB, core: Path = CORE_DB) -> List[Dict]:
    """One row per recorded position: the live result and the rule's at both speeds, in dollars."""
    closed = {(t, str(d)[:10]): (p, datetime.fromisoformat(c), r)
              for t, d, p, c, r in read_core("SELECT ticker, entry_date, sell_price, closed_at, reason FROM trades", core)}
    held = {(t, str(d)[:10]) for t, d in read_core("SELECT ticker, entry_date FROM positions", core)}
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        seen = conn.execute("SELECT ticker, entry_date, entry_price, shares, first_scan FROM positions ORDER BY entry_date, ticker").fetchall()
        paths: Dict[Tuple[str, str], List[Scan]] = {}
        for t, d, at, price, high in conn.execute("SELECT ticker, entry_date, at, price, high FROM scans ORDER BY at"):
            paths.setdefault((t, d), []).append((datetime.fromisoformat(at), price, high))
    finally:
        conn.close()
    bench = paths.get((BENCHMARK, ""), [])

    def bench_at(when: datetime) -> Optional[float]:
        return next((p for at, p, _ in reversed(bench) if at <= when), None)

    out = []
    for t, d, entry, shares, first in seen:
        key, scans = (t, d), paths[(t, d)]
        if key in closed:
            end_price, end, reason = closed[key]
        elif key in held:
            end_price, end, reason = scans[-1][1], scans[-1][0], "open"
        else:
            continue  # neither open nor in the trade log: nothing to compare with
        row = dict(ticker=t, entry_date=d, entry=entry, shares=shares, counts=first[:10] == d, closed=key in closed,
                   reason=reason, live=(end_price - entry) * shares)
        for name, path_seen in (("rule", scans), ("rule_hourly", hourly(scans))):
            x = rule_exit(d, entry, [s for s in path_seen if s[0] <= end])
            row[name + "_exit"] = x
            row[name] = row["live"]
            if x:
                b0, b1 = bench_at(x[0]), bench_at(end)
                parked = x[1] * shares * (b1 / b0 - 1) if b0 and b1 else 0.0
                row[name] = (x[1] - entry) * shares + parked
        out.append(row)
    return out


def _robustness(diff: List[float], freed: float) -> List[str]:
    """The rule's total difference after two more XIU sides on the freed cash (conservative: both paths sell the stock
    once and end in XIU), and without the trade that moves it furthest its own way."""
    if not diff:
        return ["no early exits: no cost figures yet", "no early exits: no largest-trade figure yet"]
    total = sum(diff)
    largest = max(diff, key=lambda d: d if total > 0 else -d if total < 0 else abs(d))
    return [f"difference {total:+.2f}; after XIU costs of 2 bps a side {total - freed * 4 / 1e4:+.2f}, "
            f"of 4 bps {total - freed * 8 / 1e4:+.2f}",
            f"without its largest trade {total - largest:+.2f}"]


def report(path: Path = DB, core: Path = CORE_DB) -> int:
    if not Path(path).exists():
        print("nothing recorded yet")
        return 0
    rows = compare(path, core)
    for title, group in (("CLOSED, counted", [r for r in rows if r["counts"] and r["closed"]]),
                         ("STILL OPEN, at the last scan", [r for r in rows if r["counts"] and not r["closed"]]),
                         ("Already open when the record began, not counted", [r for r in rows if not r["counts"]])):
        print(f"\n{title}: {len(group)}")
        if not group:
            continue
        print(f"{'ticker':10s} {'entry':10s} {'live $':>9s} {'15-min $':>9s} {'hourly $':>9s}  rule sold (15-min)      live exit")
        for r in group:
            x = r["rule_exit"]
            sold = f"{x[0]:%m-%d %H:%M} {x[1] / r['entry'] - 1:+.1%}" if x else "-"
            print(f"{r['ticker']:10s} {r['entry_date']:10s} {r['live']:9.2f} {r['rule']:9.2f} {r['rule_hourly']:9.2f}  {sold:23s} {r['reason'][:45]}")
        print(f"{'TOTAL':21s} " + " ".join(f"{sum(r[k] for r in group):9.2f}" for k in ("live", "rule", "rule_hourly")))
        for k, name in (("rule", "15-min"), ("rule_hourly", "hourly")):
            diff = [r[k] - r["live"] for r in group if r[k + "_exit"]]
            print(f"  {name}: sold {len(diff)} early, {sum(x > 0 for x in diff)} better and {sum(x < 0 for x in diff)} worse than the live exit")
            if title.startswith("CLOSED"):
                for line in _robustness(diff, sum(r[k + "_exit"][1] * r["shares"] for r in group if r[k + "_exit"])):
                    print(f"    {line}")
    n = sum(r["counts"] and r["closed"] for r in rows)
    print(f"\n{n} of {JUDGE_AFTER} closed trades needed before judging the rule." if n < JUDGE_AFTER else f"\n{n} closed trades: enough to judge the 15-minute row.")
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(description="Core sleeve: live exits beside a sell-at-buy-price-after-+2%% rule (sells nothing)")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--report", action="store_true")
    a = p.parse_args(argv)
    return report() if a.report else scan(dry_run=a.dry_run)


if __name__ == "__main__":
    raise SystemExit(main())
