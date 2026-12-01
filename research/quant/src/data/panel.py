"""
Phase 1: the canonical in-sample panel (date, ticker) -> base features, forward returns.

Information timing
  - Every feature on row T uses data up to and including the close of T.
  - Labels start after the signal is actionable: fwd_oc_1 = open T+1 -> close T+1;
    fwd_cc_h = total return close T+1 -> close T+1+h (enter at T+1's close).
  - All arithmetic runs on a (session x ticker) grid, so a missing bar or a quarantined return
    makes a window NaN instead of silently spanning a gap.
  - Nothing after config insample_end is read (load_bars' holdout guard); labels that would
    need later data are NaN.

Usage: python -m research.quant.src.data.panel     (writes the panel + reports/01_dataset.md)
"""
from __future__ import annotations

from pathlib import Path
from typing import Dict, List

import numpy as np
import pandas as pd

from research.quant.src import config
from research.quant.src.data.load import DERIVED, load_bars, securities

XIC_DIR = config.ROOT / "cache" / "xic_holdings"
GRID_COLS = ["ret_tr", "open", "high", "low", "close", "split_adj_close", "split_ratio", "dividend",
             "volume", "med_dollar_vol_60", "copied_open"]


# ---- grid --------------------------------------------------------------------------------------
def load_grid(start: str, end, tickers: List[str], allow_holdout: bool = False) -> Dict[str, pd.DataFrame]:
    """Wide frames (sessions x tickers) for the given tickers; quarantined returns are NaN.
    allow_holdout: Phase 8 only (passed through to load_bars' guard)."""
    b = load_bars(start, end, columns=GRID_COLS, universe_only=False, allow_holdout=allow_holdout)
    b = b[b.ticker.isin(set(tickers))]
    cal = pd.read_parquet(DERIVED / "calendar.parquet").date
    cal = cal[(cal >= pd.Timestamp(start)) & (cal <= b.date.max())]
    w = {c: b.pivot(index="date", columns="ticker", values=c).reindex(cal) for c in GRID_COLS}
    w["in_universe"] = b.pivot(index="date", columns="ticker", values="in_universe").reindex(cal).fillna(False).astype(bool)
    return w


# ---- features (data up to T) --------------------------------------------------------------------
def _roll_sum(x: pd.DataFrame, n: int) -> pd.DataFrame:
    return x.rolling(n, min_periods=n).sum()


def compute_features(w: Dict[str, pd.DataFrame], bench: str) -> Dict[str, pd.DataFrame]:
    ret = w["ret_tr"]
    lr = np.log1p(ret)
    f: Dict[str, pd.DataFrame] = {}
    for n in (1, 5, 20, 60, 252):
        f[f"mom_{n}"] = np.expm1(_roll_sum(lr, n))
    for n in (20, 60):
        f[f"vol_{n}"] = ret.rolling(n, min_periods=n).std() * np.sqrt(252)
    f["dollar_vol_60"] = w["med_dollar_vol_60"]
    base = w["volume"].shift(1).rolling(20, min_periods=20).median()
    f["volume_shock"] = w["volume"] / base.where(base > 0)   # no baseline volume -> NaN, not inf
    px = w["split_adj_close"]
    for n in (50, 200):
        f[f"dist_ma_{n}"] = px / px.rolling(n, min_periods=n).mean() - 1
    # overnight (incl. split + dividend) and intraday return of T; their product is ret_tr
    f["overnight_ret"] = (w["open"] * w["split_ratio"] + w["dividend"]) / w["close"].shift(1) - 1
    f["intraday_ret"] = w["close"] / w["open"] - 1
    f["copied_open"] = w["copied_open"].astype(float)
    # Corwin-Schultz (2012) spread from T-1 and T highs/lows, split-adjusted basis
    k = w["split_adj_close"] / w["close"]
    h, l = w["high"] * k, w["low"] * k
    beta = np.log(h / l) ** 2 + np.log(h.shift(1) / l.shift(1)) ** 2
    hh, ll = np.maximum(h, h.shift(1)), np.minimum(l, l.shift(1))
    gamma = np.log(hh / ll) ** 2
    c = 3 - 2 * np.sqrt(2)
    alpha = (np.sqrt(2 * beta) - np.sqrt(beta)) / c - np.sqrt(gamma / c)
    f["cs_spread"] = (2 * (np.exp(alpha) - 1) / (1 + np.exp(alpha))).clip(lower=0)
    f["bench_ret"] = pd.DataFrame({t: ret[bench] for t in ret.columns}, index=ret.index)
    # streaks: consecutive sessions ending at T with ret < 0 (down) / > 0 (up); a missing
    # return breaks the streak and the streak on that day is NaN
    for name, hit in (("down_streak", ret < 0), ("up_streak", ret > 0)):
        h = hit.astype(int)
        c = h.cumsum()
        streak = c - c.where(h == 0).ffill().fillna(0)
        f[name] = streak.where(ret.notna())
    daily_vol = f["vol_20"] / np.sqrt(252)
    f["ret_z"] = ret / daily_vol                        # T's return in units of its 20-day daily vol
    f["gap_z"] = f["overnight_ret"] / daily_vol         # T's overnight gap, same units
    return f


