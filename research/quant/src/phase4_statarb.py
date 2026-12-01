"""
Phase 4: cross-sectional statistical arbitrage. Plan: docs/PLAN.md (Phase 4). Candidates are
registered before anything is computed; parameters are the plan's, not tuned here.

Usage: python -m research.quant.src.phase4_statarb   -> reports/04_statarb.md, figs, registry
"""
from __future__ import annotations

from typing import Dict, List

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from research.quant.src import config
from research.quant.src.backtest.deciles import daily_ic, holding_portfolio, intraday_portfolio
from research.quant.src.data.panel import load_grid
from research.quant.src.eval import registry, series
from research.quant.src.eval.stats import bh_fdr, nw_mean
from research.quant.src.signals.pairs import form_pairs, trade_month
from research.quant.src.signals.residuals import (market_residual, nearest_etf, pca_residual, reversal_signal,
                                                  sector_factor, two_factor_residual)

PHASE = "4"
ETFS = ["XEG.TO", "XFN.TO", "XGD.TO", "XMA.TO", "XRE.TO", "XIT.TO", "XUT.TO", "XST.TO", "ZIN.TO", "PPLN.TO", "ZJG.TO"]
LIQUID_DV = 5_000_000
Q_FDR, T_MIN, YEARS_MIN, T_LIQ = 0.10, 3.0, 6, 2.0
HALF_SPLIT = pd.Timestamp("2021-06-01")
MODELS = [("M0", "raw return"), ("M1", "market residual"), ("M2", "market+sector residual"), ("M3", "PCA-5 residual")]
LOOKBACKS = [1, 5]
OUTCOMES = [("fwd_oc_1", "open T+1 -> close T+1", 1, 5), ("fwd_cc_1", "close T+1 -> T+2", 1, 5),
            ("fwd_cc_5", "close T+1 -> T+6", 5, 10)]

CANDS: List[dict] = []
_i = 1
for mid, mtext in MODELS:
    for L in LOOKBACKS:
        for out, otext, h, lags in OUTCOMES:
            CANDS.append(dict(id=f"C4-{_i:02d}", model=mid, L=L, outcome=out, h=h, lags=lags,
                              family=f"statarb:reversal:{mid}",
                              description=f"{L}-day {mtext} reversal -> {otext} (rank IC; decile L/S)",
                              parameters=f"model={mid}; L={L}; outcome={out}; vol_window=60"))
            _i += 1
CANDS += [dict(id="C4-25", model="pairs", coint=False, family="statarb:pairs",
               description="Pairs, distance method: 20 closest same-sector pairs, open at 2 std, close at mean",
               parameters="formation=252; n=20; entry=2sd; liquid>=$5M; same sector ETF"),
          dict(id="C4-26", model="pairs", coint=True, family="statarb:pairs",
               description="Pairs, distance + Engle-Granger p<0.05: 20 closest cointegrated same-sector pairs",
               parameters="formation=252; n=20; entry=2sd; coint p<0.05; liquid>=$5M")]
assert len(CANDS) == 26


def cost_wide(dv: pd.DataFrame) -> pd.DataFrame:
    out = pd.DataFrame(np.nan, index=dv.index, columns=dv.columns)
    for b in sorted(config.cfg()["costs_round_trip_bps"], key=lambda b: b["min_dollar_volume"]):
        out = out.mask(dv >= b["min_dollar_volume"], b["bps"])
    return out.fillna(75.0)


def yearly_halves(x: pd.Series):
    x = x.dropna()
    return x.groupby(x.index.year).mean(), x[x.index < HALF_SPLIT].mean(), x[x.index >= HALF_SPLIT].mean()


def judge(est, t, p_bh, reject, yearly, h1, h2, t_liq, sign_liq, net_ls):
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
    if not net_ls > 0:
        fails.append(f"L/S after costs {net_ls * 1e4:.1f} bps/day")
    return ("promoted" if not fails else "rejected"), fails, ys, len(yearly)


