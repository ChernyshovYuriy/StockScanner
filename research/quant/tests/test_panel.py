"""Look-ahead and holdout tests for the Phase 1 panel (brief section 4, Phase 1)."""
import numpy as np
import pandas as pd
import pytest

from research.quant.src import config
from research.quant.src.data import load
from research.quant.src.data.panel import compute_features, compute_labels

BENCH = "XIU.TO"
T = 300  # the row whose features are checked


def _grid(seed=0, n=420, tickers=("A.TO", "B.TO", BENCH)):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2020-01-01", periods=n)
    cols = list(tickers)
    ret = pd.DataFrame(rng.normal(0, 0.02, (n, len(cols))), index=idx, columns=cols)
    close = 20 * (1 + ret).cumprod()
    open_ = close.shift(1) * (1 + rng.normal(0, 0.005, (n, len(cols))))
    open_.iloc[0] = close.iloc[0]
    hi = np.maximum(open_, close) * (1 + rng.uniform(0, 0.01, (n, len(cols))))
    lo = np.minimum(open_, close) * (1 - rng.uniform(0, 0.01, (n, len(cols))))
    vol = pd.DataFrame(rng.integers(1e4, 1e6, (n, len(cols))), index=idx, columns=cols).astype(float)
    ones = pd.DataFrame(1.0, index=idx, columns=cols)
    return {"ret_tr": close.pct_change(), "open": open_, "high": hi, "low": lo, "close": close,
            "split_adj_close": close, "split_ratio": ones, "dividend": ones * 0, "volume": vol,
            "med_dollar_vol_60": (close * vol).rolling(60).median().shift(), "copied_open": ones * 0}


def _cut(w, last):
    return {k: v.iloc[: last + 1] for k, v in w.items()}


def _shuffle_after(w, t, seed=1):
    rng = np.random.default_rng(seed)
    perm = rng.permutation(np.arange(t + 1, len(w["close"])))
    out = {}
    for k, v in w.items():
        v = v.copy()
        v.iloc[t + 1:] = v.iloc[perm].values
        out[k] = v
    return out


def _row(feats, t):
    return pd.concat({k: v.iloc[t] for k, v in feats.items()}, axis=1)


def test_features_identical_when_data_is_cut_at_T():
    w = _grid()
    full = _row(compute_features(w, BENCH), T)
    cut = _row(compute_features(_cut(w, T), BENCH), T)
    pd.testing.assert_frame_equal(full, cut)


def test_features_unchanged_when_future_rows_are_shuffled():
    w = _grid()
    full = _row(compute_features(w, BENCH), T)
    shuf = _row(compute_features(_shuffle_after(w, T), BENCH), T)
    pd.testing.assert_frame_equal(full, shuf)


def test_labels_start_after_T_plus_1_close():
    w = _grid()
    base = compute_labels(w, [1, 5, 20], BENCH)
    w2 = {k: v.copy() for k, v in w.items()}
    w2["ret_tr"].iloc[T] = 0.5      # the day of the signal
    w2["ret_tr"].iloc[T + 1] = 0.5  # the entry day: return before entry at T+1's close
    moved = compute_labels(w2, [1, 5, 20], BENCH)
    for h in (1, 5, 20):
        pd.testing.assert_series_equal(base[f"fwd_cc_{h}"].iloc[T], moved[f"fwd_cc_{h}"].iloc[T])
    w3 = {k: v.copy() for k, v in w.items()}
    w3["ret_tr"].iloc[T + 2] = 0.5  # first day of the holding period
    hit = compute_labels(w3, [1], BENCH)
    assert (hit["fwd_cc_1"].iloc[T] != base["fwd_cc_1"].iloc[T]).all()
    # exact value: close T+1 -> close T+1+h from returns T+2..T+1+h
    h = 5
    exp = (1 + w["ret_tr"].iloc[T + 2: T + 2 + h]).prod() - 1
    pd.testing.assert_series_equal(base["fwd_cc_5"].iloc[T], exp, check_names=False)


def test_label_with_a_gap_is_nan():
    w = _grid()
    w["ret_tr"].iloc[T + 3, 0] = np.nan       # missing / quarantined return inside the window
    lab = compute_labels(w, [5], BENCH)
    assert np.isnan(lab["fwd_cc_5"].iloc[T, 0]) and not np.isnan(lab["fwd_cc_5"].iloc[T, 1])


def test_holdout_guard():
    with pytest.raises(config.HoldoutViolation):
        config.assert_not_holdout(config.date("holdout_start"))
    with pytest.raises(config.HoldoutViolation):
        load.load_bars("2025-01-01", "2026-06-30")
    assert config.assert_not_holdout(None) == config.date("insample_end")
    assert config.assert_not_holdout(None, allow_holdout=True) == config.date("holdout_end")


def test_volume_shock_without_baseline_is_nan_not_inf():
    w = _grid()
    w["volume"].iloc[T - 25:T, 0] = 0.0
    f = compute_features(w, BENCH)
    assert np.isnan(f["volume_shock"].iloc[T, 0]) and np.isfinite(f["volume_shock"].iloc[T, 1])


def test_streaks_count_consecutive_moves_and_reset():
    w = _grid()
    w["ret_tr"].iloc[T - 3:T + 1, 0] = [0.01, -0.01, -0.02, -0.03]
    w["ret_tr"].iloc[T + 1, 0] = np.nan
    f = compute_features(w, BENCH)
    assert f["down_streak"].iloc[T, 0] == 3 and f["up_streak"].iloc[T, 0] == 0
    assert np.isnan(f["down_streak"].iloc[T + 1, 0])
