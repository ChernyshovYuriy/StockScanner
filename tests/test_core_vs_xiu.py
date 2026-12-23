"""core_vs_xiu.py: the read-only stock-versus-XIU report. No network; temporary databases only."""
from __future__ import annotations

from datetime import date, datetime

import pandas as pd
import pytest

import core_vs_xiu as cvx
import db
from market_data import TodayBar
from time_utils import TSX_TZ, set_backtest_clock

XIU = "XIU.TO"
DAYS = pd.bdate_range("2026-11-02", "2026-11-20")  # Monday to Friday, three weeks


def bars(close, last="2026-11-20", open_=None):
    days = DAYS[DAYS <= last]
    return pd.DataFrame({"Open": float(open_ or close), "Close": float(close)}, index=days)


def paid(**by_day):
    idx = pd.DatetimeIndex([pd.Timestamp(d.replace("_", "-").strip("d"), tz=TSX_TZ) for d in by_day])
    return pd.Series(list(by_day.values()), index=idx, dtype=float)


NONE_PAID = pd.Series([], index=pd.DatetimeIndex([], tz=TSX_TZ), dtype=float)


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", db.DB_PATH)
    core = tmp_path / "trading.db"
    db.init_db(core)
    db.set_cash(10_000)
    set_backtest_clock(datetime(2026, 11, 20, 18, tzinfo=TSX_TZ))  # after the close
    y = {"bars": {XIU: bars(50)}, "div": {}, "snaps": {}, "core": core}
    monkeypatch.setattr(cvx, "YAHOO_PAUSE_SECONDS", 0)
    monkeypatch.setattr(cvx.DEFAULT_PROVIDER, "download_range",
                        lambda ts, start, end: ({t: y["bars"][t] for t in ts if t in y["bars"]}, []))
    monkeypatch.setattr(cvx.DEFAULT_PROVIDER, "get_intraday_snapshots", lambda ts: {t: y["snaps"][t] for t in ts if t in y["snaps"]})

    def get_dividends(t):
        v = y["div"].get(t, NONE_PAID)
        if isinstance(v, Exception):
            raise v
        return v

    monkeypatch.setattr(cvx.DEFAULT_PROVIDER, "get_dividends", get_dividends)
    yield y
    set_backtest_clock(None)


def buy(ticker, day, price, shares, stop=None):
    with db._connect() as c:
        c.execute("INSERT INTO positions (ticker, entry_date, entry_price, shares, stop_price, opened_at) VALUES (?,?,?,?,?,'x')",
                  [ticker, day, price, shares, stop])
        db._record_transaction(c, "BUY", ticker, day, price, shares, reason="VCP")
        db._adjust_cash(c, -price * shares)


def sell(ticker, day, price):
    p = next(p for p in db.get_open_positions() if p["ticker"] == ticker)
    n, e = p["shares"], p["entry_price"]
    assert db.insert_trade(ticker, p["entry_date"], e, n, day, price, price * n, (price - e) * n, (price / e - 1) * 100,
                           "STOP_HIT", cash_delta=price * n, remove_position=True)


def table(y):
    ledger = cvx.read_ledger(y["core"])
    live = cvx.is_market_open()
    cutoff, _, marks = cvx.get_marks([p["ticker"] for p in ledger["positions"]], y["bars"], live, {})
    divs, _, _ = cvx.fetch_dividends(sorted({t["ticker"] for t in ledger["transactions"]}))
    return cvx.compare_trades(ledger, y["bars"][XIU], cutoff, marks, divs, live)


def test_switch_by_hand_at_each_cost_level(env):
    xiu = bars(50)
    xiu.loc["2026-11-10", "Close"] = 51.0  # +2% from the entry-day open
    env["bars"][XIU] = xiu
    buy("WIN.TO", "2026-11-03", 10, 100); sell("WIN.TO", "2026-11-10", 11)
    buy("LOSE.TO", "2026-11-03", 20, 50); sell("LOSE.TO", "2026-11-10", 18)
    df, left = table(env)
    df = df.set_index("ticker")
    assert left == [] and df.closed.all()
    assert df.loc["WIN.TO", "no costs"] == pytest.approx(100 - 20)
    assert df.loc["LOSE.TO", "no costs"] == pytest.approx(-100 - 20)
    assert df.loc["WIN.TO", "10/2 bps"] == pytest.approx(80 - 2100 * 0.0012)
    assert df.loc["LOSE.TO", "20/4 bps"] == pytest.approx(-120 - 1900 * 0.0024)


