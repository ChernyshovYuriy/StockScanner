"""
Causal market regimes (Phase 5).

Information timing
  - Features of day T use data up to the close of T; standardization uses expanding stats to T.
  - The model is refitted at each month-end on features up to that month-end only.
  - Day T's regime probabilities come from the FORWARD filter (data up to T) with the latest
    month-end parameters. hmmlearn's predict_proba is forward-backward (smoothed, uses the
    future) and is never used for regimes.
"""
from __future__ import annotations

import warnings
from typing import Dict, Tuple

import numpy as np
import pandas as pd
from hmmlearn.hmm import GaussianHMM
from scipy.special import logsumexp
from scipy.stats import multivariate_normal

VOL_COL = "log_vol20"


def market_features(xiu_ret: pd.Series, stock_ret: pd.DataFrame) -> pd.DataFrame:
    """XIU return; log 20-day realized vol of XIU; 20-day mean breadth (share of stocks up);
    log 20-day mean cross-sectional dispersion. stock_ret: (session x ticker) universe returns."""
    breadth = (stock_ret > 0).sum(axis=1) / stock_ret.notna().sum(axis=1)
    disp = stock_ret.std(axis=1)
    f = pd.DataFrame({
        "xiu_ret": xiu_ret,
        VOL_COL: np.log(xiu_ret.rolling(20, min_periods=20).std()),
        "breadth20": breadth.rolling(20, min_periods=20).mean(),
        "log_disp20": np.log(disp.rolling(20, min_periods=20).mean()),
    })
    return f.dropna()


def standardize_expanding(f: pd.DataFrame, min_periods: int = 60) -> pd.DataFrame:
    mu = f.expanding(min_periods).mean()
    sd = f.expanding(min_periods).std()
    return ((f - mu) / sd).dropna()


def fit_best(X: np.ndarray, ks=(2, 3, 4), seeds=(1, 2, 3)) -> Tuple[GaussianHMM, int, Dict[int, float]]:
    """Best-likelihood fit over restarts for each K; K chosen by BIC."""
    best, bics = None, {}
    for k in ks:
        top = None
        for s in seeds:
            m = GaussianHMM(n_components=k, covariance_type="full", n_iter=200, random_state=s, tol=1e-4)
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                try:
                    m.fit(X)
                    ll = m.score(X)
                except Exception:
                    continue
            if np.isfinite(ll) and (top is None or ll > top[0]):
                top = (ll, m)
        if top is None:
            continue
        bics[k] = float(top[1].bic(X))
        if best is None or bics[k] < bics[best[1]]:
            best = (top[1], k)
    return best[0], best[1], bics


def forward_filter(model: GaussianHMM, X: np.ndarray) -> np.ndarray:
    """P(state_t | x_1..x_t) for every t (log-space forward recursion)."""
    k = model.n_components
    logb = np.column_stack([multivariate_normal(model.means_[j], model.covars_[j], allow_singular=True).logpdf(X)
                            for j in range(k)])
    if logb.ndim == 1:
        logb = logb[None, :]
    logA = np.log(np.maximum(model.transmat_, 1e-300))
    a = np.log(np.maximum(model.startprob_, 1e-300)) + logb[0]
    out = np.empty((len(X), k))
    out[0] = np.exp(a - logsumexp(a))
    for t in range(1, len(X)):
        a = logsumexp(a[:, None] + logA, axis=0) + logb[t]
        a -= logsumexp(a)
        out[t] = np.exp(a)
    return out


def causal_regimes(Z: pd.DataFrame, first_fit: str, ks=(2, 3, 4), seeds=(1, 2, 3), only_from=None) -> pd.DataFrame:
    """Monthly expanding refits; for each day after the first fit: K, P(highest-vol state),
    stressed flag. States are ordered by their mean of the vol feature. only_from: produce only
    the months from this date on (earlier refits are skipped; each fit still uses all data up to
    its month-end, so results are unchanged)."""
    vol_j = list(Z.columns).index(VOL_COL)
    month = Z.index.to_period("M")
    ends = pd.Series(Z.index, index=Z.index).groupby(month).max()
    rows = []
    for i, mo in enumerate(ends.index[:-1]):
        end = ends[mo]
        if end < pd.Timestamp(first_fit):
            continue
        if only_from is not None and ends[ends.index[i + 1]] < pd.Timestamp(only_from):
            continue                                       # skip refits whose month precedes only_from
        train = Z.loc[:end].to_numpy()
        model, k, bics = fit_best(train, ks, seeds)
        nxt = Z.index[month == ends.index[i + 1]]
        upto = Z.loc[:nxt[-1]].to_numpy()                 # features up to each day; filter is causal
        probs = forward_filter(model, upto)[-len(nxt):]
        hi = int(np.argmax(model.means_[:, vol_j]))
        for d, pr in zip(nxt, probs):
            rows.append((d, k, float(pr[hi]), bics.get(k)))
    out = pd.DataFrame(rows, columns=["date", "k", "p_stressed", "bic"]).set_index("date")
    out["stressed"] = out.p_stressed > 0.5
    return out
