"""The daily breakout scan: when it runs, what it finds, what it emails, how it fails. No network, no real database, no email."""
from __future__ import annotations

from datetime import date, datetime

import numpy as np
import pandas as pd
import pytest

from research.breakouts import live
from research.breakouts.detector import scan
from research.breakouts.prices import after_seam
from research.vcp.prices import Pacer, YahooBlocked

CAL = pd.bdate_range(end="2026-11-25", periods=700)
TODAY = CAL[-1]


def bars(close, vol=1e6, idx=CAL):
    c = np.asarray(close, float)
    return pd.DataFrame({"Open": c, "High": c * 1.002, "Low": c * 0.998, "Close": c, "Volume": vol}, index=idx[-len(c):])


def breakout(back=0, n=700, base=80.0, scale=1.0):
    """Two tests of 100, then a close at 104 `back` sessions before the last; flat after."""
    at = n - 1 - back
    c = np.interp(np.arange(n), [0, at - 100, at - 80, at - 60, at - 40, at - 20, at - 2, at - 1, at], [base, base, 88, 100, 88, 100, 99, 100, 104])
    return c * scale


def quiet(n=700, p=100.0):
    return p + np.sin(np.arange(n) / 9.0)


class Yahoo:
    def __init__(self, data, dead_after=None):
        self.data, self.calls, self.dead_after = {"XIU.TO": bars(quiet()), **data}, [], dead_after

    def __call__(self, names):
        self.calls.append(list(names))
        if self.dead_after is not None and len(self.calls) > self.dead_after:
            return {}
        return {t: self.data[t] for t in names if t in self.data}


class Mail:
    def __init__(self, ok=True):
        self.ok, self.sent = ok, []

    def __call__(self, subject, body):
        self.sent.append((subject, body))
        return self.ok


@pytest.fixture(autouse=True)
def offline_odds(monkeypatch, tmp_path):
    """The scan's odds (odds.py) read no XIC files and ask Yahoo nothing in these tests."""
    from research.minervini import record
    monkeypatch.setattr(record, "XIC_DIR", tmp_path / "no_xic")
    monkeypatch.setattr(record, "fill_yahoo", lambda *a, **k: 0)


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    now = {"at": datetime(2026, 11, 25, 17, 45)}
    monkeypatch.setattr(live, "market_now", lambda: now["at"])
    return now


def pacer():
    return Pacer(1000, sleep=lambda s: None)


def go(tmp_path, y, mail, seed=None, full=(), dry=False):
    return live.auto(dry, tmp_path / "b.db", y, lambda: list(full), mail, pacer(), seed if seed is not None else [t for t in y.data if t != "XIU.TO"],
                     tmp_path / "bars.pkl")


# ── When ─────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("now,want", [((2026, 11, 25, 17, 45), "2026-11-25"), ((2026, 11, 25, 16, 29), "2026-11-24"), ((2026, 11, 25, 16, 30), "2026-11-25"),
                                      ((2026, 11, 28, 12, 0), "2026-11-27"), ((2026, 11, 30, 9, 0), "2026-11-27"), ((2026, 12, 25, 18, 0), "2026-12-24")])
def test_session_at(now, want):
    assert live.session_at(datetime(*now)).isoformat() == want


# ── Finding ──────────────────────────────────────────────────────────────────

def test_a_breakout_is_emailed_the_same_evening_once(tmp_path):
    y, mail = Yahoo({"A.TO": bars(breakout()), "Q.TO": bars(quiet())}), Mail()
    assert go(tmp_path, y, mail) == 0
    (subject, body), = mail.sent
    assert subject == "Breakouts 2026-11-25: A.TO" and "A.TO   200-day average RISING" in body and "Q.TO" not in body and "57% up after a month" in body
    n = len(y.calls)
    assert go(tmp_path, y, mail) == 0
    assert len(mail.sent) == 1 and len(y.calls) == n           # the second slot asks Yahoo for nothing


def test_a_quiet_day_sends_nothing(tmp_path):
    mail = Mail()
    assert go(tmp_path, Yahoo({"Q.TO": bars(quiet())}), mail) == 0 and mail.sent == []


def test_yesterdays_breakout_is_not_news_on_the_first_run(tmp_path):
    mail = Mail()
    go(tmp_path, Yahoo({"A.TO": bars(breakout(back=1))}), mail)
    assert mail.sent == []


def test_a_missed_session_is_made_up_and_marked_late(tmp_path, clock):
    mail, y = Mail(), Yahoo({"A.TO": bars(breakout(back=1)), "B.TO": bars(breakout(back=0))})
    conn = live.connect(tmp_path / "b.db")
    live.save(conn, CAL[-3].date(), [], {}, datetime(2026, 11, 23, 18))
    conn.close()
    go(tmp_path, y, mail)
    (subject, body), = mail.sent
    assert "=== 2026-11-24  (found late" in body and "=== 2026-11-25 ===" in body and body.index("B.TO") < body.index("A.TO")


def test_catch_up_is_limited(tmp_path):
    mail, y = Mail(), Yahoo({"A.TO": bars(breakout(back=5)), "B.TO": bars(breakout(back=4))})
    conn = live.connect(tmp_path / "b.db")
    live.save(conn, CAL[-40].date(), [], {}, datetime(2026, 10, 1, 18))
    conn.close()
    go(tmp_path, y, mail)
    assert "B.TO" in mail.sent[0][0] and "A.TO" not in mail.sent[0][0]


def test_falling_average_is_marked_and_listed_after_rising(tmp_path):
    mail = Mail()
    fall = breakout(base=160.0)
    go(tmp_path, Yahoo({"A.TO": bars(fall), "Z.TO": bars(breakout())}), mail)
    subject, body = mail.sent[0]
    assert subject == "Breakouts 2026-11-25: Z.TO (+1 not rising)" and "A.TO   200-day average FALLING" in body and body.index("Z.TO  ") < body.index("A.TO  ")


def test_only_falling_is_said_in_the_subject(tmp_path):
    mail = Mail()
    go(tmp_path, Yahoo({"A.TO": bars(breakout(base=160.0))}), mail)
    assert mail.sent[0][0] == "Breakouts 2026-11-25: 1 not rising"


@pytest.mark.parametrize("frame", [bars(breakout(), vol=9_000), bars(breakout(scale=0.009), vol=1e9), bars(breakout(n=251))])
def test_illiquid_cheap_or_new_names_are_not_reported(tmp_path, frame):
    mail = Mail()
    go(tmp_path, Yahoo({"A.TO": frame, "Q.TO": bars(quiet())}), mail)
    assert mail.sent == []


def test_a_name_with_252_bars_counts(tmp_path):
    mail = Mail()
    go(tmp_path, Yahoo({"A.TO": bars(breakout(n=252))}), mail)
    assert len(mail.sent) == 1


def test_short_history_is_not_called_falling():
    r = pd.Series({"ticker": "A.TO", "rising": None, "slope200": np.nan, "close": 104., "line": 100., "confirm": 103., "tests": 2, "bars": 63, "depth": .12,
                   "day_ret": .04, "vol_x": 1.5, "atr": .02, "lfd_low": 98., "target": 112., "previous": None})
    text = live.describe(next(r.to_frame().T.itertuples()))
    assert "not known" in text and "FALLING" not in text


