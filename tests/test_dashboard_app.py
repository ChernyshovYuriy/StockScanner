"""
tests/test_dashboard_app.py
============================
Route-level tests for the Flask web dashboard. build_live_positions() and
sell_position() are mocked here (they're covered by their own unit tests in
test_dashboard_positions.py / test_manual_sell.py) — these tests only verify
routing, rendering, and HTTP status mapping.
"""

from __future__ import annotations

import re

import pytest

import db as db_module
from db import get_all_trades, get_transactions, init_db, insert_position, set_cash
from position_monitor import execute_virtual_sells


@pytest.fixture(autouse=True)
def db(tmp_path):
    path = tmp_path / "trading.db"
    init_db(path)
    yield path
    db_module.DB_PATH = tmp_path / "reset.db"


@pytest.fixture(autouse=True)
def no_emails(monkeypatch):
    monkeypatch.setattr("position_monitor.send_transaction_email", lambda **_: None)


@pytest.fixture
def client():
    import dashboard_app
    return dashboard_app.create_app().test_client()


def test_healthz(client):
    resp = client.get("/healthz")
    assert resp.status_code == 200
    assert resp.get_json() == {"ok": True}


def test_monitor_page_renders_when_no_positions(client):
    set_cash(1000.0)
    resp = client.get("/?partial=1")
    assert resp.status_code == 200
    assert b"No open positions" in resp.data


def test_monitor_page_renders_open_position(client, monkeypatch):
    set_cash(1000.0)
    row = {
        "ticker": "RY.TO", "entry_date": "2026-05-01", "entry_price": 42.5,
        "shares": 100.0, "last_close": 45.0, "pnl_%": 5.88, "pnl_$": 250.0,
        "stop_price": 40.0, "R_mult": 1.0, "tdays": 5, "status": "HOLD", "reason": "OK",
    }
    monkeypatch.setattr("dashboard_app.build_live_positions", lambda: [row])

    resp = client.get("/?partial=1")

    assert resp.status_code == 200
    assert b"RY.TO" in resp.data
    assert b"Sell" in resp.data


def test_monitor_page_shows_initial_capital_and_total_equity(client, monkeypatch):
    # 10,000 starting capital, spend 4,250 on a position that's now worth 4,500.
    set_cash(10_000.0)
    insert_position("RY.TO", "2026-05-01", 42.50, 100, cash_delta=-4_250.0)
    row = {
        "ticker": "RY.TO", "entry_date": "2026-05-01", "entry_price": 42.5,
        "shares": 100.0, "last_close": 45.0, "pnl_%": 5.88, "pnl_$": 250.0,
        "stop_price": 40.0, "R_mult": 1.0, "tdays": 5, "status": "HOLD", "reason": "OK",
    }
    monkeypatch.setattr("dashboard_app.build_live_positions", lambda: [row])

    resp = client.get("/?partial=1")
    html = resp.data.decode()

    assert resp.status_code == 200
    assert "$10000.00" in html.replace(",", "")  # initial capital recovered from the ledger
    assert "$5750.00" in html.replace(",", "")   # cash after the buy
    assert "$4500.00" in html.replace(",", "")   # positions value (100 * 45.00)
    assert "$10250.00" in html.replace(",", "")  # total equity (5750 cash + 4500 value)
    assert "+250.00" in html                     # total return since inception (+2.50%)


def test_history_page_renders_trades_and_transactions(client):
    set_cash(0.0)
    insert_position("RY.TO", "2026-05-01", 42.50, 100)
    execute_virtual_sells([{
        "ticker": "RY.TO", "entry_date": "2026-05-01", "entry_price": 42.50,
        "shares": 100.0, "last_close": 45.00, "pnl_$": 250.0, "pnl_%": 5.88,
        "reason": "MANUAL_SELL",
    }])

    resp = client.get("/history")

    assert resp.status_code == 200
    assert b"RY.TO" in resp.data
    assert b"MANUAL_SELL" in resp.data
    assert len(get_all_trades()) == 1
    assert len(get_transactions()) == 2  # BUY + SELL


def test_sell_endpoint_happy_path(client, monkeypatch):
    monkeypatch.setattr(
        "dashboard_app.sell_position",
        lambda ticker, price=None: {"ok": True, "ticker": ticker, "price": 45.0, "source": "5m-intraday",
                                     "pnl_dollars": 250.0, "pnl_pct": 5.88, "funds_state": {}},
    )

    resp = client.post("/api/positions/RY.TO/sell")

    assert resp.status_code == 200
    assert resp.get_json()["ok"] is True


@pytest.mark.parametrize("error,expected_status", [
    ("locked", 409),
    ("no_position", 404),
    ("no_price", 503),
])
def test_sell_endpoint_maps_errors_to_status_codes(client, monkeypatch, error, expected_status):
    monkeypatch.setattr(
        "dashboard_app.sell_position",
        lambda ticker, price=None: {"ok": False, "ticker": ticker, "error": error, "message": "nope"},
    )

    resp = client.post("/api/positions/RY.TO/sell")

    assert resp.status_code == expected_status
    assert resp.get_json()["ok"] is False


