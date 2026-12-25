"""
Daily scan for confirmed breakouts, emailed the evening they happen (PLAN.md). Facts
about past bars, not advice: no capital, no positions, no orders. Own database,
data/breakouts.db.

    python -m research.breakouts.live auto             # the Pi's timer: scans a finished session once, emails what it finds
    python -m research.breakouts.live auto --dry-run   # scan, print, write and send nothing
    python -m research.breakouts.live list             # breakouts emailed so far

Same detector, prices (split- but not dividend-adjusted) and eligibility as the
backtest. Names: research/breakouts/tickers.txt (the backtest's) to start with;
each run also looks at ROTATE other names of the full list, so a name that becomes
liquid joins within about a month and one that dries up leaves.
"""
from __future__ import annotations

import argparse
import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable, Dict, List, Optional, Set, Tuple

import numpy as np
import pandas as pd

from concurrent_utils import acquire_lock
from config import MOMENTUM_RAW_TICKERS_URL
from market_data import LiveDataProvider
from research.breakouts.backtest import MIN_DOLLAR, MIN_HISTORY, MIN_PRICE, XIU
from research.breakouts.detector import DEFAULT, scan
from research.breakouts import follow
from research.breakouts import odds as bodds
from research.breakouts.features import slope200, stock_features
from research.minervini import odds as mo
from research.breakouts.prices import after_seam
from research.vcp.prices import CHUNK, YAHOO_PER_SECOND, Pacer, YahooBlocked, candidate_tickers
from time_utils import last_trading_day_on_or_before, market_now, previous_trading_day

ROOT = Path(__file__).resolve().parents[2]
DB = ROOT / "data" / "breakouts.db"
SEED = Path(__file__).with_name("tickers.txt")
SUBJECT = "Breakouts"
PERIOD = "3y"
CLOSE_HOUR = 16.5                # bars are taken as final half an hour after the close
KEEP_DOLLAR = 500_000.0          # below this 20-day dollar volume a name is only looked at in rotation
ROTATE = 100
CATCH_UP = 5                     # sessions an earlier missed scan is made up for
HOLIDAYS_FROM = date(2026, 1, 1)  # time_utils.TSX_HOLIDAYS begins here
AGAIN = 60                       # an earlier breakout of the name within this many sessions is mentioned
FOLLOW_DAYS = 45                 # a breakout this recent keeps its name in the scan until its outcomes are known
GONE_DAYS = 14                   # a name without data this long is dropped from the liquid ones
CUT_DAYS = 30                    # an answer that begins this much later than the saved bars has lost its history
MIN_FRESH = 0.90                 # share of liquid names whose bars must reach the session
STEPS = ("bars", "odds", "follow")  # what follows a scan, each retried until done (after_scan)
NEED = DEFAULT.max_bars + AGAIN + CATCH_UP + 2 * DEFAULT.pivot + 2          # bars the detector can look at

BARS = ROOT / "cache" / "breakout_bars.pkl"       # the last scanned session's bars, for research/minervini/scan.py

RECORD = """What happened after such breakouts, 2012-2026 (3,024 on today's Canadian names; before costs):
  200-day average rising : 57% up after a month; within two weeks 38% touched +5%, 32% touched -5%
  200-day average falling: 46% up after a month; within two weeks 38% touched +5%, 42% touched -5%
On its own this did not beat buying similar stocks in the backtest. Not advice."""


class NotNow(RuntimeError):
    """The session can't be scanned at this moment."""


# ── State ────────────────────────────────────────────────────────────────────

SCHEMA = """
        CREATE TABLE IF NOT EXISTS names (ticker TEXT PRIMARY KEY, dollar REAL, seen TEXT, tried TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS breakouts (ticker TEXT NOT NULL, date TEXT NOT NULL, rising INTEGER, slope200 REAL, close REAL,
            line REAL, confirm REAL, tests INTEGER, bars INTEGER, depth REAL, lfd_low REAL, target REAL, vol_x REAL, day_ret REAL,
            atr REAL, previous TEXT, emailed INTEGER NOT NULL DEFAULT 0, found_at TEXT NOT NULL, PRIMARY KEY (ticker, date));
        CREATE TABLE IF NOT EXISTS runs (session TEXT PRIMARY KEY, finished_at TEXT NOT NULL, scanned INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS steps (session TEXT NOT NULL, step TEXT NOT NULL, done_at TEXT NOT NULL, PRIMARY KEY (session, step));
        CREATE TABLE IF NOT EXISTS progress (ticker TEXT PRIMARY KEY, complete_to TEXT NOT NULL, last_hole TEXT);
        CREATE TABLE IF NOT EXISTS counted (ticker TEXT PRIMARY KEY, session TEXT NOT NULL);
    """


