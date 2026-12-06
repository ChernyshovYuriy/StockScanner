"""
Per-ticker record of every Minervini setup the live rule finds: the foundation for later analysis (owner's request
2026-12-06, after MINERVINI_SHORT_TERM_FINDINGS.md). Nothing here decides or trades anything; it stores.

For each setup (ticker, signal evening), in the same SQLite schema for the live scan and for the history:
- `setups`: everything known at the signal's close (pivot, rest, volume, averages, 52-week range, strength rank,
  returns, volatility, dollar volume), the order as emailed (one week, filled at max(open, pivot), not above 1.05 x
  pivot), the +20% method's exit, and what happened after the fill (highest high, lowest low and close at 5/10/20/60
  sessions, XIU over the same sessions, sessions to +2/+5/+10/+20%). Outcomes are NULL until their session has passed.
- `peers`: the 10 trend-template names of nearest 20-day ATR% on the signal day that are not the setup (the matched
  control of PLAN.md), with the same outcomes for a buy at the next session's open.
- `bars`: daily OHLCV of the setup's name and of its peers, 60 sessions before the signal to 65 after (60 after the
  latest possible fill), split-adjusted, not dividend-adjusted, as the source gives them.
- `market`: per session, XIU's bar, whether XIU is above its rising 200-day average, and how many names were eligible,
  in the trend template, and in a setup that day.

Two databases, one schema:
- live: data/minervini.db (the scan's own file), filled each evening by scan.auto() from the breakout scan's Yahoo bars;
  rows are recomputed until their window is complete, so a split or a late bar is picked up.
- history: data/minervini_history.db, local only (EODHD prices are licensed), every setup the live rule would have
  emailed since 2011 on all Canadian names including those that later stopped trading:

    python -m research.minervini.record backfill            # about a minute
    python -m research.minervini.record show ACO-X.TO        # one name's setups (live; --history for the backfill)
"""
from __future__ import annotations

import argparse
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

import numpy as np
import pandas as pd

from config import MINERVINI_DB_PATH, MINERVINI_HISTORY_DB_PATH
from research.minervini import method as mm

ROOT = Path(__file__).resolve().parents[2]
HISTORY_DB = ROOT / MINERVINI_HISTORY_DB_PATH
BEFORE, AFTER = 60, 65                      # window of stored bars, in sessions around the signal
HORIZONS = (5, 10, 20, 60)                  # sessions after the fill (or the peer's entry)
REACH = (0.02, 0.05, 0.10, 0.20)            # sessions to reach these gains, within the last horizon
PEERS = 10

_OUT = [f"{k}{h}" for h in HORIZONS for k in ("high", "low", "close", "xiu")] + [f"days_to_{int(x * 100)}" for x in REACH] + ["seen"]
_OUTCOME_COLS = ", ".join(f"{c} {'INTEGER' if c.startswith(('days', 'seen')) else 'REAL'}" for c in _OUT)

