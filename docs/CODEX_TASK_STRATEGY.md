# Task: make the agent a better version of this trader's ICC strategy

Read first, in this order: `AGENTS.md`, `docs/ICC_RULEBOOK.md` (the strategy, quoted from the
source videos), `docs/VALIDATION.md` (what the evidence says so far), `icc/engine.py`,
`icc/validate.py`, `profile.json`.

## What we are trying to do

The owner is a discretionary swing trader who trades **ICC** (Indication, Correction,
Continuation) as taught by Trades By Sci:

- **Indication:** price breaks a swing high or low. Never trade the indication itself.
- **Correction:** the pullback that forms a higher low (buy) or lower high (sell). The setup is
  dead if price goes through the "creator" (the low that launched an up-break, the high that
  launched a down-break).
- **Continuation:** price closes back through the indication level and the lower timeframe
  turns. That is the entry. Stop beyond the correction's higher low / lower high; target the
  indication extreme or the next higher-timeframe level. Timeframes should agree.

How they trade it: **Daily** for the big picture, **4H** for the setup, **1H** for the entry.
Markets: gold (XAUUSD), silver, GBPJPY, sometimes BTC, plus EURUSD and GBPUSD on the watchlist.
Their real trades are swings held 12 hours or longer.

The goal of this repo is an agent that (1) sees the same ICC setups the trader would mark by
eye, (2) alerts on them and paper-trades them every hour (`.github/workflows/icc-scan.yml`),
and (3) is honest about whether the rules make money. The agent is meant to become a
mechanical version of *their* strategy, not a different strategy that happens to backtest well.

## Where it stands

- `icc/engine.py` is a no-lookahead state machine for the rules above; `profile.json` holds
  settings fitted to coincide with 86 of the trader's own swing entries (it reproduces 24 of
  them).
- `docs/VALIDATION.md`: after a typical spread the profile is about break-even (-0.01R per
  trade over 659 trades, win rate 16% with a 5.4R target). Gold is positive, GBPJPY clearly
  negative. Re-tuning settings on past data does not reliably help. A news filter and a
  Kronos forecast filter were tested and rejected. The "structure" entry trigger was the one
  fairly consistent improvement.
- So the mechanical rules do not yet capture whatever makes the method work in a skilled
  trader's hands. Finding what is missing is this task.

## What to do

1. **Show that you understand the strategy.** Write `docs/ASTRA_UNDERSTANDING.md`: in your own
   words, what the trader is trying to do at each step and why; then a list of the places
   where the engine differs from the strategy as taught in the rulebook (each with the
   rulebook passage it comes from), ordered by how much you expect it to matter. Include
   anything the rulebook's "What is not in here yet" and "Judgement calls" sections leave open.
   The owner will read this to check you understood them, so write it plainly.

2. **Turn the most promising gaps into testable options.** At most six. Each one must be a
   rule a trader of this method would recognise, with its reason in the rulebook, not a
   threshold found by search. Ideas to consider, none mandatory: requiring the Daily and 4H to
   agree the way the source describes; reading the ICC on the Daily and entering from the 4H;
   what counts as a real indication (how decisively the swing was broken); what counts as a
   proper correction (too shallow, too deep, too long); managing the trade the way a swing
   trader does (a first target at the indication extreme and a runner, or moving the stop once
   the indication extreme is reached) instead of all-or-nothing at 5.4R; re-entries; which
   markets and sessions suit the method.
   Implement each as a `Config` field whose default keeps today's behaviour exactly, with a
   test in `tests/test_engine.py`. The engine must still never look ahead.

3. **Test them honestly** with the tooling in `icc/validate.py` (extend it if you need to):
   results after spread, the bootstrap range, by market and by half-year, each option alone
   against the current profile and then the combination you would recommend. Say how many
   variants you tried in total, so luck can be judged. A result of "this did not help" is a
   useful result; report it the same way as a win.

4. **Write `docs/ASTRA_RESULTS.md`:** one table of everything tried, what helped and what did
   not, and the settings you recommend. Put the recommended settings in
   `profile.proposed.json` (same shape as `profile.json`). Do not edit `profile.json`.

## Rules for this task

- **The candles stop on 31 March 2026 on purpose.** Later data is withheld and will be used
  once to check your recommendations, so there is nothing to gain from fitting noise. The
  numbers in `docs/VALIDATION.md` were measured on the full history, so your own runs on the
  shorter history will not match them exactly; re-measure the current profile first and use
  that as your baseline. The
  sandbox has no network: run everything with `--offline` (for example
  `python -m icc validate --offline`, `python -m icc backtest --offline`). Do not try to
  download data.
- Python only. Do not change `pine/ICC_Alerts.pine` in this task; if you recommend an option,
  note in the results what the Pine change would be.
- Do not change existing defaults, `profile.json`, the alert message formats or the hourly
  workflow. No live order placement. No account data in the repo.
- `python -m pytest` must pass when you finish (about 30 seconds).
- Finish by printing a short summary: what you understood, what you built, what the numbers
  say, and what you recommend.