def connect(path: Path = DB) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.executescript(SCHEMA)
    return conn


def memory_copy(path: Path) -> sqlite3.Connection:
    """The database as it is, in memory: a dry run leaves nothing behind."""
    conn = sqlite3.connect(":memory:")
    if path.exists():
        disk = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            disk.backup(conn)
        finally:
            disk.close()
    conn.executescript(SCHEMA)                               # after the copy, which replaces everything
    return conn


def finished(conn: sqlite3.Connection) -> List[str]:
    return [r[0] for r in conn.execute("SELECT session FROM runs ORDER BY session")]


# ── When and what ────────────────────────────────────────────────────────────

def session_at(now: datetime) -> date:
    """The last session that is over at `now`."""
    day = last_trading_day_on_or_before(now.date())
    if day == now.date() and now.hour + now.minute / 60 < CLOSE_HOUR:
        day = previous_trading_day(day)
    return day


def held(conn: sqlite3.Connection) -> Set[str]:
    """Names with a missing session that the next scan still looks for: the hole itself can push one under KEEP_DOLLAR."""
    last = max(finished(conn), default=None)
    if last is None:
        return set()
    day = date.fromisoformat(last)
    for _ in range(CATCH_UP - 2):
        day = previous_trading_day(day)
    return {r[0] for r in conn.execute("SELECT p.ticker FROM progress p JOIN names n ON n.ticker = p.ticker WHERE n.tried = ? AND n.dollar > 0 "
                                       "AND p.last_hole >= ?", (last, day.isoformat()))}


def followed(conn: sqlite3.Connection) -> Set[str]:
    """Names of recent breakouts whose follow-up or odds still wait for bars."""
    last = max(finished(conn), default=None)
    if last is None:
        return set()
    first = (date.fromisoformat(last) - timedelta(days=FOLLOW_DAYS)).isoformat()
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    out: Set[str] = set()
    if "follow" in tables:
        out |= {r[0] for r in conn.execute("SELECT b.ticker FROM breakouts b LEFT JOIN follow f ON f.ticker = b.ticker AND f.date = b.date WHERE b.date >= ? "
                                           f"AND (f.status IS NULL OR f.status IN ({', '.join('?' * len(follow.UNFINISHED))}))", (first, *follow.UNFINISHED))}
    if "odds" in tables:
        out |= {r[0] for r in conn.execute("SELECT ticker FROM odds WHERE signal >= ? AND result IS NULL", (first,))}
    return out


def active_names(conn: sqlite3.Connection, seed: List[str]) -> Set[str]:
    """The names looked at every evening."""
    known = dict(conn.execute("SELECT ticker, dollar FROM names"))
    return ({t for t, d in known.items() if d is not None and d >= KEEP_DOLLAR} | {t for t in seed if known.get(t) is None}
            | held(conn) | followed(conn))


def complete_to(conn: sqlite3.Connection) -> Dict[str, str]:
    """{name tried in the last finished scan: the last session up to which its bars had no hole then}."""
    last = max(finished(conn), default="")
    return dict(conn.execute("SELECT n.ticker, COALESCE(p.complete_to, n.seen) FROM names n LEFT JOIN progress p ON p.ticker = n.ticker "
                             "WHERE n.tried = ? AND n.seen IS NOT NULL", (last,)))


def choose(conn: sqlite3.Connection, seed: List[str], full: List[str]) -> List[str]:
    """Liquid names first, then the ROTATE others looked at longest ago (never first)."""
    known = {t: (d, tried) for t, d, tried in conn.execute("SELECT ticker, dollar, tried FROM names")}
    active = active_names(conn, seed)
    rest = sorted((set(full) | set(known)) - active, key=lambda t: (known[t][1] if t in known else "", t))
    return [t for t in sorted(active) + rest[:ROTATE] if t != XIU]


