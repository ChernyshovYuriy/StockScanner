"""Phase 5 regimes: the filter is causal and matches hmmlearn where it must."""
import numpy as np
import pandas as pd

from research.quant.src.regimes.hmm import causal_regimes, fit_best, forward_filter


def _two_regime(n=900, seed=0):
    rng = np.random.default_rng(seed)
    states = np.zeros(n, int)
    for t in range(1, n):
        states[t] = states[t - 1] if rng.random() < 0.98 else 1 - states[t - 1]
    X = np.column_stack([rng.normal(0, 1 + 2 * states), rng.normal(states * 2, 0.5)])
    idx = pd.bdate_range("2016-01-01", periods=n)
    return pd.DataFrame(X, index=idx, columns=["xiu_ret", "log_vol20"]), states


def test_filter_equals_smoothed_at_the_last_step_and_finds_states():
    Z, states = _two_regime()
    m, k, _ = fit_best(Z.to_numpy(), ks=(2,), seeds=(1,))
    filt = forward_filter(m, Z.to_numpy())
    smooth = m.predict_proba(Z.to_numpy())
    assert np.allclose(filt[-1], smooth[-1], atol=1e-6)        # identical by definition at t = T
    hi = int(np.argmax(m.means_[:, 1]))
    acc = ((filt[:, hi] > 0.5).astype(int) == states).mean()
    assert acc > 0.9


def test_filter_is_causal():
    Z, _ = _two_regime()
    m, _, _ = fit_best(Z.to_numpy(), ks=(2,), seeds=(1,))
    t = 600
    full = forward_filter(m, Z.to_numpy())[t]
    cut = forward_filter(m, Z.to_numpy()[: t + 1])[t]
    rng = np.random.default_rng(5)
    X2 = Z.to_numpy().copy(); X2[t + 1:] = rng.permutation(X2[t + 1:])
    shuf = forward_filter(m, X2)[t]
    assert np.allclose(full, cut) and np.allclose(full, shuf)


def test_causal_regimes_ignore_the_future():
    Z, _ = _two_regime(n=700)
    a = causal_regimes(Z, first_fit="2017-06-01", ks=(2,), seeds=(1,))
    t = a.index[40]
    Z2 = Z.copy()
    Z2.loc[Z2.index > t] = Z2.loc[Z2.index > t].to_numpy()[::-1]
    b = causal_regimes(Z2, first_fit="2017-06-01", ks=(2,), seeds=(1,))
    assert np.isclose(a.loc[t, "p_stressed"], b.loc[t, "p_stressed"])
