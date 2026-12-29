"""Stops and exits: every entry candidate of a read, replayed under other stops and targets.

    python -m experiments.exits            (uses the cached hourly candles)
    python -m experiments.exits --since 2026-12-21 --refresh
                                           (only the written-down exits, on entries from that
                                            day: the paper test's entries under both exits)

Candidates are the engine's entries plus the ones it skipped only because its own ledger was
in a trade. Each stop/target pair is simulated on the 1H candles after the entry (stop first
when one candle touches both), then gated to one trade per market at a time. Results are in R
of the variant's own risk, after spread.

Entries before 1 April 2026 were used to look around (the full table). Two variants and two
comparisons were then written down and read once on the later months (the short table).
"""
import argparse

import numpy as np
import pandas as pd
from icc import cli, engine, validate
from icc.config import Config, resolve, DEFAULT_WATCHLIST
from icc.data import CACHE_DIR, get_candles, load_csv

END = pd.Timestamp("2026-04-01", tz="UTC")   # discovery before, check after
HORIZON = 24 * 60                             # bars: a trade still open after this is marked to market


def candles(refresh=False):
    if refresh:
        return {s: get_candles(resolve(s), "1H", refresh=True) for s in DEFAULT_WATCHLIST}
    return {s: load_csv(CACHE_DIR / f"{s}_1H.csv") for s in DEFAULT_WATCHLIST}


def atrs(df):
    h, l, c = df["high"], df["low"], df["close"]
    tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
    a1 = tr.rolling(14).mean()
    r4 = h.rolling(4).max() - l.rolling(4).min()
    a4 = r4.rolling(56).mean()
    return a1, a4


def candidates(read, C):
    cfg = Config.load(cli.READS[read][0])
    rows = []
    for s, df in C.items():
        a1, a4 = atrs(df)
        res = engine.run(df, resolve(s), cfg)
        idx = df.index
        for e in res.events:
            if e["type"] == "entry" or (e["type"] == "skipped" and e.get("reason") == engine.IN_TRADE):
                i = idx.searchsorted(e["time"])          # first bar after the entry bar closed
                j = i - 1
                if j < 60 or i >= len(idx):
                    continue
                rows.append(dict(symbol=s, time=e["time"], i=i, d=1 if e["direction"] == "buy" else -1,
                                 entry=float(e["entry"]), stop=float(e["stop"]), creator=float(e["creator"]),
                                 corr=float(e["correction_extreme"]), ext=float(e["indication_extreme"]),
                                 level=float(e["indication_level"]), a1=float(a1.iloc[j]), a4=float(a4.iloc[j]),
                                 session=e["session"], bias=e["bias_trend"], setup=e["setup_trend"],
                                 etrend=e["entry_trend"], retrace=e.get("retrace"), taken=e["type"] == "entry"))
    return pd.DataFrame(rows).sort_values("time").reset_index(drop=True)


def stop_price(c, mode):
    d, e = c.d, c.entry
    if mode == "base":
        return c.stop
    if mode.startswith("corr+"):
        return c.corr - d * float(mode[5:]) * c.a1
    if mode == "creator":
        return c.creator - d * 0.1 * c.a1
    if mode.startswith("floor"):                          # the base stop, but never closer than k x 4H ATR
        k = float(mode[5:])
        return e - d * max(d * (e - c.stop), k * c.a4)
    if mode.startswith("atr"):
        return e - d * float(mode[3:]) * c.a4
    raise ValueError(mode)


def target_price(c, mode, risk):
    d, e = c.d, c.entry
    if mode.endswith("R"):
        return e + d * float(mode[:-1]) * risk
    if mode == "ext":
        return c.ext
    if mode == "base":                                    # the price today's profile aims at
        return e + d * 5.4 * d * (e - c.stop)
    raise ValueError(mode)


def simulate(c, H, L, Cl, stop, target, hours=None, be_at=None):
    """-> (r, bars_held). r in units of |entry - stop|."""
    d, e = c.d, c.entry
    risk = d * (e - stop)
    if risk <= 0 or d * (target - e) <= 0:
        return np.nan, 0
    end = min(len(H), c.i + (hours if hours else HORIZON))
    hi, lo = H[c.i:end], L[c.i:end]
    adverse, favour = (lo, hi) if d > 0 else (hi, lo)
    s_hit = np.flatnonzero(d * (adverse - stop) <= 0)
    t_hit = np.flatnonzero(d * (favour - target) >= 0)
    si = s_hit[0] if len(s_hit) else 10**9
    ti = t_hit[0] if len(t_hit) else 10**9
    if be_at is not None:                                 # stop to entry once price has moved be_at x risk
        b_hit = np.flatnonzero(d * (favour - (e + d * be_at * risk)) >= 0)
        if len(b_hit) and b_hit[0] < min(si, ti):
            after = np.flatnonzero(d * (adverse[b_hit[0] + 1:] - e) <= 0)
            bi = b_hit[0] + 1 + after[0] if len(after) else 10**9
            if bi < ti and bi < si:
                return 0.0, int(bi) + 1
            if bi < ti:                                   # original stop cannot come first once at break-even
                return 0.0, int(bi) + 1
            si = 10**9 if ti < 10**9 else si
    if si <= ti and si < 10**9:
        return -1.0, int(si) + 1
    if ti < 10**9:
        return d * (target - e) / risk, int(ti) + 1
    n = end - c.i
    return d * (Cl[end - 1] - e) / risk, n


