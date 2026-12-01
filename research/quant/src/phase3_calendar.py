"""
Phase 3: calendar and sequence patterns. Plan: docs/PLAN.md (Phase 3). Every candidate is
registered in registry/candidates.csv before anything is computed; thresholds are fixed in
the plan and not tuned here.

Usage: python -m research.quant.src.phase3_calendar   -> reports/03_calendar.md, figs, registry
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
from research.quant.src.eval import registry, series
from research.quant.src.eval.stats import bh_fdr, nw_dummy, nw_mean
from research.quant.src.signals.calendar import session_attributes

PHASE = "3"
LAGS = 5
MIN_NAMES = 5                   # stock patterns: days with at least this many pattern stocks
LIQUID_DV = float(config.mkt()["liquid_sub_dv"])          # liquid sub-universe: 60-day median $ volume
XIU_COST = config.mkt()["bench_cost_bps"] / 1e4           # round trip for market-level timing in the benchmark
Q_FDR, T_MIN, YEARS_MIN, T_LIQ = 0.10, 3.0, 6, 2.0
HALF_SPLIT = pd.Timestamp("2021-06-01")
DOW = ["Mon", "Tue", "Wed", "Thu", "Fri"]
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

# ---- candidates (ids fixed in docs/PLAN.md) ------------------------------------------------
MARKET: List[dict] = (
    [dict(id=f"C3-{i + 1:02d}", kind="dow", value=i, family="calendar:day_of_week",
          description=f"Market (EW universe) return on {d} vs other days", parameters=f"dow={d}")
     for i, d in enumerate(DOW)]
    + [dict(id="C3-06", kind="tom", family="calendar:turn_of_month",
            description="Market return on the last session of a month + first 3 of the next vs other days",
            parameters="window=-1..+3")]
    + [dict(id=f"C3-{7 + i:02d}", kind="month", value=i + 1, family="calendar:month_of_year",
            description=f"Market return in {m} vs other months", parameters=f"month={m}")
       for i, m in enumerate(MONTHS)]
    + [dict(id="C3-19", kind="pre_holiday", family="calendar:holiday",
            description="Market return on the session before a TSX holiday vs other days", parameters=""),
       dict(id="C3-20", kind="post_holiday", family="calendar:holiday",
            description="Market return on the session after a TSX holiday vs other days", parameters=""),
       dict(id="C3-21", kind="overnight", family="calendar:overnight_intraday",
            description="Market overnight (close->open) minus intraday (open->close) return", parameters="EW daily"),
       dict(id="C3-22", kind="mkt_down3", family="sequence:market",
            description="Market down 3 sessions in a row -> market return close T+1 -> T+2 vs other days",
            parameters="streak>=3"),
       dict(id="C3-23", kind="mkt_up3", family="sequence:market",
            description="Market up 3 sessions in a row -> market return close T+1 -> T+2 vs other days",
            parameters="streak>=3")]
)
PATTERNS = [
    ("down3", "3+ consecutive down days", "down_streak>=3"),
    ("up3", "3+ consecutive up days", "up_streak>=3"),
    ("down5", "5+ consecutive down days", "down_streak>=5"),
    ("up5", "5+ consecutive up days", "up_streak>=5"),
    ("bigdown", "big down day", "ret_z<-2"),
    ("bigup", "big up day", "ret_z>2"),
    ("gapdown", "gap down at the open of T", "gap_z<-2"),
    ("gapup", "gap up at the open of T", "gap_z>2"),
    ("downvol", "down day on heavy volume", "ret<0 & volume_shock>=2"),
    ("upvol", "up day on heavy volume", "ret>0 & volume_shock>=2"),
]
OUTCOMES = [("fwd_cc_1", "close T+1 -> close T+2"), ("fwd_oc_1", "open T+1 -> close T+1")]
STOCK: List[dict] = []
_n = 24
for key, text, rule in PATTERNS:
    for out, otext in OUTCOMES:
        STOCK.append(dict(id=f"C3-{_n:02d}", kind=key, outcome=out, family="sequence:stock",
                          description=f"Stock {text} -> {otext} return minus universe mean",
                          parameters=f"{rule}; outcome={out}"))
        _n += 1
# POST HOC (registered after seeing C3-21's result, so counted in the BH denominator and labelled):
POSTHOC: List[dict] = [dict(id="C3-44", kind="xiu_overnight", family="calendar:overnight_intraday",
                            description="POST HOC: XIU overnight (close->open) minus intraday (open->close) return",
                            parameters="XIU.TO daily; added after C3-21")]
ALL = MARKET + STOCK + POSTHOC
assert len(ALL) == 44 and ALL[-1]["id"] == "C3-44"
# QUANT_ONLY=id,id,...: test only these pre-registered candidates (the US replication's subset)
ONLY = {x for x in os.environ.get("QUANT_ONLY", "").split(",") if x}
if ONLY:
    MARKET, STOCK, POSTHOC = ([c for c in g if c["id"] in ONLY] for g in (MARKET, STOCK, POSTHOC))
    ALL = MARKET + STOCK + POSTHOC


def pattern_mask(p: pd.DataFrame, key: str) -> pd.Series:
    return {
        "down3": p.down_streak >= 3, "up3": p.up_streak >= 3,
        "down5": p.down_streak >= 5, "up5": p.up_streak >= 5,
        "bigdown": p.ret_z < -2, "bigup": p.ret_z > 2,
        "gapdown": p.gap_z < -2, "gapup": p.gap_z > 2,
        "downvol": (p.mom_1 < 0) & (p.volume_shock >= 2), "upvol": (p.mom_1 > 0) & (p.volume_shock >= 2),
    }[key].fillna(False)


# ---- helpers ------------------------------------------------------------------------------------
def runs(mask: pd.Series) -> int:
    m = mask.astype(bool).to_numpy()
    return int(m[0] + np.sum(m[1:] & ~m[:-1])) if len(m) else 0


def yearly_signs_dummy(y: pd.Series, d: pd.Series) -> pd.Series:
    df = pd.DataFrame({"y": y, "d": d}).dropna()
    g = df.groupby(df.index.year)
    return g.apply(lambda x: x.y[x.d == 1].mean() - x.y[x.d == 0].mean())


def market_test(c: dict, mkt: pd.DataFrame, att: pd.DataFrame, mkt_liq: pd.DataFrame) -> dict:
    if c["kind"] in ("overnight", "xiu_overnight"):
        if c["kind"] == "overnight":
            y, y_liq = mkt.overnight - mkt.intraday, mkt_liq.overnight - mkt_liq.intraday
        else:   # XIU is one liquid instrument: its own series is also its "liquid" check
            y = mkt.xiu_overnight - mkt.xiu_intraday
            y_liq = y
        r, r_liq, r_x = nw_mean(y, LAGS), nw_mean(y_liq, LAGS), None
        if c["kind"] == "overnight":
            series.save(c["id"], y, y_liq, net=y - XIU_COST, lags=LAGS)
        yearly = y.groupby(y.index.year).mean()
        h1, h2 = y[y.index < HALF_SPLIT].mean(), y[y.index >= HALF_SPLIT].mean()
        cost_per_day = XIU_COST        # capturing overnight instead of intraday = 1 round trip a day
        n_eff = int(y.notna().sum())
    else:
        if c["kind"] in ("mkt_down3", "mkt_up3"):
            ret = mkt.ew
            s = (ret < 0) if c["kind"] == "mkt_down3" else (ret > 0)
            streak = s.astype(int).groupby((~s).cumsum()).cumsum()
            d = (streak >= 3).astype(float)
            y, y_liq, yx = ret.shift(-2), mkt_liq.ew.shift(-2), mkt.xiu.shift(-2)   # close T+1 -> T+2
        else:
            d = {"dow": att.dow == c.get("value"), "tom": att.tom, "month": att.month == c.get("value"),
                 "pre_holiday": att.pre_holiday, "post_holiday": att.post_holiday}[c["kind"]].astype(float)
            y, y_liq, yx = mkt.ew, mkt_liq.ew, mkt.xiu
        r, r_liq, r_x = nw_dummy(y, d, LAGS), nw_dummy(y_liq, d, LAGS), nw_dummy(yx, d, LAGS)
        yearly = yearly_signs_dummy(y, d)
        lo, hi = y.index < HALF_SPLIT, y.index >= HALF_SPLIT
        h1 = y[lo & (d == 1)].mean() - y[lo & (d == 0)].mean()
        h2 = y[hi & (d == 1)].mean() - y[hi & (d == 0)].mean()
        n_eff = int(d.sum())
        cost_per_day = XIU_COST * runs(d == 1) / max(n_eff, 1)
    return dict(r=r, r_liq=r_liq, r_x=r_x, yearly=yearly, h1=h1, h2=h2, cost=cost_per_day, n_eff=n_eff)


def stock_test(c: dict, p: pd.DataFrame) -> dict:
    out = c["outcome"]
    q = p if out == "fwd_cc_1" else p[p.fwd_open_copied != 1]
    q = q[q[out].notna()]
    m = pattern_mask(q, c["kind"])

    def excess(frame, mask):
        all_mean = frame.groupby("date")[out].mean()
        g = frame[mask].groupby("date")[out]
        pm, n = g.mean(), g.size()
        return (pm - all_mean.reindex(pm.index))[n >= MIN_NAMES]

    x = excess(q, m)
    liq = q.dollar_vol_60 >= LIQUID_DV
    x_liq = excess(q[liq], m[liq])
    day_cost = q[m].groupby("date").cost_bps.mean().reindex(x.index) / 1e4
    series.save(c["id"], x, x_liq, net=x - day_cost, lags=LAGS)
    yearly = x.groupby(x.index.year).mean()
    cost = q.loc[m, "cost_bps"].mean() / 1e4
    return dict(r=nw_mean(x, LAGS), r_liq=nw_mean(x_liq, LAGS), r_x=None, yearly=yearly,
                h1=x[x.index < HALF_SPLIT].mean(), h2=x[x.index >= HALF_SPLIT].mean(),
                cost=cost, n_eff=int(m.sum()), days=int(len(x)))


def verdict(c: dict, res: dict, p_bh: float, reject: bool) -> tuple:
    r = res["r"]
    sgn = np.sign(r.estimate)
    years_same = int((np.sign(res["yearly"].dropna()) == sgn).sum())
    n_years = int(res["yearly"].notna().sum())
    halves_ok = np.sign(res["h1"]) == sgn and np.sign(res["h2"]) == sgn
    liq_ok = np.sign(res["r_liq"].estimate) == sgn and abs(res["r_liq"].t) >= T_LIQ
    edge = abs(r.estimate) - res["cost"]
    fails = []
    if not reject:
        fails.append(f"BH q={Q_FDR} not met (p_bh={p_bh:.3f})")
    if not abs(r.t) >= T_MIN:
        fails.append(f"|t|={abs(r.t):.2f} < {T_MIN}")
    if years_same < YEARS_MIN:
        fails.append(f"same sign {years_same}/{n_years} years")
    if not halves_ok:
        fails.append("halves disagree")
    if not liq_ok:
        fails.append(f"liquid sub-universe t={res['r_liq'].t:.2f}")
    if not edge > 0:
        fails.append(f"edge after costs {edge * 1e4:.1f} bps")
    return ("promoted" if not fails else "rejected"), fails, years_same, n_years, halves_ok, edge


def market_daily(p: pd.DataFrame) -> pd.DataFrame:
    g = p.groupby("date")
    return pd.DataFrame({"ew": g.mom_1.mean(), "overnight": g.overnight_ret.mean(),
                         "intraday": g.intraday_ret.mean(), "xiu": g.bench_ret.first()})


# ---- run ----------------------------------------------------------------------------------------
def main() -> None:
    reg_rows = [{k: c[k] for k in ("id", "family", "description", "parameters")} | {"phase": PHASE} for c in ALL]
    registry.register(reg_rows)

    cols = ["date", "ticker", "mom_1", "overnight_ret", "intraday_ret", "bench_ret", "fwd_cc_1", "fwd_oc_1",
            "fwd_open_copied", "down_streak", "up_streak", "ret_z", "gap_z", "volume_shock", "dollar_vol_60",
            "cost_bps"]
    p = pd.read_parquet(config.path("panel"), columns=cols)
    assert p.date.max() <= config.date("insample_end")
    mkt = market_daily(p)
    mkt_liq = market_daily(p[p.dollar_vol_60 >= LIQUID_DV])
    from research.quant.src.data.load import load_bars
    x = load_bars(str(mkt.index.min().date()), None, columns=["open", "close", "prev_close", "split_ratio", "dividend"],
                  universe_only=False)
    x = x[x.ticker == config.cfg()["benchmark"]].set_index("date")
    mkt["xiu_overnight"] = (x.open * x.split_ratio + x.dividend) / x.prev_close - 1
    mkt["xiu_intraday"] = x.close / x.open - 1
    att = session_attributes(mkt.index)

    results: Dict[str, dict] = {}
    for c in MARKET + POSTHOC:
        results[c["id"]] = market_test(c, mkt, att, mkt_liq)
    for c in STOCK:
        results[c["id"]] = stock_test(c, p)

    # BH across the whole registry (cumulative: every tested candidate, all phases)
    reg = registry.load()
    pv = pd.Series({cid: res["r"].p for cid, res in results.items()})
    prior = reg[(reg.phase != PHASE) & reg.p_value.notna()].set_index("id").p_value.astype(float)
    allp = pd.concat([prior, pv])
    bh = bh_fdr(allp, Q_FDR)

    rows = []
    for c in ALL:
        res = results[c["id"]]
        r = res["r"]
        v, fails, ys, ny, hok, edge = verdict(c, res, bh.p_bh[c["id"]], bool(bh.reject[c["id"]]))
        notes = (f"ci=[{r.ci_low * 1e4:.1f},{r.ci_high * 1e4:.1f}]bps; p_bh={bh.p_bh[c['id']]:.3f}; "
                 f"years_same={ys}/{ny}; halves_ok={hok}; t_liquid={res['r_liq'].t:.2f}; "
                 f"edge_after_cost={edge * 1e4:.1f}bps" + ("; " + "; ".join(fails) if fails else ""))
        registry.record(c["id"], n_obs=r.n, stat=f"{r.estimate:.6f}", t_stat=f"{r.t:.3f}", p_value=f"{r.p:.6g}",
                        result=v, notes=notes)
        rows.append(dict(id=c["id"], description=c["description"], n=r.n, n_pattern=res["n_eff"],
                         est_bps=r.estimate * 1e4, ci_lo=r.ci_low * 1e4, ci_hi=r.ci_high * 1e4, t=r.t, p=r.p,
                         p_bh=bh.p_bh[c["id"]], years=f"{ys}/{ny}", halves=hok, t_liq=res["r_liq"].t,
                         xiu_bps=(res["r_x"].estimate * 1e4 if res.get("r_x") is not None else np.nan),
                         cost_bps=res["cost"] * 1e4, edge_bps=edge * 1e4, verdict=v,
                         why="; ".join(fails)))
    tab = pd.DataFrame(rows).set_index("id")
    write_report(tab, mkt, att, results, len(allp))


def write_report(tab: pd.DataFrame, mkt: pd.DataFrame, att: pd.DataFrame, results: dict, n_registry: int) -> None:
    figs = config.path("reports") / "figs"
    figs.mkdir(parents=True, exist_ok=True)
    full = not ONLY
    if full:
        _figures(tab, figs)
    _write(tab, mkt, results, n_registry, full)


def _figures(tab, figs) -> None:
    fig, axes = plt.subplots(1, 3, figsize=(15, 4))
    for ax, ids, labels, title in [
        (axes[0], [f"C3-{i:02d}" for i in range(1, 6)], DOW, "Day of week"),
        (axes[1], [f"C3-{i:02d}" for i in range(7, 19)], MONTHS, "Month of year"),
        (axes[2], ["C3-06", "C3-19", "C3-20", "C3-22", "C3-23"], ["TOM", "pre-hol", "post-hol", "mkt dn3", "mkt up3"],
         "Turn of month, holidays, market streaks")]:
        t = tab.loc[ids]
        ax.bar(labels, t.est_bps, yerr=[t.est_bps - t.ci_lo, t.ci_hi - t.est_bps], capsize=3, color="#4C72B0")
        ax.axhline(0, color="black", lw=0.8)
        ax.set_title(title)
        ax.set_ylabel("effect day minus other days, bps/day (EW universe)")
        ax.tick_params(axis="x", rotation=45)
    fig.tight_layout()
    fig.savefig(figs / "03_calendar_market.png", dpi=120)
    plt.close(fig)
    st = tab.loc[[c["id"] for c in STOCK]]
    fig, ax = plt.subplots(figsize=(12, 4.5))
    xpos = np.arange(len(st))
    ax.bar(xpos, st.est_bps, yerr=[st.est_bps - st.ci_lo, st.ci_hi - st.est_bps], capsize=3,
           color=["#4C72B0" if i % 2 == 0 else "#DD8452" for i in range(len(st))])
    ax.set_xticks(xpos, [f"{c['kind']}\n{'cc' if c['outcome'] == 'fwd_cc_1' else 'oc'}" for c in STOCK], fontsize=8)
    ax.axhline(0, color="black", lw=0.8)
    ax.set_ylabel("pattern stocks minus universe, bps per trade")
    ax.set_title("Stock sequences: next-day excess return (blue: close T+1->T+2, orange: open->close T+1), 95% CI")
    fig.tight_layout()
    fig.savefig(figs / "03_calendar_stock.png", dpi=120)
    plt.close(fig)


def _write(tab, mkt, results, n_registry, full) -> None:

    show = ["description", "n", "n_pattern", "est_bps", "ci_lo", "ci_hi", "t", "p_bh", "years", "halves",
            "t_liq", "xiu_bps", "cost_bps", "edge_bps", "verdict"]
    fmt = tab[show].copy()
    for c_ in ["est_bps", "ci_lo", "ci_hi", "xiu_bps", "cost_bps", "edge_bps"]:
        fmt[c_] = fmt[c_].round(1)
    for c_ in ["t", "t_liq"]:
        fmt[c_] = fmt[c_].round(2)
    fmt["p_bh"] = fmt.p_bh.round(3)
    prom = tab[tab.verdict == "promoted"]
    out = []
    W = out.append
    W("# 03 Calendar and sequence patterns\n")
    W("Generated by `python -m research.quant.src.phase3_calendar`. Plan and pre-registered criteria: "
      "`docs/PLAN.md` (Phase 3). Registry: `registry/candidates.csv`.\n")
    W("## Question\n\nDo calendar dates or short return sequences predict returns in the in-sample universe "
      f"({mkt.index.min().date()}..{mkt.index.max().date()}, {len(mkt)} sessions), robustly enough to survive "
      "multiple testing, stability checks and costs?\n")
    W("## Method\n")
    W("- Market-level (C3-01..23): equal-weighted universe return of day D (bought at the close of D-1; the "
      "calendar is known in advance). Effect = mean on effect days minus mean on other days, OLS on a dummy "
      "with Newey-West SE (5 lags). XIU's effect shown alongside (not a separate test). Market streaks use "
      "the return from close T+1 to T+2. C3-21 tests overnight minus intraday.")
    W("- Stock-level (C3-24..43): for each session, mean outcome of stocks showing the pattern at the close of "
      f"T minus the universe mean (days with >= {MIN_NAMES} pattern stocks); Newey-West t on that daily series. "
      "Outcomes: close T+1 -> T+2 and open T+1 -> close T+1 (rows whose T+1 open equals the prior close dropped).")
    W(f"- Promotion needs all of: Benjamini-Hochberg q={Q_FDR} over the whole registry ({n_registry} tested "
      f"so far), |t| >= {T_MIN}, same sign in >= {YEARS_MIN} of 9 years and in both halves (split "
      f"{HALF_SPLIT.date()}), liquid sub-universe (>= ${LIQUID_DV / 1e6:.0f}M/day) same sign with |t| >= {T_LIQ}, "
      "and |effect| above costs (market: 15 bps per XIU round trip spread over consecutive effect days; stocks: "
      "each row's round-trip cost for a one-day hold).")
    W("- Code: `src/phase3_calendar.py`, `src/signals/calendar.py`, `src/eval/stats.py`.\n")
    W("## Results\n")
    W(f"**Promoted: {len(prom)} of {len(tab)}.** " + (", ".join(prom.index) if len(prom) else "None.") + "\n")
    W("### Market-level calendar (bps per day, EW universe)\n")
    W(fmt.loc[[c["id"] for c in MARKET + POSTHOC]].to_markdown() + "\n")
    W("C3-44 was added AFTER seeing C3-21 (is the overnight premium available in XIU, a cheap instrument?). "
      "It is labelled post hoc and counted in the multiple-testing denominator; treat it as a HYPOTHESIS.\n")
    W("![market](figs/03_calendar_market.png)\n" if full else "")
    W("### Stock-level sequences (bps per trade vs the universe)\n")
    W(fmt.loc[[c["id"] for c in STOCK]].drop(columns="xiu_bps").to_markdown() + "\n")
    W("![stock](figs/03_calendar_stock.png)\n" if full else "")
    W("### Why each candidate failed\n")
    W(tab[tab.verdict != "promoted"][["why"]].to_markdown() + "\n")
    W("### Context: mean daily returns, in-sample\n")
    W(f"- EW universe {mkt.ew.mean() * 1e4:.2f} bps/day (overnight {mkt.overnight.mean() * 1e4:.2f}, "
      f"intraday {mkt.intraday.mean() * 1e4:.2f}); XIU {mkt.xiu.mean() * 1e4:.2f} bps/day (overnight "
      f"{mkt.xiu_overnight.mean() * 1e4:.2f}, intraday {mkt.xiu_intraday.mean() * 1e4:.2f}).\n")
    W("## What this does NOT show\n")
    W("- Nothing intraday: daily bars only (e.g. no morning-vs-afternoon effects); the open-based outcome "
      "relies on opens that equal the prior close in ~7% of rows (dropped here).")
    W("- Month-of-year effects have 9 observations per month: low power by construction.")
    W("- Stock patterns that predict a *negative* excess can only be traded by shorting (research only; "
      "borrow not modelled), and long-only would need to avoid the stock, not trade it.")
    W("- No interaction with existing signals (Phase 2 skipped by decision).")
    W("- Cost model is the configured bucket cost; slippage beyond it is not modelled for one-day holds.\n")
    W("## Verdict\n")
    if len(prom):
        W("Promoted (go to later phases as features; not yet a strategy): " + ", ".join(
            f"{i} ({tab.loc[i, 'description']})" for i in prom.index) + ".\n")
    else:
        W("No calendar or sequence effect passes the pre-registered bar. Rejected, by the criteria listed per "
          "candidate above.\n")
    W("## Registry delta\n")
    W(f"{len(tab)} candidates added (C3-01..C3-43 pre-registered, C3-44 post hoc); cumulative {n_registry}.\n")
    (config.path("reports") / "03_calendar.md").write_text("\n".join(out))
    print(f"wrote 03_calendar.md; promoted {len(prom)}/{len(tab)}")


if __name__ == "__main__":
    main()
