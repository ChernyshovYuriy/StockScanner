"""Core sleeve, one untouched portfolio test: skip a buy whose next open is below its planned trigger.

Pre-registered in docs/monitor-sleeve-improvement-plan.md ("Untouched test: skip buys below the trigger")
before the first run. Survivorship-free EODHD Canadian bars, 2012-2020 (never used to tune the core
sleeve), the live core settings through the project's own BacktestRunner, with every rule fixed except
BacktestConfig.skip_below_trigger. Idle cash is parked in XIU as live. XIU is fed on its total-return
basis, so parking and the benchmark both earn its distributions; stock dividends are credited to each
closed trade afterwards (ex-date after entry, up to the sell date). No network.

    .venv/bin/python -m analysis.core_below_trigger_eodhd
"""
from __future__ import annotations

import contextlib
import io
import os
import tempfile
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
import pandas as pd
from scipy import stats

import backtest_runner as br
from backtest_runner import BacktestConfig, BacktestRunner, _lookback_start, _run_screener_step
from config import GAP_FILTER_PCT, MAX_POSITIONS, RISK_PER_TRADE_PCT
from market_data import HistoricalSliceProvider
from position_monitor import ExitParams
from research.minervini import eodhd_retest as er
from swing_tickers import Thresholds
from time_utils import TSX_TZ, set_backtest_clock

START, END = "2012-01-03", "2021-01-01"          # end exclusive: 2012-2020
BENCH, LOOKBACK, EVERY, CAPITAL = "XIU.TO", 504, 5, 50_000.0
FOLDS = 36                                        # quarters, each starting fresh
WORKERS = 3
COSTS = {
    "realistic": dict(costs_enabled=True, commission_per_order=0.0, stock_spread_bps=10.0, xiu_spread_bps=2.0),
    "adverse": dict(costs_enabled=True, commission_per_order=0.0, stock_spread_bps=20.0, xiu_spread_bps=4.0),
}
VARIANTS = {"current": False, "skip_below_trigger": True}
OUT = Path(__file__).resolve().parents[1] / "reports" / "core_below_trigger"

_provider: HistoricalSliceProvider = None
_cfg: Dict = {}
_span: Tuple[str, str] = (START, END)


def settings() -> Dict:
    """The live core sleeve, as research/us/core.py runs it, with idle cash parked in XIU as live."""
    return dict(benchmark=BENCH, initial_cash=CAPITAL, top_n_buys=3, min_score=0.0, lookback_days=LOOKBACK,
                screener_frequency=EVERY, max_tracked_tickers=40, min_rr=2.0, sizing="live", sizing_basis="cash",
                gap_filter_pct=GAP_FILTER_PCT, atr_stop_mult=1.5, risk_pct=RISK_PER_TRADE_PCT,
                max_positions=MAX_POSITIONS, regime_filter=True, universe_filter=Thresholds(),
                exit_params=ExitParams(), idle_cash_mode="xiu_always")


def load(start: str = START, end: str = END) -> Tuple[Dict[str, pd.DataFrame], Dict[str, pd.Series]]:
    data, _close, _mdv, xiu_adj, _last, divs = er.load()
    xiu = data[BENCH]
    f = (xiu_adj.reindex(xiu.index) / xiu["Close"]).ffill()
    data[BENCH] = xiu.assign(Open=xiu.Open * f, High=xiu.High * f, Low=xiu.Low * f, Close=xiu.Close * f)
    first = _lookback_start(start, LOOKBACK)
    data = {t: d.loc[first:end] for t, d in data.items()}
    data = {t: d for t, d in data.items() if len(d) > 300 or t == BENCH}
    return data, divs


def _calendar(xiu_index) -> None:
    """Trade on XIU's own sessions: time_utils.TSX_HOLIDAYS only lists 2026-2027."""
    cal = [d.date() for d in pd.DatetimeIndex(xiu_index)]
    br._trading_days = lambda s, e: [d for d in cal if pd.Timestamp(s).date() <= d < pd.Timestamp(e).date()]


def _init(path: str, cfg: Dict, span: Tuple[str, str]) -> None:
    global _provider, _cfg, _span
    _span = span
    data = pd.read_pickle(path)
    _calendar(data[BENCH].index)
    _provider, _cfg = HistoricalSliceProvider(data), cfg


def _screen(chunk: List[Tuple[int, object]]) -> Dict:
    cfg = BacktestConfig(start_date=_span[0], end_date=_span[1], _provider=_provider, **_cfg)
    out = {}
    for i, day in chunk:
        set_backtest_clock(datetime(day.year, day.month, day.day, 16, 5, tzinfo=TSX_TZ))
        with contextlib.redirect_stdout(io.StringIO()):
            out[i] = _run_screener_step(cfg, _provider, pd.Timestamp(day))
    set_backtest_clock(None)
    return out


def _run(args: Tuple[str, str, str, str, Dict]) -> Dict:
    variant, scenario, start, end, cache = args
    cfg = BacktestConfig(start_date=start, end_date=end, _provider=_provider, _screener_cache=cache,
                         skip_below_trigger=VARIANTS[variant], **COSTS[scenario], **_cfg)
    with contextlib.redirect_stdout(io.StringIO()):
        r = BacktestRunner(cfg).run(verbose=False)
    eq = r.equity_curve_df()["total_equity"]
    return dict(variant=variant, scenario=scenario, start=start, end=end, equity=eq, trades=r.trade_log_df())


