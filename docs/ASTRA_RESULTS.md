# ICC through 31 March 2026

> **Outcome (added after this report was written).** The report below was written by Astra 6.3
> on candles that stop on 31 March 2026. Its recommendation was then checked once on
> 1 April to 15 December 2026, which it never saw (`python -m experiments.holdout`), and
> against the trader's own entries. **It did not hold up, and nothing here was adopted.**
>
> | After spread | Before April 2026 | April to December 2026 |
> |---|---:|---:|
> | Current profile | -0.03R (456 trades) | +0.03R (206 trades) |
> | Structure + pivot (recommended below) | +0.04R (229) | -0.17R (98) |
> | Pivot alone | -0.02R (359) | +0.07R (155) |
> | Sessions | +0.01R (341) | +0.11R (143) |
> | Structure alone | -0.03R (233) | -0.19R (100) |
> | Depth | -0.02R (325) | -0.04R (141) |
> | Alignment | -0.11R (303) | +0.00R (133) |
> | Breakeven | -0.03R (578) | -0.02R (255) |
>
> - The recommended rule went from slightly ahead to clearly behind. Its gain had come from
>   gold, and gold itself turned negative in the later months under every entry rule.
> - No option is reliably better than the current profile. The ranges on 100 to 250 trades are
>   about ±0.4R wide, so differences of 0.1R either way are noise.
> - The entry options also moved away from how the trader enters. Of 86 swing entries, the
>   current profile fires within 12 hours of 24; structure 14, pivot 14, depth 15, structure +
>   pivot 13. (The profile was fitted to that score, so it starts with an advantage.)
> - The options stay in the code, switched off, with tests. `profile.proposed.json` was not kept.

**Paper-test structure + pivot on the withheld candles. Keep the hourly profile as it is.** For a buy, wait for the correction low to become a confirmed 1H higher low and for price to close above both the indication line and the last 1H swing high of the pullback. Mirror for sells. This tests whether the trader waits for both sides of the turn.

The proposed profile (`profile.proposed.json`, not kept) changes only `trigger` from `either` to `structure` and `confirm_pullback` to `true`. It keeps Daily context, the 4H setup, 1H entry, 5.4R target and all six markets. Its `learned_from` block records the original profile's provenance. The proposed settings have **no new measured match rate** against the trader's entries.

The proposal averaged **+0.048R** after spread against **−0.025R** for the original. The improvement of about 0.073R per trade is uncertain. Its paired 95% range runs from −0.190R to +0.334R. Gold earned +23.3R of the combined +10.8R. The other five markets together averaged −0.065R over 193 trades. These results do not establish a profitable edge.

## Everything tried

Eight configurations including the baseline. I remeasured the unchanged profile first, then ran six single changes and one combination chosen before seeing the single-change results. There was no grid search, market pruning or tuning of cutoffs. Each row is a new engine replay. Changing when a trade closes can free the symbol for another setup.

All returns are in units of original stop risk (R). Gross is before spread. Net wins, net mean, the two ranges and total are after spread. The first range is for the row's mean. The last is for its change in mean versus the profile, resampling the same calendar months for both. Open counts are excluded from all returns.

| Rules | Closed | Open | Net wins | Gross mean | Net mean | 95% net mean | Total net | 95% change |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Profile | 453 | 3 | 16.1% | +0.031 | -0.025 | -0.237 to +0.200 | -11.3 | — |
| Structure | 231 | 2 | 15.6% | -0.003 | -0.026 | -0.330 to +0.280 | -5.9 | -0.258 to +0.269 |
| Pivot | 356 | 3 | 16.0% | +0.025 | -0.015 | -0.250 to +0.237 | -5.4 | -0.237 to +0.250 |
| Depth | 322 | 3 | 16.1% | +0.034 | -0.011 | -0.268 to +0.247 | -3.5 | -0.202 to +0.226 |
| Alignment | 301 | 2 | 15.0% | -0.043 | -0.100 | -0.353 to +0.173 | -30.1 | -0.286 to +0.111 |
| Sessions | 338 | 3 | 16.9% | +0.079 | +0.023 | -0.225 to +0.274 | +7.9 | -0.119 to +0.201 |
| Breakeven | 576 | 2 | 9.2% | +0.033 | -0.023 | -0.161 to +0.124 | -13.5 | -0.186 to +0.185 |
| Structure + pivot | 227 | 2 | 16.7% | +0.071 | +0.048 | -0.261 to +0.358 | +10.8 | -0.190 to +0.334 |

