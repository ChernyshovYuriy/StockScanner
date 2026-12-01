"""Phase 6: purged walk-forward folds and same-date rank normalization."""
import numpy as np
import pandas as pd

from research.quant.src.models.cv import folds, inner_split
from research.quant.src.models.features import rank_normalize


def test_folds_purge_labels_that_reach_into_the_test_block():
    d = pd.bdate_range("2017-01-02", "2020-12-31")
    pos = pd.Series(np.arange(len(d)), index=d)
    for h in (1, 5, 20):
        for train, test in folds(d, h, "2019-01-01", embargo=5):
            last_label = pos[pd.DatetimeIndex(train)].max() + 1 + h
            assert last_label + 5 < pos[pd.Timestamp(test[0])]
            assert pd.Timestamp(train.max()) < pd.Timestamp(test.min())
    f = folds(d, 5, "2019-01-01")
    assert pd.Timestamp(f[0][1][0]) == pd.Timestamp("2019-01-01") and len(f) == 4


def test_inner_split_purges_too():
    d = pd.bdate_range("2017-01-02", "2018-12-31").to_numpy()
    fit, val = inner_split(d, 5, embargo=5)
    p = pd.Series(np.arange(len(d)), index=pd.DatetimeIndex(d))
    assert p[pd.Timestamp(fit.max())] + 1 + 5 + 5 < p[pd.Timestamp(val.min())]


def test_rank_normalize_uses_only_the_same_date():
    df = pd.DataFrame({"date": pd.to_datetime(["2020-01-02"] * 3 + ["2020-01-03"] * 3),
                       "a": [1.0, 2.0, 3.0, 100.0, np.nan, -5.0]})
    r = rank_normalize(df, ["a"])
    assert r.a.iloc[:3].tolist() == [-0.25, 0.0, 0.25]
    assert r.a.iloc[4] == 0.0 and r.a.iloc[3] > 0 > r.a.iloc[5]
    df2 = df.copy(); df2.loc[3:, "a"] = [7.0, 8.0, 9.0]          # changing another date's values
    assert rank_normalize(df2, ["a"]).a.iloc[:3].tolist() == r.a.iloc[:3].tolist()
