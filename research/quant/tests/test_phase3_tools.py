"""Calendar attributes, statistics and registry rules used from Phase 3 on."""
import numpy as np
import pandas as pd
import pytest

from research.quant.src.data.audit_raw import tsx_sessions
from research.quant.src.eval import registry
from research.quant.src.eval.stats import bh_fdr, nw_dummy, nw_mean
from research.quant.src.signals.calendar import session_attributes


def test_calendar_attributes_2023():
    a = session_attributes(tsx_sessions("2023-01-01", "2023-12-31"))
    assert a.loc["2023-04-06", "pre_holiday"]          # Thursday before Good Friday
    assert a.loc["2023-04-10", "post_holiday"]         # Monday after Good Friday
    assert a.loc["2023-06-30", "pre_holiday"]          # Friday before Canada Day (Mon Jul 3)
    assert not a.loc["2023-04-12", "pre_holiday"]
    assert a.loc["2023-03-31", "tom"] and a.loc["2023-04-03", "tom"] and a.loc["2023-04-05", "tom"]
    assert not a.loc["2023-04-06", "tom"]              # 4th session of April
    assert a.loc["2023-01-03", "dow"] == 1 and a.loc["2023-01-03", "month"] == 1


def test_nw_mean_and_dummy_recover_known_effects():
    rng = np.random.default_rng(0)
    x = pd.Series(rng.normal(0.001, 0.01, 5000))
    r = nw_mean(x)
    assert r.ci_low < 0.001 < r.ci_high and r.t > 3
    d = pd.Series(np.arange(5000) % 5 == 0)
    y = pd.Series(rng.normal(0, 0.01, 5000)) + 0.003 * d
    r2 = nw_dummy(y, d)
    assert r2.ci_low < 0.003 < r2.ci_high and r2.t > 3


def test_bh_matches_statsmodels():
    from statsmodels.stats.multitest import multipletests
    p = pd.Series([0.001, 0.02, 0.03, 0.2, 0.5, np.nan, 0.04])
    ours = bh_fdr(p, 0.10)
    rej, adj, _, _ = multipletests(p.dropna(), alpha=0.10, method="fdr_bh")
    assert np.allclose(ours.p_bh.dropna().to_numpy(), adj)
    assert list(ours.reject[p.notna()]) == list(rej)


def test_registry_refuses_unregistered_and_keeps_existing(tmp_path, monkeypatch):
    f = tmp_path / "c.csv"
    f.write_text(",".join(registry.COLUMNS) + "\n")
    monkeypatch.setattr(registry.config, "path", lambda key: f)
    registry.register([{"id": "X1", "phase": "3", "description": "a"}])
    registry.register([{"id": "X1", "phase": "3", "description": "changed"}])
    df = registry.load()
    assert len(df) == 1 and df.description.iloc[0] == "a" and df.result.iloc[0] == "registered"
    with pytest.raises(KeyError):
        registry.record("NOPE", t_stat=1)


def test_nyse_calendar_known_dates():
    from research.quant.src.data.calendars import nyse_sessions
    s = set(nyse_sessions("2021-01-01", "2025-12-31").date)
    import datetime as dt
    closed = ["2021-01-01", "2021-01-18", "2021-04-02", "2021-05-31", "2021-07-05", "2021-11-25", "2021-12-24",
              "2022-06-20", "2022-12-26", "2023-06-19", "2025-01-09", "2025-04-18", "2025-07-04"]
    open_ = ["2021-12-31", "2022-11-25", "2024-12-24", "2023-07-03"]
    assert not any(dt.date.fromisoformat(d) in s for d in closed)
    assert all(dt.date.fromisoformat(d) in s for d in open_)
