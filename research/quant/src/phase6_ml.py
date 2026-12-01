"""
Phase 6: ML signal discovery. Plan: docs/PLAN.md (Phase 6). Candidates registered before
computing; features, targets, folds and hyperparameters are the plan's (no tuning).

Usage: python -m research.quant.src.phase6_ml   -> reports/06_ml.md, figs, registry
"""
from __future__ import annotations

import os
from typing import Dict, List

import lightgbm as lgb
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.linear_model import Ridge

from research.quant.src import config
from research.quant.src.backtest.deciles import daily_ic, holding_portfolio
from research.quant.src.eval import registry, series
from research.quant.src.eval.stats import bh_fdr, nw_mean
from research.quant.src.models.cv import folds, inner_split
from research.quant.src.models.features import DAY_FEATURES, STOCK_FEATURES, build

PHASE = "6"
HORIZONS = {1: 5, 5: 10, 20: 25}          # h -> Newey-West lags
FIRST_TEST = "2019-01-01"
HALF_SPLIT = pd.Timestamp("2022-06-01")
LIQUID_DV = float(config.mkt()["liquid_sub_dv"])
Q_FDR, T_MIN, YEARS_MIN, T_LIQ = 0.10, 3.0, 5, 2.0
LGB_PARAMS = dict(objective="regression", num_leaves=31, learning_rate=0.03, min_child_samples=2000,
                  feature_fraction=0.8, bagging_fraction=0.8, bagging_freq=1, lambda_l2=10.0, seed=20261201,
                  deterministic=True, num_threads=4, verbose=-1)
MODELS = [("lincomb", "linear combination of signed rank features"), ("ridge", "ridge regression, alpha=1000"),
          ("lgbm", "LightGBM, fixed parameters, early stopping")]

CANDS: List[dict] = []
_i = 1
for mname, mtext in MODELS:
    for h in HORIZONS:
        CANDS.append(dict(id=f"C6-{_i:02d}", model=mname, h=h, family=f"ml:{mname}",
                          description=f"{mtext} -> cross-sectional fwd_cc_{h} (walk-forward, purged)",
                          parameters=f"model={mname}; target=demeaned fwd_cc_{h}; 14 semiannual folds 2019-2025; embargo=5"))
        _i += 1
assert len(CANDS) == 9
# QUANT_ONLY=id,id,...: test only these pre-registered candidates (the US replication's subset)
ONLY = {x for x in os.environ.get("QUANT_ONLY", "").split(",") if x}
if ONLY:
    CANDS = [c for c in CANDS if c["id"] in ONLY]
MODELS_RUN = [m for m in MODELS if any(c["model"] == m[0] for c in CANDS)]
HORIZONS_RUN = {h: l for h, l in HORIZONS.items() if any(c["h"] == h for c in CANDS)}


def daily_feature_ic_signs(tr: pd.DataFrame, y: str) -> pd.Series:
    """Sign of each feature's mean daily rank IC with y over the training rows."""
    yr = tr.groupby("date")[y].rank()
    signs = {}
    for f in STOCK_FEATURES:
        d = pd.DataFrame({"date": tr.date, "f": tr[f], "y": yr})
        ic = d.groupby("date")[["f", "y"]].apply(lambda g: g.f.corr(g.y))
        signs[f] = np.sign(ic.mean()) if np.isfinite(ic.mean()) else 0.0
    return pd.Series(signs)


def fit_predict(model: str, tr: pd.DataFrame, te: pd.DataFrame, h: int):
    if model == "lincomb":
        s = daily_feature_ic_signs(tr, "y")
        return te[STOCK_FEATURES].to_numpy() @ s.to_numpy(), s
    if model == "ridge":
        m = Ridge(alpha=1000.0).fit(tr[STOCK_FEATURES].to_numpy(), tr.y.to_numpy())
        return m.predict(te[STOCK_FEATURES].to_numpy()), m
    feats = STOCK_FEATURES + DAY_FEATURES
    fit_d, val_d = inner_split(tr.date.unique(), h)
    a, b = tr[tr.date.isin(fit_d)], tr[tr.date.isin(val_d)]
    dtrain = lgb.Dataset(a[feats].to_numpy(), a.y.to_numpy(), free_raw_data=True)
    dval = lgb.Dataset(b[feats].to_numpy(), b.y.to_numpy(), reference=dtrain)
    m = lgb.train(LGB_PARAMS, dtrain, num_boost_round=1000, valid_sets=[dval],
                  callbacks=[lgb.early_stopping(50, verbose=False)])
    return m.predict(te[feats].to_numpy(), num_iteration=m.best_iteration), m


