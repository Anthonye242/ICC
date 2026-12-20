"""Turn engine output into numbers and readable text."""
from __future__ import annotations

import pandas as pd

from . import checklist


def px(v) -> str:
    if v is None or pd.isna(v):
        return "-"
    return f"{v:.5f}" if abs(v) < 20 else f"{v:,.2f}"


def stats(trades: list[dict]) -> dict:
    closed = [t for t in trades if t["status"] == "closed"]
    if not closed:
        return {"trades": 0}
    r = pd.Series([t["r"] for t in closed])
    equity = r.cumsum()
    return {
        "trades": len(r),
        "win_rate": float((r > 0).mean()),
        "avg_r": float(r.mean()),
        "total_r": float(r.sum()),
        "avg_planned_rr": float(pd.Series([t["rr"] for t in closed]).mean()),
        "max_drawdown_r": float((equity.cummax().clip(lower=0) - equity).max()),
        "longest_losing_run": int(_longest_run(r <= 0)),
    }


def _longest_run(mask: pd.Series) -> int:
    best = cur = 0
    for m in mask:
        cur = cur + 1 if m else 0
        best = max(best, cur)
    return best


def stats_line(name: str, s: dict) -> str:
    if not s["trades"]:
        return f"{name:<8} no closed trades"
    return (
        f"{name:<8} {s['trades']:>4} trades   win {s['win_rate']:>4.0%}   avg {s['avg_r']:+.2f}R   "
        f"total {s['total_r']:+6.1f}R   planned RR {s['avg_planned_rr']:.2f}   "
        f"max drawdown {s['max_drawdown_r']:.1f}R   worst losing run {s['longest_losing_run']}"
    )


_ARROW = {1: "up", -1: "down", 0: "unclear"}


def describe_state(st: dict) -> str:
    trend = "  ".join(f"{tf} {_ARROW[v]}" for tf, v in st["trend"].items())
    lines = [f"{st['symbol']}  {px(st['price'])}   trend: {trend}"]
    s = st["setup"]
    if s:
        lines.append(
            f"  {s['direction'].upper()} setup in {s['phase']} phase: indication level {px(s['indication_level'])}, "
            f"extreme {px(s['indication_extreme'])}, creator {px(s['creator'])}"
        )
        if st["waiting_for"]:
            lines.append(f"  waiting for {st['waiting_for']}")
    else:
        lines.append("  no active setup")
    t = st["open_trade"]
    if t:
        lines.append(
            f"  IN TRADE: {t['direction']} from {px(t['entry'])}, stop {px(t['stop'])}, target {px(t['target'])}"
        )
    return "\n".join(lines)


def describe_event(e: dict) -> str:
    if e.get("read"):  # an event from a second read (for example the Daily setup) says so up front
        return f"[{e['read']}] " + describe_event({k: v for k, v in e.items() if k != "read"})
    if e.get("bias_tf"):  # a read measured against a trend other than the Daily: say where the entry sits in it
        tf, plain = e["bias_tf"], describe_event({k: v for k, v in e.items() if k != "bias_tf"})
        if e["type"] != "entry":
            return plain
        d, trend = (1 if e["direction"] == "buy" else -1), e["bias_trend"]
        where = (f"with the {tf} {_ARROW[trend]}trend: the pullback looks finished" if trend == d
                 else f"against the {tf} {_ARROW[trend]}trend: a pullback move, smaller and faster" if trend == -d
                 else f"the {tf} trend is unclear")
        return plain.replace(f"daily trend {_ARROW[trend]}", f"{tf} trend {_ARROW[trend]}") + f"\n  {where}"
    when = f"{e['time']:%a %d %b %H:%M} UTC"
    sym, kind = e["symbol"], e["type"]
    if kind == "entry":
        t2 = f", then {px(e['target2'])}" if e.get("target2") else ""
        return (
            f"ICC ENTRY  {sym} {e['direction'].upper()}  {when}\n"
            f"  entry {px(e['entry'])}   stop {px(e['stop'])}   target {px(e['target'])}{t2}   RR {e['rr']:.1f}\n"
            f"  indication level {px(e['indication_level'])}, correction held {px(e['correction_extreme'])}, "
            f"{e['session']} session, daily trend {_ARROW[e['bias_trend']]}\n"
            f"  your {checklist.one_line(checklist.entry_checks(e))}"
        )
    if kind == "indication":
        if not e.get("primary", True):
            return (f"Counter-break {sym} {e['direction']}  {when}: broke {px(e['level'])} inside the opposite setup's "
                    "correction. Not tradable unless that setup's creator breaks.")
        if e.get("takeover"):
            return (f"Indication  {sym} {e['direction']}  {when}: the opposite setup failed, so the break of "
                    f"{px(e['level'])} now leads. Wait for the correction.")
        return f"Indication  {sym} {e['direction']}  {when}: broke {px(e['level'])}. Do not chase; wait for the correction."
    if kind == "correction":
        return f"Correction  {sym} {e['direction']} setup  {when}: pulling back from {px(e['extreme'])} toward {px(e['level'])}."
    if kind == "invalid":
        return f"Setup dead  {sym} {e['direction']}  {when}: {e['reason']}."
    if kind == "exit":
        return f"Exit        {sym} {e['direction']}  {when}: {e['reason']} hit, {e['r']:+.2f}R."
    if kind == "skipped":
        return f"Skipped     {sym} {e['direction']}  {when}: {e['reason']}."
    return f"{kind} {sym} {when}"
