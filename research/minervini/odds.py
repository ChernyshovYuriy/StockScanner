"""
Odds for each Minervini setup: how often a setup like it reached +2/+3/+5/+10% before its loss point, within 5 and 10
sessions of the fill. Apart from it: setups against their matched peers (same-day trend-template names, record.py).
Evidence for the owner's own review, not a signal: nothing here says buy.

Rules, fixed before any result was looked at (2026-12-06):
- Outcome: the target (fill price x (1 + gain)) is touched before the loss point, counting the fill session and the
  next h sessions (h = 5, 10; the same window as record.py's high5/high10). A bar that touches both counts as the loss
  point, and so does a fill-session low under the loss point even if it came before the fill (conservative: daily
  bars cannot tell the order).
- Model: the history's rate (data/minervini_history.db, every setup the live rule would have emailed since 2011,
  EODHD), split by at most one feature per outcome, among: volatility (20-day ATR%, terciles), market (XIU above its
  rising 200-day average or not), sector (GICS; under 30 cases: "Other").
  Walk-forward by year (test 2016..2026, train on the years before): a feature is used only if its out-of-sample
  Brier score beats the plain rate in total AND in at least two thirds of the test years; of those, the largest gain.
  A group's rate is shrunk toward the plain rate by 20 cases' weight; its range is a 90% Wilson interval.
- Corrected 2026-12-23 (agreed before the new odds were seen; LIVE_PLAN.md): sessions are those of the `market` table and
  nothing is read past one the name lacks; a test year trains only on setups whose longest window was over before it;
  sector only from an XIC file of the two months before the signal; an unknown value gets the plain rate in the test too;
  the fill session is no longer a feature (it is not known when the odds are given).
- Similar stocks (`after_fill`; replaces, 2026-12-23, a comparison of filled setups with the peers of all setups, which made
  setups look better: chosen after that was seen): setup and peers are all bought at the open after the fill session, with
  the same loss distance (from that open to the setup's loss point); the same setups in both averages, peers averaged per
  setup; 90% range from whole signal months resampled. It says nothing on buying at the pivot itself.
- Calibration: the chosen model's out-of-sample predictions in five groups, predicted against what happened.
- Forward record: the live scan stores each setup's odds the first evening it is seen (never changed afterwards) and
  scores them once the outcome is known, so the odds have a record of their own. Scoring waits at a session the name lacks.

The model (counts and rates only, no prices) is research/minervini/odds_model.json, built here from the history.
    python -m research.minervini.odds build       # from data/minervini_history.db (local; EODHD stays local)
    python -m research.minervini.odds report      # the model's numbers, its calibration and the live forward record
"""
from __future__ import annotations

import argparse
import json
import math
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

import numpy as np
import pandas as pd

from config import MINERVINI_DB_PATH
from research.minervini import method as mm, record

GAINS = (0.02, 0.03, 0.05, 0.10)
WINDOWS = (5, 10)
OUTCOMES = [(g, h) for h in WINDOWS for g in GAINS]
FEATURES = ("volatility", "market", "sector")
TEST_YEARS = range(2016, 2027)
SHRINK = 20
MIN_SECTOR = 30
Z90 = 1.6449
RESAMPLES = 2000
MODEL = Path(__file__).with_name("odds_model.json")


def key(gain: float, h: int) -> str:
    return f"g{round(gain * 100)}_h{h}"


# ── Outcomes ─────────────────────────────────────────────────────────────────

def first_touch(high: np.ndarray, low: np.ndarray, entry: float, stop: float, gain: float, h: int) -> Optional[int]:
    """1: the target was touched before the loss point within the fill session + h; 0: not; None: not known yet."""
    target = entry * (1 + gain)
    for i in range(min(len(high), h + 1)):
        if low[i] <= stop:
            return 0
        if high[i] >= target:
            return 1
    return 0 if len(high) >= h + 1 else None


def touches(high, low, entry, stop) -> Dict[str, Optional[int]]:
    return {key(g, h): first_touch(np.asarray(high, float), np.asarray(low, float), entry, stop, g, h) for g, h in OUTCOMES}


# ── The evidence table: one row per filled setup, with its features and outcomes ─

def _sessions(conn) -> List[str]:
    return [r[0] for r in conn.execute("SELECT date FROM market ORDER BY date")]