def test_numbers_in_the_email():
    mail, y = Mail(), Yahoo({"A.TO": bars(breakout())})
    found, _, _ = live.scan_all(["A.TO"], TODAY.date(), [], set(), y, pacer(), lambda m: None)
    r, = found
    b = scan(y.data["A.TO"])[-1]
    assert (r["date"], r["close"], r["line"], r["confirm"], r["lfd_low"], r["target"]) == ("2026-11-25", 104.0, b.level, b.confirm, b.lfd_low, b.target)
    text = live.describe(next(pd.DataFrame(found).itertuples()))
    assert f"closed 104.00, {104 / b.level - 1:+.1%} over the line {b.level:.2f} (confirmed at {b.confirm:.2f})" in text
    assert "volume 1.0x" in text and f"measured target {b.target:.2f} ({b.target / 104 - 1:+.1%})" in text


def test_an_earlier_breakout_is_mentioned(tmp_path):
    c = breakout(back=0)
    real, calls = live.scan, []
    d = bars(c)
    class B: pass
    def fake(x):
        out = real(x)
        e = B(); e.__dict__.update(out[-1].__dict__); e.__dict__["bar"] = len(x) - 1 - 30
        o = B(); o.__dict__.update(out[-1].__dict__); o.__dict__["bar"] = len(x) - 1 - 61
        return [o, e, out[-1]]
    live.scan = fake
    try:
        r, = live.find(d, CAL, [TODAY])
    finally:
        live.scan = real
    assert r["previous"] == CAL[-31].date().isoformat()


def test_bars_after_the_session_are_ignored(tmp_path, clock):
    clock["at"] = datetime(2026, 11, 25, 10, 0)                # during the 25th: the 24th is the session
    mail = Mail()
    go(tmp_path, Yahoo({"A.TO": bars(breakout(back=0)), "B.TO": bars(breakout(back=1))}), mail)
    assert mail.sent[0][0] == "Breakouts 2026-11-24: B.TO"


def test_tail_gives_the_same_breakouts_as_the_whole_history():
    n, seen = 1500, 0
    idx = pd.bdate_range(end="2026-11-25", periods=n)
    for seed in range(150):
        g = np.random.default_rng(seed)
        c = 50 * np.exp(np.cumsum(g.normal(0.0006, 0.012, n)))
        d = pd.DataFrame({"Open": c, "High": c * (1 + g.uniform(0, .01, n)), "Low": c * (1 - g.uniform(0, .01, n)), "Close": c, "Volume": 1e6}, index=idx)
        days = list(idx[-55:])
        whole = {d.index[b.bar]: (b.level, b.target, b.lfd_low, b.tests, b.bars) for b in scan(d) if d.index[b.bar] in days}
        part = {pd.Timestamp(r["date"]): (r["line"], r["target"], r["lfd_low"], r["tests"], r["bars"]) for r in live.find(d, idx, days)}
        assert part == whole
        seen += len(whole)
    assert seen >= 5


def test_live_eligibility_equals_the_backtests():
    from research.breakouts.backtest import Market
    g = np.random.default_rng(0)
    data = {"XIU.TO": bars(quiet())}
    for k in range(6):
        data[f"S{k}.TO"] = bars(breakout(scale=[1, .012, .0099, .5, 1, 1][k]), vol=[1e4, 1e6, 1e6, 2e4, 9.7e3, 1e6][k]).drop(CAL[[-7, -12]] if k % 2 else [])
    m = Market(data)
    for t in m.bars:
        hit = live.find(data[t], CAL, [TODAY])
        assert bool(hit) == bool(m.eligible.at[TODAY, t]), t


# ── Failures ─────────────────────────────────────────────────────────────────

def test_blocked_by_yahoo_stops_emails_and_is_retried(tmp_path):
    names = {f"S{k:02d}.TO": bars(quiet()) for k in range(40)}
    names["S05.TO"] = bars(breakout())
    mail, y = Mail(), Yahoo(names, dead_after=2)
    assert go(tmp_path, y, mail) == 2
    assert len(y.calls) == 4 and y.calls[-1] == ["XIU.TO"]      # benchmark, chunk, dead chunk, probe: nothing more
    assert mail.sent[0][0] == "Breakouts 2026-11-25: scan NOT done"
    y.dead_after = None
    assert go(tmp_path, y, mail) == 0 and mail.sent[1][0] == "Breakouts 2026-11-25: S05.TO"


def test_no_benchmark_at_all(tmp_path):
    mail = Mail()
    assert go(tmp_path, Yahoo({"A.TO": bars(breakout())}, dead_after=0), mail) == 2 and "YahooBlocked" in mail.sent[0][1]


def test_benchmark_without_todays_bar_waits(tmp_path):
    mail, y = Mail(), Yahoo({"A.TO": bars(breakout())})
    y.data["XIU.TO"] = y.data["XIU.TO"].iloc[:-1]
    assert go(tmp_path, y, mail) == 2 and "no bar for 2026-11-25" in mail.sent[0][1] and len(y.calls) == 1


def test_stale_liquid_names_are_a_failure_not_a_quiet_day(tmp_path):
    data = {f"S{k}.TO": bars(quiet()) for k in range(8)} | {f"T{k}.TO": bars(quiet(699), idx=CAL[:-1]) for k in range(1)}
    assert go(tmp_path, Yahoo(data), Mail()) == 2               # 8 of 9
    data["S8.TO"] = bars(quiet())
    assert go(tmp_path / "x", Yahoo(data), Mail()) == 0         # 9 of 10


def test_missing_known_liquid_names_count_as_stale(tmp_path):
    data = {f"S{k}.TO": bars(quiet()) for k in range(10)}
    y = Yahoo(data)
    conn = live.connect(tmp_path / "b.db")
    live.save(conn, CAL[-2].date(), [], {**{t: 1e8 for t in data}, "L1.TO": 1e8, "L2.TO": 1e8}, datetime(2026, 11, 24, 18))
    conn.close()
    assert go(tmp_path, y, Mail()) == 2                         # 10 of 12


def test_failed_email_is_sent_next_time(tmp_path):
    y, mail = Yahoo({"A.TO": bars(breakout())}), Mail(ok=False)
    assert go(tmp_path, y, mail) == 2
    good, n = Mail(), len(y.calls)
    assert go(tmp_path, y, good) == 0 and good.sent[0][0] == "Breakouts 2026-11-25: A.TO" and len(y.calls) == n
    assert go(tmp_path, y, good) == 0 and len(good.sent) == 1


def test_full_list_down_still_scans_known_names(tmp_path):
    def boom():
        raise OSError("down")
    mail = Mail()
    assert live.auto(False, tmp_path / "b.db", Yahoo({"A.TO": bars(breakout())}), boom, mail, pacer(), ["A.TO"], tmp_path / "bars.pkl") == 0 and len(mail.sent) == 1


def test_dry_run_writes_and_sends_nothing(tmp_path, capsys):
    mail, y = Mail(), Yahoo({"A.TO": bars(breakout())})
    assert go(tmp_path, y, mail, dry=True) == 0
    assert mail.sent == [] and "A.TO   200-day" in capsys.readouterr().out
    conn = live.connect(tmp_path / "b.db")
    assert live.finished(conn) == [] and live.unsent(conn).empty
    conn.close()


