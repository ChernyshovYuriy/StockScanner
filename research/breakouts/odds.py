"""
Odds for each emailed breakout (owner's request, 2026-12-06, the same scheme as research/minervini/odds.py): how
often past breakouts like it touched +2/+3/+5/+10% before the loss point, within 5 and 10 sessions of the entry --
beside the same rate for similar stocks of the same day. Evidence for the owner's own review, not a signal.

Rules, fixed before any result was looked at (2026-12-06):
- The trade is the breakout's own published one (PLAN.md "Trade as published"): entry at the next open, loss point
  the Last Full Day low (touched intraday = hit). An open at or under the loss point is no trade.
- Outcome: as research/minervini/odds.py -- the gain touched before the loss point within the entry session + h
  (h = 5, 10); a bar touching both counts as the loss point. The entry is the open, so the entry session's low counts.
- History: every eligible detection the live scan would email (no spacing between a name's breakouts, like the live
  scan), 2011..2026, on EODHD's Canadian names including those that stopped trading (research/minervini/eodhd_retest
  loader; same detector, eligibility: close >= $1, 20-day dollar volume >= $1M, 252 sessions of history).
- Similar stocks: the 20 same-day eligible names of nearest 20-day ATR% (the backtest's own control), entered at the
  next open with a loss point as far below (in %) as the breakout's.
- Features (at most one per outcome, the same walk-forward selection as Minervini's): volatility (20-day ATR% before
  the breakout day, as the live email's "daily range"), market (XIU above its rising 200-day average), sector,
  rising (the stock's own 200-day average rising, which the email already shows).
- Corrected 2026-12-23 (agreed before the new numbers were seen; PLAN.md): nothing is read past a missing session; a test
  year trains only on breakouts whose longest window was over before it; sector only from an XIC file of the two months
  before the breakout; an unknown value gets the plain rate in the test too; the similar stocks' rate is that of the
  group's own breakouts' 20, averaged per breakout.
- Forward record: the live scan stores each breakout's odds once, the evening it is found (found late, or
  given its odds after the next session opened: marked late and left out of the record), and scores them from the bars it reads each evening.

    python -m research.breakouts.odds build       # from the local EODHD data -> research/breakouts/odds_model.json
    python -m research.breakouts.odds report      # the model, its calibration and the live forward record
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from concurrent.futures import ProcessPoolExecutor
from datetime import date, datetime, time
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np
import pandas as pd

from research.breakouts import backtest as bt
from research.breakouts import follow
from research.breakouts.detector import scan
from research.breakouts.features import slope200
from research.minervini import odds as mo
from research.minervini import record
from time_utils import market_now, next_trading_day

FEATURES = ("volatility", "market", "sector", "rising")
PEERS = bt.PEERS
MODEL = Path(__file__).with_name("odds_model.json")
AHEAD = max(mo.WINDOWS) + 1
NOUN = "breakouts"
OPENS = time(9, 30)


def atr_before(h: np.ndarray, l: np.ndarray, c: np.ndarray, t: int) -> float:
    """features.stock_features' "atr": mean true range of the 20 sessions before t, over the close before t."""
    if t < 21:
        return np.nan
    prev = c[t - 21:t - 1]
    tr = np.fmax(np.fmax(h[t - 20:t] - l[t - 20:t], np.abs(h[t - 20:t] - prev)), np.abs(l[t - 20:t] - prev))
    return float(tr.mean() / c[t - 1])


def xiu_trend(close: pd.Series) -> pd.Series:
    """XIU above its 200-day average, and that average higher than 21 sessions earlier (as Minervini's Study)."""
    a200 = close.rolling(200).mean()
    return (close > a200) & (a200 > a200.shift(21))


