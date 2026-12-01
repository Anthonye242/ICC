# TradingView Desktop MCP: review and safe setup

A second, unofficial way for Claude Code to work with TradingView, alongside the official
connection (10 requests a day). It drives the **TradingView Desktop app on your own
computer** through its debug port, so it only works in Claude Code running on that
computer, not in a cloud session.

## What was reviewed (1 Dec 2026)

| Repo | Commit | Depth |
|---|---|---|
| `LewisWJackson/tradingview-mcp-jackson` (fork) | `5d6d7bc`, May 2026 | Every place the code touches the network, starts processes, or writes files; the server entry point, connection, UI-control, replay, alert and launch code read in full |
| `tradesdontlie/tradingview-mcp` (the original) | `c05b8f5`, Jul 2026 | The same automated checks, plus its updater; not read line by line |

Findings:

- **No hidden data flows.** The server talks only to the local app (`localhost:9222`) and to
  TradingView's own servers. No obfuscated code. Dependencies come from the npm registry
  and none runs an install script.
- **The fork bundles a live exchange-trading bot.** `scalper-run.js` market-buys XRP on the
  Bitget exchange with 90% of the account's USDT if it is given API keys. It is not part of
  the MCP server and does nothing without keys, but it has no business on your machine.
  The original repo does not contain it.
- **It can do far more than its README lists.** Among its 81 tools are `ui_evaluate` (run
  any JavaScript inside your logged-in TradingView app), `ui_mouse_click`, `ui_keyboard`
  and `ui_type_text`. With those an agent can do anything you can do in the app,
  including placing orders in the trading panel: paper orders today, real ones if a
  broker is ever connected.
- **Launching it force-quits TradingView** before reopening it with the debug port.
- **The debug port is open to every program on the computer** while the app runs that way.
- **The fork is behind the original**, which has since added input checks, three months of
  fixes, and a `tv_update` tool that pulls new code from GitHub and reinstalls.
- Both say they use undocumented TradingView internals and disclaim account bans.

## Recommendation

Use the **original** (`tradesdontlie/tradingview-mcp`) pinned to the reviewed commit, not
the fork, unless you specifically want the fork's "morning brief".

## Guardrails already in this repo

`.claude/settings.json` applies whenever Claude Code runs in this folder with the server
registered under the name `tradingview`:

- **Blocked outright:** `ui_evaluate`, `ui_mouse_click`, `ui_keyboard`, `ui_type_text`,
  `ui_click`, `ui_hover`, `tv_update`. That removes the free-form control that could reach
  the trading panel, and the self-updater.
- **Asks you first:** relaunching the app, creating or deleting alerts, overwriting or
  saving Pine code, clearing drawings, closing tabs.
- Everything else (reading the chart and indicators, changing symbol or timeframe,
  screenshots, replay practice) works normally.

Rules for use:

1. Never connect a live broker in TradingView while it runs with the debug port.
2. Start TradingView in debug mode only when you want the agent to use it; quit it after.
3. Do not update the clone without having the new code reviewed again.

## Install (on your computer)

Needs Node.js 18 or newer, TradingView Desktop, and Claude Code.

```bash
git clone https://github.com/tradesdontlie/tradingview-mcp ~/tradingview-mcp
cd ~/tradingview-mcp
git checkout c05b8f5755ed8e64ea242de88ddbf46aa24d56a4
npm ci --ignore-scripts
claude mcp add --scope user tradingview -- node "$HOME/tradingview-mcp/src/server.js"
```

On Windows use `%USERPROFILE%\tradingview-mcp` in place of `~/tradingview-mcp`.

Then start TradingView with the debug port (this closes TradingView if it is open):

- Mac: `~/tradingview-mcp/scripts/launch_tv_debug_mac.sh`
- Windows: `%USERPROFILE%\tradingview-mcp\scripts\launch_tv_debug.bat`

Open Claude Code **in this repo's folder** (so the guardrails apply) and ask it to run the
`tv_health_check` tool. To have the same guardrails in every folder, copy the
`permissions` block from `.claude/settings.json` into `~/.claude/settings.json`.

## What each connection is for

| | Official connection | Desktop MCP |
|---|---|---|
| Runs from | Cloud or local sessions | Your computer only |
| Limit | 10 requests a day | None stated |
| Use it for | Compile-check and save Pine scripts, occasional checks on your broker's feed | Reading the live chart and the ICC indicator's levels, replay-mode practice |
| Cannot do | Read the paper account, place orders, alert on an indicator | Alert on an indicator; order placement is blocked by the guardrails |
