"""Learn from your own trades.

Two questions are answered:

1. Which version of the mechanical rules fires where you actually entered?
   A grid of rule settings is replayed over the same candles and scored by how
   well its signals coincide with your entries (same symbol, same direction,
   within a few hours).
2. What were you doing at each entry, in ICC terms? For every trade the engine
   is replayed up to the moment you entered, and the state it sees is recorded:
   which phase the 4H setup was in, whether the timeframes agreed, where your
   stop and target sat relative to the correction low and the indication high.

The result is a profile (the settings the scanner then uses) and a report.
"""
from __future__ import annotations

import itertools
import json
from dataclasses import replace
from pathlib import Path

import pandas as pd

from . import engine
from .config import Config, resolve
from .data import get_candles, tf_minutes

GRID = {
    "setup_swing": [2, 3, 5],
    "entry_swing": [2, 3],
    "break_mode": ["wick", "close"],
    "trigger": ["structure", "reclaim", "either"],
    "min_retrace": [0.15, 0.25, 0.4],
}
MIN_TRADES = 10  # below this the sample is too small to change settings on


def _signals(df: pd.DataFrame, inst, cfg: Config) -> list[tuple[pd.Timestamp, int]]:
    res = engine.run(df, inst, replace(cfg, min_rr=0.0, bias_filter="off"), now=df.index[-1] + pd.Timedelta(days=1))
    return [(e["time"], 1 if e["direction"] == "buy" else -1) for e in res.events if e["type"] in ("entry", "skipped")]


def _match(mine: list[tuple[pd.Timestamp, int]], sigs: list[tuple[pd.Timestamp, int]], tol: pd.Timedelta) -> tuple[int, int, int]:
    """(my trades with a signal nearby, signals in my active window, signals with one of my trades nearby)."""
    if not mine:
        return 0, 0, 0
    lo, hi = min(t for t, _ in mine) - tol, max(t for t, _ in mine) + tol
    window = [(t, d) for t, d in sigs if lo <= t <= hi]
    hit_mine = sum(any(d == sd and abs(t - st) <= tol for st, sd in window) for t, d in mine)
    hit_sigs = sum(any(d == sd and abs(t - st) <= tol for t, d in mine) for st, sd in window)
    return hit_mine, len(window), hit_sigs


def calibrate(trades: pd.DataFrame, candles: dict[str, pd.DataFrame], base: Config, tol_hours: float) -> pd.DataFrame:
    tol = pd.Timedelta(hours=tol_hours)
    mine = {
        name: [(r.entry_time, 1 if r.direction == "buy" else -1) for r in g.itertuples()]
        for name, g in trades.groupby("instrument")
    }
    rows = []
    keys = list(GRID)
    for combo in itertools.product(*GRID.values()):
        cfg = replace(base, **dict(zip(keys, combo)))
        a = b = c = 0
        for name, my in mine.items():
            x, y, z = _match(my, _signals(candles[name], resolve(name), cfg), tol)
            a, b, c = a + x, b + y, c + z
        recall = a / len(trades)
        precision = c / b if b else 0.0
        f1 = 2 * recall * precision / (recall + precision) if recall + precision else 0.0
        rows.append({**dict(zip(keys, combo)), "your_trades_matched": a, "signals": b,
                     "recall": recall, "precision": precision, "score": f1})
    return pd.DataFrame(rows).sort_values(["score", "recall"], ascending=False).reset_index(drop=True)


