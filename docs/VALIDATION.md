# Does the ICC rule set hold up? (December 2026)

Three questions, tested on the same Yahoo 1H candles the backtest uses (Feb 2024 to Dec 2026;
gold and silver from Jul 2024, BTC from Dec 2024), on XAUUSD, XAGUSD, GBPJPY, EURUSD,
GBPUSD and BTCUSD. Results are in R (1R = the amount risked on a trade). Reproduce with
`python -m icc validate`; the Kronos experiment is in `experiments/kronos_filter.py`.

## 1. Costs and luck: the current settings are break-even at best

| Current settings (`profile.json`) | Trades | Win rate | Average | Likely range of the average* |
|---|---|---|---|---|
| Before costs | 659 | 16% | +0.05R | -0.13 to +0.23R |
| After a typical spread | 659 | 16% | -0.01R | -0.18 to +0.18R |

\* 95% bootstrap range: the trades resampled 10,000 times.

- A typical spread costs about 0.04R per trade (stops on 1H entries are tight). That is the
  whole of the backtest's profit.
- The chance that the true average is above zero after spread is about 47%: a coin flip.
- By market, after spread: XAUUSD +0.32R (100 trades), XAGUSD +0.19R, BTCUSD +0.10R,
  GBPUSD +0.04R, EURUSD -0.22R, **GBPJPY -0.36R** (127 trades; above zero in only 2% of
  resamples). Gold is the only market whose range is mostly positive, and gold rose for most
  of the period.
- Spread assumptions (`icc/validate.py`, `SPREAD`): gold 0.30, silver 0.03, GBPJPY 2.5 pips,
  EURUSD 0.8 pips, GBPUSD 1.2 pips, BTC 30. No commission, slippage or swap.

## 2. Walk-forward: re-tuning on the past does not reliably help

384 setting combinations (swing sizes, wick/close break, trigger type, minimum pullback,
target, minimum reward:risk) were each run over all of history. In every training window the
combination with the best average R after spread was picked, then scored on the next window,
which it had not seen.

| Train / unseen window | Re-tuned each time (unseen) | Current settings, same windows |
|---|---|---|
| 180 days / 60 days | -0.05R over 504 trades | -0.02R over 590 |
| 120 days / 30 days | +0.08R over 527 | -0.02R over 622 |
| 365 days / 90 days | +0.26R over 302 | +0.04R over 499 |

- The answer depends on how history is cut: from losing to clearly winning. That is the sign
  of noise, not of a setting that works.
- The best combination in hindsight (setup swing 3, entry swing 2, wick break, **structure**
  trigger, 0.4 pullback, 5.4R target) averaged +0.26R after spread, but it is the best of 384
  tries, so most of that is selection luck. It was negative on GBPJPY too.
