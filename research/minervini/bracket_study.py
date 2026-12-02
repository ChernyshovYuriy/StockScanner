"""
Fixed stop / profit target brackets on triggered Minervini entries (EODHD history since 2011), at most
10 sessions, costs by liquidity. Daily bars cannot tell whether the entry day's low came before the
pivot was crossed, so two bounds: "pessimistic" (the entry-day low counts for the stop) and "optimistic"
(it does not when the day opened below the pivot). A grid searched on one history: descriptive only.

    python -m research.minervini.bracket_study
"""
import numpy as np, pandas as pd
from research.minervini import backtest as mb, eodhd_retest as er, method as mm
from research.minervini.hold_study import START
from research.breakouts import backtest as bt


def main() -> int:
    data, as_traded, mdv, xiu_tr, _, divs = er.load()
    m, dollar = er.market(data, as_traded)
    st = mb.Study(data, None, market=m)
    cost = er.tiered(mdv, dollar)
    E = []
    for t in st.a:
        a, i = st.a[t], st.idx[t]; seen = set()
        for s, (pivot, low) in st.setups[t].items():
            if pivot in seen or str(i[s].date()) < START: continue
            e = mm.entry_at(a, s, pivot, "stop")
            if e is None: continue
            seen.add(pivot); k, price = e
            E.append((t, i[k], k, price, a["Open"][k] < pivot, cost(t, i[s], price, price * 0.92)))
    HOLD = 10
    def trade(t, k, price, opened_below, fee, sp, tp, mode):
        a = st.a[t]; o, h, l, c = a["Open"], a["High"], a["Low"], a["Close"]
        stop, tgt = price * (1 - sp), price * (1 + tp)
        last = min(k + HOLD, len(o) - 1)
        for j in range(k, last + 1):
            low_counts = not (j == k and mode == "optimistic" and opened_below)
            if low_counts and l[j] <= stop:
                return (stop if j == k else min(o[j], stop)) / price - 1 - fee, "stop", j - k
            if h[j] >= tgt:
                return (tgt if j == k else max(o[j], tgt)) / price - 1 - fee, "target", j - k
        return c[last] / price - 1 - fee, "time", last - k
    rows = []
    for sp in (0.01, 0.02, 0.03, 0.05, 0.08):
        for tp in (0.03, 0.05, 0.10, 0.20):
            for mode in ("pessimistic", "optimistic"):
                r = [trade(t, k, p, ob, f, sp, tp, mode) for t, d, k, p, ob, f in E]
                net = np.array([x[0] for x in r]); why = pd.Series([x[1] for x in r])
                lo, hi = bt.block_interval(pd.Series(net), pd.Series([e[1] for e in E]))
                rows.append({"stop": f"-{sp:.0%}", "target": f"+{tp:.0%}", "entry-day low": mode, "trades": len(net),
                             "hit target %": (why == "target").mean() * 100, "stopped %": (why == "stop").mean() * 100,
                             "sold day 10 %": (why == "time").mean() * 100, "won %": (net > 0).mean() * 100,
                             "avg net %": net.mean() * 100, "95% lo": lo * 100, "95% hi": hi * 100})
    tab = pd.DataFrame(rows)
    pd.set_option("display.width", 250)
    print(tab.round(2).to_string(index=False))
    print("mean cost %", round(np.mean([e[5] for e in E]) * 100, 2), "| opened below pivot %", round(np.mean([e[4] for e in E]) * 100, 1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
