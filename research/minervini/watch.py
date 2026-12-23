"""
Hourly intraday watch of this week's Minervini setups (owner's request, 2026-12-06): an email the moment one of them
crosses a line it had not crossed before, so it can be looked at while the market is open. It finds no new setups
(the evening scan does that, on finished daily bars) and changes no stored status (tonight's scan confirms or
corrects); it only alerts, each event once per setup, quiet hours send nothing.

Events, from one batched 5-minute Yahoo snapshot of today's session (low, last, high) for every setup still in play:
- near:   a waiting setup's last price is within NEAR_PCT below its entry (the median setup moves ~0.9% an hour,
          ~2.3% a day, so 1% is about an hour's warning; a narrower band is often jumped over between checks)
- entry:  a waiting setup traded through its entry today (if the whole session stayed above the "not above" limit,
          the email says the rule would not buy)
- g3, g5: a bought setup touched +3% ("watch closely") / +5% ("a solid gain") above its entry (today's fills: the
          entry price; the evening scan's fills: their recorded fill)
- loss:   a bought setup touched its loss point (today's fills: only once the last price is at or under it, since
          today's low may have come before the fill)
Each email carries the setup's odds (odds.py) when it has them.

    python -m research.minervini.watch            # timer: weekdays hourly 10:00-15:00 ET, does nothing when the TSX is closed
    python -m research.minervini.watch --dry-run  # print what would be emailed, write/send nothing
"""
from __future__ import annotations

import argparse
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from research.minervini import odds, scan
from time_utils import is_market_open, market_today

NEAR_PCT = 1.0
GAINS = {"g3": 0.03, "g5": 0.05}
SUBJECT = "Minervini watch"

SCHEMA = """CREATE TABLE IF NOT EXISTS watch_alerts (ticker TEXT NOT NULL, signal TEXT NOT NULL, event TEXT NOT NULL,
    session TEXT NOT NULL, at TEXT NOT NULL, price REAL, PRIMARY KEY (ticker, signal, event));"""


def in_play(conn: sqlite3.Connection, today: str) -> List[Dict]:
    """Waiting setups whose order still stands today, and bought ones not yet exited."""
    conn.row_factory = sqlite3.Row
    rows = conn.execute("SELECT * FROM candidates WHERE (state = 'waiting' AND signal < ? AND expires >= ?) OR state = 'bought'",
                        (today, today)).fetchall()
    conn.row_factory = None
    return [dict(r) for r in rows]


def events(r: Dict, bar, fired: Dict[str, str], today: str) -> List[Tuple[str, float, str]]:
    """New (event, price, words) for one setup given today's bar; `fired` maps events already sent to their session."""
    out = []
    pivot, stop, limit = r["pivot"], r["stop"], r["pivot"] * 1.05
    if r["state"] == "waiting":
        filled_today = bar.high >= pivot
        if not filled_today and "near" not in fired and bar.close >= pivot * (1 - NEAR_PCT / 100):
            out.append(("near", bar.close, f"{pivot / bar.close - 1:.1%} below its entry"))
        if filled_today and "entry" not in fired:
            words = "traded through its entry" if bar.low <= limit else \
                f"traded only above {limit:,.2f} today (5% over the entry): the rule would not buy"
            out.append(("entry", pivot, words))
        if not filled_today or bar.low > limit:
            return out
        entry, low_counts = pivot, False                 # a fill today: today's low may have come before it
    elif r["state"] == "bought":
        entry, low_counts = r["entry"], True
    else:
        return out
    for ev, g in GAINS.items():
        if ev not in fired and bar.high >= entry * (1 + g):
            out.append((ev, entry * (1 + g), f"touched +{g:.0%} above its entry"))
    if "loss" not in fired and ((bar.low <= stop) if low_counts else (bar.close <= stop)):
        out.append(("loss", stop, "touched its loss point"))
    return out


WORDS = {"near": "near entry", "entry": "entry hit", "g3": "+3%", "g5": "+5%", "loss": "loss point"}