def test_sell_endpoint_forwards_manual_price(client, monkeypatch):
    received = {}

    def _fake_sell(ticker, price=None):
        received["ticker"] = ticker
        received["price"] = price
        return {"ok": True, "ticker": ticker, "price": price, "source": "manual",
                "pnl_dollars": -50.0, "pnl_pct": -6.7, "funds_state": {}}

    monkeypatch.setattr("dashboard_app.sell_position", _fake_sell)

    resp = client.post("/api/positions/BLN.TO/sell", json={"price": 8.50})

    assert resp.status_code == 200
    assert received == {"ticker": "BLN.TO", "price": 8.50}
    assert resp.get_json()["source"] == "manual"


@pytest.mark.parametrize("bad_price", ["not-a-number", -5, 0])
def test_sell_endpoint_rejects_invalid_manual_price(client, monkeypatch, bad_price):
    monkeypatch.setattr(
        "dashboard_app.sell_position",
        lambda ticker, price=None: pytest.fail("sell_position should not be called with a bad price"),
    )

    resp = client.post("/api/positions/BLN.TO/sell", json={"price": bad_price})

    assert resp.status_code == 400
    assert resp.get_json()["ok"] is False


def test_momentum_page_shows_sell_button(client, monkeypatch):
    row = {"ticker": "AEM.TO", "entry_date": "2026-09-01", "entry_price": 100.0, "shares": 10,
           "last_close": 110.0, "pnl_%": 10.0, "pnl_$": 100.0, "status": "HOLD"}
    monkeypatch.setattr("dashboard_app.build_momentum_positions", lambda: [row])
    monkeypatch.setattr("dashboard_app.get_momentum_cash", lambda: 1_000.0)
    monkeypatch.setattr("dashboard_app.get_momentum_transactions", lambda: get_transactions())

    resp = client.get("/momentum?partial=1")

    assert resp.status_code == 200
    assert b'data-sell-url="/api/momentum/positions/"' in resp.data
    assert b'data-ticker="AEM.TO"' in resp.data


def test_momentum_sell_endpoint_happy_path_invalidates_cache(client, monkeypatch):
    calls = []
    monkeypatch.setattr("dashboard_app._run_sleeve_sell",
                        lambda sleeve, ticker, price: calls.append((sleeve, ticker, price)) or {"ok": True, "ticker": ticker})
    invalidated = []
    monkeypatch.setattr("dashboard_app.invalidate_momentum_cache", lambda: invalidated.append(1))

    resp = client.post("/api/momentum/positions/AEM.TO/sell", json={"price": 110})

    assert resp.status_code == 200
    assert calls == [("momentum", "AEM.TO", 110.0)]
    assert invalidated == [1]


@pytest.mark.parametrize("sleeve", ["kangaroo", "macro"])
def test_kangaroo_and_macro_sell_endpoints_run_their_sleeve(client, monkeypatch, sleeve):
    calls = []
    monkeypatch.setattr("dashboard_app._run_sleeve_sell",
                        lambda s, ticker, price: calls.append((s, ticker, price)) or {"ok": True, "ticker": ticker})
    invalidated = []
    monkeypatch.setattr(f"dashboard_app.invalidate_{sleeve}_cache", lambda: invalidated.append(1))

    resp = client.post(f"/api/{sleeve}/positions/RY.TO/sell")

    assert resp.status_code == 200
    assert calls == [(sleeve, "RY.TO", None)]
    assert invalidated == [1]


def test_sleeve_sell_endpoint_rejects_unknown_sleeve(client, monkeypatch):
    monkeypatch.setattr("dashboard_app._run_sleeve_sell", lambda *a: 1 / 0)
    resp = client.post("/api/core/positions/RY.TO/sell")
    assert resp.status_code == 404


def test_kangaroo_page_shows_sell_button(client, monkeypatch):
    row = {"ticker": "CNQ.TO", "entry_date": "2026-09-01", "entry_price": 40.0, "shares": 10,
           "last_close": 41.0, "pnl_%": 2.5, "pnl_$": 10.0, "status": "HOLD"}
    monkeypatch.setattr("dashboard_app.build_kangaroo_positions", lambda: [row])
    monkeypatch.setattr("dashboard_app.get_kangaroo_cash", lambda: 1_000.0)
    monkeypatch.setattr("dashboard_app.get_kangaroo_transactions", lambda: get_transactions())
    monkeypatch.setattr("dashboard_app.get_kangaroo_pending_intents", lambda: None)

    resp = client.get("/kangaroo?partial=1")

    assert resp.status_code == 200
    assert b'data-sell-url="/api/kangaroo/positions/"' in resp.data


def test_macro_page_shows_sell_button(client, monkeypatch):
    row = {"ticker": "RY.TO", "entry_date": "2026-09-01", "entry_price": 40.0, "shares": 10,
           "last_close": 41.0, "pnl_%": 2.5, "pnl_$": 10.0, "status": "HOLD"}
    monkeypatch.setattr("dashboard_app.build_macro_positions", lambda: [row])
    monkeypatch.setattr("dashboard_app.get_macro_cash", lambda: 1_000.0)
    monkeypatch.setattr("dashboard_app.get_macro_transactions", lambda: get_transactions())
    monkeypatch.setattr("dashboard_app.get_current_regime", lambda: 1 / 0)

    resp = client.get("/macro?partial=1")

    assert resp.status_code == 200
    assert b'data-sell-url="/api/macro/positions/"' in resp.data


