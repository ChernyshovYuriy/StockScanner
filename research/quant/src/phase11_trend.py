"""Phase 11: cross-asset time-series trend on US-listed ETFs, judged as a diversifier next to XIU
(pre-registered in docs/PLAN.md, Phase 11).

Usage: python -m research.quant.src.phase11_trend
"""
from __future__ import annotations

import duckdb
import numpy as np
import pandas as pd
from scipy import stats

from research.quant.src import config
from research.quant.src.eval import registry
from research.quant.src.eval.stats import nw_mean

Q = config.ROOT / "research" / "quant"
GROUPS = {
    "commodity": ["GLD", "SLV", "PPLT", "USO", "UNG", "URA", "DBA", "DBC", "GDX", "SIL", "XME", "COPX", "LIT", "OIH"],
    "rates": ["TLT", "IEF", "SHY", "TIP", "LQD", "HYG"],
    "fx": ["UUP", "FXC", "FXE", "FXY", "FXA"],
    "equity": ["EEM", "EFA", "EWC", "EWJ", "FXI", "IWM", "QQQ", "MTUM", "USMV", "IWD", "IWF"],
    "sector": ["XLE", "XLB", "XLF", "XLK", "XLU", "XLV", "XLY", "XLP", "XLI", "KRE", "SMH", "XBI"],
}
ETFS = [f"{t}.US" for g in GROUPS.values() for t in g]
GROUP_OF = {f"{t}.US": g for g, ts in GROUPS.items() for t in ts}
MIN_HIST, VOL_N, TARGET_VOL = 260, 60, 0.10
BOOK = 1e6
START, END = "2008-01-02", "2025-11-28"
HOLD_START, HOLD_END = "2025-12-01", "2026-11-30"
VARIANTS = {
    "C11-01": dict(desc="Trend long/short, signal mean sign(21,63,252), group-equal risk, 10% vol, gross<=2x",
                   lookbacks=(21, 63, 252), long_only=False, cap=2.0),
    "C11-02": dict(desc="Trend long-only (negative signal = cash), same signal and scaling, gross<=1x",
                   lookbacks=(21, 63, 252), long_only=True, cap=1.0),
    "C11-03": dict(desc="Trend long/short, 12-month sign only, group-equal risk, 10% vol, gross<=2x",
                   lookbacks=(252,), long_only=False, cap=2.0),
}


def load():
    con = duckdb.connect(str(Q / "data" / "eodhd_xasset.duckdb"), read_only=True)
    b = con.execute("SELECT ticker, date, close, volume FROM bars").df()
    con.close()
    b["date"] = pd.to_datetime(b.date)
    ret = pd.read_parquet(Q / "data" / "xasset_returns.parquet")[ETFS]
    ret.index = pd.to_datetime(ret.index)
    dv = b.assign(dv=b.close * b.volume).pivot(index="date", columns="ticker", values="dv").reindex(ret.index)[ETFS]
    adv = dv.rolling(60, min_periods=20).median()
    con = duckdb.connect(str(Q / "data" / "eodhd_canada.duckdb"), read_only=True)
    xiu = con.execute("SELECT date, adjusted_close FROM prices WHERE ticker='XIU.TO' ORDER BY date").df()
    con.close()
    con = duckdb.connect(str(Q / "data" / "eodhd_us.duckdb"), read_only=True)
    spy = con.execute("SELECT date, adjusted_close FROM prices WHERE ticker='SPY.US' ORDER BY date").df()
    con.close()
    xiu = xiu.set_index(pd.to_datetime(xiu.date)).adjusted_close
    spy = spy.set_index(pd.to_datetime(spy.date)).adjusted_close
    return ret, adv, xiu, spy


def targets(ret: pd.DataFrame, lookbacks, long_only: bool, cap: float) -> dict:
    """Target weights (fraction of NAV) decided at each month's last session, from data up to it."""
    px = (1 + ret.fillna(0)).cumprod()
    nobs = ret.notna().cumsum()
    vol = ret.rolling(VOL_N, min_periods=40).std() * np.sqrt(252)
    month_end = ret.index.to_series().groupby(ret.index.to_period("M")).max()
    out = {}
    for T in month_end:
        if T < pd.Timestamp("2007-12-01"):
            continue
        i = ret.index.get_loc(T)
        ok = (nobs.loc[T] >= MIN_HIST) & vol.loc[T].notna()
        names = ok[ok].index
        if len(names) == 0:
            continue
        s = sum(np.sign(px.loc[T, names] / px.iloc[i - lb][names] - 1) for lb in lookbacks) / len(lookbacks)
        if long_only:
            s = s.clip(lower=0)
        raw = s / vol.loc[T, names]
        for g in GROUPS:
            m = [n for n in names if GROUP_OF[n] == g]
            risk = (raw[m].abs() * vol.loc[T, m]).sum()
            if risk > 0:
                raw[m] = raw[m] / risk
        if (raw != 0).sum() == 0:
            out[T] = pd.Series(0.0, index=ETFS)
            continue
        cov = ret[names].iloc[i - VOL_N + 1:i + 1].fillna(0).cov() * 252
        book_vol = float(np.sqrt(raw.values @ cov.values @ raw.values))
        w = raw * (TARGET_VOL / book_vol) if book_vol > 0 else raw * 0
        gross = w.abs().sum()
        if gross > cap:
            w *= cap / gross
        out[T] = w.reindex(ETFS).fillna(0.0)
    return out


