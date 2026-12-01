"""
Event-driven daily portfolio simulation (Phase 7/8).

Timing: a tranche's rebalance uses predictions dated T (information up to the close of T) and
trades at the close of T+1; the new holdings earn returns from T+2. On each day the loop first
applies that day's returns to the holdings, then executes any trades at the close.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd


@dataclass
class SimConfig:
    capital: float = 1_000_000.0
    n_names: int = 30
    tranches: int = 4
    hold: int = 20
    max_weight: float = 0.05          # of the tranche's value
    adv_cap: float = 0.02             # max trade as a share of the name's 60-day median dollar volume
    slip_bps_per_pct_adv: float = 5.0
    long_short: bool = False


def simulate(pred: pd.DataFrame, ret: pd.DataFrame, adv: pd.DataFrame, cost_bps: pd.DataFrame,
             cfg: SimConfig) -> pd.DataFrame:
    """pred: long frame date, ticker, pred (universe rows). ret/adv/cost_bps: wide (session x ticker).
    Returns daily NAV, return, traded value, costs, gross exposure."""
    sessions = ret.index
    tick = list(ret.columns)
    col = {t: j for j, t in enumerate(tick)}
    R = ret.fillna(0.0).to_numpy()
    ADV, C = adv.to_numpy(), cost_bps.to_numpy()
    pdates = sorted(pred.date.unique())
    by = {d: g for d, g in pred.groupby("date")}
    spos = {d: i for i, d in enumerate(sessions)}
    step = cfg.hold // cfg.tranches
    execs = {}                                     # session index -> list of (tranche, pred date)
    for k in range(cfg.tranches):
        for d in pdates[k * step::cfg.hold]:
            i = spos.get(d)
            if i is not None and i + 1 < len(sessions):
                execs.setdefault(i + 1, []).append((k, d))
    n = len(tick)
    has_bar = ret.notna().to_numpy()
    last_bar = np.where(has_bar.any(0), len(sessions) - 1 - np.argmax(has_bar[::-1], axis=0), -1)
    hold = np.zeros((cfg.tranches, n))
    cash = np.full(cfg.tranches, cfg.capital / cfg.tranches)
    rows = []
    for i, day in enumerate(sessions):
        hold *= (1.0 + R[i])[None, :]
        # a name past its last bar (delisted / gone) is paid out as cash at its last value
        gone = (last_bar < i) & (np.abs(hold).sum(0) > 0)
        if gone.any():
            cash += hold[:, gone].sum(1)
            hold[:, gone] = 0.0
        traded = cost = 0.0
        for k, d in execs.get(i, []):
            nav = cash[k] + hold[k].sum()
            g = by[d].sort_values("pred")
            per = nav / cfg.n_names * min(1.0, cfg.max_weight * cfg.n_names)   # equal weight, capped
            desired = np.zeros(n)
            legs = [(g.ticker.iloc[-cfg.n_names:], 1.0)]
            if cfg.long_short:
                legs.append((g.ticker.iloc[:cfg.n_names], -1.0))
            for names, sign in legs:
                for t in names:
                    j = col.get(t)
                    if j is not None:
                        desired[j] = sign * per
            # move every position toward its desired value, at most adv_cap of its ADV per trade
            a = np.where(np.isfinite(ADV[i]), ADV[i], 0.0)
            room = cfg.adv_cap * a
            dv = np.clip(desired - hold[k], -room, room)
            # no leverage: if sales were held back by the ADV cap, scale buys so the long book stays
            # within the tranche's value (and, for long/short, the short book too)
            after = hold[k] + dv
            for side in (1.0, -1.0):
                book = np.abs(after[np.sign(after) == side]).sum()
                grow = (np.sign(dv) == side) & (np.sign(after) == side)
                if book > nav and grow.any():
                    excess = book - nav
                    add = np.abs(dv[grow]).sum()
                    dv[grow] *= max(0.0, 1 - excess / add) if add > 0 else 1.0
                    after = hold[k] + dv
            nz = np.nonzero(dv)[0]
            c = np.where(np.isfinite(C[i, nz]), C[i, nz], 75.0) / 2 / 1e4
            slip = cfg.slip_bps_per_pct_adv * (np.abs(dv[nz]) / np.where(a[nz] > 0, a[nz], np.nan) * 100) / 1e4
            ck = float((np.abs(dv[nz]) * (c + np.nan_to_num(slip))).sum())
            hold[k] += dv
            cash[k] -= dv.sum() + ck
            traded += float(np.abs(dv).sum())
            cost += ck
        nav = float(cash.sum() + hold.sum())
        rows.append((day, nav, traded, cost, float(np.abs(hold).sum()), float(hold[hold > 0].sum())))
    out = pd.DataFrame(rows, columns=["date", "nav", "traded", "cost", "gross_exposure", "long_exposure"]).set_index("date")
    out["ret"] = out.nav.pct_change().fillna(out.nav.iloc[0] / cfg.capital - 1)
    return out
