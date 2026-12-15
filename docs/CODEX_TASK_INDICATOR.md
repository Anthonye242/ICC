# Task: make the ICC TradingView indicator clearer and more accurate

File to change: `pine/ICC_Alerts.pine` (Pine Script v5). Read `AGENTS.md` and
`docs/ICC_RULEBOOK.md` first.

## Who uses it and how

A discretionary trader who trades ICC (Trades By Sci's method) on gold, silver, GBPJPY and BTC,
on an FXPRO feed, reading Daily → 4H → 1H. They look at it mostly on a phone. The same charts
also carry an FVG indicator that draws **green and red boxes** labelled "FVG", plus their own
black dashed lines. ICC therefore uses blue (buy side) and orange (sell side) and must not add
clutter.

## What the indicator does now (version 7, `shorttitle="ICC v7"`)

- Setup timeframe: 4H for any chart of 4H or below; the chart's own timeframe for Daily,
  Weekly and Monthly charts (manual override input).
- Only the current state is drawn, nothing from past setups:
  - a live setup: **Indication** (thick line at the broken swing), **Correction** (shaded box
    from the indication level to the pullback extreme, only once price has pulled back to the
    indication level), **Continuation** (dashed line at the far end of the indication move);
  - otherwise, while the indicator's virtual trade is open: the same three levels of that
    trade's setup, tagged "in trade";
  - otherwise: two grey dashed "next levels to break" (latest unbroken swing high and low).
- A solid triangle marks each entry. Everything else (stop/target lines, status box, history
  markers, shading, "setup dead" line) is an input under "Display", off by default.

## Feedback from the trader, in order

1. Early versions were far too noisy (history lines, triangles, X marks, shading, values in the
   status line). Quiet is essential.
2. A hairline arrow and a 1-pixel line were too faint to notice. Solid triangles and a width-2
   line were fine.
3. Wants the levels to recalculate per chart timeframe, "like my FVG indicator does", including
   Daily and Weekly.
4. Wants to see the indication, correction and continuation levels themselves, for buys and sells.
5. On v6: "the 1H looks pretty decent". The correction line "is in a weird place". On 4H and
   Daily "I'm not seeing the ICC levels at all, although I can see them by eye". v7 was written to
   fix these and has **not been checked on a chart yet**.

## What to improve

Visual:

- Readable on a phone at a glance: which side (buy/sell), which phase, which timeframe, where
  the levels are. Short tags, no overlapping tags (they currently sit at fixed offsets of
  3 and 12 bars right of the last bar), no text on the candles.
- Start each line where the level was actually made (the swing bar for the indication level,
  the extreme bar for the continuation), not at the breakout bar as now (`sBorn`).
- Keep the default view to at most: one setup's three levels, entry triangles, and nothing else.

Indicator logic (check against `docs/ICC_RULEBOOK.md`, which quotes the source videos):

- Do the levels match what a trader would mark by eye on 1H, 4H, Daily and Weekly? Review the
  swing detection (`ta.pivothigh/low` with `setupN` bars each side, capped at 3 on Daily and
  2 on Weekly and longer), the "creator" invalidation, and the rule that keeps only one
  "primary" setup at a time.
- Review the correction definition (a pullback of `minRetrace` of the leg and `minPullAtr`
  ATRs, or a return to the indication level) and whether the drawn correction matches Sci's
  "higher low / lower high" idea.
- Look for bugs: off-by-one bar references, `na` handling, behaviour when the setup timeframe
  equals the chart timeframe, label/line/box limits, and anything that could repaint.

Constraints (also in `AGENTS.md`): Pine v5; keep the `request.security` no-repaint pattern; keep
the `alert()` message formats; on a 1H chart with a 4H setup, when an entry fires must not
change unless the same change is made in `icc/engine.py` with a test.

## What to hand back

1. The updated `pine/ICC_Alerts.pine`, with `shorttitle="ICC v8"`.
2. In the PR description or commit message: each visual change, each logic change with the
   reason, and every Pine built-in you used that the current file does not already use.
3. `python -m pytest` passing.

Claude Code will compile it in TradingView, test-run it on FXPRO:XAUUSD and FXPRO:GBPJPY
(1H, 4H, 1D), fix compile errors, and load it on the trader's chart.
