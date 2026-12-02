"""Phase 10: broad pattern mining, found in Canada, confirmed in the US (pre-registered in docs/PLAN.md).

Steps (each its own process, since data paths are fixed per market at import):
  QUANT_MARKET=ca python -m research.quant.src.phase10_mining features   -> derived/p10_features.parquet
  QUANT_MARKET=us python -m research.quant.src.phase10_mining features   -> derived_us/p10_features.parquet
  python -m research.quant.src.phase10_mining discover    (Stage 1, Canada 2017-2021; models frozen)
  python -m research.quant.src.phase10_mining validate    (Stage 2, Canada 2022-2025 + US 2017-2025)
  QUANT_MARKET=ca|us python -m research.quant.src.phase10_mining trade   (Stage 3, if anything confirmed)
  python -m research.quant.src.phase10_mining report
"""
from __future__ import annotations

import json
import sys

import numpy as np
import pandas as pd
from scipy.stats import rankdata

from research.quant.src import config
from research.quant.src.eval.stats import bh_fdr, nw_mean

ROOT = config.ROOT / "research" / "quant"
OUT = ROOT / "data" / "p10"
FEAT_FILE = {"ca": ROOT / "data" / "derived" / "p10_features.parquet",
             "us": ROOT / "data" / "derived_us" / "p10_features.parquet"}
XRET = ROOT / "data" / "xasset_returns.parquet"
XLEVEL_CODES = ("VIX.INDX",)
HORIZONS = (5, 20)
DISC = (pd.Timestamp("2017-01-03"), pd.Timestamp("2021-12-31"))
VAL_CA = (pd.Timestamp("2022-01-03"), pd.Timestamp("2025-11-28"))
VAL_US = (pd.Timestamp("2017-01-03"), pd.Timestamp("2025-11-28"))
TRAIN = (pd.Timestamp("2017-01-03"), pd.Timestamp("2021-05-31"))
STOP = (pd.Timestamp("2021-07-01"), pd.Timestamp("2021-12-31"))
Q_DISC, T_DISC, ALPHA_VAL, T_TRADE = 0.05, 3.0, 0.05, 2.0
MIN_NAMES = 30
LGB_PARAMS = dict(objective="regression", num_leaves=31, learning_rate=0.03, min_child_samples=2000,
                  feature_fraction=0.8, bagging_fraction=0.8, bagging_freq=1, lambda_l2=10.0, seed=20261201,
                  deterministic=True, num_threads=4, verbose=-1)


# ---- features -----------------------------------------------------------------------------------
def _rmean(x, n, mp=None):
    return x.rolling(n, min_periods=mp or max(2, int(n * 0.75))).mean()


def _beta(r: pd.DataFrame, x: pd.Series, n: int, mp: int) -> pd.DataFrame:
    xm = r.notna().mul(1.0).where(r.notna()).mul(x, axis=0)          # x where the stock has a return
    mr, mx = r.rolling(n, min_periods=mp).mean(), xm.rolling(n, min_periods=mp).mean()
    cov = (r * xm).rolling(n, min_periods=mp).mean() - mr * mx
    var = (xm * xm).rolling(n, min_periods=mp).mean() - mx * mx
    return cov / var.where(var > 1e-12)