SCHEMA = f"""
CREATE TABLE IF NOT EXISTS setups (
    ticker TEXT NOT NULL, signal TEXT NOT NULL, source TEXT NOT NULL,
    close REAL, pivot REAL, pivot_date TEXT, rest_low REAL, rest INTEGER, depth REAL, prior_fall REAL,
    dry REAL, vol5 REAL, vol50 REAL, dollar20 REAL, ma50 REAL, ma150 REAL, ma200 REAL, ma200_prior REAL,
    hi252 REAL, lo252 REAL, rank REAL, ret63 REAL, ret126 REAL, ret252 REAL, atr20 REAL, sd20 REAL, to_pivot REAL,
    stop REAL, target REAL, state TEXT, fill_session INTEGER, fill_date TEXT, fill_price REAL, fill_open REAL,
    fill_low REAL, stop_on_fill_day INTEGER, exit_state TEXT, exit_date TEXT, exit_price REAL,
    {_OUTCOME_COLS},
    window_start TEXT, window_end TEXT, complete INTEGER NOT NULL DEFAULT 0, updated_at TEXT,
    PRIMARY KEY (ticker, signal));
CREATE TABLE IF NOT EXISTS peers (
    ticker TEXT NOT NULL, signal TEXT NOT NULL, peer TEXT NOT NULL, n INTEGER, atr20 REAL, rank REAL,
    entry_date TEXT, entry REAL, {_OUTCOME_COLS},
    PRIMARY KEY (ticker, signal, peer));
CREATE TABLE IF NOT EXISTS bars (
    ticker TEXT NOT NULL, date TEXT NOT NULL, open REAL, high REAL, low REAL, close REAL, volume REAL,
    PRIMARY KEY (ticker, date));
CREATE TABLE IF NOT EXISTS market (
    date TEXT PRIMARY KEY, xiu_open REAL, xiu_high REAL, xiu_low REAL, xiu_close REAL, xiu_trend INTEGER,
    eligible INTEGER, template INTEGER, setups INTEGER);
CREATE TABLE IF NOT EXISTS record_meta (key TEXT PRIMARY KEY, value TEXT);
"""


def ensure(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)


def _f(x) -> Optional[float]:
    x = float(x)
    return x if np.isfinite(x) else None


def outcomes(a: Dict[str, np.ndarray], k: int, price: float, xiu_open: np.ndarray, xiu_close: np.ndarray) -> Dict:
    """After a buy at `price` on bar k: highest high, lowest low and close vs the price at each horizon (bar k counts as
    session 0, the horizon's bar is k + h), XIU from its open on bar k to its close on k + h, sessions to each gain.
    `xiu_*` are aligned with the name's bars. NULL where the horizon has not passed."""
    n = len(a["Close"])
    seen = min(n - 1 - k, HORIZONS[-1])
    out: Dict = {"seen": int(seen)}
    for h in HORIZONS:
        ok = k + h < n
        hi = a["High"][k:k + h + 1].max() if ok else np.nan
        lo = a["Low"][k:k + h + 1].min() if ok else np.nan
        out[f"high{h}"] = _f(hi / price - 1) if ok else None
        out[f"low{h}"] = _f(lo / price - 1) if ok else None
        out[f"close{h}"] = _f(a["Close"][k + h] / price - 1) if ok else None
        out[f"xiu{h}"] = _f(xiu_close[k + h] / xiu_open[k] - 1) if ok else None
    for x in REACH:
        hit = np.where(a["High"][k:k + seen + 1] >= price * (1 + x))[0]
        key = f"days_to_{int(x * 100)}"
        out[key] = int(hit[0]) if len(hit) else (-1 if seen == HORIZONS[-1] else None)   # -1: not within the last horizon
    return out


def snapshot(st, t: str, k: int, pivot: float, low: float) -> Dict:
    """Everything known at the close of bar k (the signal), from that bar and earlier only."""
    a, i = st.a[t], st.idx[t]
    day = i[k]
    s = k - mm.DEFAULT.pivot_bars + 1
    pk = s + int(np.argmax(a["High"][s:k + 1]))
    b = max(pk - mm.DEFAULT.before, 0)
    c = a["Close"]
    ret = lambda n: _f(c[k] / c[k - n] - 1) if k >= n else None
    daily = np.diff(np.log(c[max(k - 20, 0):k + 1]))
    stop, target = mm.initial_stop(pivot, low), 1.20 * pivot
    at = lambda panel: _f(panel.at[day, t]) if day in panel.index and t in panel.columns else None
    return {"close": _f(c[k]), "pivot": pivot, "pivot_date": i[pk].date().isoformat(), "rest_low": low, "rest": int(k - pk),
            "depth": _f(1 - low / pivot), "prior_fall": mm.deepest_fall(a["High"][b:pk + 1], a["Low"][b:pk + 1]),
            "dry": _f(a["vol_dry"][k] / a["vol50"][k]), "vol5": _f(a["vol_dry"][k]), "vol50": _f(a["vol50"][k]),
            "dollar20": _f(np.mean(c[max(k - 19, 0):k + 1] * a["Volume"][max(k - 19, 0):k + 1])),
            "ma50": _f(a["ma50"][k]), "ma150": _f(a["ma150"][k]), "ma200": _f(a["ma200"][k]),
            "ma200_prior": _f(a["ma200"][k - 21]) if k >= 21 else None, "hi252": _f(a["hi252"][k]), "lo252": _f(a["lo252"][k]),
            "rank": at(st.rank), "ret63": ret(63), "ret126": ret(126), "ret252": ret(252), "atr20": at(st.m.atr),
            "sd20": _f(np.std(daily, ddof=1)) if len(daily) > 2 else None, "to_pivot": _f(pivot / c[k] - 1),
            "stop": stop, "target": target}


