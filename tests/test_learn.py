import json

import numpy as np
import pandas as pd
import pytest

from icc import engine, learn
from icc.config import Config, resolve
from tests.helpers import random_walk

TRUE = dict(setup_swing=5, entry_swing=3, break_mode="close", trigger="either", min_retrace=0.15)


def trades_taken_with(cfg: Config, df: pd.DataFrame) -> pd.DataFrame:
    """A trader who takes every signal of `cfg`, an hour or two late, with a 3R target."""
    res = engine.run(df, resolve("BTCUSD"), cfg, now=df.index[-1] + pd.Timedelta(hours=1))
    rng = np.random.default_rng(0)
    rows = []
    for e in res.events:
        if e["type"] not in ("entry", "skipped") or e["time"] < df.index[0] + pd.Timedelta(days=45):
            continue
        d = 1 if e["direction"] == "buy" else -1
        won = rng.random() < 0.5
        rows.append({
            "symbol": "BITSTAMP:BTCUSD", "instrument": "BTCUSD", "direction": e["direction"], "qty": 1,
            "entry_time": e["time"] + pd.Timedelta(hours=int(rng.integers(0, 3))), "entry": e["entry"],
            "exit_time": e["time"] + pd.Timedelta(hours=30), "exit": e["entry"] + d * e["risk"] * (3 if won else -1),
            "stop": e["stop"], "target": e["entry"] + d * 3 * e["risk"], "exit_reason": "target" if won else "stop",
            "planned_rr": 3.0, "r": 3.0 if won else -1.0, "points": d * e["risk"] * (3 if won else -1),
        })
    return pd.DataFrame(rows)


def test_learning_recovers_the_rules_behind_a_set_of_trades(tmp_path):
    df = random_walk(n=4000, seed=3)
    mine = trades_taken_with(Config(min_rr=0, **TRUE), df)
    assert len(mine) >= 15

    out = learn.learn(mine, candles={"BTCUSD": df}, out_dir=tmp_path)

    best = out["table"].iloc[0]
    assert best.recall == 1.0 and best.precision == 1.0
    assert {k: getattr(out["config"], k) for k in TRUE} == TRUE
    assert out["table"].iloc[-1].score < 0.8  # and it can tell a bad fit from a good one

    # Habits read off the trades themselves: stops at the correction low, targets at 3R.
    assert out["config"].stop_mode == "correction"
    assert (out["config"].tp_mode, out["config"].tp_rr) == ("rr", 3.0)
    assert out["context"]["setup_same_direction"].mean() > 0.9

    saved = json.loads((tmp_path / "profile.json").read_text())
    assert Config.from_dict(saved["config"]) == out["config"]
    assert "matched" in (tmp_path / "reports" / "learn_report.md").read_text()


def test_a_handful_of_trades_does_not_change_the_settings(tmp_path):
    df = random_walk(n=2500, seed=3)
    mine = trades_taken_with(Config(min_rr=0, **TRUE), df).head(4)
    out = learn.learn(mine, candles={"BTCUSD": df}, out_dir=tmp_path)
    assert not out["applied"] and not (tmp_path / "profile.json").exists()
    assert "too few to tune on" in (tmp_path / "reports" / "learn_report.md").read_text()


def test_learning_can_be_limited_to_trades_that_were_held(tmp_path):
    df = random_walk(n=2500, seed=3)
    mine = trades_taken_with(Config(min_rr=0, **TRUE), df)  # every trade here is held 28 to 30 hours
    quick = mine.index[::2]
    mine.loc[quick, "exit_time"] = mine.loc[quick, "entry_time"] + pd.Timedelta(hours=2)

    out = learn.learn(mine, candles={"BTCUSD": df}, out_dir=tmp_path, min_hold_hours=12, force=True)
    assert out["trades"] == len(mine) - len(quick)
    assert any("shorter trades were left out" in n for n in out["notes"])
    assert json.loads((tmp_path / "profile.json").read_text())["learned_from"]["min_hold_hours"] == 12

    with pytest.raises(ValueError, match="held for 100 hours"):
        learn.learn(mine, candles={"BTCUSD": df}, out_dir=tmp_path, min_hold_hours=100)
