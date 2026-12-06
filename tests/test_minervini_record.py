"""The per-ticker Minervini record (research/minervini/record.py). No network, no real database, no mail."""
from __future__ import annotations

import sqlite3

import numpy as np
import pandas as pd
import pytest

from research.minervini import method as mm
from research.minervini import record
from research.minervini import scan
from research.minervini.backtest import Study
from tests.test_minervini_scan import Mail, at, bars, clock, extend, frame, go, leader, market, offline_sectors, put, rows  # noqa: F401 (autouse fixtures)


def db(tmp_path):
    c = sqlite3.connect(tmp_path / "m.db")
    c.row_factory = sqlite3.Row
    return c


def setup_row(tmp_path, ticker="A.TO"):
    c = db(tmp_path)
    r = c.execute("SELECT * FROM setups WHERE ticker = ?", [ticker]).fetchone()
    c.close()
    return dict(r) if r else None


def others():
    """Two more trend-template names (not within 3% of a pivot), so the peer search has candidates."""
    return {"B.TO": leader(gap=.05), "C.TO": frame(leader(gap=.06)["Close"] * 3, np.full(420, 1e6))}


# ── The snapshot at the signal ───────────────────────────────────────────────

def test_a_candidate_is_recorded_with_its_snapshot(tmp_path):
    a = leader()
    put(tmp_path, market(**{"A.TO": a}))
    go(tmp_path, Mail())
    cand = rows(tmp_path).iloc[0]
    r = setup_row(tmp_path)
    assert r["signal"] == "2026-11-25" and r["source"] == "live" and r["state"] == "waiting" and r["complete"] == 0
    assert r["pivot"] == pytest.approx(cand["pivot"]) and r["rest_low"] == pytest.approx(cand["low"])
    assert r["close"] == pytest.approx(a["Close"].iloc[-1]) and r["rest"] == cand["rest"] and r["depth"] == pytest.approx(cand["depth"])
    assert r["rank"] == pytest.approx(cand["rank"]) and r["dry"] == pytest.approx(cand["dry"])
    assert r["ma200"] == pytest.approx(a["Close"].rolling(200).mean().iloc[-1])
    assert r["ma200_prior"] == pytest.approx(a["Close"].rolling(200).mean().iloc[-22])
    assert r["hi252"] == pytest.approx(a["High"].rolling(252).max().iloc[-1])
    assert r["ret252"] == pytest.approx(a["Close"].iloc[-1] / a["Close"].iloc[-253] - 1)
    assert r["dollar20"] == pytest.approx((a["Close"] * a["Volume"]).iloc[-20:].mean())
    assert r["to_pivot"] == pytest.approx(cand["pivot"] / a["Close"].iloc[-1] - 1)
    assert r["stop"] == pytest.approx(cand["stop"]) and r["target"] == pytest.approx(cand["target"])
    assert r["window_start"] == a.index[-61].date().isoformat() and r["window_end"] == "2026-11-25"
    assert all(r[c] is None for c in ("fill_date", "high5", "close60", "days_to_2", "seen"))


def test_the_snapshot_reads_nothing_after_the_signal():
    a = leader()
    before = Study(market(**{"A.TO": a}))
    k = len(a) - 1
    pivot, low = before.setups["A.TO"][k]
    later = extend(a, [a["Close"].iloc[-1] * 1.3] * 30, 5e6)
    after = Study(market(**{"A.TO": later, **{t: extend(d, [d["Close"].iloc[-1]] * 30, 1e6) for t, d in market().items()}}))
    assert record.snapshot(before, "A.TO", k, pivot, low) == record.snapshot(after, "A.TO", k, pivot, low)


def test_bars_and_market_are_stored(tmp_path):
    a = leader()
    put(tmp_path, market(**{"A.TO": a}))
    go(tmp_path, Mail())
    c = db(tmp_path)
    got = pd.read_sql("SELECT * FROM bars WHERE ticker = 'A.TO' ORDER BY date", c)
    mk = pd.read_sql("SELECT * FROM market ORDER BY date", c)
    c.close()
    assert len(got) == 61 and got["date"].iloc[0] == a.index[-61].date().isoformat()
    assert got["close"].iloc[-1] == pytest.approx(a["Close"].iloc[-1]) and got["volume"].iloc[-1] == pytest.approx(a["Volume"].iloc[-1])
    last = mk.iloc[-1]
    assert last["date"] == "2026-11-25" and last["setups"] >= 1 and last["template"] >= 1 and last["eligible"] >= last["template"]
    assert last["xiu_close"] == pytest.approx(market()["XIU.TO"]["Close"].iloc[-1])