def lifecycle(a: Dict[str, np.ndarray], k: int, pivot: float, low: float) -> Tuple[Dict, Optional[int], Optional[float]]:
    """The order as emailed and the +20% method's exit: (columns, fill bar, fill price)."""
    state, j, price = mm.order(a, np.ones(len(a["Open"]), bool), k, pivot, low, cancel=False)
    out = {"state": state, "fill_session": None, "fill_date": None, "fill_price": None, "fill_open": None, "fill_low": None,
           "stop_on_fill_day": None, "exit_state": None, "exit_date": None, "exit_price": None}
    if state != "bought":
        return out, None, None
    stop = mm.initial_stop(price, low)
    out.update({"fill_session": int(j - k), "fill_price": price, "fill_open": _f(a["Open"][j]), "fill_low": _f(a["Low"][j]),
                "stop": stop, "target": 1.20 * price, "stop_on_fill_day": int(a["Low"][j] <= stop)})
    x = mm.leave(a, j, price, stop, "t20")
    if x is not None and x["why"] in ("stop", "target", "time"):
        out.update({"exit_state": {"stop": "stopped", "target": "target", "time": "time"}[x["why"]], "exit_bar": x["end"],
                    "exit_price": x["legs"][-1][2]})
    return out, j, price


def _xiu(st, t: str) -> Tuple[np.ndarray, np.ndarray]:
    i = st.idx[t]
    return st.m.xiu_open.reindex(i).to_numpy(float), st.m.xiu_close.reindex(i).to_numpy(float)


def peer_rows(st, t: str, k: int) -> List[Dict]:
    """The matched control: same-day trend-template names of nearest 20-day ATR%, bought at the next session's open."""
    day = st.idx[t][k]
    if day not in st.template.index or day not in st.m.atr.index:
        return []
    atr = st.m.atr.loc[day]
    pool = atr[st.template.loc[day].reindex(atr.index, fill_value=False)].drop(t, errors="ignore").dropna()
    if t not in atr.index or not np.isfinite(atr[t]):
        return []
    out = []
    for n, p in enumerate((pool - atr[t]).abs().nsmallest(PEERS).index, 1):
        ip = st.idx[p]
        kp = int(ip.searchsorted(day))
        row = {"peer": p, "n": n, "atr20": _f(atr[p]), "rank": _f(st.rank.at[day, p]) if p in st.rank.columns else None,
               "entry_date": None, "entry": None, **{c: None for c in _OUT}}
        if kp < len(ip) and ip[kp] == day and kp + 1 < len(ip) and st.a[p]["Open"][kp + 1] > 0:
            price = float(st.a[p]["Open"][kp + 1])
            xo, xc = _xiu(st, p)
            row.update({"entry_date": ip[kp + 1].date().isoformat(), "entry": price, **outcomes(st.a[p], kp + 1, price, xo, xc)})
        out.append(row)
    return out


