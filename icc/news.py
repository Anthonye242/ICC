"""High-impact news: which trades were entered right around a big release.

Events come from data/events_high_impact.csv (time_utc,country,category,title): FOMC
decisions from federalreserve.gov, and US jobs and CPI releases and UK, euro-area and
Japanese rate decisions from TradingView's economic calendar.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

EVENTS_FILE = Path("data/events_high_impact.csv")

# Whose news moves each market.
COUNTRIES = {
    "XAUUSD": {"US"}, "XAGUSD": {"US"}, "BTCUSD": {"US"}, "ETHUSD": {"US"},
    "EURUSD": {"US", "EU"}, "GBPUSD": {"US", "GB"}, "USDJPY": {"US", "JP"},
    "GBPJPY": {"GB", "JP", "US"},
}


def _ns(x) -> np.ndarray:
    """UTC times as int64 nanoseconds, for fast searching."""
    return pd.DatetimeIndex(pd.to_datetime(x, utc=True)).as_unit("ns").asi8


def load_events(path: Path | str = EVENTS_FILE) -> pd.DataFrame:
    ev = pd.read_csv(path)
    ev["time"] = pd.to_datetime(ev["time_utc"], utc=True)
    return ev.sort_values("time").reset_index(drop=True)


def near_news(symbols: pd.Series, entry_times: pd.Series, events: pd.DataFrame,
              before: pd.Timedelta, after: pd.Timedelta) -> pd.Series:
    """True where an entry falls between `before` ahead of and `after` behind a relevant event."""
    out = pd.Series(False, index=entry_times.index)
    for sym, idx in symbols.groupby(symbols).groups.items():
        ev = np.sort(_ns(events.loc[events["country"].isin(COUNTRIES.get(sym, {"US"})), "time"]))
        if ev.size == 0:
            continue
        t = _ns(entry_times.loc[idx])
        # first event at or after (t - after): does it come before (t + before)?
        j = np.searchsorted(ev, t - after.value)
        nxt = ev[np.minimum(j, ev.size - 1)]
        out.loc[idx] = (j < ev.size) & (nxt <= t + before.value)
    return out


def held_through_news(symbols: pd.Series, entry_times: pd.Series, exit_times: pd.Series,
                      events: pd.DataFrame) -> pd.Series:
    """True where a relevant event came out while the trade was open."""
    out = pd.Series(False, index=entry_times.index)
    for sym, idx in symbols.groupby(symbols).groups.items():
        ev = np.sort(_ns(events.loc[events["country"].isin(COUNTRIES.get(sym, {"US"})), "time"]))
        if ev.size == 0:
            continue
        a, b = _ns(entry_times.loc[idx]), _ns(exit_times.loc[idx])
        out.loc[idx] = np.searchsorted(ev, b, side="right") > np.searchsorted(ev, a, side="right")
    return out
