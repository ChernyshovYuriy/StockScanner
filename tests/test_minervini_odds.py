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


def session(c, day, bar=(100, 101, 99)):
    """A market session, with the name's bar unless `bar` is None."""
    c.execute("INSERT OR REPLACE INTO market (date) VALUES (?)", (day,))
    if bar:
        c.execute("INSERT OR REPLACE INTO bars VALUES ('A.TO', ?, ?, ?, ?, 100, 1)", (day, *bar))


def results(c):
    return dict(c.execute("SELECT outcome, result FROM odds").fetchall())


def test_scoring_waits_for_a_fill_then_scores_known_outcomes(tmp_path, clock, monkeypatch):
    c = live_db(tmp_path, monkeypatch)
    assert odds.score_live(c) == 0                                          # still waiting for the entry
    signal = c.execute("SELECT signal FROM setups").fetchone()[0]
    with c:
        c.execute("UPDATE setups SET state = 'bought', fill_date = '2030-01-02', fill_price = 100, stop = 95")
        session(c, "2030-01-02")
        session(c, "2030-01-03", (100, 103.5, 99))
    with c:
        n = odds.score_live(c)
    got = dict(c.execute("SELECT outcome, result FROM odds").fetchall())
    assert n == 4 and got["g2_h5"] == got["g3_h5"] == got["g2_h10"] == got["g3_h10"] == 1 and got["g5_h5"] is None
    fw = odds.forward_record(c)
    assert {(r["outcome"], r["n"], r["happened"]) for r in fw} == {(k, 1, 1.0) for k in ("g2_h5", "g3_h5", "g2_h10", "g3_h10")}
    with c:
        c.execute("UPDATE setups SET state = 'expired'")
        c.execute("UPDATE odds SET result = NULL")
        for d in ("04", "07", "08"):
            session(c, f"2030-01-{d}")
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
        session(c, "2030-01-02", (100, 103.5, 99))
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
    assert "ODDS" in body and "entry +  5 sessions: +2% 48%  +3% 47%" in body and "+10% 40%" in body and "similar" not in body and "(30%)" not in body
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
    assert g5[1] == pytest.approx(.45) and "100 past setups" in g5[3] and g5[2] is None and "similar" not in g5[3]      # though a peer rate is stored
    info = s["odds_info"]
    assert info is not None and len(info["rows"]) == len(odds.OUTCOMES) and info["forward"] == []


def test_the_page_renders_odds(monkeypatch):
    import dashboard_app
    from minervini_dashboard_data import describe
    base = {"ticker": "ACO-X.TO", "signal": "2026-11-24", "expires": "2026-12-01", "pivot": 90.01, "stop": 86.45,
            "target": 108.01, "last": 87.9, "rank": 0.95, "rest": 9, "state": "waiting", "state_date": None, "entry": None}
    o = {(round(g * 100), h): {"gain": g, "window": h, "p": .41, "lo": .38, "hi": .45, "n": 683, "peer_p": .34,
                               "feature": "volatility", "grp": "high"} for g, h in odds.OUTCOMES}
    row = {**describe(base), "odds": dash.odds_cells(o, similar=False)}
    info = {"rows": [{"gain": 5, "window": 5, "p": .253, "n": 2050, "peer_p": .192, "feature": "volatility", "calibration": "10%→12%"}],
            "built_at": "2026-12-06", "forward": [{"gain": 5, "window": 5, "n": 3, "predicted": .4, "happened": 1 / 3}],
            "after": [{"gain": 5, "window": 5, "n": 2009, "setups": .224, "similar": .213, "diff": .011, "lo": -.003, "hi": .025}], "after_zero": 1}
    monkeypatch.setattr("dashboard_app.build_minervini_state", lambda: {"rows": [row], "session": "2026-11-25", "odds_info": info})
    monkeypatch.setattr("dashboard_app._deferred", lambda: False)
    client = dashboard_app.create_app().test_client()
    html = client.get("/minervini").data.decode()
    assert "Odds, 5 sessions" in html and ">41<" in html
    assert "683 past setups of high volatility" in html and "similar stocks the same day" not in html
    assert "+1.1 (-0.3 to +2.5)" in html and "2,009" in html and "1 of the 1 gains" in " ".join(html.split())
    assert "How the odds are made" in html and "25%" in html and "19%" not in html and "said 40%, happened 33% (n=3)" in html


