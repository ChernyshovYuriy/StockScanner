"""The /breakouts tab: the evening follow-up (research/breakouts/follow.py) and its dashboard view. No network."""
from __future__ import annotations

from datetime import datetime

import numpy as np
import pandas as pd
import pytest

import breakouts_dashboard_data as dash
from market_data import TodayBar
from research.breakouts import follow, live
from research.breakouts import odds as bodds
from tests.test_breakouts_live import clock, offline_odds  # noqa: F401 (autouse fixtures)
from tests.test_breakouts_odds import model, xiu


def frame(rows, start="2026-11-02"):
    o, h, l, c = zip(*rows)
    return pd.DataFrame({"Open": o, "High": h, "Low": l, "Close": c, "Volume": 1e6}, index=pd.bdate_range(start, periods=len(rows)))


# ── Following the published trade ────────────────────────────────────────────

def test_waiting_until_the_next_open():
    d = frame([(99, 101, 98, 100)])
    r = follow.track(d, "2026-11-02", 95.0)
    assert r["status"] == "waiting" and r["entry"] is None and r["last"] == 100


def test_open_with_gains_touched_and_best():
    d = frame([(99, 101, 98, 100), (100, 103.2, 99, 103), (103, 105.5, 102, 104)])
    r = follow.track(d, "2026-11-02", 95.0)
    assert (r["status"], r["entry"], r["entry_date"]) == ("open", 100, "2026-11-03")
    assert (r["g3_date"], r["g5_date"], r["g10_date"]) == ("2026-11-03", "2026-11-04", None)
    assert r["best"] == pytest.approx(.055) and r["sessions"] == 2 and r["last"] == 104


def test_stopped_at_the_loss_point_or_the_gap():
    d = frame([(99, 101, 98, 100), (100, 101, 96, 97), (94, 95, 93, 94)])
    r = follow.track(d, "2026-11-02", 95.0)
    assert (r["status"], r["exit_date"], r["exit"]) == ("stopped", "2026-11-04", 94)    # gapped under: the open
    d = frame([(99, 101, 98, 100), (100, 106, 95, 97)])
    r = follow.track(d, "2026-11-02", 95.0)
    assert (r["status"], r["exit"], r["g5_date"]) == ("stopped", 95.0, None)           # both in one bar: the loss point


def test_no_trade_when_it_opens_under_the_loss_point():
    r = follow.track(frame([(99, 101, 98, 100), (94, 96, 93, 95)]), "2026-11-02", 95.0)
    assert r["status"] == "no_trade" and r["entry"] == 94


def test_done_after_the_window():
    rows = [(99, 101, 98, 100)] + [(100, 101, 99, 100.5)] * (follow.WINDOW + 3)
    r = follow.track(frame(rows), "2026-11-02", 95.0)
    assert r["status"] == "done" and r["sessions"] == follow.WINDOW + 1 and r["exit"] == 100.5
    assert r["exit_date"] == frame(rows).index[1 + follow.WINDOW].date().isoformat()


# ── The tab's data ───────────────────────────────────────────────────────────

def db(tmp_path, rows, session="2026-11-04"):
    c = live.connect(tmp_path / "b.db")
    with c:
        for t, day, stop in rows:
            c.execute("INSERT INTO breakouts (ticker, date, rising, close, line, confirm, tests, bars, depth, lfd_low, target, vol_x, "
                      "day_ret, atr, found_at) VALUES (?, ?, 1, 100, 95, 97.85, 2, 100, .2, ?, 120, 2, .04, .02, 'x')", (t, day, stop))
        c.execute("INSERT INTO runs VALUES (?, 'x', 100)", (session,))
    return c


@pytest.fixture
def tab(tmp_path, monkeypatch):
    monkeypatch.setattr(dash, "DB_PATH", tmp_path / "b.db")
    monkeypatch.setattr(dash, "market_now", lambda: datetime(2026, 11, 4, 20, 0))
    return tmp_path


def test_the_tab_shows_followed_breakouts_with_odds(tab):
    c = db(tab, [("A.TO", "2026-11-02", 95.0), ("B.TO", "2026-11-03", 95.0), ("OLD.TO", "2026-10-01", 95.0)])
    bars = {"XIU.TO": xiu(), "A.TO": frame([(99, 101, 98, 100), (100, 103.2, 99, 103), (103, 104, 102, 103.5)]),
            "B.TO": frame([(99, 101, 98, 100), (99, 101, 98, 100)], start="2026-11-03")}
    with c:
        bodds.issue(c, "2026-11-04", bars["XIU.TO"], model())
        assert follow.update(c, bars, "2026-11-04") == 2
    c.close()
    s = dash.build_breakouts_state()
    rows = {r["ticker"]: r for r in s["rows"]}
    assert set(rows) == {"A.TO", "B.TO"}                                         # older than 10 sessions: not shown
    a = rows["A.TO"]
    assert a["words"] == "+3% touched" and a["result_pct"] == pytest.approx(3.5) and a["best_pct"] == pytest.approx(4.0)
    assert a["odds"]["cells"][5][0][3].endswith("6,000 past breakouts; similar stocks the same day 30%")
    assert rows["B.TO"]["entry"] == 99 and rows["B.TO"]["words"] == "Open"
    assert s["odds_info"] is not None