@pytest.mark.parametrize("error,expected_status", [("locked", 409), ("no_position", 404),
                                                     ("no_price", 503), ("failed", 500)])
def test_momentum_sell_endpoint_maps_errors(client, monkeypatch, error, expected_status):
    monkeypatch.setattr("dashboard_app._run_sleeve_sell",
                        lambda sleeve, ticker, price: {"ok": False, "ticker": ticker, "error": error, "message": "nope"})

    resp = client.post("/api/momentum/positions/AEM.TO/sell")

    assert resp.status_code == expected_status


def test_momentum_sell_endpoint_rejects_bad_price(client):
    resp = client.post("/api/momentum/positions/AEM.TO/sell", json={"price": -1})
    assert resp.status_code == 400


def test_run_momentum_sell_runs_cli_in_child_process(monkeypatch):
    import subprocess
    import dashboard_app
    seen = {}

    def _fake_run(cmd, **kwargs):
        seen["cmd"] = cmd
        return subprocess.CompletedProcess(cmd, 0, stdout='{"ok": true, "ticker": "AEM.TO"}\n', stderr="")

    monkeypatch.setattr("dashboard_app.subprocess.run", _fake_run)

    result = dashboard_app._run_sleeve_sell("momentum", "AEM.TO", 110.0)

    assert result == {"ok": True, "ticker": "AEM.TO"}
    assert seen["cmd"][2:] == ["AEM.TO", "--sleeve", "momentum", "--json", "--price", "110.0"]


def test_run_momentum_sell_reports_a_crash(monkeypatch):
    import subprocess
    import dashboard_app
    monkeypatch.setattr("dashboard_app.subprocess.run",
                        lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, stdout="",
                                                                      stderr="Traceback\nIOException: lock\n"))

    result = dashboard_app._run_sleeve_sell("kangaroo", "AEM.TO", None)

    assert result["ok"] is False and result["error"] == "failed"
    assert "IOException: lock" in result["message"]


def test_macro_page_renders_when_no_positions(client, monkeypatch):
    monkeypatch.setattr("dashboard_app.build_macro_positions", lambda: [])
    monkeypatch.setattr("dashboard_app.get_macro_cash", lambda: 10_000.0)
    monkeypatch.setattr("dashboard_app.get_macro_transactions", lambda: get_transactions())
    monkeypatch.setattr(
        "dashboard_app.get_current_regime",
        lambda: {"label": "neutral", "composite": 0, "votes": {}, "detail": {}},
    )

    resp = client.get("/macro?partial=1")

    assert resp.status_code == 200
    assert b"No open positions" in resp.data
    assert b"NEUTRAL" in resp.data


def test_macro_page_shows_regime_label(client, monkeypatch):
    monkeypatch.setattr("dashboard_app.build_macro_positions", lambda: [])
    monkeypatch.setattr("dashboard_app.get_macro_cash", lambda: 10_000.0)
    monkeypatch.setattr("dashboard_app.get_macro_transactions", lambda: get_transactions())
    monkeypatch.setattr(
        "dashboard_app.get_current_regime",
        lambda: {"label": "risk_on", "composite": 2, "votes": {"T10Y2Y": 1, "WALCL": 1}, "detail": {}},
    )

    resp = client.get("/macro?partial=1")
    html = resp.data.decode()

    assert resp.status_code == 200
    assert "RISK_ON" in html
    assert "composite 2" in html


def test_macro_page_degrades_gracefully_when_regime_fetch_fails(client, monkeypatch):
    monkeypatch.setattr("dashboard_app.build_macro_positions", lambda: [])
    monkeypatch.setattr("dashboard_app.get_macro_cash", lambda: 10_000.0)
    monkeypatch.setattr("dashboard_app.get_macro_transactions", lambda: get_transactions())

    def _raise():
        raise RuntimeError("FRED unreachable")
    monkeypatch.setattr("dashboard_app.get_current_regime", _raise)

    resp = client.get("/macro?partial=1")

    assert resp.status_code == 200
    assert b"UNKNOWN" in resp.data


def test_demand_page_renders_when_no_signals(client, monkeypatch):
    monkeypatch.setattr("dashboard_app.build_demand_signals_by_ticker", lambda: {})
    resp = client.get("/demand")
    assert resp.status_code == 200
    assert b"No signals stored yet" in resp.data


def test_demand_page_renders_signals_grouped_by_ticker(client, monkeypatch):
    rows = {
        "MU": [
            {"source": "edgar_insider", "signal_type": "insider_buy", "direction": "bullish",
             "strength": 0.8, "lag_days": 5, "date": "2026-06-05"},
            {"source": "options_flow", "signal_type": "call_put_skew", "direction": "bearish",
             "strength": 0.3, "lag_days": 0, "date": "2026-06-05"},
        ],
    }
    monkeypatch.setattr("dashboard_app.build_demand_signals_by_ticker", lambda: rows)

    resp = client.get("/demand")
    html = resp.data.decode()

    assert resp.status_code == 200
    assert "MU" in html
    # The raw signals are not inlined; /demand fetches them when a row is opened.
    assert "<th>Lag (days)</th>" not in html
    assert 'data-src="/demand/ticker/MU"' in html

    resp = client.get("/demand/ticker/MU")
    html = resp.data.decode()
    assert resp.status_code == 200
    assert "insider_buy" in html
    assert "call_put_skew" in html
    assert "badge-bullish" in html
    assert "badge-bearish" in html
    assert client.get("/demand/ticker/NOPE").status_code == 404


