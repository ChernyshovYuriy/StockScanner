"""
Minervini re-test on survivorship-free EODHD data (PLAN.md, "Re-test on survivorship-free data").
Same rules as the chosen run (stop entry, all sold at +20%); only data, costs and benchmark change.
No network.

    python -m research.minervini.eodhd_retest          # the pre-registered runs
    python -m research.minervini.eodhd_retest week     # the one-week order as emailed: its record for the footer
"""
from __future__ import annotations

import sys

import numpy as np
import pandas as pd

from research.breakouts import backtest as bt
from research.minervini import backtest as mb
from research.minervini import method as mm

ROOT = mb.ROOT
DERIVED = ROOT / "research" / "quant" / "data" / "derived"
CLASSES = ("common", "trust_unit")
START = "2010-01-01"
BOOK, IMPACT = 100_000.0, 0.0005            # 5 bps per side per 1% of dollar volume traded
TIERS = ((20e6, 0.0015), (5e6, 0.0030), (0.0, 0.0075))
FLOOR = 5e6
LIVE_AT = "2026-11-25"                      # a name with a bar on or after this still trades


def load() -> tuple:
    sec = pd.read_parquet(DERIVED / "securities.parquet")
    ok = sec[sec.cls.isin(CLASSES) & (sec.currency == "CAD") & sec.duplicate_of.isna() & ~sec.foreign_mixed]
    keep = set(ok.ticker) | {bt.XIU}
    cols = ["ticker", "date", "open", "high", "low", "close", "split_adj_close", "adjusted_close", "volume",
            "quarantine", "med_dollar_vol_60", "dividend"]
    b = pd.read_parquet(DERIVED / "bars.parquet", columns=cols, filters=[("date", ">=", pd.Timestamp(START))])
    b = b[b.ticker.isin(keep) & (b.close > 0)]
    # dividends per split-adjusted share, read before quarantined bars go (an ex-date is often one)
    d = b[b.dividend > 0]
    divs = {t: g.set_index("date").eval("dividend * split_adj_close / close") for t, g in d.groupby("ticker")}
    b = b[~b.quarantine]
    f = b.split_adj_close / b.close
    b = b.assign(Open=b.open * f, High=b.high * f, Low=b.low * f, Close=b.split_adj_close, Volume=b.volume / f)
    # names that could ever be eligible: as-traded close >= $1 and 20-day dollar volume >= $1M somewhere
    b = b.sort_values(["ticker", "date"])
    dv20 = (b.close * b.volume).groupby(b.ticker).transform(lambda s: s.rolling(20).mean())
    ever = set(b.loc[(b.close >= bt.MIN_PRICE) & (dv20 >= bt.MIN_DOLLAR), "ticker"]) | {bt.XIU}
    b = b[b.ticker.isin(ever)]
    data = {t: g.set_index("date")[["Open", "High", "Low", "Close", "Volume"]] for t, g in b.groupby("ticker")}
    wide = lambda col: b.pivot(index="date", columns="ticker", values=col)
    return data, wide("close"), wide("med_dollar_vol_60"), wide("adjusted_close")[bt.XIU], b.groupby("ticker").date.max(), divs


def credit(tr: pd.DataFrame, divs: dict) -> pd.DataFrame:
    """Add the dividends paid while held (ex-date after the entry day, up to the exit day) to each trade, as
    cash at the exit. Prices are not dividend-adjusted, so without this a special distribution reads as a crash
    (FEC.TO 2026-06-24: $8.34 paid, -49% recorded). +20% trades sell everything in one leg."""
    tr = tr.copy()
    got = []
    for e in tr.itertuples():
        d = divs.get(e.ticker)
        got.append(float(d[(d.index > e.entry_date) & (d.index <= e.exit_date)].sum()) if d is not None else 0.0)
    got = np.array(got)
    add = got / tr["entry"].to_numpy()
    tr["div"] = add
    tr["net"] = tr["net"] + add
    if "gross" in tr:
        tr["gross"] = tr["gross"] + add
    tr["r"] = tr["net"] / (1 - tr["stop"] / tr["entry"])
    tr["legs"] = [legs[:-1] + [(legs[-1][0], legs[-1][1], legs[-1][2] + g / legs[-1][1])] for legs, g in zip(tr["legs"], got)]
    return tr


def market(data, as_traded):
    m = bt.Market(data)
    close = pd.DataFrame({t: d["Close"].reindex(m.cal) for t, d in m.bars.items()})
    vol = pd.DataFrame({t: d["Volume"].reindex(m.cal) for t, d in m.bars.items()})
    dollar = (close * vol).fillna(0.0).rolling(20).mean()
    px = as_traded.reindex(index=m.cal, columns=close.columns)
    m.eligible = (px >= bt.MIN_PRICE) & (dollar >= bt.MIN_DOLLAR) & (close.notna().cumsum() >= bt.MIN_HISTORY)
    return m, dollar


def tiered(mdv: pd.DataFrame, dollar: pd.DataFrame):
    def cost(t, day, entry, stop):
        v = mdv.at[day, t] if (day in mdv.index and t in mdv.columns) else np.nan
        if not np.isfinite(v) or v <= 0:
            v = dollar.at[day, t]
        base = next(c for lo, c in TIERS if v >= lo)
        value = min(mb.RISK / max(1 - stop / entry, 1e-9), mb.MAX_WEIGHT) * BOOK
        return base + 2 * IMPACT * (value / v * 100 if v > 0 else 0.0)
    return cost


def tr_cagr(xiu_tr: pd.Series, start: str, end: str) -> float:
    x = xiu_tr.loc[start:end].dropna()
    return (x.iloc[-1] / x.iloc[0]) ** (365.25 / (x.index[-1] - x.index[0]).days) - 1


