"""Check the options in experiments/astra.py on the months they were not built on.

    python -m experiments.holdout          (uses the cached hourly candles)

The options were written and compared on candles before 1 April 2026. This replays each one
over the whole history and reports trades entered before and after that date separately,
after spread. Only the "after" column is a fair test.
"""
from __future__ import annotations

from dataclasses import replace

import pandas as pd

from icc import engine, validate
from icc.config import DEFAULT_WATCHLIST, Config, resolve
from icc.data import CACHE_DIR, load_csv

from .astra import END, VARIANTS


def closed_trades(candles: dict[str, pd.DataFrame], cfg: Config) -> pd.DataFrame:
    rows = []
    for name, df in candles.items():
        rows += [t for t in engine.run(df, resolve(name), cfg).trades if t["status"] == "closed"]
    return validate.with_costs(pd.DataFrame(rows))


def line(r: pd.Series) -> str:
    if r.empty:
        return "no trades"
    band = validate.bootstrap(r)
    return (f"{len(r):4d} trades  win {(r > 0).mean():4.0%}  avg {r.mean():+.2f}R  total {r.sum():+6.1f}R  "
            f"range {band['low']:+.2f} to {band['high']:+.2f}")


def main() -> None:
    base = Config.load()
    candles = {name: load_csv(CACHE_DIR / f"{name}_1H.csv") for name in DEFAULT_WATCHLIST}
    last = max(df.index[-1] for df in candles.values())
    print(f"Built on candles before {END:%d %b %Y}; checked on {END:%d %b %Y} to {last:%d %b %Y}. After spread.")
    for label, changes in VARIANTS.items():
        trades = closed_trades(candles, replace(base, **changes))
        after = trades[trades.time >= END]
        print(f"\n{label}")
        print("  before:", line(trades[trades.time < END].r_net))
        print("  AFTER: ", line(after.r_net))
        print("  after, by market: " + "  ".join(f"{s} {g.r_net.mean():+.2f}R ({len(g)})" for s, g in after.groupby("symbol")))


if __name__ == "__main__":
    main()
