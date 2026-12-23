"""
Core sleeve ("Monitor", position_monitor.py) verified on EODHD daily bars.

EODHD is the second price source next to Yahoo. Its bars are survivorship-free
and point-in-time, so they can replay what the live monitor saw on each day.
The data is local only (research/quant/data/derived/bars.parquet, gitignored,
licensed), so this module is skipped where that file is absent (e.g. the Pi).

Price basis: split-adjusted, NOT dividend-adjusted (the as-traded scale that
entry prices and planned stops are recorded on). Checked 2026-12-06 against the
live record: this basis, and a point-in-time dividend adjustment (Yahoo's view
on each day), both reproduce all 36 live exits since the 2026-06-29 exit-rule
change; a history adjusted for every LATER dividend (what today's Yahoo
auto_adjust download shows) does not -- see test_back_adjusted_history_moves_exits.

Sections:
  1. Golden replay of the live record (exit day, reason, fill vs EODHD close)
  2. Exit rules on real bars (each branch of compute_signals)
  3. Data layer through an EODHD-backed provider (download, cache, snapshot)
  4. main() end to end on a real session (2026-11-23), DB + report + parking
  5. Report fixes found by this review (2026-12-06)
"""
from __future__ import annotations

import re
import runpy
from datetime import date, datetime
from pathlib import Path

import pandas as pd
import pytest

import db as db_module
import position_monitor as pm
from db import get_all_trades, get_cash, get_open_positions, get_parked, init_db, insert_position, park_trade, set_cash
from market_data import TodayBar
from position_monitor import ExitParams, Position, compute_signals
from time_utils import TSX_TZ, set_backtest_clock

BARS = Path(__file__).resolve().parents[1] / "research" / "quant" / "data" / "derived" / "bars.parquet"

pytestmark = [
    pytest.mark.eodhd,
    pytest.mark.skipif(not BARS.exists(), reason="EODHD bars are local only (research/quant/data/derived)"),
]

# ─────────────────────────────────────────────────────────────────────────────
# Live record (Pi trading.db, 2026-12-06): every non-manual exit of a position
# entered after the 2026-06-29 exit-rule change.
# (ticker, entry_date, entry_price, planned stop, live sell_date, reason, live sell_price)
# ─────────────────────────────────────────────────────────────────────────────
LIVE_EXITS = [
    ("CRT-UN.TO", "2026-07-03", 18.55, 17.33, "2026-08-04", "TIME_STOP", 18.17),
    ("IFP.TO", "2026-07-23", 12.8, 11.78, "2026-08-12", "GIVEBACK", 14.39),
    ("BNS.TO", "2026-07-27", 123.37, 118.23, "2026-08-24", "TIME_STOP", 120.15),
    ("IGM.TO", "2026-07-27", 84.33, 77.13, "2026-08-17", "GIVEBACK", 88.36),
    ("SIS.TO", "2026-07-27", 31.33, 28.46, "2026-08-19", "STOP_HIT", 28.3),
    ("GEI.TO", "2026-07-30", 32.33, 30.02, "2026-08-27", "TIME_STOP", 31.09),
    ("FTN.TO", "2026-07-31", 12.53, 11.79, "2026-08-19", "STOP_HIT", 11.68),
    ("RUS.TO", "2026-08-05", 70.08, 62.6, "2026-08-18", "GIVEBACK", 77.48),
    ("RY.TO", "2026-08-06", 297.0, 285.37, "2026-08-20", "STOP_HIT", 282.98),
    ("CM.TO", "2026-08-13", 170.16, 161.14, "2026-08-20", "STOP_HIT", 159.43),
    ("CTC-A.TO", "2026-08-19", 199.57, 188.63, "2026-08-26", "STOP_HIT", 188.0),
    ("CFP.TO", "2026-08-20", 15.025, 13.8, "2026-09-18", "GIVEBACK", 15.54),
    ("EIF.TO", "2026-08-21", 131.25, 121.36, "2026-08-31", "STOP_HIT", 119.5),
    ("LNR.TO", "2026-08-21", 105.59, 99.26, "2026-08-25", "STOP_HIT", 98.11),
    ("CGX.TO", "2026-08-24", 12.62, 11.62, "2026-09-21", "TIME_STOP", 12.43),
    ("GWO.TO", "2026-08-25", 89.21, 86.49, "2026-09-29", "GIVEBACK", 90.8),
    ("CVE.TO", "2026-08-27", 43.71, 39.82, "2026-09-16", "GIVEBACK", 45.605),
    ("QSR.TO", "2026-08-31", 108.16, 100.56, "2026-09-24", "STOP_HIT", 100.56),
    ("AC.TO", "2026-09-02", 27.97, 25.94, "2026-09-30", "TIME_STOP", 26.91),
    ("CG.TO", "2026-09-03", 31.42, 28.19, "2026-10-01", "TIME_STOP", 30.65),
    ("POW.TO", "2026-09-17", 94.28, 88.51, "2026-10-07", "STOP_HIT", 87.53),
    ("FDR.V", "2026-09-21", 6.36, 5.47, "2026-09-28", "GIVEBACK", 6.775),
    ("MSFT.TO", "2026-09-22", 34.81, 33.38, "2026-10-16", "GIVEBACK", 36.79),
    ("WCP.TO", "2026-09-25", 18.22, 17.07, "2026-10-29", "GIVEBACK", 19.6),
    ("AAPL.TO", "2026-10-01", 46.63, 43.51, "2026-11-03", "TIME_STOP", 46.36),
    ("SOIL.TO", "2026-10-01", 6.85, 6.31, "2026-10-27", "GIVEBACK", 9.5),
    ("SLF.TO", "2026-10-06", 111.38, 106.68, "2026-11-05", "STOP_HIT", 102.305),
    ("CAS.TO", "2026-10-13", 18.14, 16.44, "2026-11-06", "STOP_HIT", 15.86),
    ("TECK-B.TO", "2026-10-13", 95.94, 87.88, "2026-10-22", "STOP_HIT", 82.76),
    ("MTL.TO", "2026-10-22", 31.27, 26.48, "2026-11-18", "TIME_STOP", 29.65),
    ("MX.TO", "2026-10-26", 90.09, 81.66, "2026-11-02", "GIVEBACK", 96.31),
    ("RUS.TO", "2026-10-27", 89.3, 84.01, "2026-11-05", "STOP_HIT", 77.39),
    ("PHX.TO", "2026-11-02", 13.38, 12.79, "2026-11-02", "STOP_HIT", 12.78),
    ("WCP.TO", "2026-11-02", 18.81, 18.27, "2026-11-04", "STOP_HIT", 17.445),
    ("BNS.TO", "2026-11-05", 134.64, 122.13, "2026-11-20", "STOP_HIT", 120.22),
    ("PSK.TO", "2026-11-11", 35.62, 33.89, "2026-11-23", "STOP_HIT", 33.1),
]