def feature_frames(w: dict, stocks: list, univ: pd.DataFrame, sector: pd.DataFrame, sec_info: pd.DataFrame):
    """Yield (name, wide frame) for every pre-registered feature; data up to close T only."""
    r = w["ret_tr"][stocks]
    P = (1 + r.fillna(0)).cumprod().where(r.notna() | r.notna().cumsum().gt(0))
    # A. own price / volume
    for n in (1, 2, 3, 5, 10, 20, 40, 60, 120, 252):
        yield f"A_ret_{n}", P / P.shift(n) - 1
    yield "A_ret_252_21", P.shift(21) / P.shift(252) - 1
    vol = {n: r.rolling(n, min_periods=max(3, int(n * 0.75))).std() for n in (5, 10, 20, 60, 120)}
    for n, v in vol.items():
        yield f"A_vol_{n}", v
    yield "A_volratio_5_60", vol[5] / vol[60]
    yield "A_volratio_20_120", vol[20] / vol[120]
    yield "A_skew_60", r.rolling(60, min_periods=45).skew()
    yield "A_kurt_60", r.rolling(60, min_periods=45).kurt()
    yield "A_max_20", r.rolling(20, min_periods=15).max()
    yield "A_min_20", r.rolling(20, min_periods=15).min()
    for n in (10, 20, 50, 100, 200):
        yield f"A_dist_ma_{n}", P / _rmean(P, n) - 1
    hi, lo = P.rolling(252, min_periods=150).max(), P.rolling(252, min_periods=150).min()
    yield "A_dist_hi_252", P / hi - 1
    yield "A_dist_lo_252", P / lo - 1
    yield "A_range_pos_252", (P - lo) / (hi - lo).where(hi > lo)
    v = w["volume"][stocks].where(w["volume"][stocks] > 0)
    yield "A_vratio_1_20", v / _rmean(v, 20)
    yield "A_vratio_5_60", _rmean(v, 5) / _rmean(v, 60)
    yield "A_vratio_20_120", _rmean(v, 20) / _rmean(v, 120)
    dv = (w["split_adj_close"][stocks] * w["volume"][stocks]).where(lambda x: x > 0)
    illiq = r.abs() / dv * 1e6
    yield "A_amihud_20", _rmean(illiq, 20)
    yield "A_amihud_60", _rmean(illiq, 60)
    yield "A_logdv_60", np.log(dv.rolling(60, min_periods=45).median())
    on = (w["open"][stocks] * w["split_ratio"][stocks] + w["dividend"][stocks]) / w["close"][stocks].shift(1) - 1
    intra = w["close"][stocks] / w["open"][stocks] - 1
    bad = w["copied_open"][stocks].fillna(False).astype(bool)
    on, intra = on.where(~bad), intra.where(~bad)
    for n in (5, 20):
        yield f"A_overnight_{n}", on.rolling(n, min_periods=int(n * 0.6)).sum()
        yield f"A_intraday_{n}", intra.rolling(n, min_periods=int(n * 0.6)).sum()
    yield "A_upshare_20", (r > 0).where(r.notna()).rolling(20, min_periods=15).mean()
    hl = (w["high"][stocks] - w["low"][stocks])
    clv = ((w["close"][stocks] - w["low"][stocks]) / hl.where(hl > 0))
    yield "A_clv_5", _rmean(clv, 5)
    yield "A_clv_20", _rmean(clv, 20)
    m = r.where(univ.reindex(columns=stocks).fillna(False)).mean(axis=1)
    b60, b252 = _beta(r, m, 60, 45), _beta(r, m, 252, 150)
    yield "A_beta_60", b60
    yield "A_beta_252", b252
    e = r - b60.mul(m, axis=0)
    yield "A_idio_vol_60", e.rolling(60, min_periods=45).std()
    for n in (5, 20, 60):
        yield f"A_resid_ret_{n}", e.rolling(n, min_periods=int(n * 0.75)).sum()
    del P, vol, v, dv, illiq, on, intra, clv, hl, b60, b252, e
    # B. cross-asset: beta to X and beta x X's recent move
    xr = pd.read_parquet(XRET)
    xr.index = pd.to_datetime(xr.index)
    for code in xr.columns:
        x = xr[code].dropna()
        if code in XLEVEL_CODES:
            lvl = x.cumsum()                                         # VIX: cumulative level change
        else:
            lvl = np.log1p(x).cumsum()
        lvl = lvl.reindex(lvl.index.union(r.index)).ffill().reindex(r.index)   # as of the last close <= T
        x1 = lvl.diff().fillna(0) if code in XLEVEL_CODES else np.expm1(lvl.diff()).fillna(0)
        name = code.split(".")[0]
        bx = _beta(r, x1, 252, 150)
        yield f"B_beta_{name}", bx
        for n in (1, 5, 20):
            xn = (lvl - lvl.shift(n)) if code in XLEVEL_CODES else np.expm1(lvl - lvl.shift(n))
            yield f"B_{name}_x_{n}", bx.mul(xn, axis=0)
    # C. sector-relative
    sec = sector.reindex(index=r.index, columns=stocks)
    member = univ.reindex(index=r.index, columns=stocks).fillna(False)
    groups = sorted({g for g in pd.unique(sec.to_numpy().ravel()) if isinstance(g, str)})
    code = np.full(sec.shape, -1)
    for k, g in enumerate(groups):
        code[(sec == g).to_numpy()] = k
    sret = pd.DataFrame({g: r.where((sec == g) & member).mean(axis=1) for g in groups}, index=r.index)
    sidx = (1 + sret.fillna(0)).cumprod()
    rows_ = np.arange(len(r))[:, None]
    def by_sector(fr: pd.DataFrame) -> pd.DataFrame:            # sector value mapped onto each stock
        v = fr[groups].to_numpy()[rows_, code.clip(0)]
        return pd.DataFrame(np.where(code >= 0, v, np.nan), index=r.index, columns=stocks)
    Pc = (1 + r.fillna(0)).cumprod()
    for n in (5, 20, 60):
        yield f"C_rel_{n}", Pc / Pc.shift(n) - 1 - by_sector(sidx / sidx.shift(n) - 1)
    for n in (20, 60, 120):
        yield f"C_sector_ret_{n}", by_sector(sidx / sidx.shift(n) - 1)
    # D. corporate facts
    divs = w["dividend"][stocks].fillna(0)
    yield "D_div_yield_252", divs.rolling(252, min_periods=1).sum() / w["close"][stocks]
    idx = pd.DataFrame(np.arange(len(r))[:, None].repeat(len(stocks), 1), index=r.index, columns=stocks, dtype=float)
    last_div = idx.where(divs > 0).ffill()
    yield "D_since_div", idx - last_div
    spl = w["split_ratio"][stocks].fillna(1.0)
    last_split = idx.where(spl != 1.0).ffill()
    yield "D_since_split", idx - last_split
    yield "D_reverse_split_252", (spl < 1.0).astype(float).rolling(252, min_periods=1).max()
    first = pd.to_datetime(sec_info.reindex(stocks)["first"])
    age = pd.DataFrame({t: (r.index - first[t]).days for t in stocks}, index=r.index) / 365.25
    yield "D_age_years", age


