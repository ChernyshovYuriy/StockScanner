"""Odds for emailed breakouts (research/breakouts/odds.py) and their place in the evening scan. No network."""
from __future__ import annotations

import sqlite3
from datetime import datetime
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from research.breakouts import follow, live
from research.breakouts import odds as bodds
from research.breakouts.features import stock_features
from research.minervini import odds as mo
from research.minervini import record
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


def evening(day, hour=18, minute=5):
    return datetime.fromisoformat(day).replace(hour=hour, minute=minute)


def xiu():
    return frame(*(np.linspace(20, 40, 400),) * 4, start="2025-06-02")


def test_issue_once_with_late_marks(tmp_path):
    c = db(tmp_path, ("A.TO", "2026-11-25", 96.0), ("B.TO", "2026-11-24", 96.0))
    with c:
        assert bodds.issue(c, "2026-11-25", xiu(), model(), now=evening("2026-11-25")) == 2
    late = dict(c.execute("SELECT DISTINCT ticker, late FROM odds").fetchall())
    assert late == {"A.TO": 0, "B.TO": 1}                                    # found after a missed scan: late
    m2 = model()
    m2["outcomes"]["g5_h5"]["all"]["p"] = .99
    with c:
        assert bodds.issue(c, "2026-11-26", xiu(), m2, now=evening("2026-11-26")) == 0                  # never re-issued
    assert c.execute("SELECT p FROM odds WHERE ticker = 'A.TO' AND outcome = 'g5_h5'").fetchone()[0] == pytest.approx(.45)
    c.close()


def test_score_from_the_evenings_bars(tmp_path):
    c = db(tmp_path, ("A.TO", "2026-11-02", 96.0), ("B.TO", "2026-11-02", 96.0), ("C.TO", "2026-11-02", 96.0))
    with c:
        bodds.issue(c, "2026-11-02", xiu(), model(), now=evening("2026-11-02"))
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
        bodds.issue(c, "2026-11-02", xiu(), model(), now=evening("2026-11-02"))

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
        bodds.issue(c, "2026-11-25", xiu(), model(), now=evening("2026-11-25"))
    rows = live.unsent(c)
    _, body = live.message(rows, pd.Timestamp("2026-11-25").date(), mo.read(c))
    assert "ODDS         bought at the next open, the gain is reached before the loss point, in the entry session or the next 5 / 10 (6,000 past breakouts;" in body
    assert "entry +  5 sessions: +2% 48% (30%)" in body
    _, plain = live.message(rows, pd.Timestamp("2026-11-25").date())
    assert "ODDS" not in plain
    c.close()


def test_no_model_issues_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(mo, "load_model", lambda path=None: None)
    c = db(tmp_path, ("A.TO", "2026-11-25", 96.0))
    with c:
        assert bodds.issue(c, "2026-11-25", xiu(), now=evening("2026-11-25")) == 0
    c.close()


# ── Late or on time ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("day,now,late", [
    ("2026-11-25", (2026, 11, 25, 21, 0), 0), ("2026-11-25", (2026, 11, 26, 9, 29), 0), ("2026-11-25", (2026, 11, 26, 9, 30), 1),
    ("2026-11-25", (2026, 11, 26, 11, 0), 1), ("2026-11-27", (2026, 11, 29, 12, 0), 0), ("2026-11-27", (2026, 11, 30, 9, 30), 1),
    ("2026-12-24", (2026, 12, 28, 15, 0), 0), ("2026-12-24", (2026, 12, 29, 9, 30), 1)])                       # Friday; Christmas to the 28th
def test_odds_are_late_once_the_next_session_has_opened(tmp_path, day, now, late):
    c = db(tmp_path, ("A.TO", day, 96.0))
    with c:
        bodds.issue(c, day, xiu(), model(), now=datetime(*now))
    assert c.execute("SELECT DISTINCT late, issued FROM odds").fetchall() == [(late, datetime(*now).isoformat())]
    before = c.execute("SELECT * FROM odds").fetchall()
    new = model()
    for m in new["outcomes"].values():
        m["all"].update(p=.9, peer_p=.9)
    with c:
        assert bodds.issue(c, day, xiu(), {**new, "built_at": "later"}, now=datetime(2027, 1, 5, 18)) == 0
    assert c.execute("SELECT * FROM odds").fetchall() == before                      # a new model changes nothing issued
    c.close()


# ── The history and the model ────────────────────────────────────────────────

DAYS = pd.bdate_range("2026-01-05", periods=40)


