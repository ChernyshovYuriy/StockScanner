"""
backtest_runner.py
==================
Phase 4 — Day-by-day historical backtest runner.

Simulates the live trading workflow faithfully, one trading day at a time:

  For each day D in [start_date, end_date]:

    1. AFTER-CLOSE (D 16:05 ET)
       a. Set clock to D 16:05
       b. Run screener  — score all tickers using only data up to D
       c. Run pipeline  — detect patterns, update signal DB, emit buy intents

    2. NEXT OPEN (D+1 09:31 ET)
       a. Set clock to D+1 09:31
       b. Execute buys  — fill CONFIRMED intents at D+1 open price
       c. Deduct cost from PortfolioState.cash (equal allocation)

    3. DAILY MONITOR (every D in hold period)
       a. Run position_monitor.compute_signals on data up to D
       b. If SELL — execute at D close price, add proceeds to cash

  Capital flows:
    cash  ←  starts at initial_capital
    cash  →  decreases on buy  (D+1 open price × whole shares)
    cash  ←  increases on sell (D close price × shares)
    realized_pnl accumulated in PortfolioState

Non-goals / constraints (see architecture doc):
  - Does NOT change any scoring, pattern detection, or sizing logic
  - Does NOT alter the signal state machine
  - Existing modules (auto_pipeline, position_monitor, canadian_stock_screener)
    are called with injected dependencies — their code is not modified here
  - No lookahead: every call receives only data up to the current sim_date

Usage:
    from backtest_runner import BacktestConfig, BacktestRunner

    cfg = BacktestConfig(
        tickers       = ["RY.TO", "TD.TO", "ENB.TO", "XIU.TO"],
        start_date    = "2023-01-01",
        end_date      = "2024-01-01",
        initial_cash  = 100_000.0,
        risk_pct      = 1.0,
        top_n_buys    = 3,
    )
    runner = BacktestRunner(cfg)
    results = runner.run()
    print(results.summary())
    results.trade_log_df().to_csv("backtest_trades.csv", index=False)
    results.equity_curve_df().to_csv("backtest_equity.csv", index=False)
"""

from __future__ import annotations

import math
import warnings
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Dict, List, Optional, Tuple

import pandas as pd

from market_data import HistoricalSliceProvider
from portfolio import ClosedTrade, OpenPosition, PortfolioState
from position_monitor import ExitParams
from time_utils import TSX_TZ, set_backtest_clock

warnings.filterwarnings("ignore")


# ─────────────────────────────────────────────────────────────────────────────
# CONFIGURATION
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class BacktestConfig:
    """All parameters for a single backtest run."""

    # Universe
    tickers: List[str]  # must include benchmark (e.g. "XIU.TO")
    benchmark: str = "XIU.TO"

    # Point-in-time universe. None = screen every ticker in `tickers` on every
    # day (legacy). Set to swing_tickers.Thresholds() to treat `tickers` as the
    # RAW list (can_tickers_full) and screen, each week, only the names that
    # passed swing_tickers.py's filters on the previous week's close — the
    # way the live CAN_TICKERS_URL list is built (rebuilt weekly from the raw
    # list). Screening today's published list instead backtests names
    # selected on today's ATR/trend readings: look-ahead that overstated the
    # 2022-10..2026-10 walk-forward return ~3x (see run_backtest.py).
    universe_filter: Optional["Thresholds"] = None
    _universe_cache: Dict = field(default_factory=dict, repr=False)

    # Date range
    start_date: str = "2023-01-01"  # ISO string, inclusive
    end_date: str = "2024-01-01"  # ISO string, exclusive (last day analysed is end_date - 1 bday)

    # Capital
    initial_cash: float = 100_000.0
    risk_pct: float = 1.0  # % of account risked per trade

    # Screener / pipeline params
    lookback_days: int = 504  # bars fed to screener
    top_n_buys: int = 3  # max concurrent positions opened per day
    min_score: float = 0.0  # min composite_score to be eligible for buy.
    # NOTE: 55.0 is appropriate for 100+ ticker universes where RS percentile
    # ranking is meaningful. For small universes (< 20 tickers) use 0.0 and
    # let pattern detection (CONFIRMED state) be the real filter.
    min_avg_volume: int = 100_000
    min_price: float = 2.0

    # Screener frequency: run full scoring every N trading days.
    # Pattern detection still runs every day; only scoring is throttled.
    # Default=5 (weekly). Use 1 to score every day (slower, large universes).
    screener_frequency: int = 5

    # Max tickers passed to pattern detection each day.
    # Mirrors auto_pipeline.py max_tracked_tickers=40 (live default).
    # Reducing this is the single biggest speed lever for large universes.
    max_tracked_tickers: int = 40

    # Pipeline detection params (mirrors PipelineConfig defaults)
    atr_period: int = 14
    atr_stop_mult: float = 1.5
    min_rr: float = 2.0

    # Simulation hours (ET) — only affects the clock pin, not logic
    after_close_hour: int = 16
    after_close_min: int = 5
    next_open_hour: int = 9
    next_open_min: int = 31

    # Exit rule overrides — None = use position_monitor.py defaults (live behaviour).
    # Pass an ExitParams instance to tune stops/time-stop for backtesting.
    exit_params: Optional[ExitParams] = field(default=None, repr=False)

    # Data provider override (optional — for tests or pre-loaded data)
    _provider: Optional[HistoricalSliceProvider] = field(
        default=None, repr=False
    )

    # Market regime filter — only open NEW positions when benchmark is in uptrend.
    # When True: buys are blocked whenever benchmark_close < benchmark_sma200.
    # When False (default): no filter, all confirmed signals are acted on.
    # Sells / position management are NEVER blocked regardless of this setting.
    regime_filter: bool = False

    # Pre-computed screener cache: {trading_day_index: pd.DataFrame}
    # Injected by the sweep runner to avoid recomputing scores per combo.
    # None = compute fresh each run (default, single-run mode).
    _screener_cache: Optional[Dict] = field(default=None, repr=False)

    # Gap filter: skip a buy if open price > intent_entry * (1 + gap_filter_pct/100).
    # None = no filter (buy at any open price, matches pre-2026-05 backtest behaviour).
    # Set to match the live GAP_FILTER_PCT in config.py (None — disabled — since
    # 2026-07; was 2.0 before the fixed-value head-to-head showed it hurt).
    gap_filter_pct: Optional[float] = None
    # Skip a buy whose next open is below the intent's planned entry (the
    # trigger), i.e. a reclaim/breakout that hasn't happened at the fill.
    # False (default) = buy at the open regardless, matching live.
    skip_below_trigger: bool = False

    # Live-parity position cap: max concurrent open positions.
    # None = unlimited (pre-2026-07 backtest behaviour, cash is the only limit).
    # Set to 8 to match the live MAX_POSITIONS in config.py.
    max_positions: Optional[int] = None

    # Sector concentration cap — max concurrent open positions in the same
    # GICS sector (per sector_map). None = unlimited (default, matches
    # current live behaviour — no sector control exists anywhere in the
    # pipeline). Requires sector_map to have any effect.
    max_per_sector: Optional[int] = None

    # ticker -> GICS sector string, used only by max_per_sector. None/missing
    # tickers are treated as sector "Unknown" and capped like any other sector.
    sector_map: Optional[Dict[str, str]] = field(default=None, repr=False)

    # Momentum sleeve only (see config.py MOMENTUM_* / auto_pipeline.py
    # _detect_momentum_breakout). False = live behaviour unchanged (default —
    # the core sleeve's backtest never sets this).
    enable_momentum_breakout: bool = False

    # Position sizing mode for buys:
    #   "equal_split" — allocation = cash / n_actionable per morning
    #                   (pre-2026-07 backtest behaviour)
    #   "live"        — mirrors virtual_buy.py: shares = min(risk-based, cap-based)
    #                   where dollar_risk = base × risk_pct% against the fill
    #                   price−stop (a fill at/below the stop is skipped, as
    #                   live does), and the position value is capped at
    #                   base / remaining open slots.  Falls back to cap-only
    #                   sizing when the intent carries no usable stop (same as live).
    sizing: str = "equal_split"

    # Base amount the "live" sizing formulas draw from:
    #   "cash"   — uninvested cash only (parity with current virtual_buy.py)
    #   "equity" — cash + mark-to-market of open positions (proposed fix so the
    #              per-slot cap stays constant as the book fills)
    sizing_basis: str = "cash"

    # ── Idle-cash plan, Phase 2 (reports/idle_cash/). Every default below is
    #    the pre-existing behaviour. ──────────────────────────────────────────
    # Trading costs on every stock fill: spread/slippage moves the fill price
    # against the trade by stock_spread_bps (buys higher, sells lower), and a
    # flat commission_per_order is paid from cash on each buy and each sell.
    costs_enabled: bool = False
    commission_per_order: float = 0.0
    stock_spread_bps: float = 10.0

    # Interest on uninvested cash. "none": cash earns nothing. "cash_etf":
    # each simulated day, cash grows by that day's return in
    # cash_yield_returns (date -> daily total return, e.g. CASH.TO's
    # adjusted-close change); a day missing from the map earns nothing.
    cash_yield_source: str = "none"
    cash_yield_returns: Optional[Dict[date, float]] = field(default=None, repr=False)

    # Exit ordering within a bar. "current": every exit is decided on the
    # day's close and filled there (stop_trigger="close"). "conservative":
    # the stop is a resting order at the level computed from bars BEFORE
    # today (so today's high can't arm or raise it); it fills first whenever
    # today's low reaches it, and the close-based rules (giveback, time stop,
    # close below the stop) apply only if it didn't.
    same_bar_rule: str = "current"

    # "conservative" same_bar_rule only: an open that gaps through the
    # resting stop fills at the open (realistic) instead of at the stop level.
    gap_fills: bool = False

    # ── Idle-cash plan, Phase 3 (reports/idle_cash/03_matrix/DECISION_RULES.md).
    #    Default "cash" is the pre-existing behaviour. ─────────────────────────
    # Where uninvested money sits. "cash": in cash (earning cash_yield_source,
    # if set). "xiu_always": parked in the benchmark (XIU). "xiu_gated":
    # parked in the benchmark only while its prior close is >= its 200-day
    # SMA, otherwise cash. In both XIU modes the swing book is still sized
    # from PortfolioState.cash, which acts as a shadow ledger exactly as in
    # "cash" mode; the real account (_IdleCashAccount) funds stock buys by
    # selling XIU at the open and parks exit proceeds at the close.
    idle_cash_mode: str = "cash"
    # Spread/slippage per side on XIU fills (costs_enabled only).
    xiu_spread_bps: float = 2.0
    # Real cash kept back as a buffer, and the smallest excess worth
    # parking, both as % of the prior close's real equity.
    idle_buffer_pct: float = 1.0
    idle_min_trade_pct: float = 3.0


