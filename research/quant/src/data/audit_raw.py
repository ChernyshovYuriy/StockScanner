"""
Read-only audit of the raw EODHD store (research/quant/data/eodhd_canada.duckdb).

Checks (each prints a section; nothing is changed):
  A  integrity: duplicate keys, NULLs, non-positive prices, OHLC consistency
  B  calendar: bars on weekends / TSX holidays, sessions missing from a ticker's own span,
     against a rule-based TSX calendar (2008+, when Family Day began)
  C  corporate actions: a total return rebuilt from raw close + splits + dividends,
     compared day by day with EODHD's adjusted_close return
  D  survivorship + independent prices: every BlackRock XIC member-month since 2017 is
     matched to an EODHD ticker by symbol AND by price (raw close within 1% of BlackRock's)
  E  duplicate histories: tickers whose raw closes are identical over a long overlap (renames)

Usage: python -m research.quant.src.data.audit_raw [--since 2008-01-01] > report.txt
"""
from __future__ import annotations

import argparse
import datetime as dt
import re
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[4]
DB_PATH = ROOT / "research" / "quant" / "data" / "eodhd_canada.duckdb"
XIC_DIR = ROOT / "cache" / "xic_holdings"


# ---- TSX calendar ------------------------------------------------------------------------
def _easter(y: int) -> dt.date:
    a = y % 19; b, c = divmod(y, 100); d, e = divmod(b, 4); f = (b + 8) // 25
    g = (b - f + 1) // 3; h = (19 * a + b - d - g + 15) % 30; i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7; m = (a + 11 * h + 22 * l) // 451
    mo, da = divmod(h + l - 7 * m + 114, 31)
    return dt.date(y, mo, da + 1)


def _nth_monday(y: int, m: int, n: int) -> dt.date:
    d = dt.date(y, m, 1)
    d += dt.timedelta(days=(0 - d.weekday()) % 7)
    return d + dt.timedelta(weeks=n - 1)


def tsx_holidays(y: int) -> set:
    """Rule-based full-day TSX closures (2008+). Weekend holidays roll to Monday."""
    def roll(d):
        while d.weekday() >= 5:
            d += dt.timedelta(days=1)
        return d
    vd = dt.date(y, 5, 24)
    while vd.weekday() != 0:
        vd -= dt.timedelta(days=1)
    h = {roll(dt.date(y, 1, 1)), _nth_monday(y, 2, 3), _easter(y) - dt.timedelta(days=2), vd,
         roll(dt.date(y, 7, 1)), _nth_monday(y, 8, 1), _nth_monday(y, 9, 1), _nth_monday(y, 10, 2)}
    x, b = dt.date(y, 12, 25), dt.date(y, 12, 26)
    if x.weekday() == 5:
        x, b = dt.date(y, 12, 27), dt.date(y, 12, 28)
    elif x.weekday() == 6:
        x, b = dt.date(y, 12, 26), dt.date(y, 12, 27)
    elif x.weekday() == 4:
        b = dt.date(y, 12, 28)
    return h | {x, b}


def tsx_sessions(start: str, end) -> pd.DatetimeIndex:
    hol = set().union(*(tsx_holidays(y) for y in range(pd.Timestamp(start).year, pd.Timestamp(end).year + 1)))
    return pd.DatetimeIndex([d for d in pd.bdate_range(start, end) if d.date() not in hol])


# ---- corporate actions -------------------------------------------------------------------
def split_ratio(text: str) -> float:
    """EODHD '1.000000/10.000000' = 1 new share for 10 old -> price x10 -> ratio new/old = 0.1."""
    num, den = (float(x) for x in text.split("/"))
    return num / den