def build(st, t: str, k: int, pivot: float, low: float, source: str) -> Tuple[Dict, List[Dict], Dict[str, Tuple[int, int]]]:
    """(setup row, peer rows, {ticker: (first bar, last bar)} of the bars to store)."""
    a, i = st.a[t], st.idx[t]
    row = {"ticker": t, "signal": i[k].date().isoformat(), "source": source, **snapshot(st, t, k, pivot, low)}
    life, j, price = lifecycle(a, k, pivot, low)
    exit_bar = life.pop("exit_bar", None)
    life["exit_date"] = i[exit_bar].date().isoformat() if exit_bar is not None else None
    row.update(life)
    if j is not None:
        row["fill_date"] = i[j].date().isoformat()
        xo, xc = _xiu(st, t)
        row.update(outcomes(a, j, price, xo, xc))
    else:
        row.update({c: None for c in _OUT})
    first, last = max(k - BEFORE, 0), min(k + AFTER, len(i) - 1)
    row.update({"window_start": i[first].date().isoformat(), "window_end": i[last].date().isoformat(),
                "complete": int(k + AFTER <= len(i) - 1), "updated_at": datetime.now().isoformat(timespec="seconds")})
    peers = peer_rows(st, t, k)
    spans = {t: (first, last)}
    day_first, day_last = i[first], i[last]
    for p in peers:
        ip = st.idx[p["peer"]]
        spans[p["peer"]] = (int(ip.searchsorted(day_first)), int(ip.searchsorted(day_last, side="right")) - 1)
    return row, peers, spans


def write(conn: sqlite3.Connection, st, items: Iterable[Tuple[str, int, float, float]], source: str) -> int:
    """Record (ticker, signal bar, pivot, rest low) items: setups, peers, their bars. Returns how many."""
    ensure(conn)
    spans: Dict[str, List[Tuple[int, int]]] = {}
    n = 0
    for t, k, pivot, low in items:
        row, peers, sp = build(st, t, k, pivot, low, source)
        conn.execute(f"INSERT OR REPLACE INTO setups ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", list(row.values()))
        conn.execute("DELETE FROM peers WHERE ticker = ? AND signal = ?", (t, row["signal"]))
        for p in peers:
            p = {"ticker": t, "signal": row["signal"], **p}
            conn.execute(f"INSERT INTO peers ({', '.join(p)}) VALUES ({', '.join('?' * len(p))})", list(p.values()))
        for name, span in sp.items():
            spans.setdefault(name, []).append(span)
        n += 1
    write_bars(conn, st, spans)
    return n


def write_bars(conn: sqlite3.Connection, st, spans: Dict[str, List[Tuple[int, int]]]) -> None:
    for t, ss in spans.items():
        d = st.m.bars.get(t)
        if d is None:
            continue
        keep = np.zeros(len(d), bool)
        for s, e in ss:
            if e >= s:
                keep[s:e + 1] = True
        part = d[keep]
        conn.executemany("INSERT OR REPLACE INTO bars VALUES (?, ?, ?, ?, ?, ?, ?)",
                         [(t, ix.date().isoformat(), _f(r.Open), _f(r.High), _f(r.Low), _f(r.Close), _f(r.Volume))
                          for ix, r in zip(part.index, part.itertuples())])


