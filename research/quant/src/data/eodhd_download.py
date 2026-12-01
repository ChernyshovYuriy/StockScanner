"""
Raw EODHD download for Canadian listings into research/quant/data/eodhd_canada.duckdb.

What is stored is exactly what EODHD returns, nothing derived:
  symbols      every ticker in the active and delisted lists of TO, V, CN, NEO
  prices       daily raw OHLC + EODHD's adjusted_close + raw volume, full history
  dividends    every dividend/distribution event (incl. specials), as returned
  splits       every split event, as returned
  fetch_log    one row per (ticker, endpoint): status, rows, time -- makes the job resumable

Information timing: this is a data store, not research. Nothing here is "known at T";
point-in-time logic belongs to the panel builder.

Usage (project .venv):
  python -m research.quant.src.data.eodhd_download lists          # fetch the symbol lists
  python -m research.quant.src.data.eodhd_download fetch          # prices/dividends/splits, resumable
  python -m research.quant.src.data.eodhd_download status

Pacing: the paid plan allows 1,000 requests/minute and 100,000/day. This job stays at
RATE_PER_SECOND (well under both) and stops on HTTP 429 or on repeated errors instead of
retrying into a block. The token is read from the project .env and never logged.
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

import duckdb
import pandas as pd
import requests
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[4]
DB_PATH = ROOT / "research" / "quant" / "data" / "eodhd_canada.duckdb"
BASE = "https://eodhd.com/api"
EXCHANGES = ("TO", "V", "CN", "NEO")
US_VENUES = ("NYSE", "NASDAQ", "NYSE MKT", "AMEX", "BATS", "NYSE ARCA")
US_ETFS = ("SPY", "IWM", "QQQ", "XLB", "XLC", "XLE", "XLF", "XLI", "XLK", "XLP", "XLRE", "XLU", "XLV", "XLY")
MARKETS = {
    # Canada: the original behaviour (all four exchanges, full history)
    "ca": dict(db=DB_PATH, exchanges=EXCHANGES, venue_from_row=False, eod_from=None),
    # US: one EODHD exchange code; rows keep their real venue; major-venue common stocks plus the
    # benchmark/sector ETFs; prices from 2007 (the replication needs 2008 on)
    "us": dict(db=ROOT / "research" / "quant" / "data" / "eodhd_us.duckdb", exchanges=("US",), venue_from_row=True,
               eod_from="2007-01-01"),
}
# EODHD types exchange-listed income funds/trusts (BYD-UN, ENF) as FUND too, so FUND is kept;
# only mutual-fund codes (0P...) are skipped. Everything is classified later, since EODHD's
# "Common Stock" lists also hold preferreds and rights.
SKIP_CODE_PREFIX = "0P"
ENDPOINTS = ("eod", "div", "splits")
RATE_PER_SECOND = 8.0
WORKERS = 8
MAX_CONSECUTIVE_ERRORS = 5

SCHEMA = """
CREATE TABLE IF NOT EXISTS symbols (
    ticker VARCHAR,           -- CODE.EXCHANGE, e.g. RY.TO, KL.TO, CORE_old.V
    code VARCHAR, exchange VARCHAR, name VARCHAR, type VARCHAR, isin VARCHAR,
    currency VARCHAR, country VARCHAR,
    delisted BOOLEAN,         -- came from the delisted=1 list
    listed_at TIMESTAMP,      -- when this list was fetched
    PRIMARY KEY (ticker, delisted)
);
CREATE TABLE IF NOT EXISTS prices (
    ticker VARCHAR, date DATE,
    open DOUBLE, high DOUBLE, low DOUBLE, close DOUBLE,
    adjusted_close DOUBLE, volume BIGINT,
    PRIMARY KEY (ticker, date)
);
CREATE TABLE IF NOT EXISTS dividends (
    ticker VARCHAR, date DATE, declaration_date DATE, record_date DATE, payment_date DATE,
    period VARCHAR, value DOUBLE, unadjusted_value DOUBLE, currency VARCHAR,
    PRIMARY KEY (ticker, date, value)
);
CREATE TABLE IF NOT EXISTS splits (
    ticker VARCHAR, date DATE, split VARCHAR,
    PRIMARY KEY (ticker, date)
);
CREATE TABLE IF NOT EXISTS fetch_log (
    ticker VARCHAR, endpoint VARCHAR, status VARCHAR, n_rows INTEGER,
    fetched_at TIMESTAMP, detail VARCHAR,
    PRIMARY KEY (ticker, endpoint)
);
"""


class Blocked(RuntimeError):
    """EODHD refused requests (429/limit) or kept failing: stop, don't retry into it."""