def main() -> None:
    registry.register([{k: c[k] for k in ("id", "family", "description", "parameters")} | {"phase": PHASE}
                       for c in CANDS])
    c = config.cfg()
    i0, i1 = config.date("insample_start"), config.date("insample_end")
    panel = pd.read_parquet(config.path("panel"), columns=["date", "ticker", "fwd_oc_1", "fwd_cc_1", "fwd_cc_5",
                                                           "fwd_open_copied", "cost_bps", "dollar_vol_60"])
    assert panel.date.max() <= i1
    stocks = sorted(panel.ticker.unique())
    w = load_grid(c["dates"]["lookback_start"], i1, stocks + ETFS + [c["benchmark"]])
    r = w["ret_tr"][stocks]
    members = w["in_universe"].reindex(columns=stocks).fillna(False)
    m = r.where(members).mean(axis=1)
    etf = w["ret_tr"][ETFS]
    print("residuals...", flush=True)
    assign = nearest_etf(r, etf)
    resid = {"M0": r, "M1": market_residual(r, m),
             "M2": two_factor_residual(r, m, sector_factor(etf, m, assign)),
             "M3": pca_residual(r, members, k=5)}
    sig = {}
    for mid, e in resid.items():
        for L in LOOKBACKS:
            s = reversal_signal(e, L).loc[i0:i1].stack()
            s.index.names = ["date", "ticker"]
            sig[f"{mid}_L{L}"] = s
    S = pd.DataFrame(sig).reset_index()
    D = panel.merge(S, on=["date", "ticker"], how="left")
    # PIPELINE CHECK (not a candidate, not tradable): the same signals against the return from
    # the close of T to the close of T+1, which the T+1 execution rule excludes. A clear positive
    # IC here shows the signals are built right and the reversal happens before it can be traded.
    nxt = r.shift(-1).loc[i0:i1].stack()
    nxt.index.names = ["date", "ticker"]
    D = D.merge(nxt.rename("ret_T_to_T1").reset_index(), on=["date", "ticker"], how="left")
    check = {}
    for mid, _ in MODELS:
        for L in LOOKBACKS:
            check[f"{mid}_L{L}"] = nw_mean(daily_ic(D, f"{mid}_L{L}", "ret_T_to_T1"), 5)
    print("evaluating...", flush=True)

    results: Dict[str, dict] = {}
    curves = {}
    for cd in CANDS[:24]:
        col = f"{cd['model']}_L{cd['L']}"
        y = cd["outcome"]
        d = D if y != "fwd_oc_1" else D[D.fwd_open_copied != 1]
        ic = daily_ic(d, col, y)
        ic_liq = daily_ic(d[d.dollar_vol_60 >= LIQUID_DV], col, y)
        port = intraday_portfolio(d, col, y) if y == "fwd_oc_1" else holding_portfolio(d, col, y, cd["h"])
        r_ic = nw_mean(ic, cd["lags"])
        series.save(cd["id"], ic, ic_liq, net=port.groupby(level=0).net_ls.mean(), lags=cd["lags"])
        yearly, h1, h2 = yearly_halves(ic)
        results[cd["id"]] = dict(r=r_ic, liq=nw_mean(ic_liq, cd["lags"]), yearly=yearly, h1=h1, h2=h2,
                                 gross_ls=port.gross_ls.mean(), net_ls=port.net_ls.mean(),
                                 gross_lo=port.gross_lo.mean(), net_lo=port.net_lo.mean(),
                                 turnover=port.turnover_ls.mean(), n_days=len(ic))
        if y == "fwd_cc_1" and cd["L"] == 1:
            curves[cd["model"]] = port.groupby(level=0).net_ls.mean()

    print("pairs...", flush=True)
    dvw = w["med_dollar_vol_60"][stocks]
    costw = cost_wide(dvw)
    sess = r.loc[i0:i1].index
    month = sess.to_period("M")
    pair_series = {}
    for cd in CANDS[24:]:
        parts, n_pairs = [], []
        for mo in sorted(set(month)):
            days = sess[month == mo]
            prev_end = r.index[r.index < days[0]][-1]
            elig = members.loc[prev_end] & (dvw.loc[prev_end] >= LIQUID_DV)
            group = assign.loc[days[0]]
            pairs, last_px = form_pairs(r, elig, group, prev_end, cointegration=cd["coint"])
            n_pairs.append(len(pairs))
            parts.append(trade_month(r, pairs, days, last_px, costw))
        ser = pd.concat(parts)
        pair_series[cd["id"]] = ser
        series.save(cd["id"], ser.net, ser.net, net=ser.net, lags=5)
        rn = nw_mean(ser.net, 5)
        yearly, h1, h2 = yearly_halves(ser.net)
        results[cd["id"]] = dict(r=rn, liq=rn, yearly=yearly, h1=h1, h2=h2, gross_ls=ser.gross.mean(),
                                 net_ls=ser.net.mean(), gross_lo=np.nan, net_lo=np.nan,
                                 turnover=np.nan, n_days=len(ser), avg_pairs=float(np.mean(n_pairs)),
                                 open_share=float((ser.open_pairs > 0).mean()))

    reg = registry.load()
    pv = pd.Series({k: v["r"].p for k, v in results.items()})
    prior = reg[(reg.phase != PHASE) & reg.p_value.notna()].set_index("id").p_value.astype(float)
    allp = pd.concat([prior, pv])
    bh = bh_fdr(allp, Q_FDR)
    rows = []
    for cd in CANDS:
        res = results[cd["id"]]
        r_ = res["r"]
        v, fails, ys, ny = judge(r_.estimate, r_.t, bh.p_bh[cd["id"]], bool(bh.reject[cd["id"]]), res["yearly"],
                                 res["h1"], res["h2"], res["liq"].t, np.sign(res["liq"].estimate), res["net_ls"])
        is_pair = cd["model"] == "pairs"
        stat = r_.estimate
        notes = (f"{'mean daily net return' if is_pair else 'mean rank IC'}; ci=[{r_.ci_low:.4f},{r_.ci_high:.4f}]; "
                 f"p_bh={bh.p_bh[cd['id']]:.3f}; years_same={ys}/{ny}; t_liquid={res['liq'].t:.2f}; "
                 f"LS gross/net={res['gross_ls'] * 1e4:.1f}/{res['net_ls'] * 1e4:.1f}bps/day; "
                 f"LO net={res['net_lo'] * 1e4:.1f}bps/day" + ("; " + "; ".join(fails) if fails else ""))
        registry.record(cd["id"], n_obs=r_.n, stat=f"{stat:.6f}", t_stat=f"{r_.t:.3f}", p_value=f"{r_.p:.6g}",
                        ic_mean=("" if is_pair else f"{stat:.5f}"), result=v, notes=notes)
        rows.append(dict(id=cd["id"], model=cd["model"], L=cd.get("L", ""), outcome=cd.get("outcome", "pairs"),
                         stat=stat, ci_lo=r_.ci_low, ci_hi=r_.ci_high, t=r_.t, p_bh=bh.p_bh[cd["id"]],
                         years=f"{ys}/{ny}", t_liq=res["liq"].t, ls_gross=res["gross_ls"] * 1e4,
                         ls_net=res["net_ls"] * 1e4, lo_net=res["net_lo"] * 1e4, turnover=res["turnover"],
                         verdict=v, why="; ".join(fails), description=cd["description"]))
    tab = pd.DataFrame(rows).set_index("id")
    write_report(tab, curves, pair_series, results, len(allp), assign, check)