# Open on the Pi at 2026-12-06: (ticker, entry_date, entry_price, shares, planned stop)
LIVE_OPEN = [
    ("CGX.TO", "2026-11-05", 13.77, 64.0, 12.62),
    ("PPL.TO", "2026-11-09", 68.22, 23.0, 65.91),
    ("AAPL.TO", "2026-11-10", 49.13, 16.0, 45.26),
    ("IAG.TO", "2026-11-10", 223.49, 3.0, 203.6),
    ("CTC-A.TO", "2026-11-13", 218.72, 1.0, 197.23),
    ("WCN.TO", "2026-11-19", 258.63, 2.0, 243.85),
    ("CNR.TO", "2026-11-24", 177.43, 5.0, 169.21),
    ("GIB-A.TO", "2026-11-24", 118.65, 4.0, 108.26),
]

# Open at the 2026-11-23 15:50 pre-close run (PSK.TO stopped out that day).
OPEN_2026_11_23 = [r for r in LIVE_OPEN if r[1] <= "2026-11-23"] + [("PSK.TO", "2026-11-11", 35.62, 28.0, 33.89)]

SES = ("SES.TO", "2026-08-20", 24.17, 31.0, 22.31)  # EODHD, like Yahoo, has no bar after 2026-09-02
XIU = "XIU.TO"
EODHD_END = pd.Timestamp("2026-11-30")


# ─────────────────────────────────────────────────────────────────────────────
# EODHD loading
# ─────────────────────────────────────────────────────────────────────────────

def _load(tickers, start="2025-06-01"):
    cols = ["ticker", "date", "open", "high", "low", "close", "split_adj_close", "adjusted_close", "volume",
            "dividend", "quarantine"]
    b = pd.read_parquet(BARS, columns=cols,
                        filters=[("ticker", "in", sorted(tickers)), ("date", ">=", pd.Timestamp(start))])
    divs = {t: g.set_index("date").dividend[g.set_index("date").dividend > 0] for t, g in b.groupby("ticker")}
    b = b[~b.quarantine & (b.close > 0)]
    split, back = {}, {}
    for t, g in b.groupby("ticker"):
        g = g.set_index("date").sort_index()
        for out, f in ((split, g.split_adj_close / g.close), (back, g.adjusted_close / g.close)):
            df = pd.DataFrame({"Open": g.open * f, "High": g.high * f, "Low": g.low * f, "Close": g.close * f,
                               "Volume": g.volume.astype(float)})
            df.index = pd.DatetimeIndex(df.index, name="Date")
            out[t] = df
    return split, back, divs


@pytest.fixture(scope="module")
def eod():
    tickers = {r[0] for r in LIVE_EXITS} | {r[0] for r in LIVE_OPEN} | {r[0] for r in OPEN_2026_11_23} | {SES[0], XIU}
    split, back, divs = _load(tickers)
    return {"split": split, "back": back, "divs": divs}


def _window(df: pd.DataFrame, entry: str, day) -> pd.DataFrame:
    """What main() loads: bars from entry - LOOKBACK_DAYS_BEFORE_ENTRY up to `day`."""
    start = pd.Timestamp(entry) - pd.Timedelta(days=pm.LOOKBACK_DAYS_BEFORE_ENTRY)
    return df[(df.index >= start) & (df.index <= pd.Timestamp(day))]


def _first_exit(df, ticker, entry, px, stop, exit_params=None, until=None):
    """Run compute_signals on every session from entry on, as the 15:50 run would
    (the day's own bar standing in for the snapshot); return (day, result) of the
    first SELL, or (None, last result)."""
    pos = Position(ticker, date.fromisoformat(entry), px, 1.0, stop)
    r = None
    for d in df.index[df.index >= pd.Timestamp(entry)]:
        if until is not None and d > pd.Timestamp(until):
            break
        r = compute_signals(pos, _window(df, entry, d), exit_params=exit_params, planned_stop=stop)
        if r["status"] == "SELL":
            return d.date().isoformat(), r
    return None, r


def _with_dividends_credited(df, divs, entry):
    """Total-return view: each dividend paid after entry added back to every bar from its ex-date on."""
    df = df.copy()
    for x, v in divs[(divs.index > pd.Timestamp(entry))].items():
        for c in ("Open", "High", "Low", "Close"):
            df.loc[df.index >= x, c] += v
    return df


# ─────────────────────────────────────────────────────────────────────────────
# 1. Golden replay of the live record
# ─────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("ticker,entry,px,stop,sold,why,sell_px", LIVE_EXITS,
                         ids=[f"{r[0]}-{r[1]}" for r in LIVE_EXITS])
def test_live_exit_reproduced_on_eodhd(eod, ticker, entry, px, stop, sold, why, sell_px):
    day, r = _first_exit(eod["split"][ticker], ticker, entry, px, stop)
    assert (day, r["reason"].split("(")[0]) == (sold, why)
    # the live fill is the 15:50 (Yahoo, ~15 min delayed) price; EODHD has the
    # official close -- they differed by -0.51%..+0.71% over these 36 exits
    assert sell_px == pytest.approx(r["last_close"], rel=0.01)


@pytest.mark.parametrize("ticker,entry,px,shares,stop", LIVE_OPEN, ids=[r[0] for r in LIVE_OPEN])
def test_open_positions_hold_through_eodhd_end(eod, ticker, entry, px, shares, stop):
    day, r = _first_exit(eod["split"][ticker], ticker, entry, px, stop)
    assert day is None
    assert r["status"] == "HOLD" and r["last_date"] == EODHD_END.date().isoformat()
    assert r["stop_price"] == pytest.approx(stop)  # none has reached the +8% that arms the trail


