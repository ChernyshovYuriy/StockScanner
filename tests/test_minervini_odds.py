"""Odds for Minervini setups (research/minervini/odds.py) and where they are shown. No network, no real database."""
from __future__ import annotations

import sqlite3

import numpy as np
import pandas as pd
import pytest

import minervini_dashboard_data as dash
from research.minervini import odds, record
from tests.test_minervini_scan import Mail, clock, go, leader, market, offline_sectors, put  # noqa: F401 (autouse fixtures)


# ── Counting an outcome ──────────────────────────────────────────────────────

def test_first_touch_counts_the_fill_session_and_the_next_h():
    hi, lo = np.array([101, 102, 103, 106]), np.array([99, 99, 99, 99])
    assert odds.first_touch(hi, lo, 100, 95, .05, 3) == 1                 # the 4th bar is session 3 after the fill
    assert odds.first_touch(hi, lo, 100, 95, .05, 2) == 0                 # not within 2: known once 3 bars are there
    assert odds.first_touch(hi[:2], lo[:2], 100, 95, .05, 2) is None       # not known yet
    assert odds.first_touch(np.array([106]), np.array([99]), 100, 95, .05, 5) == 1   # decided before the window is over


def test_a_bar_touching_both_counts_as_the_loss_point():
    assert odds.first_touch(np.array([110]), np.array([94]), 100, 95, .05, 5) == 0
    assert odds.first_touch(np.array([101, 110]), np.array([96, 99]), 100, 95, .05, 5) == 1
    assert odds.first_touch(np.array([101, 110]), np.array([95, 99]), 100, 95, .05, 5) == 0   # touching the loss point is enough


def test_touches_gives_every_outcome():
    t = odds.touches([101, 103.5, 99], [99, 99, 97], 100, 95)
    assert set(t) == {odds.key(g, h) for g, h in odds.OUTCOMES}
    assert t["g2_h5"] == 1 and t["g3_h5"] == 1 and t["g5_h5"] is None and t["g10_h10"] is None


# ── Choosing a feature and fitting ───────────────────────────────────────────

def history(n_per_year=60, seed=1, signal=True):
    """Fake evidence: volatile names reach the gain far more often (when `signal`); market trend is noise."""
    rng = np.random.default_rng(seed)
    rows = []
    for y in range(2011, 2027):
        for _ in range(n_per_year):
            atr = rng.uniform(.01, .06)
            p = (.15 + 10 * (atr - .01)) if signal else .4
            rows.append({"year": y, "atr20": atr, "market": int(rng.random() < .5), "sector": rng.choice(["Energy", "Materials"]),
                         "fill_session": int(rng.integers(1, 6)), "g5_h5": float(rng.random() < p)})
    return pd.DataFrame(rows)


def test_a_feature_that_helps_out_of_sample_is_chosen():
    wf = odds.walk_forward(history(), "g5_h5")
    assert odds.choose(wf) == "volatility"
    assert wf["features"]["volatility"]["years_better"] >= 8


def test_no_feature_when_none_helps():
    assert odds.choose(odds.walk_forward(history(signal=False, n_per_year=40), "g5_h5")) is None


def test_fit_groups_rates_ranges_and_peers():
    s = history()
    peers = s.assign(g5_h5=0.0)
    m = odds.fit(s, peers, "g5_h5", "volatility")
    assert set(m["groups"]) == {"low", "middle", "high"}
    g = m["groups"]
    assert g["low"]["p"] < g["middle"]["p"] < g["high"]["p"]
    for st in g.values():
        assert st["lo"] <= st["raw"] <= st["hi"] and st["peer_p"] == 0.0
        assert min(st["raw"], m["all"]["p"]) <= st["p"] <= max(st["raw"], m["all"]["p"])     # shrunk toward the plain rate
        assert st["p"] == pytest.approx((st["hits"] + odds.SHRINK * m["all"]["p"]) / (st["n"] + odds.SHRINK)) != st["raw"]
    assert m["all"]["n"] == len(s)