def _bars(conn) -> Dict[str, Dict[str, Tuple]]:
    out: Dict[str, Dict[str, Tuple]] = {}
    for t, d, o, h, l in conn.execute("SELECT ticker, date, open, high, low FROM bars"):
        out.setdefault(t, {})[d] = (o, h, l)
    return out


def known_path(have: Dict[str, Tuple], days: Iterable[str]) -> List[Tuple]:
    """The (open, high, low) of these sessions up to the first one the name lacks: nothing is read past it."""
    out = []
    for d in days:
        bar = have.get(d)
        if bar is None or None in bar:
            break
        out.append(bar)
    return out


def evidence(conn) -> pd.DataFrame:
    """Every filled setup of a record database (record.py's schema): features, outcome columns, `known_by` (the last session
    of its longest window) and `left_out` (why it has no outcomes at all; None: it has)."""
    cal, bars = _sessions(conn), _bars(conn)
    pos = {d: i for i, d in enumerate(cal)}
    trend = dict(conn.execute("SELECT date, xiu_trend FROM market").fetchall())
    s = pd.read_sql("SELECT ticker, signal, stop, fill_date, fill_price, atr20, sector, sector_source FROM setups WHERE state = 'bought'", conn)
    s["year"] = s.signal.str[:4].astype(int)
    s["market"] = s.signal.map(trend)
    s["sector"] = s.sector.where(s.sector_source == "xic", None)          # the others were not known then
    rows = []
    for r in s.itertuples():
        have, i, end = bars.get(r.ticker, {}), pos[r.fill_date], pos[r.fill_date] + max(WINDOWS)
        row = {"left_out": None, "known_by": cal[end] if end < len(cal) else None}
        before = cal[pos[r.signal] + 1:i + 1]
        if len(known_path(have, before)) < len(before):
            row["left_out"] = "a session missing before the fill"
        elif end >= len(cal):                              # else only the quick outcomes would count
            row["left_out"] = "window past the end of the data"
        else:
            path = known_path(have, cal[i:end + 1])
            row.update(touches([x[1] for x in path], [x[2] for x in path], r.fill_price, r.stop))
        rows.append(row)
    return pd.concat([s, pd.DataFrame(rows, index=s.index, columns=["left_out", "known_by"] + [key(g, h) for g, h in OUTCOMES])], axis=1)


# ── Setups against similar stocks, both bought at the open after the fill session ─

def _leg(have: Dict[str, Tuple], days: List[str], risk: float, stop: Optional[float] = None) -> Optional[Dict[str, Optional[int]]]:
    """Outcomes of a buy at the genuine open of the first of these sessions, the loss point at `stop`, else `risk` below; None
    without that open."""
    path = known_path(have, days)
    if not path or not path[0][0] > 0:
        return None
    entry = path[0][0]
    return touches([x[1] for x in path], [x[2] for x in path], entry, entry * (1 - risk) if stop is None else stop)


def after_fill(conn, setups: pd.DataFrame) -> pd.DataFrame:
    """One row per filled setup: its features, `out` (why it is not compared; None: it is), and per outcome its own result
    (s_...) and the mean of its peers' (p_...), all bought at the open after the fill session with the same loss distance:
    what is left between that open and the setup's loss point."""
    cal, bars = _sessions(conn), _bars(conn)
    pos = {d: i for i, d in enumerate(cal)}
    peers = {k: list(g.peer) for k, g in pd.read_sql("SELECT ticker, signal, peer FROM peers", conn).groupby(["ticker", "signal"])}
    cols = [key(g, h) for g, h in OUTCOMES]
    rows = []
    for r in setups.itertuples():
        row = {"out": None}
        rows.append(row)
        have, first = bars.get(r.ticker, {}), pos[r.fill_date] + 1
        days = cal[first:first + max(WINDOWS) + 1]
        before = cal[pos[r.signal] + 1:first]
        if len(known_path(have, before)) < len(before):
            row["out"] = "a session missing before the fill"
        elif len(days) <= max(WINDOWS):
            row["out"] = "window past the end of the data"
        elif not (path := known_path(have, days[:1])) or not path[0][0] > 0:
            row["out"] = "no open after the fill session"
        elif path[0][0] <= r.stop:
            row["out"] = "opened at or under the loss point"
        else:
            risk = 1 - r.stop / path[0][0]
            legs = [x for x in (_leg(bars.get(p, {}), days, risk) for p in peers.get((r.ticker, r.signal), [])) if x is not None]
            if not legs:
                row["out"] = "no similar stock with that open"
                continue
            row.update({"s_" + c: v for c, v in _leg(have, days, risk, r.stop).items()})
            row.update({"p_" + c: v for c, v in pd.DataFrame(legs, columns=cols).astype(float).mean().items()})
    names = ["out"] + ["s_" + c for c in cols] + ["p_" + c for c in cols]
    return pd.concat([setups[["ticker", "signal", "atr20", "market", "sector"]], pd.DataFrame(rows, index=setups.index, columns=names)], axis=1)


