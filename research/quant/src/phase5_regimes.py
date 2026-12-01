"""
Phase 5: causal HMM regimes. Plan: docs/PLAN.md (Phase 5). Candidates registered before
computing; features, K range, threshold and windows are the plan's.

Usage: python -m research.quant.src.phase5_regimes   -> reports/05_regimes.md, figs, registry
"""
from __future__ import annotations

import os
from typing import Dict, List

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from research.quant.src import config
from research.quant.src.data.load import load_bars
from research.quant.src.eval import registry, series
from research.quant.src.eval.stats import bh_fdr, nw_dummy
from research.quant.src.regimes.hmm import causal_regimes, market_features, standardize_expanding

PHASE = "5"
Q_FDR, T_MIN, T_LIQ = 0.10, 3.0, 2.0
HALF_SPLIT = pd.Timestamp("2021-06-01")
XIU_COST = config.mkt()["bench_cost_bps"] / 1e4
FIRST_FIT = "2016-12-01"

# earlier candidates with a daily series, and when each day's value is fully known (sessions after
# its date): fwd_oc_1 -> 1, fwd_cc_1 -> 2, fwd_cc_5 -> 6, same-day series -> 1
PRIOR: Dict[str, int] = {"C3-21": 1}
for i in range(24, 44):
    PRIOR[f"C3-{i:02d}"] = 2 if i % 2 == 0 else 1
for i in range(1, 25):
    PRIOR[f"C4-{i:02d}"] = {1: 1, 2: 2, 0: 6}[i % 3]
PRIOR["C4-25"] = 1
PRIOR["C4-26"] = 1

CANDS: List[dict] = [
    dict(id="C5-01", family="regime:market_timing", target=None, h=1,
         description="Regime as market timing: EW market return close T+1 -> T+2, stressed vs calm",
         parameters="HMM K in 2..4 by BIC, monthly expanding refit, forward filter, stressed=P(high-vol)>0.5"),
    dict(id="C5-02", family="regime:market_timing", target=None, h=5,
         description="Regime as market timing: EW market return close T+1 -> T+6, stressed vs calm",
         parameters="as C5-01; 5 sessions"),
]
for j, cid in enumerate(PRIOR, start=3):
    CANDS.append(dict(id=f"C5-{j:02d}", family="regime:interaction", target=cid,
                      description=f"Regime x {cid}: its daily series, stressed minus calm",
                      parameters=f"target={cid}; same regime model as C5-01"))
assert len(CANDS) == 49 and CANDS[-1]["id"] == "C5-49"
# QUANT_ONLY=id,id,...: test only these pre-registered candidates (the US replication's subset)
ONLY = {x for x in os.environ.get("QUANT_ONLY", "").split(",") if x}
if ONLY:
    CANDS = [c for c in CANDS if c["id"] in ONLY]


def conditional_rule(net: pd.Series, regime: pd.Series, resolve: int) -> pd.Series:
    """Act on day T only if the mean of `net` over past days in T's regime, counting only days
    already resolved by T (index position <= T - resolve), is positive. Returns daily result
    (net if acting else 0)."""
    df = pd.DataFrame({"net": net, "reg": regime}).dropna()
    vals, regs = df.net.to_numpy(), df.reg.to_numpy().astype(bool)
    out = np.zeros(len(df))
    s = {True: 0.0, False: 0.0}
    n = {True: 0, False: 0}
    for t in range(len(df)):
        j = t - resolve
        if j >= 0:
            s[regs[j]] += vals[j]
            n[regs[j]] += 1
        r = regs[t]
        if n[r] >= 20 and s[r] / n[r] > 0:
            out[t] = vals[t]
    return pd.Series(out, index=df.index)


def yearly_both(x: pd.Series, d: pd.Series) -> pd.Series:
    df = pd.DataFrame({"x": x, "d": d}).dropna()
    out = {}
    for y, g in df.groupby(df.index.year):
        a, b = g.x[g.d == 1], g.x[g.d == 0]
        if len(a) >= 20 and len(b) >= 20:
            out[y] = a.mean() - b.mean()
    return pd.Series(out, dtype=float)


