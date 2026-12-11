"""
dashboard_app.py
=================
Read/write web dashboard for the trading system: shows live open positions
(Monitor), trade history + transaction ledger (History), and lets a human
close a position at market price via manual_sell.sell_position().

LAN-only, no authentication — deliberate choice for a home-network Jetson
deployment; anyone on the LAN can view and sell.

Local dev:
    python dashboard_app.py
    curl localhost:8080/healthz

Deployed on the Jetson via system/stockscanner-dashboard.service, which runs
this same entrypoint under Waitress (pure-Python WSGI server, no C-extension
build step on ARM).
"""

from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
import time
import uuid
from datetime import date
from pathlib import Path
from typing import Any, Callable

import duckdb
from flask import Flask, jsonify, redirect, render_template, request, url_for

from concurrent_utils import acquire_lock
from config import (
    DASHBOARD_HOST,
    DASHBOARD_PORT,
    KANGAROO_MAX_HOLD_DAYS,
    KANGAROO_MAX_POSITIONS,
    KANGAROO_RISK_PER_TRADE_PCT,
    KANGAROO_RR_TARGET,
    MACRO_MAX_POSITIONS,
    MACRO_RISK_PER_TRADE_PCT,
    RBC_REPORTS_DIR,
)
from conviction_dashboard_data import build_conviction_view
from conviction_watchlist import quality_filter as conviction_quality_filter
from conviction_watchlist.entry_screener import refresh_and_save as conviction_refresh_candidates
from conviction_watchlist.holdings_store import add_holding as conviction_add_holding
from conviction_watchlist.holdings_store import remove_holding as conviction_remove_holding
from conviction_watchlist.settings import save_settings as conviction_save_settings
from dashboard_positions import build_live_positions, build_parked_holdings
from db import get_all_trades, get_cash, get_transactions
from demand_dashboard_data import build_demand_signals_by_ticker, read_company_names
from demand_signals.summary import summarize_all
from kangaroo_dashboard_data import (
    build_kangaroo_positions,
    get_kangaroo_cash,
    get_kangaroo_pending_intents,
    get_kangaroo_transactions,
    invalidate_kangaroo_cache,
)
from macro_dashboard_data import (
    build_macro_positions,
    get_current_regime,
    get_macro_cash,
    get_macro_transactions,
    invalidate_macro_cache,
)
from manual_sell import get_market_price, sell_position
from momentum_dashboard_data import (
    build_momentum_positions,
    get_momentum_cash,
    get_momentum_transactions,
    invalidate_momentum_cache,
)
from news_watchlist import store as news_watchlist_store
from news_watchlist_dashboard_data import (
    build_news_watchlist_state, build_quote_link, fetch_ticker_volume, fetch_volumes,
    format_volume_compact, invalidate_news_watchlist_cache,
)
from breakouts_dashboard_data import add_live as breakouts_add_live
from breakouts_dashboard_data import build_breakouts_state
from breakouts_dashboard_data import live_tickers as breakouts_live_tickers
from minervini_dashboard_data import add_live, build_minervini_state, live_tickers
from rbc_dashboard_data import ACTION_GROUPS as RBC_ACTION_GROUPS
from rbc_dashboard_data import TAG_FILTERS as RBC_TAG_FILTERS
from rbc_dashboard_data import build_rbc_state, build_rbc_track_group
from rbc_reports_service import run_collector as rbc_run_collector
from scanner_dashboard_data import build_scanner_state, scanner_criteria_columns
from scanner_pipeline import run_pipeline as run_scanner_pipeline
from time_utils import market_now, market_today_str
from volume_spike_scanner import scan_volume_spikes

_ERROR_STATUS = {
    "locked": 409,
    "no_position": 404,
    "no_price": 503,
    "already_closed": 409,
}

MANUAL_SELL_SCRIPT = Path(__file__).resolve().parent / "manual_sell.py"
SLEEVE_SELL_TIMEOUT_SECONDS = 120

# Sleeves whose tab has a Sell button -> the cache to drop after a sale.
_SLEEVE_CACHE_INVALIDATORS = {
    "momentum": lambda: invalidate_momentum_cache(),
    "kangaroo": lambda: invalidate_kangaroo_cache(),
    "macro": lambda: invalidate_macro_cache(),
}


