"""The method as taught: setup on the 1H (or 4H), entry on the 15m, structural stop and target.

    python -m experiments.taught_15m

Yahoo keeps only 60 days of 15-minute candles, so the long test is bitcoin alone (two years
of 15m candles from Binance's public archive, downloaded to data/cache/btc15m on first run);
the other five markets get a 60-day pilot. Exploratory: nothing here was held back.
"""
import glob, io, urllib.request, zipfile
from pathlib import Path
from dataclasses import replace
import numpy as np, pandas as pd
from icc import engine, validate
from icc.config import Config, resolve
from icc.data import get_candles

D = Path("data/cache/btc15m")
MONTHS = pd.period_range("2024-10", "2026-11", freq="M")


def download() -> None:
    D.mkdir(parents=True, exist_ok=True)
    for m in MONTHS:
        f = D / f"BTCUSDT-15m-{m}.zip"
        if not f.exists():
            urllib.request.urlretrieve(f"https://data.binance.vision/data/spot/monthly/klines/BTCUSDT/15m/{f.name}", f)


download()
frames = []
for f in sorted(glob.glob(str(D / "*.zip"))):
    with zipfile.ZipFile(f) as z:
        raw = pd.read_csv(io.BytesIO(z.read(z.namelist()[0])), header=None)
    ts = raw[0].astype("int64")
    unit = "us" if ts.iloc[0] > 10**14 else "ms"
    frames.append(pd.DataFrame({"open": raw[1], "high": raw[2], "low": raw[3], "close": raw[4], "volume": raw[5]}).set_index(pd.to_datetime(ts, unit=unit, utc=True)))
btc = pd.concat(frames).sort_index(); btc = btc[~btc.index.duplicated()].astype(float)
print("BTC 15m:", len(btc), btc.index[0], "->", btc.index[-1])

base = Config.load()
TAUGHT = dict(entry_tf="15m", break_mode="close", trigger="structure", tp_mode="indication", min_rr=1.0, stop_buffer_atr=0.1)
VARS = {
    "A 1H setup, 15m entry, target extreme":            dict(TAUGHT, setup_tf="1H", bias_tf="4H", setup_swing=5, entry_swing=3, bias_swing=5),
    "B same, London/NY only, 4H must not oppose":       dict(TAUGHT, setup_tf="1H", bias_tf="4H", setup_swing=5, entry_swing=3, bias_swing=5, london_ny_only=True, bias_filter="aligned"),
    "C 1H setup, 15m entry, target 3R":                 dict(TAUGHT, setup_tf="1H", bias_tf="4H", setup_swing=5, entry_swing=3, bias_swing=5, tp_mode="rr", tp_rr=3.0),
    "D 4H setup, 15m entry, target extreme":            dict(TAUGHT, setup_tf="4H", bias_tf="1D", setup_swing=5, entry_swing=3, bias_swing=3),
    "E 4H setup, 15m entry, target 3R, min RR 2":       dict(TAUGHT, setup_tf="4H", bias_tf="1D", setup_swing=5, entry_swing=3, bias_swing=3, tp_mode="rr", tp_rr=3.0, min_rr=2.0),
    "F 4H setup, 1H entry (today's timeframes), same":  dict(TAUGHT, entry_tf="1H", setup_tf="4H", bias_tf="1D", setup_swing=5, entry_swing=3, bias_swing=3),
}
def stat(t, spread):
    if not len(t): return "no trades"
    r = t.r - spread / t.risk.abs()
    half = t.time.sort_values().iloc[len(t)//2]
    b = validate.bootstrap(r)
    return (f"n={len(t):4d} win {100*(r>0).mean():3.0f}%  avg {r.mean():+.3f}R (before spread {t.r.mean():+.3f})  range {b['low']:+.2f}..{b['high']:+.2f}  "
            f"halves {r[t.time<half].mean():+.2f}/{r[t.time>=half].mean():+.2f}  median rr {t.rr.median():.1f}  spread costs {(spread/t.risk.abs()).mean():.2f}R")
def run(df, sym, changes):
    cfg = replace(base, **changes)
    d = df if changes["entry_tf"] == "15m" else df.resample("1h").agg({"open":"first","high":"max","low":"min","close":"last","volume":"sum"}).dropna()
    res = engine.run(d, resolve(sym), cfg)
    return pd.DataFrame([t for t in res.trades if t["status"] == "closed"])
print("\n== BTC, two years of 15m candles (Binance), spread assumed 30 ==")
for k, v in VARS.items():
    t = run(btc, "BTCUSD", v); print(f"{k:<50} {stat(t, 30.0)}")
print("\n== The other five markets, last 60 days of 15m candles (Yahoo): a small pilot ==")
pool = {k: [] for k in VARS}
for sym in ("XAUUSD", "XAGUSD", "GBPJPY", "EURUSD", "GBPUSD"):
    df = get_candles(resolve(sym), "15m", refresh=True)
    for k, v in VARS.items():
        t = run(df, sym, v)
        if len(t): t = t.assign(cost=validate.SPREAD[sym] / t.risk.abs()); pool[k].append(t)
for k, L in pool.items():
    if not L: print(k, "no trades"); continue
    t = pd.concat(L); r = t.r - t.cost; b = validate.bootstrap(r)
    print(f"{k:<50} n={len(t):4d} win {100*(r>0).mean():3.0f}%  avg {r.mean():+.3f}R (before spread {t.r.mean():+.3f})  range {b['low']:+.2f}..{b['high']:+.2f}  spread costs {t.cost.mean():.2f}R")
