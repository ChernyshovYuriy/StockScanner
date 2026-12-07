"""
position_monitor.py

Reads open positions from the trading database (data/trading.db), downloads
OHLCV data, computes ATR-based risk controls, and prints a HOLD/SELL table +
writes a daily log CSV.  A position's persisted stop_price (carried from the
buy intent) is honoured as the initial stop when present.

Run modes
---------
Pre-close  (e.g. 3:50 PM ET, market still open):
    python position_monitor.py --mode pre-close
    - Fetches today's live intraday snapshot (5-min bars) so that last_low
      and last_close reflect what has already happened *today*, not yesterday.
    - Any SELL signals are acted on immediately: the position is removed,
      the closed trade is recorded, and the proceeds are credited to cash —
      all in the database.  Off-hours runs fall back to daily bars and
      suppress sells via is_market_open().

Post-close / EOD (e.g. 4:30 PM ET, after market close):
    python position_monitor.py --mode post-close
    - Uses the completed daily bar.
    - No positions are removed; output is informational only.

    Add --dry-run to either mode to print planned sells without writing.

Exit logic (defaults are the module-level constants below; see ExitParams):
    * Initial stop     = persisted intent stop, else entry - INITIAL_STOP_ATR_K * ATR(14)
    * Chandelier trail = HH_since_entry - CHAND_TRAIL_ATR_K * ATR(14),
                         armed only after profit >= CHAND_ARM_PCT
    * Profit giveback and time stop per GIVEBACK_* / TIME_STOP_* constants.

Dependencies:
    pip install pandas yfinance colorama
"""

from __future__ import annotations

import sys
import uuid
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Dict, List, Optional
from zoneinfo import ZoneInfo

import pandas as pd
from colorama import Fore, Style, init

from concurrent_utils import acquire_lock
from config import CACHE_PATH, IDLE_CASH_PARK_TICKER, LOGS_PATH, PositionMonitorMode, REPORT_POSITION_PATH, \
    ALERTS_PATH
from db import get_cash, get_open_positions_df, get_parked, init_db, insert_trade
from idle_cash import park_excess, parked_shares
from log_utils import log
from market_data import DEFAULT_PROVIDER, TodayBar, is_fresh_execution_price
from report_html import append_positions_report
from schema_keys import POSITION_COL_ENTRY_DATE, POSITION_COL_ENTRY_PRICE, POSITION_COL_LAST_CLOSE, \
    POSITION_COL_PNL_DOLLARS, \
    POSITION_COL_PNL_PCT, POSITION_COL_REASON, POSITION_COL_SHARES, POSITION_COL_STATUS, POSITIONS_COLS, \
    SIGNAL_COL_TICKER
from send_report import send_report, send_text_email, send_transaction_email, SendConfig
from time_utils import count_trading_sessions, date_to_iso_basic, is_market_open, market_now, market_today, previous_trading_day

init(autoreset=True)

# ─────────────────────────────────────────────────────────────────────────────
# CONFIGURATION
# ─────────────────────────────────────────────────────────────────────────────

CACHE_DATA_DIR = Path(CACHE_PATH)

# ATR / stop parameters
ATR_PERIOD = 14
LOOKBACK_DAYS_BEFORE_ENTRY = 80  # enough pre-entry bars for a stable ATR
MIN_BARS_REQUIRED = 25
INITIAL_STOP_ATR_K = 2.0
CHAND_TRAIL_ATR_K = 2.5

# The chandelier trail stays disarmed until peak close-to-date profit reaches
# this %.  Until then the position rides the wider initial (swing-low / ATR)
# stop, so it is not shaken out by normal post-entry noise before the move can
# develop.  0.0 = armed from entry (legacy behaviour).  8.0 validated by backtest
# (2022→2025: 3-yr return -7.4%→+12.7%, profit factor 0.92→1.09).
CHAND_ARM_PCT = 8.0

# Profit giveback rule
# Armed once max profit >= GIVEBACK_ACTIVATE_PCT; sells if profit falls
# more than GIVEBACK_ALLOW_PCT below the peak.
# With a typical 5% stop and 2.0 R:R target (~10% move):
#   activate=6%  → arms only after half the target is reached
#   allow=3%     → tolerates a normal daily wiggle without ejecting early
GIVEBACK_ACTIVATE_PCT = 6.0
GIVEBACK_ALLOW_PCT = 3.0

# Time stop: exit if position is not profitable after N trading days.
# Swing setups need 3-4 calendar weeks to develop; 10 days was too short.
TIME_STOP_DAYS = 20  # trading days (~4 calendar weeks)
TIME_STOP_MIN_PROFIT_PCT = 0.0  # just require break-even; don't hold dead money

# Stop trigger mode:
#   "low"   -> fire if today's low  <= stop  (catches intraday breach)
#   "close" -> fire if today's close < stop  (more conservative, EOD-only)
STOP_TRIGGER = "close"
MAX_MONITOR_QUOTE_AGE = timedelta(minutes=10)


# ─────────────────────────────────────────────────────────────────────────────
# EXIT PARAMS — injectable overrides for backtesting
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class ExitParams:
    """
    Exit-rule parameters for compute_signals().

    Defaults match the module-level constants so live behaviour is unchanged
    when ExitParams is not passed.  In backtest mode, pass a custom instance
    to tune parameters without touching production code.
    """
    initial_stop_atr_k: float = INITIAL_STOP_ATR_K
    chand_trail_atr_k: float = CHAND_TRAIL_ATR_K
    chand_arm_pct: float = CHAND_ARM_PCT
    giveback_activate_pct: float = GIVEBACK_ACTIVATE_PCT
    giveback_allow_pct: float = GIVEBACK_ALLOW_PCT
    time_stop_days: int = TIME_STOP_DAYS
    time_stop_min_profit: float = TIME_STOP_MIN_PROFIT_PCT
    stop_trigger: str = STOP_TRIGGER  # "low" or "close"

    def summary(self) -> str:
        return (f"stop={self.initial_stop_atr_k}×ATR  "
                f"trail={self.chand_trail_atr_k}×ATR(arm@{self.chand_arm_pct}%)  "
                f"time_stop={self.time_stop_days}d@{self.time_stop_min_profit}%  "
                f"trigger={self.stop_trigger}")


