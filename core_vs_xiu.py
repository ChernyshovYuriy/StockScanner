"""
core_vs_xiu.py

Does the core sleeve's switch from XIU into stocks pay? A read-only report, run by hand where the live ledger is:
every stock trade beside the same dollars in XIU over the same dates, the whole account beside XIU, and today's
exposure. It prints and writes nothing; data/trading.db is read once, in one statement, before any network call.

Trades: stock P&L + cash dividends with an ex-date in (entry, exit], against XIU (total return) from its open on the
entry date to its close on the exit date. A switch costs two stock sides and two XIU sides. Open positions are marked
at the cutoff: a snapshot while the TSX is open, otherwise the close of XIU's last daily bar.
Account: the paper ledger is never credited dividends, so the ones its holdings (parked XIU included) were entitled to
are added before it is compared with XIU's total return. They are not reinvested; XIU's are.
Anything without a usable price or dividend answer is named and left out, never valued at zero.
The ranges resample entry weeks, because trades opened together overlap. Exploratory: they do not prove an edge.

    python core_vs_xiu.py    # about 3 minutes: one paced Yahoo dividend request per traded ticker
"""
from __future__ import annotations

import time
from datetime import date, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from core_stop_record import BENCHMARK, CORE_DB, MAX_QUOTE_AGE, read_core
from market_data import DEFAULT_PROVIDER
from time_utils import is_market_open, market_today

COSTS = {"no costs": (0, 0), "10/2 bps": (10, 2), "20/4 bps": (20, 4)}  # per side: stock, XIU
YAHOO_PAUSE_SECONDS = 2.5
BLOCK_WEEKS = 4
BAR = pd.Timedelta(minutes=5)  # the snapshots' bar length
N_BOOT = 10_000
SEED = 20261223

# One statement = one snapshot: a sale committed meanwhile cannot mix old and new tables.
_LEDGER_SQL = "SELECT " + ", ".join(
    f"(SELECT list(t) FROM (SELECT * FROM {table}) t)" for table in ("trades", "positions", "transactions", "account", "parked"))


def read_ledger(core: Path) -> Dict[str, List[dict]]:
    row, = read_core(_LEDGER_SQL, core)
    return dict(zip(("trades", "positions", "transactions", "account", "parked"), (r or [] for r in row)))


def fetch_dividends(tickers: List[str]) -> Tuple[Dict[str, Dict[date, float]], List[str], bool]:
    """({ticker: {ex-date: per share}}, failed tickers, stopped by a rate limit). An empty dict means it pays none."""
    out: Dict[str, Dict[date, float]] = {}
    failed: List[str] = []
    for i, ticker in enumerate(tickers):
        if i:
            time.sleep(YAHOO_PAUSE_SECONDS)
        try:
            d = DEFAULT_PROVIDER.get_dividends(ticker)
            if d.index.tz is None:  # yfinance's answer to a failed request; a real non-payer's empty index has a timezone
                raise ValueError("no answer")
            out[ticker] = {ts.date(): float(v) for ts, v in d.items()}
        except Exception as e:
            if "RateLimit" in type(e).__name__ or "Too Many Requests" in str(e):
                return out, failed + tickers[i:], True
            failed.append(ticker)
    return out, failed, False


def get_marks(held: List[str], bars: Dict[str, pd.DataFrame], live: bool,
              traded_at: Dict[str, pd.Timestamp]) -> Tuple[date, Optional[pd.Timestamp], Dict[str, float]]:
    """(cutoff day, start of XIU's 5-minute bar when live, {ticker: price}); a ticker without a price at the cutoff is
    absent, and so is a live one whose 5-minute bar began before its own last ledger entry (`traded_at`)."""
    if live:
        snaps = DEFAULT_PROVIDER.get_intraday_snapshots([BENCHMARK, *held])
        ref = snaps.get(BENCHMARK)
        if ref is None or ref.completed_at is None:
            return market_today().date(), None, {}
        marks = {BENCHMARK: ref.close}
        for t in held:
            s = snaps.get(t)
            if s is not None and s.completed_at is not None and abs(ref.completed_at - s.completed_at) <= MAX_QUOTE_AGE \
                    and (t not in traded_at or s.completed_at - BAR >= traded_at[t]):
                marks[t] = s.close
        return market_today().date(), ref.completed_at - BAR, marks
    last = bars[BENCHMARK].index[-1]
    return last.date(), None, {t: float(df.at[last, "Close"]) for t, df in bars.items() if last in df.index}


