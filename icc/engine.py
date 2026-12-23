"""The ICC state machine.

Walks entry-timeframe candles one at a time, builds the higher-timeframe candles
from them as they close, and never uses a bar before it has closed. The same
code therefore serves the backtest, the live scan and the paper ledger.

Direction is carried as d = +1 (buy) or -1 (sell); every rule is written once
and mirrored with d. See docs/ICC_RULEBOOK.md for the rules in plain words.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .config import Config, Instrument
from .data import bucket_ids, bucket_is_closed, tf_minutes


@dataclass
class Swing:
    kind: int  # +1 swing high, -1 swing low
    price: float
    time: pd.Timestamp  # time of the pivot bar
    index: int  # bar index within its timeframe


class TF:
    """One timeframe's candles, swings, ATR and trend."""

    def __init__(self, swing_n: int, atr_len: int):
        self.n = swing_n
        self.atr_len = atr_len
        self.t: list[pd.Timestamp] = []
        self.h: list[float] = []
        self.l: list[float] = []
        self.c: list[float] = []
        self.atr = float("nan")
        self._tr_sum = 0.0
        self.swings: list[Swing] = []
        self.ref: dict[int, Swing | None] = {1: None, -1: None}  # latest unbroken swing high / low
        # Most adverse price since each reference swing: the "creator" of a later breakout.
        self.since: dict[int, float] = {1: float("inf"), -1: float("-inf")}
        self.trend = 0

    def add_bar(self, t: pd.Timestamp, h: float, l: float, c: float) -> list[Swing]:
        prev_c = self.c[-1] if self.c else c
        self.t.append(t)
        self.h.append(h)
        self.l.append(l)
        self.c.append(c)
        tr = max(h - l, abs(h - prev_c), abs(l - prev_c))
        k = len(self.c)
        if k <= self.atr_len:
            self._tr_sum += tr
            self.atr = self._tr_sum / k
        else:
            self.atr += (tr - self.atr) / self.atr_len  # Wilder smoothing
        return self._confirm_swings()

    def _confirm_swings(self) -> list[Swing]:
        n, last = self.n, len(self.h) - 1
        p = last - n  # candidate pivot bar; it now has n closed bars to its right
        if p < n:
            return []
        out = []
        if self.h[p] > max(self.h[p - n : p]) and self.h[p] >= max(self.h[p + 1 :]):
            out.append(Swing(1, self.h[p], self.t[p], p))
            self.since[1] = min(self.l[p + 1 :])
        if self.l[p] < min(self.l[p - n : p]) and self.l[p] <= min(self.l[p + 1 :]):
            out.append(Swing(-1, self.l[p], self.t[p], p))
            self.since[-1] = max(self.h[p + 1 :])
        for s in out:
            self.swings.append(s)
            self.ref[s.kind] = s
        return out

    def track(self, h: float, l: float) -> None:
        self.since[1] = min(self.since[1], l)
        self.since[-1] = max(self.since[-1], h)

    def check_break(self, hi: float, lo: float) -> list[tuple[int, Swing, float]]:
        """Breaks of the reference swings by a bar spanning lo..hi -> [(direction, swing, creator)]."""
        out = []
        for d, px in ((1, hi), (-1, lo)):
            s = self.ref[d]
            if s is not None and d * (px - s.price) > 0:
                out.append((d, s, self.since[d]))
                self.ref[d] = None
                self.trend = d
        return out


@dataclass
class Setup:
    d: int
    level: float  # the broken swing: the indication level
    creator: float  # origin of the breakout move; beyond it the setup is dead
    t_ind: pd.Timestamp
    extreme: float  # furthest price of the indication move
    t_ext: pd.Timestamp
    phase: str = "indication"  # indication | correction | entered | invalid | expired | replaced
    corr_ext: float = float("nan")  # deepest point of the correction so far
    corr_start: int = -1
    touched: bool = False  # correction traded back through the indication level
    born: int = 0
    skip_noted: bool = False
    entries: int = 0

    def snapshot(self) -> dict:
        return {
            "direction": "buy" if self.d > 0 else "sell",
            "phase": self.phase,
            "indication_level": self.level,
            "creator": self.creator,
            "indication_extreme": self.extreme,
            "correction_extreme": None if np.isnan(self.corr_ext) else self.corr_ext,
            "indication_time": self.t_ind,
        }


@dataclass
class Result:
    symbol: str
    trades: list[dict] = field(default_factory=list)
    events: list[dict] = field(default_factory=list)
    state: dict = field(default_factory=dict)


def session_of(t: pd.Timestamp) -> str:
    h = t.tz_convert("America/New_York").hour
    if 3 <= h < 8:
        return "London"
    if 8 <= h < 17:
        return "New York"
    return "Asia"