# Cache daily bars locally to avoid redundant downloads
ENABLE_CACHE = True

# TSX timezone
TSX_TZ = ZoneInfo("America/Toronto")


# ─────────────────────────────────────────────────────────────────────────────
# DATA STRUCTURES
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class Position:
    ticker: str
    entry_date: date
    entry_price: float
    shares: float
    stop_price: Optional[float] = None  # planned exit stop carried from the buy intent


# TodayBar now lives in market_data.py (the canonical shape shared by every
# provider); re-imported here so existing internal references and
# momentum_monitor.py's `from position_monitor import TodayBar` keep working.


# ─────────────────────────────────────────────────────────────────────────────
# INTRADAY SNAPSHOT  (used during pre-close run)
# ─────────────────────────────────────────────────────────────────────────────

def fetch_intraday_snapshot(ticker: str) -> Optional[TodayBar]:
    """
    Fetch today's 5-min bars and return a TodayBar with:
      - low   : the session low so far  (used for stop-hit check)
      - close : the latest 5-min close  (used for PnL / giveback)
      - high  : the session high so far

    Returns None on any failure; caller falls back to completed daily bar.

    Delegates to market_data.DEFAULT_PROVIDER.get_intraday_snapshot() — the
    single place this fetch logic now lives (see market_data.py).
    """
    return DEFAULT_PROVIDER.get_intraday_snapshot(ticker)


# ─────────────────────────────────────────────────────────────────────────────
# DAILY OHLC DOWNLOAD + CACHE
# ─────────────────────────────────────────────────────────────────────────────

def download_ohlc(ticker: str, start: date, end: Optional[date] = None) -> pd.DataFrame:
    """Download daily OHLCV bars from Yahoo Finance.

    Delegates to market_data.DEFAULT_PROVIDER.get() with an explicit date
    range; returns an empty DataFrame (never raises) on any failure, same
    contract as before centralization.
    """
    end_dt = end or (date.today() + timedelta(days=1))
    try:
        return DEFAULT_PROVIDER.get(
            ticker,
            as_of=pd.Timestamp.now(),
            start_dt=start.isoformat(),
            end_dt=end_dt.isoformat(),
        ).sort_index()
    except (KeyError, ValueError):
        # KeyError: no data for ticker. ValueError: validate_ohlcv() contract
        # violation — shouldn't happen with real data, but never propagate
        # uncaught; same "empty df" fallback either way.
        return pd.DataFrame()


def completed_daily_history(df: pd.DataFrame, pre_close_session: Optional[date]) -> pd.DataFrame:
    """Exclude the current session's daily row from Core pre-close history."""
    if pre_close_session is None or df.empty:
        return df
    return df[df.index.date < pre_close_session]


def load_or_fetch_data(
        ticker: str, start: date, *, pre_close_session: Optional[date] = None
) -> pd.DataFrame:
    """Load daily bars from local cache if available, else download and cache."""
    CACHE_DATA_DIR.mkdir(parents=True, exist_ok=True)
    cache_path = CACHE_DATA_DIR / f"{ticker.replace('/', '_')}.csv"

    cached = pd.DataFrame()
    if ENABLE_CACHE and cache_path.exists():
        try:
            cached = (
                pd.read_csv(cache_path, parse_dates=["Date"])
                .set_index("Date")
                .pipe(lambda d: d.set_index(pd.to_datetime(d.index)))
                .sort_index()
            )
        except Exception:
            cached = pd.DataFrame()

    fetched = download_ohlc(ticker, start=start)

    if fetched.empty and not cached.empty:
        df = cached
    elif not cached.empty and not fetched.empty:
        df = (
            pd.concat([cached, fetched])
            .pipe(lambda d: d[~d.index.duplicated(keep="last")])
            .sort_index()
        )
    else:
        df = fetched

    df = completed_daily_history(df, pre_close_session)
    if ENABLE_CACHE and not df.empty:
        out = df.copy()
        out.insert(0, "Date", out.index)
        out.to_csv(cache_path, index=False)

    return df


# ─────────────────────────────────────────────────────────────────────────────
# ATR HELPER
# ─────────────────────────────────────────────────────────────────────────────

def wilder_atr(df: pd.DataFrame, period: int) -> pd.Series:
    """Wilder's smoothed ATR (alpha = 1/period)."""
    high = df["High"]
    low = df["Low"]
    close = df["Close"]
    prev = close.shift(1)

    tr = pd.concat(
        [(high - low).abs(), (high - prev).abs(), (low - prev).abs()],
        axis=1,
    ).max(axis=1)

    return tr.ewm(alpha=1 / period, adjust=False).mean()


def trading_days_since_entry(df: pd.DataFrame, entry_dt: pd.Timestamp) -> int:
    """Count bars from entry date to last bar (inclusive)."""
    if df.empty:
        return 0
    return int((df.index.normalize() >= entry_dt.normalize()).sum())


# ─────────────────────────────────────────────────────────────────────────────
# SIGNAL COMPUTATION
# ─────────────────────────────────────────────────────────────────────────────

