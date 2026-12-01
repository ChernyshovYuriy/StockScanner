"""Phase 9: many weak signals, combined and traded cost-aware (pre-registered in docs/PLAN.md).

The 8 Phase 4 reversal signals are ranked per session and combined with walk-forward IC weights
(trailing 252 signal dates whose fwd_cc_1 label is complete, i.e. dates <= T-2). The composite S(T)
drives decile long/short books traded at close T+1, with no-trade bands:
  C9-01 control (enter/exit at the decile edge = full reset), C9-02 exit at 30%, C9-03 exit at the
  median, C9-04 the long leg of C9-03 minus the benchmark.

Usage: [QUANT_MARKET=us] python -m research.quant.src.phase9_combine -> reports/09_combine.md, registry
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from research.quant.src import config
from research.quant.src.backtest.deciles import daily_ic
from research.quant.src.data.panel import load_grid
from research.quant.src.eval import registry, series
from research.quant.src.eval.stats import bh_fdr, nw_mean
from research.quant.src.models.features import rank_normalize, residual_signals
from research.quant.src.signals.residuals import reversal_signal

PHASE = 9
SIGNALS = ["M0_L1", "M0_L5", "M1_L1", "M1_L5", "M2_L1", "M2_L5", "M3_L1", "M3_L5"]
IC_WINDOW, IC_LAG = 252, 2          # trailing signal dates; labels of date T-2 are complete at close T
ENTRY = 0.10                         # enter the top / bottom 10%
VARIANTS = {"C9-01": 0.90, "C9-02": 0.70, "C9-03": 0.50}   # long exit threshold (percentile)
LEG_CAPITAL = 1_000_000.0
SLIP_BPS_PER_PCT_ADV = float(config.cfg()["slippage_bps_per_pct_adv"])
BORROW_PER_DAY = 0.01 / 252
LIQUID_DV = float(config.mkt()["liquid_sub_dv"])
EVAL_START = pd.Timestamp("2018-01-02")
HALF_SPLIT = pd.Timestamp("2022-01-01")
Q_FDR, T_MIN, YEARS_MIN, T_LIQ = 0.10, 3.0, 6, 2.0
BENCH = config.cfg()["benchmark"]
MKT = config.market()
BENCH_NAME = BENCH.split(".")[0]

CANDS = [
    dict(id="C9-01", description="Combined reversal (8 signals, walk-forward IC weights), decile L/S reset each session (control)"),
    dict(id="C9-02", description="Combined reversal, L/S with no-trade band: enter top/bottom 10%, exit outside top/bottom 30%"),
    dict(id="C9-03", description="Combined reversal, L/S with wide band: enter top/bottom 10%, exit past the median"),
    dict(id="C9-04", description=f"Combined reversal, long-only leg of C9-03 minus {BENCH_NAME}"),
]
PARAMS = ("signals=M0..M3 x L1/L5; IC weights trailing 252 dates lag 2 vs fwd_cc_1; trade close T+1; "
          "$1M/leg; half round-trip bucket cost + 5bps per 1% ADV; borrow 1%/yr")


def cost_rt(dv: np.ndarray) -> np.ndarray:
    out = np.full(dv.shape, 75.0)
    for b in sorted(config.cfg()["costs_round_trip_bps"], key=lambda b: b["min_dollar_volume"]):
        out = np.where(dv >= b["min_dollar_volume"], b["bps"], out)
    return out


def build_inputs(panel: pd.DataFrame, i0, i1, grid_start, allow_holdout=False, cache_name="resid_signals.parquet"):
    """Composite S (wide), universe mask, grid frames. Everything at T uses data up to close T."""
    stocks = sorted(panel.ticker.unique())
    w = load_grid(grid_start, i1, stocks + [BENCH], allow_holdout=allow_holdout)
    r = w["ret_tr"][stocks]
    m0 = {f"M0_L{L}": reversal_signal(r, L).loc[i0:i1].stack() for L in (1, 5)}
    m0 = pd.DataFrame(m0)
    m0.index.names = ["date", "ticker"]
    res = residual_signals(panel, i0=i0, i1=i1, grid_start=grid_start, allow_holdout=allow_holdout,
                           cache_name=cache_name)
    p = panel[["date", "ticker", "fwd_cc_1", "dollar_vol_60"]].merge(m0.reset_index(), on=["date", "ticker"], how="left")
    p = p.merge(res, on=["date", "ticker"], how="left")
    ranks = rank_normalize(p, SIGNALS)
    p[[f"r_{s}" for s in SIGNALS]] = ranks[SIGNALS].to_numpy()
    ic = pd.DataFrame({s: daily_ic(p, f"r_{s}", "fwd_cc_1") for s in SIGNALS}).sort_index()
    ic = ic.reindex(sorted(p.date.unique()))
    b = ic.shift(IC_LAG).rolling(IC_WINDOW, min_periods=IC_WINDOW).mean()
    bw = b.reindex(p.date).to_numpy()
    p["S"] = np.nansum(bw * p[[f"r_{s}" for s in SIGNALS]].to_numpy(), axis=1)
    p.loc[np.isnan(bw).all(axis=1), "S"] = np.nan
    S = p.pivot(index="date", columns="ticker", values="S")
    return p, S, ic, b, w, stocks


def simulate(S: pd.DataFrame, univ: pd.DataFrame, w: dict, stocks, exit_thr: float, start, end) -> pd.DataFrame:
    """Daily P&L per $1 of capital per leg. Decision on S(T) among univ(T) names; trade at close T+1."""
    dates = S.loc[start:end].index
    cols = list(stocks)
    R = w["ret_tr"][cols].reindex(dates).to_numpy()
    C = w["close"][cols].reindex(dates).to_numpy()
    DV = w["med_dollar_vol_60"][cols].reindex(dates).to_numpy()
    Sv = S.reindex(index=dates, columns=cols).to_numpy()
    Uv = univ.reindex(index=dates, columns=cols).fillna(False).to_numpy(dtype=bool)
    n = len(cols)
    wl, ws = np.zeros(n), np.zeros(n)
    longs, shorts = np.zeros(n, bool), np.zeros(n, bool)
    rows = []
    for j in range(1, len(dates)):
        r = np.nan_to_num(R[j])
        gl, gs = float(wl @ r), float(ws @ r)                 # P&L of positions held into day j
        wl_d, ws_d = wl * (1 + r), ws * (1 + r)
        # decision at close of day j-1 -> trades at close of day j
        s, u = Sv[j - 1], Uv[j - 1] & ~np.isnan(Sv[j - 1])
        tradable = ~np.isnan(C[j])
        if u.sum() >= 30:
            pct = np.full(n, np.nan)
            ranks = pd.Series(s[u]).rank(pct=True).to_numpy()
            pct[u] = ranks
            keep_l = longs & u & (pct > exit_thr)
            keep_s = shorts & u & (pct <= 1 - exit_thr)
            new_l = keep_l | (u & (pct > 1 - ENTRY) & (longs | tradable))
            new_s = keep_s | (u & (pct <= ENTRY) & (shorts | tradable))
            # a name that cannot trade today keeps its old state (it is sold at its last close only
            # when it stops trading for good: no bar today and not in the universe)
            stuck = ~tradable & (longs | shorts) & u
            new_l = np.where(stuck, longs, new_l)
            new_s = np.where(stuck, shorts, new_s)
            longs, shorts = new_l, new_s & ~new_l
        else:
            longs = longs & tradable
            shorts = shorts & tradable
        tl = np.where(longs, 1.0 / max(longs.sum(), 1), 0.0)
        ts = np.where(shorts, -1.0 / max(shorts.sum(), 1), 0.0)
        dvj = np.nan_to_num(DV[j], nan=0.0)
        one_way = cost_rt(dvj) / 2                              # bps per unit traded
        trl, trs = np.abs(tl - wl_d), np.abs(ts - ws_d)
        slip_l = SLIP_BPS_PER_PCT_ADV * np.where(dvj > 0, trl * LEG_CAPITAL / np.maximum(dvj, 1.0) * 100, 0.0)
        slip_s = SLIP_BPS_PER_PCT_ADV * np.where(dvj > 0, trs * LEG_CAPITAL / np.maximum(dvj, 1.0) * 100, 0.0)
        cl = float((trl * (one_way + slip_l)).sum()) / 1e4
        cs = float((trs * (one_way + slip_s)).sum()) / 1e4
        borrow = float(-ws_d.sum()) * BORROW_PER_DAY
        rows.append((dates[j], gl, gs, cl, cs, borrow, trl.sum() + trs.sum(), int(longs.sum()), int(shorts.sum())))
        wl, ws = tl, ts
    out = pd.DataFrame(rows, columns=["date", "gross_long", "gross_short", "cost_long", "cost_short", "borrow",
                                      "turnover", "n_long", "n_short"]).set_index("date")
    out["net_long"] = out.gross_long - out.cost_long
    out["gross_ls"] = out.gross_long + out.gross_short
    out["net_ls"] = out.gross_ls - out.cost_long - out.cost_short - out.borrow
    return out[out.n_long.cumsum() > 0]          # from the first session with positions


def yearly_halves(x: pd.Series):
    x = x.dropna()
    return x.groupby(x.index.year).mean(), x[x.index < HALF_SPLIT].mean(), x[x.index >= HALF_SPLIT].mean()


def judge(est, t, p_bh, reject, yearly, h1, h2, t_liq, sign_liq):
    sgn = np.sign(est)
    ys = int((np.sign(yearly) == sgn).sum())
    fails = []
    if not reject:
        fails.append(f"BH q={Q_FDR} not met (p_bh={p_bh:.3f})")
    if not abs(t) >= T_MIN:
        fails.append(f"|t|={abs(t):.2f} < {T_MIN}")
    if ys < YEARS_MIN:
        fails.append(f"same sign {ys}/{len(yearly)} years")
    if not (np.sign(h1) == sgn and np.sign(h2) == sgn):
        fails.append("halves disagree")
    if not (sign_liq == sgn and abs(t_liq) >= T_LIQ):
        fails.append(f"liquid t={t_liq:.2f}")
    if not est > 0:
        fails.append(f"net {est * 1e4:.2f} bps/day <= 0")
    return ("promoted" if not fails else "rejected"), fails, ys, len(yearly)


def main() -> None:
    c = config.cfg()
    i0, i1 = config.date("insample_start"), config.date("insample_end")
    registry.register([dict(id=cd["id"], phase=PHASE, family="combine:reversal_banded", description=cd["description"],
                            parameters=PARAMS) for cd in CANDS])
    print("loading panel...", flush=True)
    panel = pd.read_parquet(config.path("panel"), columns=["date", "ticker", "fwd_cc_1", "dollar_vol_60"])
    p, S, ic, b, w, stocks = build_inputs(panel, i0, i1, c["dates"]["lookback_start"])
    univ = p.assign(u=True).pivot(index="date", columns="ticker", values="u").fillna(False).astype(bool)
    univ_liq = p.assign(u=p.dollar_vol_60 >= LIQUID_DV).pivot(index="date", columns="ticker", values="u").fillna(False).astype(bool)
    bench = w["ret_tr"][BENCH]
    sims, sims_liq = {}, {}
    for cid, thr in VARIANTS.items():
        print(f"simulating {cid} (exit {thr})...", flush=True)
        sims[cid] = simulate(S, univ, w, stocks, thr, EVAL_START - pd.Timedelta(days=7), i1).loc[EVAL_START:]
        sims_liq[cid] = simulate(S, univ_liq, w, stocks, thr, EVAL_START - pd.Timedelta(days=7), i1).loc[EVAL_START:]
    stat = {cid: sims[cid].net_ls for cid in VARIANTS}
    stat_liq = {cid: sims_liq[cid].net_ls for cid in VARIANTS}
    stat["C9-04"] = sims["C9-03"].net_long - bench.reindex(sims["C9-03"].index).fillna(0)
    stat_liq["C9-04"] = sims_liq["C9-03"].net_long - bench.reindex(sims_liq["C9-03"].index).fillna(0)

    res = {cid: nw_mean(x, 5) for cid, x in stat.items()}
    reg = registry.load()
    prior = reg[(reg.phase.astype(str) != str(PHASE)) & reg.p_value.notna()].set_index("id").p_value.astype(float)
    allp = pd.concat([prior, pd.Series({k: v.p for k, v in res.items()})])
    bh = bh_fdr(allp, Q_FDR)
    rows = []
    for cd in CANDS:
        cid = cd["id"]
        x, r_ = stat[cid], res[cid]
        rl = nw_mean(stat_liq[cid], 5)
        yearly, h1, h2 = yearly_halves(x)
        v, fails, ys, ny = judge(r_.estimate, r_.t, bh.p_bh[cid], bool(bh.reject[cid]), yearly, h1, h2, rl.t, np.sign(rl.estimate))
        sim = sims["C9-03" if cid == "C9-04" else cid]
        gross = (sim.gross_long - bench.reindex(sim.index).fillna(0)) if cid == "C9-04" else sim.gross_ls
        costs = sim.cost_long if cid == "C9-04" else (sim.cost_long + sim.cost_short + sim.borrow)
        turn = (sim.turnover / 2) if cid != "C9-04" else np.nan
        series.save(cid, x, stat_liq[cid], net=x, lags=5)
        notes = (f"mean daily net (L/S per $ per leg{'; long minus ' + BENCH_NAME if cid == 'C9-04' else ''}); "
                 f"ci=[{r_.ci_low * 1e4:.2f},{r_.ci_high * 1e4:.2f}]bps; p_bh={bh.p_bh[cid]:.3f}; years_same={ys}/{ny}; "
                 f"t_liquid={rl.t:.2f}; gross/costs={gross.mean() * 1e4:.2f}/{costs.mean() * 1e4:.2f}bps/day"
                 + ("; " + "; ".join(fails) if fails else ""))
        registry.record(cid, n_obs=r_.n, stat=f"{r_.estimate:.6f}", t_stat=f"{r_.t:.3f}", p_value=f"{r_.p:.6g}",
                        result=v, notes=notes)
        rows.append(dict(id=cid, net_bps=r_.estimate * 1e4, ci=f"[{r_.ci_low * 1e4:.2f}, {r_.ci_high * 1e4:.2f}]",
                         t=r_.t, p_bh=bh.p_bh[cid], years=f"{ys}/{ny}", t_liq=rl.t, gross_bps=gross.mean() * 1e4,
                         cost_bps=costs.mean() * 1e4, turnover=turn.mean() if cid != "C9-04" else np.nan,
                         names_long=sim.n_long.mean(), names_short=sim.n_short.mean() if cid != "C9-04" else np.nan,
                         verdict=v, why="; ".join(fails)))
    tab = pd.DataFrame(rows).set_index("id")
    write_report(tab, ic, b, sims, stat, bench, len(allp))
    print(tab.to_string())


def write_report(tab, ic, b, sims, stat, bench, n_reg) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    figs = config.path("reports") / "figs"
    figs.mkdir(parents=True, exist_ok=True)
    fig, ax = plt.subplots(1, 2, figsize=(13, 4.5))
    for cid, x in stat.items():
        ax[0].plot(x.cumsum().index, x.cumsum() * 100, label=cid)
    ax[0].axhline(0, color="grey", lw=0.6); ax[0].set_title("Cumulative daily net return (%, simple sum)"); ax[0].legend()
    for s in b.columns:
        ax[1].plot(b.index, b[s], label=s, lw=0.8)
    ax[1].axhline(0, color="grey", lw=0.6); ax[1].set_title("Walk-forward IC weights"); ax[1].legend(fontsize=7, ncol=2)
    fig.tight_layout(); fig.savefig(figs / "09_combine.png", dpi=120); plt.close(fig)
    ic_tab = pd.DataFrame({"mean_ic": ic.loc[EVAL_START:].mean(), "t": ic.loc[EVAL_START:].mean() / ic.loc[EVAL_START:].std() * np.sqrt(ic.loc[EVAL_START:].count())})
    composite_ic = None
    W = []
    W.append(f"# 09 Combined weak signals, traded cost-aware ({'US' if MKT == 'us' else 'Canada'})\n")
    W.append(f"Generated by `QUANT_MARKET={MKT} python -m research.quant.src.phase9_combine`. Pre-registered in "
             "`docs/PLAN.md` (Phase 9) before any code or result.\n")
    W.append("## Question\n\nPhase 4's reversal signals had small gross edges that daily full turnover ate. Does combining "
             "the 8 signals with walk-forward IC weights, and trading with no-trade bands, leave a positive net "
             "return that clears the pre-registered bar?\n")
    W.append("## Method\n")
    W.append(f"- Signals: reversal of M0 raw, M1 market, M2 market+sector ETF, M3 PCA-5 residuals, L = 1 and 5 "
             "(Phase 4 code). Ranked per session; weights = trailing 252-date mean rank IC vs fwd_cc_1, using signal "
             "dates <= T-2 only (labels complete).")
    W.append("- Decision at close T, trade at close T+1. Equal weight within each leg, $1M per leg, resized daily. "
             "Costs: half the round-trip bucket cost + 5 bps per 1% of ADV; borrow 1%/yr on shorts.")
    W.append("- C9-01 resets the deciles daily; C9-02 exits outside the top/bottom 30%; C9-03 exits past the median; "
             f"C9-04 = long leg of C9-03 minus {BENCH_NAME}.")
    W.append(f"- Evaluation {EVAL_START.date()}..{config.date('insample_end').date()}. Promotion: BH q={Q_FDR} over "
             f"the market's registry ({n_reg} tested), Newey-West |t| >= {T_MIN}, same sign >= {YEARS_MIN} years and "
             f"both halves (split {HALF_SPLIT.date()}), liquid sub-universe (>= ${LIQUID_DV / 1e6:.0f}M) same sign "
             f"|t| >= {T_LIQ}, net > 0.\n")
    W.append("## Results\n")
    W.append("Per-signal mean daily rank IC vs fwd_cc_1 over the evaluation period:\n")
    W.append(ic_tab.round(4).to_markdown() + "\n")
    W.append("`net_bps`/`gross_bps`/`cost_bps` = per session, per $ of one leg's capital; `turnover` = average "
             "one-way share of a leg traded per session.\n")
    W.append(tab.round(3).to_markdown() + "\n")
    W.append("![combine](figs/09_combine.png)\n")
    prom = tab[tab.verdict == "promoted"]
    W.append("## Verdict\n")
    W.append(("Promoted: " + ", ".join(prom.index) + ". The pre-registered holdout rule applies.")
             if len(prom) else "Nothing passes the pre-registered bar.")
    (config.path("reports") / "09_combine.md").write_text("\n".join(W) + "\n")


if __name__ == "__main__":
    main()
