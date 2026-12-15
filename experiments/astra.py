"""Replay the fixed ICC comparisons with python -m experiments.astra --offline."""
from __future__ import annotations

import argparse
from dataclasses import replace

import numpy as np
import pandas as pd

from icc import engine, validate
from icc.config import DEFAULT_WATCHLIST, Config, resolve
from icc.data import CACHE_DIR, load_csv

END = pd.Timestamp("2026-04-01", tz="UTC")  # exclusive for hourly candle opens
VARIANTS = {
    "Profile": {},
    "Structure": {"trigger": "structure"},
    "Pivot": {"confirm_pullback": True},
    "Depth": {"require_depth": True},
    "Alignment": {"bias_filter": "aligned"},
    "Sessions": {"london_ny_only": True},
    "Breakeven": {"breakeven_at_extreme": True},
    "Structure + pivot": {"trigger": "structure", "confirm_pullback": True},
}


def replay(candles: dict[str, pd.DataFrame], cfg: Config) -> tuple[pd.DataFrame, int]:
    trades = []
    open_count = 0
    for name, df in candles.items():
        result = engine.run(df, resolve(name), cfg, now=END)
        for trade in result.trades:
            if trade["status"] == "closed":
                trades.append(trade)
            else:
                open_count += 1
    closed = validate.with_costs(pd.DataFrame(trades).sort_values("time", kind="stable"))
    return closed, open_count


def monthly_difference(profile: pd.DataFrame, candidate: pd.DataFrame) -> np.ndarray:
    """Paired bootstrap of the difference in mean net R, keeping markets together."""
    start = min(profile.time.min(), candidate.time.min()).normalize().replace(day=1)
    months = pd.date_range(start, END, freq="MS", inclusive="left")
    draws = np.random.default_rng(1).integers(len(months), size=(10_000, len(months)))

    def means(frame):
        grouped = frame.groupby(pd.Grouper(key="time", freq="MS")).r_net.agg(["sum", "count"])
        blocks = grouped.reindex(months, fill_value=0)
        return blocks["sum"].to_numpy()[draws].sum(axis=1) / blocks["count"].to_numpy()[draws].sum(axis=1)

    return np.percentile(means(candidate) - means(profile), [2.5, 97.5])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true", required=True, help="read cached hourly CSVs only")
    parser.parse_args()
    base = Config.load()
    if base.entry_tf != "1H":
        parser.error("This comparison needs a profile with hourly entries.")
    candles = {}
    for name in DEFAULT_WATCHLIST:
        # Read directly so even a missing cache cannot trigger a download.
        df = load_csv(CACHE_DIR / f"{name}_1H.csv")
        candles[name] = df[df.index < END]

    results = {label: replay(candles, replace(base, **changes)) for label, changes in VARIANTS.items()}
    profile, _ = results["Profile"]
    print("Rules | Closed | Open | Net wins | Gross mean | Net mean | 95% net | Total net | 95% change")
    for label, (closed, opened) in results.items():
        stats = validate.summarize(closed.r_net)
        ci = validate.bootstrap(closed.r_net)
        lo, hi = monthly_difference(profile, closed)
        print(f"{label} | {len(closed)} | {opened} | {stats['win_rate']:.1%} | {closed.r.mean():+.3f} | "
              f"{stats['avg_r']:+.3f} | {ci['low']:+.3f} to {ci['high']:+.3f} | {stats['total_r']:+.1f} | "
              f"{lo:+.3f} to {hi:+.3f}")

    for label, (closed, _) in results.items():
        held = closed.exit_time - closed.time
        print(f"\n{label} — median hold {held.median()}, at least 12h {(held >= pd.Timedelta(hours=12)).mean():.1%}, "
              f"mean cost {closed.cost_r.mean():.3f}R")
        print("  Group | Closed | Net mean | 95% net")
        half = closed.time.dt.year.astype(str) + " H" + ((closed.time.dt.month - 1) // 6 + 1).astype(str)
        for key in (closed.symbol, half):
            for group, trades in closed.groupby(key):
                band = validate.bootstrap(trades.r_net)
                print(f"  {group} | {len(trades)} | {trades.r_net.mean():+.3f} | "
                      f"{band['low']:+.3f} to {band['high']:+.3f}")
        other = closed[closed.symbol != "XAUUSD"]
        print(f"  Gold total {closed.r_net.sum() - other.r_net.sum():+.1f}R, other markets "
              f"{other.r_net.mean():+.3f}R/trade over {len(other)}")

    # How much independent evidence distinguishes the two structure rules?
    keys = ["symbol", "direction", "time"]
    structure = results["Structure"][0].set_index(keys).r_net
    proposed = results["Structure + pivot"][0].set_index(keys).r_net
    print(f"\nShared entries: {len(structure.index.intersection(proposed.index))}")
    for name, first, second in [("Structure", structure, proposed), ("Structure + pivot", proposed, structure)]:
        unique = first[~first.index.isin(second.index)]
        print(f"{name} only: {len(unique)} entries, {unique.sum():+.1f}R net")


if __name__ == "__main__":
    main()