def test_demand_page_folds_signal_rows_under_each_summary(client, monkeypatch):
    rows = {
        "CDE": [{"source": "options_flow", "signal_type": "call_put_skew", "direction": "bearish",
                 "strength": 0.3, "lag_days": 0, "date": "2026-10-08"}],
        "MU": [{"source": "options_flow", "signal_type": "call_put_skew", "direction": "bullish",
                "strength": 0.3, "lag_days": 0, "date": "2026-10-08"},
               {"source": "finra_short_volume", "signal_type": "short_volume_ratio",
                "direction": "neutral", "strength": 1.0, "lag_days": 1, "date": "2026-10-07"}],
    }
    monkeypatch.setattr("dashboard_app.build_demand_signals_by_ticker", lambda: rows)

    html = client.get("/demand").data.decode()

    assert html.count('class="summary-row group-toggle"') == 2
    assert html.count('<tbody class="group">') == 2
    assert html.count('<tr class="detail-row" data-group="1" data-src="/demand/ticker/CDE" hidden>') == 1
    assert html.count('<tr class="detail-row" data-group="2" data-src="/demand/ticker/MU" hidden>') == 1
    # One Direction badge per raw signal in each ticker's fetched sub-table.
    assert client.get("/demand/ticker/CDE").data.decode().count('<td><span class="badge badge-') == 1
    assert client.get("/demand/ticker/MU").data.decode().count('<td><span class="badge badge-') == 2


def test_demand_summary_shows_company_name_and_severity_strip(client, monkeypatch):
    signals = [{"source": "options_flow", "signal_type": "call_put_skew", "direction": "bullish",
                "strength": 0.2, "lag_days": 0, "date": "2026-10-09"},
               {"source": "finra_short_volume", "signal_type": "short_volume_pressure",
                "direction": "bearish", "strength": 0.5, "lag_days": 1, "date": "2026-10-08"}]
    signals += [{"source": "finra_short_volume", "signal_type": "short_volume_ratio",
                 "direction": "neutral", "strength": 1.0, "lag_days": 1, "date": "2026-10-07"}] * 10
    monkeypatch.setattr("dashboard_app.build_demand_signals_by_ticker", lambda: {"C": signals})
    monkeypatch.setattr("dashboard_app.read_company_names", lambda: {"C": "Citigroup Inc"})

    html = client.get("/demand").data.decode()

    assert 'data-sort-value="Citigroup Inc">Citigroup Inc</td>' in html
    strip = html.split('class="severity-strip">')[1].split("</span>\n")[0]
    assert re.sub(r"<[^>]+>", "", strip) == "BSNNNNNNNN"
    # B > N > S per position, so a descending sort puts the most bullish first.
    assert 'data-sort-value="2011111111"' in html


def test_news_watchlist_volumes_endpoint_returns_fetched_volumes(client, monkeypatch):
    """The Inbox table's async volume fill (templates/news_watchlist.html)
    hits this endpoint after the page renders. fetch_volumes() itself is
    a live Yahoo Finance call -- mocked here, same as build_scanner_state
    above, to keep this a routing/response-shape test, not a network test."""
    monkeypatch.setattr(
        "dashboard_app.fetch_volumes",
        lambda tickers: {"AAA.TO": {"current_volume": 5_000_000.0, "average_volume": 2_000_000.0}},
    )
    resp = client.get("/news-watchlist/volumes?tickers=AAA.TO,BBB.TO")
    assert resp.status_code == 200
    assert resp.get_json() == {
        "volumes": {"AAA.TO": {"current_volume": 5_000_000.0, "average_volume": 2_000_000.0}}
    }


def test_news_watchlist_volumes_endpoint_handles_no_tickers(client, monkeypatch):
    monkeypatch.setattr("dashboard_app.fetch_volumes", lambda tickers: {} if not tickers else 1 / 0)
    resp = client.get("/news-watchlist/volumes")
    assert resp.status_code == 200
    assert resp.get_json() == {"volumes": {}}


def _rbc_db(tmp_path):
    from rbc_reports import store as rbc_store
    from rbc_reports.parser import parse_digest
    from test_rbc_reports import SAMPLE
    path = tmp_path / "rbc.db"
    conn = rbc_store.connect(path)
    rbc_store.save_digest(conn, parse_digest(SAMPLE), "a.html", "2026-10-29T19:30")
    conn.close()
    return path