def price_gap(trades: pd.DataFrame, candles: dict[str, pd.DataFrame], cfg: Config) -> pd.Series:
    """Candle price minus your broker's price at the time of each trade.

    The candles can come from a different market than the one you trade (gold futures
    versus spot gold), and the gap drifts over time. It is measured from your own fills:
    the middle of the candle a fill happened in, minus the fill price, taking the median
    over your fills within ten days. Your prices plus this gap are comparable to levels
    found on the candles.
    """
    step = pd.Timedelta(minutes=tf_minutes(cfg.entry_tf))
    out = pd.Series(0.0, index=trades.index)
    for name, g in trades.groupby("instrument"):
        df = candles[name]
        mid = ((df["high"] + df["low"]) / 2).to_numpy()
        pts = pd.concat([g[["entry_time", "entry"]].set_axis(["t", "px"], axis=1),
                         g[["exit_time", "exit"]].set_axis(["t", "px"], axis=1)]).dropna()
        i = df.index.searchsorted(pts["t"], side="right") - 1
        ok = (i >= 0) & (pts["t"].to_numpy() < (df.index[i.clip(0)] + step).to_numpy())
        pts = pts[ok].assign(gap=mid[i[ok]] - pts["px"].to_numpy()[ok])
        for k, t in g["entry_time"].items():
            near = pts.loc[(pts["t"] - t).abs() <= pd.Timedelta(days=10), "gap"]
            out[k] = (near if len(near) >= 2 else pts["gap"]).median() if len(pts) else 0.0
    return out.fillna(0.0)


def context(trades: pd.DataFrame, candles: dict[str, pd.DataFrame], cfg: Config) -> pd.DataFrame:
    """What the engine saw at the moment of each of your entries."""
    step = pd.Timedelta(minutes=tf_minutes(cfg.entry_tf))
    trades = trades.assign(gap=price_gap(trades, candles, cfg))
    for col in ("entry", "stop", "target"):  # into candle prices
        trades[col] = trades[col] + trades["gap"]
    rows = []
    for r in trades.itertuples():
        df = candles[r.instrument]
        seen = df[df.index + step <= r.entry_time]
        if len(seen) < 300:
            continue  # not enough history before this trade to judge structure
        st = engine.run(seen, resolve(r.instrument), cfg, now=r.entry_time).state
        d = 1 if r.direction == "buy" else -1
        s = st["by_direction"][r.direction]  # the setup in your direction, if the engine had one
        live = bool(s) and s["phase"] in ("indication", "correction", "entered")
        atr = st["atr"][cfg.entry_tf]
        row = {
            "entry_time": r.entry_time, "instrument": r.instrument, "direction": r.direction,
            "session": engine.session_of(r.entry_time), "weekday": r.entry_time.day_name(),
            "won": (r.points > 0) if pd.notna(r.points) else float("nan"), "r": r.r, "gap": r.gap,
            **{f"agree_{tf}": v == d for tf, v in st["trend"].items()},
            "setup_same_direction": live,
            "phase": s["phase"] if live else "none",
        }
        if not live:
            s = None
        if s:
            row["past_level"] = d * (r.entry - s["indication_level"]) > 0
            ce = s["correction_extreme"]
            if pd.notna(r.stop) and ce is not None and atr > 0:
                row["stop_beyond_correction_atr"] = d * (ce - r.stop) / atr
                row["stop_beyond_creator_atr"] = d * (s["creator"] - r.stop) / atr
            room = d * (s["indication_extreme"] - r.entry)
            if pd.notna(r.target) and room > 0:
                row["target_vs_extreme"] = d * (r.target - r.entry) / room
        rows.append(row)
    return pd.DataFrame(rows)


