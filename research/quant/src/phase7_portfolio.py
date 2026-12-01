"""
Phase 7: the unified model as a portfolio. Plan: docs/PLAN.md (Phase 7; holdout C8-01 is
pre-registered there). Regenerates C6-09's out-of-sample predictions with the Phase 6 code
(must reproduce its IC), simulates the fixed portfolio rules, and trains + saves the final model
for Phase 8 on in-sample data only.

Usage: python -m research.quant.src.phase7_portfolio   -> reports/07_portfolio.md, figs, final model
"""
from __future__ import annotations

import json

import lightgbm as lgb
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from research.quant.src import config
from research.quant.src.backtest.deciles import daily_ic
from research.quant.src.backtest.simulate import SimConfig, simulate
from research.quant.src.data.load import load_bars
from research.quant.src.eval import registry, series
from research.quant.src.eval.perf import deflated_sharpe, max_drawdown, sharpe
from research.quant.src.eval.stats import nw_mean
from research.quant.src.models.cv import folds, inner_split
from research.quant.src.models.features import DAY_FEATURES, STOCK_FEATURES, build
from research.quant.src.phase6_ml import FIRST_TEST, LGB_PARAMS, fit_predict

H = 20
FEATS = STOCK_FEATURES + DAY_FEATURES
N_TRIALS = 128


def oos_predictions() -> pd.DataFrame:
    cache = config.path("derived") / "preds_c6_09.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    df = build()
    y_raw = f"fwd_cc_{H}"
    d = df[df[y_raw].notna()].copy()
    d["y"] = d[y_raw] - d.groupby("date")[y_raw].transform("mean")
    parts = []
    for train_d, test_d in folds(pd.DatetimeIndex(d.date.unique()), H, FIRST_TEST):
        tr = d[d.date.isin(train_d)]
        # predict every universe row of the test dates (also those whose label is not known yet)
        te = df[df.date.isin(test_d)]
        p, _ = fit_predict("lgbm", tr, te, H)
        parts.append(te[["date", "ticker", y_raw, "cost_bps", "dollar_vol_60"]].assign(pred=p))
    out = pd.concat(parts, ignore_index=True)
    out.to_parquet(cache, index=False)
    return out


def train_final() -> dict:
    """Final model: all in-sample rows whose 20-session label is known >= 5 sessions before the
    holdout starts; early stopping on the last 10% of those dates (purged). Saved for Phase 8."""
    df = build()
    y_raw = f"fwd_cc_{H}"
    d = df[df[y_raw].notna()].copy()
    d["y"] = d[y_raw] - d.groupby("date")[y_raw].transform("mean")
    sess = pd.DatetimeIndex(sorted(df.date.unique()))
    pos = pd.Series(np.arange(len(sess)), index=sess)
    allowed = sess[(pos + 1 + H + 5 < len(sess)).to_numpy()]      # holdout starts at index len(sess)
    tr = d[d.date.isin(allowed)]
    fit_d, val_d = inner_split(tr.date.unique(), H)
    a, b = tr[tr.date.isin(fit_d)], tr[tr.date.isin(val_d)]
    m = lgb.train(LGB_PARAMS, lgb.Dataset(a[FEATS].to_numpy(), a.y.to_numpy()), num_boost_round=1000,
                  valid_sets=[lgb.Dataset(b[FEATS].to_numpy(), b.y.to_numpy())],
                  callbacks=[lgb.early_stopping(50, verbose=False)])
    path = config.path("derived") / "final_model_c6_09.txt"
    m.save_model(str(path), num_iteration=m.best_iteration)
    meta = dict(features=FEATS, best_iteration=int(m.best_iteration), train_first=str(tr.date.min().date()),
                train_last=str(tr.date.max().date()), rows=int(len(tr)), params=LGB_PARAMS)
    (config.path("derived") / "final_model_c6_09.json").write_text(json.dumps(meta, indent=2, default=str))
    return meta


def wide_inputs(tickers, start, end):
    b = load_bars(start, end, columns=["ticker", "date", "ret_tr", "med_dollar_vol_60"], universe_only=False,
                  keep_quarantined=False)
    b = b[b.ticker.isin(set(tickers))]
    ret = b.pivot(index="date", columns="ticker", values="ret_tr")
    adv = b.pivot(index="date", columns="ticker", values="med_dollar_vol_60").reindex(ret.index)
    cost = pd.DataFrame(75.0, index=adv.index, columns=adv.columns)
    for bk in sorted(config.cfg()["costs_round_trip_bps"], key=lambda x: x["min_dollar_volume"]):
        cost = cost.mask(adv >= bk["min_dollar_volume"], bk["bps"])
    return ret, adv, cost


