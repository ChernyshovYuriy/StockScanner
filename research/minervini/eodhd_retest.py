"""
Minervini re-test on survivorship-free EODHD data (PLAN.md, "Re-test on survivorship-free data").
Same rules as the chosen run (stop entry, all sold at +20%); only data, costs and benchmark change.
No network.

    python -m research.minervini.eodhd_retest
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from research.breakouts import backtest as bt
from research.minervini import backtest as mb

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
            "quarantine", "med_dollar_vol_60"]
    b = pd.read_parquet(DERIVED / "bars.parquet", columns=cols, filters=[("date", ">=", pd.Timestamp(START))])
    b = b[b.ticker.isin(keep) & ~b.quarantine & (b.close > 0)]
    f = b.split_adj_close / b.close
    b = b.assign(Open=b.open * f, High=b.high * f, Low=b.low * f, Close=b.split_adj_close, Volume=b.volume / f)
    # names that could ever be eligible: as-traded close >= $1 and 20-day dollar volume >= $1M somewhere
    b = b.sort_values(["ticker", "date"])
    dv20 = (b.close * b.volume).groupby(b.ticker).transform(lambda s: s.rolling(20).mean())
    ever = set(b.loc[(b.close >= bt.MIN_PRICE) & (dv20 >= bt.MIN_DOLLAR), "ticker"]) | {bt.XIU}
    b = b[b.ticker.isin(ever)]
    data = {t: g.set_index("date")[["Open", "High", "Low", "Close", "Volume"]] for t, g in b.groupby("ticker")}
    wide = lambda col: b.pivot(index="date", columns="ticker", values=col)
    return data, wide("close"), wide("med_dollar_vol_60"), wide("adjusted_close")[bt.XIU], b.groupby("ticker").date.max()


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
    data, as_traded, mdv, xiu_tr, last = load()
    m, dollar = market(data, as_traded)
    print(f"names {len(m.bars)}; ended before {LIVE_AT}: {(last.drop(bt.XIU) < LIVE_AT).sum()}", flush=True)
    st = mb.Study(data, None, market=m)
    out = {}
    flat = st.trades("stop", "t20")
    flat = st.peers(flat, "t20")
    out.update(run(st, flat, xiu_tr, "R1 flat 0.5%"))
    alive = set(last[last >= LIVE_AT].index)
    out.update(run(st, flat[flat.ticker.isin(alive)].reset_index(drop=True), xiu_tr, "R1s survivors"))
    st.cost = tiered(mdv, dollar)
    tier = st.peers(st.trades("stop", "t20"), "t20")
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
    print("mean cost R2:", round(float(tier.cost.mean()), 4), "| share below $5M:", round(float(1 - big.mean()), 3))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
