"""Total-return rebuild from raw closes + events, on the two cases EODHD's own adjusted
series was checked against (2026-12-01)."""
import pandas as pd
import pytest

from research.quant.src.data.audit_raw import split_ratio, total_return, tsx_sessions


def _px(closes, start="2026-03-19"):
    idx = pd.bdate_range(start, periods=len(closes))
    return pd.DataFrame({"close": closes}, index=idx), idx


def test_split_ratio_reads_eodhd_format():
    assert split_ratio("1.000000/10.000000") == pytest.approx(0.1)   # 1-for-10 consolidation
    assert split_ratio("2.000000/1.000000") == pytest.approx(2.0)    # 2-for-1 split


def test_special_distribution_is_income_not_a_crash():
    # TCL-A 2026-03-23: 23.35 -> 4.82 with a $20 special distribution = +6.3%, not -79%.
    px, idx = _px([23.35, 4.82])
    tr = total_return(px, pd.Series({idx[1]: 20.0}), pd.Series(dtype=float))
    assert tr.iloc[1] == pytest.approx((4.82 + 20.0) / 23.35 - 1)


def test_reverse_split_is_not_a_jump():
    # TLRY.TO 2025-12-02: 1.10 -> 10.78 on a 1-for-10 consolidation = -2.0%, not +880%.
    px, idx = _px([1.10, 10.78])
    tr = total_return(px, pd.Series(dtype=float), pd.Series({idx[1]: 0.1}))
    assert tr.iloc[1] == pytest.approx(10.78 * 0.1 / 1.10 - 1)


def test_calendar_matches_known_closures():
    s = set(tsx_sessions("2023-01-01", "2023-12-31").date)
    assert pd.Timestamp("2023-04-07").date() not in s      # Good Friday
    assert pd.Timestamp("2023-07-03").date() not in s      # Canada Day observed (Sat)
    assert pd.Timestamp("2023-04-06").date() in s
