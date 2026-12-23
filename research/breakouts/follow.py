"""
What each recent breakout did after it was emailed, for the dashboard's /breakouts tab (owner's request, 2026-12-06):
the published trade (odds.py) entered at the next open, the Last Full Day low as the loss point, followed for
WINDOW sessions -- the odds' own horizon. Written by the evening scan (live.py) from the bars it already reads, so
the dashboard reads one small table and never the scan's bars. Facts after the email, not advice.

Statuses: waiting (the next open has not happened), open, stopped (the loss point was touched; the exit is the
loss point, or the open when it gapped under it), no_trade (it opened at or under the loss point), done (WINDOW
sessions after the entry without touching the loss point; the result is that session's close). A bar touching
both a gain and the loss point counts as the loss point, as in the odds.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime
from typing import Dict, Optional

import numpy as np
import pandas as pd

WINDOW = 10                      # sessions after the entry session, as the odds' longer window
SHOW = WINDOW + 2                # breakouts of this many most recent sessions are followed (and shown): the breakout day, the entry, WINDOW more
GAINS = (3, 5, 10)

SCHEMA = """CREATE TABLE IF NOT EXISTS follow (ticker TEXT NOT NULL, date TEXT NOT NULL, status TEXT NOT NULL,
    entry_date TEXT, entry REAL, stop REAL, exit_date TEXT, exit REAL, last REAL, last_date TEXT, best REAL,
    g3_date TEXT, g5_date TEXT, g10_date TEXT, sessions INTEGER, updated_at TEXT, PRIMARY KEY (ticker, date));"""


def track(d: pd.DataFrame, day: str, stop: float) -> Optional[Dict]:
    """The breakout of `day` followed through d's bars; None when d has no bar for that day."""
    ts = pd.Timestamp(day)
    if ts not in d.index:
        return None
    k = d.index.get_loc(ts) + 1
    o, h, l, c = (d[x].to_numpy(float) for x in ("Open", "High", "Low", "Close"))
    out = {"status": "waiting", "entry_date": None, "entry": None, "stop": float(stop), "exit_date": None, "exit": None,
           "last": float(c[-1]), "last_date": d.index[-1].date().isoformat(), "best": None, "sessions": 0,
           **{f"g{g}_date": None for g in GAINS}}
    if k >= len(o):
        return out
    entry = o[k]
    out.update(entry_date=d.index[k].date().isoformat(), entry=float(entry))
    if not stop < entry:
        out["status"] = "no_trade"
        return out
    end = min(len(o), k + WINDOW + 1)
    best, status = -np.inf, "open"
    for j in range(k, end):
        if l[j] <= stop:
            status = "stopped"
            out.update(exit_date=d.index[j].date().isoformat(), exit=float(min(o[j], stop)))
            break
        best = max(best, h[j] / entry - 1)
        for g in GAINS:
            if out[f"g{g}_date"] is None and h[j] >= entry * (1 + g / 100):
                out[f"g{g}_date"] = d.index[j].date().isoformat()
    out["sessions"] = int(min(end, len(o)) - k)
    if status == "open" and end - k == WINDOW + 1:
        status = "done"
        out.update(exit_date=d.index[end - 1].date().isoformat(), exit=float(c[end - 1]))
    out["status"], out["best"] = status, (None if best == -np.inf else float(best))
    return out


def update(conn: sqlite3.Connection, bars: Dict[str, pd.DataFrame], session: str) -> int:
    """Follow every breakout of the last SHOW sessions (by XIU's calendar in `bars`), and any older one still without its
    final status (an evening was missed). Returns how many were updated."""
    conn.executescript(SCHEMA)
    cal = bars["XIU.TO"].index
    cal = cal[cal <= pd.Timestamp(session)]
    first = cal[-SHOW].date().isoformat() if len(cal) >= SHOW else "0000"
    now = datetime.now().isoformat(timespec="seconds")
    n = 0
    for t, day, stop in conn.execute(
            "SELECT b.ticker, b.date, b.lfd_low FROM breakouts b LEFT JOIN follow f ON f.ticker = b.ticker AND f.date = b.date "
            "WHERE b.date >= ? OR f.status IS NULL OR f.status IN ('waiting', 'open')", (first,)).fetchall():
        d = bars.get(t)
        r = track(d, day, stop) if d is not None else None
        if r is None:
            continue
        r = {"ticker": t, "date": day, **r, "updated_at": now}
        conn.execute(f"INSERT OR REPLACE INTO follow ({', '.join(r)}) VALUES ({', '.join('?' * len(r))})", list(r.values()))
        n += 1
    return n
