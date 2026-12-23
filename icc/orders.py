"""Turn the agent's fresh entries into order tickets for a TradingView *paper* account.

Nothing here places an order. `python -m icc orders` prints what the agent wants to do right
now; a Claude session with the TradingView connection reads that and places the tickets on a
Paper Trading account kept for the agent (virtual money, separate from the owner's account).
There is no live-order code in this repo.

Step 1   python -m icc orders
         lists entries whose candle closed within the last --within minutes, per read.
Step 2   python -m icc orders --price XAUUSD=3650.2 --price EURUSD=1.0731
         with the paper feed's current price for each market, prints the ticket: side,
         quantity, stop and target.

The paper account, not the engine, says whether the agent is already in a market. The engine
replays its own one-trade-at-a-time ledger from candles, and that ledger holds trades from
before the paper account existed and trades from hours when nobody was placing orders. So an
entry the engine skipped only because *its* ledger was in a trade is listed too, marked
`engine_in_trade`; whoever places the ticket first checks the account for an open position in
that market and leaves it alone if there is one.

The agent's candles are not the paper feed's (gold and silver come from futures, which sit
above spot), so the stop and target are carried over as a proportion of the entry price, not
as price levels. Quantity = the cash risked / the stop distance, rounded down.
"""
from __future__ import annotations

import math

import pandas as pd

from .engine import IN_TRADE

FEED = "FXPRO"       # the feed the owner trades on
RISK_USD = 1000.0    # cash risked per trade (1% of a 100,000 paper account)
WITHIN_MIN = 70      # act on an entry only this long after its candle closed
_QTY_STEP = {"crypto": 0.01}  # everything else is traded in whole units


def pending(read: str, results: list, now: pd.Timestamp, within_min: float = WITHIN_MIN) -> list[dict]:
    """This read's entries whose candle closed in the last `within_min` minutes, including the
    ones the engine skipped only because its own ledger was already in that market."""
    out = []
    for res in results:
        for e in res.events:
            age = (now - e["time"]).total_seconds() / 60
            blocked = e["type"] == "skipped" and e.get("reason") == IN_TRADE
            if (e["type"] == "entry" or blocked) and 0 <= age <= within_min:
                p = {"read": read, "market": e["symbol"], "symbol": f"{FEED}:{e['symbol']}",
                     "side": e["direction"], "signal_time": e["time"].isoformat(),
                     "minutes_ago": round(age), "agent_entry": float(e["entry"]),
                     "stop_ratio": float(e["stop"] / e["entry"]), "target_ratio": float(e["target"] / e["entry"]),
                     "rr": round(float(e["rr"]), 2)}
                if blocked:
                    p["engine_in_trade"] = True
                out.append(p)
    return out


def _decimals(price: float) -> int:
    return 2 if price >= 1000 else 3 if price >= 20 else 5


def ticket(p: dict, price: float, kind: str = "fx", usd_per_point: float = 1.0, risk_usd: float = RISK_USD) -> dict:
    """The order for a pending entry, given the paper feed's current `price`.

    `usd_per_point`: what one unit earns in US dollars when price moves by 1 (1 for markets
    quoted in dollars; 1 / USDJPY for a pair quoted in yen)."""
    nd = _decimals(price)
    stop, target = round(price * p["stop_ratio"], nd), round(price * p["target_ratio"], nd)
    d = 1 if p["side"] == "buy" else -1
    risk_per_unit = d * (price - stop) * usd_per_point
    if risk_per_unit <= 0 or d * (target - price) <= 0:
        return {**p, "skip": "the stop or target is on the wrong side of the current price"}
    step = _QTY_STEP.get(kind, 1.0)
    qty = math.floor(risk_usd / risk_per_unit / step + 1e-9) * step
    if qty <= 0:
        return {**p, "skip": "the stop is too far away for this risk"}
    return {**p, "type": "market", "price_used": price, "quantity": round(qty, 2), "stop_loss": stop,
            "take_profit": target, "risk_usd": round(qty * risk_per_unit, 2)}