def write_report(tab, curves, pair_series, results, n_registry, assign, check) -> None:
    figs = config.path("reports") / "figs"
    figs.mkdir(parents=True, exist_ok=True)
    xs = tab.iloc[:24]
    fig, ax = plt.subplots(figsize=(13, 4.5))
    pos = np.arange(len(xs))
    ax.bar(pos, xs.stat, yerr=[xs.stat - xs.ci_lo, xs.ci_hi - xs.stat], capsize=2,
           color=[{"fwd_oc_1": "#DD8452", "fwd_cc_1": "#4C72B0", "fwd_cc_5": "#55A868"}[o] for o in xs.outcome])
    ax.set_xticks(pos, [f"{m}\nL{L}" for m, L in zip(xs.model, xs.L)], fontsize=8)
    ax.axhline(0, color="black", lw=0.8)
    ax.set_ylabel("mean daily rank IC (95% CI)")
    ax.set_title("Residual reversal: IC by model and lookback (orange open->close T+1, blue close T+1->T+2, green 5 days)")
    fig.tight_layout(); fig.savefig(figs / "04_reversal_ic.png", dpi=120); plt.close(fig)
    fig, ax = plt.subplots(figsize=(12, 4.5))
    for k, s in curves.items():
        ax.plot(s.index, s.cumsum() * 100, label=f"{k} 1-day reversal, decile L/S, net")
    for k, s in pair_series.items():
        ax.plot(s.index, s.net.cumsum() * 100, ls="--", label=f"{k} pairs, net")
    ax.axhline(0, color="black", lw=0.8)
    ax.set_ylabel("cumulative net return, % (sum of daily)")
    ax.set_title("Net of costs: daily-rebalanced reversal deciles (close T+1 -> T+2) and pairs")
    ax.legend(fontsize=8); fig.tight_layout(); fig.savefig(figs / "04_statarb_net.png", dpi=120); plt.close(fig)

    show = tab[["model", "L", "outcome", "stat", "ci_lo", "ci_hi", "t", "p_bh", "years", "t_liq", "ls_gross",
                "ls_net", "lo_net", "turnover", "verdict"]].copy()
    for c_ in ["stat", "ci_lo", "ci_hi"]:
        show[c_] = show[c_].round(4)
    for c_ in ["t", "t_liq", "turnover"]:
        show[c_] = show[c_].astype(float).round(2)
    for c_ in ["ls_gross", "ls_net", "lo_net"]:
        show[c_] = show[c_].round(1)
    show["p_bh"] = show.p_bh.round(3)
    prom = tab[tab.verdict == "promoted"]
    out = []
    W = out.append
    W("# 04 Cross-sectional statistical arbitrage\n")
    W("Generated by `python -m research.quant.src.phase4_statarb`. Plan and pre-registered criteria: `docs/PLAN.md` "
      "(Phase 4). Registry: `registry/candidates.csv`.\n")
    W("## Question\n\nAfter removing market and sector (or statistical) factors, do residual returns mean-revert, "
      "or do related pairs converge, enough to survive multiple testing, stability and costs, trading no earlier "
      "than T+1?\n")
    W("## Method\n")
    W("- Residuals (`src/signals/residuals.py`), estimated from data up to T-1: M0 raw; M1 market (rolling 120-day "
      "beta on the equal-weighted universe); M2 market + nearest sector ETF (11 Canadian sector ETFs, chosen by "
      "trailing 252-day correlation, monthly); M3 5 PCA factors refitted monthly on 252 days.")
    W("- Signal s(L) = -(last L residuals summed) / (60-day residual vol x sqrt(L)), L = 1, 5.")
    W("- Statistic: daily Spearman rank IC with the outcome, Newey-West t. Economics: decile long-short "
      "(top minus bottom), costs from weight changes x one-way bucket cost (open->close: a full round trip a day); "
      "long-only = top decile minus the universe, net of its costs. Code: `src/backtest/deciles.py`.")
    W("- Pairs (`src/signals/pairs.py`): monthly formation on 252 days, 20 smallest-distance same-sector liquid "
      "pairs (C4-26: also Engle-Granger p<0.05), open at |z| >= 2, close at the mean or month-end, trades at the "
      "close after the signal; committed capital; cost 0.5 x both names' round trip per pair trade.")
    W(f"- Promotion: BH q={Q_FDR} over the registry ({n_registry} tested), |t| >= {T_MIN}, same sign >= "
      f"{YEARS_MIN}/9 years and both halves, liquid (>= ${LIQUID_DV / 1e6:.0f}M) same sign |t| >= {T_LIQ}, "
      "long-short positive after costs.\n")
    W("## Results\n")
    W(f"**Promoted: {len(prom)} of {len(tab)}.** " + (", ".join(prom.index) if len(prom) else "None.") + "\n")
    W("`stat` = mean daily rank IC (C4-01..24) or mean daily net return (pairs); `ls_gross`/`ls_net` = decile "
      "long-short bps per session before/after costs; `lo_net` = long-only top decile minus universe after its "
      "costs; `turnover` = average sum of |weight changes| per rebalance (L/S: 4.0 = both legs fully replaced; "
      "open->close rows trade a full round trip every day regardless).\n")
    W(show.to_markdown() + "\n")
    W("![ic](figs/04_reversal_ic.png)\n\n![net](figs/04_statarb_net.png)\n")
    pr = {k: results[k] for k in ("C4-25", "C4-26")}
    W(f"Pairs: average pairs formed per month {pr['C4-25']['avg_pairs']:.1f} (distance) / "
      f"{pr['C4-26']['avg_pairs']:.1f} (cointegrated); share of days with at least one open pair "
      f"{pr['C4-25']['open_share']:.0%} / {pr['C4-26']['open_share']:.0%}.\n")
    W("### Pipeline check: the untradable day (not a candidate)\n")
    W("Same signals, rank IC against the return from the close of T to the close of T+1 (excluded by the "
      "T+1 execution rule):\n")
    ck = pd.DataFrame({k: dict(mean_ic=v.estimate, t=v.t, ci_lo=v.ci_low, ci_hi=v.ci_high) for k, v in check.items()}).T
    W(ck.round(4).to_markdown() + "\n")
    W("### Why each candidate failed\n")
    W(tab[tab.verdict != "promoted"][["why"]].to_markdown() + "\n")
    W("## What this does NOT show\n")
    W("- The classic short-term reversal from the close of T to the close of T+1 is not tradable here (the brief's "
      "T+1 execution rule); only what remains after that is tested. Open-based results rely on opens that equal "
      "the prior close in ~7% of rows (dropped).")
    W("- Shorting is research-only: no borrow cost or availability; the long-only view is the realistic one.")
    W("- Costs are the configured buckets (15/30/75 bps round trip); no market impact beyond them.")
    W("- Sector groups come from ETF correlation, not an industry classification.\n")
    W("## Verdict\n")
    W(("Promoted: " + ", ".join(f"{i} ({tab.loc[i, 'description']})" for i in prom.index) + ".")
      if len(prom) else "No residual-reversal or pairs strategy passes the pre-registered bar.")
    W("\n## Registry delta\n")
    W(f"26 candidates added (C4-01..C4-26); cumulative {n_registry}.\n")
    (config.path("reports") / "04_statarb.md").write_text("\n".join(out))
    print(f"wrote 04_statarb.md; promoted {len(prom)}/{len(tab)}")


if __name__ == "__main__":
    main()