def run_variant(cand, C, stop_mode, target_mode, hours=None, be_at=None, gate=True):
    arrs = {s: (df["high"].to_numpy(), df["low"].to_numpy(), df["close"].to_numpy()) for s, df in C.items()}
    busy_until = {}
    out = []
    for c in cand.itertuples():
        if gate and busy_until.get(c.symbol, -1) >= c.i:
            continue
        H, L, Cl = arrs[c.symbol]
        stop = stop_price(c, stop_mode)
        risk = c.d * (c.entry - stop)
        if not np.isfinite(risk) or risk <= 0:
            continue
        r, held = simulate(c, H, L, Cl, stop, target_price(c, target_mode, risk), hours, be_at)
        if np.isnan(r):
            continue
        cost = validate.SPREAD[c.symbol] / risk
        busy_until[c.symbol] = c.i + held - 1
        out.append(dict(symbol=c.symbol, time=c.time, r=r - cost, gross=r, held=held, risk_a4=risk / c.a4,
                        session=c.session, d=c.d, bias=c.bias, setup=c.setup))
    return pd.DataFrame(out)


def stats(t):
    if t.empty:
        return dict(n=0)
    r = t.r
    half = t.time.sort_values().iloc[len(t) // 2]
    by = t.groupby("symbol").r.mean()
    return dict(n=len(t), win=round(100 * (r > 0).mean()), avg=round(r.mean(), 3), total=round(r.sum(), 1),
                h1=round(t[t.time < half].r.mean(), 2), h2=round(t[t.time >= half].r.mean(), 2),
                mk_pos=int((by > 0).sum()), held_med=int(t.held.median()), risk_a4=round(t.risk_a4.median(), 2))


def fmt(label, s):
    if not s.get("n"):
        return f"{label:<34} no trades"
    return (f"{label:<34} n={s['n']:4d} win {s['win']:3d}%  avg {s['avg']:+.3f}R  total {s['total']:+7.1f}R  "
            f"halves {s['h1']:+.2f}/{s['h2']:+.2f}  mkts+ {s['mk_pos']}/6  held {s['held_med']:4d}h  risk {s['risk_a4']:.2f} ATR4H")


STOPS = ("base", "corr+0.5", "corr+1.0", "creator", "floor1.0", "floor1.5", "atr1.0", "atr1.5", "atr2.0")
TARGETS = ("1R", "2R", "3R", "5.4R", "ext")
CHECKED = (("today: structural stop, 5.4R", "base", "5.4R"), ("stop 2 x 4H ATR, target 1R", "atr2.0", "1R"),
           ("stop 2 x 4H ATR, target 2R", "atr2.0", "2R"), ("today's stop, target = indication extreme", "base", "ext"))


def since(day: str, refresh: bool) -> None:
    """The written-down exits on entries from `day` on: too few trades to judge, enough to compare."""
    C, start = candles(refresh), pd.Timestamp(day, tz="UTC")
    for read in ("4h", "daily"):
        cand = candidates(read, C)
        print(f"\n===== {read} read: entries from {start:%d %b %Y} (candles to {max(df.index[-1] for df in C.values()):%d %b %H:%M} UTC) =====")
        for label, sm, tm in CHECKED:
            t = run_variant(cand, C, sm, tm)
            g = t[t.time >= start]
            print(fmt(label[:34], stats(g)) if len(g) else f"{label[:34]:<34} no trades")


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--since", help="only the written-down exits, on entries from this day (UTC)")
    p.add_argument("--refresh", action="store_true", help="download the latest candles first")
    a = p.parse_args()
    if a.since:
        return since(a.since, a.refresh)
    C = candles(a.refresh)
    for read in ("4h", "daily"):
        cand = candidates(read, C)
        print(f"\n===== {read} read: {len(cand)} candidates, {(cand.time < END).sum()} before {END:%d %b %Y} =====")
        print("-- looked at freely: entries before", f"{END:%d %b %Y}")
        for sm in STOPS:
            for tm in TARGETS:
                t = run_variant(cand, C, sm, tm)
                print(fmt(f"stop {sm:<9} target {tm}", stats(t[t.time < END])))
        print("-- written down first, then read once: entries from", f"{END:%d %b %Y}")
        for label, sm, tm in CHECKED:
            t = run_variant(cand, C, sm, tm)
            g = t[t.time >= END]
            band = validate.bootstrap(g.r)
            print(fmt(label[:34], stats(g)), f" range {band['low']:+.2f}..{band['high']:+.2f}")


if __name__ == "__main__":
    main()
