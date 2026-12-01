"""Portfolio performance metrics: Sharpe with CI (Lo 2002), drawdown, deflated Sharpe ratio."""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy import stats

EULER = 0.5772156649


def sharpe(r: pd.Series, periods: int = 252) -> dict:
    r = r.dropna()
    sr = r.mean() / r.std()
    se = np.sqrt((1 + 0.5 * sr ** 2) / len(r))       # Lo (2002), iid
    k = np.sqrt(periods)
    return dict(sr=sr * k, lo=(sr - 1.96 * se) * k, hi=(sr + 1.96 * se) * k, sr_period=sr, n=len(r))


def max_drawdown(nav: pd.Series) -> float:
    return float((nav / nav.cummax() - 1).min())


def deflated_sharpe(r: pd.Series, n_trials: int, sr_var_trials: float) -> dict:
    """Bailey & Lopez de Prado (2014). SRs per period (not annualized). Probability that the true
    Sharpe exceeds the maximum expected from n_trials unrelated trials with the given variance."""
    r = r.dropna()
    sr = r.mean() / r.std()
    sr0 = np.sqrt(sr_var_trials) * ((1 - EULER) * stats.norm.ppf(1 - 1 / n_trials)
                                    + EULER * stats.norm.ppf(1 - 1 / (n_trials * np.e)))
    g3, g4 = stats.skew(r), stats.kurtosis(r, fisher=False)
    z = (sr - sr0) * np.sqrt(len(r) - 1) / np.sqrt(1 - g3 * sr + (g4 - 1) / 4 * sr ** 2)
    return dict(dsr=float(stats.norm.cdf(z)), sr0_period=float(sr0), sr_period=float(sr))
