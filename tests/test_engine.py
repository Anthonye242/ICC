from dataclasses import replace

import pandas as pd
import pytest

from icc import engine
from icc.config import Config
from tests.helpers import TEST_INST, TEXTBOOK_BUY, bars_from_closes, path, random_walk

CFG = Config(setup_swing=1, entry_swing=1, bias_swing=1)


def run(df, cfg=CFG):
    return engine.run(df, TEST_INST, cfg, now=df.index[-1] + pd.Timedelta(hours=1))


def test_textbook_buy_is_entered_after_the_correction_not_on_the_indication():
    res = run(bars_from_closes(path(TEXTBOOK_BUY)))
    kinds = [e["type"] for e in res.events]
    assert kinds.index("indication") < kinds.index("correction") < kinds.index("entry")
    (trade,) = res.trades
    assert trade["direction"] == "buy"
    assert trade["indication_level"] == pytest.approx(105.1)  # the broken swing high (close 105 + wick)
    assert trade["target"] == pytest.approx(112.1)  # the indication extreme
    assert 105.1 < trade["entry"] < 112.1  # back above the level, with room left to the target
    assert trade["entry"] > 106.6  # and above the correction's lower high
    assert trade["stop"] < 103.4  # below the correction low
    assert trade["time"] > pd.Timestamp("2024-01-06 12:00", tz="UTC")  # after the 132h correction low
    assert trade["exit_reason"] == "target" and trade["r"] == pytest.approx(trade["rr"])


def test_sell_setup_is_the_mirror_image():
    buy = run(bars_from_closes(path(TEXTBOOK_BUY))).trades[0]
    sell = run(bars_from_closes(220 - path(TEXTBOOK_BUY))).trades[0]
    assert sell["direction"] == "sell" and sell["time"] == buy["time"]
    for k in ("entry", "stop", "target", "indication_level", "creator"):
        assert sell[k] == pytest.approx(220 - buy[k])
    assert sell["r"] == pytest.approx(buy["r"])


def test_setup_dies_when_price_goes_through_the_creator():
    broken = TEXTBOOK_BUY[:7] + [(132, 99.0), (150, 115), (170, 116)]  # correction falls below the 101 creator
    res = run(bars_from_closes(path(broken)))
    assert "invalid" in [e["type"] for e in res.events]
    assert not [t for t in res.trades if t["direction"] == "buy" and t["indication_level"] == pytest.approx(105.1)]


@pytest.mark.parametrize("direction", ["buy", "sell"])
def test_creator_break_invalidates_even_when_bar_extends_the_indication(direction):
    closes = path(TEXTBOOK_BUY)[:100]
    df = bars_from_closes(closes if direction == "buy" else 220 - closes)
    outside_bar = df.index[-1]
    # The last bar extends the indication and crosses the creator in the other direction.
    df.loc[outside_bar, ["high", "low"]] = [114.0, 100.8] if direction == "buy" else [119.2, 106.0]

    res = run(df)
    events = [e for e in res.events if e["direction"] == direction]
    assert [e["type"] for e in events] == ["indication", "invalid"]
    assert events[-1]["time"] == outside_bar + pd.Timedelta(hours=1)
    assert not res.state["by_direction"][direction]["primary"]


def test_low_reward_entries_are_skipped():
    res = run(bars_from_closes(path(TEXTBOOK_BUY)), Config(setup_swing=1, entry_swing=1, bias_swing=1, min_rr=5))
    assert not res.trades
    assert any(e["type"] == "skipped" and "reward:risk" in e["reason"] for e in res.events)


@pytest.mark.parametrize("break_mode", ["wick", "close"])
@pytest.mark.parametrize("trigger", ["structure", "reclaim", "either"])
def test_nothing_looks_ahead(break_mode, trigger):
    """Events found on partial history must be exactly the start of the events found on full history."""
    cfg = Config(break_mode=break_mode, trigger=trigger, min_rr=0)
    df = random_walk()
    full = run(df, cfg).events
    assert sum(e["type"] == "entry" for e in full) >= 5
    for cut in (1203, 2000, 2601):
        part = run(df.iloc[:cut], cfg).events
        horizon = df.index[cut - 1] + pd.Timedelta(hours=1)
        assert part == [e for e in full if e["time"] <= horizon]


def test_the_one_hour_read_does_not_look_ahead():
    cfg = Config.load("profile.1h.json")
    df = random_walk()
    full = run(df, cfg).events
    assert sum(e["type"] == "entry" for e in full) >= 5
    for cut in (1203, 2000, 2601):
        horizon = df.index[cut - 1] + pd.Timedelta(hours=1)
        assert run(df.iloc[:cut], cfg).events == [e for e in full if e["time"] <= horizon]


def test_trade_levels_are_consistent():
    for t in run(random_walk(seed=11), Config(min_rr=0)).trades:
        d = 1 if t["direction"] == "buy" else -1
        assert d * (t["entry"] - t["stop"]) > 0 and d * (t["target"] - t["entry"]) > 0
        assert d * (t["entry"] - t["indication_level"]) > 0  # never entered before price reclaimed the level
        assert d * (t["stop"] - t["correction_extreme"]) < 0
        if t["status"] == "closed":
            assert t["r"] == pytest.approx(-1) or t["r"] == pytest.approx(t["rr"])