def test_odds_for_uses_the_group_or_the_plain_rate():
    m = {"built_at": "x", "outcomes": {"g5_h5": odds.fit(history(), history(), "g5_h5", "volatility")}}
    lo, hi = m["outcomes"]["g5_h5"]["spec"]["edges"]
    assert odds.odds_for(m, {"atr20": hi + .01})["g5_h5"]["group"] == "high"
    unknown = odds.odds_for(m, {"atr20": None})["g5_h5"]
    assert unknown["group"] == "all" and unknown["p"] == m["outcomes"]["g5_h5"]["all"]["p"]


def test_wilson_and_calibration():
    lo, hi = odds.wilson(50, 100)
    assert lo < .5 < hi and hi - lo == pytest.approx(.164, abs=.005)
    assert odds.wilson(0, 0) == (None, None)
    cal = odds.calibration([(i / 100, float(i % 2)) for i in range(100)])
    assert len(cal) == 5 and sum(c["n"] for c in cal) == 100 and cal[0]["predicted"] < cal[-1]["predicted"]


# ── The forward record ───────────────────────────────────────────────────────

def model():
    out = {}
    for g, h in odds.OUTCOMES:
        out[odds.key(g, h)] = {"gain": g, "window": h, "feature": None, "spec": {}, "groups": {},
                               "all": {"n": 100, "p": .5 - g, "lo": .4 - g, "hi": .6 - g, "peer_p": .3}}
    return {"built_at": "2026-12-06T00:00:00", "outcomes": out}


def live_db(tmp_path, monkeypatch):
    monkeypatch.setattr(odds, "load_model", lambda path=None: model())
    put(tmp_path, market(**{"A.TO": leader()}))
    go(tmp_path, Mail())
    c = sqlite3.connect(tmp_path / "m.db")
    return c


def test_the_scan_issues_odds_once_and_never_changes_them(tmp_path, clock, monkeypatch):
    c = live_db(tmp_path, monkeypatch)
    rows = c.execute("SELECT outcome, p, issued, result FROM odds WHERE ticker = 'A.TO'").fetchall()
    assert len(rows) == len(odds.OUTCOMES) and all(r[3] is None for r in rows)
    assert dict((r[0], r[1]) for r in rows)["g5_h5"] == pytest.approx(.45)
    m2 = model()
    m2["outcomes"]["g5_h5"]["all"]["p"] = .99
    assert odds.issue_live(c, m2) == 0                                       # already issued: left alone
    assert c.execute("SELECT p FROM odds WHERE outcome = 'g5_h5'").fetchone()[0] == pytest.approx(.45)
    c.close()


def test_scoring_waits_for_a_fill_then_scores_known_outcomes(tmp_path, clock, monkeypatch):
    c = live_db(tmp_path, monkeypatch)
    assert odds.score_live(c) == 0                                          # still waiting for the entry
    signal = c.execute("SELECT signal FROM setups").fetchone()[0]
    with c:
        c.execute("UPDATE setups SET state = 'bought', fill_date = '2030-01-02', fill_price = 100, stop = 95")
        c.executemany("INSERT OR REPLACE INTO bars VALUES ('A.TO', ?, 100, ?, ?, 100, 1)",
                      [("2030-01-02", 101, 99), ("2030-01-03", 103.5, 99)])
    with c:
        n = odds.score_live(c)
    got = dict(c.execute("SELECT outcome, result FROM odds").fetchall())
    assert n == 4 and got["g2_h5"] == got["g3_h5"] == got["g2_h10"] == got["g3_h10"] == 1 and got["g5_h5"] is None
    fw = odds.forward_record(c)
    assert {(r["outcome"], r["n"], r["happened"]) for r in fw} == {(k, 1, 1.0) for k in ("g2_h5", "g3_h5", "g2_h10", "g3_h10")}
    with c:
        c.execute("UPDATE setups SET state = 'expired'")
        c.execute("UPDATE odds SET result = NULL")
        odds.score_live(c)
    assert {r[0] for r in c.execute("SELECT result FROM odds")} == {-1}      # never bought: not counted in the record
    assert odds.forward_record(c) == []
    assert signal
    c.close()


