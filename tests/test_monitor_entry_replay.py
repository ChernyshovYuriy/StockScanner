import pandas as pd

from analysis.monitor_eodhd_entry_replay import MIN_DOLLAR_VOLUME, choose_entry


def test_entry_variants_select_from_same_recorded_queue():
    queue = pd.DataFrame([
        dict(id=1, ticker="BELOW.TO", priority=1, pattern="PB-EMA21", open=9.9, fill=9.91,
             entry_price_planned=10.0, stop_price=9.0, dollar_volume=MIN_DOLLAR_VOLUME, relative_strength=0.05),
        dict(id=2, ticker="BASE.TO", priority=2, pattern="BASE", open=10.0, fill=10.01,
             entry_price_planned=10.0, stop_price=9.0, dollar_volume=MIN_DOLLAR_VOLUME, relative_strength=0.03),
        dict(id=3, ticker="STRONG.TO", priority=3, pattern="PB-EMA21", open=11.0, fill=11.01,
             entry_price_planned=10.0, stop_price=9.0, dollar_volume=MIN_DOLLAR_VOLUME, relative_strength=0.19),
        dict(id=4, ticker="THIN.TO", priority=4, pattern="BASE", open=10.0, fill=10.01,
             entry_price_planned=10.0, stop_price=9.0, dollar_volume=MIN_DOLLAR_VOLUME - 1, relative_strength=0.30),
        dict(id=5, ticker="INVALID.TO", priority=5, pattern="BASE", open=8.0, fill=8.01,
             entry_price_planned=10.0, stop_price=9.0, dollar_volume=MIN_DOLLAR_VOLUME, relative_strength=0.90),
    ])

    assert choose_entry(queue, "priority").ticker == "BELOW.TO"
    assert choose_entry(queue, "above_trigger").ticker == "BASE.TO"
    assert choose_entry(queue, "without_ema21").ticker == "BASE.TO"
    assert choose_entry(queue, "relative_strength").ticker == "STRONG.TO"
    assert choose_entry(queue.iloc[:1], "above_trigger") is None