def test_a_stopped_out_level_can_be_traded_again_only_when_allowed():
    # Textbook buy, but the first continuation fails just below the stop and the second one works.
    fail_then_work = TEXTBOOK_BUY[:8] + [(140, 108.5), (146, 102.5), (165, 115), (175, 116)]
    df = bars_from_closes(path(fail_then_work))
    small = dict(setup_swing=1, entry_swing=1, bias_swing=1, trigger="reclaim")  # enter on closes back above 105.1
    once = run(df, Config(**small)).trades
    again = run(df, Config(**small, reentries=1)).trades
    assert [t["exit_reason"] for t in once] == ["stop"]
    assert [(t["attempt"], t["exit_reason"]) for t in again] == [(1, "stop"), (2, "target")]
    assert again[1]["indication_level"] == again[0]["indication_level"]
    assert again[1]["stop"] < again[0]["stop"]  # the second stop sits under the deeper low


def test_structure_waits_for_the_turn_even_after_the_level_is_reclaimed():
    df = bars_from_closes(path(TEXTBOOK_BUY))
    early, = run(df, replace(CFG, trigger="either")).trades
    turn, = run(df, replace(CFG, trigger="structure")).trades
    assert early["time"] < turn["time"]
    assert early["indication_level"] < early["entry"] < 106.6 < turn["entry"]


@pytest.mark.parametrize("sell", [False, True])
def test_pullback_pivot_waits_for_the_right_hand_bars_at_the_deepest_point(sell):
    closes = path(TEXTBOOK_BUY)
    df = bars_from_closes(220 - closes if sell else closes)
    cfg = replace(CFG, trigger="either", entry_swing=4)
    # A shallower pivot at hour 118 is already confirmed. The low/high at 132 is not.
    assert run(df.iloc[:136], cfg).trades
    strict = replace(cfg, confirm_pullback=True)
    assert not run(df.iloc[:136], strict).trades
    trade, = run(df.iloc[:137], strict).trades
    assert trade["time"] == df.index[137]
    assert trade["correction_extreme"] == pytest.approx(116.6 if sell else 103.4)


@pytest.mark.parametrize("minimum", [{"min_retrace": 0.9}, {"min_pullback_atr": 10}])
def test_depth_requires_both_minimums_even_on_a_level_touch(minimum):
    df = bars_from_closes(path(TEXTBOOK_BUY))
    cfg = replace(CFG, **minimum)
    assert run(df, cfg).trades
    strict = run(df, replace(cfg, require_depth=True))
    assert not strict.trades
    assert not any(e["type"] == "correction" for e in strict.events)
    assert run(df, replace(CFG, require_depth=True)).trades


@pytest.mark.parametrize("setup_swing,bias_tf,expected", [
    (1, "1D", (-1, 0)), (2, "1D", (1, 0)), (2, "6H", (1, -1)), (2, "8H", (1, 1)),
])
def test_alignment_requires_setup_and_tolerates_an_unclear_bias(setup_swing, bias_tf, expected):
    df = bars_from_closes(path(TEXTBOOK_BUY))
    cfg = replace(CFG, setup_swing=setup_swing, bias_tf=bias_tf)
    trade, = run(df, cfg).trades
    assert (trade["setup_trend"], trade["bias_trend"]) == expected
    assert bool(run(df, replace(cfg, bias_filter="aligned")).trades) == (expected in [(1, 0), (1, 1)])


@pytest.mark.parametrize("shift,session", [(-8, "London"), (0, "New York"), (4, "Asia")])
def test_session_uses_entry_close_and_never_blocks_exits(shift, session):
    df = bars_from_closes(path(TEXTBOOK_BUY))
    df.index += pd.Timedelta(hours=shift)
    ordinary, = run(df).trades
    assert ordinary["session"] == session
    filtered = run(df, replace(CFG, london_ny_only=True))
    if session == "Asia":
        assert not filtered.trades
        assert any(e["type"] == "skipped" and "London" in e["reason"] for e in filtered.events)
    else:
        assert filtered.trades == [ordinary]


@pytest.mark.parametrize("sell", [False, True])
def test_breakeven_only_applies_after_the_extreme_bar_and_preserves_risk(sell):
    closes = path(TEXTBOOK_BUY)[:148]
    df = bars_from_closes(220 - closes if sell else closes)
    # The bar hitting the extreme also trades through entry, but misses the original stop.
    adverse = "high" if sell else "low"
    df.loc[df.index[146:148], adverse] = 114 if sell else 106
    cfg = replace(CFG, tp_mode="rr", tp_rr=5.4)
    original, = run(df, cfg).trades
    assert original["status"] == "open"
    protected = replace(cfg, breakeven_at_extreme=True)
    before, = run(df.iloc[:146], protected).trades
    assert before["stop"] == original["stop"]
    trade, = run(df, protected).trades
    assert trade["initial_stop"] == original["stop"] and trade["risk"] == original["risk"]
    assert trade["exit_time"] == df.index[147] + pd.Timedelta(hours=1)
    assert trade["exit"] == trade["entry"] and trade["r"] == 0
    # If the original stop and extreme both traded, the loss stands.
    df.loc[df.index[146], adverse] = 118 if sell else 102
    loss, = run(df, protected).trades
    assert loss["r"] == pytest.approx(-1)


@pytest.mark.parametrize("cfg", [
    Config(trigger="structure", confirm_pullback=True, min_rr=0),
    Config(trigger="either", bias_filter="aligned", require_depth=True, london_ny_only=True,
           tp_mode="rr", tp_rr=5.4, breakeven_at_extreme=True, min_rr=0),
    # the Daily read: setup on the 1D, entries on the 1H
    Config(setup_tf="1D", setup_swing=2, entry_swing=2, trigger="structure", min_retrace=0.25, min_rr=0),
])
def test_optional_rules_do_not_revise_earlier_events(cfg):
    df = random_walk()
    full = run(df, cfg).events
    assert sum(e["type"] == "entry" for e in full) >= 5
    for cut in (1203, 2000, 2601):
        assert run(df.iloc[:cut], cfg).events == [e for e in full if e["time"] <= df.index[cut]]
