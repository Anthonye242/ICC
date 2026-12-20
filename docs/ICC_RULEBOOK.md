# ICC rulebook — Indication, Correction, Continuation

This is the strategy as taught by SCI ("Trades By Sci") in his own videos, plus
the exact mechanical translation the agent in this repo uses. Sci teaches by
eye; a program needs numbers. Every place where a number had to be chosen is
listed under [Judgement calls](#judgement-calls) so it can be corrected against
real trades.

## Sources

Read from the video transcripts (primary — his own words):

| Video | What it settles |
|---|---|
| [Day Trading Crash Course #2 — Market Structure Rules](https://www.youtube.com/watch?v=3NDqGuITSpk) | Never buy a higher high / sell a lower low; all timeframes must match; highs = sellers, lows = buyers |
| [Day Trading Crash Course #3 — Indication](https://www.youtube.com/watch?v=fDtZbxeNWyw) | What an indication is; the indication level is the entry level; the indication high is the target |
| [Day Trading Crash Course #4 — Understanding Corrections](https://www.youtube.com/watch?v=lcodvDq2jx4) | What a correction is; how to tell it is over; timeframe roles; targets |
| [Day Trading Crash Course #5 — Daily & 4H Combo](https://www.youtube.com/watch?v=NQY6xAL4SuU) | The "creator" rule; stop-loss placement; daily/4H/1H workflow; sessions |

Third-party summaries (flashcards, community indicators, wiki pages) were
checked too. They agree on the outline but contradict each other on details, so
nothing below relies on them.

## The strategy in Sci's words

**Structure first.** Mark swing highs and swing lows. Higher highs and higher
lows are an uptrend; lower lows and lower highs are a downtrend.

**Indication** — "when price makes something new". A breakout above a swing
high (bullish) or below a swing low (bearish). Wick or body both count: "don't
get too crazy picky on if you use the body candles or body closes cuz either one
works". The broken swing level is the **indication level**.

- You never trade the indication itself: "Not buying at a higher high ... most
  likely after a higher high is made it is going to look for a higher low."

**Correction** — the pullback after the indication. "Corrections are only higher
lows and lower highs ... it shouldn't break structure at all." On the lower
timeframe the correction looks like a small trend against you.

- **The creator rule:** the swing low that launched the breakout is the
  "original creator". "Nothing should be lower than the original creator. And if
  it is, that's a sign that price is reversing."
- "There's no way you can tell when a correction's going to start, but you can
  definitely tell when it's going to be over."

**Continuation** — "finishing out what it started". The correction is over when
the lower timeframe turns back in the higher-timeframe direction: it prints its
own small ICC and price gets back through the indication level.

- **Entry:** "The indication level is always where your entry is going to be."
  "Indication, correction — boom, back above here, we enter."
- "You need that second push around to give you that confidence."
- While the lower timeframe is stuck between its support and its high, that is a
  **no-trade zone**.

**Stop loss.** "Your stop loss, whenever you're selling, needs to go above the
previous lower high." Mirror for buys: below the previous higher low.

**Target.** The indication already showed how far price travels from that
level: "this indication is showing you that from 69,000 it's going to go to
73,000". So the first target is the indication extreme. Beyond that, "go to the
4-hour time frame and look for the next level of sellers" (swing highs when
buying, swing lows when selling). The example trade in video #5 was 1:7.

**Timeframes must match.** "If you're going to place a trade make sure all time
frames align." "You can't be like the 4-hour being bearish and you're looking
for price to go bullish on the 15-minute."

- Day-trading stack: 4H identifies, 1H tracks the flow, 15m finds the details.
- Swing stack (video #5): "I see the ICC on the daily, so I'm just going down to
  the 4-hour ... Normally you could do daily, 4-hour, and 1-hour."
- The daily "is going to lag way more behind" — use it for the big picture, not
  as a hard filter.

**Other rules.** Trade in session, because that is when volume arrives; New
York is "highly reliable", London also works. No Fibonacci or round numbers:
"price is going to tell you exactly where it's going to go". Expect one or two
trades a week on the higher timeframes. Trade things with value and volume
(he mainly trades gold, sometimes BTC).

## How this repo's agent applies it

Your stack, from your own description: **Daily** for the overall picture,
**4H** for the moves inside it, **1H** to see when a level breaks.

| Role | Sci's swing stack | Config key | Default |
|---|---|---|---|
| Big picture | Daily | `bias_tf` | `1D` |
| Where the ICC is read | 4H | `setup_tf` | `4H` |
| Where the correction ends / entry | 1H | `entry_tf` | `1H` |

Step by step, for a buy (sells are the mirror image):

1. **Swings** on each timeframe are fractal pivots: a high that is higher than
   the `swing_left` bars before it and the `swing_right` bars after it. A swing
   only exists once the bars to its right have closed, so nothing looks ahead.
2. **Indication:** a 4H bar trades (or closes, see `break_mode`) above the most
   recent confirmed 4H swing high. That price is the indication level. The
   lowest low between that swing high and the breakout is the creator.
3. **Indication extreme:** the highest price reached before the pullback starts.
4. **Correction** starts when price pulls back from the extreme by at least
   `min_retrace` of the creator→extreme leg and `min_pullback_atr` × 4H ATR, or
   returns to the indication level.
5. **Invalidation:** price goes below the creator. The setup is dropped.
6. **Continuation / entry:** a 1H bar closes back above the indication level
   *and* above the last 1H lower high formed during the correction (the lower
   timeframe has turned). Entry is the close of that bar.
7. **Stop:** below the correction low (the new higher low), minus a small ATR
   buffer.
8. **Target:** the indication extreme. The next 4H swing high above it is
   reported as target 2.
9. **Filters:** skip if reward:risk to target 1 is below `min_rr`. The daily
   trend is reported on every alert; it only blocks trades if `bias_filter` is
   set to `require`.

One entry per indication. A fresh indication in either direction replaces the
old setup.

## Judgement calls

These are the numbers Sci leaves to the eye. They are the first things the
`learn` command tunes once it has your trade history.

| Choice | Default | Why |
|---|---|---|
| Swing size (`swing_left`/`swing_right`) | 3 bars on 4H, 2 on 1H | Small enough to catch the swings he marks, large enough to ignore single-candle noise |
| Breakout by wick or close (`break_mode`) | `wick` | He says either works |
| How much pullback counts as a correction | 25% of the leg and 1 × ATR | He gives no number; this just rules out one-candle dips |
| Entry trigger (`trigger`) | `structure` | "Back above the level" plus the lower timeframe turning. `reclaim` (level only) is the looser alternative |
| Stop reference (`stop_mode`) | `correction` | He says "previous higher low"; `creator` is the wider alternative |
| Minimum reward:risk (`min_rr`) | 1.0 | He does not state one |
| Session filter | off | On 1H entries a signal can only fire once an hour; sessions are tagged on alerts instead |

## Options added after reading real trades

- `reentries` (default 0): after a stop-out, the same indication may be entered again if
  price closes back through the level while the creator still holds. Sci: "every time
  price is above this blue line, we're looking for it to go bullish". Off until there is
  enough trade history to justify it.
- `tp_mode: rr`: a fixed reward:risk target instead of the indication extreme, for
  holding toward the next higher-timeframe level the way Sci's 1:7 example does.

## Options added for testing, all off

Each is a stricter reading of a passage above. None improved results on unseen data
([VALIDATION.md](VALIDATION.md), section 5), so the agent does not use them.

- `confirm_pullback`: the correction's low (high for a sell) must be a confirmed entry-timeframe
  swing, not just the deepest wick so far. "Only higher lows and lower highs."
- `require_depth`: a touch of the indication level no longer counts as a correction on its
  own; the pullback must also meet the depth minimums.
- `bias_filter: aligned`: the setup timeframe's trend must agree and the bias timeframe must
  not oppose. Looser than `require`, which also rejects an unclear Daily.
- `london_ny_only`: entries only in London and New York hours. Exits are never blocked.
- `breakeven_at_extreme`: once the indication extreme (the first target) is reached, the stop
  moves to entry and the trade runs on toward the full target. Sci does not state this rule.

## The 1H read (moves inside the trend)

`profile.1h.json` reads the ICC on the 1H and measures each entry against the 4H trend. An
entry with the 4H trend is the end of a pullback; an entry against it is the pullback leg
itself. It is a heads-up to look at the chart (`python -m icc scan --read 1h`), recorded but
not paper-traded: see `docs/VALIDATION.md` section 7.

## What is not in here yet

- Sci's "Daily & 4H combo" exactly as taught: ICC on the daily chart, entry from the 4H.
  What the agent has instead is a second read with the setup on the Daily and the entry from
  the 1H (`--read daily`, settings in `profile.daily.json`). The 1H entry was kept because
  it coincides with more of the trader's own entries than a 4H entry does (16 against 12 of
  86). The two reads run side by side and never share a trade or a ledger.
- Risk per trade and position sizing. Sci has a separate video on risk management that was
  not read for this pass.