def connect(path: Path = DB_PATH) -> duckdb.DuckDBPyConnection:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(path))
    con.execute(SCHEMA)
    return con


class Client:
    def __init__(self, rate: float = RATE_PER_SECOND):
        self._token = dotenv_values(ROOT / ".env")["EODHD_TOKEN"]
        self._gap = 1.0 / rate
        self._next = 0.0
        self._lock = threading.Lock()
        self._local = threading.local()

    def _session(self) -> requests.Session:
        if not hasattr(self._local, "s"):
            self._local.s = requests.Session()
        return self._local.s

    def get(self, path: str, **params) -> object:
        with self._lock:  # book a slot; at most one request starts per 1/rate seconds
            now = time.monotonic()
            slot = max(now, self._next)
            self._next = slot + self._gap
        if slot > now:
            time.sleep(slot - now)
        params.update(api_token=self._token, fmt="json")
        r = self._session().get(f"{BASE}/{path}", params=params, timeout=90)
        if r.status_code in (402, 403, 429):
            raise Blocked(f"HTTP {r.status_code} on {path}")
        if r.status_code == 404:
            return None
        r.raise_for_status()
        return r.json()


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def fetch_lists(con, client: Client, market: dict = MARKETS["ca"]) -> None:
    for ex in market["exchanges"]:
        for delisted in (False, True):
            rows = client.get(f"exchange-symbol-list/{ex}", **({"delisted": 1} if delisted else {}))
            at = _now()
            venue = (lambda r: r.get("Exchange") or ex) if market["venue_from_row"] else (lambda r: ex)
            recs = [(f"{r['Code']}.{ex}", r["Code"], venue(r), r.get("Name"), r.get("Type"), r.get("Isin"),
                     r.get("Currency"), r.get("Country"), delisted, at) for r in rows or []]
            if market["venue_from_row"]:
                con.execute("DELETE FROM symbols WHERE delisted = ?", [delisted])
            else:
                con.execute("DELETE FROM symbols WHERE exchange = ? AND delisted = ?", [ex, delisted])
            if recs:
                con.executemany("INSERT OR REPLACE INTO symbols VALUES (?,?,?,?,?,?,?,?,?,?)", recs)
            print(f"{ex} delisted={delisted}: {len(recs)} symbols", flush=True)


def _targets(con, market: dict = MARKETS["ca"]) -> List[str]:
    if market["venue_from_row"]:      # US: major-venue common stocks + the listed ETFs
        q = f"""SELECT DISTINCT ticker FROM symbols
                WHERE (exchange IN ({','.join('?' * len(US_VENUES))}) AND type = 'Common Stock')
                   OR code IN ({','.join('?' * len(US_ETFS))}) ORDER BY ticker"""
        return [r[0] for r in con.execute(q, list(US_VENUES) + list(US_ETFS)).fetchall()]
    q = "SELECT DISTINCT ticker FROM symbols WHERE NOT starts_with(code, ?) ORDER BY ticker"
    return [r[0] for r in con.execute(q, [SKIP_CODE_PREFIX]).fetchall()]


_COLUMNS = {
    "eod": ("prices", ["date", "open", "high", "low", "close", "adjusted_close", "volume"]),
    "div": ("dividends", ["date", "declarationDate", "recordDate", "paymentDate", "period",
                          "value", "unadjustedValue", "currency"]),
    "splits": ("splits", ["date", "split"]),
}


