"""
Kangaroo Tail re-test on survivorship-free EODHD data (PLAN.md, pre-registered 2026-12-02). The live sleeve's
rules (breakout buy-stop at the tail high, stop at the tail low, target 1.5 R, 10-session limits), costs by
liquidity, dividends credited, XIU with dividends as the benchmark. No network.

    python -m research.kangaroo_tail.eodhd_retest
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from config import KANGAROO_MAX_HOLD_DAYS, KANGAROO_MAX_POSITIONS, KANGAROO_RISK_PER_TRADE_PCT, KANGAROO_RR_TARGET
from research.breakouts import backtest as bt
from research.minervini import backtest as mb
from research.minervini import eodhd_retest as er
from .detector import scan_history
from .types import TailConfig

OUT = mb.ROOT / "reports" / "kangaroo_tail"
WAIT = HOLD = KANGAROO_MAX_HOLD_DAYS
RR, SLOTS, RISK = KANGAROO_RR_TARGET, KANGAROO_MAX_POSITIONS, KANGAROO_RISK_PER_TRADE_PCT / 100
ORIGINAL = ("2022-07-29", "2026-07-28")
CONTROL_N = 50_000


def arrays(d: pd.DataFrame) -> dict:
    return {k: d[k].to_numpy(float) for k in ("Open", "High", "Low", "Close")}


def trade(a: dict, s: int, trigger: float, stop: float, target: float, mode: str = "live"):
    """mode: live (gap fills, entry-day stop on the low), bound (entry-day stop on the close only),
    exact (fills exactly at trigger/stop/target, the original backtest's assumption). Returns
    (entry index, exit index, entry price, exit price, why) or (None, last pending index) if never bought."""
    o, h, l, c = a["Open"], a["High"], a["Low"], a["Close"]
    n = len(o)
    k = next((j for j in range(s + 1, min(s + 1 + WAIT, n)) if h[j] >= trigger), None)
    if k is None:
        return None, min(s + WAIT, n - 1)
    entry = trigger if mode == "exact" else max(o[k], trigger)
    for j in range(k, min(k + HOLD + 1, n)):
        if mode == "exact":
            if l[j] <= stop:
                return k, j, entry, stop, "stop"
            if h[j] >= target:
                return k, j, entry, target, "target"
        elif j == k:
            if (c[j] if mode == "bound" else l[j]) <= stop:
                return k, j, entry, stop, "stop"
            if h[j] >= target:
                return k, j, entry, max(target, entry), "target"
        else:
            if o[j] <= stop:
                return k, j, entry, o[j], "stop"
            if l[j] <= stop:
                return k, j, entry, stop, "stop"
            if o[j] >= target:
                return k, j, entry, o[j], "target"
            if h[j] >= target:
                return k, j, entry, target, "target"
        if j == k + HOLD:
            return k, j, entry, c[j], "time"
    return k, n - 1, entry, c[n - 1], "ended"


def record(t, a, i, s, x, stop, cost, divs, xiu, mode):
    k, j, entry, out, why = x
    d = divs.get(t)
    div = float(d[(d.index > i[k]) & (d.index <= i[j])].sum()) if d is not None else 0.0
    fee = 0.0 if mode == "exact" else cost(t, i[s], entry, stop)
    net = (out + div) / entry - 1 - fee
    return {"ticker": t, "signal": i[s], "entry_date": i[k], "exit_date": i[j], "entry": entry, "stop": stop, "exit": out,
            "div": div, "cost": fee, "net": net, "r": net / (1 - stop / entry), "why": why, "bars": j - k,
            "xiu": xiu.asof(i[j]) / xiu.asof(i[k - 1]) - 1}


def tail_trades(data, m, cost, divs, xiu, mode="live") -> pd.DataFrame:
    rows = []
    for t, df in data.items():
        if t == bt.XIU:
            continue
        a, i = arrays(df), df.index
        el = m.eligible[t].reindex(i, fill_value=False).to_numpy(bool)
        pos = {d: n for n, d in enumerate(i)}
        free = -1
        for sig in scan_history(t, df, TailConfig()):
            s = pos[sig.date]
            if s <= free or not el[s]:
                continue
            trigger, stop = sig.high, sig.low
            x = trade(a, s, trigger, stop, trigger + RR * (trigger - stop), mode)
            if x[0] is None:
                free = x[1]
                continue
            free = x[1]
            rows.append(record(t, a, i, s, x, stop, cost, divs, xiu, mode))
    return pd.DataFrame(rows).sort_values(["entry_date", "ticker"]).reset_index(drop=True)


def control(data, m, cost, divs, xiu) -> pd.DataFrame:
    el = m.eligible.stack()
    picks = el[el].sample(CONTROL_N, random_state=0).index
    rows = []
    for day, t in picks:
        df = data[t]
        s = df.index.searchsorted(day)
        if s >= len(df) or df.index[s] != day:
            continue
        a = arrays(df)
        trigger, stop = a["High"][s], a["Low"][s]
        if not trigger > stop > 0:
            continue
        x = trade(a, s, trigger, stop, trigger + RR * (trigger - stop))
        if x[0] is not None:
            rows.append(record(t, a, df.index, s, x, stop, cost, divs, xiu, "live"))
    return pd.DataFrame(rows).sort_values(["entry_date", "ticker"]).reset_index(drop=True)


def book(tr: pd.DataFrame, m, start: str, end: str) -> dict:
    """The live sizing: 2% risk, at most 5 names, each at most cash / free slots; marked at closes."""
    cal = m.cal[(m.cal >= start) & (m.cal <= end)]
    tr = tr[(tr.entry_date >= start) & (tr.entry_date <= end)]
    entries = {d: g.sort_values(["signal", "ticker"]) for d, g in tr.groupby("entry_date")}
    cash, held, curve = 1.0, {}, []
    marks = m.last
    prev = None
    for d in cal:
        equity = cash + sum(h["n"] * (marks.at[prev, t] if prev is not None and np.isfinite(marks.at[prev, t]) else h["entry"])
                            for t, h in held.items())
        for e in (entries[d].itertuples() if d in entries else ()):
            if len(held) >= SLOTS or e.ticker in held:
                continue
            value = min(equity * RISK / (1 - e.stop / e.entry), cash / (SLOTS - len(held)) / (1 + e.cost / 2))
            if value <= 0:
                continue
            cash -= value * (1 + e.cost / 2)
            held[e.ticker] = {"n": value / e.entry, "entry": e.entry, "exit_date": e.exit_date, "out": e.exit + e.div, "cost": e.cost}
        for t in [t for t, h in held.items() if h["exit_date"] <= d]:
            h = held.pop(t)
            cash += h["n"] * h["out"] * (1 - h["cost"] / 2)
        curve.append(cash + sum(h["n"] * (marks.at[d, t] if np.isfinite(marks.at[d, t]) else h["entry"]) for t, h in held.items()))
        prev = d
    eq = pd.Series(curve, index=cal)
    years = (cal[-1] - cal[0]).days / 365.25
    return {"cagr": eq.iloc[-1] ** (1 / years) - 1, "max_dd": float((eq / eq.cummax() - 1).min())}


def stats(tr: pd.DataFrame) -> dict:
    if not len(tr):
        return {"n": 0}
    lo, hi = bt.block_interval(tr["net"], tr["entry_date"])
    ex = tr["net"] - tr["xiu"]
    ex_lo, ex_hi = bt.block_interval(ex, tr["entry_date"])
    return {"n": len(tr), "win": (tr.net > 0).mean(), "net": tr.net.mean(), "lo": lo, "hi": hi, "r": tr.r.mean(),
            "ex": ex.mean(), "ex_lo": ex_lo, "ex_hi": ex_hi, "cost": tr.cost.mean(), "bars": tr.bars.mean(),
            "target%": (tr.why == "target").mean(), "stop%": (tr.why == "stop").mean()}


def lines(name, tr, m, xiu_tr, verdict=True) -> dict:
    rows = {}
    for p, (a, b) in mb.PERIODS.items():
        x = tr[(tr.entry_date >= a) & (tr.entry_date <= b)]
        r = {**stats(x), **book(tr, m, a, b), "xiu_tr_cagr": er.tr_cagr(xiu_tr, a, b)}
        if verdict:
            r["pass"] = bool(r.get("n", 0) and r["net"] > 0 and r["lo"] > 0 and r["ex"] > 0 and r["ex_lo"] > 0
                             and r["cagr"] > r["xiu_tr_cagr"])
        rows[(name, p)] = r
    return rows


def main() -> int:
    data, as_traded, mdv, xiu_tr, last, divs = er.load()
    m, dollar = er.market(data, as_traded)
    cost, xiu = er.tiered(mdv, dollar), xiu_tr.dropna()
    print(f"names {len(m.bars)}", flush=True)
    live = tail_trades(data, m, cost, divs, xiu)
    out = lines("primary", live, m, xiu_tr)
    alive = set(last[last >= er.LIVE_AT].index)
    out.update(lines("survivors only", live[live.ticker.isin(alive)].reset_index(drop=True), m, xiu_tr, False))
    out.update(lines("entry-day bound", tail_trades(data, m, cost, divs, xiu, "bound"), m, xiu_tr, False))
    ctl = control(data, m, cost, divs, xiu)
    out.update(lines("control: random bars", ctl, m, xiu_tr, False))
    tab = pd.DataFrame(out).T
    tab.index.names = ["run", "period"]
    exact = tail_trades(data, m, cost, divs, xiu, "exact")
    a, b = ORIGINAL
    orig = {"all names": exact, "survivors": exact[exact.ticker.isin(alive)]}
    orig = pd.DataFrame({k: stats(v[(v.entry_date >= a) & (v.entry_date <= b)]) for k, v in orig.items()}).T
    OUT.mkdir(parents=True, exist_ok=True)
    tab.to_csv(OUT / "eodhd_retest.csv")
    live.to_csv(OUT / "eodhd_trades.csv", index=False)
    pd.set_option("display.width", 250, "display.max_columns", 40)
    cols = ["n", "win", "net", "lo", "hi", "r", "ex", "ex_lo", "ex_hi", "cost", "target%", "stop%", "cagr", "max_dd", "xiu_tr_cagr", "pass"]
    print(tab[[c for c in cols if c in tab]].to_string())
    print(f"\nORIGINAL WINDOW {a}..{b}, no costs, fills exactly at trigger/stop/target (the 2026-09 assumptions)")
    print(orig[["n", "win", "net", "r", "target%", "stop%"]].to_string())
    print(f"\nall periods: primary n={len(live)}, net {live.net.mean():+.2%}, R {live.r.mean():+.3f}; "
          f"control n={len(ctl)}, net {ctl.net.mean():+.2%}, R {ctl.r.mean():+.3f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