def perm_importance(model: str, m, te: pd.DataFrame, base_ic: float, seed: int) -> Dict[str, float]:
    feats = STOCK_FEATURES + (DAY_FEATURES if model == "lgbm" else [])
    rng = np.random.default_rng(seed)
    out = {}
    for f in feats:
        t2 = te.copy()
        t2[f] = t2.groupby("date")[f].transform(lambda x: rng.permutation(x.to_numpy()))
        X = t2[feats].to_numpy()
        p = m.predict(X, num_iteration=m.best_iteration) if model == "lgbm" else m.predict(X)
        ic = daily_ic(t2.assign(pred=p), "pred", "fwd_cc_5").mean()
        out[f] = base_ic - ic
    return out


def main() -> None:
    registry.register([{k: c[k] for k in ("id", "family", "description", "parameters")} | {"phase": PHASE}
                       for c in CANDS])
    df = build()
    assert df.date.max() <= config.date("insample_end")
    preds: Dict[str, pd.DataFrame] = {}
    importance: Dict[str, List[Dict[str, float]]] = {"ridge": [], "lgbm": []}
    lin_signs = []
    for h in HORIZONS_RUN:
        y_raw = f"fwd_cc_{h}"
        d = df[df[y_raw].notna()].copy()
        d["y"] = d[y_raw] - d.groupby("date")[y_raw].transform("mean")
        fl = folds(pd.DatetimeIndex(d.date.unique()), h, FIRST_TEST)
        out = {m: [] for m, _ in MODELS_RUN}
        for k, (train_d, test_d) in enumerate(fl):
            tr, te = d[d.date.isin(train_d)], d[d.date.isin(test_d)]
            for mname, _ in MODELS_RUN:
                p, m = fit_predict(mname, tr, te, h)
                out[mname].append(te[["date", "ticker", y_raw, "cost_bps", "dollar_vol_60"]].assign(pred=p))
                if mname == "lincomb" and h == 5:
                    lin_signs.append(m)
                if h == 5 and mname in importance:
                    base = daily_ic(out[mname][-1], "pred", y_raw).mean()
                    importance[mname].append(perm_importance(mname, m, te.assign(pred=p), base, seed=k))
            print(f"h={h} fold {k + 1}/{len(fl)} done", flush=True)
        for mname, _ in MODELS_RUN:
            preds[f"{mname}_{h}"] = pd.concat(out[mname], ignore_index=True)

    results = {}
    for c in CANDS:
        h, lags = c["h"], HORIZONS[c["h"]]
        P = preds[f"{c['model']}_{h}"]
        y = f"fwd_cc_{h}"
        ic = daily_ic(P, "pred", y)
        ic_l = daily_ic(P[P.dollar_vol_60 >= LIQUID_DV], "pred", y)
        port = holding_portfolio(P, "pred", y, h)
        net = port.groupby(level=0).net_ls.mean()
        series.save(c["id"], ic, ic_l, net=net, lags=lags)
        yearly = ic.groupby(ic.index.year).mean()
        results[c["id"]] = dict(r=nw_mean(ic, lags), liq=nw_mean(ic_l, lags), yearly=yearly,
                                h1=ic[ic.index < HALF_SPLIT].mean(), h2=ic[ic.index >= HALF_SPLIT].mean(),
                                ls_gross=port.gross_ls.mean(), ls_net=port.net_ls.mean(),
                                lo_gross=port.gross_lo.mean(), lo_net=port.net_lo.mean(),
                                turnover=port.turnover_ls.mean(), net_curve=net)

    reg = registry.load()
    pv = pd.Series({k: v["r"].p for k, v in results.items()})
    prior = reg[(reg.phase != PHASE) & reg.p_value.notna()].set_index("id").p_value.astype(float)
    allp = pd.concat([prior, pv])
    bh = bh_fdr(allp, Q_FDR)
    rows = []
    for c in CANDS:
        res = results[c["id"]]
        r = res["r"]
        sgn = np.sign(r.estimate)
        ys = int((np.sign(res["yearly"]) == sgn).sum())
        fails = []
        if not bool(bh.reject[c["id"]]):
            fails.append(f"BH q={Q_FDR} not met (p_bh={bh.p_bh[c['id']]:.3f})")
        if not abs(r.t) >= T_MIN:
            fails.append(f"|t|={abs(r.t):.2f} < {T_MIN}")
        if ys < YEARS_MIN:
            fails.append(f"same sign {ys}/{len(res['yearly'])} years")
        if not (np.sign(res["h1"]) == sgn and np.sign(res["h2"]) == sgn):
            fails.append("halves disagree")
        if not (np.sign(res["liq"].estimate) == sgn and abs(res["liq"].t) >= T_LIQ):
            fails.append(f"liquid t={res['liq'].t:.2f}")
        if not res["ls_net"] > 0:
            fails.append(f"L/S after costs {res['ls_net'] * 1e4:.1f} bps/day")
        v = "promoted" if not fails else "rejected"
        registry.record(c["id"], n_obs=r.n, stat=f"{r.estimate:.6f}", t_stat=f"{r.t:.3f}", p_value=f"{r.p:.6g}",
                        ic_mean=f"{r.estimate:.5f}", result=v,
                        notes=(f"OOS 2019-2025 walk-forward; ci=[{r.ci_low:.4f},{r.ci_high:.4f}]; p_bh={bh.p_bh[c['id']]:.3f}; "
                               f"years={ys}/{len(res['yearly'])}; t_liq={res['liq'].t:.2f}; LS gross/net="
                               f"{res['ls_gross'] * 1e4:.1f}/{res['ls_net'] * 1e4:.1f}bps/day; LO net={res['lo_net'] * 1e4:.1f}"
                               + ("; " + "; ".join(fails) if fails else "")))
        rows.append(dict(id=c["id"], model=c["model"], h=c["h"], ic=r.estimate, ci_lo=r.ci_low, ci_hi=r.ci_high, t=r.t,
                         p_bh=bh.p_bh[c["id"]], years=f"{ys}/{len(res['yearly'])}", t_liq=res["liq"].t,
                         ls_gross=res["ls_gross"] * 1e4, ls_net=res["ls_net"] * 1e4, lo_gross=res["lo_gross"] * 1e4,
                         lo_net=res["lo_net"] * 1e4, turnover=res["turnover"], verdict=v, why="; ".join(fails)))
    tab = pd.DataFrame(rows).set_index("id")
    imp = {m: pd.DataFrame(v).mean().sort_values(ascending=False) for m, v in importance.items() if v}
    signs = pd.DataFrame(lin_signs)
    write_report(tab, results, imp, signs, len(allp))


