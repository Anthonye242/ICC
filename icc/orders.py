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
as price levels.

Quantity = the cash risked / (the stop distance + a fill allowance), rounded down. A market
order does not fill at the price the ticket was sized on: for forex and bitcoin that price is
the agent's last candle close, minutes old and from another feed. In the first three paper
fills the gap was 0.01% to 0.03% of price, and on a stop only 0.05% away that turned a planned
loss into one and a half times as much. So the size assumes the fill lands `FILL_GAP` worse
than quoted; a fill at the quoted price then loses a little less than the cash risked. A stop
closer than the allowance itself is skipped: the fill could land on the wrong side of it.
"""
from __future__ import annotations

import math

import pandas as pd

from .engine import IN_TRADE

FEED = "FXPRO"       # the feed the owner trades on
RISK_USD = 1000.0    # cash risked per trade (1% of a 100,000 paper account)
WITHIN_MIN = 70      # act on an entry only this long after its candle closed
_QTY_STEP = {"crypto": 0.01}  # everything else is traded in whole units
FILL_GAP = {"crypto": 0.0015}  # how far from the quoted price a fill may land, as a share of price
FILL_GAP_DEFAULT = 0.0005      # forex and metals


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
    quoted in dollars; 1 / USDJPY for a pair quoted in yen).

    `risk_usd` is the loss at the stop if the order fills at `price`; `risk_usd_worst` is the
    loss if it fills the whole allowance worse, and is what `risk_usd` (the argument) caps."""
    nd = _decimals(price)
    stop, target = round(price * p["stop_ratio"], nd), round(price * p["target_ratio"], nd)
    d = 1 if p["side"] == "buy" else -1
    dist = d * (price - stop)
    if dist <= 0 or d * (target - price) <= 0:
        return {**p, "skip": "the stop or target is on the wrong side of the current price"}
    gap = price * FILL_GAP.get(kind, FILL_GAP_DEFAULT)
    if dist <= gap:
        return {**p, "skip": "the stop is closer to the price than a market fill can be trusted to land"}
    step = _QTY_STEP.get(kind, 1.0)
    qty = math.floor(risk_usd / ((dist + gap) * usd_per_point) / step + 1e-9) * step
    if qty <= 0:
        return {**p, "skip": "the stop is too far away for this risk"}
    return {**p, "type": "market", "price_used": price, "quantity": round(qty, 2), "stop_loss": stop,
            "take_profit": target, "risk_usd": round(qty * dist * usd_per_point, 2),
            "risk_usd_worst": round(qty * (dist + gap) * usd_per_point, 2)}