def test_a_dry_run_creates_and_changes_no_file(tmp_path):
    y = Yahoo({"A.TO": bars(breakout())})
    there = tmp_path / "new" / "b.db"
    assert live.auto(True, there, y, list, Mail(), pacer(), ["A.TO"], tmp_path / "bars.pkl") == 0
    assert list(tmp_path.glob("new*")) == [] and not (tmp_path / "bars.pkl").exists()
    conn = live.connect(tmp_path / "b.db")                            # an older database: without the newer tables
    live.save(conn, CAL[-2].date(), [], {"A.TO": 5e6}, datetime(2026, 11, 24, 18))
    conn.executescript("DROP TABLE progress; DROP TABLE counted; DROP TABLE steps;")
    conn.close()
    before = (tmp_path / "b.db").read_bytes()
    assert go(tmp_path, y, Mail(), dry=True) == 0 and (tmp_path / "b.db").read_bytes() == before


def test_one_real_run_at_a_time(tmp_path, monkeypatch, capsys):
    import concurrent_utils
    monkeypatch.setattr(concurrent_utils, "LOCKS_PATH", tmp_path)
    ran = []
    monkeypatch.setattr(live, "auto", lambda dry_run=False: ran.append(dry_run) or 2)
    _, lock = live.acquire_lock("breakouts")
    assert live.main(["auto"]) == 0 and ran == [] and "another breakout scan is running" in capsys.readouterr().out
    assert live.main(["auto", "--dry-run"]) == 2 and ran == [True]           # a dry run needs no lock
    lock.close()
    assert live.main(["auto"]) == 2 and ran == [True, False]
    assert live.main(["auto"]) == 2                                                    # the lock was let go


def test_garbage_bars_are_dropped():
    d = bars(quiet())
    d.iloc[-3, 3] = np.nan
    d.iloc[-4, 3] = 0.0
    assert len(live.clean(d, TODAY.date())) == len(d) - 2
    s = bars(np.r_[np.full(300, 1.0), np.full(400, 10.0)])       # an unadjusted consolidation
    assert len(live.clean(s, TODAY.date())) == 400 and len(after_seam(s)) == 400


# ── Names ────────────────────────────────────────────────────────────────────

def test_rotation_reaches_every_name_and_liquidity_moves_names(tmp_path, monkeypatch):
    monkeypatch.setattr(live, "ROTATE", 2)
    conn = live.connect(tmp_path / "b.db")
    full, day = ["A.TO", "B.TO", "C.TO", "D.TO", "E.TO"], date(2026, 11, 2)
    assert live.choose(conn, ["A.TO"], full) == ["A.TO", "B.TO", "C.TO"]
    live.save(conn, day, [], {"A.TO": 5e6, "B.TO": 1e3, "C.TO": 4e6}, datetime(2026, 11, 2, 18))
    assert live.choose(conn, ["A.TO"], full) == ["A.TO", "C.TO", "D.TO", "E.TO"]       # C joined, D and E are next
    live.save(conn, date(2026, 11, 3), [], {"A.TO": 1e3, "C.TO": 4e6, "D.TO": 1., "E.TO": 1.}, datetime(2026, 11, 3, 18))
    assert live.choose(conn, ["A.TO"], full) == ["C.TO", "B.TO", "A.TO"]                 # A dried up; B waited longest
    conn.close()


def test_a_passing_failure_keeps_a_name_and_a_long_one_drops_it(tmp_path):
    conn = live.connect(tmp_path / "b.db")
    live.save(conn, date(2026, 11, 2), [], {"A.TO": 5e6}, datetime(2026, 11, 2, 18))
    live.save(conn, date(2026, 11, 10), [], {"A.TO": None}, datetime(2026, 11, 10, 18))
    assert live.liquid_names(conn) == {"A.TO"} and "A.TO" in live.choose(conn, [], [])
    live.save(conn, date(2026, 11, 17), [], {"A.TO": None}, datetime(2026, 11, 17, 18))
    assert live.liquid_names(conn) == set()
    conn.close()


def test_seed_name_without_data_stays_and_a_rotated_one_moves_to_the_back(tmp_path, monkeypatch):
    monkeypatch.setattr(live, "ROTATE", 1)
    conn = live.connect(tmp_path / "b.db")
    live.save(conn, date(2026, 11, 2), [], {"A.TO": None, "B.TO": None}, datetime(2026, 11, 2, 18))
    assert live.choose(conn, ["A.TO"], ["B.TO", "C.TO"]) == ["A.TO", "C.TO"]
    conn.close()


def test_benchmark_is_never_a_name(tmp_path):
    conn = live.connect(tmp_path / "b.db")
    assert live.choose(conn, ["XIU.TO", "A.TO"], []) == ["A.TO"]
    conn.close()


def test_seed_file_is_the_backtests_list():
    seed = live.SEED.read_text().split()
    assert len(seed) == len(set(seed)) == 513 and all(t.endswith((".TO", ".V", ".CN")) for t in seed)


def test_scan_never_exceeds_the_pace(tmp_path):
    now, waits = [0.0], []
    def sleep(s):
        waits.append(s); now[0] += s
    p = Pacer(0.4, sleep=sleep, clock=lambda: now[0])
    names = {f"S{k:02d}.TO": bars(quiet()) for k in range(30)}
    live.scan_all(sorted(names), TODAY.date(), [], set(), Yahoo(names), p, lambda m: None)
    assert now[0] >= 21 / 0.4 - 1e-6


def test_fetch_is_unadjusted(monkeypatch):
    seen = {}
    class P:
        def download_batch_with_reasons(self, t, **k):
            seen.update(k); return {"A.TO": 1}, {}
    monkeypatch.setattr(live, "LiveDataProvider", P)
    assert live.yahoo(["A.TO"]) == {"A.TO": 1} and seen == {"period": "3y", "interval": "1d", "auto_adjust": False}


def test_dollar_volume_is_twenty_sessions_with_gaps_as_zero():
    d = pd.DataFrame({"Close": 2.0, "Volume": np.arange(700.0)}, index=CAL)
    assert live.dollar_volume(d, CAL, CAL[-1]) == pytest.approx(2 * np.arange(680, 700).mean())
    assert live.dollar_volume(d.drop(CAL[-3]), CAL, CAL[-1]) == pytest.approx(2 * (np.arange(680, 700).sum() - 697) / 20)
    assert live.dollar_volume(d, CAL, CAL[-2]) == pytest.approx(2 * np.arange(679, 699).mean())


def test_price_is_judged_on_the_breakout_day():
    c = breakout(back=1, scale=0.99 / 104)
    c[-1] = 1.02
    assert live.find(bars(c, vol=1e8), CAL, list(CAL[-2:])) == []


def test_a_recorded_breakout_is_never_rewritten(tmp_path):
    y = Yahoo({"A.TO": bars(breakout())})
    found, dollars, _ = live.scan_all(["A.TO"], TODAY.date(), [], set(), y, pacer(), lambda m: None)
    conn = live.connect(tmp_path / "b.db")
    live.save(conn, TODAY.date(), found, dollars, datetime(2026, 11, 25, 18))
    conn.execute("UPDATE breakouts SET emailed = 1")
    live.save(conn, TODAY.date(), found, dollars, datetime(2026, 11, 25, 21))
    assert live.unsent(conn).empty
    conn.close()


