"""Read a TradingView Paper Trading export and rebuild the trades you took.

TradingView's trading panel exports one CSV per tab. The **History** tab (every
order, with fill price and times) is the one that matters: entries, exits, and
the stop / take-profit orders attached to them. Column names have changed
between TradingView versions, so headers are matched loosely.
"""
from __future__ import annotations

import re
from pathlib import Path

import pandas as pd

from .config import resolve

_ALIASES = {
    "symbol": ["symbol", "instrument", "ticker"],
    "side": ["side", "direction"],
    "type": ["type", "order type"],
    "qty": ["qty", "quantity", "filled qty", "size", "units"],
    "limit": ["limit price", "limit"],
    "stop": ["stop price", "stop"],
    "price": ["price"],
    "fill": ["fill price", "avg fill price", "average fill price", "avg price", "filled price"],
    "status": ["status"],
    "placed": ["placing time", "placed time", "created time", "time placed"],
    "closed": ["closing time", "closed time", "fill time", "update time", "time"],
    "id": ["order id", "id"],
}

TRADE_COLUMNS = [
    "symbol", "instrument", "direction", "qty", "entry_time", "entry", "exit_time", "exit",
    "stop", "target", "exit_reason", "planned_rr", "r", "points",
]


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", str(s).strip().lower())


def _pick(cols: list[str]) -> dict[str, str]:
    lookup = {_norm(c): c for c in cols}
    out: dict[str, str] = {}
    for key, names in _ALIASES.items():
        for a in names:
            if a in lookup:
                out[key] = lookup[a]
                break
    return out


def _num(x) -> float:
    try:
        return float(str(x).replace(",", "").replace("−", "-"))
    except (TypeError, ValueError):
        return float("nan")


def read_orders(path: str | Path, tz: str = "UTC") -> pd.DataFrame:
    """Normalise the History export into one row per order."""
    raw = pd.read_csv(path, dtype=str, sep=None, engine="python", encoding="utf-8-sig")
    cols = _pick(list(raw.columns))
    missing = [k for k in ("symbol", "side", "qty", "closed") if k not in cols]
    if missing or ("fill" not in cols and "price" not in cols):
        raise ValueError(
            "This does not look like the Paper Trading History export.\n"
            f"  Columns found: {list(raw.columns)}\n"
            f"  Could not find: {missing or ['a fill price column']}\n"
            "  In TradingView: Trading Panel -> History tab -> '...' -> Export data."
        )
    get = lambda k: raw[cols[k]] if k in cols else pd.Series([None] * len(raw))
    o = pd.DataFrame({
        "symbol": get("symbol").str.strip(),
        "side": get("side").str.strip().str.lower(),
        "type": get("type").fillna("market").str.strip().str.lower(),
        "qty": get("qty").map(_num).abs(),
        "limit": get("limit").map(_num),
        "stop": get("stop").map(_num),
        "price": get("price").map(_num),
        "fill": get("fill").map(_num),
        "status": get("status").fillna("filled").str.strip().str.lower(),
        "placed": pd.to_datetime(get("placed"), errors="coerce"),
        "closed": pd.to_datetime(get("closed"), errors="coerce"),
    })
    for c in ("placed", "closed"):
        o[c] = o[c].dt.tz_localize(tz, ambiguous="NaT", nonexistent="NaT").dt.tz_convert("UTC")
    o["placed"] = o["placed"].fillna(o["closed"])
    o["d"] = o["side"].map(lambda s: 1 if s.startswith("b") or s == "long" else -1)
    # Older exports have a single "Price" column for both limit and stop orders.
    is_stop = o["type"].str.contains("stop")
    o.loc[is_stop & o["stop"].isna(), "stop"] = o["price"]
    o.loc[~is_stop & o["limit"].isna() & o["type"].str.contains("limit|profit"), "limit"] = o["price"]
    return o.dropna(subset=["symbol", "closed"]).sort_values("closed", kind="stable").reset_index(drop=True)