def build_features() -> None:
    from research.quant.src.data.load import load_bars
    from research.quant.src.data.panel import load_grid
    mkt = config.market()
    c = config.cfg()
    i0, i1 = config.date("insample_start"), config.date("insample_end")
    panel = pd.read_parquet(config.path("panel"), columns=["date", "ticker", "sector", "fwd_cc_5_xs", "fwd_cc_20_xs"])
    stocks = sorted(panel.ticker.unique())
    etfs = list(config.mkt()["sector_etfs"])
    w = load_grid(c["dates"]["lookback_start"], i1, stocks + etfs)
    univ = panel.assign(u=True).pivot(index="date", columns="ticker", values="u").reindex(w["ret_tr"].index).fillna(False).astype(bool)
    if mkt == "ca":
        sector = panel.pivot(index="date", columns="ticker", values="sector").reindex(w["ret_tr"].index).ffill()
    else:
        from research.quant.src.signals.residuals import nearest_etf
        sector = nearest_etf(w["ret_tr"][stocks], w["ret_tr"][etfs])
    sec_info = pd.read_parquet(config.path("derived") / "securities.parquet").set_index("ticker")
    # row positions of panel rows inside the wide grid
    di = pd.Index(w["ret_tr"].index).get_indexer(panel.date)
    ti = pd.Index(stocks).get_indexer(panel.ticker)
    assert (di >= 0).all() and (ti >= 0).all()
    out = {"date": panel.date.to_numpy(), "ticker": panel.ticker.to_numpy(),
           "fwd_cc_5_xs": panel.fwd_cc_5_xs.to_numpy(np.float32), "fwd_cc_20_xs": panel.fwd_cc_20_xs.to_numpy(np.float32)}
    for name, fr in feature_frames(w, stocks, univ, sector, sec_info):
        a = fr.reindex(index=w["ret_tr"].index, columns=stocks).to_numpy(dtype=np.float64)[di, ti]
        a[~np.isfinite(a)] = np.nan
        out[name] = a.astype(np.float32)
        print(f"{name}: coverage {np.isfinite(a).mean():.3f}", flush=True)
    df = pd.DataFrame(out)
    df.to_parquet(FEAT_FILE[mkt], index=False)
    print(f"wrote {FEAT_FILE[mkt]}: {len(df):,} rows, {df.shape[1] - 4} features")