# ─────────────────────────────────────────────────────────────────────────────
# RESULT CONTAINER
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class DayLog:
    """Per-day record for the equity curve and audit log."""
    sim_date: date
    cash: float
    open_value: float  # mark-to-market of open positions at day close
    total_equity: float  # cash + open_value + xiu_value
    realized_pnl: float
    open_tickers: List[str]
    buys_today: List[str]  # tickers bought on this day's D+1 open
    sells_today: List[str]  # tickers sold on this day
    xiu_value: float = 0.0  # parked benchmark shares at day close (idle_cash_mode != "cash")


class BacktestResults:
    """
    Holds all backtest output.  Provides convenience methods to convert
    to DataFrames for analysis and reporting.
    """

    def __init__(
            self,
            cfg: BacktestConfig,
            day_logs: List[DayLog],
            trades: List[ClosedTrade],
            open_positions: Optional[Dict[str, OpenPosition]] = None,
            costs: float = 0.0,
            cash_yield: float = 0.0,
            idle_log: Optional[pd.DataFrame] = None,
    ):
        self.cfg = cfg
        self.day_logs = day_logs
        self.trades = trades
        # Positions still held on the last simulated day (marked to market in
        # the equity curve, absent from trades) — analysis only.
        self.open_positions = open_positions or {}
        # Totals from BacktestConfig.costs_enabled / .cash_yield_source (0.0 when off).
        self.costs = costs
        self.cash_yield = cash_yield
        # Real-account daily log from BacktestConfig.idle_cash_mode != "cash"
        # (_IdleCashAccount.log); None in "cash" mode.
        self.idle_log = idle_log

    # ── DataFrames ────────────────────────────────────────────────────────────

    def equity_curve_df(self) -> pd.DataFrame:
        rows = [
            {
                "date": d.sim_date,
                "cash": round(d.cash, 2),
                "open_value": round(d.open_value, 2),
                "xiu_value": round(d.xiu_value, 2),
                "total_equity": round(d.total_equity, 2),
                "realized_pnl": round(d.realized_pnl, 2),
                "open_count": len(d.open_tickers),
            }
            for d in self.day_logs
        ]
        return pd.DataFrame(rows)

    def trade_log_df(self) -> pd.DataFrame:
        if not self.trades:
            return pd.DataFrame(columns=[
                "ticker", "entry_date", "sell_date", "entry_price",
                "sell_price", "shares", "pnl", "pnl_pct", "holding_days",
                "pattern", "stop_price", "exit_reason",
            ])
        return pd.DataFrame([
            {
                "ticker": t.ticker,
                "entry_date": t.entry_date,
                "sell_date": t.sell_date,
                "entry_price": t.entry_price,
                "sell_price": t.sell_price,
                "shares": t.shares,
                "pnl": round(t.pnl, 2),
                "pnl_pct": round(t.pnl_pct, 2),
                "holding_days": t.holding_days,
                "pattern": t.pattern,
                "stop_price": t.stop_price,
                "exit_reason": t.exit_reason,
            }
            for t in self.trades
        ])

    # ── Summary stats ─────────────────────────────────────────────────────────

    def summary(self) -> str:
        eq = self.equity_curve_df()
        tl = self.trade_log_df()

        if eq.empty:
            return "No simulation data."

        start_eq = float(eq["total_equity"].iloc[0])
        end_eq = float(eq["total_equity"].iloc[-1])
        total_ret_pct = (end_eq / start_eq - 1.0) * 100.0 if start_eq > 0 else 0.0

        # Max drawdown on equity curve
        equity = eq["total_equity"]
        roll_max = equity.cummax()
        dd = (equity - roll_max) / roll_max * 100
        max_dd = float(dd.min())

        # Trade stats
        n_trades = len(tl)
        win_rate = 0.0
        avg_win = 0.0
        avg_loss = 0.0
        profit_factor = 0.0
        avg_hold = 0.0

        if n_trades > 0:
            winners = tl[tl["pnl"] > 0]
            losers = tl[tl["pnl"] <= 0]
            win_rate = len(winners) / n_trades * 100
            avg_win = float(winners["pnl"].mean()) if not winners.empty else 0.0
            avg_loss = float(losers["pnl"].mean()) if not losers.empty else 0.0
            gross_profit = float(winners["pnl"].sum()) if not winners.empty else 0.0
            gross_loss = abs(float(losers["pnl"].sum())) if not losers.empty else 0.0
            profit_factor = gross_profit / gross_loss if gross_loss > 0 else float("inf")
            avg_hold = float(tl["holding_days"].mean())

        lines = [
            f"{'─' * 55}",
            f"  Backtest Summary",
            f"{'─' * 55}",
            f"  Period          : {self.cfg.start_date} → {self.cfg.end_date}",
            f"  Initial capital : ${self.cfg.initial_cash:>12,.2f}",
            f"  Final equity    : ${end_eq:>12,.2f}",
            f"  Total return    : {total_ret_pct:>+.2f}%",
            f"  Max drawdown    : {max_dd:.2f}%",
            f"  Realized P&L    : ${float(eq['realized_pnl'].iloc[-1]):>+,.2f}",
            f"{'─' * 55}",
            f"  Total trades    : {n_trades}",
            f"  Win rate        : {win_rate:.1f}%",
            f"  Avg win         : ${avg_win:>+,.2f}",
            f"  Avg loss        : ${avg_loss:>+,.2f}",
            f"  Profit factor   : {profit_factor:.2f}",
            f"  Avg hold (days) : {avg_hold:.1f}",
            f"{'─' * 55}",
        ]
        return "\n".join(lines)