def compute_signals(
        pos: Position,
        df: pd.DataFrame,
        today_bar: Optional[TodayBar] = None,
        exit_params: Optional["ExitParams"] = None,
        planned_stop: Optional[float] = None,
        *,
        pre_close_session: Optional[date] = None,
) -> Dict[str, object]:
    """
    Compute stops and exit signals for a single position.

    Parameters
    ----------
    pos         : the open position
    df          : daily OHLCV history (used for ATR, chandelier, max-PnL history)
    today_bar   : optional live intraday snapshot; when provided, last_low and
                  last_close are taken from this instead of the last daily bar.
    exit_params : optional ExitParams override.  None = use module-level defaults
                  (live behaviour unchanged).  Pass a custom ExitParams in backtest
                  mode to tune stop/time-stop parameters.
    planned_stop: optional stop price carried from the buy intent.  When provided,
                  it is used as the initial stop instead of recomputing
                  entry - initial_stop_atr_k × ATR, so the exit matches the
                  (swing-low-aware) stop the trade was sized against.  None =
                  recompute from ATR (default; live behaviour unchanged).
    pre_close_session: Core intraday evaluation date. Only earlier daily bars
                  feed ATR, peak close and the chandelier. Holding age includes
                  this TSX session even if its daily bar is absent.
    """
    ep = exit_params if exit_params is not None else ExitParams()
    entry_dt = pd.Timestamp(pos.entry_date)

    # A zero/negative entry_price would divide-by-zero below (pnl_pct, r_multiple)
    # and crash the whole per-position loop in main() for every other position in
    # the same run, since there is no per-position try/except around this call.
    if pos.entry_price <= 0:
        return {"ticker": pos.ticker, "status": "BAD_DATA",
                "reason": f"Invalid entry_price ({pos.entry_price})"}

    df = completed_daily_history(df, pre_close_session).copy()
    _required = {"High", "Low", "Close"}
    if df.empty or not _required.issubset(df.columns):
        return {"ticker": pos.ticker, "status": "NO_DATA", "reason": "No OHLC data"}
    df = df.dropna(subset=["High", "Low", "Close"])
    if df.empty:
        return {"ticker": pos.ticker, "status": "NO_DATA", "reason": "No OHLC data"}

    # ── ATR on daily history ──────────────────────────────────────────────────
    df["ATR"] = wilder_atr(df, ATR_PERIOD)

    atr_latest = float(df["ATR"].iloc[-1]) if pd.notna(df["ATR"].iloc[-1]) else float("nan")
    if pd.isna(atr_latest):
        atr_non_nan = df["ATR"].dropna()
        atr_latest = float(atr_non_nan.iloc[-1]) if not atr_non_nan.empty else float("nan")

    if pd.isna(atr_latest):
        return {"ticker": pos.ticker, "status": "NO_ATR",
                "reason": "ATR could not be computed (insufficient history)"}

    # ── Bars from entry onwards ───────────────────────────────────────────────
    after_entry = df[df.index.normalize() >= entry_dt.normalize()]
    entered_this_session = today_bar is not None and pre_close_session == pos.entry_date
    if after_entry.empty and not entered_this_session:
        return {"ticker": pos.ticker, "status": "NO_DATA",
                "reason": f"No bars on/after entry_date ({pos.entry_date})"}

    # ── Stop levels ───────────────────────────────────────────────────────────
    # Chandelier anchors to the highest HIGH since entry (uses daily wicks, intentional)
    hh_since_entry = pos.entry_price if after_entry.empty else float(after_entry["High"].max())
    # Peak close-to-date profit since entry — arms the chandelier and drives the
    # giveback rule.  Uses daily Close to avoid inflating with intraday wicks.
    peak_price = pos.entry_price if after_entry.empty else float(after_entry["Close"].max())
    max_pnl_pct = (peak_price / pos.entry_price - 1.0) * 100.0
    # Honour the planned stop (swing-low-aware, carried from the buy intent) when
    # provided; otherwise fall back to the ATR-derived stop (live behaviour unchanged).
    if planned_stop is not None:
        initial_stop = float(planned_stop)
    else:
        initial_stop = pos.entry_price - ep.initial_stop_atr_k * atr_latest
    # The chandelier may only tighten the stop above the initial once peak profit
    # has reached chand_arm_pct; before that the position rides the wider initial
    # stop so normal post-entry noise doesn't shake it out prematurely.
    chandelier_stop = hh_since_entry - ep.chand_trail_atr_k * atr_latest
    if max_pnl_pct >= ep.chand_arm_pct:
        # A trailing stop only ratchets up. Recomputed from today's ATR alone,
        # a volatility spike (wider ATR) would LOWER it exactly when protection
        # matters most. Nothing is persisted between runs, so take the highest
        # level it reached on any bar since it armed (each bar's own
        # highest-high-to-date and ATR) — stateless, identical in backtest.
        hh_to_date = after_entry["High"].cummax()
        peak_pnl_to_date = (after_entry["Close"].cummax() / pos.entry_price - 1.0) * 100.0
        armed_levels = (hh_to_date - ep.chand_trail_atr_k * after_entry["ATR"])[
            peak_pnl_to_date >= ep.chand_arm_pct].dropna()
        if not armed_levels.empty:
            chandelier_stop = max(chandelier_stop, float(armed_levels.max()))
        stop_price = max(initial_stop, chandelier_stop)
    else:
        stop_price = initial_stop

    # ── Price data: prefer live intraday snapshot over last daily bar ─────────
    if today_bar is not None:
        last_low = today_bar.low
        last_close = today_bar.close
        price_source = today_bar.source
        last_date = pre_close_session or market_now(TSX_TZ).date()
    else:
        last_bar = df.iloc[-1]
        last_low = float(last_bar["Low"])
        last_close = float(last_bar["Close"])
        price_source = "daily"
        last_date = df.index[-1].date()

    # ── PnL ──────────────────────────────────────────────────────────────────
    pnl_pct = (last_close / pos.entry_price - 1.0) * 100.0

    tdays = (
        count_trading_sessions(pos.entry_date, pre_close_session)
        if pre_close_session is not None
        else trading_days_since_entry(df, entry_dt)
    )

    # ── Exit conditions ───────────────────────────────────────────────────────
    reasons: List[str] = []
    sell = False

    # 1. Stop hit
    if ep.stop_trigger.lower() == "low":
        if last_low <= stop_price:
            sell = True
            reasons.append(f"STOP_HIT(low {last_low:.2f} <= stop {stop_price:.2f})")
    else:
        if last_close < stop_price:
            sell = True
            reasons.append(f"STOP_HIT(close {last_close:.2f} < stop {stop_price:.2f})")

    # 2. Profit giveback
    if max_pnl_pct >= ep.giveback_activate_pct:
        # pnl_pct and max_pnl_pct are each an independently-rounded
        # (price/entry - 1)*100 ratio; at an exact-tie boundary the two can
        # land on opposite sides of a plain "<=" purely from float noise
        # (verified: peak 115 vs entry 100 and a current price of 112 gives
        # pnl_pct=12.00000000000001 but threshold=11.999999999999991, so the
        # documented inclusive boundary silently failed to fire for that
        # exact, entirely plausible round-number case). A tiny epsilon
        # restores the documented inclusive "<=" without being wide enough
        # to ever change a genuinely different comparison.
        if pnl_pct <= (max_pnl_pct - ep.giveback_allow_pct) + 1e-9:
            sell = True
            reasons.append(f"GIVEBACK(peak {max_pnl_pct:.1f}% → now {pnl_pct:.1f}%)")

    # 3. Time stop
    if tdays >= ep.time_stop_days and pnl_pct < ep.time_stop_min_profit:
        sell = True
        reasons.append(f"TIME_STOP({tdays}d, pnl {pnl_pct:.1f}%)")

    status = "SELL" if sell else "HOLD"
    reason = "; ".join(reasons) if reasons else "OK"

    risk_per_share = pos.entry_price - initial_stop
    r_multiple = (
        (last_close - pos.entry_price) / risk_per_share
        if risk_per_share > 0 else float("nan")
    )

    return {
        "ticker": pos.ticker,
        "entry_date": pos.entry_date.isoformat(),
        "entry_price": round(pos.entry_price, 4),
        "shares": pos.shares,
        "last_date": last_date.isoformat(),
        "price_source": price_source,
        "last_close": round(last_close, 4),
        "last_low": round(last_low, 4),
        "pnl_%": round(pnl_pct, 2),
        "pnl_$": round((last_close - pos.entry_price) * pos.shares, 2),
        "max_pnl_%": round(max_pnl_pct, 2),
        "ATR14": round(atr_latest, 4),
        "initial_stop": round(initial_stop, 4),
        "chandelier_stop": round(chandelier_stop, 4),
        "stop_price": round(stop_price, 4),
        "tdays": tdays,
        "R_mult": (round(r_multiple, 2) if pd.notna(r_multiple) else None),
        "status": status,
        "reason": reason,
    }