def _run_sleeve_sell(sleeve: str, ticker: str, price: float | None) -> dict:
    """Sell from a non-core sleeve in a child process (manual_sell.py
    --sleeve <sleeve> --json): db.py's global DB_PATH stays on the core DB
    in this process, so an in-process sleeve sell would race the core
    sleeve's reads and sells."""
    cmd = [sys.executable, str(MANUAL_SELL_SCRIPT), ticker, "--sleeve", sleeve, "--json"]
    if price is not None:
        cmd += ["--price", str(price)]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              timeout=SLEEVE_SELL_TIMEOUT_SECONDS, cwd=MANUAL_SELL_SCRIPT.parent)
    except subprocess.TimeoutExpired:
        return {"ok": False, "ticker": ticker, "error": "failed",
                "message": f"Sell of {ticker} timed out — check the tab before retrying."}
    lines = proc.stdout.strip().splitlines()
    try:
        return json.loads(lines[-1])
    except (IndexError, ValueError):
        tail = proc.stderr.strip().splitlines()[-1:] or ["no output"]
        return {"ok": False, "ticker": ticker, "error": "failed",
                "message": f"Sell of {ticker} failed: {tail[0]}"}


def _compute_initial_capital(cash: float, transactions) -> float:
    """Derive starting capital from the current cash balance and the
    all-time BUY/SELL ledger: cash_now = initial - buys + sells, so
    initial = cash_now + buys - sells. db.py has no separate "initial
    capital" field — set_cash() is only ever called once, at first-time
    setup (see CLAUDE.md), so this holds as long as cash was never manually
    adjusted again after go-live."""
    if transactions.empty:
        return cash
    buys = transactions.loc[transactions["side"] == "BUY", "amount"].sum()
    sells = transactions.loc[transactions["side"] == "SELL", "amount"].sum()
    return cash + buys - sells


def _read_with_retry(fn: Callable[[], Any], retries: int = 2, backoff: float = 0.3) -> Any:
    """Best-effort retry for a DB read that lands on DuckDB's writer lock
    while a scheduled service (main/buy/monitor) is mid-write. db.py itself
    is left unchanged; this wrapper only exists here because the dashboard
    reads far more often (continuous polling) than the old world (4 short
    runs a day)."""
    last_exc: Exception | None = None
    for attempt in range(retries + 1):
        try:
            return fn()
        except (duckdb.Error, OSError) as exc:
            last_exc = exc
            if attempt < retries:
                time.sleep(backoff)
    raise last_exc  # noqa: B904 — re-raising the last captured DB error as-is


def _deferred() -> bool:
    """True for a position tab's first render: the page shell without live
    prices, which needs no Yahoo call so it opens at once. dashboard.js then
    fetches the same URL with ?partial=1 -- the full render, live prices
    included -- and swaps its #live-section into the page."""
    return "partial" not in request.args


