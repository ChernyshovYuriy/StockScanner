"""The /breakouts tab: the evening follow-up (research/breakouts/follow.py) and its dashboard view. No network."""
from __future__ import annotations

import sqlite3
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


def test_nothing_is_followed_past_a_missing_session(tmp_path):
    c = db(tmp_path, [("A.TO", "2026-11-02", 95.0)])
    rows = list(QUIET)
    rows[1], rows[2], rows[8] = (94, 96, 93, 95), (100, 106, 99, 105), (100, 101, 94, 95)
    d = frame(rows)
    def run(x):
        with c:
            follow.update(c, {"XIU.TO": d, "A.TO": x}, d.index[-1].date().isoformat())
        return stored(c)
    r = run(d.drop(d.index[1]))
    assert (r["status"], r["entry"], r["g5_date"]) == ("gap", None, None)          # no substitute entry
    assert run(d)["status"] == "no_trade"                                        # the bar came
    assert run(d.drop(d.index[1]))["status"] == "no_trade"                       # a final status is not undone
    c.execute("DELETE FROM follow")
    rows[1] = (100, 101, 99, 100)
    d = frame(rows)
    r = run(d.drop(d.index[6]))
    assert (r["status"], r["entry"], r["g5_date"], r["sessions"]) == ("gap", 100, "2026-11-04", 5)
    assert (r["last"], r["last_date"]) == (d["Close"].iloc[5], d.index[5].date().isoformat())      # nothing after the hole
    assert run(d)["status"] == "stopped"


def test_what_was_confirmed_is_not_taken_back(tab, monkeypatch):
    c = db(tab, [("A.TO", "2026-11-03", 95.0)])
    d = frame([(96, 97, 95, 96), (99, 101, 98, 100), (100, 103.2, 99, 103), (103, 104, 102, 103), (103, 104, 102, 103.5), (103, 104, 94, 96)])
    def run(x, n):
        with c:
            follow.update(c, {"XIU.TO": d[:n], "A.TO": x}, d.index[n - 1].date().isoformat())
        return {k: v for k, v in stored(c, day="2026-11-03").items() if k != "updated_at"}
    was = run(d[:4], 4)
    assert (was["status"], was["last_date"], was["g3_date"]) == ("open", "2026-11-05", "2026-11-04")
    for x in (d.iloc[3:5], d[:5].drop(d.index[2]), d[:5].drop(d.index[1])):     # cut off; a hole before what is confirmed; the day itself
        assert run(x, 5) == {**was, "status": "gap"}
    monkeypatch.setattr(dash, "market_now", lambda: datetime(2026, 11, 9, 11, 0))
    monkeypatch.setattr(dash.dmd, "prefetch", lambda *a, **k: None)
    monkeypatch.setattr(dash.dmd, "intraday_snapshot", lambda t: TodayBar(low=90, close=104, high=120, source="5m"))
    r = dash.add_live(dash.build_breakouts_state())["rows"][0]
    assert (r["words"], r["note"], r.get("live")) == ("+3% touched", "confirmed through 2026-11-05; waiting for missing prices", None)
    half = d[:5].drop(d.index[3]) * [.5, .5, .5, .5, 1]
    assert (run(half, 5)["last_date"], run(half, 5)["entry"]) == ("2026-11-04", 50)            # other prices since: followed on those
    assert run(d[:5], 5)["last_date"] == "2026-11-06"                                          # it goes on when the days are there
    assert run(d, 6)["status"] == "stopped" and run(d.iloc[3:], 6)["status"] == "stopped"      # a final status stays
    c.close()


