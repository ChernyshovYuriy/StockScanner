"""Odds for emailed breakouts (research/breakouts/odds.py) and their place in the evening scan. No network."""
from __future__ import annotations

import sqlite3

import numpy as np
import pandas as pd
import pytest

from research.breakouts import follow, live
from research.breakouts import odds as bodds
from research.breakouts.features import stock_features
from research.minervini import odds as mo
from tests.test_breakouts_live import offline_odds  # noqa: F401 (autouse fixture)


def model():
    out = {}
    for g, h in mo.OUTCOMES:
        out[mo.key(g, h)] = {"gain": g, "window": h, "feature": None, "spec": {}, "groups": {},
                             "all": {"n": 6000, "p": .5 - g, "lo": .45 - g, "hi": .55 - g, "peer_p": .3}}
    return {"built_at": "2026-12-06T00:00:00", "outcomes": out}


def frame(o, h, l, c, start="2026-11-02"):
    idx = pd.bdate_range(start, periods=len(o))
    return pd.DataFrame({"Open": o, "High": h, "Low": l, "Close": c, "Volume": 1e6}, index=idx)


def test_outcome_enters_at_the_open_and_counts_its_session():
    o, h, l = np.array([100., 101, 103]), np.array([101., 106, 104]), np.array([99., 100, 101])
    out = bodds.outcome(o, h, l, 1, stop=97.0)
    assert out["entry"] == 101 and out["risk"] == pytest.approx(4 / 101)
    assert out["g3_h5"] == 1 and out["g5_h5"] is None                       # 106 < 101 x 1.05 = 106.05: not known yet
    assert bodds.outcome(o, h, l, 1, stop=101.0) is None                      # open at the loss point: no trade
    assert bodds.outcome(o, h, l, 3, stop=90.0) is None                       # no entry bar yet
    peer = bodds.outcome(o, h, l, 1, stop_pct=0.01)                           # loss point 99.99: the low of 100 holds
    assert peer["g2_h5"] == 1
    assert bodds.outcome(o, h, l, 1, stop_pct=0.005)["g2_h5"] == 0            # loss point 100.495: touched by that bar


def test_atr_is_the_live_emails_daily_range():
    rng = np.random.default_rng(3)
    c = 50 * np.exp(np.cumsum(rng.normal(0, .02, 80)))
    h, l = c * (1 + rng.uniform(0, .03, 80)), c * (1 - rng.uniform(0, .03, 80))
    d = frame(c, h, l, c)
    for t in (30, 79):
        live_atr = stock_features(d, t, c[t], t - 10, l.min(), c[t] * 1.2, l[t])["atr"]
        assert bodds.atr_before(h, l, c, t) == pytest.approx(live_atr)


def test_xiu_trend_needs_a_rising_average_and_the_price_above():
    up = pd.Series(np.linspace(10, 30, 300))
    assert bool(bodds.xiu_trend(up).iloc[-1]) and not bodds.xiu_trend(up).iloc[:220].any()
    assert not bool(bodds.xiu_trend(up[::-1].reset_index(drop=True)).iloc[-1])


# ── Live ─────────────────────────────────────────────────────────────────────

def db(tmp_path, *rows):
    c = live.connect(tmp_path / "b.db")
    with c:
        for t, day, stop in rows:
            c.execute("INSERT INTO breakouts (ticker, date, rising, close, line, confirm, tests, bars, depth, lfd_low, target, vol_x, "
                      "day_ret, atr, found_at) VALUES (?, ?, 1, 100, 95, 97.85, 2, 100, .2, ?, 120, 2, .04, .02, 'x')", (t, day, stop))
    return c


def xiu():
    return frame(*(np.linspace(20, 40, 400),) * 4, start="2025-06-02")


def test_issue_once_with_late_marks(tmp_path):
    c = db(tmp_path, ("A.TO", "2026-11-25", 96.0), ("B.TO", "2026-11-24", 96.0))
    with c:
        assert bodds.issue(c, "2026-11-25", xiu(), model()) == 2
    late = dict(c.execute("SELECT DISTINCT ticker, late FROM odds").fetchall())
    assert late == {"A.TO": 0, "B.TO": 1}                                    # found after a missed scan: late
    m2 = model()
    m2["outcomes"]["g5_h5"]["all"]["p"] = .99
    with c:
        assert bodds.issue(c, "2026-11-26", xiu(), m2) == 0                  # never re-issued
    assert c.execute("SELECT p FROM odds WHERE ticker = 'A.TO' AND outcome = 'g5_h5'").fetchone()[0] == pytest.approx(.45)
    c.close()


def test_score_from_the_evenings_bars(tmp_path):
    c = db(tmp_path, ("A.TO", "2026-11-02", 96.0), ("B.TO", "2026-11-02", 96.0), ("C.TO", "2026-11-02", 96.0))
    with c:
        bodds.issue(c, "2026-11-02", xiu(), model())
    bars = {"A.TO": frame([99, 100, 102], [100, 103.5, 104], [98, 99, 101], [99, 102, 103]),       # entry at the open after the breakout day: 100
            "B.TO": frame([99, 95, 96], [100, 97, 98], [98, 94, 95], [99, 96, 97]),                 # opened under the loss point
            "C.TO": frame([99, 100], [100, 101], [98, 95.5], [99, 96]),                               # loss point touched
            "XIU.TO": frame(*([[1, 1, 1]] * 4))}
    bars = {t: d.set_axis(pd.bdate_range("2026-11-02", periods=len(d))) for t, d in bars.items()}
    for d in bars.values():
        d.iloc[0, d.columns.get_loc("Close")] = 100                                                    # the stored close
    with c:
        bodds.score(c, bars)
    got = {(t, o): r for t, o, r in c.execute("SELECT ticker, outcome, result FROM odds")}
    assert got[("A.TO", "g3_h5")] == 1 and got[("A.TO", "g5_h5")] is None
    assert {got[("B.TO", mo.key(g, h))] for g, h in mo.OUTCOMES} == {-1}
    assert {got[("C.TO", mo.key(g, h))] for g, h in mo.OUTCOMES} == {0}
    fw = {r["outcome"]: (r["n"], r["happened"]) for r in mo.forward_record(c)}
    assert fw["g2_h5"] == (2, .5) and "g5_h5" in fw and fw["g5_h5"] == (1, 0.0)
    c.close()


