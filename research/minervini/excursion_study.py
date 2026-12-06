"""
How far do triggered Minervini entries go up, and does a tight stop plus a small profit target pay? Descriptive
study, owner's question 2026-12-06 (the live tab showed 6 of 8 entries up, 5 of them by more than 2%, after a few
sessions). Same data, entries and costs as bracket_study.py: EODHD history of all Canadian names (including those
that later stopped trading), every setup whose pivot is crossed the next session, bought at max(open, pivot), first
trigger per pivot only. Not a pre-registered test: it describes, it does not choose.

1. Reach: share of entries whose high gets at least +X% above the entry within 5 / 20 / 60 sessions, no stop.
2. Stop and target: a stop X% under the entry and a target Y% above it, held at most 20 sessions (then sold at that
   close), costs by liquidity. Daily bars do not say which came first, so two bounds: "pessimistic" (on the entry
   day the low counts even if it came before the pivot was crossed; a later bar touching both is a stop) and
   "optimistic" (the entry day's low is ignored when the day opened below the pivot; a bar touching both is a
   target). A gap through a level fills at the open.
3. Early look: entries split by their close 3 sessions in (the live tab's view), then what the method's own trade
   (stop at the rest low, at most 8%; sell all at +20%; at most 252 sessions) made in the end, after costs.
4. Acting on day 3: sell at the day-3 close when below the entry (or under +2%), else keep the method's trade; and
   buying only at the day-3 close once an entry is already +2% up.
5. Take profit (owner's short-term reading): sell when the high reaches +X%, else at the close of session N, with no
   stop or with the method's stop (from the session after the entry); XIU with dividends over each trade's own days.
6. The same without a stop for liquid names only (round-trip cost <= 0.25%), and for all names at zero cost.
7. Examples to check on a chart, 2023 onwards, names still trading, liquid: trades the method's stop closed, and
   entries that never reached +2% within 10 sessions (the trigger did not work).

    python -m research.minervini.excursion_study
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from research.breakouts import backtest as bt
from research.minervini import backtest as mb
from research.minervini import eodhd_retest as er
from research.minervini import method as mm
from research.minervini.hold_study import START

REACH = (0.02, 0.03, 0.04, 0.05, 0.07, 0.10, 0.15, 0.20)
STOPS = (0.005, 0.01, 0.02, 0.03, 0.05, 0.08)
TARGETS = (0.02, 0.03, 0.04, 0.05, 0.10, 0.20)
TP_TARGETS = (0.02, 0.03, 0.05, 0.07, 0.10)
TP_SESSIONS = (5, 10, 20)
HOLD = 20
LOOK = 3


def entries(st, cost):
    E = []
    for t in st.a:
        a, i = st.a[t], st.idx[t]
        seen = set()
        for s, (pivot, low) in st.setups[t].items():
            if pivot in seen or str(i[s].date()) < START:
                continue
            e = mm.entry_at(a, s, pivot, "stop")
            if e is None:
                continue
            seen.add(pivot)
            k, price = e
            E.append({"t": t, "date": i[k], "k": k, "price": price, "low": low, "below": a["Open"][k] < pivot,
                      "fee": cost(t, i[s], price, price * 0.92)})
    return E


def bracket(a, e, sp, tp, mode):
    o, h, l, c = a["Open"], a["High"], a["Low"], a["Close"]
    k, price = e["k"], e["price"]
    stop, tgt = price * (1 - sp), price * (1 + tp)
    last = min(k + HOLD, len(o) - 1)
    for j in range(k, last + 1):
        hit_stop = l[j] <= stop and not (j == k and mode == "optimistic" and e["below"])
        hit_tgt = h[j] >= tgt
        if hit_stop and hit_tgt and j > k and o[j] >= tgt:                 # opened at or above the target
            hit_stop = False
        if hit_stop and hit_tgt and j > k and o[j] <= stop:                # opened at or under the stop
            hit_tgt = False
        if hit_stop and (not hit_tgt or mode == "pessimistic"):
            return (stop if j == k else min(o[j], stop)) / price - 1 - e["fee"], "stop"
        if hit_tgt:
            return (tgt if j == k else max(o[j], tgt)) / price - 1 - e["fee"], "target"
    return c[last] / price - 1 - e["fee"], "time"


def method_trade(a, e):
    stop = mm.initial_stop(e["price"], e["low"])
    x = mm.leave(a, e["k"], e["price"], stop, "t20")
    if x is None:
        return np.nan
    return sum(f * p for _, f, p in x["legs"]) / e["price"] - 1 - e["fee"]


def take_profit(a, e, tp, n, with_stop):
    """Sell at +tp when the high reaches it, else at the close of session n; the method's stop from the next session."""
    o, h, l, c = a["Open"], a["High"], a["Low"], a["Close"]
    k, p = e["k"], e["price"]
    tgt = p * (1 + tp)
    stop = mm.initial_stop(p, e["low"]) if with_stop else -1.0
    last = min(k + n, len(o) - 1)
    for j in range(k, last + 1):
        if j > k and l[j] <= stop:
            return min(o[j], stop) / p - 1 - e["fee"], "stop", j - k
        if h[j] >= tgt:
            return (tgt if j == k else max(o[j], tgt)) / p - 1 - e["fee"], "target", j - k
    return c[last] / p - 1 - e["fee"], "time", last - k