# ─────────────────────────────────────────────────────────────────────────────
# POSITIONS FILE HELPERS
# ─────────────────────────────────────────────────────────────────────────────

def parse_positions_from_db() -> list[Position]:
    df = get_open_positions_df()
    if df.empty:
        return []
    positions: list[Position] = []
    for _, row in df.iterrows():
        ticker = str(row[SIGNAL_COL_TICKER]).strip()
        if not ticker or ticker.lower() == "nan":
            continue
        raw_stop = row["stop_price"] if "stop_price" in row else None
        stop_price = float(raw_stop) if pd.notna(raw_stop) else None
        positions.append(Position(
            ticker=ticker,
            entry_date=pd.to_datetime(row[POSITION_COL_ENTRY_DATE]).date(),
            entry_price=float(row[POSITION_COL_ENTRY_PRICE]),
            shares=float(row[POSITION_COL_SHARES]),
            stop_price=stop_price,
        ))
    return positions


# ─────────────────────────────────────────────────────────────────────────────
# VIRTUAL SELL EXECUTION
# ─────────────────────────────────────────────────────────────────────────────

def execute_virtual_sells(
        sell_rows: List[Dict],
        dry_run: bool = False,
        label: str = "TSX",
        *,
        require_open_session: bool = False,
) -> Dict[str, float]:
    """
    For each SELL signal:
      1. Remove the position from the database.
      2. Compute proceeds = shares * last_close.
      3. Add proceeds back to cash in the database.
      4. Record the closed trade in the database.

    label: forwarded to send_transaction_email() — default "TSX" reproduces
    existing behaviour. momentum_monitor.py passes label="Momentum" since it
    reuses this function directly (see its module docstring).
    """
    if not sell_rows:
        return {"funds_before": 0.0, "funds_after": 0.0, "funds_gained": 0.0}

    print(f"\n{'─' * 60}")
    print(f"  {Fore.RED}💸  Virtual Sell Execution{Style.RESET_ALL}")
    print(f"{'─' * 60}")

    # ── Summarise each sell ───────────────────────────────────────────────────
    total_proceeds = 0.0
    sold_records: List[Dict] = []

    for row in sell_rows:
        ticker = row[SIGNAL_COL_TICKER]
        sell_price = float(row[POSITION_COL_LAST_CLOSE])
        shares = float(row[POSITION_COL_SHARES])
        proceeds = round(sell_price * shares, 2)
        pnl_dollars = round(float(row.get(POSITION_COL_PNL_DOLLARS, 0)), 2)
        pnl_pct = round(float(row.get(POSITION_COL_PNL_PCT, 0)), 2)
        reason = row.get(POSITION_COL_REASON, "")

        color = Fore.GREEN if pnl_dollars >= 0 else Fore.RED
        sign = "+" if pnl_dollars >= 0 else ""

        print(
            f"  {Fore.CYAN}{ticker:<14}{Style.RESET_ALL}"
            f"{shares:.0f} sh @ ${sell_price:.4f} = ${proceeds:,.2f}  "
            f"PnL: {color}{sign}${pnl_dollars:,.2f} ({sign}{pnl_pct:.2f}%){Style.RESET_ALL}"
            f"  [{reason}]"
        )

        total_proceeds += proceeds
        sold_records.append({
            SIGNAL_COL_TICKER: ticker,
            POSITION_COL_ENTRY_DATE: row.get(POSITION_COL_ENTRY_DATE, ""),
            POSITION_COL_ENTRY_PRICE: row.get(POSITION_COL_ENTRY_PRICE, ""),
            POSITION_COL_SHARES: shares,
            "sell_date": market_now(TSX_TZ).date().isoformat(),
            "sell_price": sell_price,
            "proceeds": proceeds,
            POSITION_COL_PNL_DOLLARS: pnl_dollars,
            POSITION_COL_PNL_PCT: pnl_pct,
            POSITION_COL_REASON: reason,
            "quote_completed_at": row.get("quote_completed_at"),
        })

    total_pnl = round(sum(
        float(r.get(POSITION_COL_PNL_DOLLARS, 0) or 0) for r in sell_rows
    ), 2)
    print(f"\n  Total proceeds : ${total_proceeds:,.2f}")
    pnl_sign = "+" if total_pnl >= 0 else ""
    print(f"  Total P&L      : {pnl_sign}${total_pnl:,.2f}")

    if dry_run:
        print(f"\n  {Fore.CYAN}[DRY RUN] No changes written.{Style.RESET_ALL}\n")
        return {"funds_before": 0.0, "funds_after": 0.0, "funds_gained": total_proceeds,
                "realized_pnl": total_pnl}

    # ── Remove sold positions and record trades in database ───────────────────
    sell_date = market_now(TSX_TZ).date().isoformat()
    actually_sold: List[Dict] = []
    for rec in sold_records:
        if require_open_session and not is_market_open():
            print(f"  {Fore.YELLOW}Market closed before remaining sells could execute.{Style.RESET_ALL}")
            break
        if require_open_session and not is_fresh_execution_price(
            rec["sell_price"], rec["quote_completed_at"], MAX_MONITOR_QUOTE_AGE
        ):
            print(f"  {Fore.YELLOW}{rec[SIGNAL_COL_TICKER]}: stale or missing execution quote — sell skipped."
                  f"{Style.RESET_ALL}")
            continue
        ticker = rec[SIGNAL_COL_TICKER]
        # Position removal, trade record, and cash credit happen in ONE
        # transaction — a crash mid-sell can no longer lose the proceeds.
        recorded = insert_trade(
            ticker=ticker,
            entry_date=str(rec[POSITION_COL_ENTRY_DATE]),
            entry_price=float(rec[POSITION_COL_ENTRY_PRICE]),
            shares=float(rec[POSITION_COL_SHARES]),
            sell_date=sell_date,
            sell_price=float(rec["sell_price"]),
            proceeds=float(rec["proceeds"]),
            pnl_dollars=float(rec[POSITION_COL_PNL_DOLLARS]),
            pnl_pct=float(rec[POSITION_COL_PNL_PCT]),
            reason=str(rec[POSITION_COL_REASON]),
            cash_delta=float(rec["proceeds"]),
            remove_position=True,
        )
        if recorded:
            actually_sold.append(rec)
        else:
            # A concurrent process (e.g. a manual_sell.py dashboard click, or
            # the other run mode) already closed this position first — do NOT
            # credit cash or log a trade a second time for one real sale.
            print(
                f"  {Fore.YELLOW}⚠ {ticker}: already closed by another process "
                f"— skipped (no duplicate credit written){Style.RESET_ALL}"
            )

    # Recompute totals from only the sells that were actually written — a
    # skipped race above must not inflate the reported proceeds/P&L.
    total_proceeds = round(sum(float(r["proceeds"]) for r in actually_sold), 2)
    total_pnl = round(sum(float(r.get(POSITION_COL_PNL_DOLLARS, 0) or 0) for r in actually_sold), 2)

    remaining_count = len(get_open_positions_df())
    print(
        f"\n  {Fore.GREEN}✓ Removed {len(actually_sold)} position(s) and recorded trades in database{Style.RESET_ALL}"
    )
    print(f"    Remaining open positions: {remaining_count}")

    # ── Cash already credited atomically with each insert_trade above ─────────
    new_funds = get_cash()
    current_funds = new_funds - total_proceeds

    print(
        f"  {Fore.GREEN}✓ Cash: "
        f"${current_funds:,.2f} + ${total_proceeds:,.2f} "
        f"→ ${new_funds:,.2f}{Style.RESET_ALL}"
    )
    print(f"{'─' * 60}\n")

    if actually_sold:
        send_transaction_email(
            buys=[],
            sells=actually_sold,
            cash_before=current_funds,
            cash_after=new_funds,
            open_positions_count=remaining_count,
            label=label,
        )

    return {
        "funds_before": current_funds,
        "funds_after": new_funds,
        "funds_gained": total_proceeds,
        "realized_pnl": total_pnl,
    }