def liquid_names(conn: sqlite3.Connection) -> Set[str]:
    return {r[0] for r in conn.execute("SELECT ticker FROM names WHERE dollar >= ?", [MIN_DOLLAR])}


# ── Scan ─────────────────────────────────────────────────────────────────────

def clean(d: pd.DataFrame, session: date) -> pd.DataFrame:
    d = d.dropna()
    d = d[(d["Close"] > 0) & (d["Volume"] >= 0)]
    return after_seam(d[~d.index.duplicated(keep="last")].sort_index().loc[:pd.Timestamp(session)])


def keep(d: pd.DataFrame, old: Optional[pd.DataFrame], session: date) -> pd.DataFrame:
    """d plus the bars of `old` (an earlier evening's) on recent sessions d lacks: Yahoo sometimes drops a day it had. Not
    across a restatement (the nearest day both have, on each side, must agree), and never at the price of a bar of d."""
    if old is None or d.empty or not set(d.columns) <= set(old.columns):
        return d
    first = max(d.index[0], pd.Timestamp(session - timedelta(days=FOLLOW_DAYS)))
    lost = [x for x in old.index.difference(d.index) if first <= x < pd.Timestamp(session) and last_trading_day_on_or_before(x.date()) == x.date()]
    if not lost:
        return d
    both, price = d.index.intersection(old.index), ["Open", "High", "Low", "Close"]
    same = ((d.loc[both, price] / old.loc[both, price] - 1).abs() <= follow.SAME_CLOSE).all(axis=1)
    lost = [x for x in lost if same[both < x][-1:].any() and same[both > x][:1].all()]
    if not lost:
        return d
    out = after_seam(pd.concat([d, old.loc[lost, d.columns]]).sort_index())
    return out if d.index.isin(out.index).all() else d


def cut_off(raw: pd.DataFrame, old: Optional[pd.DataFrame], session: date) -> Optional[pd.DataFrame]:
    """The part of `old` (an earlier evening's bars) inside the PERIOD asked for, when Yahoo's own answer begins much later
    than it: the history is cut off. None otherwise."""
    if old is None or not set(raw.columns) <= set(old.columns):
        return None
    old = old.loc[pd.Timestamp(session) - pd.DateOffset(years=int(PERIOD[:-1])):, raw.columns]
    raw = raw[(raw["Close"] > 0) & (raw["Volume"] >= 0)].dropna()
    return old if len(old) and len(raw) and raw.index.min() > old.index[0] + timedelta(days=CUT_DAYS) else None


def put_back(d: pd.DataFrame, old: pd.DataFrame, session: date) -> Optional[pd.DataFrame]:
    """The cut-off d with old's bars in front, None when they do not fit. With no day in both they cannot be compared: old
    alone then, without d's bars, while it is at most CATCH_UP sessions behind."""
    both, price = d.index.intersection(old.index), ["Open", "High", "Low", "Close"]
    if not len(both):
        day = session
        for _ in range(CATCH_UP):
            day = previous_trading_day(day)
        return old if old.index[-1] >= pd.Timestamp(day) else None
    if not ((d.loc[both, price] / old.loc[both, price] - 1).abs() <= follow.SAME_CLOSE).all(axis=None):
        return None
    out = pd.concat([old.loc[old.index < d.index[0]], d])
    return out if len(after_seam(out)) == len(out) else None


def dollar_volume(d: pd.DataFrame, cal: pd.DatetimeIndex, day: pd.Timestamp) -> float:
    """20-session mean on XIU's sessions; a session without a bar counts as zero."""
    last = cal[cal <= day][-20:]
    return float((d["Close"] * d["Volume"]).reindex(last).fillna(0.0).mean())