@pytest.mark.parametrize("ratio", [.5, 1.0, 2.0])
def test_a_split_is_followed_on_the_new_prices(tab, ratio):
    c = db(tab, [("A.TO", "2026-11-03", 95.0)])
    d = frame([(96, 97, 95, 96), (99, 101, 98, 100), (100, 103.2, 99, 103)])
    d[["Open", "High", "Low", "Close"]] *= ratio
    with c:
        follow.update(c, {"XIU.TO": d, "A.TO": d}, "2026-11-04")
    r = dash.build_breakouts_state()["rows"][0]
    assert r["words"] == "+3% touched" and r["result_pct"] == pytest.approx(3) and r["risk_pct"] == pytest.approx(-5)
    assert (r["entry"], r["lfd_low"], r["line"], r["target"], r["close"]) == pytest.approx([x * ratio for x in (100, 95, 95, 120, 100)])
    live_ = dash.live_row(r, TodayBar(low=96 * ratio, close=101 * ratio, high=102 * ratio, source="5m"))
    assert live_["words"] == "+3% touched" and live_["result_pct"] == pytest.approx(1)
    assert stored(c, day="2026-11-03")["stop"] == 95 * ratio and c.execute("SELECT lfd_low FROM breakouts").fetchone()[0] == 95
    c.close()


def test_missing_and_restated_prices_are_said_and_get_no_live_prices(tab, monkeypatch):
    import dashboard_app
    rows = ["GAP.TO", "ODD.TO", "SEAM.TO", "OK.TO"]
    c = db(tab, [(t, "2026-11-03", 95.0) for t in rows])
    d = frame([(96, 97, 95, 96), (99, 101, 98, 100), (100, 101, 99, 100)])
    odd = d.copy()
    odd.iloc[1, 3] = 90
    with c:
        follow.update(c, {"XIU.TO": d, "ODD.TO": odd, "SEAM.TO": d.iloc[2:], "OK.TO": d}, "2026-11-04")
    monkeypatch.setattr(dash, "market_now", lambda: datetime(2026, 11, 5, 11, 0))
    monkeypatch.setattr(dash.dmd, "prefetch", lambda *a, **k: None)
    monkeypatch.setattr(dash.dmd, "intraday_snapshot", lambda t: TodayBar(low=99, close=104, high=104, source="5m"))
    s = dash.add_live(dash.build_breakouts_state())
    got = {r["ticker"]: r for r in s["rows"]}
    assert [got[t]["status"] for t in rows] == ["gap", "restated", "gap", "open"]
    assert [bool(got[t].get("live")) for t in rows] == [False, False, False, True] and got["GAP.TO"]["result_pct"] is None
    monkeypatch.setattr("dashboard_app._deferred", lambda: False)
    html = dashboard_app.create_app().test_client().get("/breakouts").data.decode()
    assert "Entry unconfirmed" in html and "waiting for missing prices" in html and "Prices were restated" in html
    with c:
        follow.update(c, {"XIU.TO": d, **{t: d for t in rows}}, "2026-11-04")
    assert {r["status"] for r in dash.build_breakouts_state()["rows"]} == {"open"}      # back once the prices are
    c.close()


def evenings(c, d, days, ticker="A.TO"):
    """The evening scans of `days` (positions in d), each seeing the bars up to its session."""
    for i in days:
        with c:
            follow.update(c, {"XIU.TO": d[:i + 1], ticker: d[:i + 1]}, d.index[i].date().isoformat())


def stored(c, ticker="A.TO", day="2026-11-02"):
    c.row_factory = sqlite3.Row
    return dict(c.execute("SELECT * FROM follow WHERE ticker = ? AND date = ?", (ticker, day)).fetchone())


QUIET = [(99, 101, 98, 100)] + [(100, 101, 99, 100 + i / 10) for i in range(1, 16)]


@pytest.mark.parametrize("days", [range(12), [0, 1, 5, 12], [12]])          # every evening; the last one missed; none before
def test_the_evening_follow_up_reaches_its_final_result(tmp_path, days):
    c = db(tmp_path, [("A.TO", "2026-11-02", 95.0)])
    d = frame(QUIET)
    seen = []
    for i in days:
        evenings(c, d, [i])
        seen.append(stored(c)["status"])
    assert seen == ["waiting" if i == 0 else "open" if i < 11 else "done" for i in days]
    r = stored(c)
    assert (r["sessions"], r["exit"], r["exit_date"]) == (11, 101.1, d.index[11].date().isoformat())