# ---- statistics ---------------------------------------------------------------------------------
def ic_series(df: pd.DataFrame, cols: list, label: str) -> pd.DataFrame:
    """Daily Spearman IC of each column with the label (pairs with both values, >= MIN_NAMES)."""
    df = df.sort_values("date")
    d = df.date.to_numpy()
    starts = np.r_[0, np.flatnonzero(d[1:] != d[:-1]) + 1, len(d)]
    Y = df[label].to_numpy(np.float64)
    X = df[cols].to_numpy(np.float64)
    res = np.full((len(starts) - 1, len(cols)), np.nan)
    for k in range(len(starts) - 1):
        a, b = starts[k], starts[k + 1]
        y = Y[a:b]
        oky = np.isfinite(y)
        for j in range(len(cols)):
            x = X[a:b, j]
            m = oky & np.isfinite(x)
            if m.sum() >= MIN_NAMES:
                rx, ry = rankdata(x[m]), rankdata(y[m])
                sx, sy = rx.std(), ry.std()
                if sx > 0 and sy > 0:
                    res[k, j] = ((rx - rx.mean()) * (ry - ry.mean())).mean() / (sx * sy)
    return pd.DataFrame(res, index=pd.DatetimeIndex(d[starts[:-1]]), columns=cols)


def rank_features(df: pd.DataFrame, cols: list) -> np.ndarray:
    """Per-date rank to (-0.5, 0.5); missing -> 0 (as rank_normalize)."""
    out = np.zeros((len(df), len(cols)), np.float32)
    g = df.groupby("date", sort=False)
    for j, c in enumerate(cols):
        r = g[c].rank()
        n = g[c].transform("count")
        out[:, j] = ((r - (n + 1) / 2) / (n + 1)).fillna(0.0).to_numpy(np.float32)
    return out


def feature_cols(df):
    return [c for c in df.columns if c[:2] in ("A_", "B_", "C_", "D_")]