def compare_trades(ledger: Dict[str, List[dict]], xiu: pd.DataFrame, cutoff: date, marks: Dict[str, float],
                   dividends: Dict[str, Dict[date, float]], live: bool) -> Tuple[pd.DataFrame, List[str]]:
    """One row per comparable trade, and why each other one was left out."""
    opens = {ts.date(): float(v) for ts, v in xiu.Open.items()}
    closes = {ts.date(): float(v) for ts, v in xiu.Close.items()}
    if live:
        closes.pop(market_today().date(), None)  # still forming
    todo = [(t["ticker"], t["entry_date"], t["sell_date"], t["entry_price"], t["sell_price"], t["shares"], True) for t in ledger["trades"]]
    todo += [(p["ticker"], p["entry_date"], None, p["entry_price"], marks.get(p["ticker"]), p["shares"], False) for p in ledger["positions"]]
    rows, left_out = [], []
    for ticker, entry, sold, buy, sell, shares, closed in todo:
        start = date.fromisoformat(str(entry)[:10])
        end = date.fromisoformat(str(sold)[:10]) if closed else cutoff
        x1 = closes.get(end) if closed else marks.get(BENCHMARK)
        why = ("no price" if sell is None else "no XIU open on the entry day" if start not in opens
               else "no XIU price on the exit day" if x1 is None else "no dividend answer" if ticker not in dividends else None)
        if why:
            left_out.append(f"{ticker} {start} ({why})")
            continue
        cost, value = buy * shares, sell * shares
        paid = shares * sum(v for ex, v in dividends[ticker].items() if start < ex <= end)
        rows.append(dict(ticker=ticker, entry=start, closed=closed, traded=cost + value, stock=value - cost, dividends=paid,
                         xiu=cost * (x1 / opens[start] - 1)))
    df = pd.DataFrame(rows, columns=["ticker", "entry", "closed", "traded", "stock", "dividends", "xiu"])
    for name, (stock_bps, xiu_bps) in COSTS.items():
        df[name] = df.stock + df.dividends - df.xiu - df.traded * (stock_bps + xiu_bps) / 1e4
    return df, left_out


