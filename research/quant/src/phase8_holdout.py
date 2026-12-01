"""
Phase 8: the one-shot holdout for C8-01 (pre-registered in docs/PLAN.md before Phase 7's results).
Runs ONCE. The frozen final model is loaded, never refitted; features are built with the same
code as in-sample; the decision rule is the pre-registered one. Re-running this script only
reproduces the same numbers (everything is deterministic); it must not be used to try variants.

Usage: python -m research.quant.src.phase8_holdout   -> reports/08_holdout.md, registry C8-01
"""
from __future__ import annotations

import hashlib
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
from research.quant.src.data.panel import build_range
from research.quant.src.eval import registry
from research.quant.src.eval.perf import deflated_sharpe, max_drawdown, sharpe
from research.quant.src.eval.stats import nw_mean
from research.quant.src.models.features import make_features, residual_signals
from research.quant.src.regimes.hmm import causal_regimes, market_features, standardize_expanding

H = 20
WARMUP_FROM = "2025-10-01"      # rows before the holdout feed mkt_ret_20 only; never evaluated
GRID_FROM = "2024-01-01"        # residual-model history (windows <= 252 sessions)


def main() -> None:
    cfg = config.cfg()
    h0, h1 = config.date("holdout_start"), config.date("holdout_end")
    model_path = config.path("derived") / "final_model_c6_09.txt"
    meta = json.loads((config.path("derived") / "final_model_c6_09.json").read_text())
    sha = hashlib.sha256(model_path.read_bytes()).hexdigest()
    model = lgb.Booster(model_file=str(model_path))
    feats = meta["features"]

    # features: identical code paths to in-sample, guard lifted on purpose (Phase 8)
    panel = build_range(cfg["dates"]["lookback_start"], WARMUP_FROM, h1, allow_holdout=True)
    resid = residual_signals(panel, i0=pd.Timestamp(WARMUP_FROM), i1=h1, grid_start=GRID_FROM,
                             allow_holdout=True, cache_name="resid_signals_holdout.parquet")
    u = load_bars(cfg["dates"]["lookback_start"], h1, columns=["ticker", "date", "ret_tr"], allow_holdout=True)
    stock_ret = u.pivot(index="date", columns="ticker", values="ret_tr")
    x = load_bars(cfg["dates"]["lookback_start"], h1, columns=["ticker", "date", "ret_tr"], universe_only=False,
                  allow_holdout=True)
    xiu_all = x[x.ticker == cfg["benchmark"]].set_index("date").ret_tr.reindex(stock_ret.index)
    Z = standardize_expanding(market_features(xiu_all, stock_ret))
    reg = causal_regimes(Z, first_fit="2016-12-01", only_from=str(h0.date()))
    F = make_features(panel, resid, reg)
    F = F[(F.date >= h0) & (F.date <= h1)].reset_index(drop=True)
    F["pred"] = model.predict(F[feats].to_numpy())

    # criterion 1: rank IC with fwd_cc_20 (labels inside the holdout only)
    ic = daily_ic(F, "pred", f"fwd_cc_{H}")
    r_ic = nw_mean(ic, 25)

    # criterion 2: long-only portfolio (Phase 7 rules) vs XIU, after costs, total return
    b = load_bars(str(h0.date()), h1, columns=["ticker", "date", "ret_tr", "med_dollar_vol_60"], universe_only=False,
                  allow_holdout=True)
    xiu = b[b.ticker == cfg["benchmark"]].set_index("date").ret_tr.fillna(0.0)
    b = b[b.ticker.isin(set(F.ticker))]
    ret = b.pivot(index="date", columns="ticker", values="ret_tr")
    adv = b.pivot(index="date", columns="ticker", values="med_dollar_vol_60").reindex(ret.index)
    cost = pd.DataFrame(75.0, index=adv.index, columns=adv.columns)
    for bk in sorted(cfg["costs_round_trip_bps"], key=lambda z: z["min_dollar_volume"]):
        cost = cost.mask(adv >= bk["min_dollar_volume"], bk["bps"])
    sim = simulate(F[["date", "ticker", "pred"]], ret, adv, cost, SimConfig(capital=1e6))
    xiu = xiu.reindex(sim.index).fillna(0.0)
    # saved for transparency (diagnostics only; the decision below uses nothing else)
    F.merge(panel[["date", "ticker", "vol_20", "mom_252"]].rename(columns={"vol_20": "vol_20_raw", "mom_252": "mom_252_raw"}),
            on=["date", "ticker"], how="left")[["date", "ticker", "pred", "fwd_cc_20", "vol_20_raw", "mom_252_raw"]] \
        .to_parquet(config.path("derived") / "holdout_predictions.parquet", index=False)
    sim.to_parquet(config.path("derived") / "holdout_simulation.parquet")
    port_tr = sim.nav.iloc[-1] / 1e6 - 1
    xiu_tr = float((1 + xiu).prod() - 1)
    c1 = bool(r_ic.estimate > 0 and r_ic.t >= 2.0)
    c2 = bool(port_tr > xiu_tr)
    success = c1 and c2
    s, sx = sharpe(sim.ret), sharpe(xiu)
    dsr0 = deflated_sharpe(sim.ret, 129, 1.0 / len(sim.ret))
    res = dict(ic=r_ic.estimate, ic_t=r_ic.t, ic_lo=r_ic.ci_low, ic_hi=r_ic.ci_high, ic_days=r_ic.n, port_tr=port_tr,
               xiu_tr=xiu_tr, sharpe=s["sr"], sharpe_lo=s["lo"], sharpe_hi=s["hi"], xiu_sharpe=sx["sr"],
               max_dd=max_drawdown(sim.nav), xiu_dd=max_drawdown((1 + xiu).cumprod()),
               turnover=sim.traded.sum() / sim.nav.mean(), costs=sim.cost.sum() / sim.nav.mean(),
               invested=(sim.long_exposure / sim.nav).mean(), dsr_null=dsr0["dsr"], c1=c1, c2=c2, success=success,
               rows=len(F), names=F.ticker.nunique(), sessions=F.date.nunique())
    registry.record("C8-01", n_obs=r_ic.n, stat=f"{r_ic.estimate:.6f}", t_stat=f"{r_ic.t:.3f}", p_value=f"{r_ic.p:.6g}",
                    ic_mean=f"{r_ic.estimate:.5f}", result=("holdout_pass" if success else "holdout_fail"),
                    notes=(f"HOLDOUT {h0.date()}..{h1.date()}; IC {r_ic.estimate:.4f} (t={r_ic.t:.2f}) -> criterion1 "
                           f"{'met' if c1 else 'NOT met'}; long-only total return {port_tr * 100:.1f}% vs XIU "
                           f"{xiu_tr * 100:.1f}% -> criterion2 {'met' if c2 else 'NOT met'}; model sha256 {sha[:16]}"))
    write_report(res, sim, xiu, ic, meta, sha)