def compare(d: pd.DataFrame) -> Dict:
    """The same setups in both averages (columns s, p, signal), with a 90% range of the mean difference: whole signal months resampled."""
    if d.empty:
        return {"n": 0, **dict.fromkeys(("setups", "similar", "diff", "lo", "hi"))}
    diff = d.s - d.p
    by = diff.groupby(d.signal.str[:7]).agg(["sum", "count"]).to_numpy(float)
    pick = by[np.random.default_rng(1).integers(0, len(by), (RESAMPLES, len(by)))].sum(axis=1)
    lo, hi = np.quantile(pick[:, 0] / pick[:, 1], [.05, .95])
    return {"n": int(len(d)), "setups": float(d.s.mean()), "similar": float(d.p.mean()), "diff": float(diff.mean()), "lo": float(lo), "hi": float(hi)}


def compared(pairs: pd.DataFrame, col: str, feature: Optional[str], spec: Dict) -> Dict:
    d = pairs[["signal", "atr20", "market", "sector", "out"]].assign(s=pairs["s_" + col].astype(float), p=pairs["p_" + col].astype(float))
    out = d.out.copy()
    out[d.out.isna() & d.s.isna()] = "undecided"
    out[d.out.isna() & d.s.notna() & d.p.isna()] = "no similar stock decided"
    d = d[out.isna()]
    res = {**compare(d), "left_out": {k: int(v) for k, v in out.value_counts().sort_index().items()}, "groups": {}}
    if feature is not None:
        res["groups"] = {g: compare(x) for g, x in d.groupby(_groups(feature, spec, d)) if g != "unknown"}
    return res


# ── Features and groups ──────────────────────────────────────────────────────

def group_of(feature: str, spec: Dict, row: Dict) -> str:
    if feature == "volatility":
        v = row.get("atr20")
        if v is None or (isinstance(v, float) and math.isnan(v)):
            return "unknown"
        lo, hi = spec["edges"]
        return "low" if v <= lo else "middle" if v <= hi else "high"
    if feature == "market":
        m = row.get("market")
        return "unknown" if m is None or (isinstance(m, float) and math.isnan(m)) else "up" if int(m) else "not up"
    if feature == "sector":
        s = row.get("sector")
        if not isinstance(s, str):
            return "unknown"
        return s if s in spec["sectors"] else "Other"
    if feature == "rising":                              # the breakout scan's 200-day average, rising or falling
        r = row.get("rising")
        return "unknown" if r is None or (isinstance(r, float) and math.isnan(r)) else "rising" if int(r) else "falling"
    if feature == "fill":
        f = row.get("fill_session")
        if f is None or (isinstance(f, float) and math.isnan(f)):
            return "unknown"
        return "next session" if int(f) == 1 else "later"
    raise ValueError(feature)


def spec_for(feature: Optional[str], train: pd.DataFrame) -> Dict:
    if feature == "volatility":
        return {"edges": [float(x) for x in train.atr20.quantile([1 / 3, 2 / 3])]}
    if feature == "sector":
        n = train.sector.value_counts()
        return {"sectors": sorted(n[n >= MIN_SECTOR].index)}
    return {}


def _groups(feature: Optional[str], spec: Dict, df: pd.DataFrame) -> pd.Series:
    if feature is None:
        return pd.Series("all", index=df.index)
    return pd.Series([group_of(feature, spec, r) for r in df.to_dict("records")], index=df.index)


def shrunk(hits: float, n: int, base: float) -> float:
    return (hits + SHRINK * base) / (n + SHRINK)


