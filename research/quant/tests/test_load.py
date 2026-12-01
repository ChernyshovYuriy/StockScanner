"""The universe rules in load.py, on a tiny fake clean layer."""
import pandas as pd

from research.quant.src.data import load


def test_universe_and_quarantine(tmp_path, monkeypatch):
    bars = pd.DataFrame({
        "ticker": ["A.TO", "B.TO", "C.TO", "D.TO", "E.TO", "A.TO"],
        "date": pd.to_datetime(["2024-01-02"] * 5 + ["2024-01-03"]),
        "liquid": [True, True, True, True, False, True],
        "duplicate_of": [None, "A.TO", None, None, None, None],
        "foreign_mixed": [False, False, True, False, False, False],
        "quarantine": [False, False, False, False, False, True],
        "ret_tr": [0.01] * 6,
    })
    sec = pd.DataFrame({"ticker": list("ABCDE"), "cls": ["common", "common", "common", "etf", "common"],
                        "currency": ["CAD"] * 5})
    sec["ticker"] += ".TO"
    bars.to_parquet(tmp_path / "bars.parquet"); sec.to_parquet(tmp_path / "securities.parquet")
    monkeypatch.setattr(load, "DERIVED", tmp_path)
    u = load.load_bars()
    assert list(u.ticker) == ["A.TO", "A.TO"]          # B dup, C foreign, D etf, E illiquid
    assert u.ret_tr.isna().tolist() == [False, True]    # quarantined return hidden
