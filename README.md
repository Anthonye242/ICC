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
python -m icc validate          # walk-forward, spread, luck and news checks (~4 minutes)
python -m icc scan --read daily  # the same, reading the ICC on the Daily instead of the 4H
python -m icc scan --read 1h     # the moves inside the 4H trend (a heads-up, not traded)
python -m icc check XAUUSD sell  # your pre-trade checklist for one market and direction
python -m icc review --since 2026-12-01   # your own trades against your checklist and habits
python -m pytest                # the test suite
```

Default watchlist: `XAUUSD XAGUSD GBPJPY EURUSD GBPUSD BTCUSD`. Pass other symbols after any
command (`python -m icc scan USDJPY BTCUSD`); any six-letter forex pair works.

## Teach it your trades

1. In TradingView open the **Trading Panel** on your **Paper Trading** account.
2. Account menu → **Export data…** and export **Trade history** (every trade with its entry
   and exit), plus **Order history** and **Activity log** (stops and targets). Put the files
   in `data/tradingview/`.

```bash
python -m icc import-trades data/tradingview     # times are read as US Eastern; change with --tz
python -m icc learn
```

`import-trades` works out which export each file is from its header. The trade history is
the list of trades. The order history and activity log only hold the most recent 50–100
rows, so they add the stop, target and order type to recent trades; the activity log tells
the stop a trade started with apart from where it was later moved. Futures symbols are
mapped to their market (`MGC1!` → gold, `MNQM2026` → Nasdaq).

`learn` then:

- replays 108 versions of the rules and keeps the one whose signals best coincide
  with your entries (same market, same direction, within 12 hours);
- replays the engine up to the moment of each of your entries and records what it
  saw: which ICC phase the 4H setup was in, whether Daily / 4H / 1H agreed, where
  your stop and target sat relative to the correction low and the indication high;
- writes the tuned settings to `profile.json` (used by every command from then on)
  and a plain-language write-up to `reports/learn_report.md`.

With fewer than 10 timed trades it reports but changes nothing. Hourly candle history
goes back about two years.

Your exports, `data/my_trades.csv` and `reports/` are git-ignored: this repository is
public and they are your account history. Only `profile.json` (settings) is committed.

### Review your week

```bash
python -m icc import-trades data/tradingview
python -m icc review --since 2026-12-01
```

`review` scores your closed trades, using only candles that had closed before each entry:
how many of your three checks each trade passed, whether it went with or against the 4H
trend, how long you held, and days with three or more trades on one market. Results are in
4H candle ranges, so position size plays no part, and the 24-hour move after each entry is
shown beside the result to separate your entries from your exits. It gives no verdict on the
checks until 15 trades sit in both the 3-of-3 and the 1-or-none group. Totals only, printed
to your terminal.

No export is needed for new trades. In a Claude session with the TradingView connection,
the paper account's fills can be read directly (read-only) and saved as
`data/tradingview/paper_executions.csv`; `import-trades` rebuilds the trades from them, adds
them to what your exports hold and counts every trade once. A fill list has no stop orders,
so those trades have no R figure.

## Your pre-trade checklist

```bash
python -m icc check XAUUSD sell                 # right now
python -m icc check XAUUSD sell --at "2026-11-10 04:00"   # as of a New York time
```

Three checks, from a review of your own trades:

1. **Market:** not NAS100 or oil, where your record says stand aside.
2. **Hours:** London or New York, 3am to 5pm New York time. Evening and overnight entries
   earned much less.
3. **1H turned your way:** the latest 1H swing break agrees with the trade. This is Sci's
   continuation rule; on your record so far it makes only a small difference.

It also shows the 4H setup in that direction (indication level, extreme, creator) and where
price sits between the creator and the extreme. `--read daily` shows the Daily setup instead.

Two notes follow the checks. They do not change the score:

- **6pm to 9pm New York:** your weakest three hours. Alerts and `scan` name them too.
- **Timing:** whether the setup is still in its pullback (your better moment) or its
  continuation has already triggered (your record is weaker on entries taken after that).

Both came from slicing the same trades many ways, so treat them as things to watch.
`python -m icc review --since <date>` counts them on your newer trades.

The same checks appear in two other places: `scan` lists them for every setup that is in its
correction, marking those where all three pass, and every entry alert ends with a line such as
`your checks 3/3: market ok, 1H turned your way, New York hours`.

The checks are a test, not a proven rule. After each new export, run

```bash
python -m experiments.checklist_review --since 2026-12-16
```

to see whether trades that pass them keep doing better than trades that do not. It prints
totals to your terminal only. The numbers behind the checks are kept out of this public repo,
in `reports/checklist_evidence.md` on the machine that ran the review.

## How this connects to TradingView

Through TradingView's MCP connection, which on the current plan allows **10 requests a
day**, so it is used sparingly. What it can do:

- compile-check a Pine script and save it to the account (how `pine/ICC_Alerts.pine` got
  there);
- run a saved script on a symbol and return its latest values;
- fetch candles from the exact feed you chart (e.g. `FXPRO:XAUUSD`);
- create plain price alerts.

What it cannot do: read the Paper Trading account, place orders, or create alerts on an
indicator. So the two manual steps remain:

- **The indicator alert** is created by you in TradingView (see Alerts below). After that
  TradingView raises it on its own servers and you place the trade.
- **Your history** reaches the agent as CSV exports. Re-export whenever you want it to
  relearn.

The agent's own paper test (`python -m icc paper`) is a separate ledger kept in this repo,
not your TradingView paper account. Trading automatically would need a broker that offers
an API (a demo account works); that is not built.

## Testing with your computer off

Nothing has to stay running for the paper test. The ledger only stores its start date;
each time it is opened, the engine replays every hourly candle since then, so trades the
agent would have taken while everything was off are all there.

Two things do run on other people's servers:

- **Alerts:** once created, a TradingView alert runs on TradingView's servers.
- **An hourly job:** [.github/workflows/icc-scan.yml](.github/workflows/icc-scan.yml) runs
  the scan and the ledger every hour on GitHub and shows them on each run's Summary page.
  It needs this code on the `main` branch and the repository variable
  `ICC_ALERTS_ENABLED = true`. Add Telegram or Discord secrets to get entries, exits and
  pullback heads-ups on your phone. An alert that fails to send is tried again the next hour.
- **A permanent record:** the same job appends what every read saw that hour to the
  `agent-events` branch (`python -m icc record`, [icc/forward.py](icc/forward.py)): each
  signal once, with the time the job first saw it, never rewritten. The ledgers are replays
  and can change when candles are revised; this record cannot, so it is what any later
  claim about the agent's results has to be measured on. It holds the agent's signals only.

## Alerts

**In TradingView (recommended).** It runs on TradingView's servers against the same
price feed as your chart.

1. The script is already saved in your TradingView account as **ICC - Indication,
   Correction, Continuation** (Indicators → My scripts). Add it to any chart (1H matches the agent). Its name on
   the chart reads **ICC v8**; if it reads anything else, an older copy is on the chart.
2. Create an alert → Condition: **ICC v8** → **Any alert() function call**. Messages carry
   entry, stop, target and reward:risk. Repeat per symbol.
3. The indicator stays quiet and never leaves old setups on the chart. Blue is the buy
   side, orange the sell side, and a solid triangle marks each entry. What it draws
   depends on the state it is in:
   - **A setup is live:** its three ICC levels.
     - **Indication** (thick line): the swing level that was broken. Entries happen when a
       candle closes back through it.
     - **Correction** (shaded zone): from the indication level to the deepest point of the
       pullback. It appears only once price has actually pulled back to the indication level.
     - **Continuation** (dashed line): the far end of the indication move, which price
       reaches again if the move continues.
   - **The indicator is in a trade:** the same three levels of the setup that trade came
     from, tagged "in trade", so the chart does not go blank.
   - **Nothing is live:** two thin grey lines, the swing high whose break would start a buy
     indication and the swing low whose break would start a sell indication.

   Each line starts at the candle where its level was made (the swing for the indication,
   the extreme for the continuation). One tag to the right of the last candle names the
   side, timeframe and phase and lists the levels, for example
   "BUY 4H · correction / Indication … / Correction … / Continuation …", or
   "Next 4H indication / Buy above … / Sell below …". It only updates on closed candles,
   so nothing flickers while a candle is forming.

   Stop and target lines, the "setup dead" line, a status box, history markers and shading
   are switches under its Display settings, off by default. Its default inputs are the
   tuned settings in `profile.json`.

The indicator works on any chart timeframe. The chart is where entries are taken:

| Chart you are looking at | ICC levels come from |
|---|---|
| 15m, 1H, 4H (anything up to 4H) | 4H swings |
| Daily | Daily swings |
| Weekly | Weekly swings |
| Monthly | Monthly swings |

So the 1H and 4H charts show the same 4H levels, and the daily and weekly charts each show
their own. The tag names the timeframe ("BUY 4H · indication"), and alert
messages say which pair fired. A different setup timeframe can be forced in the settings.
An alert follows the timeframe of the chart it was created on, so create one per timeframe
you want alerts from. The tuned settings were learned from 1H entries on 4H setups; on
other timeframes the same settings are applied but have not been tested against your
trades. Daily setups use swings of at most 3 bars a side and weekly or longer at most 2.
The Python agent (scan, paper ledger, hourly job) reads 4H setups with 1H entries, and since
December 2026 also Daily setups with 1H entries as a second read (`--read daily`, below).

**From this repo.** `python -m icc scan --notify` sends new events to Telegram
(`TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`) and/or Discord (`DISCORD_WEBHOOK_URL`), each
only once. [.github/workflows/icc-scan.yml](.github/workflows/icc-scan.yml) runs it hourly
on GitHub once you switch it on (instructions at the top of that file).

## Paper trading

```bash
python -m icc paper --equity 10000 --risk 1   # opens the ledger now; rerun any time to update
python -m icc paper --reset --since 2026-11-01
python -m icc paper --read daily              # the Daily read's own ledger
```

**Two reads.** The agent reads the ICC twice: on the 4H (settings in `profile.json`) and on the
Daily (`profile.daily.json`), both entered from the 1H. `scan`, `backtest` and `paper` take
`--read daily`; without it they use the 4H read exactly as before. Each read has its own
paper ledger (`data/paper.json`, `data/paper.daily.json`), and alerts from the Daily read
start with `[Daily setup]`. The Daily read was added because it fires near 12 of the
trader's swing entries that the 4H read misses ([docs/VALIDATION.md](docs/VALIDATION.md),
section 6). It has not been shown to be profitable; the separate ledger is there to find out.

The ledger lists every trade the agent has taken since the start date with its result
in R and in money at a fixed risk per trade. Because the engine never uses a candle
before it closes, rerunning it later gives the same trades it would have alerted live.

## What the numbers say so far

Feb 2024 – Nov 2026, in R before spread and commission (`python -m icc backtest`):

| Settings | Trades | Winners | Per trade | Worst losing run |
|---|---|---|---|---|
| Rulebook defaults (target = indication extreme), 5 markets | 281 | 40% | +0.01R | 9 |
| Current `profile.json` (target 5.4R, larger swings), 6 markets | 657 | 16% | +0.04R | 30 |

Neither is a proven edge. The defaults are break-even, and so, within noise, is the tuned
profile: it wins one trade in six, is positive on gold and silver, negative on GBPJPY and
EURUSD, and its result rests on a small number of large winners.

The profile is also not a copy of your trading. It was fitted to the 86 trades you held 12
hours or longer (Oct 2025 – Nov 2026): the best settings fire within 12 hours of 24 of
them (28%), and about one in eleven of its signals is a trade you took. Refit with
`python -m icc learn --min-hold 12` after a fresh export.

After a typical spread the profile is about break-even (-0.01R a trade), re-tuning it on past
data does not reliably help, a news filter would have made it worse, and a Kronos forecast
filter gave no consistent signal. Five stricter rule options suggested by a second model
(Astra 6.3) were added, switched off, and tested on months held back from it: none held up.
Details and numbers: [docs/VALIDATION.md](docs/VALIDATION.md).

So the agent is not being pushed further toward trading for you. Its job is to get you to
the chart in time (alerts and heads-ups), keep an honest record (the `agent-events` branch),
and check which of your own habits keep paying (`python -m icc review`). The 1H read
(`--read 1h`) is part of that: it follows the moves inside a 4H trend, the pullback legs
and the turns back with the trend, and says which of the two each entry is. It is a prompt
to look, about two a day across the watchlist, and is recorded but not paper-traded.

## Good to know

- **Gold and silver candles are futures (GC, SI) from Yahoo Finance**, used as a free
  stand-in for spot XAUUSD / XAGUSD. Structure and timing match; absolute prices sit
  above spot. Use the TradingView indicator for exact levels on your broker's feed,
  or pass your own candles.
- 4H and daily candles are built from hourly ones, anchored like TradingView: 17:00
  New York for forex and metals, 00:00 UTC for crypto.
- The Pine script mirrors `icc/engine.py`. It compiles in TradingView with no errors or
  warnings and was test-run on `FXPRO:XAUUSD` 1H; it has not been compared bar-for-bar
  with the Python engine, which runs on different candles.
- Results are in R (1R = the amount risked on a trade). Position sizing and broker
  execution are deliberately not included yet.

## Layout

```
docs/ICC_RULEBOOK.md   the strategy and its mechanical translation
icc/engine.py          the ICC state machine (indication → correction → continuation)
icc/data.py            candles (Yahoo Finance or CSV), timeframe building
icc/trades.py          TradingView Paper Trading exports → trades
icc/learn.py           tuning the rules to your trades
icc/checklist.py       your pre-trade checklist (market, hours, 1H turned)
icc/review.py          your own trades against the checklist and your habits
icc/forward.py         the permanent hourly record of what each read saw
icc/orders.py          the agent's fresh entries as paper-account order tickets (prints only)
icc/cli.py             scan, check, review, record, orders, backtest, paper, validate, import-trades, learn
experiments/           the studies behind docs/VALIDATION.md (exits, entry features, 15m entries, ...)
pine/ICC_Alerts.pine   TradingView indicator with alerts
tests/                 synthetic-data tests, including a no-lookahead check
```