# ── The matched control ──────────────────────────────────────────────────────

def test_peers_are_same_day_template_names_nearest_in_atr(tmp_path, clock):
    data = market(**{"A.TO": leader(), **others()})
    put(tmp_path, data)
    go(tmp_path, Mail())
    st = Study(data)
    day = pd.Timestamp("2026-11-25")
    c = db(tmp_path)
    p = pd.read_sql("SELECT * FROM peers WHERE ticker = 'A.TO' ORDER BY n", c)
    c.close()
    tmpl = st.template.loc[day]
    assert "A.TO" not in set(p.peer) and set(p.peer) <= set(tmpl[tmpl].index) and {"B.TO", "C.TO"} <= set(p.peer)
    dist = (st.m.atr.loc[day, p.peer] - st.m.atr.loc[day, "A.TO"]).abs().to_numpy()
    assert (np.diff(dist) >= -1e-12).all() and len(p) <= record.PEERS
    assert p["entry"].isna().all()                                    # no next session yet


def test_peers_enter_at_the_next_open(tmp_path, clock):
    data = market(**{"A.TO": leader(), **others()})
    put(tmp_path, data)
    go(tmp_path, Mail())
    nxt = {t: extend(d, [d["Close"].iloc[-1] * 1.01]) for t, d in data.items()}
    at(clock, tmp_path, nxt, "2026-11-26", "2026-11-26")
    go(tmp_path, Mail())
    c = db(tmp_path)
    p = pd.read_sql("SELECT * FROM peers WHERE ticker = 'A.TO' AND peer = 'B.TO'", c).iloc[0]
    c.close()
    assert p["entry_date"] == "2026-11-26" and p["entry"] == pytest.approx(nxt["B.TO"]["Open"].iloc[-1]) and p["seen"] == 0


# ── Followed each evening until the window is complete ─────────────────────

def test_a_fill_and_its_outcomes_are_followed(tmp_path, clock, monkeypatch):
    monkeypatch.setattr(record, "AFTER", 8)
    a = leader()
    put(tmp_path, market(**{"A.TO": a}))
    go(tmp_path, Mail())
    p = rows(tmp_path)["pivot"].iloc[0]
    a = extend(a, [p * .99, p * 1.01])                                  # bought on the 2nd session (11-27)
    at(clock, tmp_path, market(**{"A.TO": a}), "2026-11-27", "2026-11-27")
    go(tmp_path, Mail())
    r = setup_row(tmp_path)
    assert (r["state"], r["fill_session"], r["fill_date"]) == ("bought", 2, "2026-11-27")
    assert r["fill_price"] == pytest.approx(p * 1.01) and r["fill_low"] == pytest.approx(p * 1.01 * .999) and r["stop_on_fill_day"] == 0
    assert r["seen"] == 0 and r["high5"] is None
    a = extend(a, [p * 1.04] * 5)                                       # +3% on the fill: reaches +2% the next session
    at(clock, tmp_path, market(**{"A.TO": a}), "2026-12-04", "2026-12-04")
    go(tmp_path, Mail())
    r = setup_row(tmp_path)
    assert r["seen"] == 5 and r["days_to_2"] == 1 and r["days_to_5"] is None and r["complete"] == 0
    assert r["high5"] == pytest.approx(p * 1.04 * 1.001 / (p * 1.01) - 1) and r["close5"] == pytest.approx(1.04 / 1.01 - 1)
    assert r["xiu5"] is not None and r["close10"] is None
    a = extend(a, [p * 1.05] * 3)
    at(clock, tmp_path, market(**{"A.TO": a}), "2026-12-09", "2026-12-09")
    go(tmp_path, Mail())
    r = setup_row(tmp_path)
    assert r["complete"] == 1
    c = db(tmp_path)
    with c:
        c.execute("UPDATE setups SET close60 = -9 WHERE ticker = 'A.TO'")  # a marker the next evening must not overwrite
    c.close()
    a = extend(a, [p * 2] * 2)
    at(clock, tmp_path, market(**{"A.TO": a}), "2026-12-11", "2026-12-11")
    go(tmp_path, Mail())
    assert setup_row(tmp_path)["close60"] == -9                          # a complete window is left alone


