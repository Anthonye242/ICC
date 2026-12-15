"""Do the checklist's three checks still separate good trades from bad ones?

    python -m experiments.checklist_review                     (all trades in data/my_trades.csv)
    python -m experiments.checklist_review --since 2026-12-16  (only trades taken after that date)

Run it after a fresh export (python -m icc import-trades ...). For each closed trade it works
out the three checks as they stood at the entry (1H trend from candles closed before it), and
the result in units of the 4H candle range at entry, from the entry and exit prices. It prints
totals only, to your terminal; nothing is written to the repo.
"""
from __future__ import annotations

import argparse

import pandas as pd

from icc import checklist, engine, trades as trades_mod
from icc.config import Config, resolve
from icc.data import CACHE_DIR, get_candles, load_csv


def review(trades: pd.DataFrame, cfg: Config, refresh: bool) -> pd.DataFrame:
    rows, candles = [], {}
    step = pd.Timedelta(hours=1)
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
        if len(seen) < 300:
            continue
        st = engine.run(seen, resolve(r.instrument), cfg, now=r.entry_time).state
        atr = st["atr"][cfg.setup_tf]
        c = checklist.checks(st, r.direction, cfg.entry_tf, when=r.entry_time)
        d = 1 if r.direction == "buy" else -1
        rows.append({**{k: c[k] for k in ("market_ok", "turned_ok", "hours_ok", "passed")},
                     "won": r.points > 0, "result": d * (r.exit - r.entry) / atr if atr > 0 else float("nan")})
    return pd.DataFrame(rows)


def line(g: pd.DataFrame, name: str) -> str:
    if g.empty:
        return f"  {name:34s} no trades"
    return (f"  {name:34s} {len(g):4d} trades  won {g.won.mean():4.0%}  average {g.result.mean():+.2f}  "
            f"total {g.result.sum():+6.1f}")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--trades", default="data/my_trades.csv")
    p.add_argument("--since", help="only trades entered on or after this date (YYYY-MM-DD)")
    p.add_argument("--offline", action="store_true", help="use cached candles only")
    a = p.parse_args()
    t = trades_mod.load_trades(a.trades)
    t = t[t.instrument.notna() & t.entry_time.notna() & t.exit.notna() & t.points.notna()]
    if a.since:
        t = t[t.entry_time >= pd.Timestamp(a.since, tz="America/New_York")]
    R = review(t.reset_index(drop=True), Config.load(), refresh=not a.offline)
    if R.empty:
        print("No closed trades to review.")
        return
    print(f"{len(R)} closed trades" + (f" since {a.since}" if a.since else "") +
          ". Result = move from entry to exit, in 4H candle ranges.")
    print(line(R, "all"))
    print("By number of checks passed:")
    for k in (3, 2, 1, 0):
        print(line(R[R.passed == k], f"{k} of 3"))
    print("Each check on its own (passed / failed):")
    for col, name in (("market_ok", "market"), ("turned_ok", "1H turned your way"), ("hours_ok", "London/New York hours")):
        print(line(R[R[col]], f"{name}: passed"))
        print(line(R[~R[col]], f"{name}: failed"))
    if len(R) < 40:
        print("Fewer than 40 trades: too few to tell a real difference from luck yet.")


if __name__ == "__main__":
    main()
