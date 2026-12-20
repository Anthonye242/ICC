"""Do the checklist's three checks still separate good trades from bad ones?

    python -m experiments.checklist_review --since 2026-12-16

Kept for the old command line; the review itself now lives in `icc/review.py` and is run with
`python -m icc review`, which prints the same checklist totals plus trend, holding time and
busy days. Totals only, to your terminal; nothing is written to the repo.
"""
from __future__ import annotations

import argparse

from icc import review, trades as trades_mod
from icc.config import Config


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--trades", default="data/my_trades.csv")
    p.add_argument("--since", help="only trades entered on or after this date (YYYY-MM-DD)")
    p.add_argument("--offline", action="store_true", help="use cached candles only")
    a = p.parse_args()
    cfg = Config.load()
    t = review.closed_since(trades_mod.load_trades(a.trades), a.since)
    print(review.report(review.score(t, cfg, refresh=not a.offline), cfg, a.since))


if __name__ == "__main__":
    main()
