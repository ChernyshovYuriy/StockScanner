"""
minervini_dashboard_data.py
===========================
Read-only assembly of this week's Minervini setups for the dashboard's
/minervini tab (research/minervini/LIVE_PLAN.md). Same isolation pattern as
the other *_dashboard_data.py modules: its OWN read-only sqlite3 connection,
never research/minervini/scan.py's connect(). A setup is shown for five
sessions after its signal, then it leaves the tab -- unless it was bought:
that one stays until it exits (loss point, +20% or the time limit), and an
exit stays for five sessions after it.

The stored statuses are as of the last evening scan. Between scans,
add_live() overlays today's intraday prices (one batched 5-min Yahoo read
via dashboard_market_data) on the setups still in play, with provisional
statuses that tonight's scan confirms or corrects.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import date
from pathlib import Path
from typing import Dict, List, Optional

from config import MINERVINI_DB_PATH
import dashboard_market_data as dmd
from market_data import TodayBar
from time_utils import last_trading_day_on_or_before, market_now, previous_trading_day

SHOW_SESSIONS = 5
ODDS_MODEL = Path(__file__).resolve().parent / "research" / "minervini" / "odds_model.json"
GAINS = (2, 3, 5, 10)                      # research/minervini/odds.py's GAINS and WINDOWS
WINDOWS = (5, 10)

# state -> (words, dashboard.css badge)
STATES = {
    "waiting": ("Waiting for entry", "badge-neutral"),
    "bought": ("Entry hit", "badge-mild_bullish"),
    "target": ("Take profit hit", "badge-bullish"),
    "stopped": ("Loss point hit", "badge-bearish"),
    "expired": ("Not reached in a week", "badge-no_data"),
    "ran": ("Opened too high", "badge-no_data"),
    "time": ("Sold at time limit", "badge-no_data"),
}


def first_session_shown(session: str) -> str:
    day = date.fromisoformat(session)
    for _ in range(SHOW_SESSIONS):
        day = previous_trading_day(day)
    return day.isoformat()


def describe(r: Dict) -> Dict:
    words, badge = STATES.get(r["state"], (r["state"], "badge-neutral"))
    bought = r["state"] == "bought"
    entry = r["entry"] if r["entry"] is not None else r["pivot"]
    done = {"target": r["target"], "stopped": r["stop"]}.get(r["state"], r["last"] if bought else None)
    if r.get("exit_price") is not None:                    # the actual exit fill (a gap through the stop, the time limit's close)
        done = r["exit_price"]
    return {**r, "words": words, "badge": badge, "buy": entry, "limit": r["pivot"] * 1.05, "risk_pct": (r["stop"] / entry - 1) * 100,
            "distance_pct": (r["pivot"] / r["last"] - 1) * 100 if r["state"] == "waiting" and r["last"] else None,
            "result_pct": (done / entry - 1) * 100 if done else None}


def build_minervini_state() -> Dict:
    """{"rows": this week's setups, newest first, each with its "odds" (odds_cells), "session": last scanned session or None,
    "odds_info": the evidence behind the odds (odds_info)}"""
    if not MINERVINI_DB_PATH.exists():
        return {"rows": [], "session": None}
    conn = sqlite3.connect(f"file:{MINERVINI_DB_PATH}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        session: Optional[str] = conn.execute("SELECT MAX(session) FROM runs").fetchone()[0]
        if session is None:
            return {"rows": [], "session": None}
        first = first_session_shown(session)
        rows: List[sqlite3.Row] = conn.execute(
            "SELECT * FROM candidates WHERE signal >= ? OR state = 'bought' OR (state IN ('stopped', 'target', 'time') AND state_date >= ?) "
            "ORDER BY signal DESC, rank DESC", (first, first)).fetchall()
        issued = read_odds(conn)
        forward = forward_record(conn)
    finally:
        conn.close()
    out = []
    for r in rows:
        d = describe(dict(r))
        d["odds"] = odds_cells(issued.get((d["ticker"], d["signal"])), similar=False)
        out.append(d)
    return {"rows": out, "session": session, "odds_info": odds_info(forward)}


def read_odds(conn: sqlite3.Connection) -> Dict:
    """{(ticker, signal): {(gain %, window): row}} from research/minervini/odds.py's forward record; {} before it exists."""
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute("SELECT * FROM odds").fetchall()
    except sqlite3.OperationalError:
        return {}
    out: Dict = {}
    for r in rows:
        out.setdefault((r["ticker"], r["signal"]), {})[(round(r["gain"] * 100), r["window"])] = dict(r)
    return out