def drop_stale_sell_rows(sell_rows: List[Dict], today: date) -> List[Dict]:
    """
    Keep only SELL rows priced from today's session.

    When the intraday snapshot fails, compute_signals() falls back to the last
    daily bar — and when the daily download also fails, load_or_fetch_data()
    serves the CSV cache, whose last bar is yesterday's. Selling on that would
    fill at yesterday's price under today's date. A dropped row is not lost:
    the position stays open and the next run re-evaluates it.
    """
    today_iso = today.isoformat()
    fresh = []
    for row in sell_rows:
        if row.get("last_date") == today_iso:
            fresh.append(row)
        else:
            print(
                f"  {Fore.YELLOW}⚠ {row.get(SIGNAL_COL_TICKER)}: SELL not executed — "
                f"price is from {row.get('last_date')}, not today{Style.RESET_ALL}"
            )
    return fresh


# ─────────────────────────────────────────────────────────────────────────────
# REPORT HELPER
# ─────────────────────────────────────────────────────────────────────────────

def _funds_summary_html(funds_before: float, funds_after: float, funds_gained: float,
                        realized_pnl: float = 0.0,
                        unrealised_pnl: float = 0.0,
                        unrealised_position_value: float = 0.0,
                        parked_value: float = 0.0) -> str:
    """
    Render a small HTML card summarising the funds state for this monitor run.

    funds_gained: gross sell proceeds (always >= 0 when positions are closed)
    realized_pnl: actual gain/loss from closed positions (can be negative)
    unrealised_pnl: current paper gain/loss on all positions still open
    unrealised_position_value: current market value of all positions still open
    parked_value: idle cash parked in IDLE_CASH_PARK_TICKER, at its current price
    """

    def _fmt_pnl(pnl: float) -> str:
        sign = "+" if pnl >= 0 else "-"
        return f"{sign}${abs(pnl):,.2f}"

    if funds_gained > 0:
        rpnl_color = "#0a7c4e" if realized_pnl >= 0 else "#c0152f"
        sell_section = (
            f"<li><b>Sold proceeds</b>: ${funds_gained:,.2f}</li>"
            f"<li><b>Realised P&L</b>: "
            f"<span style='color:{rpnl_color};font-weight:bold'>"
            f"{_fmt_pnl(realized_pnl)}</span></li>"
            f"<li><b>Funds after sells</b>: ${funds_after:,.2f}</li>"
        )
    else:
        sell_section = f"<li><b>Funds remaining</b>: ${funds_after:,.2f}</li>"

    if parked_value > 0:
        sell_section += f"<li><b>Parked in {IDLE_CASH_PARK_TICKER}</b>: ${parked_value:,.2f}</li>"
        parts = "cash + open positions + parked"
    else:
        parts = "cash + open positions"

    total_funds_available = funds_after + unrealised_position_value + parked_value
    total_pnl = realized_pnl + unrealised_pnl
    tpnl_color = "#0a7c4e" if total_pnl >= 0 else "#c0152f"
    summary_section = (
        f"<li><b>Total funds available</b>: ${total_funds_available:,.2f}"
        f"<span style='font-size:10px;color:#888888'> ({parts})</span></li>"
        f"<li><b>Total gain/loss</b>: "
        f"<span style='color:{tpnl_color};font-weight:bold'>"
        f"{_fmt_pnl(total_pnl)}</span></li>"
    )

    return (
        "<div style='margin:16px 0;padding:14px 16px;border:1px solid #dde1ea;"
        "background:#ffffff;font-family:Arial,Helvetica,sans-serif;color:#1a1d2e'>"
        "<div style='font-size:13px;font-weight:bold;margin-bottom:8px;'>Funds State</div>"
        f"<ul style='margin:0;padding-left:18px;line-height:1.6'>"
        f"<li><b>Funds before monitor</b>: ${funds_before:,.2f}</li>"
        f"{sell_section}"
        f"{summary_section}"
        "</ul>"
        "</div>"
    )