def outcome(o: np.ndarray, h: np.ndarray, l: np.ndarray, k: int, stop_pct: Optional[float] = None, stop: Optional[float] = None) -> Optional[Dict]:
    """Outcomes of entering at the open of bar k (stop given as a price or as a % below the entry); None: no trade."""
    if k >= len(o) or not o[k] > 0:
        return None
    entry = o[k]
    stop = entry * (1 - stop_pct) if stop is None else stop
    if not stop < entry:
        return None
    return {"entry": float(entry), "risk": float(1 - stop / entry), **mo.touches(h[k:k + AHEAD], l[k:k + AHEAD], entry, stop)}


# ── History ──────────────────────────────────────────────────────────────────

def path_outcome(arr: tuple, i: int, stop: Optional[float] = None, stop_pct: Optional[float] = None) -> tuple:
    """(state, outcome or None) of a name after session i of the calendar its open, high and low (`arr`, NaN where it has no
    bar) are on. As live, nothing is read past a missing session: "unresolved" without the entry session's bar, or when the
    data end before the longest window does (otherwise only the quick outcomes would count); "no_trade" when it opened at or
    under the loss point; else "traded"."""
    if i + AHEAD >= len(arr[0]):
        return "unresolved", None
    o, h, l = (x[i + 1:i + 1 + AHEAD] for x in arr)
    hole = np.isnan(o) | np.isnan(h) | np.isnan(l)
    n = int(np.argmax(hole)) if hole.any() else AHEAD
    if n == 0 or not o[0] > 0:
        return "unresolved", None
    out = outcome(o[:n], h[:n], l[:n], 0, stop_pct=stop_pct, stop=stop)
    return ("no_trade", None) if out is None else ("traded", out)


def sector_of(sectors: record.Sectors, ticker: str, day) -> Optional[str]:
    """The sector in an XIC file of the two months before the day, else None: later files and Yahoo's were not known then."""
    sector, source = sectors.lookup(ticker, day)
    return sector if source == "xic" else None


def evidence(data: Dict[str, pd.DataFrame], m: bt.Market) -> tuple:
    """(events, peers) with features and outcome columns. An event is every eligible detection, whatever came after it
    (`state`: traded, no_trade, unresolved); only a traded one has outcomes and peers."""
    with ProcessPoolExecutor(bt.WORKERS) as pool:
        scans = dict(zip(m.bars, pool.map(scan, m.bars.values(), chunksize=8)))
    arr = {t: tuple(d[x].to_numpy(float) for x in ("Open", "High", "Low", "Close")) for t, d in m.bars.items()}
    wide = {t: tuple(d[x].reindex(m.cal).to_numpy(float) for x in ("Open", "High", "Low")) for t, d in m.bars.items()}
    pos = {t: pd.Series(np.arange(len(d)), index=d.index) for t, d in m.bars.items()}
    trend = xiu_trend(data[bt.XIU]["Close"])
    sectors = record.Sectors(yahoo={})
    # every eligible name's 20-day ATR% (the live measure) on every session, for choosing peers
    atr = {}
    for t, (o, h, l, c) in arr.items():
        a = np.full(len(c), np.nan)
        prev = np.concatenate([[np.nan], c[:-1]])
        tr = np.fmax(np.fmax(h - l, np.abs(h - prev)), np.abs(l - prev))
        a[1:] = pd.Series(tr).rolling(20).mean().shift(1).to_numpy()[1:] / c[:-1]
        atr[t] = pd.Series(a, index=m.bars[t].index)
    wide_atr = pd.DataFrame({t: s.reindex(m.cal) for t, s in atr.items()})
    events, peers = [], []
    for t, found in scans.items():
        c = arr[t][3]
        idx = m.bars[t].index
        for b in found:
            day = idx[b.bar]
            if day not in m.cal or not m.eligible.at[day, t]:
                continue
            i = m.cal.get_loc(day)
            state, out = path_outcome(wide[t], i, stop=b.lfd_low)
            s = slope200(c, b.bar)
            ev = {"ticker": t, "signal": day.date().isoformat(), "year": day.year, "state": state, "atr20": atr[t].iloc[b.bar],
                  "market": int(bool(trend.get(day, False))), "rising": None if np.isnan(s) else int(s > 0),
                  "sector": sector_of(sectors, t, day), "lfd_low": b.lfd_low,
                  "known_by": m.cal[i + AHEAD].date().isoformat() if i + AHEAD < len(m.cal) else None, **(out or {})}
            events.append(ev)
            if out is None or np.isnan(ev["atr20"]):
                continue
            row = wide_atr.loc[day]
            near = (row[m.eligible.loc[day]].drop(t, errors="ignore").dropna() - ev["atr20"]).abs().nsmallest(PEERS).index
            for p in near:
                k = int(pos[p].get(day, -1))
                if k < 0:
                    continue
                x = path_outcome(wide[p], i, stop_pct=out["risk"])[1]
                if x is not None:
                    peers.append({"ticker": t, "signal": ev["signal"], "peer": p, "year": day.year, "atr20": atr[p].iloc[k], **x})
    return pd.DataFrame(events), pd.DataFrame(peers)