def create_app() -> Flask:
    """Build the Flask app. Does not call init_db() itself — the caller
    (the __main__ entrypoint below, or a test fixture) is responsible for
    that, since db.init_db()'s bare (no-arg) form always resets DB_PATH back
    to the production default, which would clobber a test's tmp_path DB if
    called again in here."""
    app = Flask(__name__)
    app.jinja_env.filters["volfmt"] = format_volume_compact

    @app.get("/healthz")
    def healthz():
        return jsonify({"ok": True})

    @app.get("/")
    def monitor():
        if _deferred():
            return render_template("monitor.html", deferred=True)
        try:
            rows = _read_with_retry(build_live_positions)
            cash = _read_with_retry(get_cash)
            transactions = _read_with_retry(get_transactions)
            parked = _read_with_retry(build_parked_holdings)
            error = None
        except (duckdb.Error, OSError):
            rows, cash, transactions, parked = [], None, None, []
            error = "Database temporarily unavailable — retrying on next refresh."
        parked_value = sum(p["value"] for p in parked) if parked else None

        total_pnl = None
        market_value = None
        initial_capital = None
        total_equity = None
        total_return = None
        total_return_pct = None

        if rows:
            total_pnl = sum(
                row["pnl_$"] for row in rows if isinstance(row.get("pnl_$"), (int, float))
            )
            market_value = sum(
                row["last_close"] * row["shares"] for row in rows
                if isinstance(row.get("last_close"), (int, float)) and isinstance(row.get("shares"), (int, float))
            )
        if cash is not None:
            # Parked idle cash (idle_cash.py) is part of equity; its PARK/UNPARK
            # BUY/SELL rows keep _compute_initial_capital()'s ledger identity.
            total_equity = cash + (market_value or 0.0) + (parked_value or 0.0)
        if cash is not None and transactions is not None:
            initial_capital = _compute_initial_capital(cash, transactions)
        if total_equity is not None and initial_capital:
            total_return = total_equity - initial_capital
            total_return_pct = (total_equity / initial_capital - 1.0) * 100.0

        return render_template(
            "monitor.html",
            rows=rows,
            cash=cash,
            parked=parked,
            parked_value=parked_value,
            total_pnl=total_pnl,
            market_value=market_value,
            initial_capital=initial_capital,
            total_equity=total_equity,
            total_return=total_return,
            total_return_pct=total_return_pct,
            error=error,
        )

    @app.get("/momentum")
    def momentum():
        """View of the momentum sleeve (separate DB/capital — see config.py
        MOMENTUM_* and momentum_dashboard_data.py). Its Sell button posts to
        /api/momentum/positions/<ticker>/sell, which sells in a child
        process: db.py's global DB_PATH means an in-process sell sharing
        this process with the core sleeve's would race between the two DBs."""
        if _deferred():
            return render_template("momentum_monitor.html", deferred=True)
        try:
            rows = _read_with_retry(build_momentum_positions)
            cash = _read_with_retry(get_momentum_cash)
            transactions = _read_with_retry(get_momentum_transactions)
            error = None
        except (duckdb.Error, OSError):
            rows, cash, transactions = [], None, None
            error = "Database temporarily unavailable — retrying on next refresh."

        total_pnl = None
        market_value = None
        initial_capital = None
        total_equity = None
        total_return = None
        total_return_pct = None

        if rows:
            total_pnl = sum(
                row["pnl_$"] for row in rows if isinstance(row.get("pnl_$"), (int, float))
            )
            market_value = sum(
                row["last_close"] * row["shares"] for row in rows
                if isinstance(row.get("last_close"), (int, float)) and isinstance(row.get("shares"), (int, float))
            )
        if cash is not None:
            total_equity = cash + (market_value or 0.0)
        if cash is not None and transactions is not None:
            initial_capital = _compute_initial_capital(cash, transactions)
        if total_equity is not None and initial_capital:
            total_return = total_equity - initial_capital
            total_return_pct = (total_equity / initial_capital - 1.0) * 100.0

        return render_template(
            "momentum_monitor.html",
            rows=rows,
            cash=cash,
            total_pnl=total_pnl,
            market_value=market_value,
            initial_capital=initial_capital,
            total_equity=total_equity,
            total_return=total_return,
            total_return_pct=total_return_pct,
            error=error,
        )

    @app.get("/kangaroo")
    def kangaroo():
        """View of the Kangaroo Tail sleeve (separate DB/capital —
        see config.py KANGAROO_* and kangaroo_dashboard_data.py). Its Sell
        button sells in a child process, same as /momentum's."""
        if _deferred():
            return render_template(
                "kangaroo_monitor.html", deferred=True, rr_target=KANGAROO_RR_TARGET,
                max_hold_days=KANGAROO_MAX_HOLD_DAYS, risk_pct=KANGAROO_RISK_PER_TRADE_PCT,
                max_positions=KANGAROO_MAX_POSITIONS,
            )
        try:
            rows = _read_with_retry(build_kangaroo_positions)
            cash = _read_with_retry(get_kangaroo_cash)
            transactions = _read_with_retry(get_kangaroo_transactions)
            pending = _read_with_retry(get_kangaroo_pending_intents)
            pending = pending.to_dict("records") if pending is not None and not pending.empty else []
            error = None
        except (duckdb.Error, OSError):
            rows, cash, transactions, pending = [], None, None, []
            error = "Database temporarily unavailable — retrying on next refresh."

        total_pnl = None
        market_value = None
        initial_capital = None
        total_equity = None
        total_return = None
        total_return_pct = None

        if rows:
            total_pnl = sum(
                row["pnl_$"] for row in rows if isinstance(row.get("pnl_$"), (int, float))
            )
            market_value = sum(
                row["last_close"] * row["shares"] for row in rows
                if isinstance(row.get("last_close"), (int, float)) and isinstance(row.get("shares"), (int, float))
            )
        if cash is not None:
            total_equity = cash + (market_value or 0.0)
        if cash is not None and transactions is not None:
            initial_capital = _compute_initial_capital(cash, transactions)
        if total_equity is not None and initial_capital:
            total_return = total_equity - initial_capital
            total_return_pct = (total_equity / initial_capital - 1.0) * 100.0

        return render_template(
            "kangaroo_monitor.html",
            rows=rows,
            pending=pending,
            cash=cash,
            total_pnl=total_pnl,
            market_value=market_value,
            initial_capital=initial_capital,
            total_equity=total_equity,
            total_return=total_return,
            total_return_pct=total_return_pct,
            error=error,
            rr_target=KANGAROO_RR_TARGET,
            max_hold_days=KANGAROO_MAX_HOLD_DAYS,
            risk_pct=KANGAROO_RISK_PER_TRADE_PCT,
            max_positions=KANGAROO_MAX_POSITIONS,
        )

    @app.get("/macro")
    def macro():
        """View of the macro conviction sleeve (separate DB/capital
        — see config.py MACRO_* and macro_dashboard_data.py). Its Sell button
        sells in a child process, same as /momentum's."""
        if _deferred():
            return render_template(
                "macro_monitor.html", deferred=True,
                risk_pct=MACRO_RISK_PER_TRADE_PCT, max_positions=MACRO_MAX_POSITIONS,
            )
        try:
            rows = _read_with_retry(build_macro_positions)
            cash = _read_with_retry(get_macro_cash)
            transactions = _read_with_retry(get_macro_transactions)
            error = None
        except (duckdb.Error, OSError):
            rows, cash, transactions = [], None, None
            error = "Database temporarily unavailable — retrying on next refresh."

        # get_current_regime() makes a live HTTP call (through macro_regime.py's
        # CachedClient, cache-keyed by day) — _read_with_retry is typed for
        # duckdb.Error/OSError, not requests exceptions, so this gets its own
        # try/except rather than reusing that wrapper.
        try:
            regime = get_current_regime()
        except Exception:
            regime = {"label": "unknown", "composite": None, "votes": {}, "detail": {"error": "unavailable"}}

        total_pnl = None
        market_value = None
        initial_capital = None
        total_equity = None
        total_return = None
        total_return_pct = None

        if rows:
            total_pnl = sum(
                row["pnl_$"] for row in rows if isinstance(row.get("pnl_$"), (int, float))
            )
            market_value = sum(
                row["last_close"] * row["shares"] for row in rows
                if isinstance(row.get("last_close"), (int, float)) and isinstance(row.get("shares"), (int, float))
            )
        if cash is not None:
            total_equity = cash + (market_value or 0.0)
        if cash is not None and transactions is not None:
            initial_capital = _compute_initial_capital(cash, transactions)
        if total_equity is not None and initial_capital:
            total_return = total_equity - initial_capital
            total_return_pct = (total_equity / initial_capital - 1.0) * 100.0

        return render_template(
            "macro_monitor.html",
            rows=rows,
            cash=cash,
            total_pnl=total_pnl,
            market_value=market_value,
            initial_capital=initial_capital,
            total_equity=total_equity,
            total_return=total_return,
            total_return_pct=total_return_pct,
            regime=regime,
            error=error,
            risk_pct=MACRO_RISK_PER_TRADE_PCT,
            max_positions=MACRO_MAX_POSITIONS,
        )

    @app.get("/demand")
    def demand():
        """Read-only view of demand_signals.db (EDGAR insider buys + FINRA
        dark-pool ratio + options-flow proxy, normalized — see
        demand_signals/__init__.py). No action here: this
        is a display layer over what demand_signals_service.py has already
        populated, never a trigger for a fetch or a trade."""
        try:
            rows = _read_with_retry(build_demand_signals_by_ticker)
            error = None
        except (sqlite3.Error, OSError):
            rows = {}
            error = "Database temporarily unavailable — retrying on next refresh."

        summaries = summarize_all(rows)
        return render_template(
            "demand_signals.html", rows=rows, summaries=summaries,
            names=read_company_names(), error=error,
        )

    @app.get("/demand/ticker/<ticker>")
    def demand_ticker(ticker: str):
        """One ticker's raw signals, fetched by /demand when its row is
        opened (inlining every ticker's history made the page ~10 MB)."""
        try:
            signals = _read_with_retry(build_demand_signals_by_ticker).get(ticker)
        except (sqlite3.Error, OSError):
            return "Database temporarily unavailable — try again shortly.", 503
        if signals is None:
            return "No signals for this ticker.", 404
        return render_template("demand_signal_rows.html", signals=signals)

    @app.get("/scanner")
    def scanner():
        """Read-only view of the Ticker Indicator Board (see
        scanner_board/PLAN.md): a display layer over whatever
        scanner_pipeline.py has last computed -- no buy/sell/capital
        action, same as /demand. The one action available is the
        "Fetch Fresh Data" button below, which runs that same pipeline
        on demand (see /scanner/refresh) rather than waiting for its
        17:15 ET scheduled run."""
        try:
            state = _read_with_retry(build_scanner_state)
            error = request.args.get("error")
        except (sqlite3.Error, OSError):
            state = {"rows": [], "run_date": None}
            error = "Database temporarily unavailable — retrying on next refresh."

        return render_template(
            "scanner.html", rows=state["rows"], run_date=state["run_date"], error=error,
            criteria_columns=scanner_criteria_columns(),
        )

    @app.get("/minervini")
    def minervini():
        """Read-only view of this week's Minervini setups (see
        research/minervini/LIVE_PLAN.md): a display layer over what the
        evening scan stored -- nothing here places an order."""
        try:
            state = _read_with_retry(build_minervini_state)
            error = None
        except (sqlite3.Error, OSError):
            state = {"rows": [], "session": None}
            error = "Database temporarily unavailable — retrying on next refresh."

        # Between the open and tonight's scan, the stored table renders at
        # once and dashboard.js swaps in the one with today's prices.
        deferred = bool(live_tickers(state)) and _deferred()
        if not deferred:
            state = add_live(state)
        return render_template("minervini.html", rows=state["rows"], session=state["session"], error=error,
                               deferred=deferred, live_at=state.get("live_at"), odds_info=state.get("odds_info"))

    @app.post("/scanner/refresh")
    def scanner_refresh():
        """The Scanner Board's one write action: run scanner_pipeline.py's
        own run_pipeline() synchronously against the full CAN_TICKERS_URL
        universe, then redirect back -- same blocking-POST-then-redirect
        pattern as /conviction's refresh buttons. Guarded by the same
        fcntl lock scanner_pipeline.py's __main__ takes for its scheduled
        run, so a manual click here can't race a concurrent scan."""
        try:
            lock_path, lock_file = acquire_lock("scanner_board")
        except BlockingIOError:
            return redirect(url_for(
                "scanner", error="A scan is already running (scheduled or manual) — try again shortly."))
        try:
            run_scanner_pipeline(uuid.uuid4().hex)
        except Exception as e:
            return redirect(url_for("scanner", error=f"Fetch failed: {e}"))
        finally:
            lock_file.close()
        return redirect(url_for("scanner"))

    @app.get("/breakouts")
    def breakouts():
        """Read-only view of the recent breakouts (research/breakouts/PLAN.md,
        follow.py, odds.py): what the evening scan stored, with today's prices
        added during the session -- nothing here places an order."""
        try:
            state = _read_with_retry(build_breakouts_state)
            error = None
        except (sqlite3.Error, OSError):
            state = {"rows": [], "session": None, "odds_info": None}
            error = "Database temporarily unavailable — retrying on next refresh."
        deferred = bool(breakouts_live_tickers(state)) and _deferred()
        if not deferred:
            state = breakouts_add_live(state)
        return render_template("breakouts.html", rows=state["rows"], session=state["session"], error=error,
                               deferred=deferred, live_at=state.get("live_at"), odds_info=state.get("odds_info"))

    @app.get("/volume-spikes")
    def volume_spikes():
        """Read-only, on-demand intraday volume-spike scan (see
        volume_spike_scanner.py) -- no capital, no positions, nothing
        persisted. Renders instantly with a loading placeholder rather
        than running the scan itself: the scan is a live network fetch
        across the whole universe (several seconds), and blocking this
        route on it meant the browser just sat on the OLD tab with no
        feedback until the scan finished -- the tab never visibly
        "switched" until the data was already there. The scan itself now
        happens client-side against /volume-spikes/data (see
        templates/volume_spikes.html), so the tab switches immediately
        and the loading state is what's actually visible while it runs."""
        return render_template(
            "volume_spikes.html",
            tickers_override=request.args.get("tickers", ""),
            universe=request.args.get("universe", "full"),
        )

    @app.get("/volume-spikes/data")
    def volume_spikes_data():
        """JSON data backing /volume-spikes' client-side fetch -- the
        same scan_volume_spikes() call the page used to run
        synchronously before rendering."""
        override = request.args.get("tickers")
        tickers = [t.strip().upper() for t in override.split(",") if t.strip()] if override else None
        universe = request.args.get("universe", "full")
        try:
            rows = scan_volume_spikes(tickers, universe=universe)
            return jsonify({"rows": [r.__dict__ for r in rows], "error": None})
        except Exception as e:
            return jsonify({"rows": [], "error": f"Scan failed: {e}"})

    @app.get("/conviction")
    def conviction():
        """Read/write view of the conviction_watchlist package -- a
        standalone personal tool for the user's real RBC account (Margin +
        TFSA), NOT one of the paper-trading sleeves above. No DB, no
        db.py/config.py (root) involvement at all -- see
        conviction_watchlist/__init__.py."""
        try:
            view = build_conviction_view()
            error = request.args.get("error")
        except Exception as e:
            view = {"settings": {}, "quality_count": 0, "quality_total_cached": 0, "quality_errors": 0,
                    "candidates_generated_at": None, "candidates": [], "candidates_by_sector": [], "holdings": []}
            error = f"Failed to load conviction watchlist state: {e}"
        return render_template("conviction.html", error=error, **view)

    @app.post("/conviction/settings")
    def conviction_settings():
        try:
            updates = {
                "dip_pct_off_high": float(request.form["dip_pct_off_high"]) / 100.0,
                "trailing_stop_pct": float(request.form["trailing_stop_pct"]) / 100.0,
                "min_market_cap_cad": float(request.form["min_market_cap_cad"]),
                "min_price": float(request.form["min_price"]),
            }
            conviction_save_settings(updates)
        except (KeyError, ValueError) as e:
            return redirect(url_for("conviction", error=f"Bad settings input: {e}"))
        return redirect(url_for("conviction"))

    @app.post("/conviction/holdings/add")
    def conviction_holdings_add():
        try:
            conviction_add_holding(
                ticker=request.form["ticker"],
                entry_date=request.form["entry_date"],
                entry_price=float(request.form["entry_price"]),
                qty=float(request.form["qty"]),
                account=request.form.get("account", ""),
            )
        except (KeyError, ValueError) as e:
            return redirect(url_for("conviction", error=f"Bad holding input: {e}"))
        return redirect(url_for("conviction"))

    @app.post("/conviction/holdings/<int:index>/remove")
    def conviction_holdings_remove(index: int):
        conviction_remove_holding(index)
        return redirect(url_for("conviction"))

    @app.post("/conviction/refresh-quality")
    def conviction_refresh_quality():
        try:
            conviction_quality_filter.rebuild()
        except Exception as e:
            return redirect(url_for("conviction", error=f"Quality list refresh failed: {e}"))
        return redirect(url_for("conviction"))

    @app.post("/conviction/refresh-candidates")
    def conviction_refresh_candidates_route():
        try:
            conviction_refresh_candidates()
        except Exception as e:
            return redirect(url_for("conviction", error=f"Entry screener refresh failed: {e}"))
        return redirect(url_for("conviction"))

    @app.post("/conviction/update-all")
    def conviction_update_all():
        """The single primary action on the Conviction tab: rebuild the
        quality list, then re-screen for buy candidates -- the two steps a
        user actually wants done together, previously two separate buttons
        in unrelated sections of the page."""
        try:
            conviction_quality_filter.rebuild()
            conviction_refresh_candidates()
        except Exception as e:
            return redirect(url_for("conviction", error=f"Update failed: {e}"))
        return redirect(url_for("conviction"))

    @app.get("/news-watchlist")
    def news_watchlist():
        """Read/write view of the news_watchlist package -- a follow-through
        tracker for press_release_tracker's own catches, NOT a paper-trading
        sleeve (no capital/positions). See news_watchlist/__init__.py for
        the inbox -> watching -> dismissed triage model this page drives."""
        try:
            state = _read_with_retry(build_news_watchlist_state)
            error = request.args.get("error")
        except (sqlite3.Error, OSError):
            state = {"inbox": [], "watching": []}
            error = "Database temporarily unavailable — retrying on next refresh."
        return render_template(
            "news_watchlist.html",
            inbox=state["inbox"], watching=state["watching"],
            error=error,
        )

    @app.get("/news-watchlist/volumes")
    def news_watchlist_volumes():
        """JSON data backing the Inbox table's async volume fill (see
        templates/news_watchlist.html) -- a live Yahoo Finance fetch across
        a 100+ row inbox is too slow to run inline with the page render
        (same reasoning /volume-spikes/data's own deferred scan has), so
        the page renders with placeholder cells and this endpoint fills
        them in afterward. `tickers` is a comma-separated list from the
        page's own already-rendered rows."""
        tickers = [t for t in request.args.get("tickers", "").split(",") if t]
        volumes = fetch_volumes(tickers)
        return jsonify({"volumes": volumes})

    @app.post("/news-watchlist/<int:item_id>/confirm")
    def news_watchlist_confirm(item_id: int):
        """JSON, not redirect -- called via fetch (see templates/
        news_watchlist.html) so the row can just be moved from the Inbox
        table to the Watching table client-side instead of reloading the
        whole page. With a 100+ row inbox, a full-page redirect on every
        single triage click was resetting the user's sort and scroll
        position each time -- the actual bug this endpoint shape fixes.
        Returns the confirmed item's display fields (mirroring
        news_watchlist_dashboard_data's row shape) so the page can render
        its new Watching row without a second round-trip; latest_price/
        pct_change are the flag price/0% since a just-confirmed item has no
        price_history yet."""
        conn = news_watchlist_store.connect()
        try:
            news_watchlist_store.set_status(conn, item_id, "watching", market_now().isoformat())
            item = news_watchlist_store.get_item(conn, item_id)
        finally:
            conn.close()
        invalidate_news_watchlist_cache()
        days_since_flagged = (date.today() - date.fromisoformat(item["flagged_at"])).days
        vol = fetch_ticker_volume(item["yahoo_ticker"] or item["ticker"])
        return jsonify({"ok": True, "item": {
            "id": item["id"], "ticker": item["ticker"], "company": item["company"],
            "flagged_at": item["flagged_at"], "flag_price": item["flag_price"],
            "latest_price": item["flag_price"], "pct_change": 0.0,
            "days_since_flagged": days_since_flagged, "note": item["note"] or "",
            "current_volume": vol["current_volume"] if vol else None,
            "average_volume": vol["average_volume"] if vol else None,
            "quote_link": build_quote_link(item["ticker"], item["yahoo_ticker"], item["company"]),
        }})

    @app.post("/news-watchlist/<int:item_id>/dismiss")
    def news_watchlist_dismiss(item_id: int):
        """JSON, not redirect -- see news_watchlist_confirm's docstring.
        Dismiss is a permanent delete, not a status change -- no dismissed
        list is kept (see news_watchlist_store.delete_item's docstring)."""
        conn = news_watchlist_store.connect()
        try:
            news_watchlist_store.delete_item(conn, item_id)
        finally:
            conn.close()
        invalidate_news_watchlist_cache()
        return jsonify({"ok": True})

    @app.post("/news-watchlist/<int:item_id>/note")
    def news_watchlist_note(item_id: int):
        """JSON, not redirect -- see news_watchlist_confirm's docstring."""
        conn = news_watchlist_store.connect()
        try:
            news_watchlist_store.set_note(conn, item_id, request.form.get("note", ""))
        finally:
            conn.close()
        invalidate_news_watchlist_cache()
        return jsonify({"ok": True})

    @app.post("/news-watchlist/add")
    def news_watchlist_add():
        ticker = request.form.get("ticker", "").strip().upper()
        if not ticker:
            return redirect(url_for("news_watchlist", error="Ticker is required."))
        price, _source = get_market_price(ticker)
        if price is None:
            return redirect(url_for("news_watchlist", error=f"No market price available for {ticker}."))
        conn = news_watchlist_store.connect()
        try:
            news_watchlist_store.add_manual(
                conn, ticker=ticker, note=request.form.get("note", ""),
                flagged_at=market_today_str(), flag_price=price,
                created_at=market_now().isoformat(),
            )
        finally:
            conn.close()
        invalidate_news_watchlist_cache()
        return redirect(url_for("news_watchlist"))

    @app.get("/rbc")
    def rbc():
        """Read view of the RBC research tracker (rbc_reports/) -- the
        user's daily RBC Insight digests as a searchable feed plus a
        per-ticker timeline (?ticker=GS). The one write is the "Fetch new
        digests" button below (POST /rbc/ingest)."""
        days_arg = request.args.get("days", "7")
        days = None if days_arg == "all" else int(days_arg) if days_arg.isdigit() else 7
        try:
            state = _read_with_retry(lambda: build_rbc_state(
                days=days, ticker=request.args.get("ticker"), query=request.args.get("q"),
                tone=request.args.get("tone"), action=request.args.get("action"),
                theme=request.args.get("theme"), report_type=request.args.get("type"),
                show_all_candidates=request.args.get("cand") == "all",
                # The feed grows every day: built only on demand (?feed=1),
                # or when a ticker/search/tag filter narrows it.
                with_feed=any(request.args.get(k) for k in
                              ("feed", "ticker", "q", "tone", "action", "theme", "type"))))
            error = request.args.get("error")
        except (sqlite3.Error, OSError):
            state = build_rbc_state(days=days, db_path=Path("/nonexistent"))
            error = "Database temporarily unavailable — retrying on next refresh."
        return render_template("rbc.html", error=error, message=request.args.get("message"),
                               reports_dir=str(RBC_REPORTS_DIR), tag_filters=RBC_TAG_FILTERS,
                               action_groups=RBC_ACTION_GROUPS, **state)

    @app.get("/rbc/track/<int:index>")
    def rbc_track_group(index: int):
        """One Track record group's stocks, fetched by /rbc when the group
        is opened (see build_rbc_track_group)."""
        try:
            state = _read_with_retry(lambda: build_rbc_track_group(index))
        except (sqlite3.Error, OSError):
            return "Database temporarily unavailable — try again shortly.", 503
        if state["group"] is None:
            return "No such group.", 404
        return render_template("rbc_track_members.html", **state)

    @app.post("/rbc/ingest")
    def rbc_ingest():
        """Fetches new digests from Gmail, then re-parses RBC_REPORTS_DIR
        -- the same run as the scheduled rbc_reports_service.py (both
        steps idempotent). Guarded by the same fcntl lock the scheduled
        run takes, so a click during the 19:30 run can't tag the same
        reports twice."""
        try:
            lock_path, lock_file = acquire_lock("rbc_reports")
        except BlockingIOError:
            return redirect(url_for(
                "rbc", error="A fetch is already running (scheduled or manual) — try again shortly."))
        try:
            r = rbc_run_collector(uuid.uuid4().hex, with_prices=False)
        except Exception as e:
            return redirect(url_for("rbc", error=f"Fetch failed: {e}"))
        finally:
            lock_file.close()
        f, i = r["fetch"], r["ingest"]
        parts = [f"Gmail: {len(f['saved'])} new digest(s) from {f['messages']} RBC email(s)"
                 if f["configured"] else "Gmail not configured (GMAIL_SENDER / GMAIL_APP_PASSWORD in .env)"]
        parts.append(f"{i['reports_new']} new report(s)" if i else f"folder not found: {RBC_REPORTS_DIR}")
        t = r.get("tags")
        if t and t["configured"] and t["pending"]:
            parts.append(f"{t['tagged']} of {t['pending']} untagged report(s) tagged")
        return redirect(url_for("rbc", message="; ".join(parts) + "."))

    @app.get("/history")
    def history():
        try:
            trades = _read_with_retry(get_all_trades).to_dict("records")
            transactions = _read_with_retry(get_transactions).to_dict("records")
            error = None
        except (duckdb.Error, OSError):
            trades, transactions = [], []
            error = "Database temporarily unavailable — try again shortly."
        return render_template(
            "history.html",
            trades=trades,
            transactions=transactions,
            error=error,
        )

    @app.post("/api/positions/<ticker>/sell")
    def sell(ticker: str):
        body = request.get_json(silent=True) or {}
        price = body.get("price")
        if price is not None:
            try:
                price = float(price)
            except (TypeError, ValueError):
                return jsonify({"ok": False, "ticker": ticker, "error": "bad_price",
                                 "message": "Price must be a number."}), 400
            if price <= 0:
                return jsonify({"ok": False, "ticker": ticker, "error": "bad_price",
                                 "message": "Price must be positive."}), 400

        result = sell_position(ticker, price=price)
        status = 200 if result["ok"] else _ERROR_STATUS.get(result["error"], 500)
        return jsonify(result), status

    @app.post("/api/<sleeve>/positions/<ticker>/sell")
    def sleeve_sell(sleeve: str, ticker: str):
        if sleeve not in _SLEEVE_CACHE_INVALIDATORS:
            return jsonify({"ok": False, "ticker": ticker, "error": "unknown_sleeve",
                            "message": f"No Sell for sleeve {sleeve!r}."}), 404
        body = request.get_json(silent=True) or {}
        price = body.get("price")
        if price is not None:
            try:
                price = float(price)
            except (TypeError, ValueError):
                return jsonify({"ok": False, "ticker": ticker, "error": "bad_price",
                                 "message": "Price must be a number."}), 400
            if price <= 0:
                return jsonify({"ok": False, "ticker": ticker, "error": "bad_price",
                                 "message": "Price must be positive."}), 400

        result = _run_sleeve_sell(sleeve, ticker, price)
        if result["ok"]:
            _SLEEVE_CACHE_INVALIDATORS[sleeve]()
        status = 200 if result["ok"] else _ERROR_STATUS.get(result["error"], 500)
        return jsonify(result), status

    return app


if __name__ == "__main__":
    from waitress import serve

    from db import init_db

    init_db()
    serve(create_app(), host=DASHBOARD_HOST, port=DASHBOARD_PORT)
