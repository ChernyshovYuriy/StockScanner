"""Compare Core exit rules on identical recorded entries using local EODHD daily bars."""

from dataclasses import replace
from pathlib import Path

import duckdb
import pandas as pd

from backtest_runner import _resting_stop_fill
from position_monitor import ExitParams, LOOKBACK_DAYS_BEFORE_ENTRY, Position, compute_signals

ROOT = Path(__file__).resolve().parents[1]
START = "2026-06-29"
END = "2026-11-30"
COSTS = {"realistic": (0.001, 0.0002), "adverse": (0.002, 0.0004)}


def replay(position, bars, params, resting=False):
    """Return decision day, price day, price and outcome for one recorded entry."""
    dates = bars.index
    entry_day = pd.Timestamp(position.entry_date)
    pending = None
    for idx in range(dates.get_loc(entry_day), len(bars)):
        day, bar = dates[idx], bars.iloc[idx]
        if pending is not None:
            decision_day, reason = pending
            return decision_day, day, float(bar.Open), reason
        history = bars.iloc[:idx + 1]
        if resting and day > entry_day:
            fill = _resting_stop_fill(position, history, day, params, position.stop_price, gap_fills=True)
            if fill is not None:
                return day, day, fill[0], "STOP_RESTING"
        signal = compute_signals(position, history, exit_params=params, planned_stop=position.stop_price)
        if signal["status"] == "SELL":
            pending = day, signal["reason"]
    day = dates[-1]
    return pending[0] if pending else None, day, float(bars.iloc[-1].Close), "MARK"


def main():
    with duckdb.connect(str(ROOT / "data/trading.db"), read_only=True) as conn:
        entries = conn.execute("""
            SELECT ticker, CAST(processed_at AS DATE) AS entry_day, executed_price, executed_shares,
                   stop_price, pattern
            FROM intents
            WHERE intent_status = 'EXECUTED' AND CAST(processed_at AS DATE) BETWEEN ? AND ?
            ORDER BY entry_day, ticker
        """, [START, END]).df()
    tickers = sorted(set(entries.ticker) | {"XIU.TO"})
    with duckdb.connect() as conn:
        data = conn.execute("""
            SELECT ticker, date, open, high, low, close, split_adj_close, volume, dividend,
                   adjusted_close
            FROM read_parquet(?)
            WHERE ticker IN (SELECT unnest(?)) AND date BETWEEN ? AND ?
              AND NOT quarantine AND close > 0 AND open > 0 AND high > 0 AND low > 0
            ORDER BY ticker, date
        """, [str(ROOT / "research/quant/data/derived/bars.parquet"), tickers,
              pd.Timestamp(START) - pd.Timedelta(days=LOOKBACK_DAYS_BEFORE_ENTRY), END]).df()
    histories = {ticker: rows.set_index("date") for ticker, rows in data.groupby("ticker")}
    xiu = histories["XIU.TO"]
    rows, excluded = [], []
    for entry in entries.itertuples(index=False):
        day = pd.Timestamp(entry.entry_day)
        raw = histories.get(entry.ticker)
        if (raw is None or day not in raw.index or day not in xiu.index
                or raw.index[-1] != xiu.index[-1] or not 0 < entry.stop_price < entry.executed_price):
            excluded.append((entry.ticker, str(day.date())))
            continue
        raw = raw.loc[day - pd.Timedelta(days=LOOKBACK_DAYS_BEFORE_ENTRY):]
        split_factor = raw.split_adj_close / raw.close
        split_factor /= split_factor.loc[day]
        bars = raw[["open", "high", "low", "close"]].mul(split_factor, axis=0)
        bars.columns = ["Open", "High", "Low", "Close"]
        bars["Volume"] = raw.volume
        pos = Position(entry.ticker, day.date(), entry.executed_price, entry.executed_shares, entry.stop_price)
        risk_pct = 100 * (pos.entry_price - pos.stop_price) / pos.entry_price
        baseline = ExitParams()
        variants = {
            "close_next_open": (baseline, False),
            "resting_stop": (baseline, True),
            "giveback_1R_half_R": (replace(baseline, giveback_activate_pct=risk_pct,
                                          giveback_allow_pct=risk_pct / 2), False),
        }
        for variant, (params, resting) in variants.items():
            decision_day, price_day, price, reason = replay(pos, bars, params, resting)
            if price_day not in xiu.index:
                raise ValueError(f"Missing XIU benchmark mark for {price_day.date()}")
            # Cash dividends are credited from the first ex-date after entry.
            dividends = (raw.dividend.fillna(0) * split_factor).loc[day:price_day].iloc[1:].sum()
            xiu_entry = xiu.loc[day, "open"] * xiu.loc[day, "adjusted_close"] / xiu.loc[day, "close"]
            # For a resting stop, the precise time is unknown on daily data.
            # The session close is the benchmark proxy for that outcome.
            xiu_price = xiu.loc[price_day, "adjusted_close"]
            if reason not in ("MARK", "STOP_RESTING"):
                xiu_price *= xiu.loc[price_day, "open"] / xiu.loc[price_day, "close"]
            for scenario, (stock_cost, xiu_cost) in COSTS.items():
                stock_exit = price if reason == "MARK" else price * (1 - stock_cost)
                xiu_exit = xiu_price if reason == "MARK" else xiu_price * (1 - xiu_cost)
                net_return = (stock_exit + dividends) / (pos.entry_price * (1 + stock_cost)) - 1
                xiu_return = xiu_exit / (xiu_entry * (1 + xiu_cost)) - 1
                rows.append(dict(scenario=scenario, variant=variant, ticker=pos.ticker, pattern=entry.pattern,
                                 entry_day=day, decision_day=decision_day, price_day=price_day, reason=reason,
                                 net_pct=100 * net_return, excess_pct=100 * (net_return - xiu_return),
                                 net_dollars=(stock_exit + dividends - pos.entry_price * (1 + stock_cost)) * pos.shares))
    results = pd.DataFrame(rows)
    print(f"Entries: {len(entries)}, replayed: {len(entries) - len(excluded)}, excluded: {excluded}")
    summary = results.groupby(["scenario", "variant"]).agg(
        mean_net_pct=("net_pct", "mean"),
        mean_excess_pct=("excess_pct", "mean"),
        net_dollars=("net_dollars", "sum"),
    )
    print(summary.round(3).to_string())
    realistic = results[results.scenario == "realistic"]
    print(realistic.groupby(["variant", "pattern"]).net_pct.agg(["size", "mean"]).round(3).to_string())
    print(realistic.groupby("variant").reason.apply(lambda reasons: reasons.eq("MARK").sum()).to_string())
    return results


if __name__ == "__main__":
    main()