def test_rbc_page_renders_feed_and_ticker_timeline(client, monkeypatch, tmp_path):
    import rbc_dashboard_data
    path = _rbc_db(tmp_path)
    monkeypatch.setattr("dashboard_app.build_rbc_state",
                        lambda **kw: rbc_dashboard_data.build_rbc_state(db_path=path, **kw))
    resp = client.get("/rbc?days=all")
    assert resp.status_code == 200
    # The feed is loaded on demand only.
    assert b"Reports (4)" in resp.data and b"Show reports" in resp.data
    assert b"Industrial Metals Weekly" not in resp.data
    resp = client.get("/rbc?days=all&feed=1")
    assert b"WESCO International" in resp.data
    assert b"Industrial Metals Weekly" in resp.data and b"Show reports" not in resp.data
    resp = client.get("/rbc?ticker=GS")
    assert b"GS \xe2\x80\x94 every RBC report (1)" in resp.data
    assert b"WESCO" not in resp.data


def test_rbc_page_shows_tags_and_filters(client, monkeypatch, tmp_path):
    import rbc_dashboard_data
    from rbc_reports import store as rbc_store
    path = _rbc_db(tmp_path)
    conn = rbc_store.connect(path)
    key = conn.execute("SELECT report_key FROM reports WHERE title LIKE 'Goldman%'").fetchone()[0]
    rbc_store.save_tags(conn, {key: {"report_type": "company", "action": "upgrade", "tone": "bullish",
                                     "rating": "Outperform", "theme": "banks"}}, "test", "2026-10-29T20:00")
    conn.close()
    monkeypatch.setattr("dashboard_app.build_rbc_state",
                        lambda **kw: rbc_dashboard_data.build_rbc_state(db_path=path, **kw))
    resp = client.get("/rbc?days=all&tone=bullish")
    assert resp.status_code == 200
    assert b"Goldman Sachs" in resp.data and b"WESCO" not in resp.data
    assert b"badge-bullish" in resp.data and b"Outperform" in resp.data
    assert b"Themes" in resp.data


def test_rbc_page_shows_candidates(client, monkeypatch, tmp_path):
    import rbc_dashboard_data
    from test_rbc_reports import _priced_db
    path = _rbc_db(tmp_path)
    conn = _priced_db(path)
    from rbc_reports import store as rbc_store
    rbc_store.save_price_context(conn, {"WCC": {
        "as_of": "2026-10-29", "close": 70.0, "high_52w": 100.0, "low_52w": 60.0, "pct_off_high": -0.3,
        "range_pos": 0.25, "ret_20d": 0.1, "above_sma50": 1, "turning_up": 1}}, "2026-10-29T19:40")
    conn.close()
    monkeypatch.setattr("dashboard_app.build_rbc_state", lambda **kw: rbc_dashboard_data.build_rbc_state(
        db_path=path, now=__import__("datetime").datetime(2026, 10, 29, 20, 0), **kw))
    resp = client.get("/rbc?days=all")
    assert resp.status_code == 200
    assert b"Candidates" in resp.data and b"turning up" in resp.data and b"-30.0%" in resp.data
    resp = client.get("/rbc?ticker=WCC")
    assert b"off 52-week high" in resp.data


def test_rbc_page_shows_new_listing_context(client, monkeypatch, tmp_path):
    import rbc_dashboard_data
    from test_rbc_reports import _priced_db
    path = _rbc_db(tmp_path)
    conn = _priced_db(path)
    from rbc_reports import store as rbc_store
    rbc_store.save_price_context(conn, {"WCC": {
        "as_of": "2026-10-29", "close": 70.0, "high_52w": 100.0, "low_52w": 60.0, "pct_off_high": -0.3,
        "range_pos": 0.25, "ret_20d": None, "above_sma50": None, "turning_up": None}}, "2026-10-29T19:40")
    conn.close()
    monkeypatch.setattr("dashboard_app.build_rbc_state", lambda **kw: rbc_dashboard_data.build_rbc_state(
        db_path=path, now=__import__("datetime").datetime(2026, 10, 29, 20, 0), **kw))
    resp = client.get("/rbc?days=all")
    assert resp.status_code == 200
    assert b"new listing" in resp.data and b"below 50d" not in resp.data and b"-30.0%" in resp.data
    resp = client.get("/rbc?ticker=WCC")
    assert b"off its high since listing" in resp.data and b"52-week" not in resp.data.split(b"rbc-price", 1)[1][:400]


def test_rbc_page_shows_track_record(client, monkeypatch, tmp_path):
    import rbc_dashboard_data
    from test_rbc_reports import _priced_db
    from rbc_reports import store as rbc_store
    path = _rbc_db(tmp_path)
    conn = _priced_db(path)
    key = conn.execute("SELECT report_key FROM reports WHERE title LIKE 'WESCO%'").fetchone()[0]
    rbc_store.save_outcomes(conn, {key: {
        "yahoo_symbol": "WCC", "benchmark": "SPY", "entry_date": "2026-10-30", "entry_close": 10.0,
        "off_high": -0.3, "turning_up": 1, "ret_5": 0.05, "bench_5": 0.01, "ret_20": None, "bench_20": None,
        "ret_60": None, "bench_60": None}}, "2026-10-30T19:40")
    conn.close()
    monkeypatch.setattr("dashboard_app.build_rbc_state",
                        lambda **kw: rbc_dashboard_data.build_rbc_state(db_path=path, **kw))
    resp = client.get("/rbc?days=all")
    assert b"Track record" in resp.data and b"+4.0%" in resp.data
    # The group's stocks are not inlined; /rbc fetches them when it is opened.
    assert b"WESCO" not in resp.data.split(b"Track record", 1)[1].split(b"</table>", 1)[0]
    monkeypatch.setattr("dashboard_app.build_rbc_track_group",
                        lambda index: rbc_dashboard_data.build_rbc_track_group(index, db_path=path))
    resp = client.get("/rbc/track/1")
    assert resp.status_code == 200 and b"WESCO" in resp.data and b"+4.0%" in resp.data
    assert client.get("/rbc/track/99").status_code == 404