def wilson(hits: float, n: int) -> Tuple[Optional[float], Optional[float]]:
    if n == 0:
        return None, None
    p = hits / n
    d = 1 + Z90 ** 2 / n
    c = (p + Z90 ** 2 / (2 * n)) / d
    w = Z90 * math.sqrt(p * (1 - p) / n + Z90 ** 2 / (4 * n * n)) / d
    return max(0.0, c - w), min(1.0, c + w)


def predict(feature: Optional[str], train: pd.DataFrame, test: pd.DataFrame, col: str, unknown_plain: bool = False) -> np.ndarray:
    """unknown_plain: a case without the feature's value gets the plain rate, as odds_for() gives it."""
    tr = train.dropna(subset=[col])
    base = tr[col].mean()
    if feature is None:
        return np.full(len(test), base)
    spec = spec_for(feature, tr)
    g = _groups(feature, spec, tr)
    stats = tr.groupby(g)[col].agg(["sum", "count"])
    gt = _groups(feature, spec, test)
    return np.array([shrunk(*stats.loc[x], base) if x in stats.index and not (unknown_plain and x == "unknown") else base for x in gt])


# ── Selection (walk-forward), calibration, the final model ───────────────────

def walk_forward(setups: pd.DataFrame, col: str, features: Iterable[str] = FEATURES, unknown_plain: bool = False) -> Dict:
    """Per feature: out-of-sample Brier gain over the plain rate, total and per test year; plus the predictions. With a
    `known_by` column (the last session of a case's window) a year trains only on cases whose window was over before it."""
    features = tuple(features)
    res = {f: {"gain": 0.0, "years_better": 0, "years": 0} for f in features}
    preds: Dict[Optional[str], List[Tuple[float, float]]] = {f: [] for f in (None, *features)}
    for y in TEST_YEARS:
        past = setups.year < y
        if "known_by" in setups:
            past &= setups.known_by.fillna("9999") < f"{y}-01-01"
        train, test = setups[past].dropna(subset=[col]), setups[setups.year == y].dropna(subset=[col])
        if len(test) == 0 or len(train) == 0:
            continue
        actual = test[col].to_numpy(float)
        p0 = predict(None, train, test, col)
        preds[None] += list(zip(p0, actual))
        b0 = np.mean((p0 - actual) ** 2)
        for f in features:
            pf = predict(f, train, test, col, unknown_plain)
            preds[f] += list(zip(pf, actual))
            gain = (b0 - np.mean((pf - actual) ** 2)) * len(test)
            res[f]["gain"] += gain
            res[f]["years"] += 1
            res[f]["years_better"] += int(gain > 0)
    return {"features": res, "preds": preds}


def choose(wf: Dict) -> Optional[str]:
    ok = {f: r["gain"] for f, r in wf["features"].items()
          if r["years"] and r["gain"] > 0 and r["years_better"] >= math.ceil(2 * r["years"] / 3)}
    return max(ok, key=ok.get) if ok else None


def calibration(pairs: List[Tuple[float, float]], groups: int = 5) -> List[Dict]:
    if not pairs:
        return []
    d = pd.DataFrame(pairs, columns=["p", "y"]).sort_values("p")
    out = []
    for ix in np.array_split(np.arange(len(d)), groups):
        part = d.iloc[ix]
        if len(part):
            out.append({"predicted": float(part.p.mean()), "happened": float(part.y.mean()), "n": int(len(part))})
    return out


