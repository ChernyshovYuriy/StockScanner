"""Compare one entry per recorded Core queue on local EODHD daily data."""

from pathlib import Path

import duckdb
import pandas as pd

from analysis.monitor_eodhd_exit_replay import COSTS, END, replay
from position_monitor import ExitParams, LOOKBACK_DAYS_BEFORE_ENTRY, Position
from swing_tickers import Thresholds

ROOT = Path(__file__).resolve().parents[1]
RS_SESSIONS = 63
MIN_DOLLAR_VOLUME = Thresholds().min_avg_dollar_vol_20


def choose_entry(queue, variant):
    """Take the first executable candidate under one entry rule."""
    eligible = queue[queue["fill"] > queue["stop_price"]]
    if variant == "above_trigger":
        eligible = eligible[eligible["open"] >= eligible["entry_price_planned"]]
    elif variant == "without_ema21":
        eligible = eligible[eligible["pattern"] != "PB-EMA21"]
    elif variant == "relative_strength":
        eligible = eligible[eligible["dollar_volume"] >= MIN_DOLLAR_VOLUME].dropna(subset=["relative_strength"])
        eligible = eligible.sort_values(["relative_strength", "priority", "id"], ascending=[False, True, True])
    return None if eligible.empty else eligible.iloc[0]


def prepare_queue(queue, bars, xiu, signal_day, buy_day, stock_cost):
    rank_start = xiu.index[xiu.index.get_loc(signal_day) - RS_SESSIONS]
    xiu_return = xiu.at[signal_day, "split_adj_close"] / xiu.at[rank_start, "split_adj_close"]
    candidates = []
    for row in queue.itertuples(index=False):
        history = bars.get(row.ticker)
        if history is None or signal_day not in history.index or buy_day not in history.index:
            continue
        if not 0 < row.stop_price < row.entry_price_planned:
            continue
        # Planned levels belong to the signal session's share basis.
        open_price = history.at[buy_day, "open"]
        split = history.at[buy_day, "split_ratio"]
        if pd.notna(split) and split not in (0, 1):
            continue
        previous = history.loc[:signal_day].tail(20)
        stock_return = float("nan")
        if rank_start in history.index:
            stock_return = history.at[signal_day, "split_adj_close"] / history.at[rank_start, "split_adj_close"]
        candidates.append(dict(
            row._asdict(), open=open_price, fill=open_price * (1 + stock_cost),
            relative_strength=stock_return / xiu_return - 1,
            dollar_volume=(previous.close * previous.volume).mean() if len(previous) == 20 else float("nan"),
        ))
    return pd.DataFrame(candidates)


def evaluate(candidate, history, xiu, buy_day, stock_cost, xiu_cost):
    data = history.loc[buy_day - pd.Timedelta(days=LOOKBACK_DAYS_BEFORE_ENTRY):]
    factor = data.split_adj_close / data.close
    factor = factor / factor.loc[buy_day]
    prices = data[["open", "high", "low", "close"]].mul(factor, axis=0)
    prices.columns = ["Open", "High", "Low", "Close"]
    position = Position(candidate.ticker, buy_day.date(), candidate.fill, 1, candidate.stop_price)
    _, price_day, price, reason = replay(position, prices, ExitParams())
    # Entry and planned stop share the buy-date basis. A replay which reaches
    # the last valid ticker bar with no exit uses that mark and flags staleness.
    dividends = (data.dividend.fillna(0) * factor).loc[buy_day:price_day].iloc[1:].sum()
    xiu_entry = xiu.at[buy_day, "adjusted_close"] * xiu.at[buy_day, "open"] / xiu.at[buy_day, "close"]
    xiu_exit = xiu.at[price_day, "adjusted_close"]
    if reason != "MARK":
        price *= 1 - stock_cost
        xiu_exit *= xiu.at[price_day, "open"] / xiu.at[price_day, "close"] * (1 - xiu_cost)
    net = (price + dividends) / candidate.fill - 1
    benchmark = xiu_exit / (xiu_entry * (1 + xiu_cost)) - 1
    return net, net - benchmark, reason == "MARK" and price_day != xiu.index[-1]


def main():
    with duckdb.connect(str(ROOT / "data/trading.db"), read_only=True) as conn:
        intents = conn.execute("""
            SELECT id, ticker, CAST(signal_date AS DATE) AS signal_day, priority, pattern,
                   entry_price_planned, stop_price
            FROM intents
            WHERE alert_state = 'CONFIRMED'
            ORDER BY signal_day, priority, id
        """).df()
    tickers = sorted(set(intents.ticker) | {"XIU.TO"})
    with duckdb.connect() as conn:
        data = conn.execute("""
            SELECT ticker, date, open, high, low, close, split_adj_close, split_ratio,
                   volume, dividend, adjusted_close
            FROM read_parquet(?)
            WHERE ticker IN (SELECT unnest(?)) AND date BETWEEN ? AND ?
              AND NOT quarantine AND close > 0 AND open > 0 AND high > 0 AND low > 0
            ORDER BY ticker, date
        """, [str(ROOT / "research/quant/data/derived/bars.parquet"), tickers,
              intents.signal_day.min() - pd.Timedelta(days=LOOKBACK_DAYS_BEFORE_ENTRY + 140), END]).df()
    histories = {ticker: rows.set_index("date") for ticker, rows in data.groupby("ticker")}
    xiu = histories["XIU.TO"]
    variants = ("priority", "above_trigger", "without_ema21", "relative_strength")
    rows, excluded_dates = [], []
    for signal_day, queue in intents.groupby("signal_day"):
        if len(queue) < 2:
            continue
        if signal_day not in xiu.index:
            excluded_dates.append(signal_day.date())
            continue
        signal_index = xiu.index.get_loc(signal_day)
        if signal_index < RS_SESSIONS or signal_index + 1 == len(xiu):
            excluded_dates.append(signal_day.date())
            continue
        buy_day = xiu.index[signal_index + 1]
        for scenario, (stock_cost, xiu_cost) in COSTS.items():
            candidates = prepare_queue(queue, histories, xiu, signal_day, buy_day, stock_cost)
            for variant in variants:
                candidate = None if candidates.empty else choose_entry(candidates, variant)
                if candidate is None:
                    rows.append(dict(signal_day=signal_day, scenario=scenario, variant=variant,
                                     ticker=None, net_pct=0.0, excess_pct=None, stale=False))
                    continue
                net, excess, stale = evaluate(candidate, histories[candidate.ticker], xiu, buy_day, stock_cost, xiu_cost)
                rows.append(dict(signal_day=signal_day, scenario=scenario, variant=variant, ticker=candidate.ticker,
                                 net_pct=100 * net, excess_pct=100 * excess, stale=stale))
    results = pd.DataFrame(rows)
    print(f"Excluded signal dates without enough XIU sessions: {excluded_dates}")
    print(results.groupby(["scenario", "variant"]).agg(
        dates=("signal_day", "size"), trades=("ticker", "count"), mean_net_pct=("net_pct", "mean"),
        mean_matched_excess_pct=("excess_pct", "mean"), stale_marks=("stale", "sum"),
    ).round(3).to_string())
    paired = results.pivot(index=["scenario", "signal_day"], columns="variant", values="net_pct")
    deltas = paired.drop(columns="priority").sub(paired["priority"], axis=0)
    print(deltas.groupby(level="scenario").mean().round(3).to_string())
    return results


if __name__ == "__main__":
    main()