def test_dividend_counts_after_the_entry_day_up_to_the_exit_day(env):
    env["div"]["A.TO"] = paid(d2026_11_03=1.0, d2026_11_10=0.25, d2026_11_11=1.0)
    buy("A.TO", "2026-11-03", 10, 100); sell("A.TO", "2026-11-10", 10)
    df, _ = table(env)
    assert df.dividends.tolist() == [25.0]


def test_parking_is_not_a_trade_and_the_account_adds_up(env, capsys):
    db.park_trade(XIU, "2026-11-02", 50, 100)
    db.park_trade(XIU, "2026-11-03", 50, -40)
    buy("A.TO", "2026-11-03", 10, 200, stop=9)
    buy("LOW.TO", "2026-11-03", 10, 100, stop=9)   # now below its stop: nothing left to lose to it
    buy("BARE.TO", "2026-11-03", 10, 50)
    env["bars"].update({"A.TO": bars(12), "LOW.TO": bars(8), "BARE.TO": bars(10)})
    assert cvx.report(env["core"]) == 0
    out = capsys.readouterr().out
    # cash 3,500 + XIU 3,000 + stocks 2,400 + 800 + 500 = 10,200
    assert "Ledger equity 10,200.00 from 10,000.00: +2.00%" in out
    assert "Largest stock A.TO 23.5%; all 3 stocks 36.3%" in out
    assert "Parked XIU.TO 29.4%; cash 34.3%" in out
    assert "to every initial stop 5.9%" in out     # 200 x (12 - 9) = 600
    assert "No stored stop, not in that figure: BARE.TO" in out
    assert "CLOSED AND OPEN: 3 trades" in out


def test_an_all_xiu_account_matches_xiu_across_an_ex_date(env, capsys):
    adjusted = bars(50)
    adjusted.loc[:"2026-11-09", ["Open", "Close"]] = 49.5   # a 0.50 distribution, ex 11-10
    env["bars"][XIU] = adjusted
    env["div"][XIU] = paid(d2026_11_10=0.5)
    db.park_trade(XIU, "2026-11-02", 50, 200)               # the raw price paid
    cvx.report(env["core"])
    out = capsys.readouterr().out
    assert "Ledger equity 10,000.00 from 10,000.00: +0.00%" in out
    assert "With 100.00 of dividends it was entitled to: +1.00%; XIU total return since 2026-11-02: +1.01%" in out


@pytest.mark.parametrize("lost", ["A.TO", "ETF.TO"])
def test_a_missing_mark_withholds_account_figures_but_not_trades(env, capsys, lost):
    buy("DONE.TO", "2026-11-03", 10, 10); sell("DONE.TO", "2026-11-10", 11)
    buy("A.TO", "2026-11-03", 10, 10, stop=9)
    db.park_trade("ETF.TO", "2026-11-03", 20, 10)
    env["bars"].update({"A.TO": bars(10), "ETF.TO": bars(20)})
    env["bars"][lost] = env["bars"][lost].iloc[:-1]         # no bar at the cutoff
    cvx.report(env["core"])
    out = capsys.readouterr().out
    assert f"No price at the cutoff for {lost}: no account value" in out
    assert "Ledger equity" not in out and "EXPOSURE" not in out
    assert "\nCLOSED: 1 trades compared" in out


def test_missing_xiu_days_leave_the_trade_out_by_name(env):
    env["bars"][XIU] = bars(50).drop(pd.to_datetime(["2026-11-04", "2026-11-11"]))
    buy("IN.TO", "2026-11-04", 10, 10); sell("IN.TO", "2026-11-10", 11)
    buy("OUT.TO", "2026-11-05", 10, 10); sell("OUT.TO", "2026-11-11", 11)
    df, left = table(env)
    assert df.empty
    assert left == ["IN.TO 2026-11-04 (no XIU open on the entry day)", "OUT.TO 2026-11-05 (no XIU price on the exit day)"]