# ---- stage 1 ------------------------------------------------------------------------------------
def discover() -> None:
    import lightgbm as lgb
    from research.quant.src.eval import registry
    OUT.mkdir(parents=True, exist_ok=True)
    ca = pd.read_parquet(FEAT_FILE["ca"])
    cols = feature_cols(ca)
    d = ca[(ca.date >= DISC[0]) & (ca.date <= DISC[1])]
    rows = []
    for h in HORIZONS:
        ic = ic_series(d, cols, f"fwd_cc_{h}_xs")
        ic.to_parquet(OUT / f"disc_ic_h{h}.parquet")
        for c in cols:
            t = nw_mean(ic[c], h)
            rows.append(dict(feature=c, h=h, ic=t.estimate, t=t.t, p=t.p, n=t.n))
        print(f"h={h}: {len(cols)} features scored", flush=True)
    tab = pd.DataFrame(rows)
    tab["test"] = tab.feature + "|h" + tab.h.astype(str)
    bh = bh_fdr(tab.set_index("test").p, Q_DISC)
    tab["p_bh"] = tab.test.map(bh.p_bh)
    tab["survivor"] = tab.test.map(bh.reject).astype(bool) & (tab.t.abs() >= T_DISC)
    tab["sign"] = np.sign(tab.ic)
    tab.to_csv(OUT / "stage1.csv", index=False)
    # frozen LightGBM models on per-date ranked features
    X = rank_features(ca, cols)
    models = {}
    for h in HORIZONS:
        y = ca.groupby("date")[f"fwd_cc_{h}_xs"].rank(pct=True).to_numpy() - 0.5
        tr = ((ca.date >= TRAIN[0]) & (ca.date <= TRAIN[1])).to_numpy() & np.isfinite(y)
        st = ((ca.date >= STOP[0]) & (ca.date <= STOP[1])).to_numpy() & np.isfinite(y)
        dtr = lgb.Dataset(X[tr], y[tr], feature_name=cols, free_raw_data=True)
        dst = lgb.Dataset(X[st], y[st], reference=dtr)
        mdl = lgb.train(LGB_PARAMS, dtr, num_boost_round=1000, valid_sets=[dst],
                        callbacks=[lgb.early_stopping(50, verbose=False)])
        mdl.save_model(str(OUT / f"lgb_h{h}.txt"))
        models[h] = mdl.best_iteration
        print(f"LightGBM h={h}: best iteration {mdl.best_iteration}", flush=True)
    surv = tab[tab.survivor]
    json.dump(dict(n_tests=len(tab), survivors=surv[["feature", "h", "sign", "ic", "t", "p_bh"]].to_dict("records"),
                   models=models), open(OUT / "stage1.json", "w"), indent=1, default=float)
    reg_rows = [dict(id=f"C10-S1-h{h}", phase=10, family="mining:stage1", description=f"Stage 1 discovery, {len(cols)} features, h={h}",
                     parameters=f"Canada {DISC[0].date()}..{DISC[1].date()}; BH q={Q_DISC} over {len(tab)} tests and |t|>={T_DISC}")
                for h in HORIZONS]
    registry.register(reg_rows)
    for h in HORIZONS:
        s = tab[(tab.h == h)]
        registry.record(f"C10-S1-h{h}", n_obs=len(s), result="screen",
                        notes=f"{int(s.survivor.sum())} survivors of {len(s)} (BH over {len(tab)} incl. both horizons); "
                              f"family row, no p-value (not part of later BH)")
    print(f"Stage 1: {int(tab.survivor.sum())} survivors of {len(tab)} tests")
    print(surv.sort_values("t", key=abs, ascending=False)[["feature", "h", "ic", "t", "p_bh"]].to_string(index=False))


# ---- stage 2 ------------------------------------------------------------------------------------
def _model_pred(X, h):
    import lightgbm as lgb
    mdl = lgb.Booster(model_file=str(OUT / f"lgb_h{h}.txt"))
    return mdl.predict(X, num_iteration=mdl.best_iteration or None)


def holm(p: pd.Series) -> pd.Series:
    p = p.sort_values()
    m = len(p)
    adj = np.maximum.accumulate([(m - i) * v for i, v in enumerate(p.to_numpy())])
    return pd.Series(np.minimum(adj, 1.0), index=p.index)


def validate() -> None:
    s1 = json.load(open(OUT / "stage1.json"))
    surv = pd.DataFrame(s1["survivors"])
    tests = [dict(test=f"{r.feature}|h{int(r.h)}", kind="feature", feature=r.feature, h=int(r.h), sign=float(r.sign))
             for r in surv.itertuples()] if len(surv) else []
    tests += [dict(test=f"LGB|h{h}", kind="model", feature=f"lgb_h{h}", h=h, sign=1.0) for h in HORIZONS]
    rows = []
    for mkt, (a, b) in (("ca", VAL_CA), ("us", VAL_US)):
        df = pd.read_parquet(FEAT_FILE[mkt])
        cols = feature_cols(df)
        df = df[(df.date >= a) & (df.date <= b)].reset_index(drop=True)
        X = rank_features(df, cols)
        for h in HORIZONS:
            df[f"lgb_h{h}"] = _model_pred(X, h)
        del X
        for t in tests:
            ic = ic_series(df, [t["feature"]], f"fwd_cc_{t['h']}_xs")[t["feature"]]
            r = nw_mean(ic * t["sign"], t["h"])
            p1 = r.p / 2 if r.t > 0 else 1 - r.p / 2
            rows.append(dict(market=mkt, **t, ic_signed=r.estimate, t=r.t, p_one=p1, n=r.n))
        print(f"{mkt}: {len(tests)} tests", flush=True)
    tab = pd.DataFrame(rows)
    tab["p_holm"] = np.nan
    for mkt in ("ca", "us"):
        k = tab.market == mkt
        tab.loc[k, "p_holm"] = tab[k].set_index("test").p_one.pipe(holm).reindex(tab[k].test).to_numpy()
    tab["passed"] = tab.p_holm < ALPHA_VAL
    conf = tab.pivot(index="test", columns="market", values="passed").all(axis=1)
    tab["confirmed"] = tab.test.map(conf)
    tab.to_csv(OUT / "stage2.csv", index=False)
    record_stage2(tab)
    print(tab.to_string(index=False))
    print("confirmed:", list(conf[conf].index))