def metrics(name: str, r: pd.Series, nav: pd.Series, bench: pd.Series, extra: dict | None = None) -> dict:
    s = sharpe(r)
    yrs = len(r) / 252
    ex = nw_mean(r - bench.reindex(r.index), 5)
    out = dict(portfolio=name, ann_return=(nav.iloc[-1] / nav.iloc[0]) ** (1 / yrs) - 1, ann_vol=r.std() * np.sqrt(252),
               sharpe=s["sr"], sharpe_lo=s["lo"], sharpe_hi=s["hi"], max_dd=max_drawdown(nav),
               excess_vs_xiu_bps_day=ex.estimate * 1e4, excess_t=ex.t)
    out.update(extra or {})
    return out


def trial_sr_variance() -> float:
    srs = []
    reg = registry.load()
    for cid in reg[reg.p_value.notna()].id:
        try:
            s = series.load(cid)
        except Exception:
            continue
        if "net" in s and s.net.notna().sum() > 100 and s.net.std() > 0:
            srs.append(s.net.mean() / s.net.std())
    return float(np.var(srs)), len(srs)


def main() -> None:
    P = oos_predictions()
    ic = daily_ic(P, "pred", f"fwd_cc_{H}")
    reg = registry.load().set_index("id")
    ic_c609 = float(reg.loc["C6-09", "ic_mean"])
    assert abs(ic.mean() - ic_c609) < 1e-4, f"regenerated IC {ic.mean():.5f} != C6-09 {ic_c609:.5f}"
    meta = train_final()
    print("final model:", meta["train_first"], "..", meta["train_last"], meta["best_iteration"], "trees", flush=True)

    start, end = str(P.date.min().date()), config.date("insample_end")
    ret, adv, cost = wide_inputs(P.ticker.unique(), start, end)
    panel = pd.read_parquet(config.path("panel"), columns=["date", "mom_1", "bench_ret"])
    panel = panel[panel.date >= P.date.min()]
    xiu = panel.groupby("date").bench_ret.first().reindex(ret.index).fillna(0.0)
    ew = panel.groupby("date").mom_1.mean().reindex(ret.index).fillna(0.0)
    sims, rows = {}, []
    for cap in (1e6, 1e7, 1e8):
        s = simulate(P, ret, adv, cost, SimConfig(capital=cap))
        sims[f"long-only ${cap / 1e6:.0f}M"] = s
    sims["long/short $1M (research)"] = simulate(P, ret, adv, cost, SimConfig(capital=1e6, long_short=True))
    v, n_srs = trial_sr_variance()
    for name, s in sims.items():
        cap = s.nav.iloc[0] / (1 + s.ret.iloc[0])
        turnover = s.traded.sum() / s.nav.mean() / (len(s) / 252)
        d = deflated_sharpe(s.ret, N_TRIALS, v)
        d0 = deflated_sharpe(s.ret, N_TRIALS, 1.0 / len(s.ret.dropna()))   # null: trial SRs are pure noise
        rows.append(metrics(name, s.ret, s.nav, xiu, dict(turnover_per_year=turnover,
                                                          costs_pct_per_year=s.cost.sum() / s.nav.mean() / (len(s) / 252) * 100,
                                                          avg_invested=(s.long_exposure / s.nav).mean(),
                                                          deflated_sharpe=d["dsr"], deflated_sharpe_null=d0["dsr"])))
    xiu_nav = (1 + xiu).cumprod() * 1e6
    ew_nav = (1 + ew).cumprod() * 1e6
    rows.append(metrics("XIU buy-and-hold", xiu, xiu_nav, xiu))
    rows.append(metrics("EW universe (rebalanced daily, no costs)", ew, ew_nav, xiu))
    tab = pd.DataFrame(rows).set_index("portfolio")
    write_report(tab, sims, xiu_nav, ic, meta, v, n_srs)