def main() -> None:
    registry.register([{k: c[k] for k in ("id", "family", "description", "parameters")} | {"phase": PHASE}
                       for c in CANDS])
    cfg = config.cfg()
    i0, i1 = config.date("insample_start"), config.date("insample_end")
    u = load_bars(cfg["dates"]["lookback_start"], i1, columns=["ticker", "date", "ret_tr"])
    stock_ret = u.pivot(index="date", columns="ticker", values="ret_tr")
    x = load_bars(cfg["dates"]["lookback_start"], i1, columns=["ticker", "date", "ret_tr"], universe_only=False)
    xiu = x[x.ticker == cfg["benchmark"]].set_index("date").ret_tr.reindex(stock_ret.index)
    Z = standardize_expanding(market_features(xiu, stock_ret))
    cache = config.path("derived") / "regimes.parquet"     # deterministic (fixed seeds); delete to refit
    if cache.exists():
        reg = pd.read_parquet(cache)
    else:
        print(f"features {Z.index.min().date()}..{Z.index.max().date()}, fitting regimes...", flush=True)
        reg = causal_regimes(Z, first_fit=FIRST_FIT)
        reg.to_parquet(cache)
    reg = reg.loc[i0:i1]
    st = reg.stressed.astype(float)

    panel = pd.read_parquet(config.path("panel"), columns=["date", "mom_1", "bench_ret"])
    ew = panel.groupby("date").mom_1.mean()
    xiu_in = panel.groupby("date").bench_ret.first()
    results = {}
    for c in [c for c in CANDS if c["target"] is None]:
        h = c["h"]
        lr = np.log1p(ew)
        y = np.expm1(lr.rolling(h, min_periods=h).sum().shift(-(h + 1)))     # close T+1 -> T+1+h
        r = nw_dummy(y, st, lags=5 if h == 1 else 10)
        # OOS timing in XIU: decide at close T (regime of T, past mean of resolved outcomes per
        # regime), position from close T+1, earning XIU's return of T+2; 15 bps per switch
        yx = xiu_in.shift(-2)
        df = pd.DataFrame({"y": y, "reg": reg.stressed, "yx": yx}).dropna()
        pos = np.zeros(len(df))
        sums = {True: [0.0, 0], False: [0.0, 0]}
        for t in range(len(df)):
            j = t - (h + 1)
            if j >= 0:
                sums[bool(df.reg.iloc[j])][0] += df.y.iloc[j]
                sums[bool(df.reg.iloc[j])][1] += 1
            a, b = sums[bool(df.reg.iloc[t])], sums[not bool(df.reg.iloc[t])]
            if a[1] >= 20 and b[1] >= 20:
                pos[t] = 1.0 if a[0] / a[1] >= b[0] / b[1] else 0.0
            else:
                pos[t] = 1.0
        switches = np.abs(np.diff(np.r_[1.0, pos]))
        timing = pd.Series(pos * df.yx.to_numpy() - switches * XIU_COST / 2, index=df.index)
        bh = df.yx
        d_ = st.reindex(y.index)
        lo, hi = y.index < HALF_SPLIT, y.index >= HALF_SPLIT
        results[c["id"]] = dict(r=r, r_liq=r, yearly=yearly_both(y, st),
                                h1=y[lo & (d_ == 1)].mean() - y[lo & (d_ == 0)].mean(),
                                h2=y[hi & (d_ == 1)].mean() - y[hi & (d_ == 0)].mean(),
                                cond=timing.mean(), uncond=bh.mean(), time_in=pos.mean(), n_switch=int(switches.sum()))
    for c in [c for c in CANDS if c["target"]]:
        s = series.load(c["target"])
        lags = int(s.lags.iloc[0])
        xs, xl, net = s.x, s.get("x_liq"), s.get("net")
        d = st.reindex(xs.index)
        r = nw_dummy(xs, d, lags)
        rl = nw_dummy(xl, d, lags) if xl is not None else r
        lo, hi = xs.index < HALF_SPLIT, xs.index >= HALF_SPLIT
        h1 = xs[lo & (d == 1)].mean() - xs[lo & (d == 0)].mean()
        h2 = xs[hi & (d == 1)].mean() - xs[hi & (d == 0)].mean()
        cond = conditional_rule(net, reg.stressed.reindex(net.index), PRIOR[c["target"]])
        results[c["id"]] = dict(r=r, r_liq=rl, yearly=yearly_both(xs, d), h1=h1, h2=h2,
                                cond=cond.mean(), uncond=net.reindex(cond.index).mean(),
                                time_in=float((cond != 0).mean()), n_switch=np.nan)

    regist = registry.load()
    pv = pd.Series({k: v["r"].p for k, v in results.items()})
    prior = regist[(regist.phase != PHASE) & regist.p_value.notna()].set_index("id").p_value.astype(float)
    allp = pd.concat([prior, pv])
    bh = bh_fdr(allp, Q_FDR)
    rows = []
    for c in CANDS:
        res = results[c["id"]]
        r = res["r"]
        sgn = np.sign(r.estimate)
        yr = res["yearly"].dropna()
        ys = int((np.sign(yr) == sgn).sum())
        fails = []
        if not bool(bh.reject[c["id"]]):
            fails.append(f"BH q={Q_FDR} not met (p_bh={bh.p_bh[c['id']]:.3f})")
        if not abs(r.t) >= T_MIN:
            fails.append(f"|t|={abs(r.t):.2f} < {T_MIN}")
        if len(yr) == 0 or ys < np.ceil(2 / 3 * len(yr)):
            fails.append(f"same sign {ys}/{len(yr)} years with both regimes")
        if not (np.sign(res["h1"]) == sgn and np.sign(res["h2"]) == sgn):
            fails.append("halves disagree")
        if not (np.sign(res["r_liq"].estimate) == sgn and abs(res["r_liq"].t) >= T_LIQ):
            fails.append(f"liquid t={res['r_liq'].t:.2f}")
        if not (res["cond"] > 0 and res["cond"] > res["uncond"]):
            fails.append(f"OOS conditional {res['cond'] * 1e4:.2f} vs unconditional {res['uncond'] * 1e4:.2f} bps/day")
        v = "promoted" if not fails else "rejected"
        notes = (f"stressed-minus-calm; ci=[{r.ci_low:.5f},{r.ci_high:.5f}]; p_bh={bh.p_bh[c['id']]:.3f}; "
                 f"years={ys}/{len(yr)}; t_liq={res['r_liq'].t:.2f}; OOS cond/uncond="
                 f"{res['cond'] * 1e4:.2f}/{res['uncond'] * 1e4:.2f}bps/day" + ("; " + "; ".join(fails) if fails else ""))
        registry.record(c["id"], n_obs=r.n, stat=f"{r.estimate:.6f}", t_stat=f"{r.t:.3f}", p_value=f"{r.p:.6g}",
                        result=v, notes=notes)
        rows.append(dict(id=c["id"], target=c["target"] or "market", diff=r.estimate, ci_lo=r.ci_low, ci_hi=r.ci_high,
                         t=r.t, p_bh=bh.p_bh[c["id"]], years=f"{ys}/{len(yr)}", t_liq=res["r_liq"].t,
                         oos_cond_bps=res["cond"] * 1e4, uncond_bps=res["uncond"] * 1e4,
                         time_in=res["time_in"], verdict=v, why="; ".join(fails), description=c["description"]))
    tab = pd.DataFrame(rows).set_index("id")
    write_report(tab, reg, Z, xiu, results, len(allp))


