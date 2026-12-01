"""
Cross-sectional evaluation: daily rank IC and decile portfolios with costs.

Input: long frame with date, ticker, signal s (known at the close of T), an outcome (starts
at T+1, see panel.py) and cost_bps (round trip, by liquidity bucket).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

MIN_NAMES = 30


def daily_ic(df: pd.DataFrame, s: str, y: str) -> pd.Series:
    """Spearman rank correlation of s and y across stocks, per date (dates with >= MIN_NAMES)."""
    d = df[["date", s, y]].dropna()
    n = d.groupby("date").size()
    d = d[d.date.isin(n[n >= MIN_NAMES].index)]
    rs = d.groupby("date")[s].rank()
    ry = d.groupby("date")[y].rank()
    d = d.assign(rs=rs, ry=ry)
    return d.groupby("date")[["rs", "ry"]].apply(lambda g: g.rs.corr(g.ry))


def _deciles(d: pd.DataFrame, s: str) -> pd.DataFrame:
    q = d.groupby("date")[s].transform(lambda x: pd.qcut(x.rank(method="first"), 10, labels=False))
    return d.assign(q=q)


def intraday_portfolio(df: pd.DataFrame, s: str, y: str = "fwd_oc_1") -> pd.DataFrame:
    """Open-to-close positions on T+1: every day a full round trip on each leg."""
    d = df[["date", "ticker", s, y, "cost_bps"]].dropna()
    n = d.groupby("date").size()
    d = _deciles(d[d.date.isin(n[n >= MIN_NAMES].index)], s)
    top, bot = d[d.q == 9].groupby("date"), d[d.q == 0].groupby("date")
    allm = d.groupby("date")[y].mean()
    gross_ls = top[y].mean() - bot[y].mean()
    cost_ls = (top.cost_bps.mean() + bot.cost_bps.mean()) / 1e4
    gross_lo = top[y].mean() - allm
    cost_lo = top.cost_bps.mean() / 1e4
    return pd.DataFrame({"gross_ls": gross_ls, "net_ls": gross_ls - cost_ls,
                         "gross_lo": gross_lo, "net_lo": gross_lo - cost_lo, "turnover_ls": 2.0})


def holding_portfolio(df: pd.DataFrame, s: str, y: str, h: int) -> pd.DataFrame:
    """Rebalanced every h sessions from close T+1 (y = fwd_cc_h), averaged over the h start
    offsets. Cost at each rebalance = sum |w_new - w_old| x one-way cost (half the round trip).
    Returns one row per rebalance per offset, with per-session returns (period / h)."""
    d = df[["date", "ticker", s, y, "cost_bps"]].dropna()
    n = d.groupby("date").size()
    d = _deciles(d[d.date.isin(n[n >= MIN_NAMES].index)], s)
    dates = np.array(sorted(d.date.unique()))
    by = dict(tuple(d.groupby("date")))
    rows = []
    for o in range(h):
        w_ls_prev, w_lo_prev = pd.Series(dtype=float), pd.Series(dtype=float)
        for t in dates[o::h]:
            g = by[t]
            top, bot = g[g.q == 9], g[g.q == 0]
            w_ls = pd.concat([pd.Series(1 / len(top), index=top.ticker), pd.Series(-1 / len(bot), index=bot.ticker)])
            w_lo = pd.Series(1 / len(top), index=top.ticker)
            one_way = g.set_index("ticker").cost_bps / 2 / 1e4
            dw = w_ls.sub(w_ls_prev, fill_value=0).abs()
            dlo = w_lo.sub(w_lo_prev, fill_value=0).abs()
            c_ls = float((dw * one_way.reindex(dw.index).fillna(one_way.mean())).sum())
            c_lo = float((dlo * one_way.reindex(dlo.index).fillna(one_way.mean())).sum())
            g_ls = top[y].mean() - bot[y].mean()
            g_lo = top[y].mean() - g[y].mean()
            rows.append((t, o, g_ls / h, (g_ls - c_ls) / h, g_lo / h, (g_lo - c_lo) / h, float(dw.sum())))
            w_ls_prev, w_lo_prev = w_ls, w_lo
    return pd.DataFrame(rows, columns=["date", "offset", "gross_ls", "net_ls", "gross_lo", "net_lo",
                                       "turnover_ls"]).set_index("date")
