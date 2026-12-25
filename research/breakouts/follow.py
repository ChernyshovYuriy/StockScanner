"""
What each recent breakout did after it was emailed, for the dashboard's /breakouts tab (owner's request, 2026-12-06):
the published trade (odds.py) entered at the next open, the Last Full Day low as the loss point, followed for
WINDOW sessions -- the odds' own horizon. Written by the evening scan (live.py) from the bars it already reads, so
the dashboard reads one small table and never the scan's bars. Facts after the email, not advice.

Statuses: waiting (the next open has not happened), open, stopped (the loss point was touched; the exit is the
loss point, or the open when it gapped under it), no_trade (it opened at or under the loss point), done (WINDOW
sessions after the entry without touching the loss point; the result is that session's close). A bar touching
both a gain and the loss point counts as the loss point, as in the odds. Two more are not final either: gap (a session's
price is missing, the breakout day's own included: nothing after it is used until it is there, and what was confirmed
before stays) and restated (the stored prices no longer match the downloaded ones, and no split explains it).
"""
from __future__ import annotations

import sqlite3
from datetime import datetime
from typing import Dict, Optional, Tuple

import numpy as np
import pandas as pd

WINDOW = 10                      # sessions after the entry session, as the odds' longer window
SHOW = WINDOW + 2                # breakouts of this many most recent sessions are followed (and shown): the breakout day, the entry, WINDOW more
GAINS = (3, 5, 10)
UNFINISHED = ("waiting", "open", "gap", "restated")
SAME_CLOSE = 0.005               # a breakout day's close within this of the stored one has not been restated
SAME_LOW = 0.002                 # how exactly the loss point must have moved with the close after a split

SCHEMA = """CREATE TABLE IF NOT EXISTS follow (ticker TEXT NOT NULL, date TEXT NOT NULL, status TEXT NOT NULL,
    entry_date TEXT, entry REAL, stop REAL, exit_date TEXT, exit REAL, last REAL, last_date TEXT, best REAL,
    g3_date TEXT, g5_date TEXT, g10_date TEXT, sessions INTEGER, updated_at TEXT, PRIMARY KEY (ticker, date));"""


def known_path(d: pd.DataFrame, day: str, known: pd.DatetimeIndex) -> Tuple[pd.DataFrame, bool]:
    """d's bars on the sessions of `known` after `day`, up to the first session d lacks; and whether it stopped there."""
    after = known[known > pd.Timestamp(day)]
    have = after.isin(d.index)
    n = len(after) if have.all() else int(np.argmin(have))
    return d.loc[after[:n]], n < len(after)


def basis(d: pd.DataFrame, day: str, close: float, low: float, bars: int) -> Optional[float]:
    """What the prices stored on `day` are multiplied by to match d, whose past a split has restated: 1 without one, None
    if the change of the day's close is not confirmed by the stored low (the pattern's bars must have a low that moved by
    the same ratio; a coincidence is possible)."""
    k = d.index.get_loc(pd.Timestamp(day))
    ratio = float(d["Close"].iloc[k]) / close
    if abs(ratio - 1) <= SAME_CLOSE:
        return 1.0
    lows = d["Low"].iloc[max(0, k - int(bars)):k]
    return ratio if ((lows / (low * ratio) - 1).abs() <= SAME_LOW).any() else None


def track(d: pd.DataFrame, day: str, stop: float, known: Optional[pd.DatetimeIndex] = None) -> Optional[Dict]:
    """The breakout of `day` followed through d's bars on the `known` sessions (d's own without them), never past a session
    d lacks; None when d has no bar for that day."""
    ts = pd.Timestamp(day)
    if ts not in d.index:
        return None
    path, hole = known_path(d, day, d.index if known is None else known)
    seen = d.loc[:path.index[-1] if len(path) else ts] if hole else d
    path = path.iloc[:WINDOW + 1]
    o, h, l, c = (path[x].to_numpy(float) for x in ("Open", "High", "Low", "Close"))
    out = {"status": "waiting", "entry_date": None, "entry": None, "stop": float(stop), "exit_date": None, "exit": None,
           "last": float(seen["Close"].iloc[-1]), "last_date": seen.index[-1].date().isoformat(), "best": None, "sessions": 0,
           **{f"g{g}_date": None for g in GAINS}}
    if len(path) == 0:
        out["status"] = "gap" if hole else "waiting"
        return out
    entry = o[0]
    out.update(entry_date=path.index[0].date().isoformat(), entry=float(entry))
    if not stop < entry:
        out["status"] = "no_trade"
        return out
    best, status = -np.inf, "open"
    for j in range(len(path)):
        if l[j] <= stop:
            status = "stopped"
            out.update(exit_date=path.index[j].date().isoformat(), exit=float(min(o[j], stop)))
            break
        best = max(best, h[j] / entry - 1)
        for g in GAINS:
            if out[f"g{g}_date"] is None and h[j] >= entry * (1 + g / 100):
                out[f"g{g}_date"] = path.index[j].date().isoformat()
    out["sessions"] = len(path)
    if status == "open" and len(path) == WINDOW + 1:
        status = "done"
        out.update(exit_date=path.index[-1].date().isoformat(), exit=float(c[-1]))
    elif status == "open" and hole:
        status = "gap"
    out["status"], out["best"] = status, (None if best == -np.inf else float(best))
    return out


def update(conn: sqlite3.Connection, bars: Dict[str, pd.DataFrame], session: str, known: Optional[pd.DatetimeIndex] = None) -> int:
    """Follow every breakout of the last SHOW sessions (by the `known` sessions, XIU's in `bars` without them), and any older
    one still without its final status (an evening was missed). One whose prices are missing or not comparable is marked so
    (a final status stays) and keeps what was stored. Returns how many were updated."""
    conn.executescript(SCHEMA)
    cal = bars["XIU.TO"].index if known is None else known
    cal = cal[cal <= pd.Timestamp(session)]
    first = cal[-SHOW].date().isoformat() if len(cal) >= SHOW else "0000"
    now = datetime.now().isoformat(timespec="seconds")
    n = 0
    marks = ", ".join("?" * len(UNFINISHED))
    for t, day, stop, close, length, before, at, to in conn.execute(
            "SELECT b.ticker, b.date, b.lfd_low, b.close, b.bars, f.status, f.stop, f.last_date FROM breakouts b LEFT JOIN follow f ON f.ticker = b.ticker "
            f"AND f.date = b.date WHERE b.date >= ? OR f.status IS NULL OR f.status IN ({marks})", (first, *UNFINISHED)).fetchall():
        d = bars.get(t)
        r = None
        if d is None or d.empty or pd.Timestamp(day) not in d.index:
            problem = "gap"
        else:
            x = basis(d, day, close, stop, length)
            problem = "restated" if x is None else None
            if x is not None:
                r = track(d, day, stop * x, cal)
                problem = "gap" if r["status"] == "gap" else None
                if problem and to and to > r["last_date"] and at and abs(r["stop"] / at - 1) <= 1e-9:
                    r = None                               # confirmed further on before, at the same prices: that stays
        if problem and before not in (None, *UNFINISHED):
            continue                                       # a final status is not undone by missing prices
        if r is None:
            r = {"status": problem}
        r = {"ticker": t, "date": day, **r, "updated_at": now}
        conn.execute(f"INSERT INTO follow ({', '.join(r)}) VALUES ({', '.join('?' * len(r))}) ON CONFLICT (ticker, date) DO UPDATE SET "
                     + ", ".join(f"{c} = excluded.{c}" for c in r if c not in ("ticker", "date")), list(r.values()))
        n += 1
    return n
