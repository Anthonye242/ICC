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