@pytest.mark.parametrize("ticker,entry,px,stop,live_day,eod_day", [
    ("CRT-UN.TO", "2026-07-03", 18.55, 17.33, "2026-08-04", "2026-07-30"),
    ("FTN.TO", "2026-07-31", 12.53, 11.79, "2026-08-19", "2026-08-18"),
    ("RY.TO", "2026-08-06", 297.0, 285.37, "2026-08-20", "2026-08-19"),
    ("CTC-A.TO", "2026-08-19", 199.57, 188.63, "2026-08-26", "2026-08-25"),
    ("LNR.TO", "2026-08-21", 105.59, 99.26, "2026-08-25", "2026-08-24"),
    ("EIF.TO", "2026-08-21", 131.25, 121.36, "2026-08-31", "2026-08-26"),
])
def test_back_adjusted_history_moves_exits(eod, ticker, entry, px, stop, live_day, eod_day):
    """A history adjusted for dividends paid AFTER the day (today's Yahoo
    auto_adjust download, EODHD adjusted_close) scales the past down against an
    as-traded entry and stop, so it exits earlier than live did. Replays and
    backtests on such a history are not the live rule."""
    assert _first_exit(eod["split"][ticker], ticker, entry, px, stop)[0] == live_day
    assert _first_exit(eod["back"][ticker], ticker, entry, px, stop)[0] == eod_day


def test_ex_dividend_drop_alone_triggered_qsr_stop(eod):
    """Dividends are not credited (left as is by the owner, 2026-10). QSR.TO went
    ex $0.909 on 2026-09-18; its 2026-09-24 close of 100.28 was under the 100.56
    stop only by that drop (101.19 with it credited), so with the dividend the
    position holds that day and leaves on the time stop instead."""
    t, entry, px, stop = "QSR.TO", "2026-08-31", 108.16, 100.56
    assert eod["divs"][t].loc["2026-09-18"] == pytest.approx(0.909, abs=1e-3)
    day, r = _first_exit(eod["split"][t], t, entry, px, stop)
    assert day == "2026-09-24" and r["reason"].startswith("STOP_HIT")
    credited = _with_dividends_credited(eod["split"][t], eod["divs"][t], entry)
    day, r = _first_exit(credited, t, entry, px, stop)
    assert day == "2026-09-28" and r["reason"].startswith("TIME_STOP")


# ─────────────────────────────────────────────────────────────────────────────
# 2. Exit rules on real bars
# ─────────────────────────────────────────────────────────────────────────────

def test_low_trigger_fires_no_later_than_close_trigger(eod):
    t, entry, px, stop = "SIS.TO", "2026-07-27", 31.33, 28.46
    close_day, _ = _first_exit(eod["split"][t], t, entry, px, stop)
    low_day, r = _first_exit(eod["split"][t], t, entry, px, stop, exit_params=ExitParams(stop_trigger="low"))
    assert low_day <= close_day
    assert r["reason"].startswith("STOP_HIT(low ") and r["last_low"] <= r["stop_price"]


def test_initial_stop_from_atr_when_no_planned_stop(eod):
    t, entry, px = "CM.TO", "2026-08-13", 170.16
    pos = Position(t, date.fromisoformat(entry), px, 1.0)
    r = compute_signals(pos, _window(eod["split"][t], entry, entry))
    assert r["initial_stop"] == pytest.approx(px - pm.INITIAL_STOP_ATR_K * r["ATR14"], abs=1e-3)
    assert r["stop_price"] == r["initial_stop"] and r["R_mult"] is not None


@pytest.mark.parametrize("ticker,entry,px,stop,day", [
    ("MSFT.TO", "2026-09-22", 34.81, 33.38, "2026-10-14"),
    ("WCP.TO", "2026-09-25", 18.22, 17.07, "2026-10-22"),
    ("SOIL.TO", "2026-10-01", 6.85, 6.31, "2026-10-15"),
    ("MX.TO", "2026-10-26", 90.09, 81.66, "2026-11-02"),
])
def test_armed_trail_holds_its_earlier_level(eod, ticker, entry, px, stop, day):
    """Real days when today's chandelier (highest high - 2.5 x today's ATR) sat
    below a level the armed trail had already reached: the stop keeps the
    earlier level."""
    df = _window(eod["split"][ticker], entry, day)
    r = compute_signals(Position(ticker, date.fromisoformat(entry), px, 1.0), df, planned_stop=stop)
    after = df[df.index >= pd.Timestamp(entry)]
    todays = after["High"].max() - pm.CHAND_TRAIL_ATR_K * pm.wilder_atr(df, pm.ATR_PERIOD).iloc[-1]
    assert r["max_pnl_%"] >= pm.CHAND_ARM_PCT
    assert r["chandelier_stop"] > todays + 1e-3
    assert r["stop_price"] == r["chandelier_stop"] > r["initial_stop"]


def test_unarmed_trail_leaves_initial_stop(eod):
    t, entry, px, stop = "SOIL.TO", "2026-10-01", 6.85, 6.31
    r = compute_signals(Position(t, date.fromisoformat(entry), px, 1.0), _window(eod["split"][t], entry, "2026-10-02"),
                        planned_stop=stop)
    assert r["max_pnl_%"] < pm.CHAND_ARM_PCT and r["stop_price"] == stop


def test_time_stop_counts_the_entry_session(eod):
    """TIME_STOP_DAYS=20 fires on the 20th session counting the entry day,
    i.e. 19 sessions after entry (AC.TO, live exit 2026-09-30)."""
    t, entry, px, stop = "AC.TO", "2026-09-02", 27.97, 25.94
    day, r = _first_exit(eod["split"][t], t, entry, px, stop)
    df = eod["split"][t]
    after = df[(df.index > pd.Timestamp(entry)) & (df.index <= pd.Timestamp(day))]
    assert r["tdays"] == pm.TIME_STOP_DAYS and len(after) == pm.TIME_STOP_DAYS - 1


def test_snapshot_path_prices_from_today_bar(eod):
    """Pre-close: the daily download may not yet hold today's bar; the snapshot
    (here EODHD's own 2026-11-23 bar) supplies today's low/close."""
    t, entry, px, stop = "PSK.TO", "2026-11-11", 35.62, 33.89
    df = eod["split"][t]
    bar = df.loc["2026-11-23"]
    snap = TodayBar(low=float(bar.Low), close=float(bar.Close), high=float(bar.High), source="eodhd-session")
    set_backtest_clock(datetime(2026, 11, 23, 15, 50, tzinfo=TSX_TZ))
    try:
        pos = Position(t, date.fromisoformat(entry), px, 28.0)
        with_snap = compute_signals(
            pos, _window(df, entry, "2026-11-20"), today_bar=snap, planned_stop=stop,
            pre_close_session=date(2026, 11, 23),
        )
        daily = compute_signals(pos, _window(df, entry, "2026-11-23"), planned_stop=stop)
    finally:
        set_backtest_clock(None)
    assert with_snap["status"] == daily["status"] == "SELL"
    assert with_snap["price_source"] == "eodhd-session" and with_snap["last_date"] == "2026-11-23"
    assert with_snap["last_close"] == daily["last_close"]
    assert with_snap["tdays"] == daily["tdays"]


