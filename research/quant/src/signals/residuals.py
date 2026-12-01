"""
Residual returns for Phase 4. Inputs are wide (session x ticker) return frames.

Information timing: every factor loading used on day T is estimated from data up to T-1
(rolling estimates are shifted by one session; PCA loadings are fitted at the previous
month-end); the residual of T then uses T's own returns, so it is known at the close of T.
"""
from __future__ import annotations

from typing import Dict

import numpy as np
import pandas as pd


def _rmean(x: pd.DataFrame, w: int, mp: int) -> pd.DataFrame:
    return x.rolling(w, min_periods=mp).mean()


def market_residual(r: pd.DataFrame, m: pd.Series, window: int = 120, min_periods: int = 60) -> pd.DataFrame:
    """r - beta * m, beta from a rolling OLS on the previous `window` sessions (shifted 1)."""
    M = pd.DataFrame(np.repeat(m.to_numpy()[:, None], r.shape[1], 1), index=r.index, columns=r.columns)
    M = M.where(r.notna())
    X = r.where(M.notna())
    cov = _rmean(X * M, window, min_periods) - _rmean(X, window, min_periods) * _rmean(M, window, min_periods)
    var = _rmean(M * M, window, min_periods) - _rmean(M, window, min_periods) ** 2
    beta = (cov / var.where(var > 0)).shift(1)
    return r - beta * m.to_numpy()[:, None]


def two_factor_residual(r: pd.DataFrame, m: pd.Series, s: pd.DataFrame, window: int = 120,
                        min_periods: int = 60) -> pd.DataFrame:
    """r - b1*m - b2*s, (b1, b2) from a rolling 2-factor OLS (shifted 1). s is a per-stock
    factor (each column: that stock's sector factor series)."""
    M = pd.DataFrame(np.repeat(m.to_numpy()[:, None], r.shape[1], 1), index=r.index, columns=r.columns)
    ok = r.notna() & M.notna() & s.notna()
    X, M_, S = r.where(ok), M.where(ok), s.where(ok)
    mean = lambda a: _rmean(a, window, min_periods)
    mx, mm, ms = mean(X), mean(M_), mean(S)
    c_xm, c_xs = mean(X * M_) - mx * mm, mean(X * S) - mx * ms
    v_m, v_s, c_ms = mean(M_ * M_) - mm ** 2, mean(S * S) - ms ** 2, mean(M_ * S) - mm * ms
    det = v_m * v_s - c_ms ** 2
    det = det.where(det.abs() > 1e-14)
    b1 = ((c_xm * v_s - c_xs * c_ms) / det).shift(1)
    b2 = ((c_xs * v_m - c_xm * c_ms) / det).shift(1)
    return r - b1 * m.to_numpy()[:, None] - b2 * s


def nearest_etf(r: pd.DataFrame, etf: pd.DataFrame, window: int = 252, min_periods: int = 200) -> pd.DataFrame:
    """For each stock and month, the ETF with the highest correlation over the trailing window
    ending at the previous month-end. Returns a (session x ticker) frame of ETF tickers."""
    month = r.index.to_period("M")
    ends = pd.Series(r.index, index=r.index).groupby(month).max()
    out = pd.DataFrame(index=r.index, columns=r.columns, dtype=object)
    months = list(ends.index)
    for i in range(1, len(months)):
        end = ends[months[i - 1]]
        win_r = r.loc[:end].tail(window)
        win_e = etf.loc[:end].tail(window)
        good = win_r.notna().sum() >= min_periods
        if not good.any():
            continue
        zr = (win_r.loc[:, good] - win_r.loc[:, good].mean()) / win_r.loc[:, good].std()
        ze = (win_e - win_e.mean()) / win_e.std()
        corr = pd.DataFrame({e: (zr.mul(ze[e], axis=0)).mean() for e in ze.columns})   # pairwise-available
        corr = corr.dropna(how="all")              # e.g. constant returns: no defined correlation
        if corr.empty:
            continue
        best = corr.idxmax(axis=1)
        rows = r.index[month == months[i]]
        out.loc[rows, best.index] = np.repeat(best.to_numpy()[None, :], len(rows), 0)
    return out


def pca_residual(r: pd.DataFrame, members: pd.DataFrame, k: int = 5, window: int = 252,
                 min_obs: int = 200) -> pd.DataFrame:
    """Statistical-factor residuals. At each month-end, fit k principal components on the
    trailing `window` standardized returns of universe members with >= min_obs returns; for each
    day of the next month, regress that day's standardized cross-section on the loadings and
    keep the unexplained part (rescaled to returns). Stocks outside the fit set get NaN."""
    month = r.index.to_period("M")
    ends = pd.Series(r.index, index=r.index).groupby(month).max()
    months = list(ends.index)
    out = pd.DataFrame(np.nan, index=r.index, columns=r.columns)
    for i in range(1, len(months)):
        end = ends[months[i - 1]]
        win = r.loc[:end].tail(window)
        cand = members.loc[end] & (win.notna().sum() >= min_obs)
        cols = cand[cand].index
        if len(cols) < 3 * k:
            continue
        w = win[cols]
        mu, sd = w.mean(), w.std()
        z = ((w - mu) / sd).fillna(0.0).to_numpy()
        _, _, vt = np.linalg.svd(z, full_matrices=False)
        V = vt[:k].T                                            # (n, k) loadings
        days = r.index[month == months[i]]
        Zd = ((r.loc[days, cols] - mu) / sd).to_numpy()         # standardized with the window's mu/sd
        res = np.full(Zd.shape, np.nan)
        for j in range(len(days)):
            ok = np.isfinite(Zd[j])
            if ok.sum() < 3 * k:
                continue
            f, *_ = np.linalg.lstsq(V[ok], Zd[j, ok], rcond=None)
            res[j, ok] = Zd[j, ok] - V[ok] @ f
        out.loc[days, cols] = res * sd.to_numpy()[None, :]
    return out


def reversal_signal(e: pd.DataFrame, lookback: int, vol_window: int = 60) -> pd.DataFrame:
    """s = -(sum of the last `lookback` residuals) / (residual vol over vol_window * sqrt(L));
    high s = fell relative to its factors. Uses data up to T."""
    num = e.rolling(lookback, min_periods=lookback).sum()
    vol = e.rolling(vol_window, min_periods=int(vol_window * 0.75)).std()
    return -num / (vol * np.sqrt(lookback))


def sector_factor(etf_ret: pd.DataFrame, m: pd.Series, assign: pd.DataFrame) -> pd.DataFrame:
    """Per-stock sector factor: its assigned ETF's return minus the market, by day."""
    ex = etf_ret.sub(m, axis=0)
    out = pd.DataFrame(np.nan, index=assign.index, columns=assign.columns)
    for e in ex.columns:
        mask = assign == e
        out = out.mask(mask, pd.DataFrame(np.repeat(ex[e].to_numpy()[:, None], assign.shape[1], 1),
                                          index=assign.index, columns=assign.columns))
    return out
