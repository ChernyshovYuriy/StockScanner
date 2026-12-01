"""
Walk-forward folds with purging and an embargo (Lopez de Prado style).

A row dated T with horizon h has a label that is only known at the close of T+1+h (labels start
at T+1, see panel.py). A training row is allowed for a test block starting at session S only if
its label is known at least `embargo` sessions before S: pos(T) + 1 + h + embargo < pos(S).
"""
from __future__ import annotations

from typing import List, Tuple

import numpy as np
import pandas as pd


def semiannual_starts(dates: pd.DatetimeIndex, first: str, last) -> List[pd.Timestamp]:
    d = pd.DatetimeIndex(sorted(set(dates)))
    starts = []
    for y in range(pd.Timestamp(first).year, pd.Timestamp(last).year + 1):
        for m in (1, 7):
            s = d[d >= pd.Timestamp(y, m, 1)]
            if len(s) and s[0] >= pd.Timestamp(first) and s[0] <= pd.Timestamp(last):
                starts.append(s[0])
    return starts


def folds(dates: pd.DatetimeIndex, h: int, first_test: str, embargo: int = 5) -> List[Tuple[np.ndarray, np.ndarray]]:
    """[(train_dates, test_dates)] over the sorted session list `dates`."""
    d = pd.DatetimeIndex(sorted(set(dates)))
    pos = pd.Series(np.arange(len(d)), index=d)
    starts = semiannual_starts(d, first_test, d[-1])
    out = []
    for i, s in enumerate(starts):
        e = starts[i + 1] if i + 1 < len(starts) else d[-1] + pd.Timedelta(days=1)
        test = d[(d >= s) & (d < e)]
        ok = pos + 1 + h + embargo < pos[s]
        out.append((d[ok.to_numpy()].to_numpy(), test.to_numpy()))
    return out


def inner_split(train_dates: np.ndarray, h: int, frac: float = 0.1, embargo: int = 5) -> Tuple[np.ndarray, np.ndarray]:
    """Last `frac` of training dates for early stopping; the fit part is purged the same way."""
    d = pd.DatetimeIndex(sorted(train_dates))
    k = max(int(len(d) * (1 - frac)), 1)
    val = d[k:]
    pos = pd.Series(np.arange(len(d)), index=d)
    fit = d[(pos + 1 + h + embargo < k).to_numpy()]
    return fit.to_numpy(), val.to_numpy()