def test_bad_entry_price(eod):
    r = compute_signals(Position("RY.TO", date(2026, 8, 6), 0.0, 1.0), eod["split"]["RY.TO"])
    assert r["status"] == "BAD_DATA"


@pytest.mark.parametrize("mangle", ["empty", "no_close", "all_nan"])
def test_no_ohlc(eod, mangle):
    df = _window(eod["split"]["RY.TO"], "2026-08-06", "2026-08-20")
    df = {"empty": df.iloc[0:0], "no_close": df.drop(columns="Close"),
          "all_nan": df.assign(Close=float("nan"))}[mangle]
    r = compute_signals(Position("RY.TO", date(2026, 8, 6), 297.0, 1.0), df)
    assert (r["status"], r["reason"]) == ("NO_DATA", "No OHLC data")


def test_no_bars_on_or_after_entry(eod):
    df = _window(eod["split"]["RY.TO"], "2026-08-06", "2026-08-05")
    r = compute_signals(Position("RY.TO", date(2026, 8, 6), 297.0, 1.0), df)
    assert r["status"] == "NO_DATA" and "entry_date" in r["reason"]


def test_no_atr(eod, monkeypatch):
    df = _window(eod["split"]["RY.TO"], "2026-08-06", "2026-08-20")
    monkeypatch.setattr(pm, "wilder_atr", lambda d, p: pd.Series(float("nan"), index=d.index))
    r = compute_signals(Position("RY.TO", date(2026, 8, 6), 297.0, 1.0), df)
    assert r["status"] == "NO_ATR"


def test_atr_falls_back_to_last_valid_value(eod, monkeypatch):
    """Defensive branch (real ATR is never NaN once High/Low/Close are present):
    a NaN latest ATR falls back to the last valid one, and an armed trail with
    no valid ATR since entry keeps today's level."""
    t, entry, px, stop = "SOIL.TO", "2026-10-01", 6.85, 6.31
    df = _window(eod["split"][t], entry, "2026-10-15")
    real = pm.wilder_atr
    monkeypatch.setattr(pm, "wilder_atr",
                        lambda d, p: real(d, p).where(d.index < pd.Timestamp(entry)))
    r = compute_signals(Position(t, date.fromisoformat(entry), px, 1.0), df, planned_stop=stop)
    pre = real(df, pm.ATR_PERIOD)[df.index < pd.Timestamp(entry)].iloc[-1]
    assert r["ATR14"] == pytest.approx(pre, abs=1e-4)
    hh = df[df.index >= pd.Timestamp(entry)]["High"].max()
    assert r["chandelier_stop"] == pytest.approx(hh - pm.CHAND_TRAIL_ATR_K * pre, abs=1e-3)


def test_planned_stop_at_or_above_entry_sells_and_has_no_r(eod):
    t, entry = "RY.TO", "2026-08-06"
    r = compute_signals(Position(t, date.fromisoformat(entry), 297.0, 1.0), _window(eod["split"][t], entry, entry),
                        planned_stop=297.0)
    assert r["R_mult"] is None and r["status"] == "SELL"


# ─────────────────────────────────────────────────────────────────────────────
# 3. Data layer through an EODHD-backed provider
# ─────────────────────────────────────────────────────────────────────────────

class EodhdProvider:
    """Stands in for LiveDataProvider: daily bars from EODHD up to the pinned
    session (end exclusive, like yfinance), and that session's EODHD bar as the
    15:50 snapshot."""

    def __init__(self, bars, today: str, fail=()):
        self.bars, self.today, self.fail = bars, pd.Timestamp(today), set(fail)

    def get(self, ticker, as_of, start_dt=None, end_dt=None):
        if ticker in self.fail:
            raise ValueError("validate_ohlcv contract violation")
        df = self.bars.get(ticker)
        if df is None:
            raise KeyError(ticker)
        hi = min(pd.Timestamp(end_dt), self.today + pd.Timedelta(days=1))
        out = df[(df.index >= pd.Timestamp(start_dt)) & (df.index < hi)]
        if out.empty:
            raise KeyError(ticker)
        return out.copy()

    def get_execution_snapshot(self, ticker):
        return self.get_intraday_snapshot(ticker)

    def get_intraday_snapshot(self, ticker):
        from time_utils import market_now

        df = self.bars.get(ticker)
        if df is None or self.today not in df.index:
            return None
        b = df.loc[self.today]
        return TodayBar(low=float(b.Low), close=float(b.Close), high=float(b.High), source="eodhd-session", completed_at=market_now())


@pytest.fixture
def temp_db(tmp_path):
    init_db(tmp_path / "trading.db")
    yield
    db_module.DB_PATH = tmp_path / "reset.db"


@pytest.fixture
def cache_dir(tmp_path, monkeypatch):
    d = tmp_path / "cache"
    monkeypatch.setattr(pm, "CACHE_DATA_DIR", d)
    return d


def test_download_and_cache_write(eod, cache_dir, monkeypatch):
    monkeypatch.setattr(pm, "DEFAULT_PROVIDER", EodhdProvider(eod["split"], "2026-11-23"))
    df = pm.load_or_fetch_data("PSK.TO", start=date(2026, 8, 23))
    want = eod["split"]["PSK.TO"].loc["2026-08-23":"2026-11-23"]
    pd.testing.assert_frame_equal(df, want, check_freq=False)
    cached = pd.read_csv(cache_dir / "PSK.TO.csv", parse_dates=["Date"]).set_index("Date")
    assert len(cached) == len(want) and cached.index[-1] == pd.Timestamp("2026-11-23")


def test_cache_merge_keeps_old_bars_and_prefers_fresh(eod, cache_dir, monkeypatch):
    """PPL.TO was held in June and again from 2026-11-09. The fetch only reaches
    back 80 days before the new entry, so the cache keeps June's bars on
    June's price basis and leaves a hole between the two (seen on the Pi: 46
    missing sessions). Overlapping days take the fresh bar."""
    full = eod["split"]["PPL.TO"]
    old = full.loc["2026-04-01":"2026-06-15"].copy()
    old.loc["2026-06-15", "Close"] *= 1.05  # the June download's (different) value for a day fetched again
    cache_dir.mkdir()
    old.reset_index().to_csv(cache_dir / "PPL.TO.csv", index=False)
    monkeypatch.setattr(pm, "DEFAULT_PROVIDER", EodhdProvider(eod["split"], "2026-11-23"))
    df = pm.load_or_fetch_data("PPL.TO", start=date(2026, 8, 21))
    assert df.index[0] == pd.Timestamp("2026-04-01")
    assert df.index.is_monotonic_increasing and not df.index.duplicated().any()
    hole = full.loc["2026-06-16":"2026-08-20"].index
    assert len(hole) > 40 and not df.index.isin(hole).any()


