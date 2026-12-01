"""Statistical tests shared by all phases (Newey-West, Benjamini-Hochberg)."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
import statsmodels.api as sm
from scipy import stats


@dataclass
class TestResult:
    estimate: float
    se: float
    t: float
    p: float
    ci_low: float
    ci_high: float
    n: int


def nw_mean(x: pd.Series, lags: int = 5) -> TestResult:
    """Mean of a time series with a Newey-West (HAC) standard error; two-sided normal p."""
    x = pd.Series(x).dropna().astype(float)
    n = len(x)
    if n < 10:
        return TestResult(np.nan, np.nan, np.nan, np.nan, np.nan, np.nan, n)
    fit = sm.OLS(x.to_numpy(), np.ones(n)).fit(cov_type="HAC", cov_kwds={"maxlags": lags})
    return _result(fit, 0, n)


def nw_dummy(y: pd.Series, d: pd.Series, lags: int = 5) -> TestResult:
    """Difference in mean of y on d==1 days vs d==0 days (OLS on a dummy, Newey-West SE)."""
    df = pd.DataFrame({"y": y, "d": d.astype(float)}).dropna()
    n = len(df)
    if n < 10 or df.d.nunique() < 2:
        return TestResult(np.nan, np.nan, np.nan, np.nan, np.nan, np.nan, n)
    X = sm.add_constant(df.d.to_numpy())
    fit = sm.OLS(df.y.to_numpy(), X).fit(cov_type="HAC", cov_kwds={"maxlags": lags})
    return _result(fit, 1, n)


def _result(fit, k: int, n: int) -> TestResult:
    b, se = float(fit.params[k]), float(fit.bse[k])
    t = b / se if se > 0 else np.nan
    p = float(2 * stats.norm.sf(abs(t))) if np.isfinite(t) else np.nan
    return TestResult(b, se, t, p, b - 1.96 * se, b + 1.96 * se, n)


def bh_fdr(p: pd.Series, q: float = 0.10) -> pd.DataFrame:
    """Benjamini-Hochberg: adjusted p-values and rejections at level q (NaN p never rejected)."""
    p = pd.Series(p, dtype=float)
    ok = p.dropna().sort_values()
    m = len(ok)
    adj = pd.Series(np.nan, index=p.index)
    if m:
        ranked = ok.to_numpy() * m / np.arange(1, m + 1)
        ranked = np.minimum.accumulate(ranked[::-1])[::-1]
        adj.loc[ok.index] = np.minimum(ranked, 1.0)
    return pd.DataFrame({"p": p, "p_bh": adj, "reject": adj <= q})