## What each change tested

Passages refer to the [rulebook](ICC_RULEBOOK.md). The [strategy notes](ASTRA_UNDERSTANDING.md) separate what Sci teaches from the mechanical choices.

- **Structure** uses the existing `trigger="structure"`. *Continuation* calls for a “second push” out of the range. Require a close past the last confirmed 1H swing in the trade direction since the extreme as well as past the line. Dropping the touch-only route roughly halved the sample. The mean barely moved. The improvement in the earlier [validation](VALIDATION.md) did not carry over to this isolated change on the shorter history.
- **Pivot** sets `confirm_pullback=true`. *Correction* calls for a higher low or lower high. Require a confirmed 1H pivot at the deepest price of this correction, strictly inside the creator, with the pivot bar at or after correction start. A deeper wick requires fresh confirmation. The existing three bars to the right must close before the pivot counts. This helped slightly overall but fell from +0.485R in late 2025 to −0.472R in early 2026.
- **Depth** sets `require_depth=true`. Under *Judgement calls*, the pullback minimums are meant to rule out small dips. Even a retest must now cover both the existing 40% of the leg and one 4H ATR before correction starts. The mean improved by about 0.014R and remained negative.
- **Alignment** sets `bias_filter="aligned"`. *Timeframes must match* also warns of Daily lag. At the entry close the latest 4H break must agree and the latest completed Daily trend must agree or be unclear. This allows a neutral Daily and rejects an opposing break. It hurt the most, especially on BTC and GBPUSD. Last-break direction can mistake a correction for a reversal.
- **Sessions** sets `london_ny_only=true`. *Other rules* favours London and New York. Use the engine's existing labels, 03:00 inclusive to 17:00 exclusive in New York local time at entry close, with no exit restriction. When the session or alignment check fails, the engine skips that signal and retires the setup. Sessions improved the mean, but 38 BTC trades earned about +37R against +7.9R overall. EURUSD got substantially worse. I would leave the filter off.
- **Breakeven** sets `breakeven_at_extreme=true`. *Target* treats the indication extreme as the first destination. The stop adjustment is my hypothesis. Sci does not specify it. After an open trade reaches the extreme, keep the 5.4R target and move the stop to entry starting with the next bar. The original stop wins a same-bar conflict. A scratch still pays spread. Median holding time fell to eight hours and total losses grew.
- **Structure + pivot** combines the first two checks. Median holding time went from 16 to 78 hours and the share held at least 12 hours went from 57.2% to 83.7%. Mean spread fell from 0.056R to 0.024R. This better fits the stated swing horizon without filtering on future holding time. It beat the profile in three of five periods and four of six markets. The gain over structure alone comes from very few differences. They share 214 closed entries by symbol, direction and time. The 17 unique to structure lost 17.5R. The 13 unique to the combination lost 0.8R.

## By market

Each cell gives mean net R and closed trades in parentheses. GBPJPY lost under every rule. Only gold and EURUSD were positive for the proposal. Restricting the watchlist to those two after seeing the results would overstate the evidence.

| Rules | BTCUSD | EURUSD | GBPJPY | GBPUSD | XAGUSD | XAUUSD |
|---|---:|---:|---:|---:|---:|---:|
| Profile | +0.273 (68) | -0.379 (77) | -0.298 (92) | -0.236 (78) | +0.119 (68) | +0.528 (70) |
| Structure | -0.068 (27) | +0.131 (39) | -0.225 (40) | -0.305 (53) | -0.172 (37) | +0.637 (35) |
| Pivot | +0.181 (58) | -0.229 (56) | -0.330 (63) | +0.103 (67) | -0.096 (59) | +0.310 (53) |
| Depth | +0.008 (49) | +0.012 (49) | -0.212 (54) | -0.388 (59) | +0.069 (61) | +0.514 (50) |
| Alignment | -0.283 (42) | -0.334 (54) | -0.096 (66) | -0.532 (48) | +0.195 (50) | +0.536 (41) |
| Sessions | +0.971 (38) | -0.637 (63) | -0.391 (67) | +0.123 (71) | +0.143 (51) | +0.443 (48) |
| Breakeven | -0.006 (86) | -0.143 (116) | -0.171 (110) | -0.220 (106) | +0.188 (83) | +0.403 (75) |
| Structure + pivot | -0.068 (27) | +0.193 (37) | -0.224 (40) | -0.133 (50) | -0.055 (39) | +0.685 (34) |

