"""Command line: python -m icc <command>."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

from . import checklist, engine, notify, report, trades as trades_mod
from .config import DEFAULT_WATCHLIST, Config, resolve
from .data import get_candles

PAPER_FILE = Path("data/paper.json")
# A "read" is one way of reading the ICC: which timeframe holds the setup. Each has its own
# settings file, its own paper ledger and, apart from the first, a label on its alerts.
READS = {
    "4h": (Path("profile.json"), PAPER_FILE, ""),
    "daily": (Path("profile.daily.json"), Path("data/paper.daily.json"), "Daily setup"),
    # The moves inside a 4H trend: a heads-up to look at the chart, not a read the agent trades.
    "1h": (Path("profile.1h.json"), Path("data/paper.1h.json"), "1H setup"),
}
ALERT_TYPES = ("entry", "indication", "correction", "invalid", "exit")


def _read(a) -> tuple[Config, Path, str]:
    """Settings, paper ledger and alert label for the read chosen with --read."""
    profile, ledger, label = READS[getattr(a, "read", "4h")]
    if label and not profile.exists():
        raise SystemExit(f"{profile} is missing, so the {label.lower()} read has no settings.")
    return Config.load(profile), ledger, label


def _run_all(symbols: list[str], cfg: Config, refresh: bool, label: str = "") -> list[engine.Result]:
    out = []
    for name in symbols:
        inst = resolve(name)
        try:
            res = engine.run(get_candles(inst, cfg.entry_tf, refresh=refresh), inst, cfg)
        except Exception as e:  # one bad feed should not stop the rest of the watchlist
            print(f"{name}: could not load candles ({e})", file=sys.stderr)
            continue
        if label:
            for e in res.events:
                e["read"] = label
                if cfg.bias_tf != "1D":  # say which bigger trend the entry is measured against
                    e["bias_tf"] = cfg.bias_tf
        out.append(res)
    return out


def cmd_scan(a) -> int:
    cfg, _, label = _read(a)
    results = _run_all(a.symbols or DEFAULT_WATCHLIST, cfg, not a.offline, label)
    if label:
        print(f"{label}: ICC read on the {cfg.setup_tf} chart, entries on the {cfg.entry_tf}\n")
    cutoff = pd.Timestamp.now(tz="UTC") - pd.Timedelta(hours=a.hours)
    wanted = ALERT_TYPES if a.all else ("entry", "exit", "correction") if a.heads_up else ("entry", "exit")
    recent = sorted(
        (e for r in results for e in r.events if e["time"] >= cutoff and e["type"] in wanted),
        key=lambda e: e["time"],
    )
    print("\n\n".join(report.describe_state(r.state) for r in results))
    flags = []
    for r in results:
        s = r.state["setup"]
        if s and s["phase"] == "correction":
            c = checklist.checks(r.state, s["direction"], cfg.entry_tf)
            star = "  <-- all three pass" if c["passed"] == 3 else ""
            flags.append(f"{r.symbol:<7} {s['direction']:<4} {checklist.one_line(c)}{star}")
    print("\n--- your checklist on setups in their correction ---")
    print("\n".join(flags) or "no setup is in its correction")
    print(f"\n--- events in the last {a.hours:g} hours ---")
    print("\n".join(report.describe_event(e) for e in recent) or "none")
    if a.notify:
        if not notify.channels():
            print("\n--notify given but no channel is configured (see README: Alerts).", file=sys.stderr)
            return 1
        fresh, sent = notify.unseen(recent), []
        for e in fresh:
            if notify.send(report.describe_event(e)):  # marked only once a channel took it
                notify.mark_sent([e])
                sent.append(e)
        print(f"\nsent {len(sent)} new alert(s) to {', '.join(notify.channels())}")
        if len(sent) < len(fresh):
            print(f"{len(fresh) - len(sent)} alert(s) could not be sent and will be tried again next run", file=sys.stderr)
    return 0


def cmd_record(a) -> int:
    """Append what every read sees right now to the permanent record."""
    from . import forward

    reads, now = {}, pd.Timestamp.now(tz="UTC")
    for name, (profile, ledger, _) in READS.items():
        if not profile.exists():
            continue
        cfg = Config.load(profile)
        # each read's record begins when its paper ledger began; a read without one begins now
        since = (pd.Timestamp(a.since, tz="UTC") if a.since
                 else pd.Timestamp(json.loads(ledger.read_text())["started"]) if ledger.exists() else now)
        reads[name] = (cfg, _run_all(a.symbols or DEFAULT_WATCHLIST, cfg, not a.offline), since)
    c = forward.append(reads, now, Path(a.dir))
    print(f"record: {c['new']} new event(s), {c['late']} of them found late, {c['revised']} revised, "
          f"{c['vanished']} no longer in the replay  ->  {a.dir}/events.jsonl")
    return 0


def cmd_orders(a) -> int:
    """What the agent wants placed on its paper account right now, as JSON. Places nothing."""
    from . import orders

    now = pd.Timestamp(a.now, tz="UTC") if a.now else pd.Timestamp.now(tz="UTC")
    todo = []
    for name in a.reads:
        profile, _, _ = READS[name]
        todo += orders.pending(name, _run_all(a.symbols or DEFAULT_WATCHLIST, Config.load(profile), not a.offline),
                               now, a.within)
    prices = dict(x.upper().split("=") for x in a.price)
    out = []
    for p in todo:
        if p["market"] not in prices:
            out.append(p)
            continue
        inst, per_point = resolve(p["market"]), 1.0
        if p["market"].endswith("JPY"):  # profit is in yen: convert at the latest USDJPY close
            per_point = 1.0 / float(get_candles(resolve("USDJPY"), "1H", refresh=not a.offline)["close"].iloc[-1])
        out.append(orders.ticket(p, float(prices[p["market"]]), inst.kind, per_point, a.risk))
    print(json.dumps({"now": now.isoformat(), "entries": out}, indent=2))
    return 0


def cmd_check(a) -> int:
    cfg, _, _ = _read(a)
    inst = resolve(a.symbol)
    df = get_candles(inst, cfg.entry_tf, refresh=not a.offline)
    now = pd.Timestamp(a.at, tz="America/New_York").tz_convert("UTC") if a.at else pd.Timestamp.now(tz="UTC")
    step = pd.Timedelta(hours=1) if cfg.entry_tf == "1H" else df.index[1] - df.index[0]
    df = df[df.index + step <= now]  # only candles closed by then
    if df.empty:
        print(f"No closed {cfg.entry_tf} candles for {inst.name} before {now}.", file=sys.stderr)
        return 1
    state = engine.run(df, inst, cfg, now=now).state
    print(checklist.describe(checklist.checks(state, a.direction, cfg.entry_tf, when=now), cfg.setup_tf))
    return 0


def cmd_backtest(a) -> int:
    cfg, _, _ = _read(a)
    results = _run_all(a.symbols or DEFAULT_WATCHLIST, cfg, not a.offline)
    since = pd.Timestamp(a.since, tz="UTC") if a.since else None
    everything = []
    for r in results:
        tr = [t for t in r.trades if since is None or t["time"] >= since]
        everything += tr
        print(report.stats_line(r.symbol, report.stats(tr)))
    everything.sort(key=lambda t: t["time"])
    print(report.stats_line("ALL", report.stats(everything)))
    if everything:
        print(f"period: {everything[0]['time']:%d %b %Y} to {everything[-1]['time']:%d %b %Y}; "
              "results in R (1R = the amount risked per trade), before spread and commission")
    if a.csv:
        pd.DataFrame(everything).to_csv(a.csv, index=False)
        print(f"wrote {a.csv}")
    return 0


def cmd_paper(a) -> int:
    cfg, ledger, label = _read(a)
    if a.reset or not ledger.exists():
        ledger.parent.mkdir(parents=True, exist_ok=True)
        start = pd.Timestamp(a.since, tz="UTC") if a.since else pd.Timestamp.now(tz="UTC")
        ledger.write_text(json.dumps({"started": start.isoformat(), "equity": a.equity, "risk_pct": a.risk}))
        name = f"Paper account ({label.lower()})" if label else "Paper account"
        print(f"{name} opened at {start:%d %b %Y %H:%M} UTC with {a.equity:,.0f}, risking {a.risk}% per trade.\n")
    book = json.loads(ledger.read_text())
    start = pd.Timestamp(book["started"])
    results = _run_all(a.symbols or DEFAULT_WATCHLIST, cfg, not a.offline)
    mine = sorted((t for r in results for t in r.trades if t["time"] >= start), key=lambda t: t["time"])
    risk_cash = book["equity"] * book["risk_pct"] / 100
    for t in mine:
        r = t["r"] if t["status"] == "closed" else t.get("r_open", 0.0)
        tag = t["exit_reason"] if t["status"] == "closed" else "OPEN"
        print(f"{t['time']:%d %b %H:%M}  {t['symbol']:<7} {t['direction']:<4} entry {report.px(t['entry'])}  "
              f"stop {report.px(t['stop'])}  target {report.px(t['target'])}  {tag:<6} {r:+.2f}R  {r * risk_cash:+,.0f}")
    s = report.stats(mine)
    print(report.stats_line("PAPER", s) if mine else f"No paper trades yet since {start:%d %b %Y %H:%M} UTC.")
    if s["trades"]:
        print(f"closed P&L {s['total_r'] * risk_cash:+,.0f} on {book['equity']:,.0f} "
              f"(fixed {book['risk_pct']}% risk per trade, before spread and commission)")
    return 0


def cmd_validate(a) -> int:
    from . import news, validate

    cfg = Config.load()
    names = a.symbols or DEFAULT_WATCHLIST
    candles = {}
    for name in names:
        try:
            candles[name] = get_candles(resolve(name), cfg.entry_tf, refresh=not a.offline)
        except Exception as e:
            print(f"{name}: could not load candles ({e})", file=sys.stderr)
    cs, trades = validate.grid_trades(candles, cfg)
    pid = cs.index(validate.profile_combo(cfg))
    prof = trades[trades["combo"] == pid].sort_values("time")

    def line(label, r):
        s, b = validate.summarize(r), validate.bootstrap(r)
        return (f"{label:<34} {s['trades']:>4} trades  win {s['win_rate']:.0%}  avg {s['avg_r']:+.2f}R  "
                f"likely range {b['low']:+.2f} to {b['high']:+.2f}R  chance above zero {b['p_above_zero']:.0%}")

    print("Your current settings (profile.json), every trade since the data starts:")
    print(line("  before costs", prof["r"]))
    print(line("  after a typical spread", prof["r_net"]))
    print("\nBy market, after spread:")
    for sym, g in prof.groupby("symbol"):
        print(line(f"  {sym}", g["r_net"]))

    folds, oos = validate.walk_forward(trades, pid, a.train_days, a.test_days)
    print(f"\nWalk-forward: pick the best of {len(cs)} setting combinations on {a.train_days} days, "
          f"trade the next {a.test_days} days unseen.")
    for f in folds.itertuples():
        print(f"  test {f.test}: picked #{f.picked} {f.test_avg:+.2f}R over {f.test_trades}   "
              f"profile {f.profile_avg:+.2f}R over {f.profile_trades}")
    if len(oos):
        same = prof[prof["time"] >= oos["time"].min()]
        print(line("  re-tuned each window (unseen)", oos["r_net"]))
        print(line("  profile, same windows", same["r_net"]))

    events = Path(news.EVENTS_FILE)
    if events.exists():
        ev = news.load_events(events)
        near = news.near_news(prof["symbol"], prof["time"], ev, pd.Timedelta(hours=a.news_hours), pd.Timedelta(hours=a.news_hours))
        print(f"\nEntries within {a.news_hours:g}h of high-impact news ({events}):")
        print(line("  near news", prof.loc[near, "r_net"]))
        print(line("  the rest", prof.loc[~near, "r_net"]))
    print("\nR = the amount risked per trade. Spread assumptions: icc/validate.py SPREAD.")
    return 0


def cmd_import(a) -> int:
    df = trades_mod.import_files(a.files, a.tz)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(a.out, index=False)
    print(trades_mod.summarize(df))
    print(f"\nsaved {len(df)} trades to {a.out}; next: python -m icc review")
    return 0


def cmd_review(a) -> int:
    from . import review as review_mod

    cfg = Config.load()
    t = review_mod.closed_since(trades_mod.load_trades(a.trades), a.since)
    print(review_mod.report(review_mod.score(t, cfg, refresh=not a.offline), cfg, a.since))
    return 0


def cmd_learn(a) -> int:
    from . import learn as learn_mod

    out = learn_mod.learn(trades_mod.load_trades(a.trades), tol_hours=a.tolerance, refresh=not a.offline,
                          force=a.force, min_hold_hours=a.min_hold)
    best = out["table"].iloc[0]
    print(f"{out['trades']} trades analysed; best rule settings reproduce {int(best.your_trades_matched)} of them "
          f"({best.recall:.0%}), with {best.precision:.0%} of their signals being trades you took.")
    for n in out["notes"]:
        print(" -", n)
    print("\nprofile.json updated; scan, backtest and paper now use it." if out["applied"]
          else f"\nToo few trades (< {learn_mod.MIN_TRADES}) to change settings; rerun with --force to apply anyway.")
    print("full write-up: reports/learn_report.md")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="icc", description="ICC (Indication, Correction, Continuation) trading agent")
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp, reads=True):
        sp.add_argument("symbols", nargs="*", help=f"default: {' '.join(DEFAULT_WATCHLIST)}")
        sp.add_argument("--offline", action="store_true", help="use cached candles, do not download")
        if reads:
            sp.add_argument("--read", choices=list(READS), default="4h",
                            help="which ICC read to use: the 4H setup (default), the Daily setup, or the 1H setup "
                                 "(moves inside the 4H trend; a heads-up only)")

    s = sub.add_parser("scan", help="where every market stands right now, and fresh entries")
    common(s)
    s.add_argument("--hours", type=float, default=24, help="how far back to list events")
    s.add_argument("--all", action="store_true", help="also list indications, corrections and dead setups")
    s.add_argument("--notify", action="store_true", help="send new events to Telegram / Discord")
    s.add_argument("--heads-up", action="store_true",
                   help="also list (and send) the moment a setup starts its pullback, before any entry")
    s.set_defaults(fn=cmd_scan)

    s = sub.add_parser("record", help="append what every read sees now to a permanent record (the hourly job runs this)")
    common(s, reads=False)
    s.add_argument("--dir", default="record", help="folder holding events.jsonl and runs.jsonl")
    s.add_argument("--since", help="record events from this UTC date on (default: when each read's paper ledger began)")
    s.set_defaults(fn=cmd_record)

    s = sub.add_parser("orders", help="the agent's fresh entries as paper-account order tickets (prints only, places nothing)")
    common(s, reads=False)
    s.add_argument("--reads", nargs="+", choices=list(READS), default=["4h", "daily"], help="which reads trade")
    s.add_argument("--within", type=float, default=70, help="minutes after the candle close an entry stays actionable")
    s.add_argument("--price", action="append", default=[], metavar="MARKET=PRICE",
                   help="the paper feed's current price; with it the ticket (quantity, stop, target) is worked out")
    s.add_argument("--risk", type=float, default=1000.0, help="US dollars risked per trade")
    s.add_argument("--now", help="pretend it is this UTC time (for testing)")
    s.set_defaults(fn=cmd_orders)

    s = sub.add_parser("check", help="your pre-trade checklist for one market and direction")
    s.add_argument("symbol")
    s.add_argument("direction", choices=["buy", "sell"])
    s.add_argument("--offline", action="store_true", help="use cached candles, do not download")
    s.add_argument("--read", choices=list(READS), default="4h", help="which setup timeframe to show: 4H (default), Daily or 1H")
    s.add_argument("--at", help="check as of this New York time instead of now, e.g. '2026-11-10 04:00'")
    s.set_defaults(fn=cmd_check)

    s = sub.add_parser("backtest", help="replay the rules over history")
    common(s)
    s.add_argument("--since", help="YYYY-MM-DD")
    s.add_argument("--csv", help="write every trade to this file")
    s.set_defaults(fn=cmd_backtest)

    s = sub.add_parser("paper", help="forward-test ledger: trades the agent has taken since the start date")
    common(s)
    s.add_argument("--since", help="start date for a new ledger (default: now)")
    s.add_argument("--equity", type=float, default=10_000)
    s.add_argument("--risk", type=float, default=1.0, help="percent of equity risked per trade")
    s.add_argument("--reset", action="store_true", help="start a new ledger")
    s.set_defaults(fn=cmd_paper)

    s = sub.add_parser("validate", help="walk-forward, bootstrap, spread and news checks of the current settings")
    common(s, reads=False)
    s.add_argument("--train-days", type=int, default=365)
    s.add_argument("--test-days", type=int, default=90)
    s.add_argument("--news-hours", type=float, default=2.0, help="window either side of a release")
    s.set_defaults(fn=cmd_validate)

    s = sub.add_parser("import-trades", help="read TradingView Paper Trading exports (order history, balance history, activity log, fill list)")
    s.add_argument("files", nargs="+", help="the exported CSVs, or a folder holding them")
    s.add_argument("--tz", default="America/New_York", help="timezone the export's times are in")
    s.add_argument("--out", default="data/my_trades.csv")
    s.set_defaults(fn=cmd_import)

    s = sub.add_parser("review", help="your own trades against your checklist and habits (totals only)")
    s.add_argument("--trades", default="data/my_trades.csv")
    s.add_argument("--since", help="only trades entered on or after this date (YYYY-MM-DD, New York)")
    s.add_argument("--offline", action="store_true", help="use cached candles, do not download")
    s.set_defaults(fn=cmd_review)

    s = sub.add_parser("learn", help="tune the rules to the trades you actually took")
    s.add_argument("--trades", default="data/my_trades.csv")
    s.add_argument("--tolerance", type=float, default=12.0, help="hours between your entry and a signal to count as a match")
    s.add_argument("--offline", action="store_true")
    s.add_argument("--min-hold", type=float, default=0.0, metavar="HOURS",
                   help="learn only from trades held at least this many hours (e.g. 12 for swing trades)")
    s.add_argument("--force", action="store_true", help="apply settings even with very few trades")
    s.set_defaults(fn=cmd_learn)

    a = p.parse_args(argv)
    return a.fn(a)