def test_an_old_database_without_follow_still_renders(tab):
    db(tab, [("A.TO", "2026-11-04", 95.0)]).close()
    r = dash.build_breakouts_state()["rows"][0]
    assert r["words"] == "Not followed yet" and r["odds"] is None and r["result_pct"] is None


def test_live_prices_update_open_and_entering_breakouts(monkeypatch):
    base = {"ticker": "A.TO", "date": "2026-11-02", "close": 100, "lfd_low": 95.0, "best": .03, "rising": 1,
            "g3_date": "2026-11-03", "g5_date": None, "g10_date": None}
    open_row = dash.describe({**base, "status": "open", "entry": 100.0, "last": 103.0})
    r = dash.live_row(open_row, TodayBar(low=101, close=104, high=105.5, source="5m"))
    assert r["words"] == "+5% touched (today)" and r["result_pct"] == pytest.approx(4) and r["best_pct"] == pytest.approx(5.5)
    r = dash.live_row(open_row, TodayBar(low=94, close=96, high=101, source="5m"))
    assert r["words"] == "Loss point hit (today)" and r["result_pct"] == pytest.approx(-5)
    waiting = dash.describe({**base, "status": "waiting", "entry": None, "g3_date": None})
    r = dash.live_row(waiting, TodayBar(low=99, close=101, high=102, source="5m"))
    assert r["words"] == "Entered at today's open" and r["result_pct"] is None and r["last"] == 101


def test_live_tickers_only_during_the_session_before_the_scan(monkeypatch):
    state = {"session": "2026-11-03", "rows": [{"ticker": "A.TO", "status": "open"}, {"ticker": "B.TO", "status": "stopped"},
                                               {"ticker": "C.TO", "status": "waiting"}]}
    monkeypatch.setattr(dash, "market_now", lambda: datetime(2026, 11, 4, 11, 0))
    assert dash.live_tickers(state) == ["A.TO", "C.TO"]
    monkeypatch.setattr(dash, "market_now", lambda: datetime(2026, 11, 4, 9, 0))
    assert dash.live_tickers(state) == []
    assert dash.live_tickers({**state, "session": "2026-11-04"}) == []


def test_the_page_renders(monkeypatch):
    import dashboard_app
    base = {"ticker": "ARE.TO", "date": "2026-12-03", "close": 30.5, "line": 29.4, "lfd_low": 28.0, "target": 35.0, "vol_x": 2.4,
            "rising": 1, "status": "open", "entry": 30.6, "last": 31.9, "best": .055, "g3_date": "2026-12-04", "g5_date": "2026-12-04",
            "g10_date": None, "exit_date": None}
    row = dash.describe(base)
    o = {(round(g * 100), h): {"gain": g, "window": h, "p": .46, "lo": .44, "hi": .48, "n": 2283, "peer_p": .42,
                               "feature": "volatility", "grp": "high"} for g, h in bodds.mo.OUTCOMES}
    row["odds"] = dash.odds_cells(o, noun="breakouts")
    monkeypatch.setattr("dashboard_app.build_breakouts_state", lambda: {"rows": [row], "session": "2026-12-04", "odds_info": None})
    monkeypatch.setattr("dashboard_app._deferred", lambda: False)
    monkeypatch.setattr(dash, "market_now", lambda: datetime(2026, 12, 6, 12, 0))
    html = dashboard_app.create_app().test_client().get("/breakouts").data.decode()
    assert "ARE.TO" in html and "+5% touched" in html and "30.60" in html and "28.00 (-8.5%)" in html and "+4.2%" in html
    assert "2,283 past breakouts of high volatility" in html and ">46<" in html and 'href="/breakouts"' in html


def test_the_evening_scan_follows_and_gives_odds(tmp_path):
    import sqlite3
    from tests.test_breakouts_live import Mail, Yahoo, bars, breakout, go
    assert go(tmp_path, Yahoo({"A.TO": bars(breakout())}), Mail()) == 0
    c = sqlite3.connect(tmp_path / "b.db")
    assert c.execute("SELECT ticker, date, status FROM follow").fetchall() == [("A.TO", "2026-11-25", "waiting")]
    assert c.execute("SELECT COUNT(*), SUM(late) FROM odds").fetchone() == (len(bodds.mo.OUTCOMES), 0)
    c.close()
