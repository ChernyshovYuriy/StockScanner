"""
The one way later phases read the clean layer, so every phase uses the same universe.

Universe (a ticker-day is eligible when all hold):
  - class common or trust_unit (no ETFs, funds, index levels, CDRs, preferreds, warrants,
    rights, shells, NEX)
  - quoted in CAD (drops the USD lines of CAD-listed names, e.g. NVEI-U.TO)
  - liquid: prior as-traded close >= $2 and 60-day median dollar volume >= $1M (data up to T-1)
  - not a duplicate of another ticker's history (renames, venue moves)
  - not foreign_mixed (ticker had volume on Canadian holidays: another market's data mixed in)
A quarantined bar stays in the universe but its return must not be used (ret_tr is set to NaN
by load_bars unless keep_quarantined=True).

Information timing: universe membership on T uses data up to T-1 only. The quarantine flag
uses T+1 and month-end evidence; it marks untrustworthy data and must never be a feature.
"""
from __future__ import annotations

from pathlib import Path
from typing import Iterable, Optional

import pandas as pd

from research.quant.src import config
from research.quant.src.config import assert_not_holdout

ROOT = Path(__file__).resolve().parents[4]
DERIVED = config.path("derived")
UNIVERSE_CLASSES = ("common", "trust_unit")


def securities() -> pd.DataFrame:
    return pd.read_parquet(DERIVED / "securities.parquet")


def load_bars(start: Optional[str] = None, end: Optional[str] = None,
              columns: Optional[Iterable[str]] = None, universe_only: bool = True,
              keep_quarantined: bool = False, allow_holdout: bool = False) -> pd.DataFrame:
    """Bars in [start, end], with an `in_universe` column (and only those rows if universe_only).

    Holdout guard: end defaults to the in-sample end; an end inside the locked holdout raises
    HoldoutViolation unless allow_holdout=True (Phase 8 only)."""
    end = assert_not_holdout(end, allow_holdout)
    need = {"ticker", "date", "liquid", "duplicate_of", "foreign_mixed", "quarantine", "ret_tr"}
    cols = None if columns is None else sorted(set(columns) | need)
    filters = []
    if start:
        filters.append(("date", ">=", pd.Timestamp(start)))
    filters.append(("date", "<=", end))
    b = pd.read_parquet(DERIVED / "bars.parquet", columns=cols, filters=filters or None)
    sec = securities().set_index("ticker")
    b["in_universe"] = (b.ticker.map(sec.cls).isin(UNIVERSE_CLASSES) & b.ticker.map(sec.currency).eq(config.cfg()["universe"]["currency"]) & b.liquid
                        & b.duplicate_of.isna() & ~b.foreign_mixed)
    if not keep_quarantined:
        b.loc[b.quarantine, "ret_tr"] = float("nan")
    return b[b.in_universe].reset_index(drop=True) if universe_only else b