def test_cache_served_when_download_fails(eod, cache_dir, monkeypatch):
    cache_dir.mkdir()
    eod["split"]["PSK.TO"].loc[:"2026-11-20"].reset_index().to_csv(cache_dir / "PSK.TO.csv", index=False)
    monkeypatch.setattr(pm, "DEFAULT_PROVIDER", EodhdProvider(eod["split"], "2026-11-23", fail={"PSK.TO"}))
    assert pm.download_ohlc("PSK.TO", start=date(2026, 8, 23)).empty
    df = pm.load_or_fetch_data("PSK.TO", start=date(2026, 8, 23))
    assert df.index[-1] == pd.Timestamp("2026-11-20")


def test_corrupt_cache_is_ignored(eod, cache_dir, monkeypatch):
    cache_dir.mkdir()
    (cache_dir / "PSK.TO.csv").write_text("not,a\ncsv")
    monkeypatch.setattr(pm, "DEFAULT_PROVIDER", EodhdProvider(eod["split"], "2026-11-23"))
    df = pm.load_or_fetch_data("PSK.TO", start=date(2026, 8, 23))
    assert df.index[-1] == pd.Timestamp("2026-11-23")


def test_unknown_ticker_gives_empty_frame(eod, cache_dir, monkeypatch):
    monkeypatch.setattr(pm, "DEFAULT_PROVIDER", EodhdProvider(eod["split"], "2026-11-23"))
    assert pm.load_or_fetch_data("NOPE.TO", start=date(2026, 8, 23)).empty
    assert not (cache_dir / "NOPE.TO.csv").exists()


def test_snapshot_delegates_to_provider(eod, monkeypatch):
    monkeypatch.setattr(pm, "DEFAULT_PROVIDER", EodhdProvider(eod["split"], "2026-11-23"))
    snap = pm.fetch_intraday_snapshot("PSK.TO")
    assert snap.close == pytest.approx(float(eod["split"]["PSK.TO"].loc["2026-11-23", "Close"]))
    assert pm.fetch_intraday_snapshot("NOPE.TO") is None


def test_stale_check(eod):
    set_backtest_clock(datetime(2026, 10, 15, 15, 50, tzinfo=TSX_TZ))
    try:
        pos = Position(SES[0], date.fromisoformat(SES[1]), SES[2], SES[3], SES[4])
        df = eod["split"]["SES.TO"]
        rec = pm.check_stale_data(pos, df, None)
        assert rec["last_bar"] == date(2026, 9, 2)
        assert pm.check_stale_data(pos, df, TodayBar(1, 1, 1, "x")) is None
        assert pm.stale_no_data_row(rec)["status"] == "NO_DATA"
    finally:
        set_backtest_clock(None)


# ─────────────────────────────────────────────────────────────────────────────
# 4. main() end to end on real sessions
# ─────────────────────────────────────────────────────────────────────────────

class _Lock:
    def close(self):
        pass


@pytest.fixture
def run(eod, tmp_path, monkeypatch, cache_dir):
    """Run main() at a pinned time against a temp DB with EODHD prices; email and
    logging captured. Returns a callable: run(when, *args) -> captured dict."""
    init_db(tmp_path / "trading.db")
    sent = {"tx": [], "text": [], "report": []}
    monkeypatch.setattr(pm, "acquire_lock", lambda service: (tmp_path / "lock", _Lock()))
    monkeypatch.setattr(pm, "init_db", lambda: None)
    monkeypatch.setattr(pm, "log", lambda *a, **k: None)
    monkeypatch.setattr(pm, "LOGS_PATH", tmp_path / "logs")
    monkeypatch.setattr(pm, "REPORT_POSITION_PATH", str(tmp_path / "report.html"))
    monkeypatch.setattr(pm, "send_transaction_email", lambda **k: sent["tx"].append(k))
    monkeypatch.setattr(pm, "send_text_email", lambda subject, body: sent["text"].append((subject, body)))
    monkeypatch.setattr(pm, "send_report", lambda cfg: sent["report"].append(cfg))

    def _run(when: datetime, *args, provider=None):
        set_backtest_clock(when)
        monkeypatch.setattr(pm, "DEFAULT_PROVIDER",
                            provider or EodhdProvider(eod["split"], when.date().isoformat()))
        monkeypatch.setattr("sys.argv", ["position_monitor.py", *args])
        try:
            pm.main()
        except SystemExit as e:
            sent["exit"] = e.code
        return sent

    yield _run
    set_backtest_clock(None)
    db_module.DB_PATH = tmp_path / "reset.db"


PRE_CLOSE = datetime(2026, 11, 23, 15, 50, tzinfo=TSX_TZ)


def _open(rows):
    for t, entry, px, shares, stop in rows:
        insert_position(t, entry, px, shares, stop_price=stop)


def _report_money(tmp_path, label) -> float:
    html = (tmp_path / "report.html").read_text()
    return float(re.search(re.escape(label) + r"</b>: \$([\d,]+\.\d\d)", html).group(1).replace(",", ""))


def _xiu_close(eod, day="2026-11-23"):
    return float(eod["split"][XIU].loc[day, "Close"])


def test_pre_close_sells_psk_and_parks_cash(eod, run, tmp_path):
    set_cash(500.0)
    _open(OPEN_2026_11_23)
    sent = run(PRE_CLOSE, "--mode", "pre-close")
    psk_close = float(eod["split"]["PSK.TO"].loc["2026-11-23", "Close"])

    assert sorted(p["ticker"] for p in get_open_positions()) == sorted(r[0] for r in LIVE_OPEN if r[1] <= "2026-11-23")
    trade = get_all_trades().iloc[0]
    assert trade["ticker"] == "PSK.TO" and trade["sell_date"] == "2026-11-23"
    assert trade["sell_price"] == pytest.approx(psk_close) and trade["reason"].startswith("STOP_HIT")
    assert trade["proceeds"] == pytest.approx(round(28 * psk_close, 2))
    assert [s["ticker"] for s in sent["tx"][0]["sells"]] == ["PSK.TO"]

    # the cash freed above the 1% buffer is parked in XIU at its 2026-11-23 price
    parked = get_parked()[XIU]
    assert parked["shares"] > 0 and parked["last_price"] == pytest.approx(_xiu_close(eod))
    assert get_cash() == pytest.approx(500.0 + 28 * psk_close - parked["shares"] * _xiu_close(eod), abs=0.01)

    log = pd.read_csv(tmp_path / "logs" / "position_monitor_20261123.csv")
    assert log.loc[0, "ticker"] == "PSK.TO" and log.loc[0, "status"] == "SELL"
    assert set(log["status"][1:]) == {"HOLD"}
    assert _report_money(tmp_path, "Sold proceeds") == pytest.approx(round(28 * psk_close, 2))
    assert len(sent["report"]) == 1