def test_the_two_formats_with_and_without_similar_stocks():
    o = {k: {"gain": m["gain"], "window": m["window"], "n": 100, "p": .4, "lo": .3, "hi": .5, "peer_p": .3, "feature": None, "grp": "all"} for k, m in model()["outcomes"].items()}
    plain, both = odds.email_lines(o, similar=False), odds.email_lines(o)
    assert both[0].endswith("(100 past setups; similar stocks in brackets):") and "+2% 40% (30%)" in both[1]            # as the breakout scan sends it
    assert plain[0].endswith("(100 past setups):") and "(30%)" not in "".join(plain)
    cells = {(round(r["gain"] * 100), r["window"]): r for r in o.values()}
    assert dash.odds_cells(cells)["cells"][5][0][2:] == (.3, "+2% in the entry session or the next 5, before the loss point: 40% (30%-50%), 100 past setups; similar stocks the same day 30%")


# ── Live scoring never reads past a missing session ──────────────────────────

def bought(c, fill="2030-01-03"):
    c.execute("UPDATE setups SET state = 'bought', fill_date = ?, fill_price = 100, stop = 95, pivot = 100", (fill,))


def test_scoring_waits_at_a_missing_session_and_goes_on_when_it_comes(tmp_path, clock, monkeypatch):
    c = live_db(tmp_path, monkeypatch)
    bought(c)
    session(c, "2030-01-02", None)                                           # between the signal and the fill
    session(c, "2030-01-03", (100, 102.5, 99))
    assert odds.score_live(c) == 0                                           # the fill itself may be wrong
    session(c, "2030-01-02")
    assert odds.score_live(c) == 2 and results(c)["g2_h5"] == 1
    session(c, "2030-01-04", None)
    session(c, "2030-01-07", (100, 104, 99))
    odds.score_live(c)
    assert results(c)["g3_h5"] is None and results(c)["g3_h10"] is None      # the 4th is missing: the 7th is not read
    session(c, "2030-01-04", (100, 101, 94))
    odds.score_live(c)
    assert results(c)["g3_h5"] == 0 and results(c)["g2_h5"] == 1             # it had the loss point; a result is never changed
    c.close()


def test_an_order_that_ended_is_scored_only_when_its_days_are_there(tmp_path, clock, monkeypatch):
    c = live_db(tmp_path, monkeypatch)
    c.execute("UPDATE setups SET state = 'expired', pivot = 100")
    for d in ("02", "03", "04", "07", "09"):
        session(c, f"2030-01-{d}")
    session(c, "2030-01-04", None)
    c.execute("DELETE FROM bars WHERE date = '2030-01-04'")
    assert odds.score_live(c) == 0
    c.execute("UPDATE setups SET state = 'ran'")
    session(c, "2030-01-07", (150, 151, 149))
    assert odds.score_live(c) == 0                                           # ran only after the missing day
    session(c, "2030-01-03", (150, 151, 149))
    assert odds.score_live(c) == len(odds.OUTCOMES) and set(results(c).values()) == {-1}       # ran before it
    c.execute("UPDATE setups SET state = 'expired'")
    c.execute("UPDATE odds SET result = NULL")
    session(c, "2030-01-04")
    assert odds.score_live(c) == len(odds.OUTCOMES)
    c.close()


def test_only_a_sector_known_then_is_used_live(tmp_path, clock, monkeypatch):
    c = live_db(tmp_path, monkeypatch)
    m = model()
    group = {"n": 50, "p": .9, "lo": .8, "hi": .95, "peer_p": None}
    m["outcomes"]["g5_h5"].update(feature="sector", spec={"sectors": ["Energy"]}, groups={"Energy": group})
    got = {}
    for source in ("xic", "xic_other", "yahoo"):
        c.execute("DELETE FROM odds")
        c.execute("UPDATE setups SET sector = 'Energy', sector_source = ?", (source,))
        odds.issue_live(c, m)
        got[source] = c.execute("SELECT p, peer_p FROM odds WHERE outcome = 'g5_h5'").fetchone()
    assert got["xic"] == (.9, None) and got["xic_other"] == got["yahoo"] == (pytest.approx(.45), .3)
    c.close()


# ── The history ──────────────────────────────────────────────────────────────