def test_prices_older_than_the_ledger_give_no_account_comparison(env, capsys):
    env["bars"][XIU] = bars(50, last="2026-11-19")
    db.park_trade(XIU, "2026-11-20", 50, 10)
    cvx.report(env["core"])
    out = capsys.readouterr().out
    assert "Prices end 2026-11-19, before the last ledger entry (2026-11-20)" in out and "Ledger equity" not in out


def test_open_session_marks_must_be_in_step_with_xiu(env):
    now = pd.Timestamp("2026-11-20 11:00", tz=TSX_TZ)
    set_backtest_clock(now.to_pydatetime())
    snap = lambda p, age: TodayBar(low=p, close=p, high=p, source="t", completed_at=now - pd.Timedelta(minutes=age))
    env["snaps"] = {XIU: snap(52, 5), "OK.TO": snap(11, 25), "LATE.TO": snap(11, 26)}
    assert cvx.get_marks(["OK.TO", "LATE.TO", "GONE.TO"], env["bars"], True, {}) == (date(2026, 11, 20), pd.Timestamp("2026-11-20 10:50", tz=TSX_TZ), {XIU: 52, "OK.TO": 11})
    # today's forming daily close is not an exit price, but today's open is a valid entry price
    buy("OK.TO", "2026-11-20", 10, 10)
    df, left = table(env)
    assert left == [] and df.xiu.tolist() == [pytest.approx(100 * (52 / 50 - 1))]
    env["snaps"].pop(XIU)
    assert cvx.get_marks(["OK.TO"], env["bars"], True, {})[2] == {}


def test_dividend_answers_empty_failed_and_rate_limited(env, capsys):
    class YFRateLimitError(Exception):
        pass

    env["div"] = {"BAD.TO": TypeError("None has no len()"), "NOTZ.TO": pd.Series(dtype=float, index=pd.DatetimeIndex([]))}
    assert cvx.fetch_dividends(["A.TO", "BAD.TO", "NOTZ.TO", "Z.TO"]) == ({"A.TO": {}, "Z.TO": {}}, ["BAD.TO", "NOTZ.TO"], False)
    env["div"] = {"BAD.TO": YFRateLimitError()}
    assert cvx.fetch_dividends(["A.TO", "BAD.TO", "Z.TO"]) == ({"A.TO": {}}, ["BAD.TO", "Z.TO"], True)

    for t in ("A.TO", "BAD.TO"):
        buy(t, "2026-11-03", 10, 10); sell(t, "2026-11-10", 11)
    cvx.report(env["core"])
    out = capsys.readouterr().out
    assert "BAD.TO 2026-11-03 (no dividend answer)" in out and "rate limit stopped" in out
    assert "Ledger equity" in out and "No comparison with XIU: some dividends are unknown" in out
    assert "No dividends on Yahoo for: A.TO" in out


def test_ranges_resample_whole_weeks_and_repeat():
    same_week = [date(2026, 11, 2), date(2026, 11, 6), date(2026, 11, 9)]
    # +100 and -100 opened in one week always cancel, so the range is zero; split across weeks it is not
    assert cvx.total_range(pd.Series(same_week[:2]), pd.Series([100.0, -100.0]), 1) == (0, 0)
    split = pd.Series([same_week[0], same_week[2]]), pd.Series([100.0, -100.0])
    assert cvx.total_range(*split, 1) == cvx.total_range(*split, 1) == (-200, 200)
    # an empty week in between counts: three weeks are drawn, not two
    gap = pd.Series([date(2026, 11, 2), date(2026, 11, 16)]), pd.Series([100.0, 100.0])
    assert cvx.total_range(*gap, 1) == (0, 300)
    # blocks keep neighbours together: a block as long as the record always returns the whole record
    assert cvx.total_range(*gap, 3) == (200, 200)


def test_the_ledger_is_one_snapshot(env, monkeypatch, capsys):
    calls = []
    real = cvx.read_core
    monkeypatch.setattr(cvx, "read_core", lambda sql, path: calls.append(sql) or real(sql, path))
    buy("A.TO", "2026-11-03", 10, 100, stop=9)
    env["bars"]["A.TO"] = bars(10)
    fetch = cvx.DEFAULT_PROVIDER.download_range

    def sale_during_download(*a, **k):
        sell("A.TO", "2026-11-20", 5)
        return fetch(*a, **k)

    monkeypatch.setattr(cvx.DEFAULT_PROVIDER, "download_range", sale_during_download)
    cvx.report(env["core"])
    out = capsys.readouterr().out
    assert len(calls) == 1
    assert "0 closed trades" in out and "Ledger equity 10,000.00 from 10,000.00" in out