def fit(setups: pd.DataFrame, peers: pd.DataFrame, col: str, feature: Optional[str], matched: bool = False) -> Dict:
    """matched: the peers' rate is that of the group's own setups' peers, averaged per setup and then over the setups
    (instead of all peers that fall in the group themselves)."""
    s = setups.dropna(subset=[col])
    p = peers.dropna(subset=[col])
    base = float(s[col].mean())
    peer_base = float(p[col].mean()) if len(p) else None
    spec = spec_for(feature, s)
    gs = _groups(feature, spec, s)
    gp = _groups(feature if feature != "fill" else None, spec, p) if len(p) and not matched else pd.Series(dtype=object)
    if matched:                                            # one row per setup with peers: their mean and number
        own = p.groupby(["ticker", "signal"])[col].agg(["mean", "count"]).reindex(pd.MultiIndex.from_frame(s[["ticker", "signal"]])).set_index(s.index)
        peer_base = float(own["mean"].mean()) if own["mean"].notna().any() else None
    groups = {}
    for g, part in s.groupby(gs):
        if g == "unknown":                                 # no feature value: odds_for() gives the plain rate
            continue
        hits, n = float(part[col].sum()), int(len(part))
        pp = p.iloc[:0] if matched else p[gp == g] if feature != "fill" else p
        lo, hi = wilson(hits, n)
        groups[g] = {"n": n, "hits": int(hits), "p": shrunk(hits, n, base), "raw": hits / n, "lo": lo, "hi": hi,
                     "peer_n": int(len(pp)), "peer_p": float(pp[col].mean()) if len(pp) else None}
        if matched:
            mine = own.loc[part.index].dropna()
            groups[g].update(peer_n=int(mine["count"].sum()), peer_p=float(mine["mean"].mean()) if len(mine) else None)
    lo, hi = wilson(float(s[col].sum()), len(s))
    return {"feature": feature, "spec": spec, "groups": groups,
            "all": {"n": int(len(s)), "p": base, "lo": lo, "hi": hi, "peer_n": int(own["count"].sum()) if matched else int(len(p)), "peer_p": peer_base}}


def build(path: Path = record.HISTORY_DB, out: Path = MODEL) -> Dict:
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        bought = evidence(conn)
        pairs = after_fill(conn, bought)
    finally:
        conn.close()
    setups = bought[bought.left_out.isna()].reset_index(drop=True)
    model = {"built_at": datetime.now().isoformat(timespec="seconds"), "source": str(Path(path).name),
             "rules": "research/minervini/odds.py docstring", "bought": int(len(bought)), "setups": int(len(setups)),
             "left_out": {k: int(v) for k, v in bought.left_out.value_counts().sort_index().items()},
             "sector_known": int(setups.sector.notna().sum()), "outcomes": {}}
    for g, h in OUTCOMES:
        col = key(g, h)
        wf = walk_forward(setups, col, unknown_plain=True)
        feature = choose(wf)
        m = fit(setups, pd.DataFrame(columns=[col]), col, feature)          # no peers: compared apart, in after_fill
        m.update(gain=g, window=h, undecided=int(setups[col].isna().sum()),
                 selection={f: {k: round(v, 3) if isinstance(v, float) else v for k, v in r.items()} for f, r in wf["features"].items()},
                 calibration=calibration(wf["preds"][feature]),
                 brier={"plain": float(np.mean([(p - y) ** 2 for p, y in wf["preds"][None]])),
                        "chosen": float(np.mean([(p - y) ** 2 for p, y in wf["preds"][feature]]))},
                 after_fill=compared(pairs, col, feature, m["spec"]))
        model["outcomes"][col] = m
    out.write_text(json.dumps(model, indent=1, default=float))
    return model


# ── Applying the model to one setup (live) ───────────────────────────────────

def load_model(path: Path = MODEL) -> Optional[Dict]:
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return None


def odds_for(model: Dict, row: Dict) -> Dict[str, Dict]:
    """{outcome key: {p, lo, hi, n, peer_p, group, feature}} for one setup's features (a dict of the setups row + market)."""
    out = {}
    for col, m in model["outcomes"].items():
        f = m["feature"]
        g = group_of(f, m["spec"], row) if f else "all"
        st = m["groups"].get(g) if f else None
        if st is None:                                     # no feature, or a group the history has not seen: the plain rate
            st, g = m["all"], "all"
        out[col] = {"p": st["p"], "lo": st["lo"], "hi": st["hi"], "n": st["n"], "peer_p": st["peer_p"], "group": g, "feature": f}
    return out


# ── The live forward record ──────────────────────────────────────────────────

ODDS_SCHEMA = """
CREATE TABLE IF NOT EXISTS odds (
    ticker TEXT NOT NULL, signal TEXT NOT NULL, outcome TEXT NOT NULL, gain REAL, window INTEGER,
    p REAL, lo REAL, hi REAL, n INTEGER, peer_p REAL, feature TEXT, grp TEXT, model_built TEXT, issued TEXT,
    result INTEGER, scored TEXT, late INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (ticker, signal, outcome));
"""


