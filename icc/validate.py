"""Does the rule set hold up on data it was not tuned on?

Three checks, all on the same candles the backtest uses:

1. Walk-forward. History is cut into windows. In each training window the
   setting combination with the best average R is picked; it then trades the
   next window, which it has never seen. Joining those unseen windows gives an
   honest estimate of what "tune on the past, trade the future" earns. The
   current profile is scored on the same unseen windows for comparison.
2. Bootstrap. The profile's trades are resampled thousands of times to see how
   wide the range of its average R is, and how often it comes out above zero.
3. Costs. Each trade pays an assumed typical spread, converted to R with that
   trade's stop distance, so tight-stop trades pay more.

The engine never looks ahead, so running each combination once over all of history
and slicing its trades by entry time is the same as running it window by window.
"""
from __future__ import annotations

import itertools
import os
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace

import numpy as np
import pandas as pd

from . import engine
from .config import Config, resolve

# Combinations searched in each training window. The current profile is one of them.
GRID = {
    "setup_swing": [3, 5],
    "entry_swing": [2, 3],
    "break_mode": ["wick", "close"],
    "trigger": ["structure", "reclaim", "either"],
    "min_retrace": [0.25, 0.4],
    "target": [("indication", 0.0), ("rr", 2.0), ("rr", 3.0), ("rr", 5.4)],
    "min_rr": [1.0, 2.0],
}

# Typical spread in price units (an assumption, roughly a retail ECN feed such as FXPRO).
SPREAD = {"XAUUSD": 0.30, "XAGUSD": 0.03, "GBPJPY": 0.025, "EURUSD": 0.00008, "GBPUSD": 0.00012,
          "USDJPY": 0.012, "BTCUSD": 30.0, "ETHUSD": 2.0}


def combo_config(base: Config, combo: dict) -> Config:
    c = dict(combo)
    tp_mode, tp_rr = c.pop("target")
    return replace(base, tp_mode=tp_mode, tp_rr=tp_rr if tp_mode == "rr" else base.tp_rr, **c)


def combo_name(combo: dict) -> str:
    tp_mode, tp_rr = combo["target"]
    tgt = "indication" if tp_mode == "indication" else f"{tp_rr:g}R"
    return (f"setup {combo['setup_swing']}, entry {combo['entry_swing']}, {combo['break_mode']} break, "
            f"{combo['trigger']} trigger, retrace {combo['min_retrace']:g}, target {tgt}, min RR {combo['min_rr']:g}")


def combos() -> list[dict]:
    keys = list(GRID)
    return [dict(zip(keys, v)) for v in itertools.product(*GRID.values())]


def profile_combo(cfg: Config) -> dict:
    return {"setup_swing": cfg.setup_swing, "entry_swing": cfg.entry_swing, "break_mode": cfg.break_mode,
            "trigger": cfg.trigger, "min_retrace": cfg.min_retrace,
            "target": (cfg.tp_mode, cfg.tp_rr if cfg.tp_mode == "rr" else 0.0), "min_rr": cfg.min_rr}


def with_costs(trades: pd.DataFrame) -> pd.DataFrame:
    """Add r_net: R after paying one spread per trade (entry plus exit)."""
    t = trades.copy()
    spread = t["symbol"].map(SPREAD).fillna(0.0)
    t["cost_r"] = spread / t["risk"].abs()
    t["r_net"] = t["r"] - t["cost_r"]
    return t


_CANDLES: dict = {}


def _init(candles):
    global _CANDLES
    _CANDLES = candles


def _run_combo(args) -> pd.DataFrame:
    i, base, combo = args
    cfg = combo_config(base, combo)
    rows = []
    for name, df in _CANDLES.items():
        for t in engine.run(df, resolve(name), cfg).trades:
            if t["status"] == "closed":
                rows.append({k: t[k] for k in ("symbol", "direction", "time", "exit_time", "r", "risk", "rr")})
    out = pd.DataFrame(rows, columns=["symbol", "direction", "time", "exit_time", "r", "risk", "rr"])
    out["combo"] = i
    return out


