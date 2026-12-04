"""Synthetic candles and a synthetic TradingView export for the tests."""
from __future__ import annotations

import numpy as np
import pandas as pd

from icc.config import Instrument

TEST_INST = Instrument("TESTUSD", "TEST", "crypto")  # 4H candles anchored at 00:00 UTC


def bars_from_closes(closes, start="2024-01-01", wick=0.1) -> pd.DataFrame:
    c = np.asarray(closes, float)
    o = np.concatenate([[c[0]], c[:-1]])
    idx = pd.date_range(start, periods=len(c), freq="1h", tz="UTC")
    return pd.DataFrame({"open": o, "high": np.maximum(o, c) + wick, "low": np.minimum(o, c) - wick,
                         "close": c, "volume": 1.0}, index=idx)


def path(waypoints) -> np.ndarray:
    """Straight lines between (hour, price) waypoints, one close per hour."""
    hours, prices = zip(*waypoints)
    return np.interp(np.arange(hours[0], hours[-1] + 1), hours, prices)


# Fall, base, break the 105 swing high (indication), pull back through it with one
# small lower high at 106.5 (correction), then push back up (continuation).
TEXTBOOK_BUY = [(0, 110), (40, 100), (60, 105), (80, 101), (110, 112), (118, 105.5), (122, 106.5),
                (132, 103.5), (150, 115), (170, 116)]


def random_walk(n=3000, seed=7, start=100.0, vol=0.004) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    closes = start * np.exp(np.cumsum(rng.normal(0, vol, n)))
    df = bars_from_closes(closes, wick=0.0)
    noise = np.abs(rng.normal(0, vol / 2, (2, n))) * closes
    df["high"] += noise[0]
    df["low"] -= noise[1]
    return df


def tradingview_history(trades: list[dict], legacy: bool = False) -> str:
    """Render trades as a Paper Trading History export, newest first, with bracket orders."""
    rows, oid = [], 1000
    t = lambda x: pd.Timestamp(x).strftime("%Y-%m-%d %H:%M:%S")
    for tr in trades:
        buy = tr["direction"] == "buy"
        inn, out = ("Buy", "Sell") if buy else ("Sell", "Buy")
        sym, q = tr["symbol"], tr.get("qty", 1)
        hit_stop, hit_target = tr["exit_reason"] == "stop", tr["exit_reason"] == "target"
        legs = [(inn, "Market", "", "", tr["entry"], "Filled", tr["entry_time"], tr["entry_time"])]
        if tr.get("stop") is not None:
            legs.append((out, "Stop", "", tr["stop"], tr["stop"] if hit_stop else "",
                         "Filled" if hit_stop else "Cancelled", tr["entry_time"], tr["exit_time"]))
        if tr.get("target") is not None:
            legs.append((out, "Limit", tr["target"], "", tr["target"] if hit_target else "",
                         "Filled" if hit_target else "Cancelled", tr["entry_time"], tr["exit_time"]))
        if not (hit_stop or hit_target):
            legs.append((out, "Market", "", "", tr["exit"], "Filled", tr["exit_time"], tr["exit_time"]))
        for side, typ, lim, stp, fill, status, placed, closed in legs:
            oid += 1
            if legacy:
                rows.append([sym, side, typ, q, lim or stp, fill, status, "", t(placed), t(closed), oid])
            else:
                rows.append([sym, side, typ, q, lim, stp, fill, status, "", "50:1", "", t(placed), t(closed), oid])
    head = (["Symbol", "Side", "Type", "Qty", "Price", "Fill Price", "Status", "Commission", "Placing Time",
             "Closing Time", "Order ID"] if legacy else
            ["Symbol", "Side", "Type", "Qty", "Limit Price", "Stop Price", "Fill Price", "Status", "Commission",
             "Leverage", "Margin", "Placing Time", "Closing Time", "Order ID"])
    rows.sort(key=lambda r: r[-2], reverse=True)
    return "\n".join(",".join(str(x) for x in r) for r in [head] + rows) + "\n"
