"""
Phase 6 feature matrix. Every feature of row (T, ticker) uses data up to the close of T:
panel features (Phase 1), residual-reversal signals (Phase 4 code, estimates from T-1),
the causal regime probability (Phase 5) and market context. Per-stock features are rank-
normalized within each date (uses only that date's cross-section).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from research.quant.src import config

STOCK_FEATURES = ["mom_1", "mom_5", "mom_20", "mom_60", "mom_252", "mom_12_1", "vol_20", "vol_60", "log_dv",
                  "volume_shock", "dist_ma_50", "dist_ma_200", "overnight_ret", "intraday_ret", "cs_spread",
                  "down_streak", "up_streak", "ret_z", "gap_z",
                  "M1_L1", "M1_L5", "M2_L1", "M2_L5", "M3_L1", "M3_L5"]
DAY_FEATURES = ["bench_ret", "mkt_ret_20", "p_stressed"]
ETFS = ["XEG.TO", "XFN.TO", "XGD.TO", "XMA.TO", "XRE.TO", "XIT.TO", "XUT.TO", "XST.TO", "ZIN.TO", "PPLN.TO", "ZJG.TO"]


def residual_signals(panel: pd.DataFrame, i0=None, i1=None, grid_start=None, allow_holdout: bool = False,
                     cache_name: str = "resid_signals.parquet") -> pd.DataFrame:
    """M1-M3 x L1/L5 reversal signals for panel rows (cached; same code as Phase 4)."""
    cache = config.path("derived") / cache_name
    if cache.exists():
        return pd.read_parquet(cache)
    from research.quant.src.data.panel import load_grid
    from research.quant.src.signals.residuals import (market_residual, nearest_etf, pca_residual, reversal_signal,
                                                      sector_factor, two_factor_residual)
    c = config.cfg()
    i0 = i0 or config.date("insample_start")
    i1 = i1 or config.date("insample_end")
    stocks = sorted(panel.ticker.unique())
    w = load_grid(grid_start or c["dates"]["lookback_start"], i1, stocks + ETFS, allow_holdout=allow_holdout)
    r = w["ret_tr"][stocks]
    members = w["in_universe"].reindex(columns=stocks).fillna(False)
    m = r.where(members).mean(axis=1)
    etf = w["ret_tr"][ETFS]
    resid = {"M1": market_residual(r, m),
             "M2": two_factor_residual(r, m, sector_factor(etf, m, nearest_etf(r, etf))),
             "M3": pca_residual(r, members, k=5)}
    out = {}
    for mid, e in resid.items():
        for L in (1, 5):
            s = reversal_signal(e, L).loc[i0:i1].stack()
            s.index.names = ["date", "ticker"]
            out[f"{mid}_L{L}"] = s
    df = pd.DataFrame(out).reset_index()
    df.to_parquet(cache, index=False)
    return df


def rank_normalize(df: pd.DataFrame, cols) -> pd.DataFrame:
    """Within each date: rank to [-0.5, 0.5]; missing -> 0 (the date's median)."""
    out = df[["date"]].copy()
    g = df.groupby("date")
    for c in cols:
        r = g[c].rank()
        n = g[c].transform("count")
        out[c] = ((r - (n + 1) / 2) / (n + 1)).fillna(0.0)     # ranks 1..n -> symmetric in (-0.5, 0.5)
    return out


def make_features(p: pd.DataFrame, resid: pd.DataFrame, reg: pd.DataFrame) -> pd.DataFrame:
    """Feature matrix from panel rows p, residual signals and causal regimes (shared by Phase 6-8)."""
    p = p.copy()
    p["mom_12_1"] = (1 + p.mom_252) / (1 + p.mom_20) - 1
    p["log_dv"] = np.log(p.dollar_vol_60)
    p = p.merge(resid, on=["date", "ticker"], how="left")
    ew = p.groupby("date").mom_1.mean()
    mkt20 = np.expm1(np.log1p(ew).rolling(20, min_periods=20).sum())
    p["mkt_ret_20"] = p.date.map(mkt20)
    p["p_stressed"] = p.date.map(reg.p_stressed)
    X = rank_normalize(p, STOCK_FEATURES)
    return pd.concat([p[["date", "ticker", "fwd_cc_1", "fwd_cc_5", "fwd_cc_20", "cost_bps", "dollar_vol_60"]],
                      X.drop(columns="date"), p[DAY_FEATURES]], axis=1)


def build() -> pd.DataFrame:
    cache = config.path("derived") / "ml_features.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    cols = ["date", "ticker", "mom_1", "mom_5", "mom_20", "mom_60", "mom_252", "vol_20", "vol_60", "dollar_vol_60",
            "volume_shock", "dist_ma_50", "dist_ma_200", "overnight_ret", "intraday_ret", "cs_spread", "down_streak",
            "up_streak", "ret_z", "gap_z", "bench_ret", "fwd_cc_1", "fwd_cc_5", "fwd_cc_20", "cost_bps"]
    p = pd.read_parquet(config.path("panel"), columns=cols)
    out = make_features(p, residual_signals(p), pd.read_parquet(config.path("derived") / "regimes.parquet"))
    out.to_parquet(cache, index=False)
    return out