@pytest.mark.parametrize("stored", [False, True])
def test_no_earlier_breakout_is_not_printed_as_nan(tmp_path, stored):
    y = Yahoo({"A.TO": bars(breakout()), "B.TO": bars(breakout())})
    found, dollars, _ = live.scan_all(["A.TO", "B.TO"], TODAY.date(), [], set(), y, pacer(), lambda m: None)
    found[1]["previous"] = "2026-11-09"
    rows = pd.DataFrame(found)
    if stored:
        conn = live.connect(tmp_path / "b.db")
        live.save(conn, TODAY.date(), found, dollars, datetime(2026, 11, 25, 18))
        rows = live.unsent(conn)
        conn.close()
    body = live.message(rows, TODAY.date())[1]
    assert body.count("also broke out on") == 1 and "also broke out on 2026-11-09" in body and "nan" not in body


def test_the_sessions_bars_are_saved_for_the_minervini_scan(tmp_path):
    y = Yahoo({"A.TO": bars(breakout()), "Q.TO": bars(quiet())})
    go(tmp_path, y, Mail())
    got = pd.read_pickle(tmp_path / "bars.pkl")
    assert got["session"] == "2026-11-25" and set(got["bars"]) == {"XIU.TO", "A.TO", "Q.TO"}
    pd.testing.assert_frame_equal(got["bars"]["A.TO"], live.clean(y.data["A.TO"], TODAY.date()))


def test_a_failed_or_dry_scan_saves_no_bars(tmp_path):
    go(tmp_path, Yahoo({"A.TO": bars(breakout())}, dead_after=1), Mail())
    go(tmp_path, Yahoo({"A.TO": bars(breakout())}), Mail(), dry=True)
    assert not (tmp_path / "bars.pkl").exists()


# ── A bar that comes late ────────────────────────────────────────────────────

FILL = {f"Q{k:02d}.TO": bars(quiet()) for k in range(12)}


def fades(back, vol=1e6):
    """breakout(), back under the line the day after: without the breakout's bar there is nothing to find."""
    c = breakout(back=back)
    c[len(c) - back:] = 101
    return bars(c, vol=vol)


def evening(tmp_path, clock, back, data, mail, seed=None, full=()):
    """The 17:45 run `back` sessions before the last; Yahoo has `data` that evening."""
    clock["at"] = CAL[-1 - back].to_pydatetime().replace(hour=17, minute=45)
    y = Yahoo({**FILL, **data})
    return go(tmp_path, y, mail, seed=seed if seed is not None else [*FILL, "A.TO"], full=full), y


def stored(tmp_path, sql):
    conn = live.connect(tmp_path / "b.db")
    try:
        return conn.execute(sql).fetchall()
    finally:
        conn.close()


@pytest.mark.parametrize("fills", [2, 1, 0])                         # sessions before the last on whose evening the bar is there
def test_a_late_bar_is_searched_when_it_comes_also_behind_a_newer_one(tmp_path, clock, fills):
    full, mail = fades(3), Mail()
    for back in range(4, -1, -1):
        got, _ = evening(tmp_path, clock, back, {"A.TO": full.drop(CAL[-4]) if back > fills else full}, mail)
        assert got == 0
    (subject, body), = mail.sent                                      # once
    assert "A.TO" in subject and "2026-11-20  (found late" in body and CAL[-1 - fills].date().isoformat() in subject
    assert stored(tmp_path, "SELECT DISTINCT late FROM odds") == [(1,)]


def test_a_bar_later_than_the_catch_up_is_given_up(tmp_path, clock):
    full, mail = fades(6), Mail()
    for back in range(7, -1, -1):
        evening(tmp_path, clock, back, {"A.TO": full.drop(CAL[-7]) if back > 1 else full}, mail)
    assert mail.sent == []


def test_an_older_hole_that_expires_does_not_hide_a_newer_one(tmp_path, clock):
    full, mail = fades(3), Mail()
    for back in range(7, -1, -1):                                     # -8 never comes; the breakout's bar, -4, comes on the last evening
        evening(tmp_path, clock, back, {"A.TO": full.drop([CAL[-8]] + ([CAL[-4]] if back else []))}, mail)
    assert len(mail.sent) == 1 and "2026-11-20  (found late" in mail.sent[0][1]


def test_a_name_absent_for_two_evenings_is_searched_for_both(tmp_path, clock):
    full, mail = fades(2), Mail()
    for back in range(3, -1, -1):
        evening(tmp_path, clock, back, {} if back in (1, 2) else {"A.TO": full}, mail)
    assert len(mail.sent) == 1 and "2026-11-23  (found late" in mail.sent[0][1]


def test_a_hole_that_pushes_a_name_under_the_limit_keeps_it_scanned(tmp_path, clock):
    full, mail = fades(2, vol=3e3), Mail()              # 0.3M a day, 60M on the breakout day
    full.loc[CAL[-3], "Volume"] = 6e5
    full.loc[CAL[-12], "Volume"] = 5e4                                # liquid until then: 0.56M with this day
    seen = []
    for back in range(3, -1, -1):
        d = full.copy()
        if back < 3:
            d.loc[CAL[-12], "Volume"] = 3e3                           # the busy day leaves the average; the breakout's bar is missing
        _, y = evening(tmp_path, clock, back, {"A.TO": d.drop(CAL[-3]) if back else d}, mail)
        seen.append(any("A.TO" in c for c in y.calls))
    assert seen == [True] * 4 and "2026-11-23  (found late" in mail.sent[0][1]


def crowd(monkeypatch):
    """More names waiting for their turn than a scan rotates in: a name nobody keeps is not looked at."""
    monkeypatch.setattr(live, "ROTATE", 1)
    return [f"R{k:02d}.TO" for k in range(20)]


def test_the_first_scan_after_the_update_keeps_a_name_its_hole_pushes_out(tmp_path, clock, monkeypatch):
    others, mail, full = crowd(monkeypatch), Mail(), fades(1)
    conn = live.connect(tmp_path / "b.db")                            # names as the previous version left them: no progress rows
    live.save(conn, CAL[-3].date(), [], {**{t: 1e8 for t in FILL}, "A.TO": 6e5}, datetime(2026, 11, 23, 18))
    conn.close()
    thin = full.assign(Volume=3e3)
    evening(tmp_path, clock, 1, {"A.TO": thin.drop(CAL[-2])}, mail, seed=[], full=others)
    thin.loc[CAL[-2], "Volume"] = 6e5
    evening(tmp_path, clock, 0, {"A.TO": thin}, mail, seed=[], full=others)
    assert len(mail.sent) == 1 and "2026-11-24  (found late" in mail.sent[0][1]


def test_a_second_hole_keeps_a_name_after_the_first_expired(tmp_path, clock, monkeypatch):
    others, mail, full = crowd(monkeypatch), Mail(), fades(4).assign(Volume=3e3)
    full.loc[CAL[-5], "Volume"] = 6e5
    conn = live.connect(tmp_path / "b.db")
    live.save(conn, CAL[-10].date(), [], {**{t: 1e8 for t in FILL}, "A.TO": 6e5}, datetime(2026, 11, 12, 18))
    conn.close()
    for back in range(8, -1, -1):                                     # CAL[-9] never comes; the breakout's bar, CAL[-5], comes on the last evening
        evening(tmp_path, clock, back, {"A.TO": full.drop([CAL[-9]] + ([CAL[-5]] if back else []))}, mail, seed=[], full=others)
    assert len(mail.sent) == 1 and "2026-11-19  (found late" in mail.sent[0][1]


