"""Phase 10 cross-asset series: EODHD daily bars for a fixed list of US-listed ETFs and the VIX index
(pre-registered in docs/PLAN.md, Phase 10). Stored in research/quant/data/eodhd_xasset.duckdb;
`check` applies the pre-registered quality rule and writes the usable returns.

Usage: python -m research.quant.src.data.cross_asset {fetch,check}
"""
from __future__ import annotations

import sys
from datetime import datetime, timezone

import duckdb
import numpy as np
import pandas as pd

from research.quant.src import config
from research.quant.src.data.calendars import nyse_sessions
from research.quant.src.data.eodhd_download import Client

DB = config.ROOT / "research" / "quant" / "data" / "eodhd_xasset.duckdb"
SERIES = {
    "commodity": ["GLD", "SLV", "PPLT", "USO", "UNG", "CPER", "URA", "DBA", "DBC", "GDX", "GDXJ", "SIL", "XME",
                  "COPX", "LIT", "XOP", "OIH"],
    "rates": ["TLT", "IEF", "SHY", "TIP", "LQD", "HYG"],
    "fx": ["UUP", "FXC", "FXE", "FXY", "FXA"],
    "vol": ["VIX.INDX"],
    "equity": ["EEM", "EFA", "EWC", "EWJ", "FXI", "IWM", "QQQ", "MTUM", "USMV", "IWD", "IWF"],
    "sector": ["XLE", "XLB", "XLF", "XLK", "XLU", "XLV", "XLY", "XLP", "XLI", "XLRE", "XLC", "KRE", "SMH", "XBI"],
}
CODES = [c if "." in c else f"{c}.US" for g in SERIES.values() for c in g]
CHECK_FROM = "2015-01-01"
MAX_GAP = 3            # missing NYSE sessions in a row
JUMP = 0.25            # a one-day move beyond 25% that reverses within 5 sessions


def fetch() -> None:
    con = duckdb.connect(str(DB))
    con.execute("CREATE TABLE IF NOT EXISTS bars (ticker VARCHAR, date DATE, open DOUBLE, high DOUBLE, low DOUBLE, "
                "close DOUBLE, adjusted_close DOUBLE, volume DOUBLE, PRIMARY KEY (ticker, date))")
    con.execute("CREATE TABLE IF NOT EXISTS fetch_log (ticker VARCHAR PRIMARY KEY, status VARCHAR, n_rows INTEGER, "
                "fetched_at TIMESTAMP)")
    done = {r[0] for r in con.execute("SELECT ticker FROM fetch_log").fetchall()}
    cl = Client(rate=2.0)
    for code in CODES:
        if code in done:
            continue
        rows = cl.get(f"eod/{code}", **{"from": "2007-01-01"}) or []
        df = pd.DataFrame(rows)
        if len(df):
            df = df.assign(ticker=code)[["ticker", "date", "open", "high", "low", "close", "adjusted_close", "volume"]]
            df["date"] = pd.to_datetime(df.date).dt.date
            con.execute("DELETE FROM bars WHERE ticker = ?", [code])
            con.register("df", df)
            con.execute("INSERT INTO bars SELECT * FROM df")
            con.unregister("df")
        con.execute("INSERT OR REPLACE INTO fetch_log VALUES (?, ?, ?, ?)",
                    [code, "ok" if len(df) else "empty", len(df), datetime.now(timezone.utc).replace(tzinfo=None)])
        print(f"{code}: {len(df)} bars" + (f" {df.date.min()}..{df.date.max()}" if len(df) else ""), flush=True)
    con.close()


def check() -> pd.DataFrame:
    """Pre-registered quality rule; returns (and saves) one row per series with its verdict."""
    con = duckdb.connect(str(DB), read_only=True)
    b = con.execute("SELECT ticker, date, close, adjusted_close FROM bars ORDER BY ticker, date").df()
    con.close()
    b["date"] = pd.to_datetime(b.date)
    sess = nyse_sessions(CHECK_FROM, b.date.max())
    rows, rets = [], {}
    for code in CODES:
        g = b[b.ticker == code].set_index("date")
        if g.empty:
            rows.append((code, "dropped", "no data", None, None)); continue
        px = (g.close if code.endswith(".INDX") else g.adjusted_close).astype(float)
        on = px.reindex(sess)
        first = on.first_valid_index()
        miss = on.loc[first:].isna() if first is not None else pd.Series(dtype=bool)
        run = (miss.groupby((~miss).cumsum()).cumsum()).max() if len(miss) else 0
        r = px.pct_change() if not code.endswith(".INDX") else px.diff() / 100.0   # VIX: change in level (vol points / 100)
        big = r[(r.abs() > JUMP) & (r.index >= CHECK_FROM)]
        rev = [d for d in big.index if (r.loc[d:].iloc[1:6] * np.sign(r.loc[d]) < -JUMP / 2).any()]
        why = []
        if first is None or first > pd.Timestamp("2015-06-01"):
            why.append(f"starts {None if first is None else first.date()}")
        if run > MAX_GAP:
            why.append(f"gap of {int(run)} sessions")
        if rev and not code.endswith(".INDX"):
            why.append(f"reversing jumps {[str(d.date()) for d in rev[:3]]}")
        rows.append((code, "dropped" if why else "ok", "; ".join(why), g.index.min().date(), g.index.max().date()))
        if not why:
            rets[code] = r
    out = pd.DataFrame(rows, columns=["ticker", "verdict", "why", "first", "last"])
    ret = pd.DataFrame(rets)
    ret.index.name = "date"
    ret.to_parquet(config.ROOT / "research" / "quant" / "data" / "xasset_returns.parquet")
    print(out.to_string(index=False))
    return out


if __name__ == "__main__":
    {"fetch": fetch, "check": check}[sys.argv[1]]()
