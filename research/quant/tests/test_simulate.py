"""Phase 7 simulator: execution timing, costs, liquidity cap, short book."""
import numpy as np
import pandas as pd
import pytest

from research.quant.src.backtest.simulate import SimConfig, simulate


def _setup(adv=1e9):
    days = pd.bdate_range("2021-01-04", periods=6)
    ret = pd.DataFrame({"A": [0.0, 0.10, 0.10, 0.0, 0.0, 0.0], "B": [0.0, -0.05, -0.05, 0.0, 0.0, 0.0]}, index=days)
    advf = pd.DataFrame(adv, index=days, columns=ret.columns)
    cost = pd.DataFrame(20.0, index=days, columns=ret.columns)       # 20 bps round trip = 10 bps one way
    pred = pd.DataFrame({"date": [days[0]] * 2, "ticker": ["A", "B"], "pred": [1.0, 0.0]})
    return days, ret, advf, cost, pred


def test_trade_at_close_t1_earn_from_t2():
    days, ret, adv, cost, pred = _setup()
    cfg = SimConfig(capital=1000.0, n_names=1, tranches=1, hold=20, max_weight=1.0, slip_bps_per_pct_adv=0.0)
    out = simulate(pred, ret, adv, cost, cfg)
    # day 1 (T+1): A's +10% is NOT earned (bought at that close); cost 10 bps on 1000
    assert out.nav.iloc[1] == pytest.approx(1000 - 1.0)
    # day 2 (T+2): earns A's +10% on the 1000 held
    assert out.nav.iloc[2] == pytest.approx(999 + 100.0)
    assert out.traded.iloc[1] == pytest.approx(1000.0)


def test_adv_cap_limits_the_trade_and_slippage_scales():
    days, ret, adv, cost, pred = _setup(adv=10_000.0)
    cfg = SimConfig(capital=1000.0, n_names=1, tranches=1, hold=20, max_weight=1.0, adv_cap=0.02,
                    slip_bps_per_pct_adv=5.0)
    out = simulate(pred, ret, adv, cost, cfg)
    assert out.traded.iloc[1] == pytest.approx(200.0)             # 2% of 10,000
    # one-way 10 bps + slippage 5 bps per 1% ADV: 200/10000 = 2% -> 10 bps
    assert out.cost.iloc[1] == pytest.approx(200 * (0.0010 + 0.0010))


def test_long_short_short_leg_loses_when_price_rises():
    days, ret, adv, cost, pred = _setup()
    pred = pd.DataFrame({"date": [days[0]] * 2, "ticker": ["A", "B"], "pred": [0.0, 1.0]})   # long B, short A
    cfg = SimConfig(capital=1000.0, n_names=1, tranches=1, hold=20, max_weight=1.0, slip_bps_per_pct_adv=0.0,
                    long_short=True)
    out = simulate(pred, ret, adv, cost, cfg)
    pre = out.nav.iloc[1]
    # day 2: long B 1000 x -5% = -50; short A -1000 x +10% = -100
    assert out.nav.iloc[2] - pre == pytest.approx(-150.0)


def test_no_leverage_when_sales_are_capped():
    days = pd.bdate_range("2021-01-04", periods=50)
    ret = pd.DataFrame(0.0, index=days, columns=["A", "B"])
    adv = pd.DataFrame({"A": 1e9, "B": 1e9}, index=days)
    adv.iloc[21:, 0] = 1000.0                      # A becomes illiquid: only $20 can be sold per trade
    cost = pd.DataFrame(0.0, index=days, columns=ret.columns)
    rows = []
    for i, d in enumerate(days):                   # daily predictions, as in real data
        rows += [(d, "A", 1.0 if i < 20 else 0.0), (d, "B", 0.0 if i < 20 else 1.0)]
    pred = pd.DataFrame(rows, columns=["date", "ticker", "pred"])
    cfg = SimConfig(capital=1000.0, n_names=1, tranches=1, hold=20, max_weight=1.0, slip_bps_per_pct_adv=0.0)
    out = simulate(pred, ret, adv, cost, cfg)
    assert out.traded.iloc[21] > 0                 # the second rebalance happened
    assert (out.long_exposure <= out.nav + 1e-9).all()


def test_delisted_holding_becomes_cash():
    days = pd.bdate_range("2021-01-04", periods=8)
    ret = pd.DataFrame({"A": [0.0, 0.0, 0.1, 0.0] + [np.nan] * 4, "B": [0.0] * 8}, index=days)
    adv = pd.DataFrame(1e9, index=days, columns=ret.columns)
    cost = pd.DataFrame(0.0, index=days, columns=ret.columns)
    pred = pd.DataFrame({"date": [days[0]] * 2, "ticker": ["A", "B"], "pred": [1.0, 0.0]})
    cfg = SimConfig(capital=1000.0, n_names=1, tranches=1, hold=20, max_weight=1.0, slip_bps_per_pct_adv=0.0)
    out = simulate(pred, ret, adv, cost, cfg)
    assert out.long_exposure.iloc[-1] == 0 and out.nav.iloc[-1] == pytest.approx(1100.0)