def write_report(tab, reg, Z, xiu, results, n_registry) -> None:
    figs = config.path("reports") / "figs"
    figs.mkdir(parents=True, exist_ok=True)
    fig, (a1, a2) = plt.subplots(2, 1, figsize=(13, 6), sharex=True)
    idx = (1 + xiu.loc[reg.index.min():reg.index.max()].fillna(0)).cumprod()
    a1.plot(idx.index, idx, color="black", lw=1)
    a1.fill_between(reg.index, idx.min(), idx.max(), where=reg.stressed.reindex(reg.index).to_numpy(),
                    color="#DD8452", alpha=0.3, step="mid", label="stressed (filtered P > 0.5)")
    a1.set_ylabel("XIU total return index"); a1.legend(loc="upper left")
    a2.plot(reg.index, reg.p_stressed, lw=0.8)
    a2.set_ylabel("P(highest-vol state), filtered"); a2.set_ylim(0, 1)
    fig.suptitle("Causal HMM regime (monthly expanding refit, forward filter)")
    fig.tight_layout(); fig.savefig(figs / "05_regimes.png", dpi=120); plt.close(fig)
    fig, ax = plt.subplots(figsize=(13, 4))
    ax.bar(np.arange(len(tab)), tab.t, color=["#4C72B0" if v == "rejected" else "#55A868" for v in tab.verdict])
    ax.axhline(3, color="red", lw=0.8, ls="--"); ax.axhline(-3, color="red", lw=0.8, ls="--"); ax.axhline(0, color="black", lw=0.8)
    ax.set_xticks(np.arange(len(tab)), tab.target, rotation=90, fontsize=7)
    ax.set_ylabel("t of stressed-minus-calm difference")
    ax.set_title("Regime differences per candidate (dashed: |t| = 3)")
    fig.tight_layout(); fig.savefig(figs / "05_regime_t.png", dpi=120); plt.close(fig)

    regst = pd.DataFrame({"share_of_days": reg.stressed.value_counts(normalize=True)})
    xi = xiu.reindex(reg.index)
    by = pd.DataFrame({"days": reg.groupby("stressed").size(),
                       "XIU_mean_bps": xi.groupby(reg.stressed).mean() * 1e4,
                       "XIU_vol_ann_%": xi.groupby(reg.stressed).std() * np.sqrt(252) * 100}).rename(index={True: "stressed", False: "calm"})
    show = tab[["target", "diff", "ci_lo", "ci_hi", "t", "p_bh", "years", "t_liq", "oos_cond_bps", "uncond_bps",
                "time_in", "verdict"]].copy()
    for c_ in ["diff", "ci_lo", "ci_hi"]:
        show[c_] = show[c_].astype(float).map(lambda v: f"{v:.5f}")
    for c_ in ["t", "t_liq", "time_in"]:
        show[c_] = show[c_].astype(float).round(2)
    for c_ in ["oos_cond_bps", "uncond_bps"]:
        show[c_] = show[c_].round(2)
    show["p_bh"] = show.p_bh.round(3)
    prom = tab[tab.verdict == "promoted"]
    out = []
    W = out.append
    W("# 05 Regimes (causal HMM)\n")
    W("Generated by `python -m research.quant.src.phase5_regimes`. Plan: `docs/PLAN.md` (Phase 5).\n")
    W("## Question\n\nDoes a causally filtered market regime predict the market, or change how well the Phase 3-4 "
      "signals work, enough to add value out of sample after costs?\n")
    W("## Method\n")
    W("- Features (close of T): XIU return, log 20-day XIU vol, 20-day breadth, log 20-day dispersion; expanding "
      "standardization. Gaussian HMM, K in {2,3,4} by BIC, refitted at each month-end on the expanding window "
      "(first fit 2016-12), 3 restarts. Day T's regime = forward-filtered P(highest-vol state) > 0.5 "
      "(never smoothed). Code: `src/regimes/hmm.py` (tested causal; filter equals hmmlearn's smoothed "
      "probability at the final step, as it must).")
    W("- C5-01/02: stressed-minus-calm EW market return from close T+1 (1 and 5 sessions). OOS: long XIU only in "
      "the regime whose past resolved returns were higher, 15 bps per round trip, vs buy-and-hold XIU.")
    W("- C5-03..49: each earlier candidate's own daily series (saved by Phases 3-4), stressed minus calm, "
      "Newey-West t. OOS: act only when that regime's past resolved net result is positive.")
    W(f"- Promotion: BH q={Q_FDR} over {n_registry} tests, |t| >= {T_MIN}, same sign in >= 2/3 of years with both "
      f"regimes and both halves, liquid version |t| >= {T_LIQ}, OOS conditional net > 0 and > unconditional.\n")
    W("## Results\n")
    W("### The regimes\n")
    W(f"K chosen at the monthly refits: {reg.k.value_counts().sort_index().to_dict()} (sessions). "
      f"Stressed share of in-sample sessions: {reg.stressed.mean():.1%}.\n")
    W(by.round(2).to_markdown() + "\n")
    W("![regimes](figs/05_regimes.png)\n")
    W(f"### Candidates\n\n**Promoted: {len(prom)} of {len(tab)}.** " + (", ".join(prom.index) if len(prom) else "None.") + "\n")
    W("`diff` = stressed minus calm of the target's daily statistic (C5-01/02: market return); `oos_cond_bps` = "
      "out-of-sample regime-conditional net result per day, `uncond_bps` = the unconditional one "
      "(C5-01/02: XIU timing vs buy-and-hold); `time_in` = share of days the conditional rule acts.\n")
    W(show.to_markdown() + "\n")
    W("![t](figs/05_regime_t.png)\n")
    if "C5-01" in results and "C5-02" in results:
        W(f"C5-01 timing: in the market {results['C5-01']['time_in']:.0%} of days, {results['C5-01']['n_switch']} "
          f"switches; C5-02: {results['C5-02']['time_in']:.0%}, {results['C5-02']['n_switch']} switches.\n")
    stat_ok = tab[(tab.p_bh <= Q_FDR) & (tab.t.abs() >= T_MIN) & tab.target.str.startswith("C")]
    if len(stat_ok):
        W("### Closer look: candidates that pass the statistics\n")
        W("Their target's daily statistic and net result per day, split by regime:\n")
        rows = []
        for cid, r_ in stat_ok.iterrows():
            sv = series.load(r_.target)
            stv = reg.stressed.reindex(sv.index)
            rows.append(dict(id=cid, target=r_.target, x_calm=sv.x[stv == False].mean(), x_stressed=sv.x[stv == True].mean(),
                             net_bps_calm=sv.net[stv == False].mean() * 1e4, net_bps_stressed=sv.net[stv == True].mean() * 1e4,
                             stressed_days=int((stv == True).sum())))
        W(pd.DataFrame(rows).set_index("id").round(4).to_markdown() + "\n")
        W("A signal that is stronger in stress but still loses money net in stress cannot be rescued by trading "
          "it only then.\n")
    W("### Why each candidate failed\n")
    W(tab[tab.verdict != "promoted"][["why"]].to_markdown() + "\n")
    W("## What this does NOT show\n")
    W("- One regime model (4 market features, 2-4 states). Other feature sets (rates, oil, credit) were not tried; "
      "they would be new candidates.")
    W("- The stressed regime covers a minority of days, mostly 2020 and 2022: few independent stress episodes in "
      "9 years, so regime differences have low power.")
    W("- The 22 market-calendar candidates were not split by regime (decided in the plan: no power).\n")
    W("## Verdict\n")
    W(("Promoted: " + ", ".join(prom.index) + ".") if len(prom) else
      "Regime conditioning adds nothing that passes the bar: the regime does not time the market out of sample, "
      "and no earlier signal becomes viable in either regime.")
    W("\n## Registry delta\n")
    W(f"49 candidates added (C5-01..C5-49); cumulative {n_registry}.\n")
    (config.path("reports") / "05_regimes.md").write_text("\n".join(out))
    print(f"wrote 05_regimes.md; promoted {len(prom)}/{len(tab)}")


if __name__ == "__main__":
    main()