def find(d: pd.DataFrame, cal: pd.DatetimeIndex, days: List[pd.Timestamp]) -> List[Dict]:
    """Eligible breakouts on `days` from one name's bars up to the session."""
    if not days or len(d) < MIN_HISTORY or not d["Close"].loc[days[0]:].max() >= MIN_PRICE:
        return []
    tail = d.iloc[-NEED:]
    first = cal[max(0, len(cal) - AGAIN - CATCH_UP - 1)]
    hits = [(tail.index[b.bar], b) for b in scan(tail) if tail.index[b.bar] >= first]
    out = []
    for day, b in hits:
        k = d.index.get_loc(day)
        if day not in days or b.close < MIN_PRICE or k + 1 < MIN_HISTORY or dollar_volume(d, cal, day) < MIN_DOLLAR:
            continue
        f = stock_features(d, k, b.level, k - b.bars, b.low, b.target, b.lfd_low)
        slope = slope200(d["Close"].to_numpy(float), k)
        before = [x for x, _ in hits if x < day and 0 < cal.searchsorted(day) - cal.searchsorted(x) <= AGAIN]
        out.append({"date": day.date().isoformat(), "rising": None if np.isnan(slope) else int(slope > 0), "slope200": float(slope),
                    "close": b.close, "line": float(b.level), "confirm": float(b.confirm), "tests": b.tests, "bars": b.bars,
                    "depth": float(f["depth"]), "lfd_low": b.lfd_low, "target": float(b.target), "vol_x": float(f["vol_x"]),
                    "day_ret": float(f["day_ret"]), "atr": float(f["atr"]), "previous": before[-1].date().isoformat() if before else None})
    return out


Fetch = Callable[[List[str]], Dict[str, pd.DataFrame]]


def yahoo(tickers: List[str]) -> Dict[str, pd.DataFrame]:
    return LiveDataProvider().download_batch_with_reasons(tickers, period=PERIOD, interval="1d", auto_adjust=False)[0]


def sessions(bars: Dict[str, pd.DataFrame]) -> pd.DatetimeIndex:
    """XIU's dates, plus those XIU lacks but at least half of the names (that began before) have."""
    cal = bars[XIU].index
    others = [d.index for t, d in bars.items() if t != XIU and len(d)]
    if not others:
        return cal
    held = pd.Series(np.concatenate([x[1:].to_numpy() for x in others])).value_counts()
    first = np.sort([x[0].to_datetime64() for x in others])
    extra = [day for day, n in held.items() if day > cal[0] and day not in cal and n >= max(1, np.searchsorted(first, day.to_datetime64()) / 2)]
    return cal.union(pd.DatetimeIndex(extra))


def known_sessions(cal: pd.DatetimeIndex, first: date, session: date) -> pd.DatetimeIndex:
    """`cal` plus every trading day of time_utils from `first` to `session`: a session nobody has a bar for is still one
    (a closure that was not planned belongs in TSX_HOLIDAYS)."""
    days = [d.date() for d in pd.bdate_range(max(first, HOLIDAYS_FROM), session)]
    return cal.union(pd.DatetimeIndex([pd.Timestamp(d) for d in days if last_trading_day_on_or_before(d) == d]))


def recent(cal: pd.DatetimeIndex, session: date) -> pd.DatetimeIndex:
    """The last CATCH_UP known sessions: the ones a late bar is still looked at for."""
    return known_sessions(cal, session - timedelta(days=30), session)[-CATCH_UP:]