def simulate(ret: pd.DataFrame, adv: pd.DataFrame, tgt: dict) -> pd.DataFrame:
    """Daily NAV path. Target set at month end T is traded at the close of the next session; weights
    drift between rebalances. Cash (1 - long exposure) earns SHY's return, a negative balance pays
    it + 1%/yr; shorts pay 1%/yr and their proceeds earn nothing."""
    r = ret.fillna(0.0)
    cash_r = r["SHY.US"]
    dates = r.index
    trade_on = {dates[dates.get_loc(T) + 1]: w for T, w in tgt.items() if dates.get_loc(T) + 1 < len(dates)}
    w = pd.Series(0.0, index=ETFS)
    rows = []
    for d in dates:
        rd = r.loc[d]
        long_x, short_x = w[w > 0].sum(), -w[w < 0].sum()
        cash = 1 - long_x
        fin = cash * cash_r[d] if cash >= 0 else cash * (cash_r[d] + 0.01 / 252)
        gross_ret = float((w * rd).sum())
        borrow = short_x * 0.01 / 252
        port = gross_ret + fin - borrow
        w = w * (1 + rd) / (1 + port)
        cost = 0.0
        turn = 0.0
        if d in trade_on:
            new = trade_on[d]
            dw = (new - w).abs()
            a = adv.loc[d].reindex(ETFS)
            base = np.where(a >= 1e8, 5e-4, 15e-4)
            impact = 5e-4 * (dw * BOOK / a.where(a > 0) * 100).fillna(0)
            cost = float((dw * (base + impact)).sum())
            turn = float(dw.sum())
            w = new.copy()
        rows.append((d, port - cost, cost, turn, cash_r[d], long_x, short_x))
    out = pd.DataFrame(rows, columns=["date", "ret", "cost", "turnover", "cash", "long", "short"]).set_index("date")
    return out


def stationary_boot_p(a: np.ndarray, b: np.ndarray, n: int = 10_000, block: float = 6, seed: int = 11) -> tuple:
    """One-sided p for Sharpe(b) > Sharpe(a) on paired monthly rows (centered stationary bootstrap)."""
    rng = np.random.default_rng(seed)
    T = len(a)
    sr = lambda x: x.mean() / x.std()
    obs = sr(b) - sr(a)
    diffs = np.empty(n)
    for k in range(n):
        idx = np.empty(T, dtype=int)
        j = rng.integers(T)
        for t in range(T):
            if t and rng.random() >= 1 / block:
                j = (j + 1) % T
            elif t:
                j = rng.integers(T)
            idx[t] = j
        diffs[k] = sr(b[idx]) - sr(a[idx])
    return obs, float(np.mean(diffs - obs >= obs))


def holm(p: pd.Series) -> pd.Series:
    order = p.sort_values()
    m = len(p)
    adj = np.maximum.accumulate([min(1.0, (m - i) * v) for i, v in enumerate(order.values)])
    return pd.Series(adj, index=order.index).reindex(p.index)


def monthly(x: pd.Series) -> pd.Series:
    return (1 + x).groupby(x.index.to_period("M")).prod() - 1