def total_return(px: pd.DataFrame, divs: pd.DataFrame, splits: pd.DataFrame) -> pd.Series:
    """Daily total return from raw closes: (close_t * shares_ratio + dividend_t) / close_{t-1} - 1.
    A split on day t multiplies share count by ratio (2 for 2:1), so price falls by 1/ratio."""
    close = px["close"]
    ratio = pd.Series(1.0, index=close.index)
    for d, s in splits.items():
        if d in ratio.index:
            ratio[d] *= s
    div = divs.groupby(level=0).sum().reindex(close.index).fillna(0.0)
    return (close * ratio + div) / close.shift() - 1


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", default="2008-01-01")
    a = ap.parse_args(argv)
    since = a.since
    con = duckdb.connect(str(DB_PATH), read_only=True)
    P = lambda *x: print(*x, flush=True)

    P(f"# Raw EODHD store audit, rows from {since}\n")
    P(con.execute("SELECT endpoint, status, count(*) n, sum(n_rows) rows FROM fetch_log GROUP BY ALL ORDER BY ALL").df().to_string(index=False))
    sym = con.execute("SELECT ticker, any_value(type) type, bool_or(delisted) delisted, any_value(name) name, any_value(exchange) exchange FROM symbols GROUP BY ticker").df()
    px = con.execute(f"SELECT * FROM prices WHERE date >= '{since}' ORDER BY ticker, date").df()
    px["date"] = pd.to_datetime(px["date"])
    P(f"\nprices since {since}: {len(px):,} rows, {px.ticker.nunique():,} tickers, {px.date.min().date()}..{px.date.max().date()}")

    # A integrity
    P("\n## A integrity")
    P("duplicate (ticker,date):", int(px.duplicated(['ticker', 'date']).sum()))
    P("NULLs:", px[["open", "high", "low", "close", "adjusted_close", "volume"]].isna().sum().to_dict())
    P("non-positive close:", int((px.close <= 0).sum()), " non-positive open/high/low:", int(((px[["open", "high", "low"]] <= 0).any(axis=1)).sum()))
    bad = (px.high < px[["open", "close"]].max(axis=1) * (1 - 1e-6)) | (px.low > px[["open", "close"]].min(axis=1) * (1 + 1e-6))
    P(f"OHLC inconsistent rows: {int(bad.sum())} ({bad.mean():.4%}) in {px[bad].ticker.nunique()} tickers")

    # B calendar
    P("\n## B calendar")
    sess = tsx_sessions(since, px.date.max())
    sset = set(sess)
    off = px[~px.date.isin(sset)]
    P(f"bars on non-sessions: {len(off)} in {off.ticker.nunique()} tickers; by date (top): {off.date.dt.date.value_counts().head(12).to_dict()}")
    pos = pd.Series(np.arange(len(sess)), index=sess)
    on = px[px.date.isin(sset)]
    g = on.groupby("ticker").date.agg(["min", "max", "count"])
    g["span"] = pos[g["max"]].values - pos[g["min"]].values + 1
    g["missing"] = g["span"] - g["count"]
    P(f"sessions missing inside a ticker's span: {int(g.missing.sum()):,} of {int(g.span.sum()):,} ({g.missing.sum() / g.span.sum():.3%}); tickers with any: {int((g.missing > 0).sum())}")
    # missing by date across liquid-ish names: which sessions does the whole feed lack?
    cnt = on.groupby("date").ticker.nunique().reindex(sess).fillna(0)
    roll = cnt.rolling(21, center=True, min_periods=5).median()
    thin = cnt[cnt < 0.7 * roll]
    P(f"sessions with <70% of the usual ticker count: {[(d.date(), int(v)) for d, v in thin.items()]}")

    # C corporate actions
    P("\n## C corporate actions: rebuilt total return vs EODHD adjusted_close return")
    dv = con.execute(f"SELECT ticker, date, value FROM dividends WHERE date >= '{since}'").df()
    sp = con.execute(f"SELECT ticker, date, split FROM splits WHERE date >= '{since}'").df()
    dv["date"] = pd.to_datetime(dv.date); sp["date"] = pd.to_datetime(sp.date)
    sp["ratio"] = sp.split.map(split_ratio)
    P(f"dividend events {len(dv):,} ({dv.ticker.nunique()} tickers); split events {len(sp):,} ({sp.ticker.nunique()} tickers); unparseable/zero split ratios: {int((~np.isfinite(sp.ratio) | (sp.ratio <= 0)).sum())}")
    dvg = {t: g.set_index("date").value for t, g in dv.groupby("ticker")}
    spg = {t: g.set_index("date").ratio for t, g in sp.groupby("ticker")}
    rows = []
    for t, g in px.groupby("ticker", sort=False):
        g = g.set_index("date")
        tr = total_return(g, dvg.get(t, pd.Series(dtype=float)), spg.get(t, pd.Series(dtype=float)))
        ar = g.adjusted_close / g.adjusted_close.shift() - 1
        diff = (tr - ar).abs()
        m = diff > 0.005
        if m.any():
            for d in diff[m].index:
                rows.append((t, d, round(tr[d], 4), round(ar[d], 4), g.close.shift()[d], g.close[d],
                             dvg.get(t, pd.Series(dtype=float)).get(d, 0.0), spg.get(t, pd.Series(dtype=float)).get(d, 1.0)))
    brk = pd.DataFrame(rows, columns=["ticker", "date", "rebuilt_tr", "eodhd_adj_r", "prev_close", "close", "div", "split"])
    P(f"days where rebuilt total return and EODHD adjusted return differ by >0.5%: {len(brk):,} in {brk.ticker.nunique() if len(brk) else 0} tickers")
    if len(brk):
        brk["kind"] = np.where(brk["div"] > 0, "dividend day", np.where(brk["split"] != 1, "split day", "no event"))
        P(brk.kind.value_counts().to_dict())
        P(brk.sort_values("date").groupby("kind").tail(6).to_string(index=False))

    # D survivorship + independent price check vs BlackRock XIC
    P("\n## D XIC members since 2017: matched by symbol and price (raw close within 1%)")
    closes = px.set_index(["ticker", "date"]).close
    codes = {}
    for t in sym.ticker:
        base = t.rsplit(".", 1)[0]
        codes.setdefault(re.sub(r"_old\d*$", "", base), []).append(t)
    res = []
    for p in sorted(XIC_DIR.glob("*.csv")):
        d = pd.Timestamp(p.stem)
        if d < pd.Timestamp("2017-01-01") or d < pd.Timestamp(since):
            continue
        x = pd.read_csv(p, skiprows=2, thousands=",")
        x = x[(x["Asset Class"] == "Equity") & x.Ticker.notna()]
        for tk, nm, pr, w in zip(x.Ticker.astype(str), x.Name, pd.to_numeric(x.Price, errors="coerce"), pd.to_numeric(x["Weight (%)"], errors="coerce")):
            code = tk.replace(".", "-").replace("/", "-").replace(" ", "-")
            cands = [c for c in codes.get(code, []) if c.endswith(".TO")]
            got, best = None, None
            for c in cands:
                v = closes.get((c, d))
                if v is not None and pr and pr == pr:
                    err = abs(v / pr - 1)
                    if best is None or err < best:
                        best, got = err, c
            res.append((d, tk, nm, w, pr, got, best, len(cands)))
    r = pd.DataFrame(res, columns=["as_of", "xic", "name", "weight", "br_price", "ticker", "err", "n_cands"])
    r["status"] = np.select([r.ticker.notna() & (r.err <= 0.01), r.ticker.notna(), r.n_cands > 0],
                            ["matched", "price_mismatch", "symbol_no_bar"], "symbol_missing")
    by = r.groupby(r.as_of.dt.year).apply(lambda g: pd.Series({
        "member_months": len(g), "matched_%": round(100 * (g.status == "matched").mean(), 2),
        "weight_matched_%": round(100 * g.weight[g.status == "matched"].sum() / g.weight.sum(), 2)}))
    P(by.to_string())
    P("status counts:", r.status.value_counts().to_dict())
    P("not matched (distinct members, latest month seen):")
    nm = r[r.status != "matched"].sort_values("as_of").groupby("xic").tail(1)
    P(nm[["as_of", "xic", "name", "weight", "br_price", "ticker", "err", "status"]].sort_values("weight", ascending=False).head(60).to_string(index=False))

    # E duplicate histories (renames keep both symbols)
    P("\n## E identical histories under two tickers (>= 250 common days, closes equal on >= 99%)")
    tail = px[px.date >= px.date.max() - pd.Timedelta(days=3650)]
    key = tail.assign(k=(tail.close * 1e4).round().astype("int64")).groupby("ticker").apply(lambda g: g.set_index("date").k)
    # bucket by a fingerprint of the first 20 closes to keep this cheap
    fp = tail.sort_values("date").groupby("ticker").close.apply(lambda s: tuple(np.round(s.values[:20], 4)))
    pairs = []
    for f, grp in fp.groupby(fp):
        ts = list(grp.index)
        for i in range(len(ts)):
            for j in range(i + 1, len(ts)):
                a_, b_ = key.loc[ts[i]], key.loc[ts[j]]
                common = a_.index.intersection(b_.index)
                if len(common) >= 250 and (a_[common] == b_[common]).mean() >= 0.99:
                    pairs.append((ts[i], ts[j], len(common)))
    P(f"pairs found (first-20-close fingerprint, may miss pairs starting at different dates): {len(pairs)}")
    for pr_ in pairs[:40]:
        P("  ", pr_)


if __name__ == "__main__":
    main()