# ─────────────────────────────────────────────────────────────────────────────
# HELPERS
# ─────────────────────────────────────────────────────────────────────────────

def _trading_days(start: str, end: str) -> List[date]:
    """Return a sorted list of TSX trading days in [start, end).

    Business days minus TSX_HOLIDAYS, matching the calendar
    is_market_open()/previous_trading_day() actually enforce live —
    otherwise the backtest simulates a full screener/pipeline/monitor pass
    on days (e.g. Good Friday) the live system would never run on, and the
    live-only intent-staleness rule (an intent expires if it misses the
    first trading day after its signal date, skipping holidays) has no
    backtest equivalent at all. Note TSX_HOLIDAYS in time_utils.py only
    covers 2026-2027 today, so this is a no-op for older backtest ranges
    until that list is extended.
    """
    from time_utils import TSX_HOLIDAYS, ISO_DATE_EXTENDED
    idx = pd.bdate_range(start=start, end=end, inclusive="left")
    return [ts.date() for ts in idx if ts.strftime(ISO_DATE_EXTENDED) not in TSX_HOLIDAYS]


# Max calendar-day gap between a ticker's most recent bar and the current
# sim date before its data is treated as stale (delisted/halted/vendor
# dropped coverage) rather than "market closed for a few days". The longest
# real TSX gap between trading days is the Dec 25 / Boxing Day(observed) /
# Jan 1 holiday cluster (~5-6 calendar days); 10 gives headroom for that
# without masking a genuine data outage.
_STALE_DATA_MAX_GAP_DAYS = 10


def _last_bar_age_days(df: pd.DataFrame, as_of: pd.Timestamp) -> int:
    """Calendar days between df's most recent bar and as_of. df must be non-empty."""
    return (pd.Timestamp(as_of).normalize() - df.index[-1].normalize()).days


def _mark_to_market(
        open_positions: Dict[str, OpenPosition],
        provider: HistoricalSliceProvider,
        as_of: pd.Timestamp,
) -> float:
    """Sum of last-close × shares for all open positions as of as_of.

    A ticker whose data has gone stale (see _STALE_DATA_MAX_GAP_DAYS) is
    treated the same as "data unavailable" below — HistoricalSliceProvider.get()
    keeps returning the last real bars forever once a ticker's feed stops, so
    without this check a delisted/halted name would silently mark-to-market
    at its frozen last-known price for the rest of the backtest instead of
    hitting the existing missing-data fallback.
    """
    total = 0.0
    for ticker, pos in open_positions.items():
        try:
            df = provider.get(ticker, as_of=as_of)
            if not df.empty and _last_bar_age_days(df, as_of) <= _STALE_DATA_MAX_GAP_DAYS:
                total += float(df["Close"].iloc[-1]) * pos.shares
            else:
                # No fresh data (missing or stale) — use cost basis as fallback
                total += pos.cost_basis
        except (KeyError, Exception):
            # If data unavailable, use cost basis as fallback
            total += pos.cost_basis
    return total


def _next_open_price(
        ticker: str,
        provider: HistoricalSliceProvider,
        after: pd.Timestamp,
) -> Optional[float]:
    """
    Return the Open price of the first bar strictly after `after`.
    Returns None if no such bar exists in the dataset.
    """
    try:
        full = provider._data.get(ticker)
        if full is None or full.empty:
            return None
        future = full.loc[full.index > after]
        if future.empty:
            return None
        return float(future["Open"].iloc[0])
    except Exception:
        return None


def _day_close_price(
        ticker: str,
        provider: HistoricalSliceProvider,
        on: pd.Timestamp,
) -> Optional[float]:
    """Return the Close price for the bar on `on` (exact date match).

    Returns None — same as "no data at all" — when the ticker's most recent
    bar is stale (see _STALE_DATA_MAX_GAP_DAYS): HistoricalSliceProvider.get()
    keeps returning the last real bars forever once a ticker's feed goes
    dark, so without this check a delisted/halted name would silently fill a
    sell at its frozen last-known price instead of the caller's existing
    flat-exit fallback.
    """
    try:
        df = provider.get(ticker, as_of=on)
        if df.empty or _last_bar_age_days(df, on) > _STALE_DATA_MAX_GAP_DAYS:
            return None
        day = df[df.index.normalize() == on.normalize()]
        if day.empty:
            return float(df["Close"].iloc[-1])  # fallback: last available (still fresh)
        return float(day["Close"].iloc[-1])
    except Exception:
        return None


# ─────────────────────────────────────────────────────────────────────────────
# SCREENER STEP  (after close D)
# ─────────────────────────────────────────────────────────────────────────────