def block(r: Dict, bar, evs: List[Tuple[str, float, str]], issued: Optional[Dict]) -> str:
    entry = r["entry"] if r["state"] == "bought" and r["entry"] else r["pivot"]
    lines = [f"{r['ticker']}   " + "; ".join(w for _, _, w in evs),
             f"  NOW          {bar.close:,.2f}   (today {bar.low:,.2f} - {bar.high:,.2f})",
             f"  ENTRY        {entry:,.2f}" + ("   (bought)" if r["state"] == "bought" else f"   (not above {r['pivot'] * 1.05:,.2f}; good until {r['expires']})"),
             f"  LOSS POINT   {r['stop']:,.2f}   ({r['stop'] / entry - 1:+.1%})",
             f"  +3% / +5%    {entry * 1.03:,.2f} / {entry * 1.05:,.2f}   (take profit of the method: {r['target']:,.2f}, +20%)",
             f"  FOUND        {r['signal']}"]
    if issued:
        lines += odds.email_lines(issued, similar=False)
    return "\n".join(lines)


def run(path: Path = scan.DB, dry_run: bool = False, send: Optional[Callable[[str, str], bool]] = None,
        snapshots: Optional[Callable[[List[str]], Dict]] = None, force: bool = False) -> int:
    if not force and not is_market_open():
        print("TSX closed: nothing to watch")
        return 0
    if not Path(path).exists():
        print("no Minervini database yet")
        return 0
    today = market_today().date().isoformat()
    conn = scan.memory_copy(path) if dry_run else scan.connect(path)
    try:
        conn.executescript(SCHEMA)
        rows = in_play(conn, today)
        if not rows:
            print("no setups in play")
            return 0
        if snapshots is None:
            from market_data import DEFAULT_PROVIDER
            snapshots = DEFAULT_PROVIDER.get_intraday_snapshots
        bars = snapshots([r["ticker"] for r in rows])
        fired: Dict[Tuple[str, str], Dict[str, str]] = {}
        for t, s, ev, session in conn.execute("SELECT ticker, signal, event, session FROM watch_alerts"):
            fired.setdefault((t, s), {})[ev] = session
        issued = odds.read(conn)
        found = []
        for r in rows:
            bar = bars.get(r["ticker"])
            if bar is None:
                continue
            evs = events(r, bar, fired.get((r["ticker"], r["signal"]), {}), today)
            if evs:
                found.append((r, bar, evs))
        print(f"{len(rows)} setups in play, {len(bars)} priced, {len(found)} with news")
        if not found:
            return 0
        order = {"entry": 0, "loss": 1, "g5": 2, "g3": 3, "near": 4}
        found.sort(key=lambda x: min(order[e] for e, _, _ in x[2]))
        subject = f"{SUBJECT}: " + ", ".join(f"{r['ticker']} {' + '.join(WORDS[e] for e, _, _ in evs)}" for r, _, evs in found)
        body = "\n\n".join(block(r, bar, evs, issued.get((r["ticker"], r["signal"]))) for r, bar, evs in found)
        body += ("\n\nFrom today's intraday prices (Yahoo, 5-minute bars); tonight's scan confirms the statuses. "
                 "Odds are what past setups like it did, not advice. Nothing here places an order.\n")
        print(subject, body, sep="\n")
        if dry_run:
            return 0
        if send is None:
            from send_report import send_text_email as send
        if not send(subject, body):
            print("email not sent; tried again next hour")
            return 2
        now = datetime.now().isoformat(timespec="seconds")
        with conn:
            conn.executemany("INSERT OR IGNORE INTO watch_alerts VALUES (?, ?, ?, ?, ?, ?)",
                             [(r["ticker"], r["signal"], e, today, now, p) for r, _, evs in found for e, p, _ in evs])
        return 0
    finally:
        conn.close()


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(description="Hourly intraday watch of this week's Minervini setups")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--force", action="store_true", help="run even when the TSX is closed (testing)")
    a = p.parse_args(argv)
    return run(dry_run=a.dry_run, force=a.force)


if __name__ == "__main__":
    raise SystemExit(main())