@pytest.mark.parametrize("days", [range(12), [0, 9, 12]])
def test_the_last_two_sessions_count(tmp_path, days):
    c = db(tmp_path, [("A.TO", "2026-11-02", 95.0), ("B.TO", "2026-11-02", 95.0)])
    stop, gain = list(QUIET), list(QUIET)
    stop[10], gain[11] = (100, 101, 94, 96), (100, 104, 99, 103)
    evenings(c, frame(stop), days)
    evenings(c, frame(gain), days, "B.TO")
    a, b = stored(c), stored(c, "B.TO")
    assert (a["status"], a["exit"], a["exit_date"]) == ("stopped", 95.0, "2026-11-16")
    assert (b["status"], b["exit"], b["g3_date"]) == ("done", 103, "2026-11-17")


def test_old_unfinished_rows_are_finished_and_finished_ones_kept(tmp_path):
    names = ["OPEN.TO", "WAIT.TO", "NONE.TO", "DONE.TO", "GONE.TO"]
    c = db(tmp_path, [(t, "2026-11-02", 95.0) for t in names])
    c.executescript(follow.SCHEMA)
    for t, status in (("OPEN.TO", "open"), ("WAIT.TO", "waiting"), ("DONE.TO", "stopped"), ("GONE.TO", "open")):
        c.execute("INSERT INTO follow (ticker, date, status, exit, updated_at) VALUES (?, '2026-11-02', ?, 1, 'before')", (t, status))
    kept = stored(c, "DONE.TO")
    d = frame(QUIET)
    with c:
        n = follow.update(c, {"XIU.TO": d, **{t: d for t in names[:4]}}, d.index[-1].date().isoformat())
    assert n == 4 and [stored(c, t)["status"] for t in names] == ["done", "done", "done", "stopped", "gap"]
    assert stored(c, "GONE.TO")["exit"] == 1                                     # what was stored is kept
    assert stored(c, "DONE.TO") == kept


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
        assert follow.update(c, bars, "2026-11-04") == 3                    # OLD.TO has no bars: marked so
    c.close()
    s = dash.build_breakouts_state()
    rows = {r["ticker"]: r for r in s["rows"]}
    assert set(rows) == {"A.TO", "B.TO"}                                         # older than 12 sessions: not shown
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
    assert r["words"] == "Loss point touched (today)" and r["result_pct"] is None              # it may have gapped under
    waiting = dash.describe({**base, "status": "waiting", "entry": None, "g3_date": None})
    for day, words in ((3, "Entry decision tonight"), (4, "Entry not confirmed yet")):             # the entry session; a scan was missed
        monkeypatch.setattr(dash, "market_now", lambda: datetime(2026, 11, day, 11, 0))
        for low in (99, 90):
            r = dash.live_row(waiting, TodayBar(low=low, close=101, high=112, source="5m"))
            assert (r["words"], r["result_pct"], r["best_pct"], r["last"]) == (words, None, waiting["best_pct"], 101)


def test_live_prices_touch_only_waiting_and_open_rows(monkeypatch):
    base = {"ticker": "A.TO", "close": 100, "lfd_low": 95.0, "rising": 1}
    rows = [dash.describe({**base, "date": "2026-11-05", "status": "open", "entry": 100.0, "last": 101.0}),
            dash.describe({**base, "date": "2026-10-28", "status": "stopped", "entry": 100.0, "exit": 95.0, "last": 97.0}),
            dash.describe({**base, "date": "2026-10-27", "status": "no_trade", "entry": 94.0, "last": 97.0}),
            dash.describe({**base, "date": "2026-10-26"})]
    monkeypatch.setattr(dash, "market_now", lambda: datetime(2026, 11, 9, 11, 0))
    monkeypatch.setattr(dash.dmd, "prefetch", lambda *a, **k: None)
    monkeypatch.setattr(dash.dmd, "intraday_snapshot", lambda t: TodayBar(low=99, close=104, high=104, source="5m"))
    got = dash.add_live({"session": "2026-11-06", "rows": rows})["rows"]
    assert got[0]["live"] and got[0]["result_pct"] == pytest.approx(4)
    assert got[1:] == rows[1:]


