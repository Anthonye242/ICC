"""Candle loading: Yahoo Finance (no key needed) or a CSV exported from TradingView."""
from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd

from .config import Instrument

CACHE_DIR = Path("data/cache")
_YAHOO_INTERVAL = {"1H": ("1h", "730d"), "30m": ("30m", "60d"), "15m": ("15m", "60d"), "1D": ("1d", "10y")}
_UA = "Mozilla/5.0 (compatible; icc-agent)"


def tf_minutes(tf: str) -> int:
    """'15m' -> 15, '1H' -> 60, '4H' -> 240, '1D' -> 1440."""
    return int(tf[:-1]) * {"m": 1, "h": 60, "H": 60, "d": 1440, "D": 1440, "W": 10080}[tf[-1]]


def fetch_yahoo(symbol: str, tf: str = "1H") -> pd.DataFrame:
    interval, rng = _YAHOO_INTERVAL[tf]
    url = (
        "https://query1.finance.yahoo.com/v8/finance/chart/"
        + urllib.parse.quote(symbol)
        + f"?interval={interval}&range={rng}"
    )
    last_err: Exception | None = None
    for attempt in range(4):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": _UA})
            with urllib.request.urlopen(req, timeout=40) as r:
                payload = json.load(r)
            break
        except Exception as e:  # network hiccup or rate limit: back off and retry
            last_err = e
            time.sleep(2 * 2**attempt)
    else:
        raise RuntimeError(f"Yahoo request for {symbol} failed: {last_err}")
    chart = payload["chart"]
    if chart.get("error"):
        raise RuntimeError(f"Yahoo has no data for {symbol}: {chart['error'].get('description')}")
    res = chart["result"][0]
    q = res["indicators"]["quote"][0]
    df = pd.DataFrame(
        {k: q[k] for k in ("open", "high", "low", "close", "volume")},
        index=pd.to_datetime(res["timestamp"], unit="s", utc=True),
    )
    return _clean(df, tf)


def _clean(df: pd.DataFrame, tf: str) -> pd.DataFrame:
    df = df.dropna(subset=["open", "high", "low", "close"])
    df = df[~df.index.duplicated(keep="last")].sort_index()
    # Yahoo stamps the still-forming bar with the current second; snap to the bar grid.
    step = pd.Timedelta(minutes=tf_minutes(tf))
    if tf_minutes(tf) < 1440:
        df = df.groupby(df.index.floor(step)).agg(
            {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}
        )
    df.index.name = "time"
    return df.astype(float)


def drop_incomplete(df: pd.DataFrame, tf: str, now: pd.Timestamp | None = None) -> pd.DataFrame:
    """Remove the bar that is still forming."""
    now = now or pd.Timestamp.now(tz="UTC")
    step = pd.Timedelta(minutes=tf_minutes(tf))
    return df[df.index + step <= now]


def load_csv(path: str | Path) -> pd.DataFrame:
    """Read candles from a CSV. Accepts TradingView's chart export (time,open,high,low,close)."""
    raw = pd.read_csv(path)
    raw.columns = [c.strip().lower() for c in raw.columns]
    tcol = next(c for c in raw.columns if c in ("time", "date", "datetime", "timestamp"))
    t = raw[tcol]
    if pd.api.types.is_numeric_dtype(t):
        idx = pd.to_datetime(t, unit="s", utc=True)
    else:
        idx = pd.to_datetime(t, utc=True)
    df = pd.DataFrame({k: raw[k].to_numpy() for k in ("open", "high", "low", "close")}, index=idx)
    df["volume"] = raw["volume"].to_numpy() if "volume" in raw.columns else 0.0
    df.index.name = "time"
    return df.sort_index().astype(float)


def get_candles(inst: Instrument, tf: str = "1H", refresh: bool = True, csv: str | None = None) -> pd.DataFrame:
    """Closed candles for an instrument. Falls back to the on-disk cache if the fetch fails."""
    if csv:
        return load_csv(csv)
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache = CACHE_DIR / f"{inst.name}_{tf}.csv"
    if refresh or not cache.exists():
        try:
            df = fetch_yahoo(inst.yahoo, tf)
            if cache.exists():  # keep history that has rolled out of Yahoo's window
                old = pd.read_csv(cache, index_col=0, parse_dates=True)
                df = pd.concat([old[old.index < df.index[0]], df])
            df.to_csv(cache)
        except Exception:
            if not cache.exists():
                raise
    df = pd.read_csv(cache, index_col=0, parse_dates=True)
    if df.index.tz is None:
        df.index = df.index.tz_localize("UTC")
    return drop_incomplete(df, tf)


def bucket_ids(index: pd.DatetimeIndex, tf: str, anchor: tuple[str, int]) -> np.ndarray:
    """Which higher-timeframe candle each bar belongs to.

    Candles are anchored the way TradingView draws them: forex and metals days
    start at 17:00 New York, crypto days at 00:00 UTC. Returned as wall-clock
    start times (int64 ns) in the anchor timezone.
    """
    tz, hour = anchor
    wall = index.tz_convert(tz).tz_localize(None)
    shift = pd.Timedelta(hours=hour)
    start = (wall - shift).floor(f"{tf_minutes(tf)}min") + shift
    return start.as_unit("ns").asi8


def bucket_is_closed(bucket_start_ns: int, tf: str, anchor: tuple[str, int], now: pd.Timestamp) -> bool:
    tz, _ = anchor
    now_wall = now.tz_convert(tz).tz_localize(None)
    return now_wall >= pd.Timestamp(bucket_start_ns) + pd.Timedelta(minutes=tf_minutes(tf))