def _store(con, ticker: str, endpoint: str, data) -> int:
    """Replace this ticker's rows for one endpoint. Bulk insert from a DataFrame
    (DuckDB's executemany takes ~10 s for one long price history)."""
    table, cols = _COLUMNS[endpoint]
    rows = data or []
    con.execute(f"DELETE FROM {table} WHERE ticker = ?", [ticker])
    if not rows:
        return 0
    df = pd.DataFrame([{c: r.get(c) for c in cols} for r in rows], columns=cols)
    df.insert(0, "ticker", ticker)
    if endpoint == "div":  # an event can repeat with the same date+value; keep one
        df = df.drop_duplicates(["date", "value"])
    elif endpoint == "splits":
        df = df.drop_duplicates(["date"])
    con.register("_new", df)
    try:
        con.execute(f"INSERT INTO {table} SELECT * FROM _new")
    finally:
        con.unregister("_new")
    return len(df)


def fetch_all(con, client: Client, limit: Optional[int] = None, market: dict = MARKETS["ca"]) -> None:
    done = {(t, e) for t, e in con.execute(
        "SELECT ticker, endpoint FROM fetch_log WHERE status IN ('ok', 'empty')").fetchall()}
    todo = [(t, e) for t in _targets(con, market) for e in ENDPOINTS if (t, e) not in done]
    if limit:
        todo = todo[:limit]
    print(f"{len(todo)} requests to make ({len(done)} already done)", flush=True)
    errors, t0 = 0, time.monotonic()

    def _fetch(item):
        try:
            extra = {"from": market["eod_from"]} if item[1] == "eod" and market["eod_from"] else {}
            return item, client.get(f"{item[1]}/{item[0]}", **extra), None
        except Exception as exc:  # returned, not raised, so the writer decides what to do
            return item, None, exc

    # Requests run in WORKERS threads (each one mostly waits on the network); the shared
    # pacer in Client.get keeps the total at RATE_PER_SECOND. Only this thread writes.
    pool = ThreadPoolExecutor(max_workers=WORKERS)
    results = pool.map(_fetch, todo)
    for i, ((ticker, ep), data, exc) in enumerate(results, 1):
        try:
            if exc is not None:
                raise exc
            con.execute("BEGIN")
            n = _store(con, ticker, ep, data)
            con.execute("INSERT OR REPLACE INTO fetch_log VALUES (?,?,?,?,?,?)",
                        [ticker, ep, "ok" if n else "empty", n, _now(), None])
            con.execute("COMMIT")
            errors = 0
        except Blocked:
            pool.shutdown(wait=False, cancel_futures=True)
            raise
        except Exception as exc:  # network/parse error: log it, stop after a run of them
            try:
                con.execute("ROLLBACK")
            except Exception:
                pass
            con.execute("INSERT OR REPLACE INTO fetch_log VALUES (?,?,?,?,?,?)",
                        [ticker, ep, "error", 0, _now(), str(exc)[:300]])
            errors += 1
            if errors >= MAX_CONSECUTIVE_ERRORS:
                pool.shutdown(wait=False, cancel_futures=True)
                raise Blocked(f"{errors} consecutive errors, last: {exc}")
        if i % 500 == 0 or i == len(todo):
            rate = i / (time.monotonic() - t0)
            print(f"{i}/{len(todo)}  {rate:.1f} req/s  eta {(len(todo) - i) / rate / 60:.0f} min", flush=True)


def status(con) -> None:
    print(con.execute("SELECT exchange, delisted, type, count(*) FROM symbols GROUP BY ALL ORDER BY ALL").df().to_string(index=False))
    print(con.execute("SELECT endpoint, status, count(*), sum(n_rows) FROM fetch_log GROUP BY ALL ORDER BY ALL").df().to_string(index=False))
    for t in ("prices", "dividends", "splits"):
        print(t, con.execute(f"SELECT count(*), count(DISTINCT ticker), min(date), max(date) FROM {t}").fetchone())


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["lists", "fetch", "status"])
    ap.add_argument("--limit", type=int, help="fetch: at most this many requests (for a trial run)")
    ap.add_argument("--market", choices=sorted(MARKETS), default="ca")
    a = ap.parse_args(argv)
    market = MARKETS[a.market]
    con = connect(market["db"])
    try:
        if a.cmd == "lists":
            fetch_lists(con, Client(), market)
        elif a.cmd == "fetch":
            fetch_all(con, Client(), a.limit, market)
        status(con) if a.cmd == "status" else None
    except Blocked as exc:
        print(f"STOPPED: {exc}", file=sys.stderr)
        return 2
    finally:
        con.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