def download(names: List[str], session: date, known_liquid: Set[str], fetch: Fetch, pacer: Pacer, progress=print,
             earlier: Optional[Dict[str, pd.DataFrame]] = None) -> Tuple[Dict[str, Optional[float]], Dict[str, pd.DataFrame]]:
    """({name: 20-day dollar volume, None without data}, bars). Stops if Yahoo refuses; NotNow if too few names have the session.
    `earlier`: an earlier evening's bars, for the days Yahoo no longer has (keep()) and a history it cut off (put_back())."""
    kept: Dict[str, int] = {}
    cut: Dict[str, bool] = {}

    def filled(t, raw):
        d = clean(raw, session)
        old = cut_off(raw, (earlier or {}).get(t), session) if len(d) else None
        if old is not None:
            whole = put_back(d, old, session)
            cut[t] = whole is not None
            if whole is None and t == XIU:                   # every name's sessions and volumes rest on it
                raise NotNow(f"Yahoo cut off the history of {XIU} and the saved one does not fit")
            d = d if whole is None else whole
        out = keep(d, (earlier or {}).get(t), session)
        for x in out.index.difference(d.index):
            kept[x.date().isoformat()] = kept.get(x.date().isoformat(), 0) + 1
        return out

    def get(chunk):
        pacer.wait(len(chunk))
        return fetch(chunk)

    x = get([XIU]).get(XIU)
    if x is None or x.empty:
        raise YahooBlocked("no benchmark bars at the start")
    bars = {XIU: filled(XIU, x)}
    last = pd.Timestamp(session)
    if bars[XIU].empty or bars[XIU].index[-1] != last:
        raise NotNow(f"{XIU} has no bar for {session} yet")
    for i in range(0, len(names), CHUNK):
        chunk = names[i:i + CHUNK]
        data = get(chunk)
        if not data and not get([XIU]):
            raise YahooBlocked(f"no bars at name {i} of {len(names)}")
        for t in chunk:
            d = filled(t, data[t]) if t in data else None
            if d is not None and len(d):
                bars[t] = d
        progress(f"{min(i + CHUNK, len(names))}/{len(names)}")
    if kept:
        progress("bars Yahoo no longer has, kept from an earlier scan: " + ", ".join(f"{n} of {day}" for day, n in sorted(kept.items())))
    if cut:
        progress(f"history cut off by Yahoo: {len(cut)} names, " + ", ".join(f"{t} ({'kept' if ok else 'not kept'})" for t, ok in list(cut.items())[:10]))
    cal = sessions(bars)
    dollars = {t: dollar_volume(bars[t], cal, last) if t in bars else None for t in names}
    liquid = [t for t in names if t in known_liquid or (dollars[t] or 0) >= MIN_DOLLAR]
    stale = [t for t in liquid if t not in bars or bars[t].index[-1] != last]
    if not liquid or 1 - len(stale) / len(liquid) < MIN_FRESH:
        raise NotNow(f"only {len(liquid) - len(stale)} of {len(liquid)} liquid names have a bar for {session}")
    if stale:
        progress(f"{len(stale)} of {len(liquid)} liquid names have no bar for {session}: {', '.join(stale[:10])}")
    return dollars, bars


def scan_all(names: List[str], session: date, done: List[str], known_liquid: Set[str], fetch: Fetch, pacer: Pacer, progress=print,
             complete: Optional[Dict[str, str]] = None, earlier: Optional[Dict[str, pd.DataFrame]] = None) -> Tuple[List[Dict], Dict[str, Optional[float]], Dict[str, pd.DataFrame]]:
    """(breakouts of the sessions not scanned yet, {name: 20-day dollar volume, None without data}, bars). Stops if Yahoo refuses.
    A name in `complete` (complete_to()) is also searched on the recent sessions after its date: a bar may have come late."""
    dollars, bars = download(names, session, known_liquid, fetch, pacer, progress, earlier)
    cal = sessions(bars)
    window = recent(cal, session)
    nobody = [d.date().isoformat() for d in window if d not in cal]
    if nobody:
        progress(f"XIU and most names have no bar for {', '.join(nobody)}")
    since = max([s for s in done if s < session.isoformat()], default=window[-2].date().isoformat())
    found = []
    for t in names:
        if t in bars:
            after = pd.Timestamp(min(since, (complete or {}).get(t, since)))
            found += [{"ticker": t, **r} for r in find(bars[t], cal, list(window[window > after]))]
    return found, dollars, bars


def progress_of(bars: Dict[str, pd.DataFrame], active: Set[str], complete: Dict[str, str], names: List[str], session: date) -> Dict[str, Optional[Tuple[str, Optional[str]]]]:
    """{active name: (last session up to which it has no hole, its latest missing session or None)}; None for the others, whose
    row goes. The first date never moves back, and holes older than CATCH_UP sessions are given up."""
    known = known_sessions(sessions(bars), session - timedelta(days=30), session)
    out: Dict[str, Optional[Tuple[str, Optional[str]]]] = {t: None for t in names if t not in active}
    for t in set(names) & active:
        if t not in bars:                                # nothing downloaded: the session is missing, the rest is as it was
            if t in complete:
                out[t] = (complete[t], session.isoformat())
            continue
        holes = [x for x in known[-CATCH_UP:] if x > bars[t].index[0] and x not in bars[t].index]
        to = known[known < holes[0]][-1] if holes else known[-1]
        prev = complete.get(t, known[-2].date().isoformat())
        out[t] = (max(prev, to.date().isoformat()), holes[-1].date().isoformat() if holes else None)
    return out


def read_bars(path: Path, session: date) -> Optional[Dict[str, pd.DataFrame]]:
    try:
        got = pd.read_pickle(path)
        return got["bars"] if got["session"] == session.isoformat() else None
    except Exception:
        return None


