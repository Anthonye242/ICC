"""Which entries do better? Features of every entry candidate against neutral outcomes.

    python -m experiments.entry_features   (cached hourly candles; entries before 1 April 2026 only)

Outcomes that do not depend on the stop: the move in the trade's direction 72 hours later, in
4H candle ranges, and a neutral trade (stop 1.5 x 4H ATR, target 3R, not gated). With eleven
features, two outcomes and two reads, a few p-values near 0.02 are expected from luck alone.
"""
import numpy as np, pandas as pd
from .exits import END, atrs, candles
from icc import cli, engine
from icc.config import Config, resolve


def pivots(h, l, k=5):
    """Confirmed swing highs/lows: (index_confirmed, price)."""
    n = len(h); out = []
    for i in range(k, n - k):
        if h[i] == h[i - k:i + k + 1].max():
            out.append((i + k, h[i]))
        if l[i] == l[i - k:i + k + 1].min():
            out.append((i + k, l[i]))
    return np.array(out) if out else np.zeros((0, 2))


def build(read, C):
    cfg = Config.load(cli.READS[read][0])
    rows = []
    for s, df in C.items():
        a1, a4 = atrs(df)
        H, L, Cl = df["high"].to_numpy(), df["low"].to_numpy(), df["close"].to_numpy()
        idx = df.index
        piv = pivots(H, L, 5)
        sma = df["close"].rolling(480).mean().to_numpy()
        a4v = a4.to_numpy(); a4med = a4.rolling(24 * 60).median().to_numpy()
        hi20 = df["high"].rolling(480).max().to_numpy(); lo20 = df["low"].rolling(480).min().to_numpy()
        absch = np.abs(np.diff(Cl, prepend=Cl[0])); cs = np.cumsum(absch)
        res = engine.run(df, resolve(s), cfg)
        for e in res.events:
            if not (e["type"] == "entry" or (e["type"] == "skipped" and e.get("reason") == engine.IN_TRADE)):
                continue
            i = idx.searchsorted(e["time"]); j = i - 1
            if j < 24 * 60 or i + 72 >= len(idx):
                continue
            d = 1 if e["direction"] == "buy" else -1
            A = a4v[j]; entry = float(e["entry"]); level = float(e["indication_level"])
            ii = idx.searchsorted(e["indication_time"]) - 1
            # touches: earlier swing points close to the broken level, in the 30 days before the break
            p = piv[(piv[:, 0] < ii - 1) & (piv[:, 0] > ii - 720)] if len(piv) else piv
            touches = int((np.abs(p[:, 1] - level) <= 0.25 * A).sum()) if len(p) else 0
            net = Cl[j] - Cl[j - 96]; path = cs[j] - cs[j - 96]
            er = d * net / path if path > 0 else 0.0
            rng = hi20[j] - lo20[j]
            pos = (entry - lo20[j]) / rng if rng > 0 else 0.5
            row = dict(symbol=s, time=e["time"], d=d, taken=e["type"] == "entry",
                       touches=touches, er=er, leg=abs(float(e["indication_extreme"]) - level) / A,
                       retrace=float(e.get("retrace") or np.nan), risk_a4=abs(entry - float(e["stop"])) / A,
                       corr_h=(e["time"] - e["indication_time"]).total_seconds() / 3600,
                       session=e["session"], align=int(e["bias_trend"] == d) + int(e["setup_trend"] == d) + int(e["entry_trend"] == d),
                       bias_ok=int(e["bias_trend"] == d), setup_ok=int(e["setup_trend"] == d), entry_ok=int(e["entry_trend"] == d),
                       vol=A / a4med[j] if a4med[j] > 0 else np.nan, ext_ma=d * (entry - sma[j]) / A,
                       rpos=pos if d > 0 else 1 - pos, dow=e["time"].dayofweek, hour=e["time"].hour,
                       creator_a4=abs(entry - float(e["creator"])) / A)
            for hrs in (24, 72):
                row[f"f{hrs}"] = d * (Cl[min(j + hrs, len(Cl) - 1)] - entry) / A
            # neutral trade: 1.5 x 4H ATR stop, 3R target, ungated
            stop, tgt = entry - d * 1.5 * A, entry + d * 4.5 * A
            hi, lo = H[i:i + 24 * 60], L[i:i + 24 * 60]
            adv, fav = (lo, hi) if d > 0 else (hi, lo)
            sh = np.flatnonzero(d * (adv - stop) <= 0); th = np.flatnonzero(d * (fav - tgt) >= 0)
            si = sh[0] if len(sh) else 10**9; ti = th[0] if len(th) else 10**9
            row["r3"] = -1.0 if si <= ti and si < 10**9 else 3.0 if ti < 10**9 else d * (Cl[min(i + 24 * 60, len(Cl)) - 1] - entry) / (1.5 * A)
            rows.append(row)
    return pd.DataFrame(rows).sort_values("time").reset_index(drop=True)