def test_a_held_name_leaves_when_its_last_hole_expires(tmp_path, clock, monkeypatch):
    others, asked, full = crowd(monkeypatch), [], bars(quiet(), vol=3e3)
    conn = live.connect(tmp_path / "b.db")
    live.save(conn, CAL[-10].date(), [], {**{t: 1e8 for t in FILL}, "A.TO": 6e5, "DEAD.TO": 0.}, datetime(2026, 11, 12, 18))
    conn.close()
    for back in range(8, -1, -1):
        _, y = evening(tmp_path, clock, back, {"A.TO": full.drop(CAL[-9])}, Mail(), seed=[], full=others)
        asked.append(any("A.TO" in c for c in y.calls))
    assert asked == [True] * 5 + [False] * 4                          # the session itself and the four after it
    conn = live.connect(tmp_path / "b.db")
    last = max(live.finished(conn))
    conn.execute("INSERT INTO progress VALUES ('DEAD.TO', '2026-11-18', ?)", (last,))
    conn.execute("UPDATE names SET tried = ? WHERE ticker = 'DEAD.TO'", (last,))
    assert live.held(conn) == set()                                   # no trade in 20 sessions: not kept for its holes
    conn.close()


def test_a_rotated_name_brings_nothing_old_back(tmp_path, clock):
    full, mail = fades(3), Mail()                       # broke out before it was first looked at
    for back in (2, 1, 0):
        evening(tmp_path, clock, back, {"A.TO": full.drop(CAL[-4]) if back == 2 else full}, mail, seed=list(FILL), full=["A.TO"])
    assert mail.sent == []


def test_sessions_the_benchmark_lacks_are_known(tmp_path, clock):
    mail, hole = Mail(), CAL[-2]
    data = {"A.TO": fades(1), "XIU.TO": bars(quiet()).drop(hole)}
    evening(tmp_path, clock, 2, data, mail)
    evening(tmp_path, clock, 0, data, mail)                           # XIU lacks the 24th, the others have it
    assert len(mail.sent) == 1 and "2026-11-24  (found late" in mail.sent[0][1]


def test_a_day_nobody_has_is_searched_once_it_is_filled(tmp_path, clock, capsys):
    mail, hole = Mail(), CAL[-3]
    all_ = {"XIU.TO": bars(quiet()), **FILL, "A.TO": fades(2)}
    without = {t: d.drop(hole) for t, d in all_.items()}
    evening(tmp_path, clock, 3, without, mail)
    evening(tmp_path, clock, 1, without, mail)
    assert mail.sent == [] and "XIU and most names have no bar for 2026-11-23" in capsys.readouterr().out
    evening(tmp_path, clock, 0, all_, mail)
    assert len(mail.sent) == 1 and "2026-11-23  (found late" in mail.sent[0][1]


def test_the_calendar_with_complete_data_is_the_benchmarks():
    data = {"XIU.TO": bars(quiet()), **FILL, "N.TO": bars(quiet(30))}
    assert live.sessions(data).equals(CAL)
    one = {**data, "ODD.TO": bars(quiet(), idx=CAL.union([pd.Timestamp("2026-11-21")])[-700:])}       # one name's stray Saturday
    assert live.sessions(one).equals(CAL)
    known = live.known_sessions(CAL, date(2026, 12, 24), date(2026, 12, 30))
    assert [d.date().isoformat() for d in known[known > CAL[-1]]] == ["2026-12-24", "2026-12-29", "2026-12-30"]                # no holidays
    assert live.known_sessions(CAL, date(2024, 1, 1), date(2025, 12, 31)).equals(CAL)                   # nothing where no holidays are listed


def test_a_known_liquid_name_short_of_volume_counts_as_stale(tmp_path):
    data = {f"S{k}.TO": bars(quiet()) for k in range(8)}
    thin = bars(quiet(), vol=1.03e4).drop(TODAY)                      # 1.03M a day: 0.98M with today counted as zero
    conn = live.connect(tmp_path / "b.db")
    live.save(conn, CAL[-2].date(), [], {t: 1e8 for t in [*data, "L.TO"]}, datetime(2026, 11, 24, 18))
    conn.close()
    assert go(tmp_path, Yahoo({**data, "L.TO": thin}), Mail()) == 2    # 8 of 9


def test_an_unfinished_breakouts_name_stays_in_the_scan(tmp_path, clock):
    mail = Mail()
    evening(tmp_path, clock, 1, {"A.TO": fades(1)}, mail)
    conn = live.connect(tmp_path / "b.db")
    conn.execute("UPDATE names SET dollar = 1 WHERE ticker = 'A.TO'")
    assert "A.TO" in live.choose(conn, [], [])
    conn.execute("UPDATE odds SET result = 0")
    conn.execute("UPDATE follow SET status = 'done'")
    assert "A.TO" not in live.active_names(conn, [])
    conn.execute("DELETE FROM follow")                                # the follow-up failed and there are no odds
    conn.execute("DELETE FROM odds")
    assert "A.TO" in live.active_names(conn, [])
    conn.close()


def test_the_scanner_before_these_tables_can_still_write(tmp_path):
    """Rollback: the previous version's statements, which name no columns."""
    conn = live.connect(tmp_path / "b.db")
    conn.execute("INSERT OR REPLACE INTO names VALUES (?, ?, ?, ?)", ("A.TO", 1., "2026-11-25", "2026-11-25"))
    conn.execute("INSERT INTO names VALUES (?, NULL, NULL, ?) ON CONFLICT (ticker) DO UPDATE SET tried = excluded.tried, "
                 "dollar = CASE WHEN seen >= ? THEN dollar END", ("A.TO", "2026-11-26", "2026-11-12"))
    conn.execute("INSERT OR REPLACE INTO runs VALUES (?, ?, ?)", ("2026-11-26", "x", 1))
    conn.close()


# ── Steps that failed ────────────────────────────────────────────────────────

def boom(*a, **k):
    raise OSError("disk full")


def test_bars_that_cannot_be_saved_do_not_stop_the_email(tmp_path, monkeypatch, clock):
    real, mail = live.save_bars, Mail()
    y = Yahoo({**FILL, "A.TO": bars(breakout()), "B.TO": bars(quiet()), "C.TO": bars(quiet())})
    monkeypatch.setattr(live, "ROTATE", 1)
    monkeypatch.setattr(live, "save_bars", boom)
    seed, full = [*FILL, "A.TO"], ["B.TO", "C.TO"]
    assert go(tmp_path, y, mail, seed=seed, full=full) == 2
    assert [m[0] for m in mail.sent] == ["Breakouts 2026-11-25: A.TO", "Breakouts 2026-11-25: follow-up NOT done"] and "bars: OSError: disk full" in mail.sent[1][1]
    assert stored(tmp_path, "SELECT step FROM steps ORDER BY step") == [("follow",), ("odds",)]
    monkeypatch.setattr(live, "save_bars", real)
    first = {t for c in y.calls for t in c}
    y.calls.clear()
    y.data["Q00.TO"] = bars(breakout())                               # other data now: a retry finds nothing new
    clock["at"] = datetime(2026, 11, 25, 21, 0)
    assert go(tmp_path, y, mail, seed=seed, full=full) == 0 and len(mail.sent) == 2
    assert {t for c in y.calls for t in c} == first and "C.TO" not in first      # the same names, no rotation
    assert set(pd.read_pickle(tmp_path / "bars.pkl")["bars"]) == first
    assert stored(tmp_path, "SELECT ticker FROM breakouts") == [("A.TO",)]
    n = len(y.calls)
    assert go(tmp_path, y, mail, seed=seed, full=full) == 0 and len(y.calls) == n and len(mail.sent) == 2


