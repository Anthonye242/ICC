import numpy as np
import pandas as pd

from icc import news, validate


def _trades(rows):
    t = pd.DataFrame(rows, columns=["combo", "time", "r"])
    t["time"] = pd.to_datetime(t["time"], utc=True)
    t["exit_time"] = t["time"] + pd.Timedelta(hours=5)
    t["symbol"], t["risk"], t["r_net"] = "XAUUSD", 1.0, t["r"]
    return t


def test_walk_forward_trades_the_unseen_window_with_the_combo_that_won_training():
    rows = []
    for day in range(0, 40):
        when = pd.Timestamp("2025-01-01") + pd.Timedelta(days=day)
        rows += [(0, when, 1.0 if day < 20 else -1.0), (1, when, -0.5 if day < 20 else 2.0)]
    folds, oos = validate.walk_forward(_trades(rows), profile_id=1, train_days=20, test_days=20, min_train_trades=5)
    assert folds.iloc[0]["picked"] == 0  # combo 0 won the first 20 days
    assert (oos["combo"] == 0).all() and oos["r"].eq(-1.0).all()  # and then lost on the days it had not seen


def test_walk_forward_ignores_trades_still_open_at_the_end_of_training():
    t = _trades([(0, "2025-01-01T00:00", 1.0)] * 10 + [(1, "2025-01-20T23:00", 50.0)] + [(1, "2025-01-02T00:00", 0.0)] * 10 + [(0, "2025-01-25T00:00", 0.0)])
    folds, _ = validate.walk_forward(t, profile_id=0, train_days=20, test_days=10, min_train_trades=5)
    assert folds.iloc[0]["picked"] == 0  # combo 1's big winner closed after training ended


def test_costs_are_bigger_for_tighter_stops():
    t = pd.DataFrame({"symbol": ["XAUUSD", "XAUUSD"], "risk": [3.0, 0.3], "r": [1.0, 1.0]})
    out = validate.with_costs(t)
    assert np.allclose(out["cost_r"], [0.1, 1.0]) and np.allclose(out["r_net"], [0.9, 0.0])


def test_bootstrap_range_contains_the_mean():
    b = validate.bootstrap(pd.Series([1.0, -1.0, 2.0, -1.0, 0.5] * 20))
    assert b["low"] < 0.3 < b["high"] and 0 < b["p_above_zero"] <= 1


def test_profile_settings_are_in_the_search_grid():
    from icc.config import Config
    assert validate.profile_combo(Config.load()) in validate.combos()


def test_news_window_and_held_through():
    ev = pd.DataFrame({"country": ["US", "GB"], "time": pd.to_datetime(["2025-01-10T13:30Z", "2025-01-10T12:00Z"])})
    t = pd.Series(pd.to_datetime(["2025-01-10T12:00Z", "2025-01-10T14:00Z", "2025-01-10T16:00Z"]).as_unit("us"))
    gold = pd.Series(["XAUUSD"] * 3)
    assert news.near_news(gold, t, ev, pd.Timedelta(hours=2), pd.Timedelta(hours=1)).tolist() == [True, True, False]
    assert news.held_through_news(gold, t, t + pd.Timedelta(hours=2), ev).tolist() == [True, False, False]
    # a UK release does not count for gold
    assert not news.near_news(pd.Series(["XAUUSD"]), pd.Series(pd.to_datetime(["2025-01-10T11:00Z"])), ev,
                              pd.Timedelta(hours=0), pd.Timedelta(hours=0)).iloc[0]


def test_astra_options_are_off_unless_asked_for():
    from experiments.astra import VARIANTS
    from icc.config import Config

    # None of the tested options was adopted, so neither the defaults nor the profile use them.
    assert VARIANTS["Profile"] == {}
    for cfg in (Config(), Config.load("profile.json")):
        assert cfg.bias_filter == "off"
        assert not any((cfg.require_depth, cfg.confirm_pullback, cfg.london_ny_only, cfg.breakeven_at_extreme))


def test_astra_bootstrap_pairs_the_same_months_across_strategies():
    from experiments.astra import monthly_difference

    profile = _trades([(0, "2026-02-10", -1), (0, "2026-03-15", 5), (0, "2026-03-16", -1)])
    candidate = profile.assign(r_net=profile.r_net + 0.5)
    assert np.allclose(monthly_difference(profile, candidate), [0.5, 0.5])