def test_nothing_is_written_and_an_empty_ledger_is_fine(env, capsys, tmp_path):
    assert cvx.report(env["core"]) == 0 and "no trades recorded yet" in capsys.readouterr().out
    assert cvx.report(tmp_path / "none.db") == 1
    buy("A.TO", "2026-11-03", 10, 10); sell("A.TO", "2026-11-10", 11)
    before = env["core"].read_bytes()
    assert cvx.report(env["core"]) == 0
    assert env["core"].read_bytes() == before and [p.name for p in tmp_path.iterdir()] == ["trading.db"]
    env["bars"] = {}
    capsys.readouterr()
    assert cvx.report(env["core"]) == 2
    assert "Ledger: 1 closed trades, +10.00" in capsys.readouterr().out   # still useful without a benchmark


def live_at(env, when, xiu_age=0, **prices):
    now = pd.Timestamp(when, tz=TSX_TZ)
    set_backtest_clock(now.to_pydatetime())
    env["snaps"] = {t: TodayBar(low=p, close=p, high=p, source="t", completed_at=now - pd.Timedelta(minutes=xiu_age)) for t, p in prices.items()}


def test_prices_from_before_a_purchase_the_same_day_give_no_account_value(env, capsys):
    set_backtest_clock(datetime(2026, 11, 20, 9, 45, tzinfo=TSX_TZ))
    db.park_trade(XIU, "2026-11-20", 50, 10)
    live_at(env, "2026-11-20 09:46", xiu_age=6, **{XIU: 50})   # from 09:35-09:40
    cvx.report(env["core"])
    out = capsys.readouterr().out
    assert "latest prices (09:35) may predate the last ledger entry (09:45)" in out and "Ledger equity" not in out
    live_at(env, "2026-11-20 09:52", **{XIU: 50})
    cvx.report(env["core"])
    assert "Ledger equity 10,000.00" in capsys.readouterr().out


def test_a_run_that_crosses_the_close_stays_an_open_session_run(env, monkeypatch, capsys):
    buy("OLD.TO", "2026-11-03", 10, 10)
    set_backtest_clock(datetime(2026, 11, 20, 15, 50, tzinfo=TSX_TZ))
    sell("OLD.TO", "2026-11-20", 11)
    live_at(env, "2026-11-20 15:58", **{XIU: 50})

    def after_the_close(t):
        set_backtest_clock(datetime(2026, 11, 20, 16, 1, tzinfo=TSX_TZ))
        return NONE_PAID

    monkeypatch.setattr(cvx.DEFAULT_PROVIDER, "get_dividends", after_the_close)
    cvx.report(env["core"])
    out = capsys.readouterr().out
    assert "(TSX open, latest snapshot)" in out
    assert "OLD.TO 2026-11-03 (no XIU price on the exit day)" in out   # the 15:58 bar is not a close


def test_no_xiu_snapshot_withholds_an_account_that_holds_parked_xiu(env, capsys):
    db.park_trade(XIU, "2026-11-03", 50, 10)
    live_at(env, "2026-11-20 11:00")
    cvx.report(env["core"])
    out = capsys.readouterr().out
    assert "No price at the cutoff for XIU.TO" in out and "Ledger equity" not in out


def test_a_stock_price_from_before_its_own_purchase_is_no_price(env, capsys):
    set_backtest_clock(datetime(2026, 11, 20, 9, 45, tzinfo=TSX_TZ))
    buy("A.TO", "2026-11-20", 10, 10, stop=9)
    live_at(env, "2026-11-20 09:55", **{XIU: 50, "A.TO": 9.9})
    env["snaps"]["A.TO"].completed_at -= pd.Timedelta(minutes=15)   # its last bar is 09:35-09:40, within 20 minutes of XIU's
    cvx.report(env["core"])
    out = capsys.readouterr().out
    assert "No price at the cutoff for A.TO" in out and "Ledger equity" not in out
    assert "A.TO 2026-11-20 (no price)" in out