@pytest.mark.parametrize("what", ["odds", "follow"])
def test_odds_or_follow_up_that_failed_is_done_from_the_saved_bars(tmp_path, monkeypatch, what):
    mail, y = Mail(), Yahoo({**FILL, "A.TO": bars(breakout())})
    target, name = (live.bodds, "score") if what == "odds" else (live.follow, "update")
    real = getattr(target, name)
    monkeypatch.setattr(target, name, boom)
    assert go(tmp_path, y, mail) == 2 and [m[0] for m in mail.sent][1:] == ["Breakouts 2026-11-25: follow-up NOT done"]
    assert stored(tmp_path, "SELECT COUNT(*) FROM odds") == [(0 if what == "odds" else 8,)]          # nothing half done is kept
    assert (what,) not in stored(tmp_path, "SELECT step FROM steps")
    monkeypatch.setattr(target, name, real)
    n = len(y.calls)
    assert go(tmp_path, y, mail) == 0 and len(y.calls) == n and len(mail.sent) == 2
    assert stored(tmp_path, "SELECT COUNT(*), MAX(late) FROM odds") == [(8, 0)] and stored(tmp_path, "SELECT status FROM follow") == [("waiting",)]


def test_an_unreadable_model_is_a_failure(tmp_path, monkeypatch):
    bad, mail, y = tmp_path / "model.json", Mail(), Yahoo({"A.TO": bars(breakout())})
    bad.write_text("{")
    good = live.bodds.MODEL
    monkeypatch.setattr(live.bodds, "MODEL", bad)
    assert go(tmp_path, y, mail) == 2 and "odds: RuntimeError: model.json cannot be read" in mail.sent[1][1]
    monkeypatch.setattr(live.bodds, "MODEL", good)
    assert go(tmp_path, y, mail) == 0 and stored(tmp_path, "SELECT COUNT(*) FROM odds") == [(8,)]


@pytest.mark.parametrize("left", [b"not a pickle", None])
def test_a_retry_with_too_few_fresh_names_keeps_the_old_file(tmp_path, monkeypatch, left):
    real, mail, path = live.save_bars, Mail(), tmp_path / "bars.pkl"
    y = Yahoo({**FILL, "A.TO": bars(breakout())})
    monkeypatch.setattr(live, "save_bars", boom)
    go(tmp_path, y, mail)
    monkeypatch.setattr(live, "save_bars", real)
    if left:
        path.write_bytes(left)
    else:
        live.save_bars(CAL[-2].date(), {"XIU.TO": bars(quiet())}, path)            # another session's
    before, whole = path.read_bytes(), dict(y.data)
    y.data = {t: d if t == "XIU.TO" else d.iloc[:-1] for t, d in whole.items()}
    assert go(tmp_path, y, mail) == 2 and path.read_bytes() == before and "NotNow" in mail.sent[-1][1]
    assert ("bars",) not in stored(tmp_path, "SELECT step FROM steps")
    y.data = whole
    assert go(tmp_path, y, mail) == 0 and pd.read_pickle(path)["session"] == "2026-11-25"


def test_a_retry_needs_as_many_fresh_names_as_the_scan(tmp_path, monkeypatch):
    """Two known liquid names fall under the limit in this scan; the retry still counts both."""
    names = {f"S{k}.TO": bars(quiet()) for k in range(8)}
    thin = {t: bars(quiet(), vol=5e3) for t in ("L1.TO", "L2.TO")}
    conn, mail, real = live.connect(tmp_path / "b.db"), Mail(), live.save_bars
    live.save(conn, CAL[-2].date(), [], {t: 1e8 for t in [*names, *thin]}, datetime(2026, 11, 24, 18))
    conn.close()
    monkeypatch.setattr(live, "save_bars", boom)
    y = Yahoo({**names, "L1.TO": thin["L1.TO"], "L2.TO": thin["L2.TO"].drop(TODAY)})
    assert go(tmp_path, y, mail) == 2 and "disk full" in mail.sent[-1][1]               # 9 of 10: scanned, the file failed
    monkeypatch.setattr(live, "save_bars", real)
    y.data["L1.TO"] = thin["L1.TO"].drop(TODAY)
    assert go(tmp_path, y, mail) == 2 and "only 8 of 10" in mail.sent[-1][1] and not (tmp_path / "bars.pkl").exists()
    y.data.update(thin)
    assert go(tmp_path, y, mail) == 0 and (tmp_path / "bars.pkl").exists()


def test_a_session_scanned_before_the_steps_existed(tmp_path):
    y, mail = Yahoo({"A.TO": bars(breakout())}), Mail()
    go(tmp_path, y, mail)
    conn = live.connect(tmp_path / "b.db")
    with conn:
        conn.execute("DELETE FROM steps")
    conn.close()
    n = len(y.calls)
    assert go(tmp_path, y, mail) == 0 and len(y.calls) == n and len(mail.sent) == 1
    assert len(stored(tmp_path, "SELECT * FROM steps")) == 3


# ── A day Yahoo drops after it was read ──────────────────────────────────────

LOST = CAL[-2]                                                         # 2026-11-24
S = TODAY.date()


def without(data, *days):
    return {t: d.drop(list(days)) for t, d in data.items()}


@pytest.mark.parametrize("everyone", [True, False])                    # XIU and the others lack the day too, or the name alone
def test_a_day_yahoo_drops_is_kept_from_the_evening_before(tmp_path, clock, capsys, everyone):
    data, mail = {"XIU.TO": bars(quiet()), **FILL, "A.TO": bars(breakout(back=1)), "OLD.TO": bars(breakout(back=3))}, Mail()
    for back in (3, 2, 1):
        evening(tmp_path, clock, back, data, mail, seed=[*FILL, "A.TO", "OLD.TO"])
    assert [m[0] for m in mail.sent] == ["Breakouts 2026-11-20: OLD.TO", "Breakouts 2026-11-24: A.TO"]
    data = without(data, LOST) if everyone else {**data, **without({t: data[t] for t in ("A.TO", "OLD.TO")}, LOST)}
    capsys.readouterr()
    assert evening(tmp_path, clock, 0, data, mail, seed=[*FILL, "A.TO", "OLD.TO"])[0] == 0
    assert f"kept from an earlier scan: {15 if everyone else 2} of 2026-11-24" in capsys.readouterr().out
    assert len(mail.sent) == 2                                          # not found a second time
    assert stored(tmp_path, "SELECT ticker, status, sessions, last_date FROM follow ORDER BY ticker") == [("A.TO", "open", 1, "2026-11-25"), ("OLD.TO", "open", 3, "2026-11-25")]
    assert stored(tmp_path, "SELECT DISTINCT complete_to, last_hole FROM progress") == [("2026-11-25", None)]
    saved = pd.read_pickle(tmp_path / "bars.pkl")["bars"]
    assert saved["A.TO"].loc[LOST, "Close"] == 104 and LOST in saved["XIU.TO"].index


def test_without_the_earlier_file_the_day_is_missing_as_before(tmp_path, clock):
    data, mail = {"XIU.TO": bars(quiet()), **FILL, "A.TO": bars(breakout(back=1))}, Mail()
    evening(tmp_path, clock, 1, data, mail)
    (tmp_path / "bars.pkl").write_bytes(b"broken")
    assert evening(tmp_path, clock, 0, without(data, LOST), mail)[0] == 0
    assert stored(tmp_path, "SELECT status FROM follow WHERE date = '2026-11-24'") == [("gap",)]


