"""registry/candidates.csv: every hypothesis, registered BEFORE it is tested (brief section 5)."""
from __future__ import annotations

from datetime import date
from typing import Iterable

import pandas as pd

from research.quant.src import config

COLUMNS = ["id", "phase", "family", "description", "parameters", "date_registered", "date_tested",
           "n_obs", "stat", "t_stat", "p_value", "ic_mean", "result", "notes"]


def load() -> pd.DataFrame:
    df = pd.read_csv(config.path("registry"), dtype=str)
    for c in COLUMNS:
        if c not in df.columns:
            df[c] = None
    return df[COLUMNS]


def save(df: pd.DataFrame) -> None:
    df[COLUMNS].to_csv(config.path("registry"), index=False)


def register(rows: Iterable[dict]) -> pd.DataFrame:
    """Add candidates not yet in the registry (status 'registered'). Existing ids are left alone,
    so re-running a phase never re-registers or silently changes a hypothesis."""
    df = load()
    have = set(df.id)
    new = [dict(r, date_registered=str(date.today()), result="registered")
           for r in rows if r["id"] not in have]
    if new:
        df = pd.concat([df, pd.DataFrame(new)], ignore_index=True)
        save(df)
    return df


def record(cid: str, **fields) -> None:
    df = load()
    if cid not in set(df.id):
        raise KeyError(f"{cid} was not registered before testing")
    for k, v in fields.items():
        df.loc[df.id == cid, k] = None if v is None else str(v)   # the registry is stored as text
    df.loc[df.id == cid, "date_tested"] = str(date.today())
    save(df)