def suggest(base: Config, best: pd.Series, trades: pd.DataFrame, ctx: pd.DataFrame) -> tuple[Config, list[str]]:
    cfg = replace(base, **{k: best[k].item() if hasattr(best[k], "item") else best[k] for k in GRID})
    notes = [f"Rule settings that best coincide with your entries: " + ", ".join(f"{k}={getattr(cfg, k)}" for k in GRID)]
    if "stop_beyond_creator_atr" in ctx and ctx["stop_beyond_creator_atr"].notna().sum() >= 5:
        near_corr = ctx["stop_beyond_correction_atr"].abs().median()
        near_creator = ctx["stop_beyond_creator_atr"].abs().median()
        if near_creator < near_corr:
            cfg = replace(cfg, stop_mode="creator")
            notes.append("Your stops sit nearer the creator than the correction low, so stop_mode is set to creator.")
        else:
            notes.append("Your stops sit nearest the correction low, matching the default stop_mode.")
    rr = trades["planned_rr"].dropna()
    if len(rr) >= 5:
        beyond = ctx.get("target_vs_extreme", pd.Series(dtype=float)).dropna()
        if len(beyond) >= 5 and beyond.median() > 1.15:
            cfg = replace(cfg, tp_mode="rr", tp_rr=round(float(rr.median()), 1))
            notes.append(f"Your targets usually sit beyond the indication extreme; target set to your median {cfg.tp_rr}R.")
        cfg = replace(cfg, min_rr=max(0.5, int(float(rr.quantile(0.2)) * 2) / 2))
        notes.append(f"Minimum reward:risk set to {cfg.min_rr} (four in five of your trades planned at least that).")
    col = f"agree_{cfg.bias_tf}"
    if col in ctx and len(ctx) >= MIN_TRADES and ctx[col].mean() >= 0.85:
        cfg = replace(cfg, bias_filter="require")
        notes.append(f"{ctx[col].mean():.0%} of your trades went with the {cfg.bias_tf} trend, so it is now required.")
    return cfg, notes


def _rate(mask: pd.Series) -> str:
    return f"{mask.mean():.0%} ({int(mask.sum())}/{len(mask)})" if len(mask) else "-"


def _winrate_split(ctx: pd.DataFrame, mask: pd.Series, yes: str, no: str) -> str:
    a, b = ctx[mask], ctx[~mask]
    part = lambda name, g: (f"{name}: {len(g)} trades, {g['won'].astype(float).mean():.0%} won"
                            if g["won"].notna().any() else f"{name}: {len(g)} trades" if len(g) else f"{name}: none")
    return f"{part(yes, a)}; {part(no, b)}"


def write_report(path: Path, trades: pd.DataFrame, table: pd.DataFrame, ctx: pd.DataFrame, cfg: Config,
                 notes: list[str], tol_hours: float, applied: bool) -> None:
    best = table.iloc[0]
    L = ["# What your trades say", ""]
    done = trades[trades["points"].notna()]
    L.append(f"{len(trades)} trades with a known entry time, {trades['entry_time'].min():%d %b %Y} to "
             f"{trades['entry_time'].max():%d %b %Y}. {(done['points'] > 0).mean():.0%} of the {len(done)} closed ones "
             "ended in profit.")
    if len(trades) < MIN_TRADES:
        L += ["", f"**Only {len(trades)} trades: too few to tune on.** The settings below were left at the rulebook "
                  "defaults; treat every percentage here as an anecdote."]
    L += ["", "## How closely the mechanical rules reproduce your entries", "",
          f"A signal counts as matching one of your trades when it is the same direction within {tol_hours:g} hours.", "",
          f"- Best settings matched **{int(best.your_trades_matched)} of {len(trades)}** of your trades "
          f"({best.recall:.0%}).",
          f"- Over the same period those settings fired {int(best.signals)} signals; {best.precision:.0%} of them were "
          "ones you took.", "", "Top settings:", "",
          "| " + " | ".join(list(GRID) + ["matched", "signals", "score"]) + " |",
          "|" + "---|" * (len(GRID) + 3)]
    for r in table.head(5).itertuples():
        L.append("| " + " | ".join(str(getattr(r, k)) for k in GRID)
                 + f" | {r.your_trades_matched} | {r.signals} | {r.score:.2f} |")
    if len(ctx):
        L += ["", "## Your entries in ICC terms", "",
              f"- A {cfg.setup_tf} setup in your direction was live at entry: {_rate(ctx['setup_same_direction'])}",
              "- Phase of that setup when you entered: "
              + ", ".join(f"{k} {v}" for k, v in ctx["phase"].value_counts().items())]
        for tf in (cfg.bias_tf, cfg.setup_tf, cfg.entry_tf):
            L.append(f"- Went with the {tf} trend: {_rate(ctx[f'agree_{tf}'])}")
        all_agree = ctx[[f"agree_{tf}" for tf in (cfg.setup_tf, cfg.entry_tf)]].all(axis=1)
        L.append(f"- {cfg.setup_tf} and {cfg.entry_tf} both agreeing: "
                 + _winrate_split(ctx, all_agree, "aligned", "not aligned"))
        if "past_level" in ctx:
            pl = ctx["past_level"].dropna().astype(bool)
            L.append(f"- Entered beyond the indication level (rather than before price reclaimed it): {_rate(pl)}")
        L += ["", "| Session | Trades | Won |", "|---|---|---|"]
        for name, g in ctx.groupby("session"):
            L.append(f"| {name} | {len(g)} | {g['won'].astype(float).mean():.0%} |")
        for col, label in (("stop_beyond_correction_atr", "Stop distance beyond the correction low/high"),
                           ("target_vs_extreme", "Target distance as a multiple of the distance to the indication extreme")):
            if col in ctx and ctx[col].notna().any():
                unit = " ATR" if col.endswith("atr") else "x"
                L.append(f"\n{label}: median {ctx[col].median():.2f}{unit} over {ctx[col].notna().sum()} trades.")
    L += ["", "## Settings " + ("now in use" if applied else "suggested (not applied)"), ""] + [f"- {n}" for n in notes]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(L) + "\n")