def test_rbc_page_renders_with_no_db(client, monkeypatch, tmp_path):
    import rbc_dashboard_data
    monkeypatch.setattr("dashboard_app.build_rbc_state",
                        lambda **kw: rbc_dashboard_data.build_rbc_state(db_path=tmp_path / "none.db", **kw))
    resp = client.get("/rbc")
    assert resp.status_code == 200
    assert b"No reports yet" in resp.data


def test_rbc_fetch_button_reports_result(client, monkeypatch):
    monkeypatch.setattr("dashboard_app.rbc_run_collector", lambda run_id, **kw: {
        "fetch": {"configured": True, "messages": 3, "saved": ["a.html"], "existing": 2, "skipped": 0},
        "ingest": {"digests": 3, "reports_new": 99, "reports_seen": 300, "files": 3, "skipped": []}})
    resp = client.post("/rbc/ingest")
    assert resp.status_code == 302
    assert "99+new+report" in resp.headers["Location"] or "99%20new%20report" in resp.headers["Location"]


def test_rbc_fetch_button_reports_unconfigured_gmail(client, monkeypatch):
    monkeypatch.setattr("dashboard_app.rbc_run_collector", lambda run_id, **kw: {
        "fetch": {"configured": False, "messages": 0, "saved": [], "existing": 0, "skipped": 0},
        "ingest": None})
    resp = client.post("/rbc/ingest")
    assert "not+configured" in resp.headers["Location"] or "not%20configured" in resp.headers["Location"]


def test_scanner_page_renders_when_no_rows(client, monkeypatch):
    monkeypatch.setattr("dashboard_app.build_scanner_state", lambda: {"rows": [], "run_date": None})
    resp = client.get("/scanner")
    assert resp.status_code == 200
    assert b"Nothing scanned yet" in resp.data
    # No rows -- the "Screen & sort" panel (which needs a row set to act on)
    # stays out of the page entirely rather than rendering an empty shell.
    assert b"scanner-rows-data" not in resp.data


def test_scanner_page_renders_a_row(client, monkeypatch):
    row = {
        "ticker": "AAA.TO", "price": 12.34, "pct_chg": 1.5,
        "ma22": 12.0, "ma50": 11.5, "ma200": 10.0,
        "ma_slope": "Rising", "price_vs_ma": "Above", "value_zone": "In Zone",
        "macd_hist": 0.05, "macd_cross": "Bull", "macd_hist_slope": "Rising",
        "trend_health": "Safe", "macd_hist_extreme": "No", "macd_hist_divergence": "None",
        "adx": 28.0, "di_bias": "Bull", "adx_trend": "Rising", "adx_regime": "Trending", "atr_pct": 2.1,
        "rsi": 55.0, "rsi_zone": "Neutral", "rsi_divergence": "None",
        "stoch_k": 60.0, "stoch_zone": "Neutral", "stoch_divergence": "None",
        "volume_vs_avg": "Normal", "obv_trend": "Rising", "obv_divergence": "None",
        "ad_trend": "Rising", "ad_divergence": "None",
        "force_short_zone": "Negative", "force_long_bias": "Bull", "force_long_divergence": "None",
        "impulse_daily": "Green", "impulse_weekly": "Blue",
        "weekly_trend": "Up", "daily_trend": "Down", "triple_screen": "Go long setup",
        "badges": {
            "ma_slope": "badge-bullish", "price_vs_ma": "badge-bullish",
            "macd_cross": "badge-bullish", "macd_hist_slope": "badge-bullish",
            "trend_health": "badge-bullish", "macd_hist_extreme": "badge-neutral",
            "macd_hist_divergence": "badge-neutral", "di_bias": "badge-bullish",
            "adx_trend": "badge-bullish", "adx_regime": "badge-neutral",
            "rsi_zone": "badge-neutral", "rsi_divergence": "badge-neutral",
            "stoch_zone": "badge-neutral", "stoch_divergence": "badge-neutral",
            "volume_vs_avg": "badge-neutral", "obv_trend": "badge-bullish",
            "obv_divergence": "badge-neutral", "ad_trend": "badge-bullish",
            "ad_divergence": "badge-neutral", "force_short_zone": "badge-bearish",
            "force_long_bias": "badge-bullish", "force_long_divergence": "badge-neutral",
            "impulse_daily": "badge-bullish", "impulse_weekly": "badge-impulse-blue",
            "weekly_trend": "badge-bullish", "daily_trend": "badge-bearish",
            "triple_screen": "badge-bullish",
        },
        "glyphs": {
            "ma_slope": "▲", "macd_hist_slope": "▲", "adx_trend": "▲",
            "obv_trend": "▲", "ad_trend": "▲", "weekly_trend": "▲", "daily_trend": "▼",
        },
    }
    monkeypatch.setattr("dashboard_app.build_scanner_state",
                         lambda: {"rows": [row], "run_date": "2026-09-15"})

    resp = client.get("/scanner")
    html = resp.data.decode()

    assert resp.status_code == 200
    assert "AAA.TO" in html
    assert "2026-09-15" in html
    assert "Go long setup" in html
    assert "badge-impulse-blue" in html

    # "Screen & sort" panel: the row/column JSON blobs scanner_board.js
    # reads, and the ticker's own row carries the data-ticker key the JS
    # uses to find and reorder it.
    assert 'id="scanner-rows-data"' in html
    assert 'id="scanner-columns-data"' in html
    assert 'data-ticker="AAA.TO"' in html
    assert "Triple Screen" in html  # one of scanner_criteria_columns()'s dropdown labels


