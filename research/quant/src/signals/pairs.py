"""
Pairs trading for Phase 4 (distance method, Gatev-Goetzmann-Rouwenhorst; optional
Engle-Granger filter).

Information timing: pairs are chosen at a month-end from the trailing formation window only.
During the next month a spread signal at the close of T opens/closes the position at the close
of T+1, so the pair earns returns from T+2 on. Positions are closed at the month's last session.
"""
from __future__ import annotations

from typing import Dict, List, Tuple

import numpy as np
import pandas as pd
from statsmodels.tsa.stattools import coint


def form_pairs(r: pd.DataFrame, eligible: pd.Series, group: pd.Series, end, window: int = 252,
               n_pairs: int = 20, min_obs: int = 245, cointegration: bool = False,
               coint_p: float = 0.05, coint_pool: int = 200):
    """Pairs at month-end `end`: ([(a, b, formation spread mean, spread std)], {name: normalized
    index at `end`}) for the n_pairs with the smallest squared distance between normalized
    total-return indices, same group only."""
    win = r.loc[:end].tail(window)
    cols = [c for c in eligible[eligible].index if c in win.columns and win[c].notna().sum() >= min_obs
            and isinstance(group.get(c), str) and group.get(c)]
    if len(cols) < 2:
        return [], {}
    px = (1 + win[cols].fillna(0)).cumprod()
    px = px / px.iloc[0]
    cand = []
    for g, members in pd.Series(cols, index=cols).groupby(group.reindex(cols)):
        m = list(members)
        P = px[m].to_numpy()
        for i in range(len(m)):
            d = ((P[:, i + 1:] - P[:, [i]]) ** 2).sum(0)
            for j, dist in enumerate(d):
                cand.append((dist, m[i], m[i + 1 + j]))
    cand.sort()
    out = []
    for dist, a, b in (cand[:coint_pool] if cointegration else cand):
        if cointegration:
            la, lb = np.log(px[a]), np.log(px[b])
            try:
                if coint(la, lb)[1] >= coint_p:
                    continue
            except Exception:
                continue
        spread = px[a] - px[b]
        sd = spread.std()
        if sd > 0:
            out.append((a, b, float(spread.mean()), float(sd)))
        if len(out) >= n_pairs:
            break
    return out, px.iloc[-1].to_dict()


def trade_month(r: pd.DataFrame, pairs, days: pd.DatetimeIndex, start_px: Dict[str, float],
                cost: pd.DataFrame, entry_z: float = 2.0) -> pd.DataFrame:
    """Daily committed-capital returns of the month's pair portfolio (each pair = 1/n of
    capital; half long the laggard, half short the leader while open), net of costs.

    start_px: normalized index of each name at the formation end (= the formation's last value),
    so the spread continues the formation normalization."""
    n = max(len(pairs), 1)
    gross = pd.Series(0.0, index=days)
    costs = pd.Series(0.0, index=days)
    opens = pd.Series(0, index=days)
    for a, b, mu, sd in pairs:
        ra, rb = r.loc[days, a].fillna(0.0).to_numpy(), r.loc[days, b].fillna(0.0).to_numpy()
        pa, pb = start_px[a] * np.cumprod(1 + ra), start_px[b] * np.cumprod(1 + rb)
        z = ((pa - pb) - mu) / sd
        pos = 0              # +1: long a / short b (spread low); -1: short a / long b
        pending = 0          # decided at the close of t, effective from t+1's close
        ca = cost.loc[days, a].ffill().bfill().fillna(75).to_numpy() / 1e4
        cb = cost.loc[days, b].ffill().bfill().fillna(75).to_numpy() / 1e4
        for t in range(len(days)):
            # returns earned on day t by the position held from the close of t-1
            if pos:
                gross.iloc[t] += pos * 0.5 * (ra[t] - rb[t]) / n
                opens.iloc[t] += 1
            # a decision taken at the close of t-1 is executed at the close of t
            if pending != pos:
                costs.iloc[t] += 0.5 * 0.5 * (ca[t] + cb[t]) / n * (abs(pending - pos))
                pos = pending
            # signal at the close of t (decides the position from the close of t+1)
            last = t == len(days) - 1
            if pos == 0 and not last:
                if z[t] <= -entry_z:
                    pending = 1
                elif z[t] >= entry_z:
                    pending = -1
            elif pos != 0 and (np.sign(z[t]) == pos or last):
                pending = 0
            if last and pos != 0:   # forced close at the month's last close
                costs.iloc[t] += 0.5 * 0.5 * (ca[t] + cb[t]) / n
                pos = pending = 0
    return pd.DataFrame({"gross": gross, "net": gross - costs, "cost": costs, "open_pairs": opens})