def test_the_final_result_is_shown_for_one_evening(tab, monkeypatch):
    d = frame(QUIET)
    c = db(tab, [("A.TO", "2026-11-02", 95.0)], session="2026-11-17")
    evenings(c, d, range(12))
    r = dash.build_breakouts_state()["rows"][0]
    assert r["words"] == "10 sessions over" and r["result_pct"] == pytest.approx(1.1)
    gain = list(QUIET)
    gain[4] = (100, 104, 99, 103)
    evenings(c, frame(gain), range(12))
    r = dash.build_breakouts_state()["rows"][0]                                  # a gain touched keeps its badge, with the final result
    assert r["words"] == "+3% touched" and r["result_pct"] == pytest.approx(1.1)
    with c:
        c.execute("INSERT INTO runs VALUES ('2026-11-18', 'x', 100)")
    c.close()
    assert dash.build_breakouts_state()["rows"] == []


def test_the_page_renders_without_a_follow_table(tab, monkeypatch):
    import dashboard_app
    db(tab, [("A.TO", "2026-11-04", 95.0)]).close()
    monkeypatch.setattr("dashboard_app._deferred", lambda: False)
    page = dashboard_app.create_app().test_client().get("/breakouts")
    assert page.status_code == 200 and "Not followed yet" in page.data.decode() and "strongest trait" in page.data.decode()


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


def test_a_row_with_missing_prices_says_what_was_confirmed(tab, monkeypatch):
    names = ["CUT.TO", "HIT.TO", "GONE.TO", "DAY.TO", "NEW.TO", "ENTRY.TO"]
    c = db(tab, [(t, "2026-11-03", 95.0) for t in names])
    d = frame([(96, 97, 95, 96), (99, 101, 98, 100), (100, 101, 99, 100), (100, 104, 99, 102), (102, 103, 99, 101)])
    first = d[:4]
    with c:                                                              # an evening with all prices, then one without some
        follow.update(c, {"XIU.TO": first, **{t: first for t in names if t not in ("NEW.TO", "ENTRY.TO")}}, "2026-11-05")
        follow.update(c, {"XIU.TO": d, "CUT.TO": d.drop(d.index[3]), "HIT.TO": d[:4], "DAY.TO": d.drop(d.index[1]), "ENTRY.TO": d.drop(d.index[2])}, "2026-11-06")
    monkeypatch.setattr(dash, "market_now", lambda: datetime(2026, 11, 9, 11, 0))
    s = dash.build_breakouts_state()
    assert dash.live_tickers(s) == []                                    # no live prices over a missing day
    got = {r["ticker"]: (r["status"], r["words"], r["note"], r["result_pct"]) for r in s["rows"]}
    wait = "waiting for missing prices"
    assert got == {"CUT.TO": ("gap", "+3% touched", f"confirmed through 2026-11-05; {wait}", None),       # confirmed the evening before
                   "HIT.TO": ("gap", "+3% touched", f"confirmed through 2026-11-05; {wait}", None),
                   "GONE.TO": ("gap", "+3% touched", f"confirmed through 2026-11-05; {wait}", None),      # the whole name was missing
                   "DAY.TO": ("gap", "+3% touched", f"confirmed through 2026-11-05; {wait}", None),       # its breakout day was
                   "NEW.TO": ("gap", "Entry unconfirmed", wait, None),
                   "ENTRY.TO": ("gap", "Entry unconfirmed", f"confirmed through 2026-11-03; {wait}", None)}
    c.close()