def test_odds_given_after_the_entry_are_late_and_left_out_of_the_record(tmp_path, clock, monkeypatch):
    c = live_db(tmp_path, monkeypatch)
    with c:
        c.execute("DELETE FROM odds")
        c.execute("UPDATE setups SET state = 'bought', fill_date = '2030-01-02', fill_price = 100, stop = 95")
        c.execute("INSERT OR REPLACE INTO bars VALUES ('A.TO', '2030-01-02', 100, 103.5, 99, 100, 1)")
        assert odds.issue_live(c, model()) == 1
        odds.score_live(c)
    assert {r[0] for r in c.execute("SELECT late FROM odds")} == {1}
    assert c.execute("SELECT COUNT(*) FROM odds WHERE result = 1").fetchone()[0] > 0
    assert odds.forward_record(c) == [] and dash.forward_record(c) == []
    c.close()


def test_the_email_carries_the_odds(tmp_path, clock, monkeypatch):
    monkeypatch.setattr(odds, "load_model", lambda path=None: model())
    put(tmp_path, market(**{"A.TO": leader()}))
    mail = Mail()
    go(tmp_path, mail)
    body = mail.sent[0][1]
    assert "ODDS" in body and "entry +  5 sessions: +2% 48% (30%)" in body and "+10% 40% (30%)" in body
    assert "100 past setups" in body


def test_no_model_no_odds_and_the_scan_still_emails(tmp_path, clock, monkeypatch):
    monkeypatch.setattr(odds, "load_model", lambda path=None: None)
    put(tmp_path, market(**{"A.TO": leader()}))
    mail = Mail()
    go(tmp_path, mail)
    assert mail.sent and "ODDS" not in mail.sent[0][1]


# ── The tab ──────────────────────────────────────────────────────────────────

def test_the_tab_shows_each_setups_odds_and_the_evidence(tmp_path, clock, monkeypatch):
    live_db(tmp_path, monkeypatch).close()
    monkeypatch.setattr(dash, "MINERVINI_DB_PATH", tmp_path / "m.db")
    s = dash.build_minervini_state()
    r = s["rows"][0]
    assert [g for g, *_ in r["odds"]["cells"][5]] == [2, 3, 5, 10]
    g5 = [c for c in r["odds"]["cells"][5] if c[0] == 5][0]
    assert g5[1] == pytest.approx(.45) and "100 past setups" in g5[3] and "similar stocks the same day 30%" in g5[3]
    info = s["odds_info"]
    assert info is not None and len(info["rows"]) == len(odds.OUTCOMES) and info["forward"] == []


def test_the_page_renders_odds(monkeypatch):
    import dashboard_app
    from minervini_dashboard_data import describe
    base = {"ticker": "ACO-X.TO", "signal": "2026-11-24", "expires": "2026-12-01", "pivot": 90.01, "stop": 86.45,
            "target": 108.01, "last": 87.9, "rank": 0.95, "rest": 9, "state": "waiting", "state_date": None, "entry": None}
    o = {(round(g * 100), h): {"gain": g, "window": h, "p": .41, "lo": .38, "hi": .45, "n": 683, "peer_p": .34,
                               "feature": "volatility", "grp": "high"} for g, h in odds.OUTCOMES}
    row = {**describe(base), "odds": dash.odds_cells(o)}
    info = {"rows": [{"gain": 5, "window": 5, "p": .253, "n": 2050, "peer_p": .192, "feature": "volatility", "calibration": "10%→12%"}],
            "built_at": "2026-12-06", "forward": [{"gain": 5, "window": 5, "n": 3, "predicted": .4, "happened": 1 / 3}]}
    monkeypatch.setattr("dashboard_app.build_minervini_state", lambda: {"rows": [row], "session": "2026-11-25", "odds_info": info})
    monkeypatch.setattr("dashboard_app._deferred", lambda: False)
    client = dashboard_app.create_app().test_client()
    html = client.get("/minervini").data.decode()
    assert "Odds, 5 sessions" in html and ">41<" in html
    assert "683 past setups of high volatility" in html and "similar stocks the same day 34%" in html
    assert "How the odds are made" in html and "25%" in html and "19%" in html and "said 40%, happened 33% (n=3)" in html