def _write_position_report(report_file: str, out_df: pd.DataFrame,
                           funds_before: float, funds_after: float,
                           funds_gained: float, realized_pnl: float = 0.0,
                           parked_value: float = 0.0) -> None:
    date_str = date_to_iso_basic(market_today())
    rows = out_df.to_dict("records") if not out_df.empty else []

    # Value every position still open in the database -- not only HOLD rows: a
    # row flagged SELL but not sold (post-close, or a sell held back as a stale
    # price) and a NO_DATA row are still held. Priced at this run's last_close,
    # else at cost (same rule as park_idle_cash).
    marks: Dict[str, float] = {}
    if not out_df.empty and {SIGNAL_COL_TICKER, POSITION_COL_LAST_CLOSE}.issubset(out_df.columns):
        marks = {t: float(px) for t, px in zip(out_df[SIGNAL_COL_TICKER], out_df[POSITION_COL_LAST_CLOSE])
                 if pd.notna(px)}
    held = get_open_positions_df()
    unrealised_pnl = 0.0
    unrealised_position_value = 0.0
    for t, sh, px in zip(held["ticker"], held["shares"], held["entry_price"]):
        mark = marks.get(t, float(px))
        unrealised_position_value += float(sh) * mark
        unrealised_pnl += float(sh) * (mark - float(px))

    append_positions_report(path=report_file, date_str=date_str, rows=rows, unrealised_pnl=unrealised_pnl)

    path = Path(report_file)
    content = path.read_text(encoding="utf-8")
    funds_block = _funds_summary_html(
        funds_before=funds_before,
        funds_after=funds_after,
        funds_gained=funds_gained,
        realized_pnl=realized_pnl,
        unrealised_pnl=unrealised_pnl,
        unrealised_position_value=unrealised_position_value,
        parked_value=parked_value,
    )
    # Funds block is injected just before the report section end marker so it
    # stays visually attached to the day's position table.
    if "<!-- MONITOR_DAY_END -->" in content:
        content = content.replace("<!-- MONITOR_DAY_END -->",
                                  funds_block + "<!-- MONITOR_DAY_END -->", 1)
    elif "</body>" in content:
        content = content.replace("</body>", funds_block + "</body>")
    else:
        content += funds_block
    path.write_text(content, encoding="utf-8")

    print(f"Wrote position monitor HTML report → {path.resolve()}")


def check_stale_data(pos, df: pd.DataFrame, today_bar: Optional[TodayBar]) -> Optional[Dict]:
    """
    Return a stale-position record when pos has no live snapshot and its last
    daily bar is older than the previous trading day, else None.

    A ticker that stopped trading on Yahoo (delisted, moved exchange) is still
    served from the CSV cache, so it read HOLD on a weeks-old bar that no stop
    or time stop could ever fire on (SES.TO: frozen at 2026-09-04 for 7
    weeks). Callers record it as NO_DATA (stale_no_data_row()) and alert
    (send_stale_data_alert()) instead. Shared by every sleeve's monitor.
    """
    if today_bar is not None:
        return None
    last_bar_day = df.index[-1].date()
    if last_bar_day >= previous_trading_day(market_today().date()):
        return None
    return {"ticker": pos.ticker, "last_bar": last_bar_day, "entry_date": pos.entry_date,
            "shares": pos.shares, "last_close": float(df["Close"].iloc[-1])}


def stale_no_data_row(stale_rec: Dict) -> Dict:
    """The monitor-table row for a check_stale_data() record."""
    return {SIGNAL_COL_TICKER: stale_rec["ticker"], POSITION_COL_STATUS: "NO_DATA",
            POSITION_COL_REASON: f"Stale data: last bar {stale_rec['last_bar']}"}


def send_stale_data_alert(stale: List[Dict], title: str = "Position Monitor",
                          sell_cmd: str = "python manual_sell.py TICKER --price X") -> None:
    """Email the positions whose price data has stopped updating. Sent on
    every run until each one is resolved, since none of its exit rules can
    fire in the meantime. title/sell_cmd name the sleeve (subject prefix and
    its manual_sell.py invocation)."""
    lines = [
        f"{len(stale)} open position(s) have no fresh price data, so no stop, "
        "trailing stop or time stop can fire on them:",
        "",
    ]
    for s in stale:
        lines.append(
            f"  {s['ticker']:<12} last bar {s['last_bar']}  close ${s['last_close']:.2f}  "
            f"{s['shares']:g} sh  (entered {s['entry_date']})"
        )
    lines += [
        "",
        "If the ticker no longer trades on Yahoo (delisted, moved exchange), close it",
        "at a real price from another source:",
        f"  {sell_cmd}",
    ]
    send_text_email(f"{title}: stale price data ({len(stale)})", "\n".join(lines))