def run(df: pd.DataFrame, inst: Instrument, cfg: Config, now: pd.Timestamp | None = None) -> Result:
    """Run the ICC rules over closed entry-timeframe candles `df` (UTC index)."""
    res = Result(inst.name)
    n = len(df)
    if n == 0:
        return res
    now = now or pd.Timestamp.now(tz="UTC")
    T = df.index
    O, H, L, C = (df[k].to_numpy(float) for k in ("open", "high", "low", "close"))
    step = pd.Timedelta(minutes=tf_minutes(cfg.entry_tf))

    entry = TF(cfg.entry_swing, cfg.atr_len)
    higher = {
        "setup": (TF(cfg.setup_swing, cfg.atr_len), cfg.setup_tf, bucket_ids(T, cfg.setup_tf, inst.anchor)),
        "bias": (TF(cfg.bias_swing, cfg.atr_len), cfg.bias_tf, bucket_ids(T, cfg.bias_tf, inst.anchor)),
    }
    setup_tf, bias_tf = higher["setup"][0], higher["bias"][0]
    agg: dict[str, list[float]] = {}  # the higher-TF candle being built: [high, low, close]

    # One setup can be followed per direction. The one that came first is "primary" and is the
    # only one allowed to trigger: a break against it is just part of its correction until price
    # goes through its creator (Sci: "nothing should be lower than the original creator").
    slots: dict[int, Setup | None] = {1: None, -1: None}
    primary = 0
    trade: dict | None = None
    trade_setup: Setup | None = None  # the setup the open trade came from

    def alive(s: Setup | None) -> bool:
        return s is not None and s.phase in ("indication", "correction")

    def event(i: int, kind: str, **kw) -> None:
        res.events.append({"time": T[i] + step, "symbol": inst.name, "type": kind, **kw})

    for i in range(n):
        t_close = T[i] + step
        h, l, c = H[i], L[i], C[i]

        # --- manage the open trade first (a bar can only exit trades opened earlier)
        if trade is not None:
            d = trade["d"]
            adverse, favour = (l, h) if d > 0 else (h, l)
            if d * (adverse - trade["stop"]) <= 0:  # stop first if both are touched: the cautious reading
                _close(trade, t_close, trade["stop"], "stop")
            elif d * (favour - trade["target"]) >= 0:
                _close(trade, t_close, trade["target"], "target")
            elif (cfg.breakeven_at_extreme and "initial_stop" not in trade
                  and d * (favour - trade["indication_extreme"]) >= 0):
                # The old stop governed this entire bar. Keep risk in original R units.
                trade["initial_stop"] = trade["stop"]
                trade["stop"] = trade["entry"]
            if trade["status"] != "open":
                event(i, "exit", direction=trade["direction"], reason=trade["exit_reason"], r=trade["r"])
                s = trade_setup
                if (trade["exit_reason"] == "stop" and trade["r"] < 0
                        and s.entries <= cfg.reentries and s.phase == "entered"
                        and slots[d] is s and d * (adverse - s.creator) >= 0):
                    # Stopped out but the creator held: the level can be traded again.
                    s.phase, s.corr_start, s.touched, s.skip_noted = "correction", i, True, False
                    s.corr_ext = adverse if d * (adverse - s.corr_ext) < 0 else s.corr_ext
                    if not alive(slots[primary]) if primary else True:
                        primary = d
                trade = trade_setup = None

        # --- entry timeframe structure
        entry.add_bar(T[i], h, l, c)
        if cfg.break_mode == "wick":
            entry.check_break(h, l)
        else:
            entry.check_break(c, c)

        # --- higher timeframes: live breakout check, then close candles that are complete
        setup_tf.track(h, l)
        breaks = setup_tf.check_break(h, l) if cfg.break_mode == "wick" else []
        for name, (tf, tf_name, ids) in higher.items():
            if i == 0 or ids[i] != ids[i - 1]:
                agg[name] = [h, l, c]
            else:
                a = agg[name]
                a[0], a[1], a[2] = max(a[0], h), min(a[1], l), c
            closed = ids[i + 1] != ids[i] if i + 1 < n else bucket_is_closed(int(ids[i]), tf_name, inst.anchor, now)
            if closed:
                a = agg[name]
                tf.add_bar(pd.Timestamp(int(ids[i])), a[0], a[1], a[2])
                if cfg.break_mode == "close":
                    found = tf.check_break(a[2], a[2])
                    if name == "setup":
                        breaks = found
                elif name == "bias":
                    tf.check_break(a[0], a[1])

        # --- new indications
        for d, swing, creator in breaks:
            if alive(slots[d]):
                slots[d].phase = "replaced"  # the trend printed its next indication: a new ICC cycle
            slots[d] = Setup(d, swing.price, creator, t_close, h if d > 0 else l, t_close, born=i)
            if primary != d and not alive(slots[-d]):
                primary = d
            event(i, "indication", direction=_side(d), level=swing.price, creator=creator, primary=primary == d)

        # --- follow each setup through correction to continuation, primary first
        for d in (primary, -primary) if primary else ():
            s = slots[d]
            if not alive(s) or s.born == i:
                continue
            favour, adverse = (h, l) if d > 0 else (l, h)
            new_extreme = d * (favour - s.extreme) > 0

            if s.phase == "indication":
                if new_extreme:
                    s.extreme, s.t_ext = favour, t_close
                else:
                    pullback = d * (s.extreme - adverse)
                    leg = d * (s.extreme - s.creator)
                    deep = pullback >= cfg.min_retrace * leg and pullback >= cfg.min_pullback_atr * setup_tf.atr
                    if deep or (not cfg.require_depth and d * (adverse - s.level) <= 0):
                        s.phase, s.corr_ext, s.corr_start = "correction", adverse, i
                        if d == primary:
                            event(i, "correction", direction=_side(d), level=s.level, extreme=s.extreme)

            if s.phase == "correction":
                if d * (adverse - s.corr_ext) < 0:
                    s.corr_ext = adverse
                if d * (adverse - s.level) <= 0:
                    s.touched = True

            # An outside bar can extend the move and break its creator at the same time.
            if d * (adverse - s.creator) < 0:
                s.phase = "invalid"
                if d == primary:
                    event(i, "invalid", direction=_side(d), reason="price went through the creator")
            elif s.phase == "correction":
                if d == primary and s.corr_start != i and _triggered(s, d, c, i, entry, cfg):
                    plan = _plan(s, d, c, entry, setup_tf, bias_tf, cfg)
                    plan.update(
                        symbol=inst.name, time=t_close, session=session_of(t_close),
                        bias_trend=bias_tf.trend, setup_trend=setup_tf.trend, entry_trend=entry.trend,
                    )
                    reason = _reject(plan, d, trade, bias_tf, cfg)
                    if reason and reason.startswith("reward:risk"):
                        # Too close to the target for now; a deeper pullback may still give an entry.
                        if not s.skip_noted:
                            event(i, "skipped", reason=reason, **_public(plan))
                        s.skip_noted = True
                    else:
                        s.phase = "entered"
                        if alive(slots[-d]):
                            slots[-d].phase = "replaced"  # the counter-break was only the correction
                        if reason:
                            event(i, "skipped", reason=reason, **_public(plan))
                        else:
                            s.entries += 1
                            trade_setup = s
                            trade = {**plan, "d": d, "attempt": s.entries, "status": "open", "exit_time": None,
                                     "exit": None, "exit_reason": None, "r": None}
                            res.trades.append(trade)
                            event(i, "entry", **_public(plan))
                elif new_extreme and s.corr_start != i:
                    # price continued without giving an entry: wait for the next correction
                    s.extreme, s.t_ext, s.phase = favour, t_close, "indication"
                    s.corr_ext, s.touched = float("nan"), False

            if alive(s) and i - s.born > cfg.max_setup_bars:
                s.phase = "expired"
            if not alive(s) and d == primary and s.phase != "entered":
                primary = -d if alive(slots[-d]) else 0  # the counter-break takes over, if there is one
                if primary:
                    o = slots[primary]
                    event(i, "indication", direction=_side(primary), level=o.level, creator=o.creator,
                          primary=True, takeover=True)

    # mark-to-market for a trade still open at the end
    if trade is not None:
        trade["r_open"] = trade["d"] * (C[-1] - trade["entry"]) / trade["risk"]

    lead = slots[primary] if primary and alive(slots[primary]) else None
    res.state = {
        "symbol": inst.name,
        "last_bar": T[-1] + step,
        "price": C[-1],
        "trend": {cfg.bias_tf: bias_tf.trend, cfg.setup_tf: setup_tf.trend, cfg.entry_tf: entry.trend},
        "atr": {cfg.setup_tf: setup_tf.atr, cfg.entry_tf: entry.atr},
        "setup": lead.snapshot() if lead else None,
        "by_direction": {_side(d): ({**s.snapshot(), "primary": d == primary} if s else None) for d, s in slots.items()},
        "waiting_for": _waiting_for(lead, entry, cfg) if lead else None,
        "open_trade": _public(trade) if trade else None,
    }
    for tr in res.trades:
        tr.pop("d", None)
    return res