def test_pre_close_dry_run_writes_nothing(eod, run, tmp_path):
    set_cash(500.0)
    _open(OPEN_2026_11_23)
    sent = run(PRE_CLOSE, "--mode", "pre-close", "--dry-run")
    assert len(get_open_positions()) == len(OPEN_2026_11_23)
    assert get_cash() == pytest.approx(500.0) and get_parked() == {} and get_all_trades().empty
    assert sent["tx"] == [] and sent["report"] == []
    assert not (tmp_path / "report.html").exists()  # the shared report file is emailed by later runs


def test_pre_close_with_market_closed_sells_nothing(eod, run, capsys):
    set_cash(500.0)
    _open(OPEN_2026_11_23)
    run(datetime(2026, 11, 23, 17, 0, tzinfo=TSX_TZ), "--mode", "pre-close")
    assert len(get_open_positions()) == len(OPEN_2026_11_23) and get_parked() == {}
    assert "sells suppressed" in capsys.readouterr().out


def test_post_close_reports_but_does_not_sell(eod, run, capsys):
    set_cash(500.0)
    _open(OPEN_2026_11_23)
    run(datetime(2026, 11, 23, 16, 30, tzinfo=TSX_TZ), "--mode", "post-close")
    assert len(get_open_positions()) == len(OPEN_2026_11_23) and get_all_trades().empty
    assert "1 SELL signal(s) detected" in capsys.readouterr().out


def test_no_positions_parks_idle_cash_then_exits(eod, run):
    set_cash(5_000.0)
    sent = run(PRE_CLOSE, "--mode", "pre-close")
    assert sent["exit"] == 0
    assert get_parked()[XIU]["shares"] == int((5_000.0 - 0.01 * 5_000.0) / _xiu_close(eod))


def test_no_positions_post_close_just_exits(eod, run):
    set_cash(5_000.0)
    assert run(PRE_CLOSE, "--mode", "post-close")["exit"] == 0
    assert get_parked() == {}


def test_second_run_while_locked_exits(eod, run, monkeypatch):
    def busy(service):
        raise BlockingIOError
    monkeypatch.setattr(pm, "acquire_lock", busy)
    assert run(PRE_CLOSE, "--mode", "pre-close")["exit"] == 0


def test_delisted_position_is_flagged_stale_and_alerted(eod, run, tmp_path):
    set_cash(500.0)
    _open([SES])
    sent = run(datetime(2026, 10, 15, 15, 50, tzinfo=TSX_TZ), "--mode", "pre-close")
    assert len(get_open_positions()) == 1
    assert len(sent["text"]) == 1 and "2026-09-02" in sent["text"][0][1]
    log = pd.read_csv(tmp_path / "logs" / "position_monitor_20261015.csv")
    assert log.loc[0, "status"] == "NO_DATA"


def test_unknown_ticker_and_corrupt_cache_rows(eod, run, tmp_path, cache_dir):
    set_cash(500.0)
    _open([("NOPE.TO", "2026-11-10", 10.0, 1.0, 9.0), ("BAD.TO", "2026-11-10", 10.0, 1.0, 9.0)])
    cache_dir.mkdir()
    eod["split"]["PSK.TO"].drop(columns="Close").reset_index().to_csv(cache_dir / "BAD.TO.csv", index=False)
    run(PRE_CLOSE, "--mode", "pre-close")
    log = pd.read_csv(tmp_path / "logs" / "position_monitor_20261123.csv").set_index("ticker")
    assert log.loc["NOPE.TO", "status"] == "NO_DATA" and "Insufficient bars (0)" in log.loc["NOPE.TO", "reason"]
    assert log.loc["BAD.TO", "status"] == "BAD_DATA" and "Close" in log.loc["BAD.TO", "reason"]


def test_concurrent_close_is_not_credited_twice(eod, run, monkeypatch):
    set_cash(500.0)
    _open(OPEN_2026_11_23)
    monkeypatch.setattr(pm, "insert_trade", lambda **k: False)  # another process closed it first
    sent = run(PRE_CLOSE, "--mode", "pre-close")
    assert sent["tx"] == []
    assert get_all_trades().empty


def test_unpriced_rows_without_status_still_report(eod, run, monkeypatch, tmp_path):
    """Defensive branch: a result row with no status column leaves the table unsorted."""
    set_cash(500.0)
    _open([OPEN_2026_11_23[0]])
    monkeypatch.setattr(pm, "compute_signals", lambda pos, df, **k: {"ticker": pos.ticker})
    run(PRE_CLOSE, "--mode", "post-close")
    assert pd.read_csv(tmp_path / "logs" / "position_monitor_20261123.csv").columns.tolist() == ["ticker"]


def test_blank_ticker_rows_are_skipped(monkeypatch):
    monkeypatch.setattr(pm, "get_open_positions_df", lambda: pd.DataFrame(
        {"ticker": ["", "nan", "RY.TO"], "entry_date": ["2026-08-06"] * 3, "entry_price": [1.0] * 3,
         "shares": [1.0] * 3}))
    assert [p.ticker for p in pm.parse_positions_from_db()] == ["RY.TO"]


def test_parking_disabled_or_unpriced(monkeypatch):
    monkeypatch.setattr(pm, "IDLE_CASH_PARK_TICKER", None)
    assert pm.park_idle_cash([], dry_run=False) == 0
    monkeypatch.setattr(pm, "IDLE_CASH_PARK_TICKER", XIU)
    monkeypatch.setattr(pm.DEFAULT_PROVIDER, "get_execution_snapshot", lambda t: None)
    assert pm.park_idle_cash([], dry_run=False) == 0