DAYS = [d.date().isoformat() for d in pd.bdate_range("2026-01-05", periods=30)]
FLAT = (100, 101, 99)


def past(names, setups, peers=()):
    """names: {ticker: {day number: bar, or None for no bar}}, flat otherwise; setups: (ticker, signal no., fill no., stop, source)."""
    c = sqlite3.connect(":memory:")
    record.ensure(c)
    c.executemany("INSERT INTO market (date, xiu_trend) VALUES (?, 1)", [(d,) for d in DAYS])
    for t, special in names.items():
        for i, d in enumerate(DAYS):
            bar = special.get(i, FLAT)
            if bar:
                c.execute("INSERT INTO bars VALUES (?, ?, ?, ?, ?, 100, 1)", (t, d, *bar))
    for t, i, j, stop, source in setups:
        c.execute("INSERT INTO setups (ticker, signal, source, state, pivot, stop, fill_date, fill_price, atr20, sector, sector_source) "
                  "VALUES (?, ?, 'x', ?, 100, ?, ?, 100, .02, 'Energy', ?)", (t, DAYS[i], "bought" if j else "expired", stop, DAYS[j] if j else None, source))
    c.executemany("INSERT INTO peers (ticker, signal, peer) VALUES (?, ?, ?)", [(t, DAYS[i], p) for t, i, p in peers])
    return c


def test_the_history_never_reads_past_a_missing_session():
    up = (100, 106, 99)
    names = {"OK": {5: up}, "EARLY": {2: None, 5: up}, "HOLE": {4: (100, 102.5, 99), 5: None, 6: up}, "NOFILL": {3: None}, "CUT": {}}
    c = past(names, [("OK", 1, 3, 95, "xic"), ("EARLY", 1, 3, 95, "xic_other"), ("HOLE", 1, 3, 95, "yahoo"), ("NOFILL", 1, 3, 95, None), ("CUT", 18, 20, 95, "xic"),
                     ("OK", 10, None, 95, "xic")])
    e = odds.evidence(c).set_index("ticker")
    assert len(e) == 5                                                       # the expired one is no case
    assert e.left_out.dropna().to_dict() == {"EARLY": "a session missing before the fill", "NOFILL": "a session missing before the fill",
                                             "CUT": "window past the end of the data"}
    assert e.loc["OK", "g5_h5"] == 1 and e.loc["OK", "g10_h10"] == 0 and e.loc["OK", "known_by"] == DAYS[13]
    assert e.loc["HOLE", "g2_h5"] == 1 and pd.isna(e.loc["HOLE", "g5_h5"]) and pd.isna(e.loc["HOLE", "g10_h10"])
    assert e.sector.dropna().to_dict() == {"OK": "Energy", "CUT": "Energy"}


def test_setups_and_similar_stocks_start_together_with_the_same_risk():
    """Fill on day 3; both are bought at day 4's open. The loss point is 95, whatever the open."""
    names = {"UP": {3: (100, 120, 99), 4: (110, 111, 109), 5: (110, 116, 100)}, "P1": {3: (50, 90, 40), 4: (50, 50.5, 49.5), 5: (50, 53, 44)},
             "P2": {4: None}, "P3": {4: (50, 50.5, 49.5), 5: (50, 50.5, 43)}, "DOWN": {4: (95, 99, 94)}, "NOOPEN": {4: None}, "ALONE": {}, "CUT": {}}
    c = past(names, [(t, 1, 3, 95, "xic") for t in ("UP", "DOWN", "NOOPEN", "ALONE")] + [("CUT", 17, 19, 95, "xic")],
             [("UP", 1, "P1"), ("UP", 1, "P2"), ("UP", 1, "P3"), ("DOWN", 1, "P1"), ("NOOPEN", 1, "P1"), ("ALONE", 1, "P2"), ("CUT", 17, "P1")])
    ev = odds.evidence(c)
    assert ev.set_index("ticker").left_out.isna().all()                      # CUT's own window just fits; the one a day later does not
    x = odds.after_fill(c, ev).set_index("ticker")
    assert x.out.dropna().to_dict() == {"DOWN": "opened at or under the loss point", "NOOPEN": "no open after the fill session",
                                        "ALONE": "no similar stock with that open", "CUT": "window past the end of the data"}
    # risk = 1 - 95/110 = 13.6%: UP reaches +5% (115.5); P1 (loss point 43.2) +5% (52.5); P3 falls to 43 first. A 5% risk would have stopped both.
    assert x.loc["UP", "s_g5_h5"] == 1 and x.loc["UP", "p_g5_h5"] == .5 and x.loc["UP", "s_g10_h5"] == 0
    d = odds.compared(odds.after_fill(c, ev), "g5_h5", None, {})
    assert (d["n"], d["setups"], d["similar"], d["diff"]) == (1, 1, .5, .5) and d["n"] + sum(d["left_out"].values()) == 5


