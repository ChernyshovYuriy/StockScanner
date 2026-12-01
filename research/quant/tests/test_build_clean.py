"""Rules of the clean layer: which splits/dividends are trusted, and instrument classes."""
import pandas as pd

import numpy as np

from research.quant.src.data.build_clean import (as_traded_factor, classify, scale_checks, verify_dividends,
                                                 verify_splits, volume_split_basis)


def _close(values, start="2025-11-26"):
    return pd.Series(values, index=pd.bdate_range(start, periods=len(values)), dtype=float)


def test_split_applied_on_the_day_the_price_moves():
    # PLTR.NEO-like: price falls 4x on day 3, the event is dated a day later.
    c = _close([56, 57, 14.2, 14.3, 14.1])
    sp = pd.DataFrame({"date": [c.index[3]], "ratio": [4.0]})
    v = verify_splits(c, sp).iloc[0]
    assert v.verdict == "accepted" and v.effective_date == c.index[2]


def test_split_already_in_raw_history_is_skipped():
    # WFT-like: 2:1 split recorded but raw closes are continuous (history already adjusted).
    c = _close([53.9, 54.0, 53.8, 53.9, 54.1])
    sp = pd.DataFrame({"date": [c.index[2]], "ratio": [2.0]})
    assert verify_splits(c, sp).iloc[0].verdict == "already_in_raw"


def test_reverse_split_accepted():
    c = _close([1.10, 1.12, 10.78, 9.86])          # TLRY.TO 1-for-10
    sp = pd.DataFrame({"date": [c.index[2]], "ratio": [0.1]})
    assert verify_splits(c, sp).iloc[0].verdict == "accepted"


def test_small_ratio_not_accepted_on_an_ordinary_move():
    # TRI-like 0.963 consolidation, raw already adjusted: an ordinary 3% day must not be
    # taken as the split. Adjusted and raw returns are identical -> already_in_raw.
    c = _close([100, 103, 101, 102, 104])
    sp = pd.DataFrame({"date": [c.index[2]], "ratio": [0.963]})
    assert verify_splits(c, sp, adj=c.copy()).iloc[0].verdict == "already_in_raw"


def test_small_ratio_accepted_where_raw_and_adjusted_part():
    # raw close jumps 1/0.963 on day 2; EODHD's adjusted series does not
    raw = _close([100, 100, 100 / 0.963, 100 / 0.963])
    adj = _close([100, 100, 100, 100])
    sp = pd.DataFrame({"date": [raw.index[2]], "ratio": [0.963]})
    v = verify_splits(raw, sp, adj=adj).iloc[0]
    assert v.verdict == "accepted" and v.effective_date == raw.index[2]


def test_as_traded_factor_undoes_a_consolidation_folded_into_raw():
    # PDL-like: 1-for-400 consolidation EODHD already applied to old closes (400x too high)
    idx = pd.bdate_range("2012-01-02", periods=4)
    sp = pd.DataFrame({"date": [idx[2]], "ratio": [1 / 400]})
    f = as_traded_factor(idx, sp)
    assert list(f) == [1 / 400, 1 / 400, 1.0, 1.0]


def test_special_dividend_needs_a_price_drop():
    c = _close([23.35, 4.82])                       # TCL-A $20 special: price fell 18.53
    ok = verify_dividends(c, pd.DataFrame({"date": [c.index[1]], "value": [20.0]})).iloc[0]
    assert ok.verdict == "accepted_price_confirmed"
    c2 = _close([8.12, 8.34])                       # JE.TO-like $5.44 "dividend", price rose
    bad = verify_dividends(c2, pd.DataFrame({"date": [c2.index[1]], "value": [5.445]})).iloc[0]
    assert bad.verdict == "rejected_no_price_drop"


def test_small_dividend_accepted_without_price_check():
    c = _close([100.0, 101.0])
    v = verify_dividends(c, pd.DataFrame({"date": [c.index[1]], "value": [1.0]})).iloc[0]
    assert v.verdict == "accepted"


def test_dividend_on_a_day_without_a_bar_is_not_applied():
    c = _close([10.0, 10.1])
    v = verify_dividends(c, pd.DataFrame({"date": [pd.Timestamp("2027-06-11")], "value": [0.1]})).iloc[0]
    assert v.verdict == "no_bar"


def test_classify():
    assert classify("RY.TO", "Common Stock", "Royal Bank of Canada") == "common"
    assert classify("REI-UN.TO", "Common Stock", "RioCan Real Estate Investment Trust") == "trust_unit"
    assert classify("ENB-PFV.TO", "Common Stock", "Enbridge Inc Pref") == "preferred"
    assert classify("XIU.TO", "ETF", "iShares S&P/TSX 60") == "etf"
    assert classify("AAA-P.V", "Common Stock", "Some Capital Corp") == "capital_pool"
    assert classify("NMG-H.V", "Common Stock", "Something") == "nex"
    assert classify("AAPL.NEO", "Common Stock", "Apple CDR (CAD Hedged)") == "cdr"
    assert classify("CORE_old.V", "Common Stock", "Core Gold") == "common"


