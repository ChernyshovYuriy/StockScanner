import argparse
import sys
import uuid

import pandas as pd
from colorama import Fore, Style

from auto_pipeline import PipelineConfig, run_pipeline
from canadian_stock_screener import DataManager, StockScreener, CONFIG, display_results, save_results
from concurrent_utils import acquire_lock
from config import ALERTS_PATH, CAN_TICKERS_URL, SCREENER_OUT_PATH, REPORT_PATH
from log_utils import log
from market_data import DEFAULT_PROVIDER
from send_report import SendConfig, send_report
from time_utils import last_trading_day_on_or_before, latest_completed_trading_day, market_today

# ─────────────────────────────────────────────────────────────────────────────
# REGIME FILTER
# ─────────────────────────────────────────────────────────────────────────────
BENCHMARK = "XIU.TO"
REGIME_SMA_PERIOD = 200  # days


def __check_regime() -> bool:
    """
    Return True when the TSX benchmark is in a bull regime.

    Rule: XIU.TO last close >= its 200-day simple moving average.

    In a bear regime the live system still runs position_monitor to manage
    existing positions, but skips signal generation and new buy intents.
    This avoids opening new long positions into a declining market — the
    single biggest cause of losses in the 2022-2023 backtest period.

    Returns False (no new buys) when the benchmark data is missing, too short,
    fails to load, or ends before the latest completed TSX session: a bullish reading must be verified, never assumed.
    Existing positions are unaffected, and a missed evening only skips that
    evening's intents.
    """
    try:
        df = DEFAULT_PROVIDER.get(BENCHMARK, as_of=pd.Timestamp.now())
        if df is None or df.empty:
            print(f"{Fore.YELLOW}  Regime check: no data for {BENCHMARK} — treating as BEAR (no new buys){Style.RESET_ALL}")
            return False

        close = df["Close"].squeeze().dropna()
        if len(close) < REGIME_SMA_PERIOD:
            print(f"{Fore.YELLOW}  Regime check: insufficient history — treating as BEAR (no new buys){Style.RESET_ALL}")
            return False

        last_session = pd.Timestamp(close.index[-1]).date()
        expected = latest_completed_trading_day()
        if last_session != expected:
            print(f"{Fore.YELLOW}  Regime check: {BENCHMARK} last bar {last_session} is not the completed "
                  f"session {expected} — treating as BEAR (no new buys){Style.RESET_ALL}")
            return False

        sma200 = float(close.rolling(REGIME_SMA_PERIOD).mean().iloc[-1])
        last = float(close.iloc[-1])
        in_bull = last >= sma200
        pct_diff = (last / sma200 - 1) * 100

        color = Fore.GREEN if in_bull else Fore.RED
        label = "BULL ✓" if in_bull else "BEAR ✗"
        print(f"  {color}Regime: {label}  |  {BENCHMARK} {last:.2f}  "
              f"vs 200d SMA {sma200:.2f}  ({pct_diff:+.1f}%){Style.RESET_ALL}")
        return in_bull

    except Exception as e:
        print(f"{Fore.YELLOW}  Regime check failed ({e}) — treating as BEAR (no new buys){Style.RESET_ALL}")
        return False


# ─────────────────────────────────────────────────────────────────────────────
# PIPELINE STEPS
# ─────────────────────────────────────────────────────────────────────────────

def __run_stock_screener(tickers_url: str):
    data_manager = DataManager(tickers_url)
    screener = StockScreener(CONFIG, data_manager)

    results = screener.run(force_refresh=True)

    if not results.empty:
        display_results(results, CONFIG, data_manager)
        save_results(results, SCREENER_OUT_PATH)
    else:
        print(f"{Fore.RED}No results generated. Check your tickers and data connection.{Style.RESET_ALL}")


def __run_pipeline():
    cfg = PipelineConfig(
        shared_report_path=REPORT_PATH,
    )
    run_pipeline(cfg)


def __run_send_report():
    cfg = SendConfig(
        file=REPORT_PATH,
        date=None,
        dry_run=False,
        alerts_dir=ALERTS_PATH
    )
    send_report(cfg)


# ─────────────────────────────────────────────────────────────────────────────
# ENTRY POINT
# ─────────────────────────────────────────────────────────────────────────────

def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="TSX Swing Trading System — daily pipeline")
    p.add_argument(
        "--tickers-url",
        dest="tickers_url",
        default=CAN_TICKERS_URL,
        help="URL or file path for the ticker list (one per line)",
    )
    return p


if __name__ == "__main__":
    args = _build_parser().parse_args()

    service = "main"
    run_id = uuid.uuid4().hex

    try:
        lock_path, lock_file = acquire_lock(service)
    except BlockingIOError:
        log(service, run_id, "skip_already_running")
        sys.exit(0)

    log(service, run_id, "start", lock_file=str(lock_path))
    try:
        # TSX holiday: the timer fires Mon-Fri regardless. A holiday run re-scores
        # the previous session's bars, and its save_intents() deletes that
        # session's still-PENDING intents (virtual_buy rightly kept them for the
        # next open), erasing their history (seen 2026-10-12, Thanksgiving).
        today = market_today().date()
        if last_trading_day_on_or_before(today) != today:
            print(f"{Fore.YELLOW}{today.isoformat()} is not a TSX trading day — pipeline skipped.{Style.RESET_ALL}")
            log(service, run_id, "skip_non_trading_day", date=today.isoformat())
            sys.exit(0)

        print(f"\n{'=' * 65}")
        print(f"  {Fore.YELLOW}🇨🇦  TSX Swing Trading System — Daily Run{Style.RESET_ALL}")
        print(f"{'=' * 65}\n")

        # ── Step 1: Market regime check ───────────────────────────────────────
        print(f"{Fore.CYAN}[1/3] Checking market regime...{Style.RESET_ALL}")
        bull_regime = __check_regime()

        if not bull_regime:
            # Bear regime: manage existing positions only, skip new signal generation
            print(f"\n{Fore.YELLOW}  Bear regime detected — skipping new signal generation.")
            print(f"  Existing positions will still be monitored by position_monitor.py{Style.RESET_ALL}")
            log(service, run_id, "bear_regime_skip_signals")
            # Send a minimal report so the daily email still arrives
            __run_send_report()
            log(service, run_id, "completed_bear_regime")
            sys.exit(0)

        print(f"\n{Fore.GREEN}  Bull regime confirmed — proceeding with full pipeline.{Style.RESET_ALL}\n")

        # ── Step 2: Score and rank ────────────────────────────────────────────
        print(f"{Fore.CYAN}[2/3] Running stock screener...{Style.RESET_ALL}")
        __run_stock_screener(args.tickers_url)

        # ── Step 3: Detect patterns and emit buy intents ──────────────────────
        print(f"\n{Fore.CYAN}[3/3] Running entry pipeline...{Style.RESET_ALL}")
        __run_pipeline()

        # ── Send report ───────────────────────────────────────────────────────
        __run_send_report()

        log(service, run_id, "completed")

    finally:
        lock_file.close()
