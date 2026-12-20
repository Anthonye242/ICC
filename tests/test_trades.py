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


# --- the real TradingView layout: balance history + order history + activity log -------------

ORDERS = """Symbol,Side,Type,Quantity,Limit price,Stop price,Fill price,Status,Commission,Placing time,Closing time,Order ID,Level ID,Leverage,Margin
FX:XAUUSD,Sell,Market,10,,,2050.0,Filled,,2025-06-20 10:00:00,2025-06-20 10:00:00,9,,50x,"410.00 USD"
FX:XAUUSD,Buy,Stop,20,,2021.0,,Cancelled,,2025-06-12 09:00:05,2025-06-13 15:00:00,8,,,
FX:XAUUSD,Buy,Limit,20,1900.0,,1900.2,Filled,,2025-06-10 09:00:10,2025-06-13 15:00:00,7,,,
FX:XAUUSD,Sell,Market,10,,,2000.0,Filled,,2025-06-12 09:00:00,2025-06-12 09:00:00,6,,50x,"400.00 USD"
FX:XAUUSD,Sell,Stop,10,,2040.0,2040.0,Filled,,2025-06-09 20:00:00,2025-06-10 09:00:00,5,,50x,"408.00 USD"
FX:GBPJPY,Sell,Stop,300,,199.0,198.99,Filled,,2025-06-03 08:00:20,2025-06-04 02:00:00,4,,,
FX:GBPJPY,Sell,Limit,300,206.0,,,Cancelled,,2025-06-03 08:00:20,2025-06-04 02:00:00,3,,,
FX:GBPJPY,Buy,Market,200,,,200.3,Filled,,2025-06-03 08:00:10,2025-06-03 08:00:11,2,,50x,"8.00 USD"
FX:GBPJPY,Buy,Market,100,,,200.0,Filled,,2025-06-03 08:00:00,2025-06-03 08:00:01,1,,50x,"4.00 USD"
FX:GBPJPY,Buy,Market,100,,,,Rejected,,2025-06-03 07:59:00,2025-06-03 07:59:00,0,,50x,
"""
BALANCE = """Time,Balance before,Balance after,Realized PnL (value),Realized PnL (currency),Action
2025-06-13 15:00:00,99000,100996,1996,USD,"Close short position for symbol FX:XAUUSD at price 1900.20 for 20 units. Position AVG Price was 2020.000000, currency: USD, rate: 1.000000, point value: 1.000000"
2025-06-04 02:00:00,100000,99000,-1000,USD,"Close long position for symbol FX:GBPJPY at price 198.99 for 300 units. Position AVG Price was 200.200000, currency: JPY, rate: 0.006900, point value: 1.000000"
2025-05-20 12:00:00,90000,100000,10000,USD,"Close long position for symbol FX:XAUUSD at price 2100.00 for 100 units. Position AVG Price was 2000.000000, currency: USD, rate: 1.000000, point value: 1.000000"
"""
ACTIVITY = """Time,Text
2025-06-12 09:00:05,Modify position for symbol FX:XAUUSD with SL 2021.0 and TP 1900.0
2025-06-10 09:00:10,Modify position for symbol FX:XAUUSD with SL 2062.0 and TP 1900.0
2025-06-10 09:00:00,Order 5 for symbol FX:XAUUSD has been executed at price 2040.0 for 10 units
"""


def real_layout(tmp_path, with_activity=True):
    (tmp_path / "order-history.csv").write_text(ORDERS)
    (tmp_path / "balance-history.csv").write_text(BALANCE)
    if with_activity:
        (tmp_path / "activity-log.csv").write_text(ACTIVITY)
    return trades.import_files([tmp_path], tz="America/New_York")


def test_exports_are_recognised_by_their_headers(tmp_path):
    real_layout(tmp_path)
    kinds = {f.name: trades.kind_of(f) for f in tmp_path.iterdir()}
    assert kinds == {"order-history.csv": "orders", "balance-history.csv": "balance", "activity-log.csv": "activity"}