def odds_cells(o: Optional[Dict], noun: str = "setups", similar: bool = True) -> Optional[Dict]:
    """{"cells": {window: [(gain %, p, peer_p, tooltip)]}}, or None when the setup has no odds. similar: with the similar
    stocks' rate (the Breakouts tab; a setup's is not comparable with it, research/minervini/odds.py)."""
    if not o:
        return None
    def basis(c: Dict) -> str:
        grp = c.get("grp")
        return f"{c['n']:,} past {noun}" + (f" of {grp} {c['feature']}" if c.get("feature") and grp not in (None, "all") else "")

    cells = {}
    for h in WINDOWS:
        cells[h] = []
        for g in GAINS:
            c = o.get((g, h))
            if c is None:
                continue
            peer_p = c.get("peer_p") if similar else None
            peer = f"; similar stocks the same day {peer_p:.0%}" if peer_p is not None else ""
            span = f" ({c['lo']:.0%}-{c['hi']:.0%})" if c.get("lo") is not None else ""
            cells[h].append((g, c["p"], peer_p, f"+{g}% in the entry session or the next {h}, before the loss point: {c['p']:.0%}{span}, {basis(c)}{peer}"))
    return {"cells": cells}


def forward_record(conn: sqlite3.Connection) -> List[Dict]:
    try:
        rows = conn.execute("SELECT gain, window, COUNT(*), AVG(p), AVG(result) FROM odds WHERE result IN (0, 1) AND late = 0 "
                            "GROUP BY gain, window ORDER BY window, gain").fetchall()
    except sqlite3.OperationalError:
        return []
    return [{"gain": round(g * 100), "window": w, "n": n, "predicted": p, "happened": h} for g, w, n, p, h in rows]


def odds_info(forward: List[Dict], path: Path = ODDS_MODEL) -> Optional[Dict]:
    """The evidence behind the odds columns: the history's rates (setups and peers), calibration, the live record."""
    try:
        model = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return None
    rows = []
    for m in model["outcomes"].values():
        cal = m.get("calibration") or []
        rows.append({"gain": round(m["gain"] * 100), "window": m["window"], "p": m["all"]["p"], "n": m["all"]["n"],
                     "peer_p": m["all"]["peer_p"], "feature": m["feature"],
                     "calibration": ", ".join(f"{c['predicted']:.0%}→{c['happened']:.0%}" for c in cal)})
    info = {"rows": rows, "built_at": model["built_at"][:10], "forward": forward}
    after = [{"gain": round(m["gain"] * 100), "window": m["window"], **{k: m["after_fill"][k] for k in ("n", "setups", "similar", "diff", "lo", "hi")}}
             for m in model["outcomes"].values() if (m.get("after_fill") or {}).get("n")]
    if after:                                              # Minervini: setups against similar stocks, compared apart
        info.update(after=after, after_zero=sum(a["lo"] <= 0 <= a["hi"] for a in after))
    return info


# live state -> (words, badge); "(today)" marks a status the evening scan has not confirmed yet
LIVE_STATES = {
    "bought": ("Entry hit today", "badge-mild_bullish"),
    "target": ("Take profit hit today", "badge-bullish"),
    "stopped": ("Loss point hit today", "badge-bearish"),
    "ran": ("Opened too high today", "badge-no_data"),
}


def live_tickers(state: Dict) -> List[str]:
    """Tickers whose status today's prices can still change: an order still
    good today, or a bought setup -- and only between the session's open and
    the evening scan of it."""
    now = market_now()
    today = now.date()
    if (last_trading_day_on_or_before(today) != today or (now.hour, now.minute) < (9, 30)
            or (state["session"] or "") >= today.isoformat()):
        return []
    return [r["ticker"] for r in state["rows"]
            if (r["state"] == "waiting" and (r["expires"] or "") >= today.isoformat()) or r["state"] == "bought"]


def live_row(r: Dict, bar: TodayBar) -> Dict:
    """r with today's intraday prices: last, to entry, result and a provisional status.
    Today's open is not in the snapshot, so "opened too high" is only certain when the
    whole session traded above the limit, and a fill is assumed at the entry price."""
    out = {**r, "last": bar.close, "live": True}
    state = None
    if r["state"] == "waiting":
        if bar.low > r["limit"]:
            state = "ran"
        elif bar.high > r["pivot"]:
            state, entry = "bought", r["pivot"]
            out.update(entry=entry, buy=entry, distance_pct=None, result_pct=(bar.close / entry - 1) * 100)
        else:
            out["distance_pct"] = (r["pivot"] / bar.close - 1) * 100
    if r["state"] == "bought" or state == "bought":
        entry = out["buy"]
        if bar.low <= r["stop"]:
            state, done = "stopped", r["stop"]
        elif bar.high >= r["target"]:
            state, done = "target", r["target"]
        else:
            done = bar.close
        out["result_pct"] = (done / entry - 1) * 100
    if state is not None and (state, r["state"]) != ("bought", "bought"):
        out["words"], out["badge"] = LIVE_STATES[state]
        out["state_date"] = None
    return out


def add_live(state: Dict) -> Dict:
    """state with today's intraday prices on the setups still in play (see live_tickers);
    "live_at" is the time of the read, or None when nothing was read."""
    tickers = live_tickers(state)
    if not tickers:
        return {**state, "live_at": None}
    dmd.prefetch({}, intraday=tickers)
    now = market_now()
    rows = []
    for r in state["rows"]:
        bar = dmd.intraday_snapshot(r["ticker"]) if r["ticker"] in tickers else None
        rows.append(live_row(r, bar) if bar is not None else r)
    return {**state, "rows": rows, "live_at": now.strftime("%H:%M")}
