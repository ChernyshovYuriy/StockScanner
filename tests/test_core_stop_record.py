"""Core sleeve side-by-side stop record (core_stop_record.py). No network; temporary databases only."""
from __future__ import annotations

import sqlite3
from datetime import datetime

import pandas as pd
import pytest

import core_stop_record as csr
import db
from market_data import TodayBar
from time_utils import TSX_TZ, set_backtest_clock


@pytest.fixture
def book(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", db.DB_PATH)
    core = tmp_path / "trading.db"
    db.init_db(core)
    yield tmp_path / "r.db", core
    set_backtest_clock(None)


def hold(core, ticker="A.TO", entry=100.0, shares=10, day="2026-12-16"):
    with db._connect() as c:
        c.execute("INSERT INTO positions (ticker, entry_date, entry_price, shares, opened_at) VALUES (?, ?, ?, ?, 'x')",
                  [ticker, day, entry, shares])


def tick(book, when, price, high=None, xiu=50.0, age=0, **k):
    """One scan at `when` (ET) that sees `price`."""
    now = pd.Timestamp(when, tz=TSX_TZ)
    set_backtest_clock(now.to_pydatetime())
    made = lambda p, h: TodayBar(low=p, close=p, high=h, source="t", completed_at=now - pd.Timedelta(minutes=age))
    return csr.scan(*book, snapshots=lambda ts: {"A.TO": made(price, high or price), "XIU.TO": made(xiu, xiu)}, **k)


def sell(price, when):
    set_backtest_clock(pd.Timestamp(when, tz=TSX_TZ).to_pydatetime())
    assert db.insert_trade("A.TO", "2026-12-16", 100.0, 10, when[:10], price, price * 10, (price - 100) * 10, price - 100,
                           "STOP_HIT", cash_delta=price * 10, remove_position=True)


def test_up_two_percent_then_back_sells_at_the_scanned_price_and_parks_in_xiu(book):
    hold(book[1])
    tick(book, "2026-12-16 10:00", 101)
    tick(book, "2026-12-16 10:15", 102)
    tick(book, "2026-12-16 10:30", 99.5, xiu=50)
    tick(book, "2026-12-17 15:45", 94, xiu=51)
    sell(93, "2026-12-17 15:50")
    r, = csr.compare(*book)
    assert r["counts"] and r["closed"] and r["live"] == -70
    assert r["rule_exit"][1] == 99.5
    assert r["rule"] == pytest.approx(-5 + 995 * 0.02)
    assert r["rule_hourly_exit"] is None and r["rule_hourly"] == -70      # hourly never saw the +2%


def test_never_up_two_percent_ends_as_the_live_rules_end_it(book):
    hold(book[1])
    tick(book, "2026-12-16 10:00", 101.9)
    tick(book, "2026-12-16 10:15", 95)
    sell(93, "2026-12-16 15:50")
    r, = csr.compare(*book)
    assert r["rule_exit"] is None and r["rule"] == r["live"] == -70


def test_session_high_arms_only_after_the_entry_day():
    at = lambda d, h: datetime(2026, 12, d, h, tzinfo=TSX_TZ)
    assert csr.rule_exit("2026-12-16", 100, [(at(16, 10), 99, 103)]) is None
    assert csr.rule_exit("2026-12-16", 100, [(at(16, 10), 99, 103), (at(17, 10), 99, 102.5)]) == (at(17, 10), 99)


def test_position_already_open_is_listed_but_not_counted(book, capsys):
    hold(book[1], day="2026-12-10")
    tick(book, "2026-12-16 10:00", 95, high=103)
    assert not csr.compare(*book)[0]["counts"]
    assert csr.report(*book) == 0
    assert "not counted: 1" in capsys.readouterr().out


def test_rebuying_a_name_is_a_separate_record(book):
    hold(book[1])
    tick(book, "2026-12-16 10:00", 103)
    sell(104, "2026-12-16 15:50")
    hold(book[1], entry=110.0, day="2026-12-17")
    tick(book, "2026-12-17 10:00", 109)
    first, second = csr.compare(*book)
    assert (first["live"], first["rule_exit"]) == (40, None)
    assert (second["live"], second["rule_exit"], second["closed"]) == (-10, None, False)


def test_stale_price_closed_market_and_dry_run_write_nothing(book):
    hold(book[1])
    assert tick(book, "2026-12-16 10:00", 99, age=25) == 2
    assert tick(book, "2026-12-16 17:00", 99) == 0
    assert tick(book, "2026-12-16 10:00", 99, dry_run=True) == 0
    assert not book[0].exists()


def test_the_core_database_is_never_changed(book):
    hold(book[1])
    before = book[1].read_bytes()
    tick(book, "2026-12-16 10:00", 103)
    tick(book, "2026-12-16 10:15", 90)
    csr.report(*book)
    assert book[1].read_bytes() == before
    assert sqlite3.connect(book[0]).execute("SELECT COUNT(*) FROM scans").fetchone()[0] == 4


def test_hourly_keeps_the_first_scan_of_each_hour():
    at = lambda h, m: (datetime(2026, 12, 16, h, m, tzinfo=TSX_TZ), 1.0, 1.0)
    assert [s[0].strftime("%H:%M") for s in csr.hourly([at(10, 0), at(10, 15), at(10, 45), at(11, 0), at(11, 30)])] == ["10:00", "11:00"]


def test_closed_group_shows_costs_and_the_total_without_its_largest_trade(book, capsys):
    hold(book[1])
    tick(book, "2026-12-16 10:00", 102)
    tick(book, "2026-12-16 10:30", 99.5)
    sell(93, "2026-12-16 15:50")
    csr.report(*book)
    out = capsys.readouterr().out
    # -5 instead of -70; freed 995
    assert "difference +65.00; after XIU costs of 2 bps a side +64.60, of 4 bps +64.20\n" in out
    assert "without its largest trade +0.00\n" in out
    assert "no early exits: no cost figures yet" in out   # the hourly row never sold


def test_largest_trade_is_the_one_that_moves_the_total_its_own_way():
    left = lambda diff: float(csr._robustness(diff, 0)[1].rsplit(" ", 1)[1])
    assert left([50, 10, -30]) == -20
    assert left([-50, -10]) == -10
    assert left([-50, 10, 5]) == 15
    assert left([20, -5, -15]) == -20