def model_of(events: pd.DataFrame, peers: pd.DataFrame) -> Dict:
    """The model from the evidence: per outcome the feature that passed (or none), the groups' rates and their peers'."""
    traded = events[events.state == "traded"].reset_index(drop=True)
    model = {"built_at": datetime.now().isoformat(timespec="seconds"), "source": "EODHD Canada (research/minervini/eodhd_retest.load)",
             "rules": "research/breakouts/odds.py docstring", "events": int(len(traded)), "names": int(traded.ticker.nunique()),
             "first": traded.signal.min(), "last": traded.signal.max(), "detections": int(len(events)),
             "no_trade": int((events.state == "no_trade").sum()), "unresolved": int((events.state == "unresolved").sum()),
             "sector_known": int(traded.sector.notna().sum()), "outcomes": {}}
    for g, h in mo.OUTCOMES:
        col = mo.key(g, h)
        wf = mo.walk_forward(traded, col, FEATURES, unknown_plain=True)
        feature = mo.choose(wf)
        mm = mo.fit(traded, peers, col, feature, matched=True)
        mm.update(gain=g, window=h, unresolved=int(traded[col].isna().sum()),
                  selection={f: {k: round(v, 3) if isinstance(v, float) else v for k, v in r.items()} for f, r in wf["features"].items()},
                  calibration=mo.calibration(wf["preds"][feature]),
                  brier={"plain": float(np.mean([(p - y) ** 2 for p, y in wf["preds"][None]])),
                         "chosen": float(np.mean([(p - y) ** 2 for p, y in wf["preds"][feature]]))})
        model["outcomes"][col] = mm
    return model


def build(out: Path = MODEL) -> Dict:
    from research.minervini import eodhd_retest as er
    data, as_traded, _, _, _, _ = er.load()
    m, _ = er.market(data, as_traded)
    model = model_of(*evidence(data, m))
    out.write_text(json.dumps(model, indent=1, default=float))
    return model


# ── Live (research/breakouts/live.py) ────────────────────────────────────────