def issue_live(conn: sqlite3.Connection, model: Optional[Dict] = None) -> int:
    """Store the odds of every recorded live setup that has none yet (the first evening it is seen; never changed).
    One no longer waiting for its entry when first given odds (found before the odds existed) is marked late: its
    outcome may already be partly known, so the forward record leaves it out."""
    model = model or load_model()
    if model is None:
        return 0
    conn.executescript(ODDS_SCHEMA)
    trend = dict(conn.execute("SELECT date, xiu_trend FROM market").fetchall())
    have = {(t, s) for t, s in conn.execute("SELECT DISTINCT ticker, signal FROM odds")}
    cols = [c[1] for c in conn.execute("PRAGMA table_info(setups)")]
    n = 0
    now = datetime.now().isoformat(timespec="seconds")
    for r in conn.execute("SELECT * FROM setups").fetchall():
        row = dict(zip(cols, r))
        if (row["ticker"], row["signal"]) in have:
            continue
        row["market"] = trend.get(row["signal"])
        if row.get("sector_source") != "xic":              # as in the history
            row["sector"] = None
        for col, o in odds_for(model, row).items():
            m = model["outcomes"][col]
            conn.execute("INSERT OR IGNORE INTO odds VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL, ?)",
                         (row["ticker"], row["signal"], col, m["gain"], m["window"], o["p"], o["lo"], o["hi"], o["n"],
                          o["peer_p"], o["feature"], o["group"], model["built_at"], now, int(row.get("state") != "waiting")))
        n += 1
    return n


def score_live(conn: sqlite3.Connection) -> int:
    """Score every issued outcome whose result is known: the setup filled and the target or loss point decided it, or its
    window has passed. A setup that never filled is scored as not applicable (result -1). A result is never changed, so a
    session the name lacks (of the `market` table's) is waited for: before the fill, or before the order's end, it can make
    the state itself wrong."""
    conn.executescript(ODDS_SCHEMA)
    todo = conn.execute("SELECT DISTINCT o.ticker, o.signal, s.state, s.fill_date, s.fill_price, s.stop, s.pivot FROM odds o "
                        "JOIN setups s USING (ticker, signal) WHERE o.result IS NULL").fetchall()
    now = datetime.now().isoformat(timespec="seconds")
    n = 0
    cal = _sessions(conn)
    for t, signal, state, fill_date, fill_price, stop, pivot in todo:
        have = {d: (o, h, l) for d, o, h, l in conn.execute("SELECT date, open, high, low FROM bars WHERE ticker = ? AND date > ?", (t, signal))}
        days = [d for d in cal if d > signal]
        if state in ("expired", "ran"):
            order = known_path(have, days[:mm.WEEK])
            ran = state == "ran" and any(x[0] > mm.DEFAULT.chase * pivot for x in order)     # decided within what is known
            if len(order) < mm.WEEK and not ran:
                continue
            res = {k: -1 for k in (key(g, h) for g, h in OUTCOMES)}
        elif fill_date is None:
            continue
        else:
            before = days[:days.index(fill_date)] if fill_date in days else None
            if before is None or len(known_path(have, before)) < len(before):
                continue
            d = known_path(have, days[days.index(fill_date):][:max(WINDOWS) + 1])
            res = touches([x[1] for x in d], [x[2] for x in d], fill_price, stop)
        for col, v in res.items():
            if v is not None:
                conn.execute("UPDATE odds SET result = ?, scored = ? WHERE ticker = ? AND signal = ? AND outcome = ? AND result IS NULL",
                             (int(v), now, t, signal, col))
                n += 1
    return n


def read(conn: sqlite3.Connection) -> Dict[Tuple[str, str], Dict[str, Dict]]:
    """{(ticker, signal): {outcome key: issued row}} -- empty if no odds were issued yet."""
    try:
        cur = conn.execute("SELECT * FROM odds")
    except sqlite3.OperationalError:
        return {}
    names = [d[0] for d in cur.description]
    out: Dict[Tuple[str, str], Dict[str, Dict]] = {}
    for r in cur.fetchall():
        r = dict(zip(names, r))
        out.setdefault((r["ticker"], r["signal"]), {})[r["outcome"]] = r
    return out


GROUP_WORDS = {"volatility": "volatility", "market": "market", "sector": "sector", "fill": "fill", "rising": "200-day average"}