def total_range(entries: pd.Series, values: pd.Series, block: int) -> Tuple[float, float]:
    """95% range of the total, resampling circular blocks of consecutive calendar weeks (empty weeks included)."""
    weeks = np.array([(d - timedelta(days=d.weekday())).toordinal() // 7 for d in entries])
    by_week = np.bincount(weeks - weeks.min(), weights=values)
    n = len(by_week)
    starts = np.random.default_rng(SEED).integers(0, n, size=(N_BOOT, -(-n // block)))
    picks = ((starts[..., None] + np.arange(block)) % n).reshape(N_BOOT, -1)[:, :n]
    lo, hi = np.percentile(by_week[picks].sum(axis=1), [2.5, 97.5])
    return float(lo), float(hi)


def entitled_dividends(transactions: List[dict], dividends: Dict[str, Dict[date, float]], cutoff: date) -> float:
    """Dividends on the shares held at the end of the day before each ex-date, parked XIU included."""
    total = 0.0
    for ticker, paid in dividends.items():
        moves = [(str(t["trade_date"])[:10], t["shares"] if t["side"] == "BUY" else -t["shares"]) for t in transactions if t["ticker"] == ticker]
        total += sum(v * sum(n for d, n in moves if d < ex.isoformat()) for ex, v in paid.items() if ex <= cutoff)
    return total


def print_trades(title: str, df: pd.DataFrame) -> None:
    print(f"\n{title}: {len(df)} trades compared")
    if df.empty:
        return
    print(f"  Stocks {df.stock.sum():+,.2f}, their dividends {df.dividends.sum():+,.2f}; the same dollars in XIU {df.xiu.sum():+,.2f}")
    print(f"  {'the switch':12s} {'total $':>10s} {'beat XIU':>9s} {'without best':>13s}   {'95% by entry week':>21s}   {f'95% by {BLOCK_WEEKS}-week block':>21s}")
    for name in COSTS:
        v = df[name]
        ranges = "   ".join(f"{lo:+10,.0f} {hi:+10,.0f}" for lo, hi in (total_range(df.entry, v, b) for b in (1, BLOCK_WEEKS)))
        print(f"  {name:12s} {v.sum():+10,.2f} {(v > 0).sum():5d}/{len(v):<3d} {v.sum() - v.max():+13,.2f}   {ranges}")


def print_account(ledger: Dict[str, List[dict]], xiu: pd.DataFrame, cutoff: date, priced_at: Optional[pd.Timestamp], marks: Dict[str, float],
                  dividends: Dict[str, Dict[date, float]], failed: List[str]) -> None:
    positions = [p for p in ledger["positions"] if p["shares"]]
    parked = {p["ticker"]: p["shares"] for p in ledger["parked"] if p["shares"]}
    tx = ledger["transactions"]
    print("\nACCOUNT")
    missing = sorted({t for t in [p["ticker"] for p in positions] + list(parked) if t not in marks})
    if missing:
        print(f"  No price at the cutoff for {', '.join(missing)}: no account value, return or percentages.")
        return
    first, last = (f(str(t["trade_date"])[:10] for t in tx) for f in (min, max))
    if last > cutoff.isoformat():
        print(f"  Prices end {cutoff}, before the last ledger entry ({last}): no account value, return or percentages.")
        return
    recorded = max(pd.Timestamp(t["recorded_at"]) for t in tx)
    if priced_at is not None and recorded > priced_at:
        print(f"  The latest prices ({priced_at:%H:%M}) may predate the last ledger entry ({recorded:%H:%M}): no account value, "
              "return or percentages. Try again in a few minutes.")
        return
    cash = sum(a["cash"] for a in ledger["account"])
    stocks = {p["ticker"]: p["shares"] * marks[p["ticker"]] for p in positions}
    idle = sum(n * marks[t] for t, n in parked.items())
    equity = cash + idle + sum(stocks.values())
    initial = cash + sum(t["amount"] * (1 if t["side"] == "BUY" else -1) for t in tx)
    print(f"  Ledger equity {equity:,.2f} from {initial:,.2f}: {equity / initial - 1:+.2%} (no dividends credited)")
    start = pd.Timestamp(first)
    if failed:
        print("  No comparison with XIU: some dividends are unknown.")
    elif start not in xiu.index or BENCHMARK not in marks:
        print("  No comparison with XIU: no XIU price at the start or the cutoff.")
    else:
        paid = entitled_dividends(tx, dividends, cutoff)
        bench = marks[BENCHMARK] / float(xiu.at[start, "Open"]) - 1
        mine = (equity + paid) / initial - 1
        print(f"  With {paid:,.2f} of dividends it was entitled to: {mine:+.2%}; XIU total return since {first}: {bench:+.2%}; difference {mine - bench:+.2%}")
        print("  (the account's dividends are not reinvested; XIU's are)")
    print("\nEXPOSURE, % of ledger equity")
    if stocks:
        big = max(stocks, key=stocks.get)
        print(f"  Largest stock {big} {stocks[big] / equity:.1%}; all {len(stocks)} stocks {sum(stocks.values()) / equity:.1%}")
    print(f"  Parked {', '.join(parked) or 'nothing'} {idle / equity:.1%}; cash {cash / equity:.1%}")
    with_stop = [p for p in positions if p["stop_price"] is not None]
    loss = sum(max(0.0, marks[p["ticker"]] - p["stop_price"]) * p["shares"] for p in with_stop)
    print(f"  From here to every initial stop {loss / equity:.1%} (trailing stops can sit higher; a sale can fill below a stop)")
    if len(with_stop) < len(positions):
        print(f"  No stored stop, not in that figure: {', '.join(p['ticker'] for p in positions if p['stop_price'] is None)}")


def report(core: Path = CORE_DB) -> int:
    if not Path(core).exists():
        print(f"no ledger at {core}")
        return 1
    ledger = read_ledger(core)
    tx = ledger["transactions"]
    if not tx:
        print("no trades recorded yet")
        return 0
    held = sorted({p["ticker"] for p in ledger["positions"]} | {p["ticker"] for p in ledger["parked"] if p["shares"]} - {BENCHMARK})
    first = min(str(t["trade_date"])[:10] for t in tx)
    raw = [t["pnl_dollars"] for t in ledger["trades"]]
    print(f"Ledger: {len(raw)} closed trades, {sum(raw):+,.2f} before dividends and costs; {len(ledger['positions'])} open")
    # Decided once, around the price download: the dividend requests take minutes and may run past the close.
    live = is_market_open()
    bars, _ = DEFAULT_PROVIDER.download_range([BENCHMARK, *held], start=first, end=(market_today().date() + timedelta(days=1)).isoformat())
    live = live or is_market_open()
    if BENCHMARK not in bars:
        print(f"no {BENCHMARK} prices from Yahoo: nothing to compare with")
        return 2
    cutoff, priced_at, marks = get_marks(held, bars, live, {t["ticker"]: pd.Timestamp(t["recorded_at"]) for t in sorted(tx, key=lambda t: t["id"])})
    traded = sorted({t["ticker"] for t in tx} | {t["ticker"] for t in ledger["trades"]})
    dividends, failed, limited = fetch_dividends(traded)
    df, left_out = compare_trades(ledger, bars[BENCHMARK], cutoff, marks, dividends, live)

    print(f"CORE SLEEVE AGAINST {BENCHMARK}, prices at {cutoff}{' (TSX open, latest snapshot)' if live else ' close'}")
    print_trades("CLOSED", df[df.closed])
    print_trades("CLOSED AND OPEN", df)
    print("  Exploratory ranges: few trades, overlapping holds.")
    if left_out:
        print(f"  Left out ({len(left_out)}): {'; '.join(left_out)}")
    if limited:
        print("  Yahoo's rate limit stopped the dividend requests; try again later.")
    print_account(ledger, bars[BENCHMARK], cutoff, priced_at, marks, dividends, failed)
    none_paid = [t for t in traded if t in dividends and not dividends[t]]
    if none_paid:
        print(f"\nNo dividends on Yahoo for: {', '.join(none_paid)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(report())
