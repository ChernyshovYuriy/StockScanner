"""Exchange session calendars (rule-based), selected by the active market's settings."""
from __future__ import annotations

import datetime as dt

import pandas as pd

from research.quant.src import config
from research.quant.src.data.audit_raw import _easter, _nth_monday, tsx_sessions

# NYSE full-day closures that no rule produces
NYSE_SPECIAL = {dt.date(2007, 1, 2),                      # President Ford's funeral
                dt.date(2012, 10, 29), dt.date(2012, 10, 30),   # Hurricane Sandy
                dt.date(2018, 12, 5),                     # President G.H.W. Bush's funeral
                dt.date(2025, 1, 9)}                      # President Carter's funeral


def _last_monday(y: int, m: int) -> dt.date:
    d = dt.date(y, m + 1, 1) - dt.timedelta(days=1) if m < 12 else dt.date(y, 12, 31)
    while d.weekday() != 0:
        d -= dt.timedelta(days=1)
    return d


def _observed(d: dt.date, saturday_to_friday: bool = True) -> dt.date | None:
    if d.weekday() == 5:
        return d - dt.timedelta(days=1) if saturday_to_friday else None
    if d.weekday() == 6:
        return d + dt.timedelta(days=1)
    return d


def nyse_holidays(y: int) -> set:
    h = set()
    ny = _observed(dt.date(y, 1, 1), saturday_to_friday=False)   # NYSE does not close the Friday before
    if ny:
        h.add(ny)
    h.add(_nth_monday(y, 1, 3))                    # Martin Luther King Jr. Day
    h.add(_nth_monday(y, 2, 3))                    # Washington's Birthday
    h.add(_easter(y) - dt.timedelta(days=2))       # Good Friday
    h.add(_last_monday(y, 5))                      # Memorial Day
    if y >= 2022:
        h.add(_observed(dt.date(y, 6, 19)))        # Juneteenth
    h.add(_observed(dt.date(y, 7, 4)))             # Independence Day
    h.add(_nth_monday(y, 9, 1))                    # Labor Day
    tg = dt.date(y, 11, 1)
    while tg.weekday() != 3:
        tg += dt.timedelta(days=1)
    h.add(tg + dt.timedelta(weeks=3))              # Thanksgiving (4th Thursday)
    h.add(_observed(dt.date(y, 12, 25)))           # Christmas
    return h | {d for d in NYSE_SPECIAL if d.year == y}


def nyse_sessions(start, end) -> pd.DatetimeIndex:
    hol = set().union(*(nyse_holidays(y) for y in range(pd.Timestamp(start).year, pd.Timestamp(end).year + 1)))
    return pd.DatetimeIndex([d for d in pd.bdate_range(start, end) if d.date() not in hol])


def sessions(start, end) -> pd.DatetimeIndex:
    """Sessions of the active market (config.mkt()['calendar'])."""
    return {"tsx": tsx_sessions, "nyse": nyse_sessions}[config.mkt()["calendar"]](start, end)
