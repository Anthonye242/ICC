"""Kronos second opinion: does Kronos's forecast agree with each ICC entry, and do agreeing trades do better?

Kronos (github.com/shiyu-coder/Kronos, MIT) is a pretrained candlestick forecaster. For every entry
it is given the 400 one-hour candles up to the entry (never the entry's next candle) and asked
for the next 24; "agree" means its forecast close 24 hours later is on the trade's side.

Setup (kept out of requirements.txt so the hourly job stays light):
    python -m venv kenv && kenv/bin/pip install -r experiments/requirements-kronos.txt \
        --extra-index-url https://download.pytorch.org/whl/cpu
    git clone --depth 1 https://github.com/shiyu-coder/Kronos kronos-src
Usage:
    kenv/bin/python experiments/kronos_filter.py kronos-src trades.pkl out.pkl [limit]
where trades.pkl holds trades with symbol, time (entry candle close), direction, r, r_net, risk
(e.g. from icc.validate.grid_trades). Only use entries after Kronos's release (Aug 2025), so its
training data cannot contain them.
"""
import sys, time, pickle
import numpy as np, pandas as pd, torch
sys.path.insert(0, sys.argv[1])          # Kronos source
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[1]))
from model import Kronos, KronosTokenizer, KronosPredictor
from icc.config import resolve
from icc.data import get_candles

trades_path, out_path = sys.argv[2], sys.argv[3]
limit = int(sys.argv[4]) if len(sys.argv) > 4 else 10**9
torch.set_num_threads(4); torch.manual_seed(0)
tok = KronosTokenizer.from_pretrained("NeoQuasar/Kronos-Tokenizer-base")
mdl = Kronos.from_pretrained("NeoQuasar/Kronos-small")
pred = KronosPredictor(mdl, tok, device="cpu", max_context=512)
LOOK, H = 400, 24
trades = pd.read_pickle(trades_path).head(limit)
candles = {}
rows = []
t0 = time.time()
for k, t in enumerate(trades.itertuples()):
    if t.symbol not in candles:
        candles[t.symbol] = get_candles(resolve(t.symbol), "1H", refresh=False)
    df = candles[t.symbol]
    # t.time is the close of the entry bar, i.e. the open time of the NEXT bar; take only bars opening before it.
    i = int(df.index.searchsorted(t.time, side="left"))
    if i < LOOK:
        continue
    hist = df.iloc[i - LOOK : i]
    assert hist.index[-1] < t.time
    x = hist[["open", "high", "low", "close"]].reset_index(drop=True)
    xt = pd.Series(hist.index.tz_localize(None))
    yt = pd.Series(pd.date_range(hist.index[-1].tz_localize(None) + pd.Timedelta(hours=1), periods=H, freq="1h"))
    f = pred.predict(df=x, x_timestamp=xt, y_timestamp=yt, pred_len=H, T=1.0, top_p=0.9, sample_count=5, verbose=False)
    entry = hist["close"].iloc[-1]
    d = 1 if t.direction == "buy" else -1
    move = f["close"].iloc[-1] - entry
    rows.append({"idx": t.Index, "symbol": t.symbol, "time": t.time, "direction": t.direction, "r": t.r, "r_net": t.r_net,
                 "risk": t.risk, "last_bar": hist.index[-1], "entry_bar_close": entry, "k_move": d * move, "k_move_r": d * move / t.risk, "k_agree": d * move > 0})
    if k % 25 == 0:
        print(k, f"{time.time()-t0:.0f}s", flush=True)
        pd.DataFrame(rows).to_pickle(out_path)
pd.DataFrame(rows).to_pickle(out_path)
print("done", len(rows), f"{time.time()-t0:.0f}s")
