import pandas as pd

from icc import review
from icc.config import Config


def scored(n, passed, result, hold_h=20.0, day="2026-01-05", with_trend=True, move24=0.5, evening=False,
           stage="pullback"):
    return pd.DataFrame({
        "market_ok": True, "hours_ok": passed >= 2, "turned_ok": passed >= 3, "passed": passed,
        "instrument": "XAUUSD", "day": pd.Timestamp(day).date(), "with_trend": with_trend, "hold_h": hold_h,
        "won": result > 0, "result": result, "move24": move24, "evening": evening, "stage": stage}, index=range(n))


def test_no_verdict_on_the_checks_until_both_groups_are_big_enough():
    few = pd.concat([scored(3, 3, 1.0), scored(20, 1, -0.5)], ignore_index=True)
    assert "verdict: none yet" in review.report(few, Config())
    enough = pd.concat([scored(15, 3, 1.0), scored(15, 1, -0.5), scored(12, 2, 0.2)], ignore_index=True)
    text = review.report(enough, Config())
    assert "3 of 3 did better than 1 or none (+1.50 per trade)" in text
    assert "too few to tell" not in text
    flipped = pd.concat([scored(15, 3, -1.0), scored(15, 1, 0.5)], ignore_index=True)
    assert "did no better" in review.report(flipped, Config())


def test_busy_days_and_short_holds_are_counted_separately():
    R = pd.concat([scored(4, 2, -1.0, hold_h=1.0, day="2026-01-06"),   # four quick trades in one day
                   scored(2, 3, 2.0, hold_h=30.0, day="2026-01-07")], ignore_index=True)
    text = review.report(R, Config())
    assert "Busy days (3 or more trades on one market in a New York day): 1" in text
    line = lambda name: next(l for l in text.splitlines() if l.strip().startswith(name))
    assert "4 trades" in line("trades on busy days") and "2 trades" in line("all other trades")
    assert "4 trades" in line("under 4 hours") and "2 trades" in line("12 hours or longer")
    assert review.report(R.iloc[:0], Config()) == "No closed trades to review."


def test_the_two_notes_are_counted_so_new_trades_can_confirm_or_drop_them():
    R = pd.concat([scored(5, 2, -1.0, evening=True, stage="triggered"), scored(3, 3, 1.0, stage="pullback"),
                   scored(2, 3, 0.5, stage="none")], ignore_index=True)
    text = review.report(R, Config())
    line = lambda name: next(l for l in text.splitlines() if l.strip().startswith(name))
    assert "5 trades" in line("6pm to 9pm New York entries") and "5 trades" in line("all other hours")
    assert "3 trades" in line("4H setup still in its pullback")
    assert "5 trades" in line("4H continuation already triggered")
    assert "2 trades" in line("no live 4H setup your way")