@pytest.mark.parametrize("seed,where", [("<html><body></body></html>", "</body>"), ("plain", None)])
def test_funds_block_placement(temp_db, tmp_path, monkeypatch, seed, where):
    """The funds card goes before today's MONITOR_DAY_END marker; without one,
    before </body>; without that, at the end."""
    path = tmp_path / "r.html"
    path.write_text(seed)
    monkeypatch.setattr(pm, "append_positions_report", lambda path, date_str, rows, **k: None)
    pm._write_position_report(str(path), pd.DataFrame(), 1.0, 1.0, 0.0)
    html = path.read_text()
    assert "Funds State" in html
    if where:
        assert html.index("Funds State") < html.index(where)


def test_script_entry_point():
    with pytest.raises(SystemExit) as e:
        import sys
        argv, sys.argv = sys.argv, ["position_monitor.py", "--help"]
        try:
            runpy.run_path(pm.__file__, run_name="__main__")
        finally:
            sys.argv = argv
    assert e.value.code == 0


# ─────────────────────────────────────────────────────────────────────────────
# 5. Report fixes (2026-12-06; found by this review)
# ─────────────────────────────────────────────────────────────────────────────

def test_report_total_funds_includes_parked_holding(eod, run, tmp_path):
    # Pi on 2026-11-24: $127 cash, 64 XIU (~$3,300) parked
    set_cash(3_500.0)
    park_trade(XIU, "2026-11-20", 50.405, 64)
    _open(OPEN_2026_11_23)
    run(PRE_CLOSE, "--mode", "post-close")
    log = pd.read_csv(tmp_path / "logs" / "position_monitor_20261123.csv")
    positions = float((log["shares"] * log["last_close"]).sum())
    want = get_cash() + positions + 64 * _xiu_close(eod)
    assert _report_money(tmp_path, "Total funds available") == pytest.approx(want, abs=1.0)


def test_report_total_funds_counts_every_open_position(eod, run, tmp_path):
    set_cash(500.0)
    _open(OPEN_2026_11_23)
    run(datetime(2026, 11, 23, 16, 30, tzinfo=TSX_TZ), "--mode", "post-close")
    log = pd.read_csv(tmp_path / "logs" / "position_monitor_20261123.csv")
    want = 500.0 + float((log["shares"] * log["last_close"]).sum())  # PSK.TO is flagged SELL but still held
    assert _report_money(tmp_path, "Total funds available") == pytest.approx(want, abs=1.0)


def _held_value_and_pnl(tmp_path):
    """Value and P&L of the positions still open after the run, at the run's prices."""
    log = pd.read_csv(tmp_path / "logs" / "position_monitor_20261123.csv").set_index("ticker")
    value = pnl = 0.0
    for p in get_open_positions():
        mark = log.loc[p["ticker"], "last_close"]
        value += p["shares"] * mark
        pnl += p["shares"] * (mark - p["entry_price"])
    return value, pnl


def test_sell_day_total_counts_todays_parking_once(eod, run, tmp_path):
    """Pre-close: PSK.TO sold and its proceeds parked in XIU in the same run.
    The total is cash now + positions still open + parked, so the parked cash
    is not also counted as cash."""
    set_cash(500.0)
    _open(OPEN_2026_11_23)
    run(PRE_CLOSE, "--mode", "pre-close")
    value, _ = _held_value_and_pnl(tmp_path)
    parked = get_parked()[XIU]["shares"] * _xiu_close(eod)
    assert parked > 0
    assert _report_money(tmp_path, "Funds before monitor") == pytest.approx(500.0)
    assert _report_money(tmp_path, f"Parked in {XIU}") == pytest.approx(parked, abs=0.01)
    assert _report_money(tmp_path, "Total funds available") == pytest.approx(get_cash() + value + parked, abs=0.01)


def test_unrealised_pill_leaves_out_sold_positions(eod, run, tmp_path):
    set_cash(500.0)
    _open(OPEN_2026_11_23)
    run(PRE_CLOSE, "--mode", "pre-close")
    _, pnl = _held_value_and_pnl(tmp_path)
    html = (tmp_path / "report.html").read_text()
    pill = float(re.search(r"\$([+-][\d,]+\.\d\d)", html).group(1).replace(",", ""))
    assert pill == pytest.approx(pnl, abs=0.01)  # PSK.TO's loss is realised, not in the pill


def test_parked_holding_without_live_price_uses_last_park_price(eod, run, tmp_path):
    set_cash(3_500.0)
    park_trade(XIU, "2026-11-20", 50.405, 64)
    _open(OPEN_2026_11_23)

    class NoXiuQuote(EodhdProvider):
        def get_intraday_snapshot(self, ticker):
            return None if ticker == XIU else super().get_intraday_snapshot(ticker)

    run(PRE_CLOSE, "--mode", "post-close", provider=NoXiuQuote(eod["split"], "2026-11-23"))
    assert _report_money(tmp_path, f"Parked in {XIU}") == pytest.approx(64 * 50.405)


def test_post_close_hint_names_a_real_flag(eod, run, capsys):
    set_cash(500.0)
    _open(OPEN_2026_11_23)
    run(datetime(2026, 11, 23, 16, 30, tzinfo=TSX_TZ), "--mode", "post-close")
    out = capsys.readouterr().out
    assert "--execute-sells" not in out and "Sells execute only in a pre-close run" in out


# ─────────────────────────────────────────────────────────────────────────────
# Remaining branches
# ─────────────────────────────────────────────────────────────────────────────

def test_sell_on_yesterdays_bar_is_held_back(eod, run, capsys):
    """Daily bars a session late (Yahoo had not published 2026-11-24 yet) and no
    snapshot: PSK.TO reads SELL on 2026-11-23's bar, which is not today's price,
    so the sell waits for the next run."""
    set_cash(500.0)
    _open(OPEN_2026_11_23)

    class Late(EodhdProvider):
        def get_intraday_snapshot(self, ticker):
            return None

    run(datetime(2026, 11, 24, 15, 50, tzinfo=TSX_TZ), "--mode", "pre-close",
        provider=Late(eod["split"], "2026-11-23"))
    assert "PSK.TO" in [p["ticker"] for p in get_open_positions()]
    assert "price is from 2026-11-23, not today" in capsys.readouterr().out


def test_cash_under_the_buffer_is_not_parked(eod, run):
    set_cash(10.0)
    _open([r for r in OPEN_2026_11_23 if r[0] != "PSK.TO"])
    run(PRE_CLOSE, "--mode", "pre-close")
    assert get_parked() == {} and get_cash() == pytest.approx(10.0)