# ---- labels (from T+1 on) -----------------------------------------------------------------------
def compute_labels(w: Dict[str, pd.DataFrame], horizons, bench: str) -> Dict[str, pd.DataFrame]:
    lr = np.log1p(w["ret_tr"])
    out: Dict[str, pd.DataFrame] = {}
    out["fwd_oc_1"] = (w["close"] / w["open"] - 1).shift(-1)
    out["fwd_open_copied"] = w["copied_open"].astype(float).shift(-1)
    for h in horizons:
        # close T+1 -> close T+1+h uses returns of sessions T+2 .. T+1+h
        s = _roll_sum(lr, h).shift(-(h + 1))
        out[f"fwd_cc_{h}"] = np.expm1(s)
        b = out[f"fwd_cc_{h}"][bench]
        out[f"bench_fwd_cc_{h}"] = pd.DataFrame({t: b for t in s.columns}, index=s.index)
        out[f"fwd_cc_{h}_xs"] = out[f"fwd_cc_{h}"] - out[f"bench_fwd_cc_{h}"]
    return out


def winsorize(s: pd.Series, by: pd.Series, pct: float = 0.01) -> pd.Series:
    """Cross-sectional winsorizing per date, for ESTIMATION only (the panel stays raw)."""
    lo = s.groupby(by).transform(lambda x: x.quantile(pct))
    hi = s.groupby(by).transform(lambda x: x.quantile(1 - pct))
    return s.clip(lo, hi)


# ---- sectors (point in time) --------------------------------------------------------------------
def xic_sectors() -> pd.DataFrame:
    """(as_of, ticker, sector) from BlackRock files; usable from the session AFTER as_of.
    Empty outside Canada (no BlackRock files)."""
    rows = []
    if not config.mkt()["xic_dir"]:
        return pd.DataFrame({"as_of": pd.Series(dtype="datetime64[ns]"), "ticker": pd.Series(dtype=object),
                             "sector": pd.Series(dtype=object)})
    for p in sorted(XIC_DIR.glob("*.csv")):
        x = pd.read_csv(p, skiprows=2, thousands=",")
        x = x[(x["Asset Class"] == "Equity") & x.Ticker.notna()]
        for t, s in zip(x.Ticker.astype(str), x.Sector.astype(str)):
            rows.append((pd.Timestamp(p.stem), t.replace(".", "-") + ".TO", s))
    return pd.DataFrame(rows, columns=["as_of", "ticker", "sector"])


# ---- build --------------------------------------------------------------------------------------
def build_range(start: str, i0, i1, allow_holdout: bool = False) -> pd.DataFrame:
    """Panel rows for universe ticker-days in [i0, i1], features from bars since `start`.
    Labels only use data up to i1 (the grid ends there)."""
    c = config.cfg()
    bench = c["benchmark"]
    u = load_bars(str(pd.Timestamp(i0).date()), i1, columns=["ticker", "date"], allow_holdout=allow_holdout)
    tickers = sorted(set(u.ticker)) + [bench]
    w = load_grid(start, i1, tickers, allow_holdout=allow_holdout)
    f = compute_features(w, bench)
    lab = compute_labels(w, c["horizons"], bench)
    keep = w["in_universe"].loc[i0:i1]
    stacked = {k: v.loc[i0:i1].where(keep).stack() for k, v in {**f, **lab}.items()}
    panel = pd.DataFrame(stacked)
    panel.index.names = ["date", "ticker"]
    # rows: every universe ticker-day (stack drops all-NaN rows, so start from the mask)
    idx = keep.stack()
    panel = panel.reindex(idx[idx].index).reset_index()
    panel["exchange"] = panel.ticker.str.rsplit(".", n=1).str[1]
    sec = xic_sectors().sort_values("as_of")
    panel = panel.sort_values("date")
    if len(sec):
        panel = pd.merge_asof(panel, sec.rename(columns={"as_of": "date"}), on="date", by="ticker",
                              allow_exact_matches=False, direction="backward")
    else:                                   # no point-in-time sector source (US)
        panel["sector"] = pd.Series(np.nan, index=panel.index, dtype=object)
    buckets = sorted(c["costs_round_trip_bps"], key=lambda b: -b["min_dollar_volume"])
    panel["cost_bps"] = np.nan
    for b in reversed(buckets):
        panel.loc[panel.dollar_vol_60 >= b["min_dollar_volume"], "cost_bps"] = b["bps"]
    panel = panel.sort_values(["date", "ticker"]).reset_index(drop=True)
    assert panel.date.max() <= pd.Timestamp(i1) and panel.date.min() >= pd.Timestamp(i0)
    return panel


def build() -> pd.DataFrame:
    c = config.cfg()
    panel = build_range(c["dates"]["lookback_start"], config.date("insample_start"), config.date("insample_end"))
    panel.to_parquet(config.path("panel"), index=False)
    return panel


def main() -> None:
    from research.quant.src.data.panel_report import write_report
    p = build()
    print(f"panel: {len(p):,} rows, {p.ticker.nunique()} tickers, {p.date.min().date()}..{p.date.max().date()}")
    write_report(p)


if __name__ == "__main__":
    main()