def basis(o: Dict[str, Dict]) -> str:
    """'683 past setups of high volatility' -- what one setup's odds rest on."""
    ns = [r["n"] for r in o.values()]
    n = f"{min(ns):,}" + (f"-{max(ns):,}" if max(ns) > min(ns) else "") + " past setups"
    groups = {(r["feature"], r["grp"]) if r.get("feature") and r.get("grp") not in (None, "all") else None for r in o.values()}
    if len(groups) > 1:
        return f"{n}, groups differ by outcome"
    only = groups.pop()
    return f"{n} of {only[1]} {GROUP_WORDS.get(only[0], only[0])}" if only else n


def email_lines(o: Dict[str, Dict], lead: str = "if bought", similar: bool = True) -> List[str]:
    """similar: the similar stocks' rate in brackets (the breakout scan's; for a setup the two are not comparable)."""
    lines = [f"  ODDS         {lead}, the gain is reached before the loss point, in the entry session or the next 5 / 10 ({basis(o)}{'; similar stocks in brackets' if similar else ''}):"]
    for h in WINDOWS:
        cells = [o.get(key(g, h)) for g in GAINS]
        lines.append(f"               entry + {h:>2} sessions: " + "  ".join(
            f"+{round(g * 100)}% {c['p']:.0%}" + (f" ({c['peer_p']:.0%})" if similar and c.get("peer_p") is not None else "")
            for g, c in zip(GAINS, cells) if c))
    return lines


def forward_record(conn: sqlite3.Connection) -> List[Dict]:
    """Per outcome: how many issued odds were scored, their average, and how often it happened."""
    try:
        rows = conn.execute("SELECT outcome, gain, window, COUNT(*), AVG(p), AVG(result) FROM odds WHERE result IN (0, 1) AND late = 0 "
                            "GROUP BY outcome ORDER BY window, gain").fetchall()
    except sqlite3.OperationalError:
        return []
    return [{"outcome": o, "gain": g, "window": w, "n": n, "predicted": p, "happened": h} for o, g, w, n, p, h in rows]


# ── CLI ──────────────────────────────────────────────────────────────────────

def report(model: Dict) -> None:
    print(f"model built {model['built_at']} from {model['source']}")
    for col, m in model["outcomes"].items():
        a = m["all"]
        peers = f"peers {a['peer_p']:.1%} (n={a['peer_n']}); " if a.get("peer_p") is not None else ""
        print(f"\n+{m['gain']:.0%} within {m['window']} sessions: setups {a['p']:.1%} ({a['lo']:.1%}-{a['hi']:.1%}, n={a['n']}), "
              f"{peers}feature used: {m['feature'] or 'none'}; "
              f"Brier out-of-sample plain {m['brier']['plain']:.4f}, chosen {m['brier']['chosen']:.4f}")
        for f, r in m["selection"].items():
            print(f"   {f:10s} gain {r['gain']:+.2f}  better in {r['years_better']}/{r['years']} years")
        if m["feature"]:
            for g, st in m["groups"].items():
                print(f"   {g:24s} {st['p']:.1%} ({st['lo']:.1%}-{st['hi']:.1%}, n={st['n']})" + ("" if st["peer_p"] is None else f"  peers {st['peer_p']:.1%}"))
        print("   calibration: " + ", ".join(f"{c['predicted']:.0%}->{c['happened']:.0%} (n={c['n']})" for c in m["calibration"]))
        x = m.get("after_fill")
        if x and x["n"]:
            print(f"   both bought at the open after the fill session (n={x['n']}): setups {x['setups']:.1%}, similar stocks {x['similar']:.1%}, "
                  f"difference {x['diff'] * 100:+.1f} points ({x['lo'] * 100:+.1f}..{x['hi'] * 100:+.1f})")


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(description="Odds for Minervini setups")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("build")
    sub.add_parser("report")
    args = p.parse_args(argv)
    if args.cmd == "build":
        report(build())
        return 0
    model = load_model()
    if model is None:
        print("no model; run build")
        return 1
    report(model)
    path = Path(__file__).resolve().parents[2] / MINERVINI_DB_PATH
    if path.exists():
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            for r in forward_record(conn):
                print(f"live +{r['gain']:.0%}/{r['window']}: {r['n']} scored, predicted {r['predicted']:.0%}, happened {r['happened']:.0%}")
        finally:
            conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
