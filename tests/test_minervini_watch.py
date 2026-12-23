"""Hourly intraday watch of the Minervini setups (research/minervini/watch.py). No network, no real database, no mail."""
from __future__ import annotations

import sqlite3

import pytest

from market_data import TodayBar
from research.minervini import scan, watch
from tests.test_minervini_scan import Mail, clock, offline_sectors  # noqa: F401 (autouse fixtures)


def bar(low, close, high):
    return TodayBar(low=low, close=close, high=high, source="5m-intraday")


def setup(tmp_path, *rows):
    c = scan.connect(tmp_path / "m.db")
    with c:
        for r in rows or ({},):
            r = {"ticker": "A.TO", "signal": "2026-12-03", "pivot": 100.0, "low": 95.0, "close": 98.0, "state": "waiting",
                 "stop": 94.9, "target": 120.0, "expires": "2026-12-10", "found_at": "x", "emailed": 1, "entry": None, **r}
            c.execute(f"INSERT INTO candidates ({', '.join(r)}) VALUES ({', '.join('?' * len(r))})", list(r.values()))
    c.close()


def go(tmp_path, prices, mail=None, **k):
    mail = mail if mail is not None else Mail()
    code = watch.run(path=tmp_path / "m.db", send=mail, snapshots=lambda ts: {t: prices[t] for t in ts if t in prices}, force=True, **k)
    return code, mail


@pytest.fixture(autouse=True)
def today(monkeypatch):
    import pandas as pd
    monkeypatch.setattr(watch, "market_today", lambda: pd.Timestamp("2026-12-07"))


def test_near_then_entry_each_once_with_the_ticker_in_the_subject(tmp_path):
    setup(tmp_path)
    _, m = go(tmp_path, {"A.TO": bar(98, 99.2, 99.5)})
    assert m.sent[0][0] == "Minervini watch: A.TO near entry" and "0.8% below its entry" in m.sent[0][1]
    _, m = go(tmp_path, {"A.TO": bar(98, 99.4, 99.6)})
    assert m.sent == []                                                     # near was already sent
    _, m = go(tmp_path, {"A.TO": bar(98, 100.5, 101)})
    assert m.sent[0][0] == "Minervini watch: A.TO entry hit" and "traded through its entry" in m.sent[0][1]


def test_far_from_the_entry_is_quiet(tmp_path):
    setup(tmp_path)
    _, m = go(tmp_path, {"A.TO": bar(97, 98.9, 98.95)})                      # 1.1% away
    assert m.sent == []


def test_a_gap_straight_through_reports_entry_and_gains(tmp_path):
    setup(tmp_path)
    _, m = go(tmp_path, {"A.TO": bar(100.2, 104, 105.5)})
    assert m.sent[0][0] == "Minervini watch: A.TO entry hit + +3% + +5%"


def test_opening_above_the_limit_says_the_rule_would_not_buy(tmp_path):
    setup(tmp_path)
    _, m = go(tmp_path, {"A.TO": bar(105.5, 107, 108)})
    assert "the rule would not buy" in m.sent[0][1] and "+3%" not in m.sent[0][0]


def test_a_fill_today_reports_the_loss_point_only_on_the_last_price(tmp_path):
    setup(tmp_path)
    go(tmp_path, {"A.TO": bar(94, 100.5, 101)})                              # the low may have come before the fill
    c = sqlite3.connect(tmp_path / "m.db")
    assert {r[0] for r in c.execute("SELECT event FROM watch_alerts")} == {"entry"}
    c.close()
    _, m = go(tmp_path, {"A.TO": bar(94, 94.5, 101)})
    assert m.sent[0][0] == "Minervini watch: A.TO loss point"


def test_bought_setups_use_their_fill_and_today_low(tmp_path):
    setup(tmp_path, {"state": "bought", "entry": 101.0})
    _, m = go(tmp_path, {"A.TO": bar(100, 103.5, 104.1)})
    assert m.sent[0][0] == "Minervini watch: A.TO +3%" and "104.03 / 106.05" in m.sent[0][1]
    _, m = go(tmp_path, {"A.TO": bar(94.8, 99, 104.1)})
    assert m.sent[0][0] == "Minervini watch: A.TO loss point"


def test_expired_unstarted_and_exited_setups_are_not_watched(tmp_path):
    setup(tmp_path, {"ticker": "OLD.TO", "expires": "2026-12-04"}, {"ticker": "NEW.TO", "signal": "2026-12-07"},
          {"ticker": "GONE.TO", "state": "stopped"})
    asked = []
    watch.run(path=tmp_path / "m.db", send=Mail(), snapshots=lambda ts: asked.extend(ts) or {}, force=True)
    assert asked == []


def test_a_failed_email_is_retried_next_hour(tmp_path):
    setup(tmp_path)
    code, _ = go(tmp_path, {"A.TO": bar(98, 99.5, 99.6)}, Mail(ok=False))
    assert code == 2
    _, m = go(tmp_path, {"A.TO": bar(98, 99.5, 99.6)})
    assert len(m.sent) == 1


def test_dry_run_writes_and_sends_nothing(tmp_path):
    setup(tmp_path)
    _, m = go(tmp_path, {"A.TO": bar(98, 99.5, 99.6)}, dry_run=True)
    assert m.sent == []
    c = sqlite3.connect(tmp_path / "m.db")
    assert c.execute("SELECT name FROM sqlite_master WHERE name = 'watch_alerts'").fetchone() is None
    c.close()


def test_closed_market_does_nothing(tmp_path, monkeypatch):
    setup(tmp_path)
    monkeypatch.setattr(watch, "is_market_open", lambda: False)
    asked = []
    assert watch.run(path=tmp_path / "m.db", send=Mail(), snapshots=lambda ts: asked.extend(ts) or {}) == 0
    assert asked == []


def test_the_email_carries_the_odds(tmp_path):
    setup(tmp_path)
    c = sqlite3.connect(tmp_path / "m.db")
    from research.minervini import odds
    with c:
        c.executescript(odds.ODDS_SCHEMA)
        for g, h in odds.OUTCOMES:
            c.execute("INSERT INTO odds (ticker, signal, outcome, gain, window, p, lo, hi, n, peer_p, feature, grp, late) "
                      "VALUES ('A.TO', '2026-12-03', ?, ?, ?, .42, .39, .45, 683, .34, 'volatility', 'high', 0)", (odds.key(g, h), g, h))
    c.close()
    _, m = go(tmp_path, {"A.TO": bar(98, 99.5, 99.6)})
    assert "ODDS" in m.sent[0][1] and "683 past setups of high volatility" in m.sent[0][1] and "+5% 42%" in m.sent[0][1] and "(34%)" not in m.sent[0][1]


def test_near_is_judged_on_the_current_price_not_the_days_high(tmp_path):
    setup(tmp_path)
    _, m = go(tmp_path, {"A.TO": bar(97, 97.5, 99.5)})                       # came close this morning, 2.6% away now
    assert m.sent == []
