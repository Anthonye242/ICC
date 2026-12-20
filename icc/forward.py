"""A permanent record of what the agent saw, written as it happens.

The paper ledgers are rebuilt from candles every hour, so a revised candle can quietly change
their history, and a replay cannot say when the job first saw a signal. This module appends
each event once, with the time the job first saw it, and never rewrites a line:

  events.jsonl   one line per event (read, market, type, candle close, the trade plan or the
                 result), plus `first_seen`, `late` when it was found more than two hours
                 after its candle closed (an outage, a late start or revised candles), and
                 `settings`, a short fingerprint of the profile that produced it
  runs.jsonl     one line per run, quiet hours included: when it ran and how fresh each
                 market's candles were

Later lines can add to the story without touching earlier ones: `revised` when a replay shows
different prices for an event already recorded, `vanished` when a recorded event is no longer
in the replay. Only the agent's own signals go in here; nothing from anyone's account.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict
from pathlib import Path

import pandas as pd

from .config import Config

TYPES = ("indication", "correction", "invalid", "entry", "exit")
LATE = pd.Timedelta(hours=2)
RECHECK = pd.Timedelta(days=10)  # how far back recorded events are compared with the replay
_PLAN = ("direction", "entry", "stop", "target", "rr", "level", "extreme", "creator", "reason", "r", "session")
_PRICES = ("entry", "stop", "target", "r")


def fingerprint(cfg: Config) -> str:
    return hashlib.sha1(json.dumps(asdict(cfg), sort_keys=True, default=str).encode()).hexdigest()[:8]


def key(read: str, e: dict) -> str:
    return f"{read}|{e['symbol']}|{e['type']}|{pd.Timestamp(e['time']).isoformat()}"


def _clean(v):
    if isinstance(v, pd.Timestamp):
        return v.isoformat()
    if isinstance(v, float):
        return None if pd.isna(v) else round(v, 6)
    return v.item() if hasattr(v, "item") else v


def _load(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()] if path.exists() else []


def append(reads: dict[str, tuple[Config, list, pd.Timestamp]], now: pd.Timestamp, folder: Path) -> dict:
    """Add this run to the record in `folder`. `reads` maps a read's name to its settings, its
    engine results and the time its record begins (earlier events are left out). Returns counts."""
    folder.mkdir(parents=True, exist_ok=True)
    ev_file, run_file = folder / "events.jsonl", folder / "runs.jsonl"
    known: dict[str, dict] = {}
    flagged: set[tuple[str, str]] = set()
    for row in _load(ev_file):
        if row["type"] in ("revised", "vanished"):
            flagged.add((row["type"], row["of"] + "|" + json.dumps(row.get("now"), sort_keys=True)))
            if row["type"] == "revised":  # compare later replays with the latest known prices
                known[row["of"]] = {**known.get(row["of"], {}), **row["now"]}
        else:
            known[row["key"]] = row
    out, counts, run = [], {"new": 0, "late": 0, "revised": 0, "vanished": 0}, {"run": now.isoformat(), "reads": {}}
    for name, (cfg, results, since) in reads.items():
        settings, seen_now, fresh = fingerprint(cfg), set(), {}
        for res in results:
            fresh[res.symbol] = _clean(res.state["last_bar"])
            for e in res.events:
                if e["type"] not in TYPES or e["time"] < since:
                    continue
                k = key(name, e)
                seen_now.add(k)
                plan = {f: _clean(e[f]) for f in _PLAN if f in e}
                if k not in known:
                    late = now - e["time"] > LATE
                    row = {"key": k, "read": name, "symbol": e["symbol"], "type": e["type"],
                           "time": _clean(e["time"]), **plan, "first_seen": now.isoformat(), "late": bool(late),
                           "settings": settings}
                    out.append(row)
                    known[k] = row
                    counts["new"] += 1
                    counts["late"] += late
                    continue
                changed = {f: plan[f] for f in _PRICES if f in plan and plan[f] != known[k].get(f)}
                mark = ("revised", k + "|" + json.dumps(changed, sort_keys=True))
                if changed and mark not in flagged:
                    out.append({"type": "revised", "of": k, "now": changed, "seen": now.isoformat()})
                    flagged.add(mark)
                    known[k] = {**known[k], **changed}
                    counts["revised"] += 1
        watched = {res.symbol for res in results}
        for k, row in known.items():
            gone = (row.get("read") == name and row["symbol"] in watched and k not in seen_now
                    and now - pd.Timestamp(row["time"]) <= RECHECK and ("vanished", k + "|null") not in flagged)
            if gone:
                out.append({"type": "vanished", "of": k, "seen": now.isoformat()})
                flagged.add(("vanished", k + "|null"))
                counts["vanished"] += 1
        run["reads"][name] = {"settings": settings, "last_bar": fresh}
    run.update(counts)
    if out:
        with ev_file.open("a") as f:
            f.writelines(json.dumps(row) + "\n" for row in out)
    with run_file.open("a") as f:
        f.write(json.dumps(run) + "\n")
    return counts