def results(c):
    return {o: r for o, r in c.execute("SELECT outcome, result FROM odds")}


@pytest.fixture
def scored(tmp_path):
    """Score a breakout of 2026-11-02 (close 100, loss point 95) entered at 100: +3% on session 4 after it, 95 touched on session 8."""
    rows = [(99, 101, 95, 100)] + [(100, 101, 99, 100)] * 12
    rows[4], rows[8] = (100, 103.5, 99, 100), (100, 101, 94, 96)
    d = frame(*zip(*rows), start="2026-10-30").set_axis(pd.bdate_range("2026-11-02", periods=13))
    d = pd.concat([pd.DataFrame({"Open": 96, "High": 97, "Low": [95.0], "Close": 96, "Volume": 1e6}, index=[pd.Timestamp("2026-10-30")]), d])
    c = db(tmp_path, ("A.TO", "2026-11-02", 95.0))
    with c:
        bodds.issue(c, "2026-11-02", xiu(), model())

    def go(bars, known=None):
        with c:
            bodds.score(c, {"XIU.TO": d, "A.TO": bars}, known)
        return results(c)
    yield c, d, go
    c.close()


def test_nothing_is_scored_past_a_missing_session(scored):
    _, d, go = scored
    day = d.index[1:]                                                        # day[0]: the breakout's
    assert set(go(d.drop(day[1])).values()) == {None}                         # no substitute entry
    got = go(d.drop(day[6]))                                                  # a hole between the gain and the loss point
    assert got["g3_h5"] == 1 and got["g3_h10"] == 1 and got["g5_h10"] is None and got["g5_h5"] is None
    got = go(d)
    assert got["g5_h5"] == 0 and got["g5_h10"] == 0 and got["g3_h10"] == 1


def test_a_session_nobody_has_is_waited_for_however_long(scored):
    _, d, go = scored
    entry = d.index[2]
    known = live.known_sessions(d.index.drop(entry), pd.Timestamp("2026-11-02").date(), d.index[-1].date())
    assert entry in known and set(go(d.drop(entry), known).values()) == {None}
    assert go(d, known)["g3_h5"] == 1


@pytest.mark.parametrize("ratio", [.5, 2.0])
def test_a_split_scores_as_without_it(scored, ratio):
    _, d, go = scored
    split = d.astype(float)
    split[["Open", "High", "Low", "Close"]] *= ratio
    got = go(split)
    assert (got["g2_h5"], got["g3_h5"], got["g5_h5"], got["g5_h10"]) == (1, 1, 0, 0)


def test_a_change_no_split_explains_is_not_scored(scored):
    _, d, go = scored
    odd = d.astype(float)
    odd.loc["2026-11-02", "Close"] = 97                                       # the close alone was changed
    assert set(go(odd).values()) == {None}
    odd.loc["2026-11-02", "Close"] = 100.3                                    # a small correction
    assert go(odd)["g3_h5"] == 1


def test_a_matching_low_by_chance_passes_as_a_split(scored):
    """The limit of the check, written down: one bar's low that happens to fit is enough."""
    _, d, _ = scored
    odd = d.astype(float)
    odd.loc["2026-11-02", "Close"], odd.loc["2026-10-30", "Low"] = 97, 95 * .97
    assert follow.basis(odd, "2026-11-02", 100, 95.0, 100) == pytest.approx(.97)


def test_a_broken_odds_table_is_not_taken_for_no_work(tmp_path):
    c = db(tmp_path, ("A.TO", "2026-11-25", 96.0))
    assert bodds.score(c, {"XIU.TO": xiu()}) == 0                             # no table yet
    c.execute("CREATE TABLE odds (ticker TEXT)")
    with pytest.raises(sqlite3.OperationalError):
        bodds.score(c, {"XIU.TO": xiu()})
    c.close()


def test_the_email_carries_the_odds(tmp_path):
    c = db(tmp_path, ("A.TO", "2026-11-25", 96.0))
    with c:
        bodds.issue(c, "2026-11-25", xiu(), model())
    rows = live.unsent(c)
    _, body = live.message(rows, pd.Timestamp("2026-11-25").date(), mo.read(c))
    assert "ODDS         bought at the next open, the gain is reached before the loss point (6,000 past breakouts;" in body
    assert "within  5 sessions: +2% 48% (30%)" in body
    _, plain = live.message(rows, pd.Timestamp("2026-11-25").date())
    assert "ODDS" not in plain
    c.close()


def test_no_model_issues_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(mo, "load_model", lambda path=None: None)
    c = db(tmp_path, ("A.TO", "2026-11-25", 96.0))
    with c:
        assert bodds.issue(c, "2026-11-25", xiu()) == 0
    c.close()