def issue(conn: sqlite3.Connection, session: str, xiu: pd.DataFrame, model: Optional[Dict] = None,
          sectors: Optional[record.Sectors] = None, now: Optional[datetime] = None) -> int:
    """Store the odds of every breakout that has none yet. One dated before `session` (found after a missed scan, or before
    the odds existed), or given its odds once the next session has opened, is late. Never changed afterwards."""
    model = model if model is not None else mo.load_model(MODEL)
    if model is None:
        return 0
    conn.executescript(mo.ODDS_SCHEMA)
    rows = conn.execute("SELECT b.ticker, b.date, b.atr, b.rising FROM breakouts b LEFT JOIN odds o ON o.ticker = b.ticker "
                        "AND o.signal = b.date WHERE o.ticker IS NULL").fetchall()
    if not rows:
        return 0
    sectors = sectors if sectors is not None else record.Sectors(yahoo={})
    trend = xiu_trend(xiu["Close"])
    now = (now or market_now()).replace(tzinfo=None)
    for t, day, atr, rising in rows:
        late = day < session or now >= datetime.combine(next_trading_day(date.fromisoformat(day)), OPENS)
        feat = {"atr20": atr, "rising": rising, "sector": sector_of(sectors, t, day), "market": int(bool(trend.get(pd.Timestamp(day), False)))}
        for col, o in mo.odds_for(model, feat).items():
            m = model["outcomes"][col]
            conn.execute("INSERT OR IGNORE INTO odds VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL, ?)",
                         (t, day, col, m["gain"], m["window"], o["p"], o["lo"], o["hi"], o["n"], o["peer_p"], o["feature"],
                          o["group"], model["built_at"], now.isoformat(timespec="seconds"), int(late)))
    return len(rows)


def score(conn: sqlite3.Connection, bars: Dict[str, pd.DataFrame], known: Optional[pd.DatetimeIndex] = None) -> int:
    """Score every issued outcome now known from this evening's bars (-1: the open was at or under the loss point). A result
    is never changed, so nothing is read past a session (of `known`, XIU's without it) the name lacks, or across a price
    change no split explains."""
    if conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'odds'").fetchone() is None:
        return 0
    todo = conn.execute("SELECT DISTINCT o.ticker, o.signal, b.lfd_low, b.close, b.bars FROM odds o JOIN breakouts b "
                        "ON b.ticker = o.ticker AND b.date = o.signal WHERE o.result IS NULL").fetchall()
    known = bars[bt.XIU].index if known is None else known
    now = datetime.now().isoformat(timespec="seconds")
    n = 0
    for t, day, stop, close, length in todo:
        d = bars.get(t)
        if d is None or pd.Timestamp(day) not in d.index:
            continue
        x = follow.basis(d, day, close, stop, length)
        path, _ = follow.known_path(d, day, known)
        if x is None or len(path) == 0:
            continue                                       # not comparable, or the entry session is not there yet
        o, h, l = (path[c].to_numpy(float) for c in ("Open", "High", "Low"))
        if not o[0] > 0:
            continue
        out = outcome(o, h, l, 0, stop=stop * x)
        res = {mo.key(g, w): -1 for g, w in mo.OUTCOMES} if out is None else {c: out[c] for c in (mo.key(g, w) for g, w in mo.OUTCOMES)}
        for col, v in res.items():
            if v is not None:
                n += conn.execute("UPDATE odds SET result = ?, scored = ? WHERE ticker = ? AND signal = ? AND outcome = ? AND result IS NULL",
                                  (int(v), now, t, day, col)).rowcount
    return n


def email_lines(o: Dict[str, Dict]) -> List[str]:
    return [x.replace("past setups", f"past {NOUN}") for x in mo.email_lines(o, lead="bought at the next open")]


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(description="Odds for emailed breakouts")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("build")
    sub.add_parser("report")
    args = p.parse_args(argv)
    if args.cmd == "build":
        model = build()
        print(f"{model['events']} breakouts on {model['names']} names, {model['first']}..{model['last']} (of {model['detections']} detections: "
              f"{model['no_trade']} opened under the loss point, {model['unresolved']} unresolved)")
        mo.report(model)
        return 0
    model = mo.load_model(MODEL)
    if model is None:
        print("no model; run build")
        return 1
    mo.report(model)
    from research.breakouts.live import DB
    if DB.exists():
        conn = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
        try:
            for r in mo.forward_record(conn):
                print(f"live +{r['gain']:.0%}/{r['window']}: {r['n']} scored, predicted {r['predicted']:.0%}, happened {r['happened']:.0%}")
        finally:
            conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