- One pattern is consistent: the **structure** trigger (close back through the indication level
  and through the correction's last swing) did better than "reclaim" or "either" in 4 of 6
  half-years, and small swings and the 5.4R target did better than larger swings or targeting
  the indication extreme. Worth forward-testing, not worth switching to on this evidence.

## 3. News filter: skipping entries near big releases would have hurt

Events: every FOMC decision (federalreserve.gov), and from TradingView's economic calendar
the high-importance US jobs (NFP, unemployment, JOLTS) and inflation (CPI, PPI, core PCE)
releases and the BoE, ECB and BoJ rate decisions, Feb 2024 to Dec 2026
(`data/events_high_impact.csv`, 260 release times). Gold, silver and BTC count US events;
EURUSD adds the ECB, GBPUSD the BoE, GBPJPY the BoE, BoJ and US.

| Entry within ... of a release | Current settings: near news | The rest | Across all 384 combinations, skipping them helps in |
|---|---|---|---|
| 1 hour | +0.41R (22 trades) | -0.02R | 34% |
| 2 hours | +0.60R (39 trades) | -0.04R | 28% |
| 6 hours | +0.18R (109 trades) | -0.04R | 30% |
| 12 hours | +0.12R (170 trades) | -0.05R | 20% |

- Entries near news did better, not worse: the extra movement carries trades to wide targets.
  The samples are small (the 2-hour range is -0.22 to +1.58R), so this is not a reason to
  seek news out either.
- The backtest fills at the candle close with a normal spread. Real spreads widen and stops
  slip around releases, which this cannot see. So the honest summary is: no evidence that a
  news filter improves ICC here; avoiding the release minute itself is still sensible practice.
- Not used: "trades open during news did much better". That comparison is biased, because
  losing trades are stopped out quickly and so are less often open when news comes out.

## 4. Kronos forecast as a second opinion: no usable signal

[Kronos](https://github.com/shiyu-coder/Kronos) is a pretrained candlestick forecaster. For every
entry since 1 Oct 2025 (after Kronos was released, so it cannot have trained on them) Kronos-small
was given the 400 one-hour candles up to the entry and asked for the next 24 (average of 5
samples). "Agrees" means its forecast close 24 hours later is on the trade's side.
`experiments/kronos_filter.py`; 508 entries, about 7 seconds each on 4 CPU cores.

| Rule set | Trades | All | Kronos agrees | Kronos disagrees | Gap this big by luck |
|---|---|---|---|---|---|
| Current settings | 319 | +0.12R | -0.38R (75 trades) | +0.27R (244) | 4% |
| Structure-trigger variant | 216 | +0.40R | +0.80R (49 trades) | +0.28R (167) | 25% |

(After spread. "By luck" = how often a random split of the same trades gives a gap that large.)

- Kronos agrees with only 23% of entries: right after a breakout it mostly forecasts a pullback.
- The filter points in opposite directions on two similar rule sets. On the current settings,
  agreement went with *worse* trades on five of six markets; on the structure variant, with
  better ones. A signal that flips sign like this is not one to trade on, and the "reverse"
  reading (take only trades Kronos disagrees with) was found after looking, so it is not
  evidence either.
- Not adopted. The agent and the indicator do not use Kronos.

## 5. Rule options from a second reader (Astra 6.3): none confirmed

A second model was given the rulebook and asked where the engine differs from the method as
taught, then to turn the main gaps into options and test them. To keep the test fair it only
had candles up to 31 March 2026; April to December 2026 was held back.
Its reading of the strategy: [ASTRA_UNDERSTANDING.md](ASTRA_UNDERSTANDING.md).
Its tests: [ASTRA_RESULTS.md](ASTRA_RESULTS.md). Re-run the check: `python -m experiments.holdout`.

| Option (all off by default) | What it asks for | Before April 2026 | Held-back months |
|---|---|---:|---:|
| Current profile | | -0.03R (456) | +0.03R (206) |
| `trigger: structure` | close past the 1H swing of the pullback, not just the level | -0.03R (233) | -0.19R (100) |
| `confirm_pullback` | the correction low/high must be a confirmed 1H swing | -0.02R (359) | +0.07R (155) |
| both together (its recommendation) | | +0.04R (229) | -0.17R (98) |
| `require_depth` | a touch of the level is not enough; the pullback must be deep | -0.02R (325) | -0.04R (141) |
| `bias_filter: aligned` | 4H agrees and the Daily does not oppose | -0.11R (303) | +0.00R (133) |
| `london_ny_only` | entries in London and New York hours only | +0.01R (341) | +0.11R (143) |
| `breakeven_at_extreme` | stop to entry once the indication extreme is reached | -0.03R (578) | -0.02R (255) |

(Average per trade after spread, trades in brackets.)

- The recommended combination looked best on the months it was built on and worst on the
  months held back. This is the same pattern as the walk-forward test in section 2.
- Gold was +0.51R per trade before April 2026 and -0.13R after (29 trades). "Gold is the
  strong market" from section 1 rests on the earlier period and should not be relied on.
- The "structure" entry looked like the one steady improvement in section 2. On the held-back
  months it was the weakest entry rule.
- The entry options match fewer of the trader's own entries than the current profile does
  (13 to 15 of 86, against 24), so they are not closer to how the trader trades either.
- Nothing adopted. The profile, the indicator and the hourly job are unchanged.

What this says overall: changing settings and adding filters has now been tried four ways
(re-tuning, news, a forecast model, rule options from the rulebook) and none has produced an
edge that survives unseen data. The current profile coincides with about a quarter of the
trader's swing entries, so most of what the trader does is not in these rules yet.

## 6. The entries the agent misses: a second read on the Daily

The 4H read fires within 12 hours of 24 of the trader's 86 swing entries. The other 62 were
looked at for what the engine saw at the moment of each entry, and other ways of reading the
ICC were scored the same way (`python -m experiments.match_reads`; it needs the private trade
export, and prints totals only).

| Read (entries on the 1H) | Trader's entries matched, best setting | Expected by chance |
|---|---:|---:|
| Setup on the 4H | 26 of 86 (the profile: 24) | about 16 |
| Setup on the Daily | 16 of 86 | about 6 |

"By chance" slides each market's signals by whole weeks and takes the best setting again, so
choosing the best of the grid is allowed for. Both reads are clearly above it.

- **The Daily read sees different trades.** 12 of its 16 are entries the 4H profile misses.
  Together the two reads cover 36 of 86, up from 24. (The script compares against the
  best-matching 4H setting instead of the profile and prints 11 new and 37 together.)
- Tried and not kept, because they matched no more entries than the profile: setup on the
  Daily with entries on the 4H (12), setup and entry both on the 1H (no better than chance),
  re-entering a setup after a stop-out (24), and entering on the 1H turn before the close
  back through the indication level (23).
- **It is a better mirror, not a proven edge.** Daily setup with the profile's 5.4R target,
  six markets, after spread: +0.04R per trade over 259 trades (range -0.24 to +0.33), and
  -0.24R over the 65 trades since April 2026. Across the 36 settings tried, 13 were net
  positive. That is the same break-even picture as the 4H read.
- About half of the trader's swing entries still have no signal from either read nearby.

What was done with it: the Daily read was added beside the 4H read (`--read daily`,
`profile.daily.json`). It alerts with a `[Daily setup]` label and paper-trades in its own
ledger from 15 December 2026, so the forward record will show whether it earns anything.
The 4H read, its ledger and its alerts are unchanged.

## 7. Moves inside the trend: a 1H read sees them, and has no edge of its own

Inside a 4H trend price still swings: pullback legs against it, then turns back with it. A
read with the setup on the 1H (`profile.1h.json`, `--read 1h`) follows those swings.

- **It fires where the trader acts.** Its entries land within 4 hours of 24 of the trader's
  158 entries, against about 14 expected by chance (at most 19, 95% of the time), using the
  same slide-by-whole-weeks baseline as section 6. The 4H read manages 6 at that distance
  (about 3 by chance). Three settings were tried (1H swings of 3 and 5, and a 2H setup); all
  three were above their chance level.
- **Its own entries do not make money.** Measured as the move in the trade's direction over
  the next 6, 24 and 72 hours, in 4H candle ranges, its 1,697 entries average about zero
  (-0.09 after 24 hours, range -0.19 to +0.01). Entries with the 4H trend were slightly
  negative over the first day (-0.15, range -0.27 to -0.03); entries against it were flat.

What was done with it: the 1H read was added as a heads-up only. Its entries say whether
they go with the 4H trend ("the pullback looks finished") or against it ("a pullback move,
smaller and faster"). It is written to the permanent record from the day that starts, and
it is not paper-traded and not in the hourly summary.

## 8. Stops, targets and win rate: the win rate is a dial, not a measure of quality

Earlier sections changed how entries are found. This one keeps the entries and changes what
happens after them: every entry candidate of each read (the engine's entries plus the ones it
skipped only because its own ledger was in a trade) was replayed under other stops and
targets, one trade per market at a time, after spread. `python -m experiments.exits`.

Entries before 1 April 2026, 4H read (716 candidates):

| Stop | Target 1R | 2R | 3R | 5.4R | Indication extreme |
|---|---|---|---|---|---|
| Today's (beyond the pullback) | 48% won, -0.10R | 33%, -0.08R | 26%, -0.03R | 17%, -0.00R | 51%, -0.12R |
| Pullback + 0.5 x 1H ATR | 49%, -0.05R | 36%, +0.03R | 28%, +0.07R | 18%, +0.10R | 56%, -0.08R |
| 2 x 4H ATR from entry | 51%, -0.01R | 33%, -0.03R | 25%, -0.02R | 18%, +0.10R | 67%, -0.07R |
| Beyond the creator | 49%, -0.03R | 33%, -0.05R | 28%, -0.04R | 20%, -0.09R | 73%, -0.07R |

- **The win rate follows the target.** A 1R target wins about half the time, 2R a third, 3R a
  quarter, 5.4R one in six. Those are the rates a coin flip gives at each reward:risk, and the
  average stays near zero in every cell. A higher win rate here is a different shape of the
  same result, not a better strategy.
- **The target as taught loses with these entries.** Taking profit at the indication extreme
  wins 51% to 73% of the time and is negative under every stop (0 or 1 of 6 markets positive).
  On a 1H close the entry is already most of the way to that level, so the reward is too small
  for the risk.
- **A slightly wider stop looked better** with the 5.4R target (+0.10R, both halves positive),
  but that is under one standard error with about 400 trades.
- The Daily read was positive in most cells before April 2026 (up to +0.19R) and
  negative on the later months under every exit read there.

Written down before reading entries from 1 April 2026 on: a stop of 2 x 4H ATR with a 1R or
2R target should win at least 45% / 33% of the time and average no more than 0.05R below
today's rules, on both reads.

| Entries from April 2026 | 4H read | Daily read |
|---|---|---|
| Today's rules | 19% won, +0.08R (215), range -0.22 to +0.41 | 19%, -0.04R (83), range -0.49 to +0.45 |
| Stop 2 x 4H ATR, target 1R | 53% won, +0.04R (230), range -0.09 to +0.17 | 47%, -0.07R (122), range -0.25 to +0.10 |
| Stop 2 x 4H ATR, target 2R | 34% won, -0.02R (172) | 33%, -0.06R (110) |
| Today's stop, target at the extreme | 56% won, -0.03R (291) | 59%, -0.08R (128) |

- The win rates came out as predicted. The 1R version stayed within 0.05R of today's rules on
  both reads; the 2R version did not on the 4H read. Every range includes zero.
- What the 1R version does offer: the same break-even result with a win rate near 50%, a range
  less than half as wide (so a forward test settles sooner), and a stop far enough away that
  spread and fill gaps stop mattering. It is not an edge.

**Which entries do better** (`python -m experiments.entry_features`, entries before April
2026): eleven features of each entry were set against the move over the next 72 hours and a
neutral trade. Tested: how many earlier swing points sat at the broken level ("strong
level"), how directional the last four days were, the size of the indication leg, pullback
depth, stop distance, pullback duration, trend agreement, volatility, distance from the
20-day average, position in the 20-day range, distance to the creator. Level strength and
trendiness showed nothing (p above 0.1 on both reads). The two with p near 0.02 on the 4H read (wider
structural stop, farther from the creator) point the other way on the Daily read. With 44
comparisons that is what luck gives.

**The method as taught, on 15-minute entries** (`python -m experiments.taught_15m`). A review
of public summaries of the course (secondary sources; the videos themselves could not be
read) says the entry is taken on the 15m or 5m after the 1H setup, the break is a candle body
close, the stop sits just beyond the pullback and the target is structural, about 1:3. Yahoo
keeps 60 days of 15-minute candles, so the long test is bitcoin only (two years, Binance):

| Variant | Bitcoin, 2 years | Other five markets, 60 days |
|---|---|---|
| 1H setup, 15m entry, target at the extreme | 43% won, +0.12R (212), range -0.07 to +0.31, both halves positive | 34%, -0.20R (65) |
| the same, London/New York only, 4H not opposing | 49%, +0.37R (75), halves -0.07 / +0.80 | 30%, -0.32R (27) |
| 4H setup, 15m entry, target at the extreme | 31%, -0.21R (98) | 60%, +0.69R (20) |
| 4H setup, 1H entry (today's timeframes), same rules | 31%, -0.26R (49) | 55%, +0.58R (11) |

The two samples disagree, and the larger one covers one market. A lead for the forward
record, not a result.

What was done with it: nothing changed in the profile, the indicator or the paper test. When
the paper test is reviewed, `python -m experiments.exits --since 2026-12-21 --refresh` scores
the test's own entries under today's exit and the wide-stop 1R exit side by side.

From here on, results are measured on the permanent record (`icc/forward.py`, the
`agent-events` branch), because the held-back months were used in section 5 and the paper
ledgers are replays that can change when candles are revised.