def grid_trades(candles: dict[str, pd.DataFrame], base: Config, workers: int | None = None) -> tuple[list[dict], pd.DataFrame]:
    """Every combination run over all of history: (combinations, one row per closed trade)."""
    cs = combos()
    p = profile_combo(base)
    if p not in cs:
        cs.append(p)
    with ProcessPoolExecutor(max_workers=workers or os.cpu_count(), initializer=_init, initargs=(candles,)) as ex:
        parts = list(ex.map(_run_combo, [(i, base, c) for i, c in enumerate(cs)], chunksize=4))
    return cs, with_costs(pd.concat(parts, ignore_index=True))


def summarize(r: pd.Series) -> dict:
    r = pd.Series(r, dtype=float)
    if r.empty:
        return {"trades": 0, "win_rate": np.nan, "avg_r": np.nan, "total_r": 0.0, "max_dd_r": 0.0}
    eq = r.cumsum()
    return {"trades": len(r), "win_rate": float((r > 0).mean()), "avg_r": float(r.mean()),
            "total_r": float(r.sum()), "max_dd_r": float((eq.cummax().clip(lower=0) - eq).max())}


def walk_forward(trades: pd.DataFrame, profile_id: int, train_days: int = 180, test_days: int = 60,
                 min_train_trades: int = 40, score_col: str = "r_net") -> tuple[pd.DataFrame, pd.DataFrame]:
    """Returns (one row per window, the trades taken in the unseen windows by the picked combinations)."""
    trades = trades.sort_values("time")
    start, end = trades["time"].min().normalize(), trades["time"].max()
    train, test = pd.Timedelta(days=train_days), pd.Timedelta(days=test_days)
    folds, picked = [], []
    t0 = start
    while t0 + train < end:
        tr_end, te_end = t0 + train, min(t0 + train + test, end + pd.Timedelta(seconds=1))
        # Only trades that had closed by the end of training are known then.
        known = trades[(trades["time"] >= t0) & (trades["exit_time"] < tr_end)]
        g = known.groupby("combo")[score_col].agg(["mean", "count"])
        g = g[g["count"] >= min_train_trades]
        if g.empty:
            t0 += test
            continue
        best = int(g["mean"].idxmax())
        unseen = trades[(trades["time"] >= tr_end) & (trades["time"] < te_end)]
        chosen = unseen[unseen["combo"] == best]
        prof = unseen[unseen["combo"] == profile_id]
        picked.append(chosen)
        folds.append({
            "train": f"{t0:%d %b %Y} - {tr_end:%d %b %Y}", "test": f"{tr_end:%d %b %Y} - {te_end:%d %b %Y}",
            "picked": best, "train_avg": g.loc[best, "mean"], "train_trades": int(g.loc[best, "count"]),
            "test_trades": len(chosen), "test_avg": chosen[score_col].mean() if len(chosen) else np.nan,
            "profile_trades": len(prof), "profile_avg": prof[score_col].mean() if len(prof) else np.nan,
        })
        t0 += test
    return pd.DataFrame(folds), (pd.concat(picked) if picked else trades.iloc[:0])


def bootstrap(r: pd.Series, n: int = 10_000, seed: int = 1) -> dict:
    """Range of the average R if the same kind of trades came in a different order and mix."""
    a = pd.Series(r, dtype=float).to_numpy()
    if a.size == 0:
        return {"low": np.nan, "high": np.nan, "p_above_zero": np.nan}
    means = np.random.default_rng(seed).choice(a, size=(n, a.size), replace=True).mean(axis=1)
    lo, hi = np.percentile(means, [2.5, 97.5])
    return {"low": float(lo), "high": float(hi), "p_above_zero": float((means > 0).mean())}
