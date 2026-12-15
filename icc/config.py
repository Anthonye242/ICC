"""Strategy parameters and the instrument watchlist."""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, fields
from pathlib import Path

PROFILE_PATH = Path("profile.json")


@dataclass
class Config:
    # Timeframe stack: big picture / where the ICC is read / where the entry is taken.
    bias_tf: str = "1D"
    setup_tf: str = "4H"
    entry_tf: str = "1H"

    # A swing high is higher than `n` bars before it and `n` bars after it.
    bias_swing: int = 3
    setup_swing: int = 3
    entry_swing: int = 2

    # Indication: does a wick through the swing count, or must a setup-TF bar close through it?
    break_mode: str = "wick"  # wick | close

    # Correction: how much pullback from the indication extreme counts.
    min_retrace: float = 0.25  # fraction of the creator -> extreme leg
    min_pullback_atr: float = 1.0  # multiples of setup-TF ATR
    min_correction_bars: int = 2  # entry-TF bars before a trigger is allowed

    # Continuation trigger on the entry timeframe.
    #   structure: close back through the indication level AND through the last
    #              correction swing (lower high for buys)
    #   reclaim:   correction traded through the level, then a close back through it
    #   either:    whichever comes first
    trigger: str = "structure"

    stop_mode: str = "correction"  # correction | creator
    stop_buffer_atr: float = 0.1  # entry-TF ATR added beyond the stop reference
    tp_mode: str = "indication"  # indication (the indication extreme) | rr
    tp_rr: float = 2.0  # used when tp_mode == "rr"
    min_rr: float = 1.0  # skip entries whose reward:risk to target is below this

    # After a stop-out, how many more times the same indication may be entered if price
    # gets back through the level while the creator still holds.
    reentries: int = 0

    bias_filter: str = "off"  # require: bias agrees | aligned: setup agrees and bias doesn't oppose
    max_setup_bars: int = 240  # entry-TF bars before an untriggered setup is dropped
    atr_len: int = 14

    # Optional swing-trading rules. The profile's existing trigger also supports "structure".
    require_depth: bool = False  # even a level retest must meet both pullback minimums
    confirm_pullback: bool = False  # require a confirmed entry-TF pivot at the correction extreme
    london_ny_only: bool = False  # restrict entry closes, never exits
    breakeven_at_extreme: bool = False  # protect the runner from the next bar onwards

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Config":
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in d.items() if k in known})

    @classmethod
    def load(cls, path: Path | str | None = None) -> "Config":
        """Defaults, overridden by the `config` block of profile.json if present."""
        p = Path(path) if path else PROFILE_PATH
        if p.exists():
            return cls.from_dict(json.loads(p.read_text()).get("config", {}))
        return cls()


@dataclass(frozen=True)
class Instrument:
    name: str  # how you call it on TradingView
    yahoo: str  # Yahoo Finance symbol used for candles
    kind: str  # metal | fx | crypto
    note: str = ""

    @property
    def anchor(self) -> tuple[str, int]:
        """(timezone, hour) where the trading day and 4H candles start."""
        return ("UTC", 0) if self.kind == "crypto" else ("America/New_York", 17)


INSTRUMENTS: dict[str, Instrument] = {
    i.name: i
    for i in [
        Instrument("XAUUSD", "GC=F", "metal", "gold futures used as proxy for spot; prices sit above spot"),
        Instrument("XAGUSD", "SI=F", "metal", "silver futures used as proxy for spot; prices sit above spot"),
        Instrument("EURUSD", "EURUSD=X", "fx"),
        Instrument("GBPUSD", "GBPUSD=X", "fx"),
        Instrument("USDJPY", "USDJPY=X", "fx"),
        Instrument("AUDUSD", "AUDUSD=X", "fx"),
        Instrument("USDCAD", "USDCAD=X", "fx"),
        Instrument("GBPJPY", "GBPJPY=X", "fx"),
        Instrument("BTCUSD", "BTC-USD", "crypto"),
        Instrument("ETHUSD", "ETH-USD", "crypto"),
        Instrument("SOLUSD", "SOL-USD", "crypto"),
        Instrument("US500", "ES=F", "index", "S&P 500 futures used as proxy for the cash index"),
        Instrument("US30", "YM=F", "index", "Dow futures used as proxy for the cash index"),
        Instrument("NAS100", "NQ=F", "index", "Nasdaq futures used as proxy for the cash index"),
        Instrument("USOIL", "CL=F", "energy", "WTI crude futures"),
    ]
}

DEFAULT_WATCHLIST = ["XAUUSD", "XAGUSD", "GBPJPY", "EURUSD", "GBPUSD", "BTCUSD"]

_ALIASES = {
    "GOLD": "XAUUSD", "GC": "XAUUSD", "MGC": "XAUUSD",
    "SILVER": "XAGUSD", "SI": "XAGUSD", "SIL": "XAGUSD",
    "BTCUSDT": "BTCUSD", "XBTUSD": "BTCUSD", "BTC": "BTCUSD",
    "NDAQ100": "NAS100", "US100": "NAS100", "USTEC": "NAS100", "NQ": "NAS100", "MNQ": "NAS100",
    "DJ30": "US30", "YM": "US30", "MYM": "US30",
    "SPX500": "US500", "ES": "US500", "MES": "US500",
    "WTI": "USOIL", "CL": "USOIL", "MCL": "USOIL",
}


def resolve(symbol: str) -> Instrument:
    """Map a TradingView-style symbol ('OANDA:XAUUSD', 'BTCUSDT.P') to an instrument."""
    s = symbol.upper().split(":")[-1].replace("/", "").replace("-", "").replace("_", "")
    s = s.removesuffix(".P")
    s = re.sub(r"\d!$", "", s)  # continuous futures such as MGC1!
    s = re.sub(r"[FGHJKMNQUVXZ]20\d\d$", "", s)  # dated futures such as CLM2026, BTCUSDZ2025
    s = _ALIASES.get(s, s)
    if s in INSTRUMENTS:
        return INSTRUMENTS[s]
    if len(s) == 6 and s.isalpha():  # any other forex pair
        return Instrument(s, f"{s}=X", "fx")
    raise KeyError(f"Unknown symbol {symbol!r}. Add it to INSTRUMENTS in icc/config.py.")