def arrays(rows):
    return tuple(np.array(x, float) for x in zip(*rows))


def test_a_path_stops_at_the_first_missing_session():
    rows = [(99, 101, 98)] + [(100, 101, 99)] * 30
    rows[3], rows[7] = (100, 106, 99), (100, 101, 94)
    state, out = bodds.path_outcome(arrays(rows), 0, stop=95.0)
    assert state == "traded" and (out["g5_h5"], out["g10_h5"], out["g10_h10"]) == (1, 0, 0)
    for opened in (90, 110):                                                         # what came after a missing entry does not matter
        x = list(rows)
        x[1], x[2] = (np.nan,) * 3, (opened, opened + 1, opened - 1)
        assert bodds.path_outcome(arrays(x), 0, stop=95.0) == ("unresolved", None)
    x = list(rows)
    x[5] = (np.nan,) * 3                                                             # a later hole: what was decided counts
    out = bodds.path_outcome(arrays(x), 0, stop=95.0)[1]
    assert out["g5_h5"] == 1 and out["g10_h5"] is None and out["g10_h10"] is None
    x = list(rows)
    x[1] = (95, 101, 94)
    assert bodds.path_outcome(arrays(x), 0, stop=95.0) == ("no_trade", None)
    assert bodds.path_outcome(arrays(rows[:12]), 0, stop=95.0)[0] == "traded"
    assert bodds.path_outcome(arrays(rows[:11]), 0, stop=95.0) == ("unresolved", None)       # the data end inside the window, though +5% was hit


def test_the_evidence_counts_every_detection(monkeypatch):
    """A breakout on DAYS[24] in every name; what follows differs."""
    def name(after):
        rows = [(100, 101, 99, 100)] * 25 + after + [(100, 101, 99, 100)] * (15 - len(after))
        return pd.DataFrame(rows, columns=["Open", "High", "Low", "Close"], index=DAYS).assign(Volume=1e6)
    up, late = (100, 106, 99, 105), name([(100, 106, 99, 105)])
    bars_ = {"UP.TO": name([up]), "GAP.TO": late.drop(DAYS[25]), "NO.TO": name([(94, 96, 93, 95)]), "PEER.TO": name([])}
    found = [SimpleNamespace(bar=24, lfd_low=95.0)]
    monkeypatch.setattr(bodds, "ProcessPoolExecutor", lambda n: _Pool({t: ([] if t == "PEER.TO" else found) for t in bars_}))
    monkeypatch.setattr(record, "XIC_DIR", record.XIC_DIR / "none")
    m = SimpleNamespace(bars=bars_, cal=DAYS, eligible=pd.DataFrame(True, index=DAYS, columns=list(bars_)))
    ev, pe = bodds.evidence({"XIU.TO": name([])}, m)
    assert dict(zip(ev.ticker, ev.state)) == {"UP.TO": "traded", "GAP.TO": "unresolved", "NO.TO": "no_trade"}
    assert set(ev.known_by) == {DAYS[35].date().isoformat()} and ev.sector.isna().all()
    assert set(pe.ticker) == {"UP.TO"} and "GAP.TO" not in set(pe.peer) and "PEER.TO" in set(pe.peer)


class _Pool:
    def __init__(self, found):
        self.found = found

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def map(self, fn, frames, chunksize=1):
        return list(self.found.values())


def test_sector_only_as_known_then(tmp_path):
    (tmp_path / "20260130.csv").write_text("a\nb\nTicker,Asset Class,Sector\nAAA,Equity,Energy\n")
    s = record.Sectors(xic_dir=tmp_path, yahoo={"BBB.TO": "Energy"})
    got = {d: bodds.sector_of(s, "AAA.TO", d) for d in ("2026-01-29", "2026-01-30", "2026-02-02", "2026-04-02", "2026-04-03")}
    assert got == {"2026-01-29": None, "2026-01-30": None, "2026-02-02": "Energy", "2026-04-02": "Energy", "2026-04-03": None}     # 62 days
    assert bodds.sector_of(s, "BBB.TO", "2026-02-02") is None


def cases(year, n, y, known_by=None, sector=None, start=0):
    return pd.DataFrame({"ticker": [f"T{start + i}" for i in range(n)], "signal": f"{year}-12-28", "year": year, "atr20": np.linspace(.01, .05, n),
                         "sector": sector, "known_by": known_by or f"{year}-12-30", "g5_h5": float(y)})