def _point_in_time_universe(
        cfg: BacktestConfig,
        provider: HistoricalSliceProvider,
        sim_date: pd.Timestamp,
) -> List[str]:
    """
    The tickers in cfg.tickers that passed swing_tickers.py's filters
    (cfg.universe_filter) on the last close BEFORE sim_date's week began —
    one rebuild per week, like the live list. Cached per week on cfg.
    """
    import time_utils
    from swing_tickers import analyze_symbol, pass_filters

    sim_date = pd.Timestamp(sim_date).normalize()
    week_start = sim_date - pd.Timedelta(days=sim_date.weekday())
    if week_start in cfg._universe_cache:
        return cfg._universe_cache[week_start]

    data = provider._data
    bench = data.get(cfg.benchmark)
    bench_close = None
    if bench is not None:
        bench_close = bench.loc[bench.index < week_start, "Close"].iloc[-252:]
    if bench_close is None or bench_close.empty:
        cfg._universe_cache[week_start] = []
        return []
    as_of = bench_close.index[-1]

    # analyze_symbol() judges staleness against market_today(): pin the clock
    # to that close for the rebuild, then restore whatever the caller had.
    saved = time_utils._backtest_now
    set_backtest_clock(datetime(as_of.year, as_of.month, as_of.day, 18, 0, tzinfo=TSX_TZ))
    try:
        passed = []
        for ticker in cfg.tickers:
            if ticker == cfg.benchmark or ticker not in data:
                continue
            df = data[ticker]
            df = df.loc[df.index < week_start].iloc[-252:]
            if len(df) < 60:
                continue
            ok, _ = pass_filters(analyze_symbol(df, bench_close), cfg.universe_filter)
            if ok:
                passed.append(ticker)
    finally:
        time_utils._backtest_now = saved

    cfg._universe_cache[week_start] = passed
    return passed


def _run_screener_step(
        cfg: BacktestConfig,
        provider: HistoricalSliceProvider,
        sim_date: pd.Timestamp,
) -> pd.DataFrame:
    """
    Run the stock screener using only data up to sim_date.

    Returns a DataFrame of scored tickers (may be empty on data failures).
    Screener CONFIG is reused from the live module — no logic changes.
    """
    from canadian_stock_screener import (
        DataManager, ScreenerConfig, ScoreCalculator,
        StockScreener, BENCHMARK, TechnicalIndicators,
    )

    if cfg.universe_filter is not None:
        universe_tickers = _point_in_time_universe(cfg, provider, sim_date)
        if not universe_tickers:
            return pd.DataFrame()
    else:
        universe_tickers = [t for t in cfg.tickers if t != cfg.benchmark]

    screener_cfg = ScreenerConfig(
        lookback_days=cfg.lookback_days,
        top_n=min(len(universe_tickers), 50),  # ScreenerConfig max is 50
        min_avg_volume=cfg.min_avg_volume,
        min_price=cfg.min_price,
        weights={
            "stage2_score": 0.20,
            "rs_score": 0.20,
            "macd_score": 0.15,
            "obv_score": 0.15,
            "adx_score": 0.10,
            "vam_score": 0.10,
            "breakout_score": 0.10,
        },
    )
    dm = DataManager(
        tickers_source=universe_tickers,
        provider=provider,
    )
    screener = StockScreener(screener_cfg, dm)

    # Inject the cutoff so download_data delegates to the provider
    data = dm.download_data(cfg.lookback_days, as_of=sim_date)
    if BENCHMARK not in data or not data:
        return pd.DataFrame()

    bench_close = data[BENCHMARK]["Close"]
    score_calc = ScoreCalculator(screener_cfg)
    ti = TechnicalIndicators()

    rs_vals = []
    for tkr, df in data.items():
        if tkr == BENCHMARK:
            continue
        try:
            common = df["Close"].index.intersection(bench_close.index)
            if len(common) < 60:
                continue
            c = df["Close"].loc[common]
            b = bench_close.loc[common]
            rs = (c.iloc[-1] / c.iloc[-60] - 1 - (b.iloc[-1] / b.iloc[-60] - 1)) * 100
            rs_vals.append(float(rs))
        except Exception:
            pass

    rows = []
    for tkr in dm.tickers:
        if tkr not in data:
            continue
        df = data[tkr]
        close = df["Close"]
        high = df["High"]
        low = df["Low"]
        volume = df["Volume"]
        avg_vol = float(volume.iloc[-20:].mean())
        last_price = float(close.iloc[-1])
        if avg_vol < cfg.min_avg_volume or last_price < cfg.min_price:
            continue
        try:
            s2 = score_calc.score_stage2(close)
            rs = score_calc.score_relative_strength(close, bench_close, rs_vals)
            mac = score_calc.score_macd(close)
            ob = score_calc.score_obv(close, volume)
            adx = score_calc.score_adx(high, low, close)
            vam = score_calc.score_vam(close)
            brk = score_calc.score_breakout(close, high, volume)
            w = screener_cfg.weights
            composite = (s2 * w["stage2_score"] + rs * w["rs_score"] +
                         mac * w["macd_score"] + ob * w["obv_score"] +
                         adx * w["adx_score"] + vam * w["vam_score"] +
                         brk * w["breakout_score"])
            rows.append({
                "ticker": tkr,
                "composite_score": round(composite, 2),
                "price": round(last_price, 4),
            })
        except Exception:
            pass

    return (pd.DataFrame(rows)
            .sort_values("composite_score", ascending=False)
            .reset_index(drop=True))


# ─────────────────────────────────────────────────────────────────────────────
# PIPELINE STEP  (after close D)
# ─────────────────────────────────────────────────────────────────────────────