def park_idle_cash(rows: List[Dict], dry_run: bool) -> int:
    """Core sleeve, pre-close only: park the cash above the buffer in
    IDLE_CASH_PARK_TICKER at its live price (idle_cash.park_excess). Equity
    values open positions at this run's live price, else at cost. Returns
    shares bought."""
    if IDLE_CASH_PARK_TICKER is None:
        return 0
    snap = DEFAULT_PROVIDER.get_execution_snapshot(IDLE_CASH_PARK_TICKER)
    if snap is None:
        print(f"  {Fore.YELLOW}No live {IDLE_CASH_PARK_TICKER} quote — idle cash not parked.{Style.RESET_ALL}")
        return 0
    marks = {r.get(SIGNAL_COL_TICKER): r.get(POSITION_COL_LAST_CLOSE) for r in rows}
    held = get_open_positions_df()
    positions_value = sum(
        float(sh) * float(marks.get(t) or px) for t, sh, px in zip(held["ticker"], held["shares"], held["entry_price"])
    )
    equity = get_cash() + parked_shares() * snap.close + positions_value
    if not is_market_open():
        return 0
    if not is_fresh_execution_price(snap.close, snap.completed_at, MAX_MONITOR_QUOTE_AGE):
        print(f"  {Fore.YELLOW}Stale or invalid {IDLE_CASH_PARK_TICKER} quote — idle cash not parked.{Style.RESET_ALL}")
        return 0
    n = park_excess(snap.close, market_today().date().isoformat(), equity, dry_run=dry_run)
    if n:
        print(f"  {Fore.CYAN}{'[DRY RUN] Would park' if dry_run else 'Parked'} idle cash: {n} "
              f"{IDLE_CASH_PARK_TICKER} @ ${snap.close:.2f}{Style.RESET_ALL}")
    return n


def parked_value() -> float:
    """Market value of the idle cash parked in IDLE_CASH_PARK_TICKER: at its
    live price when there is one, else at the price of its last park trade."""
    held = parked_shares()
    if not held:
        return 0.0
    snap = fetch_intraday_snapshot(IDLE_CASH_PARK_TICKER)
    price = snap.close if snap is not None else get_parked()[IDLE_CASH_PARK_TICKER.upper()]["last_price"]
    return held * price


def __run_send_report():
    cfg = SendConfig(
        file=REPORT_POSITION_PATH,
        date=None,
        dry_run=False,
        alerts_dir=ALERTS_PATH
    )

    send_report(cfg)


# ─────────────────────────────────────────────────────────────────────────────
# MAIN
# ─────────────────────────────────────────────────────────────────────────────