def test_scanner_page_end_to_end_with_a_real_computed_row(client, monkeypatch, tmp_path):
    """Exercises the full compute_row() -> store.upsert_rows() ->
    scanner_dashboard_data -> template path with real data, rather than a
    hand-typed row dict -- catches a field-name mismatch between row.py
    and scanner.html that a hand-typed fixture (see the test above) could
    otherwise hide."""
    import numpy as np
    import pandas as pd

    from scanner_board import row as row_mod
    from scanner_board import store as scanner_store
    from scanner_board.weekly import resample_ohlcv_weekly

    idx = pd.bdate_range("2023-01-02", periods=260)
    rng = np.random.default_rng(4)
    close = 100 + np.cumsum(0.05 + rng.normal(0, 0.3, 260))
    high = close + np.abs(rng.normal(0.2, 0.1, 260))
    low = close - np.abs(rng.normal(0.2, 0.1, 260))
    open_ = close - rng.normal(0, 0.1, 260)
    volume = np.abs(rng.normal(100_000, 10_000, 260))
    daily = pd.DataFrame(
        {"Open": open_, "High": high, "Low": low, "Close": close, "Volume": volume}, index=idx)
    weekly = resample_ohlcv_weekly(daily)
    computed = row_mod.compute_row("REAL.TO", daily, weekly)

    db_path = tmp_path / "scanner_board_e2e.db"
    conn = scanner_store.connect(db_path)
    scanner_store.upsert_rows(conn, "2026-09-15", [computed], updated_at="2026-09-15T17:15:00")
    conn.close()

    monkeypatch.setattr("scanner_dashboard_data.SCANNER_BOARD_DB_PATH", db_path)
    monkeypatch.setattr("scanner_dashboard_data._cache", {"ts": 0.0, "state": None})

    resp = client.get("/scanner")
    assert resp.status_code == 200
    assert "REAL.TO" in resp.data.decode()


def test_macro_page_explains_strategy_with_live_config_values(client, monkeypatch):
    from config import MACRO_MAX_POSITIONS, MACRO_RISK_PER_TRADE_PCT
    monkeypatch.setattr("dashboard_app.build_macro_positions", lambda: [])
    monkeypatch.setattr("dashboard_app.get_macro_cash", lambda: 10_000.0)
    monkeypatch.setattr("dashboard_app.get_macro_transactions", lambda: get_transactions())
    monkeypatch.setattr(
        "dashboard_app.get_current_regime",
        lambda: {"label": "neutral", "composite": 0, "votes": {}, "detail": {}},
    )

    html = client.get("/macro").data.decode()

    assert "What this strategy does" in html
    assert f"at most {MACRO_MAX_POSITIONS} positions" in html
    assert f"risking {MACRO_RISK_PER_TRADE_PCT:g}% of the account" in html
    assert "Triple Screen</a>" not in html  # tracker tab removed 2026-10


def test_kangaroo_page_explains_strategy_with_live_config_values(client, monkeypatch):
    from config import (
        KANGAROO_MAX_HOLD_DAYS, KANGAROO_MAX_POSITIONS, KANGAROO_RISK_PER_TRADE_PCT, KANGAROO_RR_TARGET,
    )
    monkeypatch.setattr("dashboard_app.build_kangaroo_positions", lambda: [])
    monkeypatch.setattr("dashboard_app.get_kangaroo_cash", lambda: 10_000.0)
    monkeypatch.setattr("dashboard_app.get_kangaroo_transactions", lambda: get_transactions())
    monkeypatch.setattr("dashboard_app.get_kangaroo_pending_intents", lambda: None)

    resp = client.get("/kangaroo")
    html = resp.data.decode()

    assert resp.status_code == 200
    assert "What this strategy does" in html
    assert f"within\n      {KANGAROO_MAX_HOLD_DAYS} trading days" in html
    assert f"{KANGAROO_RR_TARGET:g}× that risk" in html
    assert f"Up to {KANGAROO_MAX_POSITIONS} positions" in html
    assert f"{KANGAROO_RISK_PER_TRADE_PCT:g}% of the account" in html


def test_triple_screen_tracker_page_is_gone(client):
    """The Triple Screen tracker service was removed 2026-10; its tab and
    route must not come back with a dangling DB/module behind them."""
    assert client.get("/triple-screen").status_code == 404