def _run_pipeline_step(
        screener_df: pd.DataFrame,
        provider: HistoricalSliceProvider,
        sim_date: pd.Timestamp,
        cfg: BacktestConfig,
        signal_db: pd.DataFrame,
) -> Tuple[List[Dict], pd.DataFrame]:
    """
    Run pattern detection on the screener's top candidates.

    Returns (buy_intents, updated_signal_db).
    buy_intents is a list of dicts with entry/stop/rr for CONFIRMED patterns.
    signal_db is the updated in-memory state (NOT written to disk here).
    """
    from auto_pipeline import (
        detect_all_patterns, compute_levels, expire_missing_tickers, invalidation_check,
        STATE_CONFIRMED, STATE_AT_PIVOT, STATE_ACTIVE, STATE_FAILED,
        SIGNAL_COL_TICKER, SIGNAL_COL_PATTERN, SIGNAL_COL_STATE,
        SIGNAL_COL_FIRST_SEEN, SIGNAL_COL_LAST_SEEN, SIGNAL_COL_DAYS_IN_STATE,
        SIGNAL_COL_CONSECUTIVE_SCREENER_DAYS, SIGNAL_COL_ENTRY, SIGNAL_COL_STOP,
        SIGNAL_COL_TARGET_2R, SIGNAL_COL_TARGET_3R, SIGNAL_COL_RISK_PCT,
        SIGNAL_COL_PIVOT_PRICE, SIGNAL_COL_DETAIL, SIGNAL_COL_ALERT_SENT,
    )

    if screener_df.empty:
        return [], signal_db

    tracked = screener_df["ticker"].tolist()
    db = signal_db.copy()
    db = expire_missing_tickers(db, tracked, sim_date)
    intents = []

    for _, row in screener_df.iterrows():
        ticker = row["ticker"]
        score = row["composite_score"]
        if score < cfg.min_score:
            continue

        try:
            df = provider.get(ticker, as_of=sim_date)
        except KeyError:
            continue

        if df.empty or len(df) < 60:
            continue

        df.index = pd.to_datetime(df.index).tz_localize(None)
        close = df["Close"].squeeze()
        high = df["High"].squeeze()
        low = df["Low"].squeeze()
        last_price = float(close.iloc[-1])

        # Check invalidation for existing signals
        existing = db[db[SIGNAL_COL_TICKER] == ticker]
        for idx, ex_row in existing.iterrows():
            if ex_row[SIGNAL_COL_STATE] in (STATE_ACTIVE, STATE_AT_PIVOT, STATE_CONFIRMED):
                if invalidation_check(ticker, df, ex_row):
                    db.at[idx, SIGNAL_COL_STATE] = STATE_FAILED
                    db.at[idx, SIGNAL_COL_DETAIL] = "Invalidation rule triggered"
                    db.at[idx, SIGNAL_COL_LAST_SEEN] = sim_date

        patterns = detect_all_patterns(ticker, df, enable_momentum_breakout=cfg.enable_momentum_breakout)
        if not patterns:
            continue

        best = patterns[0]
        pattern = best["pattern"]
        state = best["state"]
        pivot = best.get("pivot", last_price)
        detail = best["detail"]

        entry = round(pivot * 1.005, 2)
        levels = compute_levels(close, high, low, entry,
                                cfg.atr_period, cfg.atr_stop_mult)
        rr = ((levels["target_2r"] - levels["entry"]) /
              max(levels["entry"] - levels["stop"], 0.01))

        # Update signal DB
        match = db[(db[SIGNAL_COL_TICKER] == ticker) &
                   (db[SIGNAL_COL_PATTERN] == pattern)]
        if match.empty:
            new_row = {
                SIGNAL_COL_TICKER: ticker,
                SIGNAL_COL_PATTERN: pattern,
                SIGNAL_COL_STATE: state,
                SIGNAL_COL_FIRST_SEEN: sim_date,
                SIGNAL_COL_LAST_SEEN: sim_date,
                SIGNAL_COL_DAYS_IN_STATE: 1,
                SIGNAL_COL_CONSECUTIVE_SCREENER_DAYS: 1,
                SIGNAL_COL_ENTRY: levels["entry"],
                SIGNAL_COL_STOP: levels["stop"],
                SIGNAL_COL_TARGET_2R: levels["target_2r"],
                SIGNAL_COL_TARGET_3R: levels["target_3r"],
                SIGNAL_COL_RISK_PCT: levels["risk_pct"],
                SIGNAL_COL_PIVOT_PRICE: pivot,
                SIGNAL_COL_DETAIL: detail,
                SIGNAL_COL_ALERT_SENT: False,
            }
            db = pd.concat([db, pd.DataFrame([new_row])], ignore_index=True)
        else:
            i = match.index[0]
            old_state = db.at[i, SIGNAL_COL_STATE]
            db.at[i, SIGNAL_COL_STATE] = state
            db.at[i, SIGNAL_COL_LAST_SEEN] = sim_date
            db.at[i, SIGNAL_COL_DETAIL] = detail
            db.at[i, SIGNAL_COL_ENTRY] = levels["entry"]
            db.at[i, SIGNAL_COL_STOP] = levels["stop"]
            db.at[i, SIGNAL_COL_TARGET_2R] = levels["target_2r"]
            db.at[i, SIGNAL_COL_TARGET_3R] = levels["target_3r"]
            db.at[i, SIGNAL_COL_RISK_PCT] = levels["risk_pct"]
            db.at[i, SIGNAL_COL_PIVOT_PRICE] = pivot
            if old_state == state:
                db.at[i, SIGNAL_COL_DAYS_IN_STATE] = (
                        int(db.at[i, SIGNAL_COL_DAYS_IN_STATE] or 1) + 1
                )
            else:
                db.at[i, SIGNAL_COL_DAYS_IN_STATE] = 1
                db.at[i, SIGNAL_COL_ALERT_SENT] = False

        # Emit buy intent for CONFIRMED patterns with acceptable R:R
        if state == STATE_CONFIRMED and rr >= cfg.min_rr:
            intents.append({
                "ticker": ticker,
                "pattern": pattern,
                "entry": levels["entry"],
                "stop": levels["stop"],
                "rr": round(rr, 2),
                "score": round(score, 2),
            })

    return intents, db


# ─────────────────────────────────────────────────────────────────────────────
# BUY STEP  (next open D+1)
# ─────────────────────────────────────────────────────────────────────────────

def _is_market_in_uptrend(
        benchmark: str,
        provider: HistoricalSliceProvider,
        as_of: pd.Timestamp,
        sma_period: int = 200,
) -> bool:
    """
    Return True when benchmark last close >= its sma_period-day SMA.
    Used by the regime filter to block new buys in downtrending markets.
    Returns True (permissive) on any data error so live mode is unaffected.
    """
    try:
        df = provider.get(benchmark, as_of=as_of)
        if df.empty or len(df) < sma_period:
            return True  # not enough data — allow trades
        close = df["Close"].squeeze()
        sma   = float(close.rolling(sma_period).mean().iloc[-1])
        last  = float(close.iloc[-1])
        return last >= sma
    except Exception:
        return True  # fail open — do not block trades on data errors


class _IdleCashAccount:
    """
    The real account when cfg.idle_cash_mode parks idle money in the
    benchmark: actual cash plus whole benchmark shares. Stock flows come in
    from the shadow ledger (PortfolioState.cash) as amounts; this class only
    decides how they are funded. Per day: begin_morning() at the open,
    can_fund()/reserve() per stock buy, settle_morning() nets the morning
    into one order, receive() takes the close's sale proceeds, and
    end_of_day() parks the excess at the close and accrues cash yield.
    See reports/idle_cash/03_matrix/DECISION_RULES.md for the rules.
    """

    def __init__(self, cash: float, cfg: BacktestConfig):
        self.cfg = cfg
        self.cash = cash
        self.shares = 0
        self.costs = 0.0
        self.cash_yield = 0.0
        self.traded = 0.0          # XIU notional traded
        self.skipped_buys = 0      # stock buys the real account couldn't fund
        self.log: List[Dict] = []
        self._mark = None          # last price the XIU shares were marked at
        self._day: Dict = {}

    def _spread(self) -> float:
        return self.cfg.xiu_spread_bps / 1e4 if self.cfg.costs_enabled else 0.0

    def _commission(self) -> float:
        return self.cfg.commission_per_order if self.cfg.costs_enabled else 0.0

    def _mark_to(self, price: float) -> None:
        if self._mark is not None:
            self._day["xiu_pnl"] += self.shares * (price - self._mark)
        self._mark = price

    def _trade(self, shares: int, price: float) -> None:
        """Buy (shares > 0) or sell (shares < 0) at price, paying the spread and commission."""
        if shares == 0:
            return
        fill = price * (1 + self._spread()) if shares > 0 else price * (1 - self._spread())
        cost = abs(shares) * abs(fill - price) + self._commission()
        self.cash -= shares * fill + self._commission()
        self.shares += shares
        self.costs += cost
        self.traded += abs(shares) * price
        self._day["xiu_costs"] += cost
        self._day["xiu_traded"] += abs(shares) * price

    def begin_morning(self, day: date, open_price: Optional[float], park_ok: bool, equity_prev: float) -> None:
        self._day = dict(date=day, park_ok=park_ok, xiu_pnl=0.0, xiu_costs=0.0, xiu_traded=0.0, cash_yield=0.0)
        self._open = open_price
        self._park_ok = park_ok
        self._equity_prev = equity_prev
        self._reserved = 0.0
        if open_price is not None:
            self._mark_to(open_price)

    def can_fund(self, amount: float) -> bool:
        avail = self.cash - self._reserved
        if self.shares and self._open is not None:
            avail += self.shares * self._open * (1 - self._spread()) - self._commission()
        return avail >= amount

    def reserve(self, amount: float) -> None:
        self._reserved += amount

    def settle_morning(self) -> None:
        """One netted benchmark order at the open, then pay for the morning's stock buys."""
        px = self._open
        buffer = self.cfg.idle_buffer_pct / 100 * self._equity_prev
        after = self.cash - self._reserved
        if px is not None and px > 0:
            if not self._park_ok and self.shares:
                self._trade(-self.shares, px)
            elif after < 0 and self.shares:
                need = -after + buffer + self._commission()
                self._trade(-min(self.shares, int(math.ceil(need / (px * (1 - self._spread()))))), px)
            elif self._park_ok and after - buffer > self.cfg.idle_min_trade_pct / 100 * self._equity_prev:
                self._trade(int((after - buffer - self._commission()) / (px * (1 + self._spread()))), px)
        self.cash -= self._reserved
        self._reserved = 0.0

    def receive(self, amount: float) -> None:
        self.cash += amount

    def end_of_day(self, close_price: Optional[float], cash_return: float, stock_value: float) -> float:
        """Park the excess at the close, accrue yield on the cash left; return the XIU value."""
        if close_price is not None and close_price > 0:
            self._mark_to(close_price)
            equity = self.cash + stock_value + self.shares * close_price
            buffer = self.cfg.idle_buffer_pct / 100 * equity
            excess = self.cash - buffer
            if self._park_ok and excess > self.cfg.idle_min_trade_pct / 100 * equity:
                self._trade(int((excess - self._commission()) / (close_price * (1 + self._spread()))), close_price)
        if cash_return and self.cash > 0:
            y = self.cash * cash_return
            self.cash += y
            self.cash_yield += y
            self._day["cash_yield"] = y
        xiu_value = self.shares * (self._mark or 0.0)
        self.log.append({**self._day, "cash": self.cash, "xiu_shares": self.shares, "xiu_value": xiu_value})
        return xiu_value


