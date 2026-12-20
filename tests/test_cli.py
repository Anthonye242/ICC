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


def test_an_alert_that_could_not_be_sent_is_tried_again(monkeypatch, tmp_path):
    monkeypatch.setattr(notify, "STATE", tmp_path / "alert_state.json")
    e = {"symbol": "XAUUSD", "type": "exit", "direction": "buy", "reason": "stop", "r": -1.0,
         "time": pd.Timestamp("2026-01-05T10:00Z")}
    assert notify.unseen([e]) == [e]
    assert notify.unseen([e]) == [e]  # looking does not mark it: a failed send is not lost
    notify.mark_sent([e])
    assert notify.unseen([e]) == []


def test_a_failing_channel_does_not_stop_the_other(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "t")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "1")
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "https://discord.invalid/hook")

    class Ok:
        def read(self):
            return b""

    def fake(req, timeout=0):
        if "telegram" in req.full_url:
            raise OSError("down")
        return Ok()

    monkeypatch.setattr(notify.urllib.request, "urlopen", fake)
    assert notify.send("hello") == ["discord"]


def test_heads_up_adds_the_start_of_the_pullback_to_what_is_listed(monkeypatch, capsys):
    monkeypatch.setattr(cli, "get_candles", lambda inst, tf, refresh=True: random_walk())
    cli.main(["scan", "BTCUSD", "--offline", "--hours", "1000000"])
    assert "Correction " not in capsys.readouterr().out
    cli.main(["scan", "BTCUSD", "--offline", "--heads-up", "--hours", "1000000"])
    out = capsys.readouterr().out
    assert "Correction " in out and "Indication " not in out


def test_one_hour_read_is_a_labelled_heads_up_measured_against_the_4h_trend():
    profile, ledger, label = cli.READS["1h"]
    cfg = Config.load(profile)
    assert (cfg.setup_tf, cfg.entry_tf, cfg.bias_tf, label) == ("1H", "1H", "4H", "1H setup")
    assert not ledger.exists()  # recorded, not paper-traded
    e = {"symbol": "XAUUSD", "type": "entry", "direction": "sell", "time": pd.Timestamp("2026-01-05T10:00Z"),
         "entry": 100.0, "stop": 102.0, "target": 95.0, "target2": None, "rr": 2.5, "indication_level": 101.0,
         "correction_extreme": 101.8, "session": "London", "bias_trend": 1, "setup_trend": -1, "entry_trend": -1}
    text = report.describe_event({**e, "read": label, "bias_tf": "4H"})
    assert text.startswith("[1H setup] ICC ENTRY") and "4H trend up" in text and "daily trend" not in text
    assert text.endswith("against the 4H uptrend: a pullback move, smaller and faster")
    with_trend = report.describe_event({**e, "bias_trend": -1, "read": label, "bias_tf": "4H"})
    assert with_trend.endswith("with the 4H downtrend: the pullback looks finished")
    assert "daily trend up" in report.describe_event(e)  # the first read's wording is unchanged
