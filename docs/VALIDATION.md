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

From here on, results are measured on the permanent record (`icc/forward.py`, the
`agent-events` branch), because the held-back months were used in section 5 and the paper
ledgers are replays that can change when candles are revised.