def test_trades_are_anchored_on_the_balance_history(tmp_path):
    t = real_layout(tmp_path)
    old, yen, gold, still_open = (t.iloc[i] for i in range(4))

    # Closed before the order history begins: counted, but with no entry time.
    assert pd.isna(old["entry_time"]) and old["pnl"] == 10000 and old["entry_fills"] == 0

    # Scaled in with two market orders; bracket orders give the stop and target.
    assert yen["instrument"] == "GBPJPY" and yen["direction"] == "buy" and yen["entry_fills"] == 2
    assert yen["entry_time"] == pd.Timestamp("2025-06-03 12:00:01", tz="UTC")  # 08:00:01 New York
    assert (yen["stop"], yen["target"], yen["exit_reason"]) == (199.0, 206.0, "stop")
    assert yen["planned_rr"] == pytest.approx(5.8 / 1.2) and yen["r"] == pytest.approx(-1.21 / 1.2)
    assert yen["risk_pct"] == pytest.approx(100 * 1.2 * 300 * 0.0069 / 100000)

    # Entered on a stop order, added later, stop moved to break-even: the activity log
    # still knows the stop the trade started with.
    assert gold["direction"] == "sell" and gold["entry"] == 2020.0 and gold["entry_type"] == "stop order"
    assert (gold["stop"], gold["stop_final"], bool(gold["stop_trailed"])) == (2062.0, 2021.0, True)
    assert gold["exit_reason"] == "target" and gold["r"] == pytest.approx(119.8 / 42)

    # Filled after the last close on the symbol: a position that is still open.
    assert still_open["exit_reason"] == "open" and still_open["direction"] == "sell" and still_open["entry"] == 2050.0


def test_a_moved_stop_is_not_mistaken_for_the_original_one(tmp_path):
    gold = real_layout(tmp_path, with_activity=False).iloc[2]
    # Without the activity log only the final stop (2021, above the 2020 average entry but
    # below the 2040 first fill) is visible. It must not be used to measure risk.
    assert pd.isna(gold["stop"]) and pd.isna(gold["r"]) and gold["stop_final"] == 2021.0


# --- the Trade history export: one entry row and one exit row per trade ---------------------

TRADE_HISTORY = """Symbol,Trade number,Type,Date and time,Order ID,Signal,Price,Size (qty),Size (value),Net PnL USD,Return %,Commission USD,Cumulative PnL USD,Cumulative PnL %
COMEX_MINI:MGC1!,1,Exit long,"May 20, 2025, 12:00",91,91,2100,100,200000,10000,5,0,10000,10
COMEX_MINI:MGC1!,1,Entry long,"May 19, 2025, 03:30",90,90,2000,100,200000,10000,5,0,10000,10
FX:GBPJPY,2,Exit long,"Jun 04, 2025, 02:00",4,4,198.99,300,60060,-2.5,-0.6,0,9997.5,10
FX:GBPJPY,2,Entry long,"Jun 03, 2025, 08:00",1,1,200.2,300,60060,-2.5,-0.6,0,9997.5,10
FX:XAUUSD,3,Exit short,"Jun 13, 2025, 15:00",7,7,1900.2,20,40400,2396,5.9,0,12393.5,12.39
FX:XAUUSD,3,Entry short,"Jun 10, 2025, 09:00",5,5,2020,20,40400,2396,5.9,0,12393.5,12.39
FX:XAUUSD,4,Exit short,Open,,Open,—,10,20500,0,,0,12393.5,12.39
FX:XAUUSD,4,Entry short,"Jun 20, 2025, 10:00",9,9,2050,10,20500,0,,0,12393.5,12.39
"""