def test_classify_funds_and_index_levels():
    assert classify("TXEW.TO", "Common Stock", "S&P/TSX 60 Equal Weight Index (TXEW.TO") == "index"
    assert classify("DFN.TO", "Common Stock", "Dividend 15 Split Corp") == "fund"
    assert classify("PHYS.TO", "Common Stock", "Sprott Physical Gold Trust") == "fund"
    assert classify("QBTC.TO", "Common Stock", "Bitcoin Fund Unit") == "fund"
    assert classify("REI-UN.TO", "Common Stock", "RioCan Real Estate Investment Trust") == "trust_unit"
    assert classify("EIF.TO", "Common Stock", "Exchange Income Corporation") == "common"


def _ret_vol(closes, vols):
    c = _close(closes)
    return c.pct_change(), pd.Series(vols, index=c.index, dtype=float), pd.Series(1.0, index=c.index)


def test_one_day_scale_flip_is_quarantined():
    r, v, s = _ret_vol([12] * 22 + [0.04, 12, 12.5], [700] * 25)       # BCT.V-like
    q, bad, brk = scale_checks(r, v, s)
    assert q[22] and q[23] and bad[22] and not bad[23] and not brk.any()


def test_level_break_without_volume_flags_the_ticker():
    r, v, s = _ret_vol([14.91] * 22 + [1491] * 5, [0] * 27)           # KML.TO-like
    q, bad, brk = scale_checks(r, v, s)
    assert brk[22] and q[22] and not bad.any()


def test_real_crash_with_volume_is_kept():
    r, v, s = _ret_vol([7.4] * 22 + [1.36, 1.28, 1.18], [212_300] * 22 + [8_515_700, 3e6, 2e6])  # VGCX.TO
    q, bad, brk = scale_checks(r, v, s)
    assert not q.any() and not brk.any()


def test_split_day_is_not_a_scale_error():
    c = _close([480.7] * 22 + [42.59, 40.2])                           # SHOP.TO 10:1, split applied
    r = c.pct_change()
    split = pd.Series(1.0, index=c.index); split.iloc[22] = 10.0
    q, bad, brk = scale_checks(r, pd.Series(1e6, index=c.index), split)
    assert not q.any() and not brk.any()


def test_extreme_jump_quarantined_even_with_volume():
    r, v, s = _ret_vol([3.6] * 22 + [0.005, 0.0055, 0.006], [600_000] * 22 + [50_627_785, 1.7e6, 6e5])  # RNX.TO
    q, bad, brk = scale_checks(r, v, s)
    assert q[22] and brk[22]


def test_mark_duplicates_is_order_independent_and_uses_a_canonical_with_a_bar():
    from research.quant.src.data.build_clean import mark_duplicates
    d = pd.bdate_range("2020-03-02", periods=3)
    bars = pd.DataFrame({"ticker": ["X"] * 3 + ["A"] * 2 + ["B"] * 3,
                         "date": list(d) + list(d[:2]) + list(d), "ret_tr": [0.01] * 8})
    dup = pd.DataFrame({"dropped": ["X", "X"], "canonical": ["B", "A"],
                        "ym": [pd.Period("2020-03", "M")] * 2})
    h1 = mark_duplicates(bars, dup)
    h2 = mark_duplicates(bars, dup.iloc[::-1].reset_index(drop=True))
    assert h1.equals(h2)
    got = dict(zip(bars.loc[h1["index"], "date"], h1.canonical))
    assert got[d[0]] == "A" and got[d[2]] == "B"       # A has no bar on day 3 -> B


def test_volume_split_basis_detects_as_traded_volume():
    idx = pd.bdate_range("2022-01-03", periods=60)
    d = idx[30]
    sp = pd.DataFrame({"date": [d], "ratio": [1 / 50]})        # 1-for-50 consolidation
    adjusted = pd.Series(1_000.0, index=idx)                   # level across the split
    as_traded = pd.Series(np.where(idx < d, 50_000.0, 1_000.0), index=idx)   # drops 50x
    halfway = pd.Series(np.where(idx < d, 7_000.0, 1_000.0), index=idx)      # ~half the log jump
    assert list(volume_split_basis(adjusted, sp).verdict) == ["adjusted"]
    assert list(volume_split_basis(halfway, sp).verdict) == ["ambiguous"]
    got = volume_split_basis(as_traded, sp)
    assert list(got.verdict) == ["raw"]
    assert np.allclose(as_traded * as_traded_factor(idx, got), 1_000.0)
    small = pd.DataFrame({"date": [d], "ratio": [1.2]})        # too small to judge: left alone
    assert volume_split_basis(as_traded, small).empty