def test_an_exact_touch_of_the_loss_point_is_a_loss():
    c = past({"A": {4: (17.20, 17.3, 17.1), 5: (17.2, 19.5, 15.41)}, "P": {}}, [("A", 1, 3, 15.41, "xic")], [("A", 1, "P")])
    assert 17.20 * (1 - (1 - 15.41 / 17.20)) < 15.41                         # recomputed from the distance it would be missed
    assert odds.after_fill(c, odds.evidence(c)).s_g5_h5.tolist() == [0]


def test_a_setup_over_new_year_does_not_train_the_new_years_test():
    c = past({"A": {}, "B": {}}, [("A", 1, 3, 95, "xic"), ("B", 6, 8, 95, "xic")])
    days = [d.date().isoformat() for d in pd.bdate_range("2015-12-10", periods=len(DAYS))]
    for table, col in (("market", "date"), ("bars", "date"), ("setups", "signal"), ("setups", "fill_date")):
        for a, b in zip(DAYS, days):
            c.execute(f"UPDATE {table} SET {col} = ? WHERE {col} = ?", (b, a))
    e = odds.evidence(c)
    assert e.known_by.tolist() == ["2015-12-29", "2016-01-05"]
    e["g5_h5"] = [0.0, 1.0]
    later = e.iloc[[0]].assign(year=2016, known_by="2016-06-01", g5_h5=1.0)
    assert odds.walk_forward(pd.concat([e, later], ignore_index=True), "g5_h5")["preds"][None] == [(0.0, 1.0)]     # trained on A alone


def test_nothing_to_compare_is_said_not_a_crash():
    p = pd.DataFrame({"signal": ["2026-01-05"], "atr20": [.01], "market": 1, "sector": None, "out": "x", "s_g5_h5": [None], "p_g5_h5": [None]})
    d = odds.compared(p, "g5_h5", "volatility", {"edges": [.02, .03]})
    assert d["n"] == 0 and d["diff"] is None and d["left_out"] == {"x": 1} and d["groups"] == {}


def test_the_same_setups_are_in_both_averages():
    p = pd.DataFrame({"signal": ["2026-01-05", "2026-01-06", "2026-02-05", "2026-02-06"], "atr20": [.01, .05, .05, .05], "market": 1, "sector": None, "out": None,
                      "s_g5_h5": [1, 0, 1, None], "p_g5_h5": [.5, .5, None, 1]})
    d = odds.compared(p, "g5_h5", "volatility", {"edges": [.02, .03]})
    assert (d["n"], d["setups"], d["similar"]) == (2, .5, .5) and d["left_out"] == {"no similar stock decided": 1, "undecided": 1}
    assert d["groups"]["low"]["diff"] == .5 and d["groups"]["high"]["diff"] == -.5 and d == odds.compared(p, "g5_h5", "volatility", {"edges": [.02, .03]})


def test_the_report_and_the_tab_read_the_committed_model(capsys):
    m = odds.load_model()
    assert m["bought"] == m["setups"] + sum(m["left_out"].values()) == 2055
    for o in m["outcomes"].values():
        assert o["all"]["n"] + o["undecided"] == m["setups"] and o["all"]["peer_p"] is None and "fill" not in o["selection"]
        assert o["after_fill"]["n"] + sum(o["after_fill"]["left_out"].values()) == m["bought"]
    odds.report(m)
    out = capsys.readouterr().out
    assert "peers" not in out and out.count("both bought at the open after the fill session") == 8
    info = dash.odds_info([])
    assert len(info["after"]) == 8 and info["after_zero"] == sum(a["lo"] <= 0 <= a["hi"] for a in info["after"])
    import breakouts_dashboard_data as bo
    assert set(dash.odds_info([], bo.ODDS_MODEL)) == {"rows", "built_at", "forward"}       # the Breakouts tab: as before