def test_trade_history_gives_every_trade_and_the_other_exports_add_the_stops(tmp_path):
    (tmp_path / "trade-history.csv").write_text(TRADE_HISTORY)
    alone = trades.import_files([tmp_path], tz="America/New_York")
    assert list(alone["instrument"]) == ["XAUUSD", "GBPJPY", "XAUUSD", "XAUUSD"]  # MGC1! is gold
    assert list(alone["exit_reason"]) == ["unknown", "unknown", "unknown", "open"]
    assert alone["entry_time"].notna().all() and alone["stop"].isna().all()
    assert alone.iloc[0]["entry_time"] == pd.Timestamp("2025-05-19 07:30", tz="UTC")
    assert list(alone["balance_before"].round()) == [100000, 110000, 109998, 112394]

    (tmp_path / "order-history.csv").write_text(ORDERS)
    (tmp_path / "activity-log.csv").write_text(ACTIVITY)
    full = trades.import_files([tmp_path], tz="America/New_York")
    old, yen, gold, still_open = (full.iloc[i] for i in range(4))
    assert pd.isna(old["stop"]) and old["pnl"] == 10000  # before the order history begins
    assert (yen["stop"], yen["target"], yen["exit_reason"]) == (199.0, 206.0, "stop")
    assert yen["entry_time"] == pd.Timestamp("2025-06-03 12:00:01", tz="UTC")  # to the second, from the order
    assert yen["risk_pct"] == pytest.approx(100 * 2.5 * (1.2 / 1.21) / 109997.5, rel=1e-3)
    assert (gold["entry_type"], gold["stop"], gold["stop_final"], gold["exit_reason"]) == ("stop order", 2062.0, 2021.0, "target")
    assert still_open["exit_reason"] == "open" and pd.isna(still_open["pnl"])


FILLS = """trade_id,order_id,time,symbol,side,quantity,price,realized_pl
1,10,2026-01-05T09:00:00Z,OANDA:XAUUSD,buy,5,2000,-250
2,11,2026-01-06T10:00:00Z,OANDA:XAUUSD,sell,10,2010,0
3,12,2026-01-06T10:00:05Z,OANDA:XAUUSD,sell,10,2012,0
4,13,2026-01-07T15:00:00Z,OANDA:XAUUSD,buy,20,2001,200
5,14,2026-01-08T08:00:00Z,OANDA:XAUUSD,buy,3,2005,0
"""


def test_fill_list_from_the_tradingview_connection_becomes_round_trips(tmp_path):
    f = tmp_path / "paper_executions.csv"
    f.write_text(FILLS)
    assert trades.kind_of(f) == "executions"
    t = trades.import_files([f])
    # the first fill closed a position opened before the list began, so it is not a trade
    assert list(t.direction) == ["sell", "buy"]
    short, still_open = t.iloc[0], t.iloc[1]
    assert short.entry == 2011 and short.exit == 2001 and short.points == 10 and short.qty == 20
    assert short.entry_time == pd.Timestamp("2026-01-06T10:00Z") and short.exit_time == pd.Timestamp("2026-01-07T15:00Z")
    assert pd.isna(short.stop) and pd.isna(short.r)  # a fill list carries no stop orders
    assert still_open.exit_reason == "open"


def test_merging_counts_every_trade_once_and_closes_the_one_that_was_open(tmp_path):
    f = tmp_path / "paper_executions.csv"
    f.write_text(FILLS)
    new = trades.import_files([f])
    old = new.copy()
    old.loc[0, ["exit_time", "exit", "exit_reason"]] = [pd.NaT, float("nan"), "open"]  # the export saw it still open
    old.loc[0, "stop"] = 2030.0
    old = old.iloc[:1]
    merged = trades.merge_trades(old, new)
    assert len(merged) == 2  # the short once, plus the later buy
    assert merged.iloc[0].exit == 2001 and merged.iloc[0].exit_reason != "open"  # now closed
    again = trades.merge_trades(merged, new)
    assert len(again) == 2 and again.iloc[0].exit == 2001
    kept = trades.merge_trades(old.assign(exit_time=pd.Timestamp("2026-01-07T15:00Z"), exit=2001.0), new)
    assert kept.iloc[0].stop == 2030.0  # a closed trade from an export keeps its stop
