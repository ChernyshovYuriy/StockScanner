"""
Calendar attributes of TSX sessions. Information timing: all of them are known before the
session starts (the exchange calendar is published in advance), so a position bought at the
close of D-1 can target day D.
"""
from __future__ import annotations

import pandas as pd


def session_attributes(sessions: pd.DatetimeIndex) -> pd.DataFrame:
    """One row per session: dow (0=Mon), month, tom (last session of a month or first 3 of the
    next), pre_holiday (the next weekday is a non-session), post_holiday (the previous weekday
    was a non-session)."""
    s = pd.DatetimeIndex(sorted(sessions))
    sset = set(s)
    df = pd.DataFrame(index=s)
    df["dow"] = s.dayofweek
    df["month"] = s.month
    per = s.to_period("M")
    first = pd.Series(per, index=s).ne(pd.Series(per, index=s).shift())   # first session of a month
    k = first.astype(int).groupby(per).cumsum()                            # always 1 within a month
    pos = pd.Series(1, index=s).groupby(per).cumsum()                      # 1 = first session
    last = pd.Series(per, index=s).ne(pd.Series(per, index=s).shift(-1))  # last session of a month
    df["tom"] = (pos <= 3) | last
    bday = pd.offsets.BDay()
    df["pre_holiday"] = [(d + bday) not in sset for d in s]
    df["post_holiday"] = [(d - bday) not in sset for d in s]
    # the sample's first/last session would look like a holiday neighbour: not a real one
    df.iloc[-1, df.columns.get_loc("pre_holiday")] = False
    df.iloc[0, df.columns.get_loc("post_holiday")] = False
    return df
