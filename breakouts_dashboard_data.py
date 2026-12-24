"""
breakouts_dashboard_data.py
===========================
Read-only assembly of the recent breakouts for the dashboard's /breakouts tab
(research/breakouts/PLAN.md, follow.py, odds.py). Same isolation pattern as the
other *_dashboard_data.py modules: its OWN read-only sqlite3 connection to
data/breakouts.db, never research/breakouts/live.py's connect().

Shown: every breakout of the last follow.SHOW sessions, with what the published
trade (entry at the next open, loss point the Last Full Day low) did since, as of
the last evening scan, and its odds. Between the open and the evening scan,
add_live() overlays today's intraday prices (one batched 5-minute Yahoo read via
dashboard_market_data) with provisional statuses that tonight's scan confirms.
"""
from __future__ import annotations

import sqlite3
from datetime import date
from pathlib import Path
from typing import Dict, List, Optional

import dashboard_market_data as dmd
from market_data import TodayBar
from minervini_dashboard_data import forward_record, odds_cells, odds_info, read_odds
from time_utils import last_trading_day_on_or_before, market_now, previous_trading_day

ROOT = Path(__file__).resolve().parent
DB_PATH = ROOT / "data" / "breakouts.db"              # research/breakouts/live.py's DB
ODDS_MODEL = ROOT / "research" / "breakouts" / "odds_model.json"
SHOW_SESSIONS = 12                                    # research/breakouts/follow.py's SHOW
GAINS = (3, 5, 10)
FOLLOW_FIELDS = ("status", "entry_date", "entry", "stop", "exit_date", "exit", "last", "last_date", "best", "g3_date", "g5_date", "g10_date", "sessions")

# status -> (words, dashboard.css badge)
STATES = {
    "waiting": ("Entry at the next open", "badge-neutral"),
    "open": ("Open", "badge-mild_bullish"),
    "stopped": ("Loss point hit", "badge-bearish"),
    "no_trade": ("Opened under the loss point", "badge-no_data"),
    "done": ("10 sessions over", "badge-no_data"),
    "new": ("Not followed yet", "badge-no_data"),
    "gap": ("Entry unconfirmed", "badge-no_data"),
    "restated": ("Prices were restated", "badge-no_data"),
}


def first_session_shown(session: str) -> str:
    day = date.fromisoformat(session)
    for _ in range(SHOW_SESSIONS - 1):
        day = previous_trading_day(day)
    return day.isoformat()


def touched(r: Dict) -> Optional[int]:
    """The highest of +3/+5/+10% touched before any loss point."""
    hit = [g for g in GAINS if r.get(f"g{g}_date")]
    return max(hit) if hit else None


def describe(r: Dict) -> Dict:
    r = {**dict.fromkeys(FOLLOW_FIELDS), **r}             # a database without the follow table yet
    if r["stop"] and r["stop"] != r["lfd_low"]:            # a split since: the published levels on the followed prices' basis
        x = r["stop"] / r["lfd_low"]
        r.update({c: r[c] * x for c in ("close", "line", "target", "lfd_low") if r.get(c) is not None})
    status = r.get("status") or "new"
    words, badge = STATES.get(status, (status, "badge-neutral"))
    g, note = touched(r), None
    if status == "gap":                                    # what was confirmed before the missing day, and that it waits
        words, badge = STATES["open"] if r.get("entry") else (words, badge)
        note = (f"confirmed through {r['last_date']}; " if r.get("last_date") else "") + "waiting for missing prices"
    if g is not None and status in ("open", "done", "gap"):
        words, badge = f"+{g}% touched", "badge-bullish" if g >= 5 else "badge-mild_bullish"
    elif g is not None and status == "stopped":
        words = f"+{g}% touched, then the loss point"
    entry = r.get("entry")
    done = r.get("exit") if status in ("stopped", "done") else r.get("last") if status == "open" else None
    return {**r, "status": status, "words": words, "badge": badge, "note": note, "gain_touched": g,
            "rising_words": {1: "Rising", 0: "Falling"}.get(r.get("rising"), "—"),
            "risk_pct": (r["lfd_low"] / entry - 1) * 100 if entry else (r["lfd_low"] / r["close"] - 1) * 100,
            "result_pct": (done / entry - 1) * 100 if done and entry else None,
            "best_pct": r["best"] * 100 if r.get("best") is not None else None}