def _execute_buys(
        intents: List[Dict],
        portfolio: PortfolioState,
        provider: HistoricalSliceProvider,
        after: pd.Timestamp,  # D's last bar timestamp — buy at next bar's open
        buy_date: date,
        cfg: BacktestConfig,
        idle: Optional[_IdleCashAccount] = None,
) -> List[str]:
    """
    Execute buy intents at the D+1 open price.

    Sizing follows cfg.sizing:
      "equal_split" — allocation_per_ticker = cash / n_actionable,
                      shares = int(allocation / price)  (whole shares only)
      "live"        — virtual_buy.py formula: risk-based share count from the
                      fill price−stop (a fill at/below the stop is skipped),
                      capped at base/remaining_slots
                      per position, base per cfg.sizing_basis ("cash"/"equity").

    If cfg.max_positions is set, buys stop when the book is full.
    If cfg.max_per_sector and cfg.sector_map are set, a candidate is skipped
    (not deferred) when its sector already holds max_per_sector open
    positions; lower-priority candidates in other sectors fill the slot.
    If cfg.regime_filter is True, buys are blocked when benchmark is below
    its 200-day SMA.  Sells and position management are never blocked.
    With an idle account (cfg.idle_cash_mode != "cash"), sizing still comes
    from portfolio.cash; a buy the real account can't fund is skipped.

    Returns list of tickers actually bought.
    """
    if not intents or portfolio.cash <= 0:
        return []

    # Regime filter — block new buys in downtrending markets
    if cfg.regime_filter:
        if not _is_market_in_uptrend(cfg.benchmark, provider, after):
            return []   # market below 200d SMA — no new longs

    # Filter: skip tickers already held
    owned = set(portfolio.open_positions.keys())
    candidates = [i for i in intents
                  if i["ticker"] not in owned][:cfg.top_n_buys]

    # Position cap — trim candidates to open slots (mirrors virtual_buy.py)
    slots = None
    if cfg.max_positions is not None:
        slots = cfg.max_positions - len(portfolio.open_positions)
        if slots <= 0:
            return []

    # Sector cap — skip candidates whose sector already holds max_per_sector
    # open positions, preserving priority order (later candidates fill the
    # slot instead). No-op unless both max_per_sector and sector_map are set.
    if cfg.max_per_sector is not None and cfg.sector_map:
        sector_counts: Dict[str, int] = {}
        for t in portfolio.open_positions:
            sec = cfg.sector_map.get(t, "Unknown")
            sector_counts[sec] = sector_counts.get(sec, 0) + 1
        actionable = []
        for cand in candidates:
            if slots is not None and len(actionable) >= slots:
                break
            sec = cfg.sector_map.get(cand["ticker"], "Unknown")
            if sector_counts.get(sec, 0) >= cfg.max_per_sector:
                continue
            sector_counts[sec] = sector_counts.get(sec, 0) + 1
            actionable.append(cand)
    else:
        actionable = candidates[:slots] if slots is not None else candidates

    if not actionable:
        return []

    if cfg.sizing == "live":
        # Base is read once per morning, matching virtual_buy.py which reads
        # cash a single time before processing all of the day's intents.
        base = portfolio.cash
        if cfg.sizing_basis == "equity":
            base += _mark_to_market(portfolio.open_positions, provider, after)
        # Divide by REMAINING slots, matching the 2026-07 virtual_buy.py fix
        # (dividing by total MAX_POSITIONS left ~(7/8)^8 of cash undeployable).
        n_slots = slots if cfg.max_positions is not None \
            else max(len(actionable), 1)
        dollar_risk = base * cfg.risk_pct / 100
        max_position_value = base / n_slots
    else:
        allocation = portfolio.cash / len(actionable)

    bought = []

    for intent in actionable:
        ticker = intent["ticker"]
        price = _next_open_price(ticker, provider, after)
        if price is None or price <= 0:
            continue
        if cfg.gap_filter_pct is not None:
            planned = intent.get("entry", 0.0)
            if planned and planned > 0 and price > planned * (1 + cfg.gap_filter_pct / 100):
                continue
        if cfg.skip_below_trigger:
            planned = intent.get("entry", 0.0)
            if planned and planned > 0 and price < planned:
                continue
        open_price = price
        commission = cfg.commission_per_order if cfg.costs_enabled else 0.0
        if cfg.costs_enabled:
            price = open_price * (1 + cfg.stock_spread_bps / 1e4)   # pay the spread
        if cfg.sizing == "live":
            planned_entry = float(intent.get("entry") or 0.0)
            planned_stop = float(intent.get("stop") or 0.0)
            per_share_risk = planned_entry - planned_stop
            if per_share_risk > 0:
                # Size on the fill (next open), not the planned entry, and
                # skip a fill at/below the stop — same as virtual_buy.py.
                fill_risk = price - planned_stop
                if not (fill_risk > 0):
                    continue
                shares_by_risk = int(dollar_risk / fill_risk)
                shares_by_cap = int(max_position_value / price)
                shares = min(shares_by_risk, shares_by_cap)
            else:
                # No usable stop — equal-split fallback (same as live)
                shares = int(max_position_value / price)
            # With an equity base the per-slot cap can exceed remaining cash;
            # never overdraw (live equivalent: bound by available funds).
            shares = min(shares, int((portfolio.cash - commission) / price))
        else:
            shares = int(allocation / price)
        if shares <= 0:
            continue
        cost = price * shares
        if cost + commission > portfolio.cash:
            continue
        if idle is not None:
            if not idle.can_fund(cost + commission):
                idle.skipped_buys += 1
                continue
            idle.reserve(cost + commission)
        portfolio.buy(ticker, buy_date, price, shares, stop_price=intent.get("stop"),
                      pattern=intent.get("pattern"))
        if cfg.costs_enabled:
            portfolio.record_cost((price - open_price) * shares, deduct_from_cash=False)
            portfolio.record_cost(commission, deduct_from_cash=True)
        bought.append(ticker)

    return bought


