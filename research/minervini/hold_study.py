"""
How long to hold a triggered Minervini entry? Descriptive study on the EODHD history (all Canadian names,
including those that later stopped trading). Not a pre-registered test: it describes, it does not choose.

Every setup (trend template + tight rest + dry volume, method.py) whose pivot is crossed the next session is
bought at max(open, pivot) (first trigger per pivot only), then sold at the close of a fixed number of sessions
later (0 = the entry day's own close), with and without the method's stop (rest low, at most 8%). Costs by
liquidity and dividends while held as in eodhd_retest.py. XIU with dividends over the same days for comparison.

    python -m research.minervini.hold_study
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from research.breakouts import backtest as bt
from research.minervini import backtest as mb
from research.minervini import eodhd_retest as er
from research.minervini import method as mm

HOLDS = (0, 1, 2, 3, 5, 10, 20, 40, 60)
START = "2011-01-01"


def entries(st, cost, divs, xiu):
    rows = []
    for t in st.a:
        a, i = st.a[t], st.idx[t]
        o, l, c = a["Open"], a["Low"], a["Close"]
        n, seen = len(o), set()
        d = divs.get(t)
        for s, (pivot, low) in st.setups[t].items():
            if pivot in seen or str(i[s].date()) < START:
                continue
            e = mm.entry_at(a, s, pivot, "stop")
            if e is None:
                continue
            seen.add(pivot)
            k, price = e
            stop = mm.initial_stop(price, low)
            fee = cost(t, i[s], price, stop)
            x0 = xiu.asof(i[k - 1])
            row = {"ticker": t, "entry_date": i[k], "year": i[k].year, "entry": price, "cost": fee}
            stopped = None
            for h in range(max(HOLDS) + 1):
                j = min(k + h, n - 1)
                if stopped is None and l[j] <= stop:
                    stopped = (j, stop if j == k else min(o[j], stop))
                if h in HOLDS:
                    div = float(d[(d.index > i[k]) & (d.index <= i[j])].sum()) if d is not None else 0.0
                    row[f"h{h}"] = (c[j] + div) / price - 1 - fee
                    sj, sp = stopped if stopped is not None else (j, c[j])
                    sdiv = float(d[(d.index > i[k]) & (d.index <= i[sj])].sum()) if d is not None else 0.0
                    row[f"s{h}"] = (sp + sdiv) / price - 1 - fee
                    row[f"x{h}"] = xiu.asof(i[j]) / x0 - 1
            x = mm.leave(a, k, price, stop, "t20")
            if x:
                sj = x["end"]
                div = float(d[(d.index > i[k]) & (d.index <= i[sj])].sum()) if d is not None else 0.0
                row["t20"] = x["ret"] + div / price - fee
                row["t20_bars"] = x["bars"]
                row["xt20"] = xiu.asof(i[sj]) / x0 - 1
            rows.append(row)
    return pd.DataFrame(rows).sort_values("entry_date").reset_index(drop=True)


def summary(df: pd.DataFrame, col: str, xcol: str) -> dict:
    r, ex = df[col], df[col] - df[xcol]
    lo, hi = bt.block_interval(r, df["entry_date"])
    return {"n": int(r.notna().sum()), "gained %": (r > 0).mean() * 100, "failed %": (r <= 0).mean() * 100,
            "mean %": r.mean() * 100, "95% lo": lo * 100, "95% hi": hi * 100, "median %": r.median() * 100,
            "avg gain %": r[r > 0].mean() * 100, "avg loss %": r[r <= 0].mean() * 100,
            "vs XIU %": ex.mean() * 100, "beat XIU %": (ex > 0).mean() * 100}


def main() -> int:
    data, as_traded, mdv, xiu_tr, _, divs = er.load()
    m, dollar = er.market(data, as_traded)
    st = mb.Study(data, None, market=m)
    df = entries(st, er.tiered(mdv, dollar), divs, xiu_tr.dropna())
    mb.OUT.mkdir(parents=True, exist_ok=True)
    pd.set_option("display.width", 250, "display.max_columns", 40)
    print(f"triggered entries {len(df)}, {df.ticker.nunique()} names, {df.entry_date.min().date()}..{df.entry_date.max().date()}; "
          f"mean cost {df.cost.mean() * 100:.2f}% round trip\n")
    lab = lambda h: "same-day close" if h == 0 else f"{h} sessions"
    for pre, name in (("h", "FIXED HOLD, no stop"), ("s", "FIXED HOLD, with the method's stop")):
        tab = pd.DataFrame({lab(h): summary(df, f"{pre}{h}", f"x{h}") for h in HOLDS}).T
        print(name); print(tab.round(2).to_string()); print()
    t = df.dropna(subset=["t20"])
    print("METHOD EXIT (+20% or stop), median hold", int(t.t20_bars.median()), "sessions")
    print(pd.Series(summary(t, "t20", "xt20")).round(2).to_string(), "\n")
    keys = {"0d": "h0", "1d": "h1", "2d": "h2", "5d": "h5", "20d": "h20", "60d": "h60", "5d stop": "s5", "20d stop": "s20", "+20%/stop": "t20"}
    yearly = pd.DataFrame({k: df.groupby("year")[c].mean() * 100 for k, c in keys.items()})
    yearly.insert(0, "n", df.groupby("year").size())
    print("BY YEAR, mean net % a trade"); print(yearly.round(2).to_string()); print()
    print("years with a positive mean:", {k: f"{int((yearly[k] > 0).sum())}/{len(yearly)}" for k in keys}, "\n")
    roll = []
    for y in range(df.year.min(), df.year.max() - 1):
        w = df[df.year.between(y, y + 2)]
        roll.append({"window": f"{y}-{y + 2}", "n": len(w), **{k: w[c].mean() * 100 for k, c in keys.items()}})
    roll = pd.DataFrame(roll).set_index("window")
    print("ROLLING 3-YEAR WINDOWS, mean net % a trade"); print(roll.round(2).to_string()); print()
    best = roll.drop(columns="n").idxmax(axis=1).value_counts()
    print("best hold per window:", best.to_dict())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
