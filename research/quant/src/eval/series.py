"""Daily series behind each tested candidate (data/derived/series/<id>.parquet), so later phases
(regimes, ML, combination) reuse exactly what was tested instead of recomputing it.

Columns: x (the daily statistic that was tested), x_liq (same on the liquid sub-universe, if
any), net (daily net-of-cost result of trading it, if defined), lags (Newey-West lags used)."""
from __future__ import annotations

import pandas as pd

from research.quant.src import config


def _dir():
    d = config.path("derived") / "series"
    d.mkdir(parents=True, exist_ok=True)
    return d


def save(cid: str, x: pd.Series, x_liq: pd.Series | None = None, net: pd.Series | None = None,
         lags: int = 5) -> None:
    df = pd.DataFrame({"x": x})
    if x_liq is not None:
        df["x_liq"] = x_liq
    if net is not None:
        df["net"] = net
    df.index.name = "date"
    df["lags"] = lags
    df.to_parquet(_dir() / f"{cid}.parquet")


def load(cid: str) -> pd.DataFrame:
    return pd.read_parquet(_dir() / f"{cid}.parquet")