def earlier_bars(path: Path, session: date) -> Optional[Dict[str, pd.DataFrame]]:
    """The saved bars when they are of a session before `session`."""
    try:
        got = pd.read_pickle(path)
        return dict(got["bars"]) if got["session"] < session.isoformat() else None
    except Exception:
        return None


def save_bars(session: date, bars: Dict[str, pd.DataFrame], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    pd.to_pickle({"session": session.isoformat(), "bars": bars}, tmp)
    tmp.replace(path)


def save(conn: sqlite3.Connection, session: date, found: List[Dict], dollars: Dict[str, Optional[float]], now: datetime,
         progress: Optional[Dict[str, Optional[Tuple[str, Optional[str]]]]] = None, counted: Optional[Set[str]] = None) -> None:
    stamp = now.isoformat(timespec="seconds")
    with conn:
        day, gone = session.isoformat(), (session - timedelta(days=GONE_DAYS)).isoformat()
        for t, v in dollars.items():
            if v is not None:
                conn.execute("INSERT OR REPLACE INTO names VALUES (?, ?, ?, ?)", (t, v, day, day))
            else:                        # a passing failure must not drop a name; one gone for weeks is dropped
                conn.execute("INSERT INTO names VALUES (?, NULL, NULL, ?) ON CONFLICT (ticker) DO UPDATE SET tried = excluded.tried, "
                             "dollar = CASE WHEN seen >= ? THEN dollar END", (t, day, gone))
        for t, p in (progress or {}).items():
            if p is None:
                conn.execute("DELETE FROM progress WHERE ticker = ?", (t,))
            else:
                conn.execute("INSERT INTO progress VALUES (?, ?, ?) ON CONFLICT (ticker) DO UPDATE SET complete_to = excluded.complete_to, "
                             "last_hole = excluded.last_hole", (t, *p))
        if counted is not None:
            conn.execute("DELETE FROM counted")
            conn.executemany("INSERT INTO counted VALUES (?, ?)", [(t, day) for t in sorted(counted)])
        for r in found:
            cols = ", ".join(r)
            conn.execute(f"INSERT OR IGNORE INTO breakouts ({cols}, found_at) VALUES ({', '.join('?' * len(r))}, ?)", [*r.values(), stamp])
        conn.execute("INSERT OR REPLACE INTO runs VALUES (?, ?, ?)", (session.isoformat(), stamp, len(dollars)))


def unsent(conn: sqlite3.Connection) -> pd.DataFrame:
    return pd.read_sql("SELECT * FROM breakouts WHERE emailed = 0 ORDER BY date DESC, rising DESC, slope200 DESC", conn)


# ── Email ────────────────────────────────────────────────────────────────────

def describe(r, o=None) -> str:
    state = {1: "RISING", 0: "FALLING"}.get(None if pd.isna(r.rising) else int(r.rising), "not known (short history)")
    change = "" if pd.isna(r.slope200) else f" ({r.slope200:+.1%} in a month)"
    lines = [f"{r.ticker}   200-day average {state}{change}",
             f"  closed {r.close:,.2f}, {r.close / r.line - 1:+.1%} over the line {r.line:,.2f} (confirmed at {r.confirm:,.2f})",
             f"  base {r.bars / 21:.1f} months, {r.tests} tests of the line, {r.depth:.0%} deep",
             f"  day {r.day_ret:+.1%}, volume {r.vol_x:.1f}x its 50-day average, daily range {r.atr:.1%}",
             f"  Last Full Day low {r.lfd_low:,.2f} ({r.lfd_low / r.close - 1:+.1%}), measured target {r.target:,.2f} ({r.target / r.close - 1:+.1%})"]
    if pd.notna(r.previous):
        lines.append(f"  also broke out on {r.previous}")
    if o:
        lines += bodds.email_lines(o)
    return "\n".join(lines)


def message(rows: pd.DataFrame, session: date, issued: Optional[Dict] = None) -> Tuple[str, str]:
    issued = issued or {}
    up = rows[rows["rising"] == 1]
    tail = len(rows) - len(up)
    names = ", ".join(up["ticker"]) + (f" (+{tail} not rising)" if len(up) and tail else "") or f"{tail} not rising"
    parts = []
    for day, g in rows.groupby("date", sort=False):
        late = "" if day == session.isoformat() else "  (found late: an earlier scan was missed or lacked its price)"
        parts.append(f"=== {day}{late} ===\n\n" + "\n\n".join(describe(r, issued.get((r.ticker, r.date))) for r in g.itertuples()))
    return f"{SUBJECT} {session}: {names}", "\n\n".join(parts) + "\n\n" + RECORD + "\n"


# ── On the timer ─────────────────────────────────────────────────────────────

def full_list() -> List[str]:
    from research.triple_screen.batch import load_tickers
    return candidate_tickers(load_tickers(MOMENTUM_RAW_TICKERS_URL))


def step(conn: sqlite3.Connection, session: date, name: str) -> None:
    conn.execute("INSERT OR REPLACE INTO steps VALUES (?, ?, ?)", (session.isoformat(), name, market_now().isoformat(timespec="seconds")))


def undone(conn: sqlite3.Connection, session: date) -> List[str]:
    have = {r[0] for r in conn.execute("SELECT step FROM steps WHERE session = ?", (session.isoformat(),))}
    return [s for s in STEPS if s not in have]


def scored_sessions(conn: sqlite3.Connection, bars: Dict[str, pd.DataFrame], session: date) -> pd.DatetimeIndex:
    """The sessions the follow-up and the odds go by: every one since the oldest breakout they may still wait for."""
    conn.executescript(follow.SCHEMA + mo.ODDS_SCHEMA)
    first = conn.execute(f"SELECT MIN(b.date) FROM breakouts b LEFT JOIN follow f ON f.ticker = b.ticker AND f.date = b.date WHERE f.status IS NULL "
                         f"OR f.status IN ({', '.join('?' * len(follow.UNFINISHED))}) OR EXISTS (SELECT 1 FROM odds o WHERE o.ticker = b.ticker "
                         "AND o.signal = b.date AND o.result IS NULL)", follow.UNFINISHED).fetchone()[0]
    start = session - timedelta(days=FOLLOW_DAYS)
    return known_sessions(sessions(bars), min(start, date.fromisoformat(first)) if first else start, session)


def after_scan(conn: sqlite3.Connection, session: date, bars: Dict[str, pd.DataFrame], bars_path: Path, todo: List[str]) -> List[str]:
    """The steps after the scan: the bars file (research/minervini/scan.py reads it), odds (odds.py), the /breakouts tab's
    follow-up (follow.py). One that fails stops neither the others nor the email, and is tried again by the next run.
    Returns what failed."""
    def odds_step():
        model = mo.load_model(bodds.MODEL)
        if model is None and bodds.MODEL.exists():
            raise RuntimeError(f"{bodds.MODEL.name} cannot be read")
        known = scored_sessions(conn, bars, session)
        with conn:
            print(f"odds: {bodds.issue(conn, session.isoformat(), bars[XIU], model, now=market_now())} breakouts given odds, {bodds.score(conn, bars, known)} outcomes scored")
            step(conn, session, "odds")

    def follow_step():
        known = scored_sessions(conn, bars, session)
        with conn:
            print(f"follow: {follow.update(conn, bars, session.isoformat(), known)} breakouts followed")
            step(conn, session, "follow")

    def bars_step():
        save_bars(session, bars, bars_path)
        with conn:
            step(conn, session, "bars")

    failed = []
    for name, run in (("bars", bars_step), ("odds", odds_step), ("follow", follow_step)):
        if name in todo:
            try:
                run()
            except Exception as exc:
                failed.append(f"{name}: {type(exc).__name__}: {exc}")
                print(f"{name} not done: {type(exc).__name__}: {exc}")
    return failed


def repair(conn: sqlite3.Connection, session: date, fetch: Fetch, pacer: Pacer, bars_path: Path) -> List[str]:
    """Do what failed after an earlier scan of `session`, from its bars file; without the file, the same names' bars are
    downloaded once more. Never a new scan: that would look at other names. Returns what failed again."""
    todo = undone(conn, session)
    if not todo:
        return []
    bars = read_bars(bars_path, session)
    if bars is None:
        todo = [s for s in STEPS if s == "bars" or s in todo]
        try:
            names = [r[0] for r in conn.execute("SELECT ticker FROM names WHERE tried = ? ORDER BY ticker", (session.isoformat(),))]
            counted = {r[0] for r in conn.execute("SELECT ticker FROM counted WHERE session = ?", (session.isoformat(),))}
            _, bars = download(names, session, counted | liquid_names(conn), fetch, pacer,
                               earlier=earlier_bars(bars_path, session))      # as many fresh names as the scan needed
        except Exception as exc:
            print(f"bars not downloaded again: {type(exc).__name__}: {exc}")
            return [f"{', '.join(todo)}: bars not downloaded again: {type(exc).__name__}: {exc}"]
    elif "bars" in todo:
        with conn:
            step(conn, session, "bars")
        todo.remove("bars")
    return after_scan(conn, session, bars, bars_path, todo)


def auto(dry_run: bool = False, path: Path = DB, fetch: Fetch = yahoo, full: Callable[[], List[str]] = full_list,
         send: Optional[Callable[[str, str], bool]] = None, pacer: Optional[Pacer] = None, seed: Optional[List[str]] = None,
         bars_path: Path = BARS) -> int:
    """Scans the last finished session if that has not been done, then emails every
    breakout not emailed yet. A failure is emailed and left for the next scheduled try. (A crash between sending an
    email and marking it sent repeats that email.)"""
    if send is None:
        from send_report import send_text_email as send
    session = session_at(market_now())
    failed: List[str] = []
    conn = memory_copy(path) if dry_run else connect(path)
    try:
        done = finished(conn)
        if session.isoformat() in done and not dry_run:
            print(f"{session} is already scanned")
            failed = repair(conn, session, fetch, pacer or Pacer(YAHOO_PER_SECOND), bars_path)
        else:
            try:
                try:
                    others = full()
                except Exception as exc:
                    print(f"full list not available ({type(exc).__name__}); known names only")
                    others = []
                seed = seed if seed is not None else SEED.read_text().split()
                names, active, complete, liquid = choose(conn, seed, others), active_names(conn, seed), complete_to(conn), liquid_names(conn)
                found, dollars, bars = scan_all(names, session, done, liquid, fetch, pacer or Pacer(YAHOO_PER_SECOND),
                                                complete={t: d for t, d in complete.items() if t in active}, earlier=earlier_bars(bars_path, session))
            except Exception as exc:
                print(f"STOPPED: {type(exc).__name__}: {exc}")
                if not dry_run:
                    send(f"{SUBJECT} {session}: scan NOT done", f"{type(exc).__name__}: {exc}\n\nThe next scheduled run tries again.")
                return 2
            print(f"{session}: {len(names)} names scanned, {len(found)} breakouts")
            if dry_run:
                if found:
                    print("\n".join(message(pd.DataFrame(found).sort_values(["date", "rising"], ascending=False), session)))
                return 0
            save(conn, session, found, dollars, market_now(), progress_of(bars, active, complete, names, session),
                 {t for t in names if t in liquid or (dollars[t] or 0) >= MIN_DOLLAR})
            failed = after_scan(conn, session, bars, bars_path, list(STEPS))
            del bars
        rows, sent = unsent(conn), True
        if len(rows):
            subject, body = message(rows, session, mo.read(conn))
            print(subject, body, sep="\n")
            sent = send(subject, body)
            if sent:
                with conn:
                    conn.executemany("UPDATE breakouts SET emailed = 1 WHERE ticker = ? AND date = ?", rows[["ticker", "date"]].itertuples(index=False, name=None))
            else:
                print("email not sent; kept for the next run")
        if failed:
            send(f"{SUBJECT} {session}: follow-up NOT done", "\n".join(failed) + "\n\nThe scan itself is done. The next scheduled run tries these again.")
        return 0 if sent and not failed else 2
    finally:
        conn.close()


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(description="Daily scan for confirmed breakouts")
    p.add_argument("action", choices=["auto", "list"])
    p.add_argument("--dry-run", action="store_true")
    a = p.parse_args(argv)
    if a.action == "auto":
        if a.dry_run:
            return auto(True)
        try:                                                 # one run at a time: two would both send the same email
            _, lock = acquire_lock("breakouts")
        except BlockingIOError:
            print("another breakout scan is running")
            return 0
        try:
            return auto()
        finally:
            lock.close()
    conn = connect()
    try:
        rows = pd.read_sql("SELECT date, ticker, rising, close, line, lfd_low, target, previous FROM breakouts ORDER BY date DESC, ticker", conn)
    finally:
        conn.close()
    print(rows.round(3).to_string(index=False) if len(rows) else "none yet")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
