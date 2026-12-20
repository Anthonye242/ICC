"""Read a TradingView Paper Trading export and rebuild the trades you took.

TradingView's trading panel exports one CSV per tab. These are used:

- **Trade history**: one entry row and one exit row per trade, with times, prices
  and profit, for the whole life of the account. When present it is the list of
  trades, and the files below only add stops, targets and order types.
- **Balance history**: one row per closed position, with size, average entry
  price, exit price and profit. This is the authoritative list of trades.
- **Order history**: every order with its fill price and times. It supplies
  the entry time of each trade and the stop / take-profit orders around it.
- **Activity log** (optional): stop-loss changes, so the stop a trade started
  with can be told apart from where it was trailed to.

Each export only contains the rows TradingView had loaded (about 50 to 100), so
older trades can appear in the balance history without their orders. Those are
kept for the statistics but have no entry time. Column names differ between
TradingView versions, so headers are matched loosely.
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
    "leverage": ["leverage"],
}

TRADE_COLUMNS = [
    "symbol", "instrument", "direction", "qty", "entry_time", "entry", "exit_time", "exit",
    "stop", "target", "exit_reason", "planned_rr", "r", "points",
    "stop_final", "stop_trailed", "entry_fills", "entry_type", "pnl", "balance_before", "risk_pct",
]
_NEAR = pd.Timedelta(seconds=3)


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


def _read_raw(path) -> pd.DataFrame:
    return pd.read_csv(path, dtype=str, encoding="utf-8-sig", skipinitialspace=True)


def _to_utc(col: pd.Series, tz: str) -> pd.Series:
    t = pd.to_datetime(col, errors="coerce")
    return t.dt.tz_localize(tz, ambiguous="NaT", nonexistent="NaT").dt.tz_convert("UTC")


def kind_of(path) -> str:
    """Which TradingView export a file is, judged by its header."""
    cols = {_norm(c) for c in pd.read_csv(path, dtype=str, nrows=0, encoding="utf-8-sig").columns}
    if "trade number" in cols:
        return "trades"
    if {"trade_id", "realized_pl"} <= cols:
        return "executions"
    if {"balance before", "action"} <= cols:
        return "balance"
    if cols == {"time", "text"}:
        return "activity"
    if "closing time" in cols and "fill price" in cols:
        return "orders"
    if "avg fill price" in cols:
        return "positions"
    if "placing time" in cols:
        return "working"
    return "unknown"


def read_orders(path: str | Path, tz: str = "UTC") -> pd.DataFrame:
    """Normalise the Order history export into one row per order."""
    raw = _read_raw(path)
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
    # Orders that open or add to a position carry a leverage figure; the stop-loss and
    # take-profit orders attached to a position do not.
    o["bracket"] = get("leverage").isna().to_numpy() if "leverage" in cols else False
    o["bracket"] &= o["type"].str.contains("stop|limit|profit")
    for c in ("placed", "closed"):
        o[c] = o[c].dt.tz_localize(tz, ambiguous="NaT", nonexistent="NaT").dt.tz_convert("UTC")
    o["oid"] = get("id").fillna("")
    o["placed"] = o["placed"].fillna(o["closed"])
    o["d"] = o["side"].map(lambda s: 1 if s.startswith("b") or s == "long" else -1)
    # Older exports have a single "Price" column for both limit and stop orders.
    is_stop = o["type"].str.contains("stop")
    o.loc[is_stop & o["stop"].isna(), "stop"] = o["price"]
    o.loc[~is_stop & o["limit"].isna() & o["type"].str.contains("limit|profit"), "limit"] = o["price"]
    return o.dropna(subset=["symbol", "closed"]).sort_values("closed", kind="stable").reset_index(drop=True)


def read_executions(path: str | Path) -> pd.DataFrame:
    """Fills of the paper account as the TradingView connection lists them (one row per fill:
    time in UTC, symbol, side, quantity, price, realized_pl), in the shape read_orders gives.

    The list has no stop or target orders, so trades built from it carry no planned risk.
    A fill that realised profit or loss while nothing was open in the list closed a position
    opened before the list begins; it is left out instead of being read as a new trade.
    """
    raw = pd.read_csv(path)
    o = pd.DataFrame({
        "symbol": raw["symbol"].str.strip(), "side": raw["side"].str.strip().str.lower(), "type": "market",
        "qty": raw["quantity"].astype(float).abs(), "limit": float("nan"), "stop": float("nan"),
        "price": raw["price"].astype(float), "fill": raw["price"].astype(float), "status": "filled",
        "closed": pd.to_datetime(raw["time"], utc=True), "oid": raw.get("order_id", pd.Series([""] * len(raw))).astype(str),
        "bracket": False, "pl": raw["realized_pl"].astype(float),
    })
    o["placed"] = o["closed"]
    o["d"] = o["side"].map({"buy": 1, "sell": -1})
    o = o.drop_duplicates(subset=["symbol", "closed", "side", "qty", "price"])
    o = o.sort_values("closed", kind="stable").reset_index(drop=True)
    keep, pos = [], {}
    for f in o.itertuples():
        p = pos.get(f.symbol, 0.0)
        if abs(p) < 1e-9 and f.pl != 0:
            keep.append(False)  # the tail of a position opened before this list
            continue
        pos[f.symbol] = p + f.d * f.qty
        keep.append(True)
    return o[keep].drop(columns="pl").reset_index(drop=True)


def merge_trades(old: pd.DataFrame, new: pd.DataFrame, near: pd.Timedelta = pd.Timedelta(minutes=5)) -> pd.DataFrame:
    """`old` plus the trades in `new` it does not already hold, so every trade is counted once.

    Two rows are the same trade when symbol, direction and entry time (within `near`) agree.
    The row already held is kept, since exports carry the stops and a fill list does not,
    unless it was still open there and `new` shows it closed.
    """
    old, add = old.copy(), []
    for r in new.itertuples(index=False):
        same = old[(old["symbol"] == r.symbol) & (old["direction"] == r.direction)
                   & ((old["entry_time"] - r.entry_time).abs() <= near)]
        if same.empty:
            add.append(r._asdict())
        elif pd.isna(old.loc[same.index[0], "exit_time"]) and pd.notna(r.exit_time):
            old = old.drop(index=same.index[0])
            add.append(r._asdict())
    out = pd.concat([old, pd.DataFrame(add, columns=old.columns)], ignore_index=True) if add else old
    return out.sort_values("entry_time", kind="stable").reset_index(drop=True)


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


_CLOSE = re.compile(
    r"Close (long|short) position for symbol (\S+) at price ([\d.]+) for ([\d.]+) units\. "
    r"Position AVG Price was ([\d.]+), currency: (\w+), rate: ([\d.]+), point value: ([\d.]+)"
)


def read_balance(path: str | Path, tz: str = "UTC") -> pd.DataFrame:
    """One row per closed position from the Balance history export."""
    raw = _read_raw(path)
    raw.columns = [_norm(c) for c in raw.columns]
    rows = []
    for r in raw.itertuples(index=False):
        m = _CLOSE.search(str(r.action))
        if not m:
            continue  # deposits, resets and the like
        side, symbol, price, qty, avg, _ccy, rate, point = m.groups()
        rows.append({
            "time": r.time, "symbol": symbol, "d": 1 if side == "long" else -1, "exit": float(price),
            "qty": float(qty), "entry": float(avg), "rate": float(rate) * float(point),
            "pnl": _num(r[3]),
            "balance_before": _num(r[1]),
        })
    b = pd.DataFrame(rows)
    b["time"] = _to_utc(b["time"], tz)
    return b.sort_values("time", kind="stable").reset_index(drop=True)


_LEVELS = re.compile(r"for symbol (\S+).*?(?:with|,)\s*(?:SL ([\d.]+))?(?:\s*and\s*)?(?:TP ([\d.]+))?\s*$")


def read_activity(path: str | Path, tz: str = "UTC") -> pd.DataFrame:
    """Stop-loss / take-profit settings over time, from the Activity log export."""
    raw = _read_raw(path)
    raw.columns = [_norm(c) for c in raw.columns]
    rows = []
    for t, text in zip(raw["time"], raw["text"]):
        text = str(text).strip()
        if not text.startswith(("Modify position", "Modified order")):
            continue
        sym = re.search(r"for symbol (\S+)", text)
        sl, tp = re.search(r"\bSL ([\d.]+)", text), re.search(r"\bTP ([\d.]+)", text)
        if sym and (sl or tp):
            rows.append({"time": t, "symbol": sym.group(1), "stop": float(sl.group(1)) if sl else float("nan"),
                         "target": float(tp.group(1)) if tp else float("nan")})
    a = pd.DataFrame(rows, columns=["time", "symbol", "stop", "target"])
    a["time"] = _to_utc(a["time"], tz)
    return a.sort_values("time", kind="stable").reset_index(drop=True)


def build_from_balance(orders: pd.DataFrame, balance: pd.DataFrame, activity: pd.DataFrame | None = None) -> pd.DataFrame:
    """Trades anchored on the balance history, with entries and stops filled in from the orders.

    For each closed position the opening fills are the same-direction fills since the
    previous close on that symbol. They are only accepted if their total size and
    average price reproduce what the balance history says, so a trade whose orders
    fell outside the export is reported without an entry time rather than guessed.
    """
    fills = orders[orders["status"].str.startswith("fill") & orders["fill"].notna()].copy()
    fills["used"] = False
    rows = []
    for symbol, closes in balance.groupby("symbol", sort=False):
        f = fills[fills["symbol"] == symbol]
        o = orders[orders["symbol"] == symbol]
        act = activity[activity["symbol"] == symbol] if activity is not None else None
        prev = pd.Timestamp("1990-01-01", tz="UTC")
        for c in closes.itertuples():
            d = c.d
            # the fill that closed it: opposite side, same moment, same price
            ex = f[(f["d"] == -d) & ((f["closed"] - c.time).abs() <= _NEAR) & ~f["used"]]
            ex = ex[(ex["fill"] - c.exit).abs() <= 1e-4 * c.exit]
            fills.loc[ex.index, "used"] = True
            f = fills[fills["symbol"] == symbol]
            ent = f[(f["d"] == d) & (f["closed"] > prev - _NEAR) & (f["closed"] < c.time) & ~f["used"]]
            ok = len(ent) and abs(ent["qty"].sum() - c.qty) <= 1e-6 * c.qty + 1e-9 and \
                abs((ent["qty"] * ent["fill"]).sum() / ent["qty"].sum() - c.entry) <= 2e-4 * c.entry
            row = {
                "symbol": symbol, "direction": "buy" if d > 0 else "sell", "qty": c.qty, "entry_time": pd.NaT,
                "entry": c.entry, "exit_time": c.time, "exit": c.exit, "stop": float("nan"), "target": float("nan"),
                "stop_final": float("nan"), "stop_trailed": False, "entry_fills": 0, "entry_type": None,
                "exit_reason": _reason(ex["type"].iloc[-1]) if len(ex) else "unknown",
                "pnl": c.pnl, "balance_before": c.balance_before, "points": d * (c.exit - c.entry),
            }
            if ok:
                fills.loc[ent.index, "used"] = True
                first = ent.sort_values("closed", kind="stable").iloc[0]
                start = min(ent["placed"].min(), ent["closed"].min()) - _NEAR
                row.update(entry_time=first["closed"], entry_fills=len(ent),
                           entry_type="stop order" if "stop" in first["type"] else first["type"])
                row.update(_protection(o, act, d, c.entry, start, c.time, first["fill"]))
            row.update(_risk(row, d, c.rate))
            rows.append(row)
            prev = c.time
    # positions still open: whatever was filled after the last close on a symbol
    left = fills[~fills["used"]]
    for symbol, g in left.groupby("symbol", sort=False):
        last = balance.loc[balance["symbol"] == symbol, "time"].max()
        g = g[g["closed"] > last] if pd.notna(last) else g
        net = (g["d"] * g["qty"]).sum()
        if g.empty or abs(net) < 1e-9:
            continue
        d = 1 if net > 0 else -1
        ent = g[g["d"] == d]
        entry = (ent["qty"] * ent["fill"]).sum() / ent["qty"].sum()
        row = {"symbol": symbol, "direction": "buy" if d > 0 else "sell", "qty": abs(net),
               "entry_time": ent["closed"].min(), "entry": entry, "exit_time": pd.NaT, "exit": float("nan"),
               "exit_reason": "open", "entry_fills": len(ent), "entry_type": ent.iloc[0]["type"],
               "pnl": float("nan"), "balance_before": float("nan"), "points": float("nan")}
        act = activity[activity["symbol"] == symbol] if activity is not None else None
        far = pd.Timestamp("2200-01-01", tz="UTC")
        row.update(_protection(orders[orders["symbol"] == symbol], act, d, entry, row["entry_time"] - _NEAR, far,
                               ent.sort_values("closed", kind="stable").iloc[0]["fill"]))
        row.update(_risk(row, d, float("nan")))
        rows.append(row)
    out = pd.DataFrame(rows, columns=TRADE_COLUMNS)
    out["instrument"] = out["symbol"].map(_instrument)
    return out.sort_values("exit_time", kind="stable", na_position="last").reset_index(drop=True)


def read_trade_history(path: str | Path, tz: str = "UTC") -> pd.DataFrame:
    """One row per trade from the Trade history export (an entry row and an exit row each)."""
    raw = _read_raw(path)
    raw.columns = [_norm(c) for c in raw.columns]
    when = pd.to_datetime(raw["date and time"], format="%b %d, %Y, %H:%M", errors="coerce")
    raw["t"] = when.dt.tz_localize(tz, ambiguous="NaT", nonexistent="NaT").dt.tz_convert("UTC")
    raw["px"] = raw["price"].map(_num)
    start = None
    rows = []
    for _, g in raw.groupby("trade number", sort=False):
        ent, ex = g[g["type"].str.startswith("Entry")], g[g["type"].str.startswith("Exit")]
        if ent.empty:
            continue
        e = ent.iloc[0]
        x = ex.iloc[0] if len(ex) else None
        closed = x is not None and pd.notna(x["t"])
        pnl, cum, pct = _num(e["net pnl usd"]), _num(e["cumulative pnl usd"]), _num(e["cumulative pnl %"])
        if start is None and pct:
            start = round(cum / (pct / 100), -2)  # the starting balance, from the first trade
        rows.append({
            "symbol": e["symbol"], "d": 1 if "long" in e["type"] else -1, "qty": _num(e["size (qty)"]),
            "entry_time": e["t"], "entry": e["px"], "entry_oid": str(e["order id"]),
            "exit_time": x["t"] if closed else pd.NaT, "exit": x["px"] if closed else float("nan"),
            "exit_oid": str(x["order id"]) if closed else "",
            "pnl": pnl if closed else float("nan"), "cum": cum,
        })
    t = pd.DataFrame(rows)
    t["balance_before"] = (start or 0.0) + t["cum"] - t["pnl"].fillna(0.0)
    return t.sort_values("entry_time", kind="stable").reset_index(drop=True)


def build_from_trade_history(hist: pd.DataFrame, orders: pd.DataFrame | None = None,
                             activity: pd.DataFrame | None = None) -> pd.DataFrame:
    """Trades from the trade history; stops, targets and order types from the other exports where they reach."""
    by_id = orders.drop_duplicates("oid").set_index("oid") if orders is not None else None
    minute = pd.Timedelta(seconds=61)  # the trade history is only precise to the minute
    rows = []
    for h in hist.itertuples():
        d, closed = h.d, pd.notna(h.exit_time)
        points = d * (h.exit - h.entry) if closed else float("nan")
        row = {
            "symbol": h.symbol, "direction": "buy" if d > 0 else "sell", "qty": h.qty, "entry_time": h.entry_time,
            "entry": h.entry, "exit_time": h.exit_time, "exit": h.exit, "stop": float("nan"), "target": float("nan"),
            "stop_final": float("nan"), "stop_trailed": False, "entry_fills": 1, "entry_type": None,
            "exit_reason": "unknown" if closed else "open", "pnl": h.pnl, "balance_before": h.balance_before,
            "points": points,
        }
        first_fill, start = h.entry, h.entry_time - minute
        if by_id is not None:
            if h.entry_oid in by_id.index:
                o = by_id.loc[h.entry_oid]
                first_fill = o["fill"] if pd.notna(o["fill"]) else h.entry
                start = min(o["placed"], o["closed"]) - minute  # a resting order carries its bracket from placement
                row.update(entry_time=o["closed"], entry_type="stop order" if "stop" in o["type"] else o["type"])
            if closed and h.exit_oid in by_id.index:
                row["exit_reason"] = _reason(by_id.loc[h.exit_oid, "type"])
            so = orders[orders["symbol"] == h.symbol]
            sa = activity[activity["symbol"] == h.symbol] if activity is not None else None
            end = h.exit_time + minute if closed else pd.Timestamp("2200-01-01", tz="UTC")
            if len(so) or (sa is not None and len(sa)):
                row.update(_protection(so, sa, d, h.entry, start, end, first_fill))
        # money per point, from the trade's own profit (handles pairs not quoted in USD)
        rate = h.pnl / (points * h.qty) if closed and points and h.qty else float("nan")
        row.update(_risk(row, d, rate))
        rows.append(row)
    out = pd.DataFrame(rows, columns=TRADE_COLUMNS)
    out["instrument"] = out["symbol"].map(_instrument)
    return out.sort_values("entry_time", kind="stable").reset_index(drop=True)


def _reason(order_type: str) -> str:
    return "stop" if "stop" in order_type else "target" if ("limit" in order_type or "profit" in order_type) else "manual"


def _instrument(symbol: str) -> str | None:
    try:
        return resolve(symbol).name
    except KeyError:
        return None


def _protection(orders: pd.DataFrame, act: pd.DataFrame | None, d: int, entry: float,
                start: pd.Timestamp, end: pd.Timestamp, first_fill: float) -> dict:
    """Stop and target for a position held from `start` to `end`."""
    b = orders[orders["bracket"] & (orders["d"] == -d) & (orders["placed"] >= start) & (orders["placed"] <= end)
               & (orders["closed"] <= end + _NEAR)].sort_values("placed", kind="stable")
    stops = b.loc[b["type"].str.contains("stop"), "stop"].dropna()
    targets = b.loc[b["type"].str.contains("limit|profit"), "limit"].dropna()
    final = stops.iloc[-1] if len(stops) else float("nan")
    first, target = final, targets.iloc[-1] if len(targets) else float("nan")
    if act is not None and len(act):  # the activity log knows the stop the trade started with
        a = act[(act["time"] >= start) & (act["time"] <= end)]
        if a["stop"].notna().any():
            first = a["stop"].dropna().iloc[0]
            final = a["stop"].dropna().iloc[-1] if pd.isna(final) else final
        if pd.isna(target) and a["target"].notna().any():
            target = a["target"].dropna().iloc[-1]
    # A stop on the winning side of the average entry, or of the first fill, was moved there
    # later (typically to break-even after adding); the stop the trade started with is unknown.
    worst = min(d * entry, d * first_fill)
    trailed = pd.notna(final) and d * final >= worst
    initial = first if pd.notna(first) and d * first < worst else float("nan")
    return {"stop": initial, "stop_final": final, "stop_trailed": bool(trailed or (pd.notna(first) and first != final)),
            "target": target if pd.notna(target) and d * (target - entry) > 0 else float("nan")}


def _risk(row: dict, d: int, rate: float) -> dict:
    risk = d * (row["entry"] - row["stop"]) if pd.notna(row.get("stop")) else float("nan")
    ok = pd.notna(risk) and risk > 0
    cash = risk * row["qty"] * rate if ok else float("nan")
    return {
        "planned_rr": d * (row["target"] - row["entry"]) / risk if ok and pd.notna(row.get("target")) else float("nan"),
        "r": row["points"] / risk if ok and pd.notna(row.get("points")) else float("nan"),
        "risk_pct": 100 * cash / row["balance_before"] if ok and pd.notna(row.get("balance_before")) else float("nan"),
    }


def import_files(paths: list[str | Path], tz: str = "UTC") -> pd.DataFrame:
    """Build the trade list from whichever TradingView exports are given."""
    found: dict[str, Path] = {}
    for p in paths:
        p = Path(p)
        for f in sorted(p.glob("*.csv")) if p.is_dir() else [p]:
            found.setdefault(kind_of(f), f)
    base = _from_exports(found, paths, tz) if {"trades", "orders"} & set(found) else None
    if "executions" not in found:
        if base is None:
            raise ValueError(_NO_EXPORT + ", ".join(str(p) for p in paths)
                             + "\n  In TradingView: Trading Panel -> account menu -> Export data.")
        return base
    # the fill list read through the TradingView connection: newer trades the exports lack
    fills = build_trades(read_executions(found["executions"]))
    return fills if base is None else merge_trades(base, fills)


_NO_EXPORT = "No Trade history or Order history export found among: "


def _from_exports(found: dict[str, Path], paths, tz: str) -> pd.DataFrame:
    orders = read_orders(found["orders"], tz) if "orders" in found else None
    activity = read_activity(found["activity"], tz) if "activity" in found else None
    if "trades" in found:  # the most complete source: every trade with both times
        return build_from_trade_history(read_trade_history(found["trades"], tz), orders, activity)
    if orders is None:
        raise ValueError(_NO_EXPORT + ", ".join(str(p) for p in paths)
                         + "\n  In TradingView: Trading Panel -> account menu -> Export data.")
    if "balance" not in found:
        return build_trades(orders)
    return build_from_balance(orders, read_balance(found["balance"], tz), activity)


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
    when = closed["exit_time"].dropna()
    lines = [
        f"{len(closed)} closed trades, {when.min():%d %b %Y} to {when.max():%d %b %Y}",
        f"  win rate {wins.mean():.0%}   buys {(closed['direction'] == 'buy').sum()}   sells {(closed['direction'] == 'sell').sum()}",
    ]
    timed = closed["entry_time"].notna()
    if not timed.all():
        lines.append(f"  entry time known for {timed.sum()}; the other {(~timed).sum()} closed before the order "
                     "history in this export begins")
    if "pnl" in closed and closed["pnl"].notna().any():
        w, l = closed.loc[wins, "pnl"], closed.loc[~wins, "pnl"]
        lines.append(f"  average win {w.mean():,.0f}   average loss {l.mean():,.0f}   net {closed['pnl'].sum():+,.0f}")
    have_r = closed["r"].notna()
    if have_r.any():
        r = closed.loc[have_r, "r"]
        lines.append(f"  with a starting stop on record: {have_r.sum()} trades, average {r.mean():+.2f}R, total {r.sum():+.1f}R")
    else:
        lines.append("  no stop-loss orders found, so results cannot be expressed in R")
    lines.append("  by symbol: " + ", ".join(f"{s} {n}" for s, n in closed["symbol"].value_counts().items()))
    unknown = closed.loc[closed["instrument"].isna(), "symbol"].unique()
    if len(unknown):
        lines.append(f"  not recognised (add to icc/config.py to include them): {', '.join(unknown)}")
    still = trades[trades["exit_reason"] == "open"]
    for t in still.itertuples():
        lines.append(f"  still open: {t.direction} {t.symbol} from {t.entry:,.2f}")
    return "\n".join(lines)
