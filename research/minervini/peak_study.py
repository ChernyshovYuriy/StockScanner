"""
When do triggered Minervini entries peak? Descriptive, EODHD history since 2011 (see hold_study.py).
Table 1: day of the highest close within 10 sessions of the entry (day 0 = the entry day's close).
Table 2: consecutive up closes from the entry price before the first down close. Closes only, no costs.

    python -m research.minervini.peak_study
"""
import numpy as np, pandas as pd
from research.minervini import backtest as mb, eodhd_retest as er, method as mm
from research.minervini.hold_study import START


def main() -> int:
    data, as_traded, mdv, xiu_tr, _, divs = er.load()
    m, dollar = er.market(data, as_traded)
    st = mb.Study(data, None, market=m)
    H = 10
    paths = []
    for t in st.a:
        a, i = st.a[t], st.idx[t]; c = a["Close"]; n = len(c); seen = set()
        for s, (pivot, low) in st.setups[t].items():
            if pivot in seen or str(i[s].date()) < START: continue
            e = mm.entry_at(a, s, pivot, "stop")
            if e is None: continue
            seen.add(pivot); k, price = e
            if k + H >= n: continue                       # need 10 sessions after entry
            paths.append(c[k:k + H + 1] / price - 1)      # day 0 = entry day's close .. day 10
    P = np.array(paths); N = len(P)
    print("entries with 10 sessions after:", N)
    # Table 1: day of the highest close within 10 sessions (the best day to have sold)
    peak = P.argmax(axis=1); never = P.max(axis=1) <= 0
    rows = [("never closed above the entry", never.sum(), np.nan, P[never, -1].mean())]
    for d in range(H + 1):
        g = (~never) & (peak == d)
        rows.append((("entry day" if d == 0 else f"day {d}") + (" (or later)" if d == H else ""), g.sum(), P[g].max(axis=1).mean(), P[g, -1].mean()))
    t1 = pd.DataFrame(rows, columns=["highest close on", "stocks", "gain at that close %", "result at day 10 %"])
    t1["share %"] = t1.stocks / N * 100
    t1["cumulative %"] = t1["share %"].cumsum()
    t1[["gain at that close %", "result at day 10 %"]] *= 100
    print(t1[["highest close on", "stocks", "share %", "cumulative %", "gain at that close %", "result at day 10 %"]].round(1).to_string(index=False))
    # Table 2: consecutive up closes from the entry before the first down close
    up = np.diff(np.column_stack([np.zeros(N), P]), axis=1) > 0
    run = np.where(~up.all(axis=1), (~up).argmax(axis=1), H + 1)
    rows = []
    for r in range(H + 2):
        g = run == r
        lab = "fell on the entry day" if r == 0 else (f"rose {r} day{'s' if r > 1 else ''}, then fell" if r <= H else "rose all 11 closes")
        rows.append((lab, g.sum(), g.mean() * 100, P[g, min(r, H) - 1].mean() * 100 if r > 0 else P[g, 0].mean() * 100))
    t2 = pd.DataFrame(rows, columns=["pattern", "stocks", "share %", "gain at the last up close %"])
    print(t2[t2.stocks > 0].round(1).to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