def main() -> None:
    import argparse
    parser = argparse.ArgumentParser(description="Position Monitor")
    parser.add_argument(
        "--mode",
        choices=["pre-close", "post-close"],
        default="pre-close",
        help="pre-close: uses live intraday data + executes sells (default). "
             "post-close: uses completed daily bars, read-only (no sells).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Evaluate exit rules and print planned sells without writing to the database.",
    )
    args = parser.parse_args()
    mode = (
        PositionMonitorMode.PRE_CLOSE
        if args.mode == "pre-close"
        else PositionMonitorMode.POST_CLOSE
    )

    service = "position_monitor"
    run_id = uuid.uuid4().hex

    try:
        lock_path, lock_file = acquire_lock(service)
    except BlockingIOError:
        log(service, run_id, "skip_already_running")
        sys.exit(0)

    log(service, run_id, "start", mode=mode)

    init_db()
    dry_run = args.dry_run
    funds_before = get_cash()
    funds_gained = 0.0
    realized_pnl = 0.0

    # ── Determine run mode ────────────────────────────────────────────────────
    # Market-hours guard: pre-close intraday fetch + sell execution only happen
    # while the TSX is actually open.  If a pre-close run is triggered off-hours
    # (e.g. a systemd Persistent catch-up or a manual run), fall back to daily
    # bars and suppress sells so we never transact on stale prices.
    market_open = is_market_open()
    use_intraday = mode == PositionMonitorMode.PRE_CLOSE and market_open
    pre_close_session = market_today().date() if use_intraday else None
    execute_sells = mode == PositionMonitorMode.PRE_CLOSE and market_open

    if mode == PositionMonitorMode.PRE_CLOSE and not market_open:
        log(service, run_id, "sells_suppressed_market_closed")
        print(f"  {Fore.YELLOW}⚠  Market closed — running informational only, sells suppressed.{Style.RESET_ALL}")

    print(f"\n{'=' * 65}")
    print(f"  {Fore.YELLOW}📊  Position Monitor{Style.RESET_ALL}")
    if use_intraday:
        print(f"  {Fore.CYAN}Mode: PRE-CLOSE  (live 5-min intraday data){Style.RESET_ALL}")
    else:
        print(f"  {Fore.WHITE}Mode: POST-CLOSE  (completed daily bars){Style.RESET_ALL}")
    if execute_sells:
        tag = "[DRY RUN] " if dry_run else ""
        print(f"  {Fore.RED}{tag}Sell execution: ENABLED{Style.RESET_ALL}")
    print(f"{'=' * 65}\n")

    # ── Load positions ────────────────────────────────────────────────────────
    positions = parse_positions_from_db()

    if not positions:
        print("No positions found — nothing to monitor.")
        if execute_sells:
            park_idle_cash([], dry_run)
        lock_file.close()
        sys.exit(0)

    print(f"  Loaded {len(positions)} open position(s) from database\n")

    LOGS_PATH.mkdir(parents=True, exist_ok=True)

    # ── Analyse each position ─────────────────────────────────────────────────
    rows: List[Dict] = []
    stale: List[Dict] = []
    execution_timestamps: Dict[str, Optional[pd.Timestamp]] = {}

    for pos in positions:
        print(f"  {Fore.CYAN}{pos.ticker:<14}{Style.RESET_ALL}", end=" ", flush=True)

        start = (
                pd.Timestamp(pos.entry_date) - pd.Timedelta(days=LOOKBACK_DAYS_BEFORE_ENTRY)
        ).date()

        df = load_or_fetch_data(pos.ticker, start=start, pre_close_session=pre_close_session)

        if df.empty or len(df) < MIN_BARS_REQUIRED:
            print(f"{Fore.YELLOW}insufficient data ({len(df)} bars){Style.RESET_ALL}")
            rows.append({SIGNAL_COL_TICKER: pos.ticker, POSITION_COL_STATUS: "NO_DATA",
                         POSITION_COL_REASON: f"Insufficient bars ({len(df)})"})
            continue

        needed = {"High", "Low", "Close"}
        if not needed.issubset(df.columns):
            missing = sorted(needed - set(df.columns))
            print(f"{Fore.RED}missing columns: {missing}{Style.RESET_ALL}")
            rows.append({SIGNAL_COL_TICKER: pos.ticker, POSITION_COL_STATUS: "BAD_DATA",
                         POSITION_COL_REASON: f"Missing columns: {missing}"})
            continue

        # Fetch live intraday snapshot when market is open
        today_bar: Optional[TodayBar] = None
        if use_intraday:
            today_bar = DEFAULT_PROVIDER.get_execution_snapshot(pos.ticker)
            if today_bar is not None:
                execution_timestamps[pos.ticker] = today_bar.completed_at
                print(
                    f"{Fore.CYAN}[live low={today_bar.low:.2f} "
                    f"close={today_bar.close:.2f} at {today_bar.completed_at}]{Style.RESET_ALL} ",
                    end="",
                )

        stale_rec = check_stale_data(pos, df, today_bar)
        if stale_rec is not None:
            print(f"{Fore.RED}stale data (last bar {stale_rec['last_bar']}){Style.RESET_ALL}")
            rows.append(stale_no_data_row(stale_rec))
            stale.append(stale_rec)
            continue

        result = compute_signals(
            pos, df, today_bar=today_bar, planned_stop=pos.stop_price, pre_close_session=pre_close_session
        )

        status = result.get(POSITION_COL_STATUS, "")
        color = Fore.RED if status == "SELL" else Fore.GREEN
        print(
            f"{color}{status}{Style.RESET_ALL}  "
            f"pnl={result.get('pnl_%', '?')}%  "
            f"stop={result.get('stop_price', '?')}  "
            f"{result.get('reason', '')}"
        )

        rows.append(result)

    if stale and not dry_run:
        send_stale_data_alert(stale)

    # ── Build output DataFrame ────────────────────────────────────────────────
    out_df = pd.DataFrame(rows)

    if "status" in out_df.columns:
        out_df["__rank"] = out_df["status"].map({"SELL": 0, "HOLD": 1}).fillna(9)
        asc = [True, False] if "pnl_%" in out_df.columns else [True]
        cols = ["__rank", "pnl_%"] if "pnl_%" in out_df.columns else ["__rank"]
        out_df = out_df.sort_values(cols, ascending=asc).drop(columns=["__rank"])

    # ── Print table ───────────────────────────────────────────────────────────
    pd.set_option("display.width", 240)
    pd.set_option("display.max_columns", 50)
    print(f"\n{'=' * 65}")
    print(out_df.to_string(index=False))
    print(f"{'=' * 65}\n")

    # ── Write daily log ────────────────────────────────────────────────────────
    today_str = date_to_iso_basic(market_today())
    log_path = LOGS_PATH / f"position_monitor_{today_str}.csv"
    out_df.to_csv(log_path, index=False)
    print(f"Log saved → {log_path.resolve()}")

    if execute_sells and not is_market_open():
        execute_sells = False
        log(service, run_id, "sells_suppressed_market_closed")
        print(f"  {Fore.YELLOW}Market closed during quote collection. Sells suppressed.{Style.RESET_ALL}")

    # ── Execute sells if requested ────────────────────────────────────────────
    if execute_sells:
        sell_rows = [
            r for r in rows
            if r.get(POSITION_COL_STATUS) == "SELL"
               and r.get(POSITION_COL_LAST_CLOSE) is not None
               and r.get(POSITION_COL_SHARES) is not None
        ]
        had_sell_signals = bool(sell_rows)
        sell_rows = drop_stale_sell_rows(sell_rows, market_now(TSX_TZ).date())
        executable_rows = []
        for row in sell_rows:
            ticker = row[SIGNAL_COL_TICKER]
            completed_at = execution_timestamps.get(ticker)
            if is_fresh_execution_price(row[POSITION_COL_LAST_CLOSE], completed_at, MAX_MONITOR_QUOTE_AGE):
                executable_rows.append({**row, "quote_completed_at": completed_at})
            else:
                print(f"  {Fore.YELLOW}{ticker}: stale or missing execution quote — sell skipped.{Style.RESET_ALL}")
        sell_rows = executable_rows

        if sell_rows:
            funds_state = execute_virtual_sells(
                sell_rows=sell_rows,
                dry_run=dry_run,
                require_open_session=True,
            )
            funds_before = funds_state.get("funds_before", funds_before)
            funds_gained = funds_state.get("funds_gained", 0.0)
            realized_pnl = funds_state.get("realized_pnl", 0.0)
        elif not had_sell_signals:
            print(f"\n  {Fore.GREEN}✅  No SELL signals — all positions held.{Style.RESET_ALL}")
    else:
        sell_count = len([r for r in rows if r.get(POSITION_COL_STATUS) == "SELL"])
        if sell_count:
            print(
                f"\n  {Fore.YELLOW}⚠  {sell_count} SELL signal(s) detected. "
                f"Sells execute only in a pre-close run while the market is open.{Style.RESET_ALL}"
            )

    # ── Park idle cash (after the sells, so today's proceeds are included) ───
    if execute_sells:
        park_idle_cash(rows, dry_run)

    # A dry run changes nothing, so it neither adds a day to the shared report
    # file (which every later run emails) nor sends one.
    if dry_run:
        print(f"  {Fore.CYAN}[DRY RUN] Report not written or emailed.{Style.RESET_ALL}")
    else:
        # ── Write standalone position monitor HTML report ────────────────────
        report_file = str(Path(REPORT_POSITION_PATH))
        _write_position_report(
            report_file=report_file,
            out_df=out_df,
            funds_before=funds_before,
            funds_after=get_cash(),  # after the sells and any parking
            funds_gained=funds_gained,
            realized_pnl=realized_pnl,
            parked_value=parked_value(),
        )

        # ── Send HTML report via email ─────────────────────────────────────────
        __run_send_report()

    log(service, run_id, "completed", positions=len(positions), mode=mode)
    lock_file.close()


if __name__ == "__main__":
    main()