def write_report(tab, results, imp, signs, n_registry) -> None:
    figs = config.path("reports") / "figs"
    figs.mkdir(parents=True, exist_ok=True)
    fig, ax = plt.subplots(figsize=(10, 4))
    pos = np.arange(len(tab))
    ax.bar(pos, tab.ic, yerr=[tab.ic - tab.ci_lo, tab.ci_hi - tab.ic], capsize=3,
           color=[{"lincomb": "#8172B3", "ridge": "#4C72B0", "lgbm": "#55A868"}[m] for m in tab.model])
    ax.set_xticks(pos, [f"{m}\nh={h}" for m, h in zip(tab.model, tab.h)], fontsize=8)
    ax.axhline(0, color="black", lw=0.8); ax.set_ylabel("mean daily rank IC, OOS 2019-2025 (95% CI)")
    ax.set_title("Out-of-sample IC by model and horizon")
    fig.tight_layout(); fig.savefig(figs / "06_ml_ic.png", dpi=120); plt.close(fig)
    fig, ax = plt.subplots(figsize=(12, 4.5))
    for cid, r in results.items():
        ax.plot(r["net_curve"].index, r["net_curve"].cumsum() * 100, label=f"{cid} {tab.loc[cid, 'model']} h={tab.loc[cid, 'h']}")
    ax.axhline(0, color="black", lw=0.8); ax.set_ylabel("cumulative net L/S return, % (sum of daily)")
    ax.set_title("Decile long-short after costs, out of sample"); ax.legend(fontsize=7, ncol=3)
    fig.tight_layout(); fig.savefig(figs / "06_ml_net.png", dpi=120); plt.close(fig)
    fig, axes = plt.subplots(1, max(len(imp), 1), figsize=(6.5 * max(len(imp), 1), 5), squeeze=False)
    for ax, (m, s) in zip(axes[0], imp.items()):
        s.iloc[::-1].plot.barh(ax=ax, color="#4C72B0")
        ax.set_title(f"{m}: permutation importance (h=5, OOS folds)"); ax.set_xlabel("drop in mean daily IC")
    fig.tight_layout(); fig.savefig(figs / "06_ml_importance.png", dpi=120); plt.close(fig)

    show = tab[["model", "h", "ic", "ci_lo", "ci_hi", "t", "p_bh", "years", "t_liq", "ls_gross", "ls_net", "lo_gross",
                "lo_net", "turnover", "verdict"]].copy()
    for c_ in ["ic", "ci_lo", "ci_hi"]:
        show[c_] = show[c_].round(4)
    for c_ in ["t", "t_liq", "turnover"]:
        show[c_] = show[c_].round(2)
    for c_ in ["ls_gross", "ls_net", "lo_gross", "lo_net"]:
        show[c_] = show[c_].round(1)
    show["p_bh"] = show.p_bh.round(3)
    prom = tab[tab.verdict == "promoted"]
    out = []
    W = out.append
    W("# 06 Machine-learning signal discovery\n")
    W("Generated by `python -m research.quant.src.phase6_ml`. Plan: `docs/PLAN.md` (Phase 6).\n")
    W("## Question\n\nCan a model combining many weak price/volume features predict the cross-section of next "
      "returns out of sample, enough to survive costs; does LightGBM beat ridge and a simple linear combination?\n")
    W("## Method\n")
    W(f"- {len(STOCK_FEATURES)} per-stock features (rank-normalized per date) + {len(DAY_FEATURES)} per-day features "
      "(trees only); `src/models/features.py`. Targets: demeaned fwd_cc_1/5/20 (from close T+1).")
    W("- Walk-forward: 14 semiannual test folds 2019-01..2025-11, expanding training, purged (label end = T+1+h) "
      "with a 5-session embargo; LightGBM early-stops on the last 10% of training dates (purged the same way). "
      "Fixed hyperparameters (plan). `src/models/cv.py` (tested).")
    W("- Linear combination: each feature's sign from its training-period mean daily IC, equal weights. Ridge and "
      "the combination use per-stock features only (per-day features cannot rank stocks linearly).")
    W("- Evaluation on the out-of-sample predictions: daily rank IC with raw fwd_cc_h; decile long-short and "
      "long-only rebalanced every h sessions with turnover-based costs.\n")
    W("## Results\n")
    W(f"**Promoted: {len(prom)} of {len(tab)}.** " + (", ".join(prom.index) if len(prom) else "None.") + "\n")
    W("bps per session; `lo_*` = top decile minus the universe.\n")
    W(show.to_markdown() + "\n")
    W("![ic](figs/06_ml_ic.png)\n\n![net](figs/06_ml_net.png)\n")
    if (tab.model == "lincomb").any():
        best_ml = tab[tab.model != "lincomb"].ls_net.max()
        best_lin = tab[tab.model == "lincomb"].ls_net.max()
        W(f"**ML vs the linear combination, after costs:** best ML long-short {best_ml:.1f} bps/day vs best linear "
          f"combination {best_lin:.1f} bps/day.\n")
    W("Diagnostics (portfolio-code check, why IC and spreads disagree): `reports/06_ml_checks.md` "
      "(`python -m research.quant.src.phase6_checks`).\n")
    W("### Permutation importance (h = 5, out-of-sample folds)\n")
    W("![imp](figs/06_ml_importance.png)\n")
    W(pd.DataFrame(imp).round(5).to_markdown() + "\n")
    if len(signs):
        W("### Signs the linear combination learned (h = 5), share of folds with +1\n")
        W(((signs > 0).mean()).round(2).to_frame("share_positive").to_markdown() + "\n")
    W("### Why each candidate failed\n")
    W(tab[tab.verdict != "promoted"][["why"]].to_markdown() + "\n")
    W("## What this does NOT show\n")
    W("- Price/volume features only: no fundamentals, estimates, news, ownership or short interest, which is where "
      "much of the published cross-sectional predictability lives.")
    W("- One fixed hyperparameter set per model (no tuning, by design); a tuned model would need its own nested "
      "validation and would count as more tests.")
    W("- Out-of-sample period 2019-2025 only (2017-2018 are training-only).\n")
    W("## Verdict\n")
    W(("Promoted: " + ", ".join(prom.index) + ".") if len(prom) else
      "No model's out-of-sample predictions pass the bar.")
    W("\n## Registry delta\n")
    W(f"9 candidates added (C6-01..C6-09); cumulative {n_registry}.\n")
    (config.path("reports") / "06_ml.md").write_text("\n".join(out))
    print(f"wrote 06_ml.md; promoted {len(prom)}/{len(tab)}")


if __name__ == "__main__":
    main()
