import io

import pandas as pd
import pytest

from icc import trades
from tests.helpers import tradingview_history

SAMPLE = [
    {"symbol": "OANDA:XAUUSD", "direction": "buy", "entry_time": "2025-03-03 14:05:00", "entry": 2900.0,
     "stop": 2890.0, "target": 2930.0, "exit_time": "2025-03-04 09:30:00", "exit": 2930.0, "exit_reason": "target"},
    {"symbol": "OANDA:XAUUSD", "direction": "sell", "entry_time": "2025-03-10 08:00:00", "entry": 2950.0,
     "stop": 2962.0, "target": 2914.0, "exit_time": "2025-03-10 15:00:00", "exit": 2962.0, "exit_reason": "stop"},
    {"symbol": "FX:EURUSD", "direction": "buy", "entry_time": "2025-03-12 13:00:00", "entry": 1.0850,
     "stop": 1.0820, "target": 1.0940, "exit_time": "2025-03-13 10:00:00", "exit": 1.0865, "exit_reason": "manual"},
    {"symbol": "BITSTAMP:BTCUSD", "direction": "sell", "entry_time": "2025-03-15 02:00:00", "entry": 84000.0,
     "stop": None, "target": None, "exit_time": "2025-03-15 20:00:00", "exit": 83000.0, "exit_reason": "manual"},
]


@pytest.mark.parametrize("legacy", [False, True])
def test_round_trips_are_rebuilt_from_the_order_history(legacy):
    t = trades.build_trades(trades.read_orders(io.StringIO(tradingview_history(SAMPLE, legacy))))
    assert list(t["instrument"]) == ["XAUUSD", "XAUUSD", "EURUSD", "BTCUSD"]
    assert list(t["direction"]) == ["buy", "sell", "buy", "sell"]
    assert list(t["exit_reason"]) == ["target", "stop", "manual", "manual"]
    gold_win, gold_loss, euro, btc = (t.iloc[i] for i in range(4))
    assert (gold_win["stop"], gold_win["target"]) == (2890.0, 2930.0)
    assert gold_win["planned_rr"] == pytest.approx(3.0) and gold_win["r"] == pytest.approx(3.0)
    assert gold_loss["r"] == pytest.approx(-1.0)
    assert euro["r"] == pytest.approx(0.5) and euro["planned_rr"] == pytest.approx(3.0)
    assert pd.isna(btc["stop"]) and pd.isna(btc["r"]) and btc["points"] == pytest.approx(1000.0)
    assert gold_win["entry_time"] == pd.Timestamp("2025-03-03 14:05", tz="UTC")


def test_export_timezone_is_converted_to_utc():
    t = trades.build_trades(trades.read_orders(io.StringIO(tradingview_history(SAMPLE)), tz="America/New_York"))
    assert t.iloc[0]["entry_time"] == pd.Timestamp("2025-03-03 19:05", tz="UTC")


def test_scaling_in_and_reversing_a_position():
    csv = "\n".join([
        "Symbol,Side,Type,Qty,Limit Price,Stop Price,Fill Price,Status,Placing Time,Closing Time,Order ID",
        "OANDA:XAUUSD,Buy,Market,1,,,100,Filled,2025-01-02 10:00:00,2025-01-02 10:00:00,1",
        "OANDA:XAUUSD,Buy,Market,1,,,102,Filled,2025-01-02 11:00:00,2025-01-02 11:00:00,2",
        "OANDA:XAUUSD,Sell,Market,3,,,106,Filled,2025-01-02 15:00:00,2025-01-02 15:00:00,3",  # closes 2, opens 1 short
        "OANDA:XAUUSD,Buy,Market,1,,,103,Filled,2025-01-02 18:00:00,2025-01-02 18:00:00,4",
        "OANDA:XAUUSD,Buy,Limit,1,90,,,Cancelled,2025-01-02 19:00:00,2025-01-02 20:00:00,5",  # never filled
    ])
    t = trades.build_trades(trades.read_orders(io.StringIO(csv)))
    assert len(t) == 2
    long, short = t.iloc[0], t.iloc[1]
    assert (long["direction"], long["qty"], long["entry"], long["exit"]) == ("buy", 2, 101.0, 106.0)
    assert (short["direction"], short["qty"], short["entry"], short["exit"]) == ("sell", 1, 106.0, 103.0)
    assert short["points"] == pytest.approx(3.0)


def test_a_position_still_open_is_reported_as_open():
    csv = ("Symbol,Side,Type,Qty,Fill Price,Status,Placing Time,Closing Time\n"
           "FX:GBPUSD,Sell,Market,1000,1.30,Filled,2025-01-02 10:00:00,2025-01-02 10:00:00\n")
    t = trades.build_trades(trades.read_orders(io.StringIO(csv)))
    assert t.iloc[0]["exit_reason"] == "open" and pd.isna(t.iloc[0]["exit_time"])


def test_a_file_that_is_not_an_order_history_is_rejected_with_guidance():
    with pytest.raises(ValueError, match="History tab"):
        trades.read_orders(io.StringIO("Time,Balance Before,Balance After,Action\n2025-01-01,1,2,x\n"))