def write_market(conn: sqlite3.Connection, st, xiu: pd.DataFrame) -> None:
    """One row per session of the bars: XIU's bar, its trend (above a rising 200-day average), and how many names were
    eligible, in the trend template, and in a setup."""
    ensure(conn)
    parts = [pd.Series(1, index=st.idx[t][list(s)]) for t, s in st.setups.items() if s]
    counts = pd.concat(parts).groupby(level=0).sum() if parts else pd.Series(dtype=float)
    x = xiu.reindex(st.m.cal)
    rows = [(d.date().isoformat(), _f(x.at[d, "Open"]), _f(x.at[d, "High"]), _f(x.at[d, "Low"]), _f(x.at[d, "Close"]),
             int(bool(st.market.get(d, False))), int(e), int(tp), int(counts.get(d, 0)))
            for d, e, tp in zip(st.m.cal, st.m.eligible.sum(axis=1), st.template.sum(axis=1))]
    conn.executemany("INSERT OR REPLACE INTO market VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)


# ── Live: the evening scan's candidates ─────────────────────────────────────

def refresh_live(conn: sqlite3.Connection, st, xiu: pd.DataFrame) -> int:
    """Record every candidate of the scan whose window is not complete yet (new ones included). Recomputed from tonight's
    bars each evening, so splits and late bars are followed; a complete one is left alone."""
    ensure(conn)
    done = {(t, s) for t, s in conn.execute("SELECT ticker, signal FROM setups WHERE complete = 1")}
    items = []
    for t, signal, pivot, low in conn.execute("SELECT ticker, signal, pivot, low FROM candidates").fetchall():
        if (t, signal) in done or t not in st.a:
            continue
        i = st.idx[t]
        day = pd.Timestamp(signal)
        if day not in i:
            continue
        items.append((t, int(i.get_loc(day)), float(pivot), float(low)))
    n = write(conn, st, items, "live")
    write_market(conn, st, xiu)
    conn.execute("INSERT OR REPLACE INTO record_meta VALUES ('live_updated', ?)", (datetime.now().isoformat(timespec="seconds"),))
    return n


# ── History: every setup the live rule would have emailed (EODHD, all names) ─

def history_items(st) -> List[Tuple[str, int, float, float]]:
    """(ticker, signal bar, pivot, rest low) of every setup the live scan would have emailed (mm.week_trades: first
    evening within 3% of the pivot, not that pivot again, not while the name's last one is in its week)."""
    return [(t, x["t"], x["pivot"], x["low"]) for t in st.a for x in mm.week_trades(st.a[t], st.ok[t], st.setups[t], cancel=False)]


def backfill(path: Path = HISTORY_DB) -> int:
    from research.minervini import backtest as mb
    from research.minervini import eodhd_retest as er
    from research.breakouts.backtest import XIU
    data, as_traded, _, _, _, _ = er.load()
    m, _ = er.market(data, as_traded)
    st = mb.Study(data, None, market=m)
    items = history_items(st)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    try:
        with conn:
            ensure(conn)
            for table in ("setups", "peers", "bars", "market"):
                conn.execute(f"DELETE FROM {table}")
            n = write(conn, st, items, "eodhd")
            write_market(conn, st, data[XIU])
            conn.executemany("INSERT OR REPLACE INTO record_meta VALUES (?, ?)",
                             [("source", "EODHD Canada, all names incl. those that stopped trading (research/quant clean layer)"),
                              ("rule", "live scan: first evening within 3% of the pivot, order standing 5 sessions, +20% / loss point"),
                              ("built_at", datetime.now().isoformat(timespec="seconds"))])
    finally:
        conn.close()
    return n


def show(ticker: str, path: Path) -> int:
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        df = pd.read_sql("SELECT * FROM setups WHERE ticker = ? ORDER BY signal", conn, params=[ticker])
        peers = pd.read_sql("SELECT signal, peer, n, entry, close20 FROM peers WHERE ticker = ? ORDER BY signal, n", conn, params=[ticker])
        nb = conn.execute("SELECT COUNT(*) FROM bars WHERE ticker = ?", [ticker]).fetchone()[0]
    finally:
        conn.close()
    pd.set_option("display.width", 250, "display.max_columns", 80)
    print(df.T.to_string() if len(df) else f"no setups for {ticker}")
    print(f"\n{len(peers)} peer rows, {nb} bars stored for {ticker}")
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(description="Per-ticker record of Minervini setups")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("backfill", help="build data/minervini_history.db from the EODHD history")
    s = sub.add_parser("show", help="one name's recorded setups")
    s.add_argument("ticker")
    s.add_argument("--history", action="store_true")
    args = p.parse_args(argv)
    if args.cmd == "backfill":
        n = backfill()
        print(f"{n} setups recorded in {HISTORY_DB}")
        return 0
    return show(args.ticker, HISTORY_DB if args.history else ROOT / MINERVINI_DB_PATH)


if __name__ == "__main__":
    raise SystemExit(main())