# ─────────────────────────────────────────────────────────────────────────────
# MONITOR STEP  (each day D while positions are held)
# ─────────────────────────────────────────────────────────────────────────────

def _run_monitor_step(
        portfolio: PortfolioState,
        provider: HistoricalSliceProvider,
        sim_date: pd.Timestamp,
        cfg: BacktestConfig,
        exit_params: Optional["ExitParams"] = None,
) -> List[str]:
    """
    Run position_monitor.compute_signals on each open position using
    data up to sim_date.  Execute sells at today's close price.

    With cfg.same_bar_rule == "conservative", a resting stop is checked
    first (see _resting_stop_fill); the close-based rules run only for a
    position it didn't take out.

    Returns list of tickers sold.
    """
    from position_monitor import compute_signals, Position

    sold = []

    def _sell(ticker: str, price: float, reason: Optional[str]) -> None:
        if cfg.costs_enabled:
            shares = portfolio.open_positions[ticker].shares
            fill = price * (1 - cfg.stock_spread_bps / 1e4)   # receive less: the spread
            portfolio.sell(ticker, sim_date.date(), fill, reason=reason)
            portfolio.record_cost((price - fill) * shares, deduct_from_cash=False)
            portfolio.record_cost(cfg.commission_per_order, deduct_from_cash=True)
        else:
            portfolio.sell(ticker, sim_date.date(), price, reason=reason)
        sold.append(ticker)

    for ticker, pos in list(portfolio.open_positions.items()):
        try:
            df = provider.get(ticker, as_of=sim_date)
        except KeyError:
            continue

        if df.empty or len(df) < 25:
            continue

        if _last_bar_age_days(df, sim_date) > _STALE_DATA_MAX_GAP_DAYS:
            # Data has gone dark (delisted/halted/vendor dropped coverage).
            # df stops growing once this happens, so compute_signals below
            # would keep seeing the same frozen last bar forever — ATR, stop,
            # and tdays would never move again, so a normal exit rule could
            # never fire and the position would sit at a stale mark-to-market
            # value for the rest of the backtest (see _mark_to_market).
            # Force a flat exit via the same no-fresh-price fallback already
            # used below, rather than holding a position with no real data.
            sell_price = _day_close_price(ticker, provider, sim_date) or pos.entry_price
            _sell(ticker, sell_price, "STALE_DATA")
            continue

        df.index = pd.to_datetime(df.index).tz_localize(None)
        pm_pos = Position(
            ticker=pos.ticker,
            entry_date=pos.entry_date,
            entry_price=pos.entry_price,
            shares=float(pos.shares),
        )

        if cfg.same_bar_rule == "conservative":
            hit = _resting_stop_fill(pm_pos, df, sim_date, exit_params, pos.stop_price, cfg.gap_fills)
            if hit is not None:
                _sell(ticker, *hit)
                continue

        result = compute_signals(pm_pos, df, exit_params=exit_params,
                                 planned_stop=pos.stop_price)  # no today_bar
        if result.get("status") == "SELL":
            sell_price = _day_close_price(ticker, provider, sim_date)
            if sell_price is None or sell_price <= 0:
                sell_price = pos.entry_price  # fallback: flat exit
            _sell(ticker, sell_price, result.get("reason"))

    return sold


def _resting_stop_fill(
        pm_pos,
        df: pd.DataFrame,
        sim_date: pd.Timestamp,
        exit_params: Optional["ExitParams"],
        planned_stop: Optional[float],
        gap_fills: bool,
) -> Optional[Tuple[float, str]]:
    """
    Conservative same-bar rule: the stop as a resting order placed before
    today's session. Its level comes from compute_signals() on the bars
    BEFORE today only — so today's high can't arm the chandelier or raise
    the stop, and today's close can't arm the giveback — or, when there are
    no post-entry bars yet (bought this morning), from the planned stop.
    If today's low reaches it, return (fill price, reason): the stop level,
    or the open when gap_fills is on and the open is already below it.
    None if there's no bar for today or the stop wasn't reached.
    """
    from position_monitor import compute_signals

    if df.index[-1].normalize() != pd.Timestamp(sim_date).normalize():
        return None
    prior = df.iloc[:-1]
    level = compute_signals(pm_pos, prior, exit_params=exit_params,
                            planned_stop=planned_stop).get("stop_price") if len(prior) else None
    if level is None:
        level = planned_stop
    if level is None:
        return None
    bar = df.iloc[-1]
    if float(bar["Low"]) > level:
        return None
    open_ = float(bar["Open"])
    fill = open_ if gap_fills and open_ < level else float(level)
    return fill, f"STOP_RESTING(low {float(bar['Low']):.2f} <= stop {level:.2f})"


# ─────────────────────────────────────────────────────────────────────────────
# MAIN RUNNER
# ─────────────────────────────────────────────────────────────────────────────