def test_news_watchlist_page_renders_the_analyst_read(client, monkeypatch):
    """The analyst block (templates/news_watchlist.html's analysis_block
    macro) renders for both an Inbox and a Watching row, and is absent for
    an item with no analysis."""
    analysis = {"verdict": "bearish", "trend": "deteriorating", "confidence": "high",
                "verdict_reason": "Raise priced 30% below market.",
                "key_figures": ["Revenue $1.2M vs $0.8M"],
                "dilution": {"level": "significant", "detail": "+25% of shares"},
                "red_flags": ["going concern"], "positives": []}
    base = dict(company="Acme", category="financing", materiality="high", summary="s",
                source_link=None, flagged_at="2026-10-03", flag_price=0.5, latest_price=0.5,
                pct_change=0.0, days_since_flagged=0, flagged_date="2026-10-03",
                flagged_time="09-00", quote_link="https://x", created_at="2026-10-03T09:00:00",
                current_volume=None, average_volume=None, price_history=[], note=None)
    state = {"inbox": [dict(base, id=1, ticker="ACME.V", status="inbox", analysis=analysis),
                       dict(base, id=2, ticker="PLAIN.V", status="inbox", analysis=None)],
             "watching": [dict(base, id=3, ticker="WAT.V", status="watching", analysis=analysis)],
             "dismissed": []}
    monkeypatch.setattr("dashboard_app.build_news_watchlist_state", lambda: state)
    resp = client.get("/news-watchlist")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert html.count('class="nw-analysis"') == 2
    assert "nw-verdict-bearish" in html
    assert "Raise priced 30% below market." in html
    assert "+25% of shares" in html and "going concern" in html


@pytest.mark.parametrize("path", ["/", "/momentum", "/kangaroo", "/macro"])
def test_position_tab_first_render_skips_live_prices(client, monkeypatch, path):
    """The first render is the shell: no Yahoo-backed build_*() call at all,
    just a placeholder that dashboard.js swaps for the ?partial=1 render."""
    def _boom():
        raise AssertionError("live prices fetched on the first render")
    for name in ("build_live_positions", "build_parked_holdings", "build_momentum_positions",
                 "build_kangaroo_positions", "build_macro_positions", "get_current_regime"):
        monkeypatch.setattr(f"dashboard_app.{name}", _boom)

    html = client.get(path).data.decode()

    assert 'id="live-section"' in html
    assert f'data-live-src="{path}?partial=1"' in html
    assert "Loading live prices" in html
    assert "Sell</button>" not in html


def test_minervini_page_renders_when_empty(client, monkeypatch):
    monkeypatch.setattr("dashboard_app.build_minervini_state", lambda: {"rows": [], "session": None})
    resp = client.get("/minervini")
    assert resp.status_code == 200
    assert b"No setups this week" in resp.data and b"Not scanned yet" in resp.data


def test_minervini_page_renders_rows(client, monkeypatch):
    from minervini_dashboard_data import describe
    base = {"ticker": "ACO-X.TO", "signal": "2026-11-24", "expires": "2026-12-01", "pivot": 90.01, "stop": 86.45,
            "target": 108.01, "last": 87.9, "rank": 0.95, "rest": 9, "state": "waiting", "state_date": None, "entry": None}
    rows = [describe(base), describe({**base, "ticker": "KXS.TO", "state": "bought", "state_date": "2026-11-25",
                                      "entry": 91.0, "last": 92.0})]
    monkeypatch.setattr("dashboard_app.build_minervini_state", lambda: {"rows": rows, "session": "2026-11-25"})

    html = client.get("/minervini").data.decode()

    assert "ACO-X.TO" in html and "Waiting for entry" in html
    assert "90.01" in html and "86.45" in html and "108.01" in html
    assert "Entry hit" in html and "+1.1%" in html
    assert "Last scan: 2026-11-25" in html


def test_minervini_page_survives_a_locked_database(client, monkeypatch):
    import sqlite3

    def boom():
        raise sqlite3.OperationalError("locked")
    monkeypatch.setattr("dashboard_app.build_minervini_state", boom)
    resp = client.get("/minervini")
    assert resp.status_code == 200 and b"temporarily unavailable" in resp.data


def test_minervini_page_defers_then_adds_live_prices(client, monkeypatch):
    from minervini_dashboard_data import describe
    row = describe({"ticker": "ACO-X.TO", "signal": "2026-11-25", "expires": "2026-12-02", "pivot": 90.01, "stop": 86.45,
                    "target": 108.01, "last": 89.44, "rank": 0.95, "rest": 9, "state": "waiting", "state_date": None, "entry": None})
    monkeypatch.setattr("dashboard_app.build_minervini_state", lambda: {"rows": [row], "session": "2026-12-01"})
    monkeypatch.setattr("dashboard_app.live_tickers", lambda state: ["ACO-X.TO"])
    monkeypatch.setattr("dashboard_app.add_live", lambda state: {**state, "rows": [{**row, "words": "Entry hit today", "live": True}],
                                                                  "live_at": "11:00"})

    first = client.get("/minervini").data.decode()
    assert 'data-live-src="/minervini?partial=1"' in first and "Loading live prices" in first
    assert "Waiting for entry" in first

    live = client.get("/minervini?partial=1").data.decode()
    assert "data-live-src" not in live and "Live prices at 11:00 ET" in live and "Entry hit today" in live
