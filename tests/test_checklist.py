import pandas as pd

from icc import checklist, cli, report
from tests.helpers import random_walk

NY_10AM = pd.Timestamp("2026-01-06 15:00", tz="UTC")   # 10:00 New York, New York session
NY_9PM = pd.Timestamp("2026-01-07 02:00", tz="UTC")    # 21:00 New York, evening
NY_7PM = pd.Timestamp("2026-01-07 00:00", tz="UTC")    # 19:00 New York, inside the weakest window


def state(symbol="XAUUSD", trend_1h=-1, price=95.0, setup=None):
    return {"symbol": symbol, "last_bar": NY_10AM, "price": price,
            "trend": {"1D": -1, "4H": -1, "1H": trend_1h},
            "by_direction": {"sell": setup, "buy": None}}


SELL_SETUP = {"phase": "correction", "indication_level": 98.0, "indication_extreme": 90.0, "creator": 110.0,
              "correction_extreme": 101.0}


def test_all_three_checks_pass_and_position_is_measured_from_the_creator():
    c = checklist.checks(state(setup=SELL_SETUP), "sell", "1H")
    assert (c["market_ok"], c["turned_ok"], c["hours_ok"], c["passed"]) == (True, True, True, 3)
    assert c["position"] == (110 - 95) / (110 - 90)  # 75% of the way to the extreme
    assert "near the extreme" in checklist.describe(c, "4H")


def test_each_check_can_fail_on_its_own():
    assert not checklist.checks(state(symbol="NAS100"), "sell", "1H")["market_ok"]
    assert not checklist.checks(state(trend_1h=1), "sell", "1H")["turned_ok"]
    late = checklist.checks(state(), "sell", "1H", when=NY_9PM)
    assert not late["hours_ok"] and late["session"] == "Asia" and late["passed"] == 2


def test_the_weakest_evening_hours_are_named_without_changing_the_score():
    c = checklist.checks(state(), "sell", "1H", when=NY_7PM)
    assert c["evening"] and not c["hours_ok"] and c["passed"] == 2
    assert "6-9pm New York (your weakest hours)" in checklist.one_line(c)
    assert "[NOTE] 6pm to 9pm New York" in checklist.describe(c, "4H")
    for other in (NY_10AM, NY_9PM):  # the window runs from 6pm up to, not including, 9pm
        c = checklist.checks(state(), "sell", "1H", when=other)
        assert not c["evening"] and "6pm to 9pm" not in checklist.describe(c, "4H")
    e = {"symbol": "XAUUSD", "direction": "sell", "time": NY_7PM, "session": "Asia", "entry_trend": -1}
    assert "6-9pm New York (your weakest hours)" in checklist.one_line(checklist.entry_checks(e))


def test_timing_says_whether_the_setup_is_in_its_pullback_or_already_triggered():
    c = checklist.checks(state(setup=SELL_SETUP), "sell", "1H")
    assert c["stage"] == "pullback" and "still in its pullback" in checklist.describe(c, "4H")
    c = checklist.checks(state(setup={**SELL_SETUP, "phase": "entered"}), "sell", "1H")
    assert c["stage"] == "triggered" and "has already triggered" in checklist.describe(c, "4H")
    c = checklist.checks(state(), "sell", "1H")
    assert c["stage"] is None and "timing" not in checklist.describe(c, "4H")


def test_dead_setup_is_described_in_words():
    c = checklist.checks(state(price=112.0, setup=SELL_SETUP), "sell", "1H")
    assert c["position"] < 0
    assert "back through the creator" in checklist.describe(c, "4H")
    assert "no 4H sell setup" in checklist.describe(checklist.checks(state(), "sell", "1H"), "4H")


def test_entry_alert_carries_the_checklist():
    e = {"symbol": "GBPUSD", "type": "entry", "direction": "sell", "time": NY_10AM, "entry": 1.3, "stop": 1.31,
         "target": 1.25, "rr": 5.0, "indication_level": 1.301, "correction_extreme": 1.309,
         "session": "New York", "bias_trend": -1, "entry_trend": -1}
    assert report.describe_event(e).endswith("your checks 3/3: market ok, 1H turned your way, New York hours")
    assert "1H not turned yet" in report.describe_event({**e, "entry_trend": 1})


def test_check_command_uses_only_candles_closed_by_the_time_given(monkeypatch, capsys):
    df = random_walk()
    monkeypatch.setattr(cli, "get_candles", lambda inst, tf, refresh=True: df)
    at = df.index[1500].tz_convert("America/New_York").strftime("%Y-%m-%d %H:%M")
    assert cli.main(["check", "BTCUSD", "buy", "--offline", "--at", at]) == 0
    first = capsys.readouterr().out
    assert first.startswith("BTCUSD BUY checklist at")
    # later candles must not change the answer as of that time
    monkeypatch.setattr(cli, "get_candles", lambda inst, tf, refresh=True: df.iloc[:1500])
    assert cli.main(["check", "BTCUSD", "buy", "--offline", "--at", at]) == 0
    assert capsys.readouterr().out == first
