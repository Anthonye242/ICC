import json
from types import SimpleNamespace

import pandas as pd
import pytest

from icc import cli, orders

T = pd.Timestamp("2026-01-05T10:00Z")
BUY = {"time": T, "symbol": "XAUUSD", "type": "entry", "direction": "buy", "entry": 4000.0, "stop": 3920.0,
       "target": 4432.0, "rr": 5.4}


def res(*events):
    return SimpleNamespace(symbol="XAUUSD", events=list(events))


def test_only_entries_from_the_last_hour_or_so_are_actionable():
    exit_ = {**BUY, "type": "exit"}
    assert orders.pending("4h", [res(BUY, exit_)], T + pd.Timedelta(minutes=6))[0]["symbol"] == "FXPRO:XAUUSD"
    assert orders.pending("4h", [res(BUY)], T + pd.Timedelta(minutes=71)) == []   # too old: not chased
    assert orders.pending("4h", [res(BUY)], T - pd.Timedelta(minutes=1)) == []


def test_stop_and_target_keep_their_proportion_on_a_feed_with_different_prices():
    (p,) = orders.pending("4h", [res(BUY)], T + pd.Timedelta(minutes=6))
    t = orders.ticket(p, price=3900.0)  # the paper feed trades 2.5% below the agent's candles
    assert (t["stop_loss"], t["take_profit"]) == (3822.0, 4321.2)  # 2% below, 10.8% above
    assert t["quantity"] == 12 and t["risk_usd"] == 936.0           # 1000 / (78 + 1.95) a unit, rounded down
    assert t["risk_usd_worst"] == pytest.approx(959.4)              # if the fill lands the allowance worse
    assert t["side"] == "buy" and t["type"] == "market"


def test_sells_yen_pairs_and_crypto_are_sized_in_their_own_units():
    sell = {**BUY, "symbol": "GBPJPY", "direction": "sell", "entry": 200.0, "stop": 201.0, "target": 194.6}
    (p,) = orders.pending("daily", [SimpleNamespace(symbol="GBPJPY", events=[sell])], T)
    t = orders.ticket(p, price=200.0, kind="fx", usd_per_point=1 / 150)
    assert (t["stop_loss"], t["take_profit"], t["quantity"]) == (201.0, 194.6, 136363)  # 1.1 yen a unit
    btc = orders.ticket({**p, "side": "buy", "stop_ratio": 0.97, "target_ratio": 1.1}, 100000.0, kind="crypto")
    assert btc["quantity"] == 0.31 and btc["risk_usd"] == pytest.approx(930.0)


def test_a_ticket_that_makes_no_sense_is_skipped_not_sent():
    (p,) = orders.pending("4h", [res(BUY)], T)
    assert "skip" in orders.ticket({**p, "stop_ratio": 1.01}, 3900.0)
    assert "skip" in orders.ticket(p, 3900.0, risk_usd=10.0)  # less than one unit


def test_the_command_prints_tickets_and_places_nothing(monkeypatch, capsys):
    monkeypatch.setattr(cli, "_run_all", lambda symbols, cfg, refresh, label="": [res(BUY)])
    cli.main(["orders", "--offline", "--reads", "4h", "--now", "2026-01-05T10:06", "--price", "XAUUSD=3900"])
    (t,) = json.loads(capsys.readouterr().out)["entries"]
    assert (t["read"], t["quantity"], t["stop_loss"]) == ("4h", 12, 3822.0)
    cli.main(["orders", "--offline", "--reads", "4h", "--now", "2026-01-05T10:06"])
    assert "quantity" not in json.loads(capsys.readouterr().out)["entries"][0]  # no price yet: no ticket


def test_an_entry_the_engine_skipped_for_its_own_open_trade_is_still_offered():
    # The engine's ledger can be in a trade the paper account never had (opened before the
    # account existed, or in an hour nobody was placing orders). The account decides.
    blocked = {**BUY, "type": "skipped", "reason": "already in a trade on this symbol"}
    too_close = {**BUY, "type": "skipped", "reason": "reward:risk 0.80 is below 1.5"}
    (p,) = orders.pending("4h", [res(blocked, too_close)], T + pd.Timedelta(minutes=6))
    assert p["engine_in_trade"] is True and p["side"] == "buy"
    assert orders.ticket(p, price=3900.0)["quantity"] == 12
    (plain,) = orders.pending("4h", [res(BUY)], T + pd.Timedelta(minutes=6))
    assert "engine_in_trade" not in plain


def test_the_engine_reports_the_plan_it_skipped_while_in_a_trade():
    from icc import engine
    assert engine._reject({"risk": 1.0, "rr": 9.0, "session": "London", "setup_trend": 1}, 1, {"d": 1},
                          SimpleNamespace(trend=1), engine.Config()) == engine.IN_TRADE


def test_a_tight_stop_is_sized_for_a_fill_that_lands_worse_than_quoted():
    # The real case: a EURUSD sell sized on 1.06769 with its stop 5 pips away filled at 1.06746.
    sell = {**BUY, "symbol": "EURUSD", "direction": "sell", "entry": 1.06769, "stop": 1.06823, "target": 1.06477}
    (p,) = orders.pending("4h", [SimpleNamespace(symbol="EURUSD", events=[sell])], T)
    t = orders.ticket(p, price=1.06769, risk_usd=500.0)
    assert t["quantity"] == 465616                      # about half of 500 / the bare stop distance
    assert t["risk_usd_worst"] <= 500.0 and t["risk_usd"] < 260.0
    assert t["quantity"] * (t["stop_loss"] - 1.06746) < 500.0  # the fill that happened stays inside the plan


def test_a_stop_inside_the_fill_allowance_is_skipped():
    sell = {**BUY, "symbol": "EURUSD", "direction": "sell", "entry": 1.0700, "stop": 1.0704, "target": 1.0650}
    (p,) = orders.pending("4h", [SimpleNamespace(symbol="EURUSD", events=[sell])], T)
    assert "fill" in orders.ticket(p, price=1.0700)["skip"]          # 4 pips away, allowance 5.35
    wide = orders.ticket({**p, "stop_ratio": 1.003}, price=1.0700)   # 32 pips: barely changed
    assert wide["quantity"] == int(1000 / (0.00321 + 0.000535))