## By half-year of entry

Mean net R (closed trades), by UTC entry close. The first and last periods are partial. FX starts 13–14 February 2024, silver and gold 9–10 July, and BTC 1 December. The changing market mix limits comparisons. The proposal still lost in the first three periods and lagged the profile in January–March 2026.

| Rules | 2024 H1 | 2024 H2 | 2025 H1 | 2025 H2 | 2026 Jan–Mar |
|---|---:|---:|---:|---:|---:|
| Profile | +0.000 (42) | -0.242 (93) | -0.299 (127) | +0.180 (140) | +0.470 (51) |
| Structure | -0.264 (25) | -0.113 (49) | -0.028 (58) | +0.030 (67) | +0.183 (32) |
| Pivot | -0.110 (34) | -0.131 (70) | -0.215 (101) | +0.485 (105) | -0.472 (46) |
| Depth | -0.384 (29) | +0.129 (70) | -0.204 (84) | +0.238 (95) | -0.155 (44) |
| Alignment | -0.443 (30) | -0.259 (64) | -0.248 (79) | +0.062 (86) | +0.334 (42) |
| Sessions | -0.166 (36) | -0.200 (81) | -0.131 (90) | +0.370 (99) | +0.165 (32) |
| Breakeven | -0.254 (57) | -0.007 (120) | -0.128 (165) | +0.048 (167) | +0.223 (67) |
| Structure + pivot | -0.233 (24) | -0.026 (51) | -0.011 (57) | +0.198 (63) | +0.183 (32) |

## Reproduction and limits

Run `python -m experiments.astra --offline` from the repository root. The [script](../experiments/astra.py) reads only cached 1H CSVs with opens before 1 April 2026 UTC. It uses [validate.py](../icc/validate.py) for costs, summary and 10,000 trade resamples with replacement (seed 1, 2.5th and 97.5th percentiles). It prints the same ranges for every market and period. The paired check draws 26 months with replacement 10,000 times, keeping all instruments and trades within each drawn entry month together and dividing each strategy's resampled total by its own trade count.

One round-trip spread divided by initial risk is charged per closed trade. Assumed spreads in price units are gold 0.30, silver 0.03, GBPJPY 0.025, EURUSD 0.00008, GBPUSD 0.00012 and BTC 30. The simulation uses hourly close entries, starts checking exits on the next bar and gives the stop priority over the target. It omits commission, slippage, variable spreads and overnight financing. Financing matters particularly for the longer holds. Summed R ignores portfolio sizing and overlapping exposures.

Individual trades can cluster. The paired check preserves some clustering but has few months and cannot capture every change of market conditions. Neither range corrects for trying multiple rules. Prior research and the original profile already used historical data. Treat these comparisons as exploratory. Freeze both profiles for the one withheld comparison, report the same net and market breakdowns, and check whether the improvement survives outside gold.

## TradingView if adopted later

Pine is unchanged. On the 1H chart with a 4H setup, select the existing `structure` trigger. Add an optional confirmation flag per direction using the existing closed-bar `ePL` for buys or `ePH` for sells. The pivot's bar (`bar_index - entryN`) must be at or after correction start, its price must equal the current correction extreme, and it must be strictly inside the creator. Keep that confirmation through shallower pivots. Clear it on a deeper extreme, new correction or setup reset. Require the flag alongside the existing trigger on the confirmation close or later. Preserve higher-timeframe sampling and alert text. No new Pine built-ins were used.
