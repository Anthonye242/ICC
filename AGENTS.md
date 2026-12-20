# Notes for coding agents (Codex, Claude Code, ...)

This repo is a trading agent for the ICC strategy (Indication, Correction, Continuation).
Read `docs/ICC_RULEBOOK.md` before changing any trading logic.

## Layout

- `icc/engine.py` – the ICC state machine (Python). The scan, backtest, paper ledger and the
  hourly GitHub job all use it.
- `pine/ICC_Alerts.pine` – the same rules as a TradingView indicator (Pine Script v5), with
  alerts. A copy is saved in the owner's TradingView account and loaded on their charts.
- `profile.json` – tuned settings; the Pine inputs default to these values.
- `tests/` – `python -m pytest` (about 30 s). Run it before you finish.

## Rules

- **Pine cannot be compiled here.** There is no Pine compiler in this repo or its CI. Write
  conservative Pine v5, using constructs already present in `pine/ICC_Alerts.pine` where you
  can. The file is compiled and uploaded through TradingView afterwards, so say clearly which
  new built-ins you used.
- **No repainting.** Higher-timeframe values come from `request.security(..., [x[1]], lookahead=barmerge.lookahead_on)`.
  Keep that pattern; never read the forming higher-timeframe bar.
- **Keep the 1H chart / 4H setup behaviour in step with `icc/engine.py`.** That pair is what the
  Python agent trades. Display changes are free; changes to when an indication, correction or
  entry happens must be made in both files, with a test in `tests/test_engine.py`.
- **Keep the `alert()` message formats.** People have alerts set up on them.
- **Never commit account data.** `data/tradingview/`, `data/my_trades.csv` and `reports/` hold
  the owner's trading history and are git-ignored. Do not add, print or quote them.
- No live order placement anywhere in this repo. `python -m icc orders` only prints the
  tickets the agent wants; a Claude session places them through the TradingView connection on
  a Paper Trading account kept for the agent (virtual money), never on the owner's own account
  and never on a live one.
