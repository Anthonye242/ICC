"""The owner's pre-trade checklist.

Built from a review of the owner's own trades (December 2026). The numbers behind it stay in
the private reports/ folder; `python -m experiments.checklist_review` recomputes them from a
fresh export, so the checks can be dropped if new trades stop supporting them.

1. Market: not one of the markets the owner's record says to leave alone. Clearly supported.
2. Hours: London or New York (03:00 to 17:00 New York time), not evening or overnight.
   Clearly supported.
3. 1H turned your way: the latest 1H swing break, on candles closed before the entry, is in
   the trade's direction. This is Sci's continuation rule ("the lower timeframe turns"). On the
   owner's record so far it makes only a small difference that could be luck.

Also reported, without a pass or fail:
- where price sits between the setup's creator and its indication extreme;
- 6pm to 9pm New York, the weakest three hours inside the evening on the owner's record;
- timing: whether the setup is still in its pullback or its continuation has already
  triggered. The owner's record favours entries taken during the pullback.
The last two were found by slicing the same trades many ways (December 2026), so they are
notes to watch, not checks: `python -m icc review --since <date>` counts them on new trades.
"""
from __future__ import annotations

import pandas as pd

from .engine import session_of

AVOID_MARKETS = ("NAS100", "USOIL")
GOOD_SESSIONS = ("London", "New York")
WEAK_HOURS = (18, 21)  # New York clock: from 6pm up to 9pm
PULLBACK, TRIGGERED = "pullback", "triggered"
_SIGN = {"buy": 1, "sell": -1}


def weak_hours(when: pd.Timestamp) -> bool:
    return WEAK_HOURS[0] <= when.tz_convert("America/New_York").hour < WEAK_HOURS[1]


def checks(state: dict, direction: str, entry_tf: str, when: pd.Timestamp | None = None) -> dict:
    """The three checks for a trade in `direction`, from an engine state, at time `when`."""
    d = _SIGN[direction]
    when = when if when is not None else state["last_bar"]
    session = session_of(when)
    out = {
        "symbol": state["symbol"], "direction": direction, "time": when, "session": session,
        "market_ok": state["symbol"] not in AVOID_MARKETS,
        "turned_ok": state["trend"].get(entry_tf) == d,
        "hours_ok": session in GOOD_SESSIONS,
        "evening": weak_hours(when), "stage": None,
        "position": None, "setup": None,
    }
    out["passed"] = sum(out[k] for k in ("market_ok", "turned_ok", "hours_ok"))
    s = state["by_direction"].get(direction)
    if s and s["phase"] in ("indication", "correction", "entered"):
        out["setup"] = s
        out["stage"] = TRIGGERED if s["phase"] == "entered" else PULLBACK
        leg = d * (s["indication_extreme"] - s["creator"])
        if leg > 0:
            out["position"] = d * (state["price"] - s["creator"]) / leg
    return out


def entry_checks(e: dict) -> dict:
    """The same checks for an entry event: everything needed is in the event itself."""
    d = _SIGN[e["direction"]]
    out = {"market_ok": e["symbol"] not in AVOID_MARKETS, "turned_ok": e.get("entry_trend") == d,
           "hours_ok": e.get("session") in GOOD_SESSIONS, "session": e.get("session"),
           "evening": weak_hours(e["time"])}
    out["passed"] = sum(out[k] for k in ("market_ok", "turned_ok", "hours_ok"))
    return out


def one_line(c: dict) -> str:
    """'checks 2/3: market ok, 1H not turned, London hours'"""
    parts = [
        "market ok" if c["market_ok"] else "market you do badly on",
        "1H turned your way" if c["turned_ok"] else "1H not turned yet",
        f"{c['session']} hours" if c["hours_ok"]
        else "6-9pm New York (your weakest hours)" if c.get("evening")
        else f"{c['session']} hours (evening/overnight)",
    ]
    return f"checks {c['passed']}/3: " + ", ".join(parts)


def describe(c: dict, setup_tf: str) -> str:
    when = c["time"].tz_convert("America/New_York")
    mark = {True: "PASS", False: "FAIL"}
    lines = [
        f"{c['symbol']} {c['direction'].upper()} checklist at {when:%a %d %b %I:%M %p} New York: {c['passed']} of 3 passed",
        f"  [{mark[c['market_ok']]}] market: " + ("not one of " if c["market_ok"] else "one of ")
        + f"{', '.join(AVOID_MARKETS)}, where your record says stand aside",
        f"  [{mark[c['turned_ok']]}] 1H " + ("has turned your way (latest 1H swing break agrees)" if c["turned_ok"]
                                         else "has not turned your way yet: Sci waits for the 1H to break your way")
        + " (rulebook rule; small effect on your record so far)",
        f"  [{mark[c['hours_ok']]}] hours: {c['session']}"
        + ("" if c["hours_ok"] else " (evening/overnight trades earned far less; London or New York is 3am to 5pm)"),
    ]
    if c["evening"]:
        lines.append("  [NOTE] 6pm to 9pm New York has been your weakest window: the London open is the better wait")
    s = c["setup"]
    if s is None:
        lines.append(f"  no {setup_tf} {c['direction']} setup is live, so there is no indication level to trade from")
    else:
        lines.append(f"  {setup_tf} {c['direction']} setup in {s['phase']} phase: indication level {_px(s['indication_level'])}, "
                     f"extreme {_px(s['indication_extreme'])}, creator {_px(s['creator'])}")
        if c["position"] is not None:
            p = c["position"]
            if p < 0:
                lines.append("  price is back through the creator, so by the creator rule this setup no longer holds")
            elif p > 1:
                lines.append("  price is already beyond the indication extreme (the first target)")
            else:
                where = ("near the creator, deep in the pullback" if p < 0.33 else
                         "near the extreme, on the continuation" if p > 0.66 else "midway")
                lines.append(f"  price is {p:.0%} of the way from the creator to the extreme: {where}")
        lines.append("  [NOTE] timing: " + (
            "the continuation has already triggered on this setup. Your record is weaker on entries taken after it; "
            "the next pullback is the better moment" if c["stage"] == TRIGGERED else
            "the setup is still in its pullback, before the continuation. On your record this is the better moment"))
    return "\n".join(lines)


def _px(v) -> str:
    from .report import px
    return px(v)