def test_a_year_trains_only_on_windows_that_were_over():
    ev = pd.concat([cases(2015, 10, 0), cases(2015, 10, 1, known_by="2016-01-12"), cases(2016, 5, 0), cases(2017, 5, 0)], ignore_index=True)
    p = [x for x, _ in mo.walk_forward(ev, "g5_h5", ["volatility"])["preds"][None]]
    assert p[:5] == [0] * 5 and p[5:] == pytest.approx([10 / 25] * 5)                  # known by 2017, not by 2016
    q = [x for x, _ in mo.walk_forward(ev.drop(columns="known_by"), "g5_h5", ["volatility"])["preds"][None]]
    assert q[:5] == pytest.approx([.5] * 5)                                            # Minervini's evidence has no such column


def test_an_unknown_value_is_tested_as_it_is_deployed():
    ev = pd.concat([cases(2015, 60, 0, sector="Energy"), cases(2015, 60, 1), cases(2016, 4, 1)], ignore_index=True)
    plain = mo.walk_forward(ev, "g5_h5", ["sector"], unknown_plain=True)["preds"]["sector"]
    m = mo.fit(ev[ev.year == 2015], ev[ev.year == 2015], "g5_h5", "sector")
    deployed = mo.odds_for({"outcomes": {"g5_h5": m}}, {"sector": None})["g5_h5"]["p"]
    assert [p for p, _ in plain] == pytest.approx([deployed] * 4) == [.5] * 4
    assert mo.walk_forward(ev, "g5_h5", ["sector"])["preds"]["sector"][0][0] > .8      # Minervini's, as it was


def test_similar_stocks_are_those_of_the_groups_own_breakouts():
    ev = cases(2015, 9, 0)
    p = pd.DataFrame([("T0", 1, .01), ("T0", 1, .05), ("T0", 1, .05), ("T0", 1, .05), ("T1", 0, .01), ("T8", 0, .01), ("T7", None, .05)],
                     columns=["ticker", "g5_h5", "atr20"]).assign(signal="2015-12-28", sector=None)
    m = mo.fit(ev, p, "g5_h5", "volatility", matched=True)
    low, high = m["groups"]["low"], m["groups"]["high"]
    assert (low["peer_p"], low["peer_n"]) == (.5, 5) and (high["peer_p"], high["peer_n"]) == (0, 1)      # each breakout once, whatever its peers' own volatility
    assert m["groups"]["middle"]["peer_p"] is None and (m["all"]["peer_p"], m["all"]["peer_n"]) == (pytest.approx(1 / 3), 6)
    assert mo.fit(ev, p, "g5_h5", "volatility")["groups"]["low"]["peer_n"] == 3        # Minervini's, as it was
    ev.loc[0, "g5_h5"] = None                                                          # peers only of a breakout that is itself unresolved
    assert mo.fit(ev, p[p.ticker == "T0"], "g5_h5", "volatility", matched=True)["all"]["peer_p"] is None


def test_what_the_odds_rest_on_is_said_per_outcome():
    from minervini_dashboard_data import odds_cells
    def o(n1, g1, n2, g2):
        row = lambda g, h, n, grp: {"gain": g, "window": h, "n": n, "grp": grp, "feature": "volatility", "p": .4, "lo": .3, "hi": .5, "peer_p": .3}
        return {"a": row(.05, 5, n1, g1), "b": row(.05, 10, n2, g2)}
    assert mo.basis(o(2284, "high", 2281, "high")) == "2,281-2,284 past setups of high volatility"
    assert mo.basis(o(2284, "high", 2281, "middle")) == "2,281-2,284 past setups, groups differ by outcome"
    assert mo.basis(o(2284, "high", 2284, "high")) == "2,284 past setups of high volatility"
    a, b = o(2284, "high", 2281, "middle").values()
    cells = odds_cells({(5, 5): a, (5, 10): b}, noun="breakouts")["cells"]
    assert "2,284 past breakouts of high volatility" in cells[5][0][3] and "+5% in the entry session or the next 5," in cells[5][0][3]
    assert "2,281 past breakouts of middle volatility" in cells[10][0][3]


def test_the_committed_model_is_the_corrected_one():
    m = mo.load_model(bodds.MODEL)
    assert m["detections"] == m["events"] + m["no_trade"] + m["unresolved"] == 6867
    assert {o["feature"] for o in m["outcomes"].values()} == {"volatility"} and all(o["all"]["n"] + o["unresolved"] == m["events"] for o in m["outcomes"].values())
