"""Which ICC read fires where the trader actually entered, and is that more than chance?

    python -m experiments.match_reads          (needs data/my_trades.csv and cached candles)

For each setup timeframe a small grid of settings is replayed and scored by how many of the
trader's swing entries (held 12 hours or more) have a signal in the same direction within 12
hours. Chance level: every market's signals are slid by a random whole number of weeks and
the best of the grid is counted again, so picking the best setting is allowed for.
Prints totals only; no individual trade is shown.
"""
from __future__ import annotations

import itertools
from dataclasses import replace

import numpy as np
import pandas as pd

from icc import learn, trades as trades_mod
from icc.config import Config, resolve
from icc.data import CACHE_DIR, load_csv

GRID = {"setup_swing": [2, 3, 5], "entry_swing": [2, 3], "trigger": ["either", "structure", "reclaim"],
        "min_retrace": [0.25, 0.4]}
TOL = pd.Timedelta(hours=12)


def swing_entries(path: str = "data/my_trades.csv", min_hold_hours: float = 12.0):
    tr = trades_mod.load_trades(path)
    tr = tr[tr["instrument"].notna() & tr["entry_time"].notna()]
    held = tr["exit_time"].fillna(pd.Timestamp.now(tz="UTC")) - tr["entry_time"]
    tr = tr[held >= pd.Timedelta(hours=min_hold_hours)]
    candles = {n: load_csv(CACHE_DIR / f"{n}_1H.csv") for n in tr["instrument"].unique()}
    first = tr["instrument"].map({n: df.index[0] for n, df in candles.items()})
    tr = tr[tr["entry_time"] > first + pd.Timedelta(days=30)]
    mine = {n: [(r.entry_time, 1 if r.direction == "buy" else -1) for r in g.itertuples()]
            for n, g in tr.groupby("instrument")}
    return mine, candles


def matched(mine, sigs, shift=None) -> set:
    """The trader's entries that have a same-direction signal within the tolerance."""
    out = set()
    for n, my in mine.items():
        move = pd.Timedelta(weeks=shift[n]) if shift else pd.Timedelta(0)
        s = [(t + move, d) for t, d in sigs[n]]
        out |= {(n, t, d) for t, d in my if any(d == sd and abs(t - st) <= TOL for st, sd in s)}
    return out


def main() -> None:
    mine, candles = swing_entries()
    total = sum(len(v) for v in mine.values())
    base = Config.load()
    rng = np.random.default_rng(2)
    weeks = [w for w in range(-8, 9) if w]
    best = {}
    for setup_tf in ("4H", "1D"):
        runs = []
        for combo in itertools.product(*GRID.values()):
            kw = dict(zip(GRID, combo))
            cfg = replace(base, setup_tf=setup_tf, **kw)
            sigs = {n: learn._signals(candles[n], resolve(n), cfg) for n in mine}
            runs.append((len(matched(mine, sigs)), kw, sigs))
        top = max(runs, key=lambda r: r[0])
        null = []
        for _ in range(300):
            shift = {n: int(rng.choice(weeks)) for n in mine}
            null.append(max(len(matched(mine, sigs, shift)) for _, _, sigs in runs))
        best[setup_tf] = matched(mine, top[2])
        print(f"{setup_tf} setup, 1H entry: best setting {top[1]} matches {top[0]} of {total}; "
              f"by chance {np.mean(null):.1f} (95% of the time at most {np.percentile(null, 95):.0f})")
    print(f"Daily read matches {len(best['1D'] - best['4H'])} entries the 4H read does not; "
          f"together {len(best['1D'] | best['4H'])} of {total}.")


if __name__ == "__main__":
    main()