def record_stage2(tab: pd.DataFrame) -> None:
    import os
    from research.quant.src.eval import registry
    for mkt in ("ca", "us"):
        os.environ["QUANT_MARKET"] = mkt
        k = tab[tab.market == mkt]
        registry.register([dict(id=f"C10-V-{t}", phase=10, family="mining:stage2", description=f"Stage 2 validation of {t}",
                                parameters=f"sign fixed in Stage 1; one-sided Holm over {len(k)} tests") for t in k.test])
        for r in k.itertuples():
            registry.record(f"C10-V-{r.test}", n_obs=r.n, stat=f"{r.ic_signed:.5f}", t_stat=f"{r.t:.3f}",
                            p_value=f"{r.p_one:.6g}", ic_mean=f"{r.ic_signed:.5f}",
                            result="confirmed" if r.confirmed else "rejected",
                            notes=f"p_holm={r.p_holm:.4f}; pass_this_market={bool(r.passed)}")


# ---- stage 3 ------------------------------------------------------------------------------------
def trade() -> None:
    from research.quant.src.data.panel import load_grid
    from research.quant.src.phase9_combine import simulate
    mkt = config.market()
    s2 = pd.read_csv(OUT / "stage2.csv")
    conf = s2[s2.confirmed & (s2.market == mkt)]
    feats = conf[conf.kind == "feature"]
    mods = conf[conf.kind == "model"]
    a, b = VAL_CA if mkt == "ca" else VAL_US
    df = pd.read_parquet(FEAT_FILE[mkt])
    cols = feature_cols(df)
    df = df[(df.date >= a) & (df.date <= b)].reset_index(drop=True)
    comps = {}
    if len(feats):
        R = rank_features(df, list(feats.feature))
        comps["features"] = (R * feats.sign.to_numpy()[None, :]).mean(axis=1)
    if len(mods):
        X = rank_features(df, cols)
        for r in mods.itertuples():
            comps[r.test] = _model_pred(X, int(r.h))
    if not comps:
        print("nothing confirmed: no trade test"); return
    stocks = sorted(df.ticker.unique())
    bench = config.cfg()["benchmark"]
    w = load_grid(config.cfg()["dates"]["lookback_start"], b, stocks + [bench])
    univ = df.assign(u=True).pivot(index="date", columns="ticker", values="u").fillna(False).astype(bool)
    res = {}
    for name, s in comps.items():
        S = df.assign(S=s).pivot(index="date", columns="ticker", values="S")
        sim = simulate(S, univ, w, stocks, 0.70, a, b)
        x = sim.net_long - w["ret_tr"][bench].reindex(sim.index).fillna(0)
        t = nw_mean(x, 20)
        res[name] = dict(net_excess_bps=t.estimate * 1e4, t=t.t, gross_bps=(sim.gross_long - w["ret_tr"][bench].reindex(sim.index).fillna(0)).mean() * 1e4,
                         cost_bps=sim.cost_long.mean() * 1e4, names=sim.n_long.mean(), pass_=bool(t.estimate > 0 and t.t >= T_TRADE))
        x.to_frame("net_excess").to_parquet(OUT / f"stage3_{mkt}_{name.replace('|', '_')}.parquet")
    json.dump(res, open(OUT / f"stage3_{mkt}.json", "w"), indent=1)
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    {"features": build_features, "discover": discover, "validate": validate, "trade": trade}[sys.argv[1]]()