def _side(d: int) -> str:
    return "buy" if d > 0 else "sell"


def _correction_swing(s: Setup, d: int, entry: TF) -> Swing | None:
    """Latest entry-TF swing against the trade formed during the correction (lower high for buys)."""
    for sw in reversed(entry.swings):
        if sw.time < s.t_ext - pd.Timedelta(minutes=1):
            return None
        if sw.kind == d:
            return sw
    return None


def _confirmed_pullback(s: Setup, entry: TF) -> bool:
    """The deepest point so far must itself be a confirmed higher low / lower high."""
    if s.d * (s.corr_ext - s.creator) <= 0:
        return False
    for sw in reversed(entry.swings):
        if sw.index < s.corr_start:
            break
        if sw.kind == -s.d and sw.price == s.corr_ext:
            return True
    return False


def _triggered(s: Setup, d: int, close: float, i: int, entry: TF, cfg: Config) -> bool:
    if i - s.corr_start < cfg.min_correction_bars:
        return False
    if d * (close - s.level) <= 0:  # must be back through the indication level
        return False
    if d * (close - s.extreme) >= 0:  # already at the target: nothing left to take
        return False
    if cfg.confirm_pullback and not _confirmed_pullback(s, entry):
        return False
    sw = _correction_swing(s, d, entry)
    structure = sw is not None and d * (close - sw.price) > 0
    reclaim = s.touched
    return {"structure": structure, "reclaim": reclaim, "either": structure or reclaim}[cfg.trigger]