def sub_cache(full: Dict, offset: int, n: int) -> Dict:
    out = {}
    for j in range(0, n, EVERY):
        k = ((offset + j) // EVERY) * EVERY
        if k in full:
            out[j] = full[k]
    return out


def dividends(trades: pd.DataFrame, divs: Dict[str, pd.Series]) -> float:
    """Cash from stock dividends with an ex-date after entry, up to the sell date, per closed trade."""
    total = 0.0
    for t in trades.itertuples():
        d = divs.get(t.ticker)
        if d is None:
            continue
        a, z = pd.Timestamp(t.entry_date), pd.Timestamp(t.sell_date)
        total += float(d[(d.index > a) & (d.index <= z)].sum()) * t.shares
    return total


def summarize(row: Dict, divs, xiu: pd.Series) -> Dict:
    eq, tl = row["equity"], row["trades"]
    div = dividends(tl, divs)
    eq_d = eq + div * (np.arange(len(eq)) + 1) / len(eq)        # spread over the run for the drawdown path
    days = len(eq)
    ret = float(eq_d.iloc[-1] / CAPITAL - 1)
    daily = eq_d.pct_change().dropna()
    b = xiu.loc[pd.Timestamp(row["start"]):pd.Timestamp(row["end"])]
    return dict(variant=row["variant"], scenario=row["scenario"], start=row["start"], end=row["end"],
                ret=ret, ret_no_div=float(eq.iloc[-1] / CAPITAL - 1), dd=float((eq_d / eq_d.cummax() - 1).min()),
                cagr=(1 + ret) ** (252 / days) - 1, sharpe=float(daily.mean() / daily.std() * np.sqrt(252)),
                trades=len(tl), win=float((tl.pnl > 0).mean()) if len(tl) else np.nan, div=div,
                xiu_ret=float(b.iloc[-1] / b.iloc[0] - 1), xiu_dd=float((b / b.cummax() - 1).min()),
                xiu_cagr=float((b.iloc[-1] / b.iloc[0]) ** (252 / len(b)) - 1),
                xiu_sharpe=float(b.pct_change().mean() / b.pct_change().std() * np.sqrt(252)))


def main(start: str = START, end: str = END, folds: int = FOLDS, out: Path = OUT) -> int:
    data, divs = load(start, end)
    xiu = data[BENCH]["Close"]
    _calendar(data[BENCH].index)
    names = sorted(data)
    cfg = dict(tickers=names, **settings())
    path = f"{tempfile.gettempdir()}/core_below_trigger.pkl"
    pd.to_pickle(data, path)
    del data
    days = br._trading_days(start, end)
    todo = [(i, d) for i, d in enumerate(days) if i % EVERY == 0]
    chunks = [todo[k::WORKERS * 4] for k in range(WORKERS * 4)]
    with ProcessPoolExecutor(WORKERS, initializer=_init, initargs=(path, cfg, (start, end))) as pool:
        full: Dict = {}
        for part in pool.map(_screen, chunks):
            full.update(part)
        print(f"{len(names) - 1} names, {len(full)} weekly screens, {len(days)} sessions", flush=True)
        n = len(days)
        b = [round(i * n / folds) for i in range(folds + 1)]
        spans = [(str(days[s]), str(days[e - 1]), sub_cache(full, s, e - s)) for s, e in zip(b[:-1], b[1:])]
        jobs = [(v, "realistic", a, z, c) for v in VARIANTS for a, z, c in spans]
        jobs += [(v, sc, str(days[0]), str(days[-1]), full) for v in VARIANTS for sc in COSTS]
        rows = list(pool.map(_run, jobs))
    os.unlink(path)

    out.mkdir(parents=True, exist_ok=True)
    s = pd.DataFrame([summarize(r, divs, xiu) for r in rows])
    s.to_csv(out / "results.csv", index=False)
    for r in rows:
        if r["start"] == str(days[0]) and r["scenario"] == "realistic":
            r["trades"].to_csv(out / f"trades_{r['variant']}.csv", index=False)

    is_full = s.start.eq(str(days[0])) & s.end.eq(str(days[-1]))
    folds = s[~is_full].pivot(index="start", columns="variant", values=["ret", "dd"])
    d_ret = folds["ret"]["skip_below_trigger"] - folds["ret"]["current"]
    d_dd = folds["dd"]["skip_below_trigger"] - folds["dd"]["current"]   # positive = shallower drawdown
    print("\nQuarterly folds (realistic costs, stock dividends credited), skip_below_trigger minus current:")
    print(f"  return: mean {d_ret.mean():+.3%}, ahead {int((d_ret > 0).sum())}/{len(d_ret)}, "
          f"p={stats.ttest_1samp(d_ret, 0.0).pvalue:.3f}")
    print(f"  drawdown: mean {d_dd.mean():+.3%}, shallower {int((d_dd > 0).sum())}/{len(d_dd)}, "
          f"p={stats.ttest_1samp(d_dd, 0.0).pvalue:.3f}")
    cols = ["variant", "scenario", "ret", "ret_no_div", "cagr", "dd", "sharpe", "trades", "win", "div",
            "xiu_ret", "xiu_cagr", "xiu_dd", "xiu_sharpe"]
    print(f"\nFull {start} to {end} run:")
    print(s[is_full][cols].round(4).to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