def write_report(tab, sims, xiu_nav, ic, meta, v, n_srs) -> None:
    figs = config.path("reports") / "figs"
    figs.mkdir(parents=True, exist_ok=True)
    fig, (a1, a2) = plt.subplots(2, 1, figsize=(12, 7), sharex=True)
    for name, s in sims.items():
        a1.plot(s.index, s.nav / s.nav.iloc[0], label=name, lw=1)
    a1.plot(xiu_nav.index, xiu_nav / xiu_nav.iloc[0], label="XIU", color="black", lw=1.2)
    a1.set_ylabel("growth of $1"); a1.legend(fontsize=8); a1.set_title("C6-09 portfolios after costs vs XIU (in-sample OOS 2019-2025)")
    lo = sims["long-only $1M"]
    a2.plot(lo.index, (lo.nav / lo.nav.cummax() - 1) * 100, label="long-only $1M")
    a2.plot(xiu_nav.index, (xiu_nav / xiu_nav.cummax() - 1) * 100, label="XIU", color="black")
    a2.set_ylabel("drawdown, %"); a2.legend(fontsize=8)
    fig.tight_layout(); fig.savefig(figs / "07_portfolio.png", dpi=120); plt.close(fig)
    show = tab.copy()
    for c_ in ["ann_return", "ann_vol", "max_dd", "avg_invested"]:
        if c_ in show:
            show[c_] = (show[c_] * 100).round(1)
    show = show.round(2)
    lo = tab.loc["long-only $1M"]
    out = ["# 07 Unified model and portfolio simulation\n",
           "Generated by `python -m research.quant.src.phase7_portfolio`. Plan: `docs/PLAN.md` (Phase 7; holdout "
           "test C8-01 pre-registered there before these results).\n",
           "## Question\n\nWhat would the one pre-registered model (C6-09, LightGBM, 20-session target) have earned "
           "as a realistic portfolio, after costs, out of sample within the in-sample period (2019-2025)?\n",
           "## Method\n",
           f"- Predictions: C6-09's walk-forward out-of-sample predictions, regenerated with the Phase 6 code "
           f"(mean IC {ic.mean():.5f}, equal to the registry's C6-09).",
           "- Portfolio (`src/backtest/simulate.py`, tested): 4 tranches rebalanced every 20 sessions (offsets "
           "0/5/10/15), top 30 predictions equal weight, bought at the close of T+1; <= 5% per name; trades <= 2% of "
           "60-day median dollar volume; costs = bucket round trip + 5 bps per 1% of ADV; holdings drift.",
           "- Metrics (`src/eval/perf.py`): Sharpe CI (Lo 2002), max drawdown, excess vs XIU (Newey-West t), "
           f"deflated Sharpe with N = 128 trials and the variance of {n_srs} persisted trial Sharpe ratios "
           f"({v:.2e} per day^2; pre-registered). That spread is dominated by cost-heavy daily strategies with "
           "very negative Sharpes, which makes this bar extreme; `deflated_sharpe_null` (supplementary, not "
           "pre-registered) assumes the 128 trials were pure noise (variance 1/T).\n",
           "## Results\n",
           "Returns and drawdowns in %, `excess_vs_xiu_bps_day` per session, turnover = traded value / average NAV "
           "per year.\n",
           show.to_markdown() + "\n",
           "![portfolio](figs/07_portfolio.png)\n",
           f"Final model for Phase 8: trained on {meta['train_first']}..{meta['train_last']} ({meta['rows']:,} rows, "
           f"{meta['best_iteration']} trees), saved to `data/derived/final_model_c6_09.txt`. Not retrained after this.\n",
           "## What this does NOT show\n",
           "- These are walk-forward out-of-sample results inside the in-sample period; the model choice was made "
           "after seeing 2019-2025 (Phase 6), so they are optimistic. Only Phase 8's holdout is clean.",
           "- No borrow cost or availability for the long/short book; no taxes; dividends included via total returns.",
           "- Capacity rows use the same cost model; real impact at $100M would be larger.\n",
           "## Verdict\n",
           f"Long-only $1M: {lo.ann_return * 100:.1f}%/yr vs XIU {tab.loc['XIU buy-and-hold', 'ann_return'] * 100:.1f}%/yr, "
           f"excess {lo.excess_vs_xiu_bps_day:.2f} bps/day (t={lo.excess_t:.2f}), Sharpe {lo.sharpe:.2f} "
           f"[{lo.sharpe_lo:.2f}, {lo.sharpe_hi:.2f}], deflated Sharpe {lo.deflated_sharpe:.2f} "
           f"(null version {lo.deflated_sharpe_null:.2f}). "
           "Phase 8 runs C8-01 once on the holdout with the pre-registered criteria.\n",
           "## Registry delta\n\n0 tests (C8-01 registered for Phase 8); cumulative 128 tested + 1 registered.\n"]
    (config.path("reports") / "07_portfolio.md").write_text("\n".join(out))
    print("wrote 07_portfolio.md")


if __name__ == "__main__":
    main()
