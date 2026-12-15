import pandas as pd

from icc import cli, notify, report
from icc.config import Config
from tests.helpers import random_walk


def test_daily_read_has_its_own_settings_and_ledger():
    four, daily = cli.READS["4h"], cli.READS["daily"]
    assert Config.load(four[0]).setup_tf == "4H" and Config.load(daily[0]).setup_tf == "1D"
    assert Config.load(daily[0]).entry_tf == "1H"
    assert four[1] != daily[1]  # separate paper ledgers
    assert four[2] == "" and daily[2]  # only the second read is labelled


def test_second_read_alerts_separately_and_says_which_read_it_is():
    e = {"symbol": "XAUUSD", "type": "exit", "direction": "buy", "reason": "stop", "r": -1.0,
         "time": pd.Timestamp("2026-01-05T10:00Z")}
    labelled = {**e, "read": "Daily setup"}
    # the first read's text and alert key are exactly what they were before reads existed
    assert notify.event_key(e) == "XAUUSD|exit|2026-01-05T10:00:00+00:00"
    assert notify.event_key(labelled) != notify.event_key(e)
    assert report.describe_event(labelled) == "[Daily setup] " + report.describe_event(e)


def test_scan_labels_only_the_daily_read(monkeypatch, capsys):
    monkeypatch.setattr(cli, "get_candles", lambda inst, tf, refresh=True: random_walk())
    assert cli.main(["scan", "BTCUSD", "--offline", "--all", "--hours", "1000000"]) == 0
    plain = capsys.readouterr().out
    assert "Indication" in plain and "Daily setup" not in plain
    assert cli.main(["scan", "BTCUSD", "--offline", "--all", "--hours", "1000000", "--read", "daily"]) == 0
    daily = capsys.readouterr().out
    assert daily.startswith("Daily setup: ICC read on the 1D chart, entries on the 1H")
    assert "[Daily setup] Indication" in daily