class BacktestRunner:
    """
    Runs the full day-by-day backtest simulation.

    Parameters
    ----------
    cfg : BacktestConfig
    """

    def __init__(self, cfg: BacktestConfig):
        self.cfg = cfg

    def run(self, verbose: bool = True) -> BacktestResults:
        cfg = self.cfg
        if cfg.cash_yield_source not in ("none", "cash_etf"):
            raise ValueError(f"cash_yield_source must be 'none' or 'cash_etf', got {cfg.cash_yield_source!r}")
        if cfg.same_bar_rule not in ("current", "conservative"):
            raise ValueError(f"same_bar_rule must be 'current' or 'conservative', got {cfg.same_bar_rule!r}")
        if cfg.idle_cash_mode not in ("cash", "xiu_always", "xiu_gated"):
            raise ValueError(f"idle_cash_mode must be 'cash', 'xiu_always' or 'xiu_gated', "
                             f"got {cfg.idle_cash_mode!r}")

        # ── 1. Pre-load all historical data once ─────────────────────────────
        if cfg._provider is not None:
            provider = cfg._provider
        else:
            if verbose:
                print(f"[Backtest] Pre-loading data "
                      f"{cfg.start_date} → {cfg.end_date} "
                      f"({len(cfg.tickers)} tickers)...")
            provider = HistoricalSliceProvider.from_cache(
                tickers=cfg.tickers,
                start=_lookback_start(cfg.start_date, cfg.lookback_days),
                end=cfg.end_date,
            )
            if verbose:
                print(f"[Backtest] Loaded: {provider}")

        # ── 2. Initialise state ───────────────────────────────────────────────
        portfolio = PortfolioState(initial_cash=cfg.initial_cash)
        idle = _IdleCashAccount(cfg.initial_cash, cfg) if cfg.idle_cash_mode != "cash" else None
        from schema_keys import SIGNAL_DB_COLS
        signal_db = pd.DataFrame(columns=SIGNAL_DB_COLS)  # in-memory signal history
        day_logs: List[DayLog] = []
        all_trades: List[ClosedTrade] = []

        trading_days = _trading_days(cfg.start_date, cfg.end_date)
        if verbose:
            print(f"[Backtest] Simulating {len(trading_days)} trading days...\n")

        # ── 3. Day loop ───────────────────────────────────────────────────────
        pending_intents: List[Dict] = []  # intents from D, executed at D+1 open
        cached_screener_df: pd.DataFrame = pd.DataFrame()  # reused between screener runs
        last_screener_day: int = -cfg.screener_frequency  # force run on day 0
        n_days = len(trading_days)
        progress_every = max(1, n_days // 20)  # ~20 progress lines across the run

        for i, day in enumerate(trading_days):
            sim_ts = pd.Timestamp(day)

            # ── Progress output ───────────────────────────────────────────────
            if verbose and (i % progress_every == 0 or i == n_days - 1):
                pct = (i + 1) / n_days * 100
                open_val_now = _mark_to_market(
                    portfolio.open_positions, provider, sim_ts)
                eq_now = portfolio.cash + open_val_now
                ret = (eq_now / cfg.initial_cash - 1) * 100
                print(f"  [{pct:5.1f}%] {day}  "
                      f"equity=${eq_now:>10,.0f}  ret={ret:+.1f}%  "
                      f"open={len(portfolio.open_positions)}  "
                      f"trades={len(all_trades)}")

            # ── 3a0. Real account: open the day at the benchmark's open ───────
            if idle is not None:
                prior_close_ts = sim_ts - pd.Timedelta(days=1)
                park_ok = (cfg.idle_cash_mode == "xiu_always"
                           or _is_market_in_uptrend(cfg.benchmark, provider, prior_close_ts))
                idle.begin_morning(day, _next_open_price(cfg.benchmark, provider, prior_close_ts), park_ok,
                                   day_logs[-1].total_equity if day_logs else cfg.initial_cash)

            # ── 3a. Execute pending buy intents from yesterday ────────────────
            if pending_intents:
                set_backtest_clock(
                    datetime(day.year, day.month, day.day,
                             cfg.next_open_hour, cfg.next_open_min,
                             tzinfo=TSX_TZ)
                )
                prev_day = trading_days[i - 1] if i > 0 else day
                prev_ts = pd.Timestamp(prev_day)

                bought = _execute_buys(
                    intents=pending_intents,
                    portfolio=portfolio,
                    provider=provider,
                    after=prev_ts,
                    buy_date=day,
                    cfg=cfg,
                    idle=idle,
                )
                if verbose and bought:
                    print(f"    -> BUY  {bought}")
                pending_intents = []

            # ── 3b. Monitor existing positions (EOD) ─────────────────────────
            set_backtest_clock(
                datetime(day.year, day.month, day.day,
                         cfg.after_close_hour, cfg.after_close_min,
                         tzinfo=TSX_TZ)
            )

            if idle is not None:
                idle.settle_morning()
            shadow_before = portfolio.cash
            sold = _run_monitor_step(portfolio, provider, sim_ts, cfg, cfg.exit_params)
            if idle is not None:
                idle.receive(portfolio.cash - shadow_before)
            if verbose and sold:
                print(f"    -> SELL {sold}")

            for trade in portfolio.trade_log[-len(sold):] if sold else []:
                all_trades.append(trade)

            # ── 3c. Screener (every screener_frequency days) ──────────────────
            if cfg._screener_cache is not None:
                # Sweep mode: use pre-computed scores (key = day index rounded
                # down to nearest screener_frequency boundary)
                cache_key = (i // cfg.screener_frequency) * cfg.screener_frequency
                cached_screener_df = cfg._screener_cache.get(
                    cache_key, cached_screener_df)
            elif i - last_screener_day >= cfg.screener_frequency:
                cached_screener_df = _run_screener_step(cfg, provider, sim_ts)
                last_screener_day = i

            # ── 3d. Pipeline: pattern detection (every day) ───────────────────
            # Limit to top-N by score to match live system (max_tracked_tickers)
            pipeline_df = (
                cached_screener_df.head(cfg.max_tracked_tickers)
                if not cached_screener_df.empty else cached_screener_df
            )
            new_intents, signal_db = _run_pipeline_step(
                pipeline_df, provider, sim_ts, cfg, signal_db
            )
            pending_intents = new_intents

            if verbose and new_intents:
                confirmed = [intent["ticker"] for intent in new_intents]
                print(f"    -> SIGNAL confirmed={confirmed}")

            # ── 3e. Cash yield on today's closing cash, then log equity ───────
            #       In an idle_cash_mode, portfolio.cash is the shadow ledger
            #       (yield included, as in "cash" mode) and the real account
            #       parks its excess and accrues its own yield.
            r = 0.0
            if cfg.cash_yield_source == "cash_etf" and cfg.cash_yield_returns:
                r = cfg.cash_yield_returns.get(day, 0.0)
                if r and portfolio.cash > 0:
                    portfolio.add_cash_yield(portfolio.cash * r)

            open_val = _mark_to_market(portfolio.open_positions, provider, sim_ts)
            cash_now, xiu_val = portfolio.cash, 0.0
            if idle is not None:
                xiu_val = idle.end_of_day(_day_close_price(cfg.benchmark, provider, sim_ts), r, open_val)
                cash_now = idle.cash
            day_logs.append(DayLog(
                sim_date=day,
                cash=cash_now,
                open_value=open_val,
                total_equity=cash_now + open_val + xiu_val,
                realized_pnl=portfolio.realized_pnl,
                open_tickers=list(portfolio.open_positions.keys()),
                buys_today=[],
                sells_today=sold,
                xiu_value=xiu_val,
            ))

        # ── 4. Restore live clock ─────────────────────────────────────────────
        set_backtest_clock(None)

        if verbose:
            print()

        return BacktestResults(cfg=cfg, day_logs=day_logs, trades=all_trades,
                               open_positions=dict(portfolio.open_positions),
                               costs=portfolio.costs + (idle.costs if idle else 0.0),
                               cash_yield=idle.cash_yield if idle else portfolio.cash_yield,
                               idle_log=(pd.DataFrame(idle.log).assign(skipped_buys=idle.skipped_buys)
                                         if idle else None))


# ─────────────────────────────────────────────────────────────────────────────
# HELPERS
# ─────────────────────────────────────────────────────────────────────────────

def _lookback_start(start_date: str, lookback_days: int) -> str:
    """Return the date we need to fetch from to have `lookback_days` bars at start_date."""
    dt = datetime.strptime(start_date, "%Y-%m-%d")
    # Add a 20% buffer for weekends/holidays
    fetch_from = dt - timedelta(days=int(lookback_days * 1.4))
    return fetch_from.strftime("%Y-%m-%d")