def run(st, tr, xiu_tr, name):
    rows = {}
    for p in ("A", "B", "C"):
        r = mb.line(st, tr, p)
        r["xiu_tr_cagr"] = tr_cagr(xiu_tr, *mb.PERIODS[p])
        r["pass"] = bool(mb.verdict({**r, "xiu_cagr": r["xiu_tr_cagr"]})) if r.get("n", 0) else False
        rows[(name, p)] = r
    return rows


def main() -> int:
    data, as_traded, mdv, xiu_tr, last, divs = load()
    m, dollar = market(data, as_traded)
    print(f"names {len(m.bars)}; ended before {LIVE_AT}: {(last.drop(bt.XIU) < LIVE_AT).sum()}", flush=True)
    st = mb.Study(data, None, market=m)
    out = {}
    flat = st.peers(credit(st.trades("stop", "t20"), divs), "t20")
    out.update(run(st, flat, xiu_tr, "R1 flat 0.5%"))
    alive = set(last[last >= LIVE_AT].index)
    out.update(run(st, flat[flat.ticker.isin(alive)].reset_index(drop=True), xiu_tr, "R1s survivors"))
    st.cost = tiered(mdv, dollar)
    tier = st.peers(credit(st.trades("stop", "t20"), divs), "t20")
    out.update(run(st, tier, xiu_tr, "R2 tiered"))
    big = np.array([dollar.at[d, t] >= FLOOR for t, d in zip(tier.ticker, tier.signal)])
    out.update(run(st, tier[big].reset_index(drop=True), xiu_tr, "R3 tiered >=$5M"))
    tab = pd.DataFrame(out).T
    tab.index.names = ["run", "period"]
    mb.OUT.mkdir(parents=True, exist_ok=True)
    tab.to_csv(mb.OUT / "eodhd_retest.csv")
    tier.assign(alive=tier.ticker.isin(alive), dv20=[dollar.at[d, t] for t, d in zip(tier.ticker, tier.signal)]
                ).drop(columns=["legs"]).to_csv(mb.OUT / "eodhd_trades.csv", index=False)
    pd.set_option("display.width", 250, "display.max_columns", 40)
    cols = ["n", "win", "net", "lo", "hi", "ex", "ex_lo", "ex_hi", "cagr", "xiu_cagr", "xiu_tr_cagr", "max_dd", "pass"]
    print(tab[cols].to_string())
    print("trades that ended because the name stopped trading:", int((tier.why == "open").sum() - (tier.exit_date >= LIVE_AT).sum()))
    print("trades with dividends:", int((tier["div"] > 0).sum()), "| mean credit:", round(float(tier["div"].mean()), 4),
          "| largest:", tier.nlargest(3, "div")[["ticker", "entry_date", "div"]].to_dict("records"))
    print("mean cost R2:", round(float(tier.cost.mean()), 4), "| share below $5M:", round(float(1 - big.mean()), 3))
    return 0


def week() -> int:
    """The live email's rule (first evening within 3% of the pivot, order standing 5 sessions, +20% / stop),
    on all names with costs by liquidity, over all years (2012-11-01..2026-11-24)."""
    data, as_traded, mdv, xiu_tr, _, divs = load()
    m, dollar = market(data, as_traded)
    st = mb.Study(data, None, market=m)
    cost = tiered(mdv, dollar)
    rows, emails = [], 0
    start, end = mb.PERIODS["A"][0], mb.PERIODS["C"][1]
    for t in st.a:
        i = st.idx[t]
        for x in mm.week_trades(st.a[t], st.ok[t], st.setups[t], cancel=False):
            if not start <= str(i[x["t"]].date()) <= end:
                continue
            emails += 1
            if x["state"] == "bought":
                c = cost(t, i[x["t"]], x["entry"], x["stop"])
                rows.append({"ticker": t, "signal": i[x["t"]], "entry_date": i[x["k"]], "exit_date": i[x["end"]], "entry": x["entry"], "stop": x["stop"],
                             "net": x["ret"] - c, "cost": c, "r": (x["ret"] - c) / (1 - x["stop"] / x["entry"]), "bars": x["bars"],
                             "why": x["why"], "legs": [(i[j], f, p) for j, f, p in x["legs"]], "rank": st.rank.at[i[x["t"]], t]})
    tr = credit(pd.DataFrame(rows).sort_values(["entry_date", "ticker"]).reset_index(drop=True), divs)
    s, b = mb.stats(tr), mb.portfolio(tr, m, start, end)
    win = tr[tr.net > 0]
    print(f"emails {emails}; bought {len(tr)} ({len(tr) / emails:.0%}); win {s['win']:.0%}; avg win {s['avg_win']:+.1%} / "
          f"loss {s['avg_loss']:+.1%}; net a trade {s['net']:+.2%} ({s['lo']:+.2%}..{s['hi']:+.2%}); median bars winner "
          f"{win.bars.median():.0f}; book {b['cagr']:.1%} a year (max dd {b['max_dd']:.0%}); XIU price {b['xiu_cagr']:.1%}, "
          f"with dividends {tr_cagr(xiu_tr, start, end):.1%}")
    for p in ("A", "B", "C"):
        x = mb.period(tr, p)
        print(p, f"net {x.net.mean():+.2%}", f"book {mb.portfolio(x, m, *mb.PERIODS[p])['cagr']:.1%}",
              f"XIU with dividends {tr_cagr(xiu_tr, *mb.PERIODS[p]):.1%}")
    return 0


if __name__ == "__main__":
    raise SystemExit(week() if sys.argv[1:] == ["week"] else main())