def main() -> None:
    registry.register([dict(id=cid, phase=11, family="trend:cross_asset_etf", description=v["desc"],
                            parameters="pre-registered docs/PLAN.md Phase 11") for cid, v in VARIANTS.items()])
    ret, adv, xiu_px, spy_px = load()
    xiu_d, spy_d = xiu_px.pct_change(), spy_px.pct_change()
    usdcad = 1 / (1 + ret["FXC.US"].fillna(0)) - 1          # CAD per USD, from FXC (USD per CAD)
    res, sims = [], {}
    for cid, v in VARIANTS.items():
        sim = simulate(ret, adv, targets(ret, v["lookbacks"], v["long_only"], v["cap"]))
        sims[cid] = sim
        ex = (sim.ret - sim.cash)
        main_ = ex.loc[START:END]
        t = nw_mean(main_, lags=21)
        h1, h2, post = (nw_mean(ex.loc[a:b], lags=21) for a, b in
                        (("2008-01-01", "2016-12-31"), ("2017-01-01", END), ("2013-01-01", END)))
        hold = ex.loc[HOLD_START:HOLD_END]
        # diversifier test (monthly, CAD)
        strat_cad = monthly(((1 + sim.ret) * (1 + usdcad) - 1).loc[START:END])
        xiu_m = monthly(xiu_d.loc[START:END].dropna())
        m = pd.concat([xiu_m.rename("xiu"), strat_cad.rename("strat")], axis=1).dropna()
        m["mix"] = 0.6 * m.xiu + 0.4 * m.strat
        d_sr, p_mix = stationary_boot_p(m.xiu.values, m["mix"].values)
        nav_x, nav_m = (1 + m.xiu).cumprod(), (1 + m["mix"]).cumprod()
        sr = lambda x: x.mean() / x.std() * np.sqrt(12)
        res.append(dict(
            id=cid, n=len(main_), ann_ex=main_.mean() * 252, vol=main_.std() * np.sqrt(252),
            sr=main_.mean() / main_.std() * np.sqrt(252), t=t.t, p_one=float(stats.norm.sf(t.t)),
            t_h1=h1.t, ex_h1=h1.estimate * 252, t_h2=h2.t, ex_h2=h2.estimate * 252,
            t_post=post.t, ex_post=post.estimate * 252,
            cost_yr=sim.cost.loc[START:END].sum() / ((pd.Timestamp(END) - pd.Timestamp(START)).days / 365.25),
            turn_yr=sim.turnover.loc[START:END].sum() / ((pd.Timestamp(END) - pd.Timestamp(START)).days / 365.25),
            avg_long=sim.long.loc[START:END].mean(), avg_short=sim.short.loc[START:END].mean(),
            corr_xiu=m.strat.corr(m.xiu),
            corr_spy=sim.ret.loc[START:END].corr(spy_d.reindex(sim.loc[START:END].index)),
            sr_xiu=sr(m.xiu), sr_mix=sr(m["mix"]), sr_strat_cad=sr(m.strat), p_mix=p_mix,
            ann_xiu=nav_x.iloc[-1] ** (12 / len(m)) - 1, ann_mix=nav_m.iloc[-1] ** (12 / len(m)) - 1,
            dd_xiu=float((nav_x / nav_x.cummax() - 1).min()), dd_mix=float((nav_m / nav_m.cummax() - 1).min()),
            y2008=float((1 + ex.loc["2008"]).prod() - 1), y2020=float((1 + ex.loc["2020"]).prod() - 1),
            y2022=float((1 + ex.loc["2022"]).prod() - 1),
            hold_ex=float((1 + hold).prod() - 1), hold_t=nw_mean(hold, lags=21).t,
            n_months=len(m)))
    tab = pd.DataFrame(res).set_index("id")
    tab["p_holm"] = holm(tab.p_one)
    tab["c1"] = (tab.p_holm < 0.05) & (tab.t >= 2)
    tab["c2"] = (tab.ex_h1 > 0) & (tab.ex_h2 > 0) & (tab.ex_post > 0)
    tab["c3"] = (tab.sr_mix > tab.sr_xiu) & (tab.p_mix < 0.05)
    tab["passed"] = tab.c1 & tab.c2 & tab.c3
    out = Q / "data" / "p11"
    out.mkdir(exist_ok=True)
    tab.to_csv(out / "results.csv")
    pd.DataFrame({cid: s.ret for cid, s in sims.items()}).to_parquet(out / "daily_returns.parquet")
    for cid, r in tab.iterrows():
        registry.record(cid, n_obs=int(r.n), stat=f"{r.ann_ex:.5f}", t_stat=f"{r.t:.3f}", p_value=f"{r.p_one:.6g}",
                        result="promoted" if r.passed else "rejected",
                        notes=(f"p_holm={r.p_holm:.4f}; SR={r.sr:.2f}; halves t={r.t_h1:.2f}/{r.t_h2:.2f}; "
                               f"2013+ t={r.t_post:.2f}; mix SR {r.sr_mix:.2f} vs XIU {r.sr_xiu:.2f} p={r.p_mix:.3f}; "
                               f"corr XIU {r.corr_xiu:.2f}; holdout excess {r.hold_ex * 100:.1f}% (t {r.hold_t:.2f})"))
    pd.set_option("display.width", 250)
    print(tab.T.to_string())


if __name__ == "__main__":
    main()