def interval(x, dates) -> str:
    lo, hi = bt.block_interval(pd.Series(np.asarray(x)), pd.Series(list(dates)))
    return f"{lo * 100:+.2f}..{hi * 100:+.2f}"


def main() -> int:
    data, as_traded, mdv, xiu_tr, _, divs = er.load()
    m, dollar = er.market(data, as_traded)
    st = mb.Study(data, None, market=m)
    E = entries(st, er.tiered(mdv, dollar))
    dates = pd.Series([e["date"] for e in E])
    pd.set_option("display.width", 250)
    print(f"{len(E)} triggered entries {dates.min().date()}..{dates.max().date()}, "
          f"mean round-trip cost {np.mean([e['fee'] for e in E]) * 100:.2f}%")

    print("\n1. Share of entries whose high reaches +X% within N sessions (no stop, entry day included)")
    rows = []
    for n in (5, 20, 60):
        peak = np.array([st.a[e["t"]]["High"][e["k"]:e["k"] + n + 1].max() / e["price"] - 1 for e in E])
        rows.append({"within": f"{n} sessions", **{f"+{x:.0%}": (peak >= x).mean() * 100 for x in REACH}})
    print(pd.DataFrame(rows).round(1).to_string(index=False))

    print(f"\n2. Stop / target, at most {HOLD} sessions, after costs (pessimistic .. optimistic bound)")
    rows = []
    for sp in STOPS:
        for tp in TARGETS:
            r = {}
            for mode in ("pessimistic", "optimistic"):
                x = [bracket(st.a[e["t"]], e, sp, tp, mode) for e in E]
                net = pd.Series([v for v, _ in x]); why = pd.Series([w for _, w in x])
                r[mode] = (net, why)
            (pn, pw), (on, ow) = r["pessimistic"], r["optimistic"]
            lo, hi = bt.block_interval(on, dates)
            rows.append({"stop": f"-{sp:.1%}", "target": f"+{tp:.0%}",
                         "target first %": f"{(pw == 'target').mean() * 100:.0f}..{(ow == 'target').mean() * 100:.0f}",
                         "stopped %": f"{(pw == 'stop').mean() * 100:.0f}..{(ow == 'stop').mean() * 100:.0f}",
                         "avg net %": f"{pn.mean() * 100:+.2f}..{on.mean() * 100:+.2f}",
                         "optimistic 95%": f"{lo * 100:+.2f}..{hi * 100:+.2f}"})
    print(pd.DataFrame(rows).to_string(index=False))

    print(f"\n3. By the close {LOOK} sessions after entry, then the method's own trade in the end (after costs)")
    early = np.array([st.a[e["t"]]["Close"][min(e["k"] + LOOK, len(st.a[e["t"]]["Close"]) - 1)] / e["price"] - 1 for e in E])
    final = pd.Series([method_trade(st.a[e["t"]], e) for e in E])
    groups = {"all": np.ones(len(E), bool), "below entry": early < 0, "0..+2%": (early >= 0) & (early < .02), "+2% or more": early >= .02}
    rows = []
    for name, g in groups.items():
        f = final[g]
        lo, hi = bt.block_interval(f.reset_index(drop=True), dates[g].reset_index(drop=True)) if g.sum() > 1 else (np.nan, np.nan)
        rows.append({f"day {LOOK}": name, "share %": g.mean() * 100, "won in the end %": (f > 0).mean() * 100,
                     "avg final net %": f.mean() * 100, "95% lo": lo * 100, "95% hi": hi * 100})
    print(pd.DataFrame(rows).round(2).to_string(index=False))
    print(f"day {LOOK}: {(early > 0).mean() * 100:.0f}% above the entry, {(early >= .02).mean() * 100:.0f}% at +2% or more")

    print(f"\n4. Acting on day {LOOK} (after costs)")
    cut0, cut2, fwd, fwd_d = [], [], [], []
    for e, full, r3 in zip(E, final, early):
        a = st.a[e["t"]]
        x = mm.leave(a, e["k"], e["price"], mm.initial_stop(e["price"], e["low"]), "t20")
        gone = x is not None and x["end"] <= e["k"] + LOOK
        cut0.append(full if gone or r3 >= 0 else r3 - e["fee"])
        cut2.append(full if gone or r3 >= .02 else r3 - e["fee"])
        if not gone and r3 >= .02:
            fwd.append((1 + full + e["fee"]) / (1 + r3) - 1 - e["fee"] / 2)
            fwd_d.append(e["date"])
    for name, v, d in [("method as is", final, dates), (f"sell at day {LOOK} if below entry", cut0, dates),
                       (f"sell at day {LOOK} if under +2%", cut2, dates), (f"buy at day-{LOOK} close once +2% up", fwd, fwd_d)]:
        v = np.asarray(v, float)
        print(f"  {name:34s} n={len(v):5d}  avg {np.nanmean(v) * 100:+.2f}%  won {(v > 0).mean() * 100:.0f}%  95% {interval(v, d)}")

    print("\n5. Take profit at +X% within N sessions, else sold at that close (after costs; XIU = same days, with dividends)")
    xiu = xiu_tr.sort_index()
    def xiu_ret(e, days):
        i = st.idx[e["t"]]
        d0, d1 = i[e["k"]], i[min(e["k"] + days, len(i) - 1)]
        s0, s1 = xiu.loc[:d0], xiu.loc[:d1]
        return s1.iloc[-1] / s0.iloc[-1] - 1 if len(s0) and len(s1) else np.nan
    fees = np.array([e["fee"] for e in E])
    liquid = fees <= 0.0025
    rows, rows6 = [], []
    for with_stop in (False, True):
        for n in TP_SESSIONS:
            for tp in TP_TARGETS:
                r = [take_profit(st.a[e["t"]], e, tp, n, with_stop) for e in E]
                net = np.array([v for v, _, _ in r]); why = np.array([w for _, w, _ in r]); d = np.array([k for _, _, k in r])
                hit = why == "target"
                rows.append({"stop": "method stop" if with_stop else "no stop", "sell by": f"{n} sessions", "target": f"+{tp:.0%}",
                             "reached %": hit.mean() * 100, "median days": np.median(d[hit]), "stopped %": (why == "stop").mean() * 100,
                             "rest sold at %": net[why == "time"].mean() * 100, "won %": (net > 0).mean() * 100,
                             "avg/trade %": net.mean() * 100, "95%": interval(net, dates),
                             "XIU same days %": np.nanmean([xiu_ret(e, k) for e, k in zip(E, d)]) * 100})
                if not with_stop and tp in (0.02, 0.03, 0.05, 0.10):
                    rows6.append({"sell by": f"{n} sessions", "target": f"+{tp:.0%}", "liquid reached %": hit[liquid].mean() * 100,
                                  "liquid won %": (net[liquid] > 0).mean() * 100, "liquid avg net %": net[liquid].mean() * 100,
                                  "liquid 95%": interval(net[liquid], dates[liquid]), "all, zero cost avg %": (net + fees).mean() * 100})
    print(pd.DataFrame(rows).round(2).to_string(index=False))
    print(f"\n6. No stop: liquid names (cost <= 0.25%: {liquid.sum()} entries, avg cost {fees[liquid].mean() * 100:.2f}%) and all at zero cost")
    print(pd.DataFrame(rows6).round(2).to_string(index=False))

    print("\n7. Examples (2023+, still trading; median dollar volume over the 50 sessions before entry > $5M, > $20M for the second list)")
    end = max(st.idx[t][-1] for t in st.idx)
    stopped, never = [], []
    n_ok = n_never = 0
    for e in E:
        t = e["t"]; a, i = st.a[t], st.idx[t]; k, p = e["k"], e["price"]
        if k + 10 < len(i):
            n_ok += 1
            n_never += a["High"][k:k + 11].max() < p * 1.02
        if i[-1] < end - pd.Timedelta(days=7) or i[k] < pd.Timestamp("2023-01-01"):
            continue
        dv = np.nanmedian(a["Close"][max(0, k - 50):k] * a["Volume"][max(0, k - 50):k])
        if dv <= 5e6:
            continue
        x = mm.leave(a, k, p, mm.initial_stop(p, e["low"]), "t20")
        if x is not None and x["why"] == "stop":
            j = k + int(a["High"][k:x["end"] + 1].argmax())
            stopped.append({"ticker": t, "entry day": i[k].date(), "entry": round(p, 2), "peak": round(a["High"][j], 2), "peak day": i[j].date(),
                            "peak %": round((a["High"][j] / p - 1) * 100, 1), "sold": i[x["end"]].date(), "at": round(x["legs"][-1][2], 2),
                            "result %": round((x["legs"][-1][2] / p - 1) * 100, 1), "last close": round(a["Close"][-1], 2)})
        if dv > 2e7 and k + 10 < len(i) and a["High"][k:k + 11].max() < p * 1.02:
            lo = a["Low"][k:k + 11]; jl = k + int(lo.argmin())
            never.append({"ticker": t, "entry day": i[k].date(), "entry": round(p, 2), "best": round(a["High"][k:k + 11].max(), 2),
                          "low": round(lo.min(), 2), "low day": i[jl].date(), "low %": round((lo.min() / p - 1) * 100, 1),
                          "close day 10": round(a["Close"][k + 10], 2), "day 10 %": round((a["Close"][k + 10] / p - 1) * 100, 1)})
    print("  method's stop hit:")
    print(pd.DataFrame(stopped).drop_duplicates("ticker", keep="last").to_string(index=False))
    print(f"\n  never +2% within 10 sessions: {n_never}/{n_ok} entries ({n_never / n_ok * 100:.0f}%) of all years; liquid 2023+ examples:")
    print(pd.DataFrame(never).sort_values("day 10 %").drop_duplicates("ticker").to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
