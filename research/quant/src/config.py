"""Research settings from config/research.yaml, and the holdout guard."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parents[3]
CONFIG_PATH = ROOT / "research" / "quant" / "config" / "research.yaml"


class HoldoutViolation(RuntimeError):
    """Something asked for data inside the locked holdout outside Phase 8."""


@lru_cache(maxsize=1)
def cfg() -> dict:
    return yaml.safe_load(CONFIG_PATH.read_text())


def path(key: str) -> Path:
    return ROOT / cfg()["paths"][key]


def date(key: str) -> pd.Timestamp:
    return pd.Timestamp(cfg()["dates"][key])


def assert_not_holdout(end, allow_holdout: bool = False) -> pd.Timestamp:
    """Return the effective end date. Without allow_holdout (Phase 8 only), any end after the
    in-sample end raises; a missing end means the in-sample end."""
    last = date("insample_end")
    if end is None:
        return pd.Timestamp(date("holdout_end")) if allow_holdout else last
    end = pd.Timestamp(end)
    if end > last and not allow_holdout:
        raise HoldoutViolation(f"requested data to {end.date()}, in-sample ends {last.date()}")
    return end
