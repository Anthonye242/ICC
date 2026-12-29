"""Review of the owner's own trades: do the checklist and a few habits still hold up?

    python -m icc review                      every closed trade in data/my_trades.csv
    python -m icc review --since 2026-12-01   only trades entered on or after that date

It reads the trade list `import-trades` wrote (from TradingView exports, the fill list read
through the TradingView connection, or both) and prints totals only, to the terminal.
Nothing is written to the repo. For each closed trade it works out, from candles closed
before the entry: the three checks, and whether the trade went with the 4H trend. Results are
in units of the 4H candle range (ATR) at entry, so position size plays no part:

  result    the move from entry to exit, in the trade's direction
  24h move  the move over the 24 hours after entry, whatever the exit was (entry quality)
"""
from __future__ import annotations

import pandas as pd

from . import checklist, engine
from .config import Config, resolve
from .data import CACHE_DIR, get_candles, load_csv, tf_minutes

MIN_GROUP = 15   # fewer trades than this in a group: no verdict
MIN_TOTAL = 40
BUSY = 3         # this many trades on one market in one New York day counts as a busy day


def score(trades: pd.DataFrame, cfg: Config, refresh: bool) -> pd.DataFrame:
    """One row per closed trade: the checks as they stood at the entry, and the outcome."""
    rows, candles = [], {}
    step = pd.Timedelta(minutes=tf_minutes(cfg.entry_tf))
    for r in trades.itertuples():
        if r.instrument not in candles:
            try:
                candles[r.instrument] = (get_candles(resolve(r.instrument), cfg.entry_tf, refresh=refresh) if refresh
                                         else load_csv(CACHE_DIR / f"{r.instrument}_{cfg.entry_tf}.csv"))
            except Exception:
                candles[r.instrument] = None
        df = candles[r.instrument]
        if df is None:
            continue
        seen = df[df.index + step <= r.entry_time]
        if len(seen) < 300 or r.entry_time - seen.index[-1] > pd.Timedelta(days=4):
            continue  # no candles up to this entry
        st = engine.run(seen, resolve(r.instrument), cfg, now=r.entry_time).state
        atr = st["atr"][cfg.setup_tf]
        if not atr or atr <= 0:
            continue
        c = checklist.checks(st, r.direction, cfg.entry_tf, when=r.entry_time)
        d = 1 if r.direction == "buy" else -1
        after = df[(df.index + step > r.entry_time) & (df.index + step <= r.entry_time + pd.Timedelta(hours=24))]
        full_day = len(after) and after.index[-1] + step >= r.entry_time + pd.Timedelta(hours=20)
        rows.append({
            **{k: c[k] for k in ("market_ok", "turned_ok", "hours_ok", "passed", "evening")},
            "stage": c["stage"] or "none",
            "instrument": r.instrument, "day": r.entry_time.tz_convert("America/New_York").date(),
            "with_trend": st["trend"].get(cfg.setup_tf) == d,
            "hold_h": (r.exit_time - r.entry_time).total_seconds() / 3600 if pd.notna(r.exit_time) else float("nan"),
            "won": r.points > 0, "result": d * (r.exit - r.entry) / atr,
            "move24": d * (after["close"].iloc[-1] - r.entry) / atr if full_day else float("nan"),
        })
    return pd.DataFrame(rows)


def _line(g: pd.DataFrame, name: str) -> str:
    if g.empty:
        return f"  {name:34s} no trades"
    m = g["move24"].dropna()
    tail = f"   24h move {m.mean():+.2f} ({(m > 0).mean():.0%} your way)" if len(m) else ""
    return (f"  {name:34s} {len(g):4d} trades  won {g.won.mean():4.0%}  average {g.result.mean():+.2f}  "
            f"total {g.result.sum():+6.1f}{tail}")


def report(R: pd.DataFrame, cfg: Config, since: str | None = None) -> str:
    if R.empty:
        return "No closed trades to review."
    tf = cfg.setup_tf
    L = [f"{len(R)} closed trades" + (f" since {since}" if since else "")
         + f". Result = move from entry to exit, in {tf} candle ranges; 24h move = the first day after entry.",
         _line(R, "all"), "", "Your three checks (market, London/New York hours, 1H turned your way):"]
    top, low = R[R.passed == 3], R[R.passed <= 1]
    L += [_line(top, "3 of 3"), _line(R[R.passed == 2], "2 of 3"), _line(low, "1 or none")]
    if min(len(top), len(low)) < MIN_GROUP:
        L.append(f"  verdict: none yet (needs {MIN_GROUP} trades in both the 3-of-3 and the 1-or-none group)")
    else:
        gap = top.result.mean() - low.result.mean()
        L.append(f"  verdict: 3 of 3 did {'better' if gap > 0 else 'no better'} than 1 or none ({gap:+.2f} per trade)")
    for col, name in (("market_ok", "market"), ("hours_ok", "London/New York hours"), ("turned_ok", "1H turned your way")):
        L += [_line(R[R[col]], f"{name}: passed"), _line(R[~R[col]], f"{name}: failed")]
    L += ["", f"With or against the {tf} trend at entry:",
          _line(R[R.with_trend], f"with the {tf} trend"), _line(R[~R.with_trend], f"against the {tf} trend"),
          "", "How long you held (short holds include trades stopped out quickly):",
          _line(R[R.hold_h < 4], "under 4 hours"), _line(R[(R.hold_h >= 4) & (R.hold_h < 12)], "4 to 12 hours"),
          _line(R[R.hold_h >= 12], "12 hours or longer")]
    L += ["", "Two notes to watch (found on trades up to December 2026, so only later trades can confirm them):",
          _line(R[R.evening], "6pm to 9pm New York entries"), _line(R[~R.evening], "all other hours"),
          _line(R[R.stage == checklist.PULLBACK], f"{tf} setup still in its pullback"),
          _line(R[R.stage == checklist.TRIGGERED], f"{tf} continuation already triggered"),
          _line(R[R.stage == "none"], f"no live {tf} setup your way")]
    per_day = R.groupby(["instrument", "day"])["result"].transform("size")
    busy = R[per_day >= BUSY]
    days = busy.groupby(["instrument", "day"]).ngroups
    L += ["", f"Busy days ({BUSY} or more trades on one market in a New York day): {days}",
          _line(busy, "trades on busy days"), _line(R[per_day < BUSY], "all other trades")]
    if len(R) < MIN_TOTAL:
        L.append(f"\nFewer than {MIN_TOTAL} trades: too few to tell a real difference from luck yet.")
    return "\n".join(L)


def closed_since(trades: pd.DataFrame, since: str | None) -> pd.DataFrame:
    t = trades[trades.instrument.notna() & trades.entry_time.notna() & trades.exit.notna() & trades.points.notna()]
    if since:
        t = t[t.entry_time >= pd.Timestamp(since, tz="America/New_York")]
    return t.reset_index(drop=True)