def perm_p(x, y, n=2000, seed=1):
    """Two-sided permutation p for Spearman correlation."""
    x, y = pd.Series(x).rank().to_numpy(), pd.Series(y).rank().to_numpy()
    obs = np.corrcoef(x, y)[0, 1]
    rng = np.random.default_rng(seed)
    cnt = sum(abs(np.corrcoef(x, rng.permutation(y))[0, 1]) >= abs(obs) for _ in range(n))
    return obs, (cnt + 1) / (n + 1)


if __name__ == "__main__":
    C = candles()
    NUM = ["touches", "er", "leg", "retrace", "risk_a4", "corr_h", "align", "vol", "ext_ma", "rpos", "creator_a4"]
    for read in ("4h", "daily"):
        F = build(read, C)
        D = F[F.time < END]
        print(f"\n===== {read} read, discovery only: {len(D)} candidates. overall f24 {D.f24.mean():+.3f}  f72 {D.f72.mean():+.3f}  r3 {D.r3.mean():+.3f} (win {100*(D.r3>0).mean():.0f}%) =====")
        print(f"{'feature':<11} {'rho f72':>8} {'p':>6} | {'rho r3':>7} {'p':>6} | terciles low/mid/high: f72 then r3 | halves rho(f72)")
        half = D.time.iloc[len(D) // 2]
        for f in NUM:
            x = D[[f, "f72", "r3", "time"]].dropna()
            r1, p1 = perm_p(x[f], x.f72); r2, p2 = perm_p(x[f], x.r3)
            try:
                q = pd.qcut(x[f].rank(method="first"), 3, labels=["lo", "mid", "hi"])
            except Exception:
                q = None
            t1 = "/".join(f"{v:+.2f}" for v in x.groupby(q, observed=True).f72.mean()) if q is not None else ""
            t2 = "/".join(f"{v:+.2f}" for v in x.groupby(q, observed=True).r3.mean()) if q is not None else ""
            ha = np.corrcoef(x[x.time < half][f].rank(), x[x.time < half].f72.rank())[0, 1]
            hb = np.corrcoef(x[x.time >= half][f].rank(), x[x.time >= half].f72.rank())[0, 1]
            print(f"{f:<11} {r1:+8.3f} {p1:6.3f} | {r2:+7.3f} {p2:6.3f} | {t1}  ;  {t2} | {ha:+.2f}/{hb:+.2f}")
        for f in ("session", "d", "bias_ok", "setup_ok", "entry_ok", "symbol", "dow"):
            g = D.groupby(f).agg(n=("r3", "size"), f72=("f72", "mean"), r3=("r3", "mean"), win=("r3", lambda v: 100 * (v > 0).mean()))
            print(f"-- by {f}: " + "  ".join(f"{k}: n={int(r.n)} f72 {r.f72:+.2f} r3 {r.r3:+.2f} win {r.win:.0f}%" for k, r in g.iterrows()))
