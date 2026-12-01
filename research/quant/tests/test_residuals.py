"""Phase 4 residual models: correctness on known factor structure, and no look-ahead."""
import numpy as np
import pytest
import pandas as pd

from research.quant.src.signals.residuals import (market_residual, nearest_etf, pca_residual, reversal_signal,
                                                  sector_factor, two_factor_residual)

T = 330


def _data(seed=0, n=420, k=12):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2019-01-01", periods=n)
    m = pd.Series(rng.normal(0, 0.01, n), index=idx)
    sec = pd.DataFrame(rng.normal(0, 0.008, (n, 2)), index=idx, columns=["E1", "E2"])
    beta = np.linspace(0.5, 1.5, k)
    cols = [f"S{i}" for i in range(k)]
    eps = rng.normal(0, 0.01, (n, k))
    r = pd.DataFrame(m.to_numpy()[:, None] * beta + eps, index=idx, columns=cols)
    r.iloc[:, : k // 2] += sec["E1"].to_numpy()[:, None]
    r.iloc[:, k // 2:] += sec["E2"].to_numpy()[:, None]
    return r, m, sec, pd.DataFrame(eps, index=idx, columns=cols)


def _cut(x, t):
    return x.iloc[: t + 1]


def test_market_residual_removes_market():
    r, m, _, _ = _data()
    e = market_residual(r, m)
    corr = e.iloc[150:].corrwith(m.iloc[150:])
    assert corr.abs().max() < 0.1


def test_two_factor_residual_recovers_noise():
    r, m, sec, eps = _data()
    etf = sec.add(m, axis=0)                     # ETF = market + sector
    assign = pd.DataFrame("E1", index=r.index, columns=r.columns)
    assign.iloc[:, 6:] = "E2"
    s = sector_factor(etf, m, assign)
    e = two_factor_residual(r, m, s)
    c = [np.corrcoef(e[c].iloc[200:], eps[c].iloc[200:])[0, 1] for c in r.columns]
    assert min(c) > 0.9


def test_no_lookahead_in_residuals_and_signal():
    r, m, sec, _ = _data()
    members = pd.DataFrame(True, index=r.index, columns=r.columns)
    etf = sec.add(m, axis=0)
    fns = {
        "mkt": lambda R, M, E, MB: market_residual(R, M),
        "pca": lambda R, M, E, MB: pca_residual(R, MB, k=2, window=120, min_obs=100),
        "etf": lambda R, M, E, MB: nearest_etf(R, E, window=120, min_periods=100).fillna("").astype(str),
        "sig": lambda R, M, E, MB: reversal_signal(market_residual(R, M), 5),
    }
    for name, f in fns.items():
        full = f(r, m, etf, members).iloc[T]
        cut = f(_cut(r, T), _cut(m, T), _cut(etf, T), _cut(members, T)).iloc[T]
        pd.testing.assert_series_equal(full, cut, check_names=False, obj=name)
        rng = np.random.default_rng(3)
        perm = rng.permutation(np.arange(T + 1, len(r)))
        r2 = r.copy(); r2.iloc[T + 1:] = r.iloc[perm].to_numpy()
        m2 = m.copy(); m2.iloc[T + 1:] = m.iloc[perm].to_numpy()
        e2 = etf.copy(); e2.iloc[T + 1:] = etf.iloc[perm].to_numpy()
        shuf = f(r2, m2, e2, members).iloc[T]
        pd.testing.assert_series_equal(full, shuf, check_names=False, obj=name + " shuffled")


def test_pca_residual_strips_common_factors():
    r, m, sec, eps = _data(n=420, k=12)
    members = pd.DataFrame(True, index=r.index, columns=r.columns)
    e = pca_residual(r, members, k=3, window=200, min_obs=180)
    later = e.iloc[260:].dropna(how="all")
    assert later.corrwith(m.reindex(later.index)).abs().max() < 0.2


def test_nearest_etf_picks_the_driving_sector():
    r, m, sec, _ = _data()
    etf = sec.add(m, axis=0)
    a = nearest_etf(r, etf, window=200, min_periods=150)
    last = a.iloc[-1]
    assert (last.iloc[:6] == "E1").all() and (last.iloc[6:] == "E2").all()


def test_pairs_timing_and_costs():
    from research.quant.src.signals.pairs import trade_month
    days = pd.bdate_range("2021-03-01", periods=6)
    r = pd.DataFrame({"A": [-0.05, 0.0, 0.02, 0.0, 0.0, 0.0], "B": [0.0] * 6}, index=days)
    cost = pd.DataFrame({"A": [20.0] * 6, "B": [20.0] * 6}, index=days)
    # formation: spread mean 0, std 0.01, both indices at 1.0 -> day 0 spread -0.05 -> z=-5
    out = trade_month(r, [("A", "B", 0.0, 0.01)], days, {"A": 1.0, "B": 1.0}, cost)
    assert out.gross.iloc[0] == 0 and out.gross.iloc[1] == 0       # signal at close 0, entry at close 1
    assert out.gross.iloc[2] == pytest.approx(0.5 * 0.02)          # earns from day 2 on
    assert out.cost.iloc[1] == pytest.approx(0.25 * 0.004)         # one-way both legs at entry