def build_breakouts_state() -> Dict:
    """{"rows": recent breakouts, newest first, each with "odds"; "session": last scanned session or None;
    "odds_info": the evidence behind the odds}"""
    if not DB_PATH.exists():
        return {"rows": [], "session": None, "odds_info": odds_info([], ODDS_MODEL)}
    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        session: Optional[str] = conn.execute("SELECT MAX(session) FROM runs").fetchone()[0]
        if session is None:
            return {"rows": [], "session": None, "odds_info": odds_info([], ODDS_MODEL)}
        has_follow = conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'follow'").fetchone() is not None
        join = ("LEFT JOIN follow f ON f.ticker = b.ticker AND f.date = b.date", ", f.status, f.entry_date, f.entry, f.exit_date, "
                "f.stop, f.exit, f.last, f.last_date, f.best, f.g3_date, f.g5_date, f.g10_date, f.sessions") if has_follow else ("", "")
        rows = conn.execute(f"SELECT b.*{join[1]} FROM breakouts b {join[0]} WHERE b.date >= ? ORDER BY b.date DESC, b.rising DESC, b.ticker",
                            (first_session_shown(session),)).fetchall()
        issued = read_odds(conn)
        forward = forward_record(conn)
    finally:
        conn.close()
    out = []
    for r in rows:
        d = describe(dict(r))
        d["odds"] = odds_cells(issued.get((d["ticker"], d["date"])), noun="breakouts")
        out.append(d)
    return {"rows": out, "session": session, "odds_info": odds_info(forward, ODDS_MODEL)}


# ── Today's prices ───────────────────────────────────────────────────────────

LIVE_STATES = {
    "entry_today": ("Entry decision tonight", "badge-neutral"),
    "entry_missed": ("Entry not confirmed yet", "badge-neutral"),       # an evening scan was missed
    "stopped": ("Loss point touched (today)", "badge-bearish"),
}
LIVE_STATUSES = ("waiting", "open")


def live_tickers(state: Dict) -> List[str]:
    """Breakouts today's prices can still change (entering today, or open) -- between the open and the evening scan."""
    now = market_now()
    today = now.date()
    if (last_trading_day_on_or_before(today) != today or (now.hour, now.minute) < (9, 30)
            or (state["session"] or "") >= today.isoformat()):
        return []
    return [r["ticker"] for r in state["rows"] if r["status"] in LIVE_STATUSES]


def live_row(r: Dict, bar: TodayBar) -> Dict:
    """r with today's prices. An open one: last, result, and a provisional gain. The snapshot has no open, so whether a
    waiting one was entered, and the exit price of one that touched its loss point, wait for tonight's scan."""
    out = {**r, "last": bar.close, "live": True}
    if r["status"] == "waiting":
        out["words"], out["badge"] = LIVE_STATES[
            "entry_today" if r["date"] == previous_trading_day(market_now().date()).isoformat() else "entry_missed"]
        return out
    entry = r["entry"]
    if bar.low <= r["lfd_low"]:
        out["words"], out["badge"] = LIVE_STATES["stopped"]
        out["result_pct"] = None
        return out
    g = max([x for x in GAINS if bar.high >= entry * (1 + x / 100)] + [r["gain_touched"] or 0]) or None
    if g and g != r["gain_touched"]:
        out["words"], out["badge"] = f"+{g}% touched (today)", "badge-bullish" if g >= 5 else "badge-mild_bullish"
    out["result_pct"] = (bar.close / entry - 1) * 100
    best = max(r["best"] or -1, bar.high / entry - 1)
    out["best_pct"] = best * 100
    return out


def add_live(state: Dict) -> Dict:
    tickers = live_tickers(state)
    if not tickers:
        return {**state, "live_at": None}
    dmd.prefetch({}, intraday=tickers)
    now = market_now()
    rows = []
    for r in state["rows"]:
        bar = dmd.intraday_snapshot(r["ticker"]) if r["status"] in LIVE_STATUSES else None
        rows.append(live_row(r, bar) if bar is not None else r)
    return {**state, "rows": rows, "live_at": now.strftime("%H:%M")}