def write_report(res, sim, xiu, ic, meta, sha) -> None:
    figs = config.path("reports") / "figs"
    figs.mkdir(parents=True, exist_ok=True)
    fig, (a1, a2) = plt.subplots(2, 1, figsize=(12, 6.5), sharex=True)
    a1.plot(sim.index, sim.nav / 1e6, label="C8-01 long-only (after costs)")
    a1.plot(xiu.index, (1 + xiu).cumprod(), label="XIU", color="black")
    a1.set_ylabel("growth of $1"); a1.legend(); a1.set_title("Holdout 2025-12-01..2026-11-30 (one shot)")
    a2.bar(ic.index, ic, width=1.0, color="#4C72B0"); a2.axhline(0, color="black", lw=0.8)
    a2.set_ylabel("daily rank IC vs fwd 20d")
    fig.tight_layout(); fig.savefig(figs / "08_holdout.png", dpi=120); plt.close(fig)
    monthly = pd.DataFrame({"portfolio_%": (1 + sim.ret).groupby(sim.index.to_period("M")).prod().sub(1).mul(100),
                            "XIU_%": (1 + xiu).groupby(xiu.index.to_period("M")).prod().sub(1).mul(100)}).round(2)
    out = ["# 08 Holdout (one shot)\n",
           "Generated by `python -m research.quant.src.phase8_holdout`. Hypothesis C8-01 and its success rule were "
           "pre-registered in `docs/PLAN.md` before Phase 7's results; nothing was tuned afterwards.\n",
           "## Question\n\nDoes the frozen C6-09 model (LightGBM, 20-session target) still rank Canadian stocks, and does "
           "its long-only portfolio beat XIU after costs, on data never used before (2025-12-01..2026-11-30)?\n",
           "## Method\n",
           f"- Model: `data/derived/final_model_c6_09.txt` (sha256 {sha}), trained {meta['train_first']}..{meta['train_last']}, "
           f"{meta['best_iteration']} trees; loaded, never refitted.",
           "- Features built with the in-sample code (panel, residual signals, causal regimes; the refactor reproduced "
           "the in-sample panel and features exactly); labels use holdout data only.",
           "- Portfolio: Phase 7 rules, $1M, after bucket costs and slippage; XIU total return over the same sessions.",
           "- Success = (1) mean daily rank IC > 0 with Newey-West t >= 2 (25 lags) AND (2) portfolio total return > XIU's.\n",
           "## Results\n",
           f"- Universe in the holdout: {res['names']} names, {res['sessions']} sessions, {res['rows']:,} rows; IC measured on "
           f"{res['ic_days']} days with a known 20-session label.",
           f"- **Criterion 1, rank IC:** {res['ic']:.4f} (95% CI {res['ic_lo']:.4f}..{res['ic_hi']:.4f}, t = {res['ic_t']:.2f}) -> "
           f"**{'met' if res['c1'] else 'NOT met'}**.",
           f"- **Criterion 2, portfolio vs XIU:** {res['port_tr'] * 100:.1f}% vs {res['xiu_tr'] * 100:.1f}% total return -> "
           f"**{'met' if res['c2'] else 'NOT met'}**.",
           f"- Portfolio Sharpe {res['sharpe']:.2f} [{res['sharpe_lo']:.2f}, {res['sharpe_hi']:.2f}] vs XIU {res['xiu_sharpe']:.2f}; "
           f"max drawdown {res['max_dd'] * 100:.1f}% vs XIU {res['xiu_dd'] * 100:.1f}%; turnover {res['turnover']:.1f}x, "
           f"costs {res['costs'] * 100:.2f}% of NAV, average invested {res['invested'] * 100:.0f}%; deflated Sharpe (null) "
           f"{res['dsr_null']:.2f} (not a criterion).\n",
           monthly.to_markdown() + "\n",
           "![holdout](figs/08_holdout.png)\n",
           "## What this does NOT show\n",
           "- One year, one model: a single holdout has low power; passing would not prove an edge, failing does not "
           "prove there is none, but it is the only clean test this program had.",
           "- The holdout is now spent: any later idea needs new data (e.g. forward paper trading from 2026-12).\n",
           "## Verdict\n",
           f"**C8-01 {'PASSES' if res['success'] else 'FAILS'}** the pre-registered holdout test.\n",
           "## Registry delta\n\nC8-01 tested (registered in Phase 7); cumulative 129.\n"]
    (config.path("reports") / "08_holdout.md").write_text("\n".join(out))
    print(f"wrote 08_holdout.md; C8-01 {'PASS' if res['success'] else 'FAIL'}; IC {res['ic']:.4f} t {res['ic_t']:.2f}; "
          f"portfolio {res['port_tr'] * 100:.1f}% vs XIU {res['xiu_tr'] * 100:.1f}%")


if __name__ == "__main__":
    main()