def test_report_values_unpriced_positions_at_cost(temp_db, tmp_path, monkeypatch):
    """A row with no last_close (NO_DATA, BAD_DATA) still counts, at cost."""
    insert_position("SES.TO", "2026-08-20", 24.17, 31.0, stop_price=22.31)
    path = tmp_path / "r.html"
    path.write_text("")
    monkeypatch.setattr(pm, "append_positions_report", lambda path, date_str, rows, **k: None)
    pm._write_position_report(str(path), pd.DataFrame({"ticker": ["SES.TO"], "status": ["NO_DATA"]}), 1.0, 1.0, 0.0)
    assert "Total funds available</b>: $750.27" in path.read_text()  # 1.00 + 31 x 24.17


def test_small_helpers():
    assert "trail=2.5" in ExitParams().summary()
    assert pm.trading_days_since_entry(pd.DataFrame(), pd.Timestamp("2026-11-23")) == 0
    assert pm.execute_virtual_sells([]) == {"funds_before": 0.0, "funds_after": 0.0, "funds_gained": 0.0}


def test_session_closes_during_quote_collection(eod, run):
    set_cash(500.0)
    _open(OPEN_2026_11_23)

    class SlowProvider(EodhdProvider):
        def get_intraday_snapshot(self, ticker):
            set_backtest_clock(PRE_CLOSE.replace(hour=16, minute=0))
            return super().get_intraday_snapshot(ticker)

    sent = run(PRE_CLOSE, provider=SlowProvider(eod["split"], "2026-11-23"))

    assert len(get_open_positions()) == len(OPEN_2026_11_23)
    assert get_all_trades().empty and get_parked() == {}
    assert get_cash() == pytest.approx(500.0)
    assert not sent["tx"]


def test_session_closes_while_fetching_parking_quote(eod, run):
    set_cash(500.0)
    _open(OPEN_2026_11_23)

    class SlowParkingProvider(EodhdProvider):
        def get_intraday_snapshot(self, ticker):
            if ticker == XIU:
                set_backtest_clock(PRE_CLOSE.replace(hour=16, minute=0))
            return super().get_intraday_snapshot(ticker)

    run(PRE_CLOSE, provider=SlowParkingProvider(eod["split"], "2026-11-23"))

    assert len(get_all_trades()) == 1
    assert get_parked() == {}


def test_daily_replay_fills_close_signal_at_next_open(eod):
    from analysis.monitor_eodhd_exit_replay import replay

    ticker, entry, price, stop = "PSK.TO", "2026-11-11", 35.62, 33.89
    bars = _window(eod["split"][ticker], entry, "2026-11-24")
    position = Position(ticker, date.fromisoformat(entry), price, 28.0, stop)

    decision_day, price_day, fill, reason = replay(position, bars, ExitParams())

    assert decision_day == pd.Timestamp("2026-11-23")
    assert price_day == pd.Timestamp("2026-11-24")
    assert fill == pytest.approx(bars.loc[price_day, "Open"])
    assert reason.startswith("STOP_HIT")


def test_same_session_stale_quotes_cannot_sell_or_park(eod, run, capsys):
    from dataclasses import replace

    set_cash(500.0)
    _open(OPEN_2026_11_23)

    class StalledFeed(EodhdProvider):
        def get_execution_snapshot(self, ticker):
            snapshot = super().get_execution_snapshot(ticker)
            if snapshot is None:
                return None
            return replace(snapshot, completed_at=PRE_CLOSE.replace(hour=10, minute=0))

    run(PRE_CLOSE, provider=StalledFeed(eod["split"], "2026-11-23"))

    assert len(get_open_positions()) == len(OPEN_2026_11_23)
    assert get_cash() == pytest.approx(500.0)
    assert get_all_trades().empty and get_parked() == {}
    assert "stale or missing execution quote" in capsys.readouterr().out


def test_pre_close_session_20_is_independent_of_missing_and_partial_daily_bars(eod):
    ticker, entry = "AC.TO", "2026-09-02"
    session = date(2026, 9, 30)
    bars = _window(eod["split"][ticker], entry, session)
    current = bars.iloc[-1]
    snapshot = TodayBar(float(current.Low), float(current.Close), float(current.High), "eodhd-session")
    position = Position(ticker, date.fromisoformat(entry), 27.97, 1.0, 25.94)
    prior = bars.iloc[:-1].drop(pd.Timestamp("2026-09-08"))
    partial = bars.iloc[[-1]].assign(High=100.0, Close=100.0)

    # Labour Day and weekends do not count. The missing September 8 price bar
    # does not change the number of exchange sessions held.
    without_today = compute_signals(
        position, prior, today_bar=snapshot, planned_stop=position.stop_price, pre_close_session=session,
    )
    with_today = compute_signals(
        position, pd.concat([prior, partial]), today_bar=snapshot,
        planned_stop=position.stop_price, pre_close_session=session,
    )

    assert with_today == without_today
    assert with_today["tdays"] == 20
    assert with_today["reason"].startswith("TIME_STOP(20d,")
    assert with_today["stop_price"] == position.stop_price
    assert with_today["max_pnl_%"] < pm.CHAND_ARM_PCT


def test_pre_close_entry_session_can_use_initial_stop_without_daily_bar(eod):
    ticker, entry = "PSK.TO", "2026-11-11"
    session = date.fromisoformat(entry)
    bars = _window(eod["split"][ticker], entry, "2026-11-10")
    position = Position(ticker, session, 35.62, 28.0, 33.89)
    snapshot = TodayBar(33.0, 33.5, 36.0, "offline")

    result = compute_signals(
        position, bars, today_bar=snapshot, planned_stop=position.stop_price, pre_close_session=session,
    )

    assert result["tdays"] == 1
    assert result["max_pnl_%"] == 0
    assert result["stop_price"] == position.stop_price
    assert result["reason"].startswith("STOP_HIT")


def test_core_pre_close_cache_does_not_save_partial_daily_bar(eod, cache_dir, monkeypatch):
    ticker = "PSK.TO"
    session = date(2026, 11, 23)
    bars = _window(eod["split"][ticker], "2026-11-11", session)
    monkeypatch.setattr(pm, "download_ohlc", lambda *args, **kwargs: bars)

    loaded = pm.load_or_fetch_data(ticker, start=date(2026, 8, 1), pre_close_session=session)
    assert loaded.index[-1].date() == date(2026, 11, 20)

    monkeypatch.setattr(pm, "download_ohlc", lambda *args, **kwargs: pd.DataFrame())
    cached = pm.load_or_fetch_data(ticker, start=date(2026, 8, 1), pre_close_session=date(2026, 11, 24))
    assert cached.index[-1].date() == date(2026, 11, 20)