def test_a_kept_day_carries_over_evenings_until_yahoo_has_it_again(tmp_path, clock):
    data, mail, day = {"XIU.TO": bars(quiet()), **FILL, "A.TO": bars(quiet())}, Mail(), CAL[-4]
    evening(tmp_path, clock, 3, data, mail)
    kept = lambda: pd.read_pickle(tmp_path / "bars.pkl")["bars"]["A.TO"].loc[day, "Volume"]
    for back in (2, 1):
        evening(tmp_path, clock, back, without(data, day), mail)
        assert kept() == 1e6
    data["A.TO"] = data["A.TO"].copy()
    data["A.TO"].loc[day, "Volume"] = 5e6
    evening(tmp_path, clock, 0, data, mail)
    assert kept() == 5e6                                               # Yahoo's own bar wins


def test_the_repair_that_downloads_again_and_a_dry_run(tmp_path, clock, monkeypatch):
    data, mail = {"XIU.TO": bars(quiet()), **FILL, "A.TO": bars(breakout(back=1))}, Mail()
    evening(tmp_path, clock, 1, data, mail)
    before = (tmp_path / "bars.pkl").read_bytes()
    clock["at"] = datetime(2026, 11, 25, 17, 45)
    y = Yahoo(without(data, LOST))
    assert go(tmp_path, y, mail, dry=True) == 0 and (tmp_path / "bars.pkl").read_bytes() == before
    real = live.save_bars
    monkeypatch.setattr(live, "save_bars", boom)
    assert go(tmp_path, y, mail) == 2 and (tmp_path / "bars.pkl").read_bytes() == before
    monkeypatch.setattr(live, "save_bars", real)
    assert go(tmp_path, y, mail) == 0
    from research.minervini import scan as minervini
    assert LOST in minervini.load_bars(S, tmp_path / "bars.pkl")["A.TO"].index


def test_the_session_itself_is_never_filled(tmp_path):
    data = {"XIU.TO": bars(quiet()), **FILL}
    late = {t: d if t in ("XIU.TO", "Q00.TO") else d.drop(TODAY) for t, d in data.items()}
    with pytest.raises(live.NotNow):
        live.download(list(FILL), S, set(FILL), Yahoo(late), pacer(), earlier=data)


def test_what_is_kept_and_what_is_not():
    full = bars(quiet())
    d = full.drop(LOST)
    assert live.keep(d, full, S).equals(full)
    assert live.keep(full.drop([CAL[-3], LOST]), full, S).equals(full)                         # two days in a row
    assert live.keep(d, full[:-1], S).equals(full)                                             # nothing later in the old file
    assert live.keep(d, None, S) is d and live.keep(d, d, S) is d and live.keep(d[:0], full, S).empty
    assert live.keep(d, full.drop(columns="Volume"), S) is d
    for k in (.5, 1.01):                                                                       # restated since
        assert live.keep(d, full * k, S) is d
    after = full.copy()
    after.loc[TODAY, ["Open", "High", "Low", "Close"]] *= 2                                    # the later day alone disagrees
    assert live.keep(d, after, S) is d
    assert live.keep(full[-1:], full, S).equals(full[-1:])                                     # no common day before
    old = CAL[CAL < TODAY - pd.Timedelta(days=live.FOLLOW_DAYS)][-1]
    assert live.keep(full.drop(old), full, S).equals(full.drop(old))
    ghost = pd.concat([full, full[-3:-2].set_axis([pd.Timestamp("2026-11-22")])]).sort_index()  # a Sunday
    assert live.keep(full, ghost, S) is full


def test_a_kept_day_never_costs_a_bar_yahoo_gave():
    full = bars(quiet())
    old = full.copy()
    old.loc[LOST, ["Open", "High", "Low", "Close"]] /= 3                                       # up x3 the day after: a seam
    d = full.drop(LOST)
    assert live.keep(d, old, S) is d


def test_odds_are_scored_over_a_kept_day(tmp_path, clock):
    a = bars(breakout(back=2))
    a.loc[TODAY, ["High", "Close"]] = 120                                # +10% on the last session, with the day before it dropped
    data, mail = {"XIU.TO": bars(quiet()), **FILL, "A.TO": a}, Mail()
    for back in (2, 1):
        evening(tmp_path, clock, back, data, mail)
    assert stored(tmp_path, "SELECT COUNT(*) FROM odds WHERE result IS NOT NULL") == [(0,)]
    evening(tmp_path, clock, 0, without(data, LOST), mail)
    assert stored(tmp_path, "SELECT result, COUNT(*) FROM odds GROUP BY 1") == [(1, 8)]


def test_only_an_earlier_sessions_file_is_used(tmp_path):
    p, x = tmp_path / "bars.pkl", {"A.TO": bars(quiet())}
    assert live.earlier_bars(p, S) is None
    for day, used in ((CAL[-2], True), (TODAY, False), (TODAY + pd.Timedelta(days=1), False)):
        live.save_bars(day.date(), x, p)
        assert (live.earlier_bars(p, S) is not None) == used


# ── A history Yahoo cuts off ─────────────────────────────────────────────────

def test_a_cut_off_history_is_put_back(tmp_path, clock, capsys):
    data, mail = {"XIU.TO": bars(quiet()), **FILL, "A.TO": bars(breakout()), "OLD.TO": bars(breakout(back=4))}, Mail()
    seed = [*FILL, "A.TO", "OLD.TO"]
    for back in (4, 3):
        evening(tmp_path, clock, back, data, mail, seed=seed)
    for back in (2, 1, 0):                                             # Yahoo has the last days only, three evenings in a row
        cut = {**data, **{t: data[t].iloc[-5:] for t in ("A.TO", "OLD.TO")}}
        capsys.readouterr()
        assert evening(tmp_path, clock, back, cut, mail, seed=seed)[0] == 0
        out = capsys.readouterr().out
        assert "history cut off by Yahoo: 2 names, A.TO (kept), OLD.TO (kept)" in out and "kept from an earlier scan" not in out
    assert [m[0] for m in mail.sent] == ["Breakouts 2026-11-19: OLD.TO", "Breakouts 2026-11-25: A.TO"]
    assert stored(tmp_path, "SELECT status, sessions, last_date FROM follow WHERE ticker = 'OLD.TO'") == [("open", 4, "2026-11-25")]
    assert stored(tmp_path, "SELECT ticker, COUNT(*), COUNT(result) FROM odds GROUP BY 1") == [("A.TO", 8, 0), ("OLD.TO", 8, 0)]
    saved = pd.read_pickle(tmp_path / "bars.pkl")["bars"]
    for t in ("A.TO", "OLD.TO"):
        first = pd.Timestamp(S) - pd.DateOffset(years=3)
        assert saved[t].equals(data[t].loc[first:])


def test_only_new_bars_wait_until_they_can_be_compared(tmp_path, clock):
    data, mail = {"XIU.TO": bars(quiet()), **FILL, "A.TO": bars(breakout(back=1))}, Mail()
    for back in (3, 2):
        evening(tmp_path, clock, back, data, mail)
    evening(tmp_path, clock, 1, {**data, "A.TO": data["A.TO"].loc[LOST:LOST]}, mail)
    assert mail.sent == [] and stored(tmp_path, "SELECT complete_to, last_hole FROM progress WHERE ticker = 'A.TO'") == [("2026-11-23", "2026-11-24")]
    assert pd.read_pickle(tmp_path / "bars.pkl")["bars"]["A.TO"].index[-1] == CAL[-3]
    evening(tmp_path, clock, 0, data, mail)
    assert [m[0] for m in mail.sent] == ["Breakouts 2026-11-25: A.TO"] and "=== 2026-11-24  (found late" in mail.sent[0][1]