def test_the_exit_is_recorded(tmp_path, clock):
    a = leader()
    put(tmp_path, market(**{"A.TO": a}))
    go(tmp_path, Mail())
    p = rows(tmp_path)["pivot"].iloc[0]
    a = extend(a, [p * 1.01, p * .85])                                  # bought, then opens through the loss point
    at(clock, tmp_path, market(**{"A.TO": a}), "2026-11-27", "2026-11-27")
    go(tmp_path, Mail())
    r = setup_row(tmp_path)
    assert (r["exit_state"], r["exit_date"]) == ("stopped", "2026-11-27") and r["exit_price"] == pytest.approx(p * .85)


def test_outcomes_math():
    c = np.array([100, 101, 103, 99, 104, 106, 107], float)
    a = {"High": c + 1, "Low": c - 1, "Close": c}
    xo, xc = np.full(7, 50.), np.linspace(50, 53, 7)
    o = record.outcomes(a, 1, 100.0, xo, xc)
    assert o["seen"] == 5 and o["high5"] == pytest.approx(.08) and o["low5"] == pytest.approx(-.02) and o["close5"] == pytest.approx(.07)
    assert o["xiu5"] == pytest.approx(53 / 50 - 1) and o["high10"] is None
    assert o["days_to_2"] == 0 and o["days_to_5"] == 3 and o["days_to_10"] is None   # not reached, horizon not over
    full = {k: np.r_[v, np.full(60, 100.)] for k, v in a.items()}
    assert record.outcomes(full, 1, 100.0, np.full(67, 50.), np.full(67, 50.))["days_to_10"] == -1
    spike = {"High": np.r_[100, 112, np.full(5, 101.)], "Low": np.full(7, 99.), "Close": np.full(7, 100.)}
    assert record.outcomes(spike, 1, 100.0, xo, xc)["high5"] == pytest.approx(.12)      # the fill day's own high counts


def test_lifecycle_flags_a_stop_touched_on_the_fill_day():
    a = bars([(99, 101, 95, 100)])                                      # crosses the pivot 100, low under the loss point 95.904
    life, j, price = record.lifecycle(a, 59, 100.0, 96.0)
    assert (j, price, life["fill_session"], life["stop_on_fill_day"]) == (60, 100.0, 1, 1)
    assert record.lifecycle(bars([(99, 101, 98, 100)]), 59, 100.0, 96.0)[0]["stop_on_fill_day"] == 0


# ── Robustness ───────────────────────────────────────────────────────────────