def _plan(s: Setup, d: int, close: float, entry: TF, setup_tf: TF, bias_tf: TF, cfg: Config) -> dict:
    ref = s.corr_ext if cfg.stop_mode == "correction" else s.creator
    stop = ref - d * cfg.stop_buffer_atr * entry.atr
    risk = d * (close - stop)
    target = s.extreme if cfg.tp_mode == "indication" else close + d * cfg.tp_rr * risk
    # Target 2: the nearest higher-timeframe swing beyond the indication extreme.
    beyond = [w.price for tf in (setup_tf, bias_tf) for w in tf.swings[-60:] if w.kind == d and d * (w.price - s.extreme) > 0]
    target2 = (min(beyond) if d > 0 else max(beyond)) if beyond else None
    return {
        "direction": _side(d), "entry": close, "stop": stop, "target": target, "target2": target2,
        "risk": risk, "rr": d * (target - close) / risk if risk > 0 else 0.0,
        "indication_level": s.level, "indication_time": s.t_ind, "indication_extreme": s.extreme,
        "creator": s.creator, "correction_extreme": s.corr_ext,
        "retrace": d * (s.extreme - s.corr_ext) / (d * (s.extreme - s.creator)) if s.extreme != s.creator else 0.0,
    }


# The last check in `_reject`: an entry skipped for this reason passed every other filter.
IN_TRADE = "already in a trade on this symbol"


def _reject(plan: dict, d: int, trade: dict | None, bias_tf: TF, cfg: Config) -> str | None:
    if plan["risk"] <= 0:
        return "stop is on the wrong side of the entry"
    if plan["rr"] < cfg.min_rr:
        return f"reward:risk {plan['rr']:.2f} is below {cfg.min_rr}"
    if cfg.bias_filter == "require" and bias_tf.trend != d:
        return f"{cfg.bias_tf} trend does not agree"
    if cfg.bias_filter == "aligned" and (plan["setup_trend"] != d or bias_tf.trend == -d):
        return f"{cfg.setup_tf} trend does not agree or {cfg.bias_tf} trend opposes"
    if cfg.london_ny_only and plan["session"] not in ("London", "New York"):
        return "outside London and New York sessions"
    if trade is not None:
        return IN_TRADE
    return None


def _public(plan: dict) -> dict:
    return {k: v for k, v in plan.items() if k != "d"}


def _close(trade: dict, t: pd.Timestamp, price: float, reason: str) -> None:
    trade.update(status="closed", exit_time=t, exit=price, exit_reason=reason,
                 r=trade["d"] * (price - trade["entry"]) / trade["risk"])


def _waiting_for(s: Setup, entry: TF, cfg: Config) -> str | None:
    side = "above" if s.d > 0 else "below"
    if s.phase == "indication":
        return f"a pullback from {s.extreme:.5g} (no trade on the indication itself)"
    if s.phase == "correction":
        if cfg.confirm_pullback and not _confirmed_pullback(s, entry):
            return f"a confirmed {cfg.entry_tf} {'higher low' if s.d > 0 else 'lower high'} at {s.corr_ext:.5g}"
        sw = _correction_swing(s, s.d, entry)
        lvl = s.level
        if cfg.trigger != "reclaim" and sw is not None:
            lvl = max(lvl, sw.price) if s.d > 0 else min(lvl, sw.price)
        elif cfg.trigger == "structure":
            return f"a {cfg.entry_tf} swing to form in the correction, then a close {side} it and {side} {s.level:.5g}"
        return f"a {cfg.entry_tf} close {side} {lvl:.5g}; setup is dead {'below' if s.d > 0 else 'above'} {s.creator:.5g}"
    return None