def build_trades(orders: pd.DataFrame) -> pd.DataFrame:
    """Pair fills into round-trip trades and attach the stop / target orders that protected them."""
    rows = []
    for symbol, grp in orders.groupby("symbol", sort=False):
        fills = grp[grp["status"].str.startswith("fill") & grp["fill"].notna()]
        pos, cur = 0.0, None
        for f in fills.itertuples():
            signed = f.d * f.qty
            while signed:
                if pos == 0:  # opening a new position
                    cur = {"symbol": symbol, "d": f.d, "qty": 0.0, "entry_time": f.closed, "cost": 0.0,
                           "exit_qty": 0.0, "proceeds": 0.0, "exit_type": None}
                if pos * signed >= 0:  # adding in the same direction
                    cur["qty"] += abs(signed)
                    cur["cost"] += abs(signed) * f.fill
                    pos += signed
                    signed = 0
                else:  # reducing or closing
                    take = min(abs(signed), abs(pos))
                    cur["exit_qty"] += take
                    cur["proceeds"] += take * f.fill
                    cur["exit_type"] = f.type
                    pos += take * f.d
                    signed -= take * f.d
                    if abs(pos) < 1e-12:
                        pos = 0.0
                        cur["exit_time"] = f.closed
                        rows.append(_finish(cur, grp))
                        cur = None
        if cur is not None:  # still open at the end of the export
            cur["exit_time"] = pd.NaT
            rows.append(_finish(cur, grp))
    out = pd.DataFrame(rows, columns=TRADE_COLUMNS)
    return out.sort_values("entry_time", kind="stable").reset_index(drop=True)


def _finish(cur: dict, orders: pd.DataFrame) -> dict:
    d = cur["d"]
    entry = cur["cost"] / cur["qty"]
    exit_ = cur["proceeds"] / cur["exit_qty"] if cur["exit_qty"] else float("nan")
    end = cur["exit_time"] if pd.notna(cur["exit_time"]) else orders["closed"].max()
    # Protective orders: opposite side, placed while the position was open (or bracketed at entry).
    slack = pd.Timedelta(seconds=5)
    prot = orders[(orders["d"] == -d) & (orders["placed"] >= cur["entry_time"] - slack) & (orders["placed"] <= end)]
    stops = prot[prot["type"].str.contains("stop") & prot["stop"].notna()]
    stops = stops[d * (stops["stop"] - entry) < 0]  # a stop-loss sits on the losing side of the entry
    limits = prot[prot["type"].str.contains("limit|profit") & prot["limit"].notna()]
    limits = limits[d * (limits["limit"] - entry) > 0]
    stop = stops["stop"].iloc[0] if len(stops) else float("nan")  # the first one placed = the plan
    target = limits["limit"].iloc[0] if len(limits) else float("nan")
    risk = d * (entry - stop)
    etype = cur["exit_type"] or ""
    reason = "open" if pd.isna(cur["exit_time"]) else "stop" if "stop" in etype else "target" if ("limit" in etype or "profit" in etype) else "manual"
    try:
        instrument = resolve(cur["symbol"]).name
    except KeyError:
        instrument = None
    return {
        "symbol": cur["symbol"], "instrument": instrument, "direction": "buy" if d > 0 else "sell",
        "qty": cur["qty"], "entry_time": cur["entry_time"], "entry": entry,
        "exit_time": cur["exit_time"], "exit": exit_, "stop": stop, "target": target,
        "exit_reason": reason,
        "planned_rr": d * (target - entry) / risk if risk > 0 and pd.notna(target) else float("nan"),
        "r": d * (exit_ - entry) / risk if risk > 0 else float("nan"),
        "points": d * (exit_ - entry),
    }


def import_file(path: str | Path, tz: str = "UTC") -> pd.DataFrame:
    return build_trades(read_orders(path, tz))


def load_trades(path: str | Path) -> pd.DataFrame:
    df = pd.read_csv(path)
    for c in ("entry_time", "exit_time"):
        df[c] = pd.to_datetime(df[c], utc=True, errors="coerce")
    return df


def summarize(trades: pd.DataFrame) -> str:
    closed = trades[trades["exit_reason"] != "open"]
    if closed.empty:
        return "No closed trades found."
    wins = closed["points"] > 0
    lines = [
        f"{len(closed)} closed trades, {closed['entry_time'].min():%Y-%m-%d} to {closed['entry_time'].max():%Y-%m-%d}",
        f"  win rate {wins.mean():.0%}   buys {(closed['direction'] == 'buy').sum()}   sells {(closed['direction'] == 'sell').sum()}",
    ]
    have_r = closed["r"].notna()
    if have_r.any():
        r = closed.loc[have_r, "r"]
        lines.append(f"  with a stop on record: {have_r.sum()} trades, average {r.mean():+.2f}R, total {r.sum():+.1f}R")
    else:
        lines.append("  no stop-loss orders found, so results cannot be expressed in R")
    lines.append("  by symbol: " + ", ".join(f"{s} {n}" for s, n in closed["symbol"].value_counts().items()))
    unknown = closed.loc[closed["instrument"].isna(), "symbol"].unique()
    if len(unknown):
        lines.append(f"  not recognised (add to icc/config.py to include them): {', '.join(unknown)}")
    return "\n".join(lines)