def test_a_record_failure_does_not_stop_the_scan(tmp_path, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("disk full")
    monkeypatch.setattr(record, "refresh_live", boom)
    put(tmp_path, market(**{"A.TO": leader()}))
    mail = Mail()
    assert go(tmp_path, mail) == 0 and len(mail.sent) == 1 and len(rows(tmp_path)) == 1


def test_an_old_database_gains_the_record_tables(tmp_path):
    scan.connect(tmp_path / "m.db").close()
    c = sqlite3.connect(tmp_path / "m.db")
    record.ensure(c)
    record.ensure(c)
    names = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    c.close()
    assert {"candidates", "setups", "peers", "bars", "market", "record_meta"} <= names


def test_history_picks_what_the_live_scan_emails(tmp_path, clock):
    """The backfill's selection (mm.week_trades) matches the scan evening by evening on the same bars."""
    a = leader()
    full = extend(a, [a["Close"].iloc[-1]] * 6, 7e5)
    days = [d.date().isoformat() for d in full.index if d >= pd.Timestamp("2026-11-09")]
    for d in days:
        at(clock, tmp_path, market(**{"A.TO": full.loc[:d]}), d, d)
        go(tmp_path, Mail())
    st = Study(market(**{"A.TO": full}))
    hist = {(t, st.idx[t][k].date().isoformat()) for t, k, _, _ in record.history_items(st) if t == "A.TO" and st.idx[t][k] >= pd.Timestamp(days[0])}
    assert hist and hist == set(zip(rows(tmp_path)["ticker"], rows(tmp_path)["signal"]))


# ── Sector ───────────────────────────────────────────────────────────────────

REAL_FILL_YAHOO = record.fill_yahoo                 # the autouse offline fixture replaces it


def xic(d, stem, rows):
    d.mkdir(exist_ok=True)
    body = "\n".join(f'"{t}","N","{s}","{c}"' for t, s, c in rows)
    (d / f"{stem}.csv").write_text(f'Fund Holdings as of,"x"\n \nTicker,Name,Sector,Asset Class\n{body}\n')


def test_sector_is_point_in_time_from_xic_else_yahoo(tmp_path):
    d = tmp_path / "xic"
    xic(d, "20200131", [("RCI.B", "Telecommunication Services", "Equity"), ("A", "Energy", "Equity"), ("Z", "Materials", "Cash")])
    xic(d, "20201231", [("A", "Materials", "Equity"), ("OLD", "-", "Equity")])
    s = record.Sectors(d, yahoo={"Y.V": "Basic Materials", "E.TO": "Unknown"})
    assert s.lookup("RCI-B.TO", "2020-02-10") == ("Communication Services", "xic")       # GICS name, '.' -> '-'
    assert s.lookup("A.TO", "2020-01-31") == ("Energy", "xic_other")                    # a file is usable from the next day only
    assert s.lookup("A.TO", "2020-02-03") == ("Energy", "xic")
    assert s.lookup("A.TO", "2020-06-30") == ("Energy", "xic_other")                     # last file too old: not a member then
    assert s.lookup("A.TO", "2021-01-04") == ("Materials", "xic")
    assert s.lookup("Y.V", "2020-02-03") == ("Materials", "yahoo")
    assert s.lookup("Z.TO", "2020-02-03") == s.lookup("E.TO", "2020-02-03") == s.lookup("OLD.TO", "2021-01-04") == (None, None)
    assert s.missing(["A.TO", "Y.V", "E.TO", "N.TO"]) == ["N.TO"]


def test_yahoo_lookups_are_paced_capped_and_stop_on_failures(monkeypatch):
    s = record.Sectors(record.Path("/nonexistent"), yahoo={})
    asked, slept = [], []
    monkeypatch.setattr(record, "_fetch_sector", lambda t: asked.append(t) or "Energy")
    REAL_FILL_YAHOO(s, ["A.TO", "B.TO", "C.TO"], limit=2, pause=2.5, sleep=slept.append)
    assert asked == ["A.TO", "B.TO"] and slept == [2.5] and s.yahoo == {"A.TO": "Energy", "B.TO": "Energy"}
    monkeypatch.setattr(record, "_fetch_sector", lambda t: asked.append(t) and None)
    asked.clear()
    REAL_FILL_YAHOO(s, [f"N{i}.TO" for i in range(20)], sleep=lambda x: None)
    assert len(asked) == record.SECTOR_FAILS                                              # probably rate-limited: stop


def test_the_live_record_carries_sectors(tmp_path, clock, monkeypatch):
    d = tmp_path / "xic"
    xic(d, "20261030", [("A", "Industrials", "Equity"), ("B", "Energy", "Equity")])
    monkeypatch.setattr(record, "XIC_DIR", d)
    put(tmp_path, market(**{"A.TO": leader()}, **others()))
    go(tmp_path, Mail())
    assert (setup_row(tmp_path)["sector"], setup_row(tmp_path)["sector_source"]) == ("Industrials", "xic")
    c = db(tmp_path)
    got = {r["peer"]: (r["sector"], r["sector_source"]) for r in c.execute("SELECT * FROM peers")}
    c.close()
    assert got["B.TO"] == ("Energy", "xic") and got["C.TO"] == (None, None)


def test_assign_sectors_updates_an_existing_record(tmp_path, clock):
    put(tmp_path, market(**{"A.TO": leader()}))
    go(tmp_path, Mail())
    assert setup_row(tmp_path)["sector"] is None
    c = db(tmp_path)
    with c:
        assert record.assign_sectors(c, record.Sectors(record.Path("/nonexistent"), yahoo={"A.TO": "Technology"}), 0) == (1, 0)
    c.close()
    assert (setup_row(tmp_path)["sector"], setup_row(tmp_path)["sector_source"]) == ("Information Technology", "yahoo")