def learn(trades: pd.DataFrame, base: Config | None = None, tol_hours: float = 12.0, refresh: bool = True,
          candles: dict[str, pd.DataFrame] | None = None, out_dir: Path = Path("."), force: bool = False,
          min_hold_hours: float = 0.0) -> dict:
    base = base or Config()
    trades = trades[trades["instrument"].notna() & trades["entry_time"].notna()].reset_index(drop=True)
    skipped_short = 0
    if min_hold_hours > 0:
        # Learn only from trades that were held: closed trades held at least this long. A trade
        # still open counts once it has been open that long.
        end = trades["exit_time"].fillna(pd.Timestamp.now(tz="UTC"))
        held = (end - trades["entry_time"]) >= pd.Timedelta(hours=min_hold_hours)
        skipped_short = int((~held).sum())
        trades = trades[held].reset_index(drop=True)
        if trades.empty:
            raise ValueError(f"No trades were held for {min_hold_hours:g} hours or more.")
    if trades.empty:
        raise ValueError("No usable trades: none of the symbols were recognised.")
    if candles is None:
        candles = {n: get_candles(resolve(n), base.entry_tf, refresh=refresh) for n in trades["instrument"].unique()}
    first = {n: df.index[0] for n, df in candles.items()}
    covered = trades["entry_time"] > trades["instrument"].map(first) + pd.Timedelta(days=30)
    dropped = int((~covered).sum())
    trades = trades[covered].reset_index(drop=True)
    if trades.empty:
        raise ValueError("All trades are older than the candle history available (about two years of hourly data).")

    table = calibrate(trades, candles, base, tol_hours)
    best = table.iloc[0]
    grid_cfg = replace(base, **{k: best[k].item() if hasattr(best[k], "item") else best[k] for k in GRID})
    ctx = context(trades, candles, grid_cfg)
    cfg, notes = suggest(base, best, trades, ctx)
    apply = force or len(trades) >= MIN_TRADES
    if dropped:
        notes.append(f"{dropped} trades were older than the available candle history and were left out.")
    if min_hold_hours > 0:
        notes.append(f"Learned only from trades held at least {min_hold_hours:g} hours; "
                     f"{skipped_short} shorter trades were left out.")
    write_report(out_dir / "reports" / "learn_report.md", trades, table, ctx, cfg, notes, tol_hours, apply)
    if apply:
        (out_dir / "profile.json").write_text(json.dumps({
            "config": cfg.to_dict(),
            "learned_from": {"trades": len(trades), "matched": int(table.iloc[0].your_trades_matched),
                             "score": float(table.iloc[0].score), "tolerance_hours": tol_hours,
                             "min_hold_hours": min_hold_hours},
        }, indent=2) + "\n")
    return {"config": cfg, "table": table, "context": ctx, "notes": notes, "applied": apply, "trades": len(trades)}