def test_new_bars_alone_do_not_count_as_fresh(tmp_path):
    data = {"XIU.TO": bars(quiet()), **FILL}
    old = {t: d[:-1] for t, d in data.items()}
    cut = {t: d if t == "XIU.TO" else d[-1:] for t, d in data.items()}
    with pytest.raises(live.NotNow, match="0 of 12 liquid"):
        live.download(list(FILL), S, set(FILL), Yahoo(cut), pacer(), earlier=old)


def test_when_a_history_counts_as_cut_off():
    full = bars(quiet())
    first = full.index[0]
    late = lambda n: full[-9:].set_axis([first + pd.Timedelta(days=n), *full.index[-8:]])
    assert live.cut_off(late(30), full, S) is None and live.cut_off(late(31), full, S).equals(full)
    assert live.cut_off(full[-1:], None, S) is None and live.cut_off(full[:0], full, S) is None
    assert live.cut_off(full[-1:], full.drop(columns="Volume"), S) is None
    young = full[-20:]
    assert live.cut_off(young, young[:-1], S) is None                      # a new listing
    empty = full.astype(float)
    empty.iloc[:-1, :4] = np.nan                                           # rows without prices are no history
    bad = full.copy()
    bad.iloc[:-1, 4] = -1
    assert live.cut_off(empty, full, S) is not None and live.cut_off(bad, full, S) is not None
    long = bars(quiet(1000), idx=pd.bdate_range(end=TODAY, periods=1000))  # saved bars older than the window asked for
    window = long.loc[pd.Timestamp(S) - pd.DateOffset(years=3):]
    assert live.cut_off(window, long, S) is None and live.cut_off(window[-5:], long, S).equals(window)


def test_a_cut_off_history_that_does_not_fit():
    full = bars(quiet())
    old, d = full[:-1], full[-3:]
    assert live.put_back(d, old, S).equals(full)
    one = old.copy()
    one.loc[LOST, "Low"] *= .99                                            # one of the two common days
    assert live.put_back(d, one, S) is None and live.put_back(d, old * .5, S) is None
    seam = old.copy()
    seam.iloc[:-2, :4] /= 3
    assert live.put_back(full[-2:], seam, S) is None                       # it would come back without the saved history
    seam = old.copy()
    jump = full[-3:].copy()
    jump.iloc[-1, :4] *= 3
    assert live.put_back(jump, seam, S) is None                            # a seam after the first fresh bar


def test_a_history_our_own_seam_rule_shortened_is_left_alone(tmp_path):
    data = {"XIU.TO": bars(quiet()), **FILL}
    seam = data["Q00.TO"].copy()
    seam.iloc[-4:, :4] *= 10
    _, got = live.download(list(FILL), S, set(FILL), Yahoo({**data, "Q00.TO": seam}), pacer(), earlier={t: d[:-1] for t, d in data.items()})
    assert got["Q00.TO"].equals(seam[-4:])


@pytest.mark.parametrize("behind,used", [(5, True), (6, False)])
def test_how_long_saved_bars_stand_alone(behind, used):
    session = date(2026, 12, 29)                                           # after the closed days Dec 25 and 28
    days = pd.DatetimeIndex(["2026-12-18", "2026-12-21", "2026-12-22", "2026-12-23", "2026-12-24", "2026-12-29"])
    full = bars(quiet(6), idx=days)
    old = full[:6 - behind] if behind < 6 else bars(quiet(1), idx=pd.DatetimeIndex(["2026-12-17"]))
    assert (live.put_back(full[-1:], old, session) is not None) == used


@pytest.mark.parametrize("why", ["no common day", "restated", "long ago", "seam"])
def test_a_benchmark_that_cannot_be_put_back_stops_the_scan(tmp_path, clock, why):
    data, mail = {"XIU.TO": bars(quiet()), **FILL, "A.TO": bars(breakout())}, Mail()
    if why == "seam":                                                      # the saved bars lack the first fresh day, 2.5x over the one before it
        x = data["XIU.TO"].copy()
        x.iloc[:-3, :4] /= 2.6
        clock["at"] = CAL[-2].to_pydatetime().replace(hour=17, minute=45)
        conn = live.connect(tmp_path / "b.db")
        live.save(conn, LOST.date(), [], {}, clock["at"])
        conn.close()
        live.save_bars(LOST.date(), {**data, "XIU.TO": x[:-1].drop(CAL[-3])}, tmp_path / "bars.pkl")
    else:
        evening(tmp_path, clock, 7 if why == "long ago" else 1, data, mail)
    before = (tmp_path / "bars.pkl").read_bytes()
    xiu = data["XIU.TO"][-3:].copy()
    if why == "restated":
        xiu.iloc[:, :4] *= 1.1
    if why == "no common day":
        xiu = xiu[-1:]
    assert evening(tmp_path, clock, 0, {**data, "XIU.TO": xiu}, mail)[0] == 2
    assert (tmp_path / "bars.pkl").read_bytes() == before and len(stored(tmp_path, "SELECT * FROM runs")) == 1
    assert "scan NOT done" in mail.sent[-1][0]
    assert evening(tmp_path, clock, 0, data, mail)[0] == 0 and "A.TO" in mail.sent[-1][0]


def test_a_benchmark_that_fits_is_put_back_also_by_the_repair_and_not_by_a_dry_run(tmp_path, clock, monkeypatch):
    data, mail = {"XIU.TO": bars(quiet()), **FILL, "A.TO": bars(breakout())}, Mail()
    evening(tmp_path, clock, 1, data, mail)
    before = (tmp_path / "bars.pkl").read_bytes()
    clock["at"] = datetime(2026, 11, 25, 17, 45)
    y = Yahoo({t: d[-5:] if t in ("XIU.TO", "A.TO") else d for t, d in data.items()})
    assert go(tmp_path, y, mail, dry=True) == 0 and (tmp_path / "bars.pkl").read_bytes() == before
    real = live.save_bars
    monkeypatch.setattr(live, "save_bars", boom)
    assert go(tmp_path, y, mail) == 2 and (tmp_path / "bars.pkl").read_bytes() == before
    monkeypatch.setattr(live, "save_bars", real)
    assert go(tmp_path, y, mail) == 0
    saved = live.read_bars(tmp_path / "bars.pkl", S)
    assert len(saved["XIU.TO"]) > 690 and len(saved["A.TO"]) > 690


def test_weeks_of_cut_off_answers_keep_nothing_older_than_the_window():
    idx = pd.bdate_range(end=TODAY, periods=900)
    full = bars(quiet(900), idx=idx)
    old = full[:-40]
    for n in range(40, -1, -1):
        day = idx[-1 - n]
        d = full.loc[:day]
        cut = live.cut_off(d[-60:], old, day.date())
        old = live.put_back(d[-60:], cut, day.date())
        assert old.equals(d.loc[day - pd.DateOffset(years=3):])
    window = full.loc[TODAY - pd.DateOffset(years=3):]
    assert live.cut_off(window, old, S) is None and live.cut_off(window, full[:-200], S) is None      # full again; a long pause
