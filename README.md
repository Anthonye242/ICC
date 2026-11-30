# ICC trading agent

An agent for the **ICC** strategy (Indication, Correction, Continuation) as taught
by SCI / Trades By Sci, set up for a **Daily → 4H → 1H** stack on gold, silver,
forex pairs and BTC.

It does four things:

1. **Knows the rules.** [docs/ICC_RULEBOOK.md](docs/ICC_RULEBOOK.md) is the strategy in
   Sci's own words (from his videos) and the exact mechanical version the code uses.
2. **Finds setups and alerts you** — in TradingView ([pine/ICC_Alerts.pine](pine/ICC_Alerts.pine))
   or from the command line / on a schedule (`python -m icc scan`).
3. **Learns from your trades.** Give it your TradingView Paper Trading history and it
   tunes the rules to the trades you actually took, and tells you what your winners
   and losers had in common.
4. **Paper trades** the result so you can compare its trades with yours before any
   real money is involved. There is no live-order code in this repo.

## Quick start

```bash
pip install -r requirements.txt
python -m icc scan              # where each market stands right now
python -m icc scan --all        # ...including indications and corrections in the last 24h
python -m icc backtest          # replay the rules over ~2 years of hourly candles
python -m pytest                # the test suite
```

Default watchlist: `XAUUSD XAGUSD EURUSD GBPUSD BTCUSD`. Pass other symbols after any
command (`python -m icc scan USDJPY BTCUSD`); any six-letter forex pair works.

## Teach it your trades

1. In TradingView open the **Trading Panel** with your **Paper Trading** account.
2. Open the account menu in that panel and choose **Export data…**, pick **History**,
   and export. You get a CSV with every order: symbol, side, type, quantity, fill
   price, status, placing time, closing time.
3. Put the file in this folder and run:

```bash
python -m icc import-trades paper-history.csv --tz America/New_York   # the timezone your chart shows
python -m icc learn
```

`import-trades` pairs the fills into round-trip trades and attaches the stop-loss and
take-profit orders that protected each one. `learn` then:

- replays 108 versions of the rules and keeps the one whose signals best coincide
  with your entries (same market, same direction, within 12 hours);
- replays the engine up to the moment of each of your entries and records what it
  saw: which ICC phase the 4H setup was in, whether Daily / 4H / 1H agreed, where
  your stop and target sat relative to the correction low and the indication high;
- writes the tuned settings to `profile.json` (used by every command from then on)
  and a plain-language write-up to `reports/learn_report.md`.

With fewer than 10 usable trades it reports but changes nothing. Hourly candle history
goes back about two years, so older trades are left out.

## Alerts

**In TradingView (recommended).** It runs on TradingView's servers against the same
price feed as your chart.

1. Pine Editor → paste [pine/ICC_Alerts.pine](pine/ICC_Alerts.pine) → *Add to chart*, on a **1H** chart.
2. Create an alert → Condition: **ICC** → **Any alert() function call**. Messages carry
   entry, stop, target and reward:risk. Repeat per symbol.
3. After `learn`, copy the values from `profile.json` into the indicator's inputs.

**From this repo.** `python -m icc scan --notify` sends new events to Telegram
(`TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`) and/or Discord (`DISCORD_WEBHOOK_URL`), each
only once. [.github/workflows/icc-scan.yml](.github/workflows/icc-scan.yml) runs it hourly
on GitHub once you switch it on (instructions at the top of that file).

## Paper trading

```bash
python -m icc paper --equity 10000 --risk 1   # opens the ledger now; rerun any time to update
python -m icc paper --reset --since 2026-11-01
```

The ledger lists every trade the agent has taken since the start date with its result
in R and in money at a fixed risk per trade. Because the engine never uses a candle
before it closes, rerunning it later gives the same trades it would have alerted live.

## What the numbers say so far

`python -m icc backtest` with the rulebook defaults, Feb 2024 – Nov 2026, five markets:
281 trades, 40% winners, average planned reward:risk 1.7, **+0.01R per trade before
spread and commission** — break-even, i.e. slightly negative after costs. The textbook
rules on their own are not a proven edge. What the mechanical version leaves out is
discretion: which setups to skip, when to hold past the first target. That is what the
`learn` step is there to capture from your own history.

## Good to know

- **Gold and silver candles are futures (GC, SI) from Yahoo Finance**, used as a free
  stand-in for spot XAUUSD / XAGUSD. Structure and timing match; absolute prices sit
  above spot. Use the TradingView indicator for exact levels on your broker's feed,
  or pass your own candles.
- 4H and daily candles are built from hourly ones, anchored like TradingView: 17:00
  New York for forex and metals, 00:00 UTC for crypto.
- The Pine script mirrors `icc/engine.py` but could not be compiled outside
  TradingView. If the Pine Editor reports an error, the message and line number are
  enough to fix it.
- Results are in R (1R = the amount risked on a trade). Position sizing and broker
  execution are deliberately not included yet.

## Layout

```
docs/ICC_RULEBOOK.md   the strategy and its mechanical translation
icc/engine.py          the ICC state machine (indication → correction → continuation)
icc/data.py            candles (Yahoo Finance or CSV), timeframe building
icc/trades.py          TradingView Paper Trading history → trades
icc/learn.py           tuning the rules to your trades
icc/cli.py             scan, backtest, paper, import-trades, learn
pine/ICC_Alerts.pine   TradingView indicator with alerts
tests/                 synthetic-data tests, including a no-lookahead check
```
