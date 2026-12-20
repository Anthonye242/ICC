import json
from types import SimpleNamespace

import pandas as pd

from icc import forward
from icc.config import Config

T0 = pd.Timestamp("2026-01-05T10:00Z")
ENTRY = {"time": T0, "symbol": "XAUUSD", "type": "entry", "direction": "buy", "entry": 100.0, "stop": 95.0,
         "target": 127.0, "rr": 5.4, "session": "London"}


def result(*events, last_bar=T0):
    return SimpleNamespace(symbol="XAUUSD", state={"last_bar": last_bar}, events=list(events))


def run(folder, when, *events, cfg=Config(), since=T0 - pd.Timedelta(days=1)):
    return forward.append({"4h": (cfg, [result(*events)], since)}, when, folder)


def lines(folder, name="events.jsonl"):
    return [json.loads(x) for x in (folder / name).read_text().splitlines()]


def test_an_event_is_recorded_once_with_the_time_it_was_first_seen(tmp_path):
    first = T0 + pd.Timedelta(minutes=5)
    assert run(tmp_path, first, ENTRY)["new"] == 1
    assert run(tmp_path, first + pd.Timedelta(hours=1), ENTRY) == {"new": 0, "late": 0, "revised": 0, "vanished": 0}
    (row,) = lines(tmp_path)
    assert row["first_seen"] == first.isoformat() and row["late"] is False
    assert (row["read"], row["entry"], row["stop"], row["target"]) == ("4h", 100.0, 95.0, 127.0)
    assert row["settings"] == forward.fingerprint(Config())
    assert len(lines(tmp_path, "runs.jsonl")) == 2  # quiet hours are logged too


def test_events_found_after_a_missed_hour_are_marked_late(tmp_path):
    run(tmp_path, T0 + pd.Timedelta(hours=5), ENTRY)
    assert lines(tmp_path)[0]["late"] is True


def test_events_before_the_record_began_are_left_out(tmp_path):
    assert run(tmp_path, T0 + pd.Timedelta(minutes=5), ENTRY, since=T0 + pd.Timedelta(hours=1))["new"] == 0
    assert not (tmp_path / "events.jsonl").exists()


def test_a_changed_replay_is_noted_without_rewriting_the_original(tmp_path):
    run(tmp_path, T0 + pd.Timedelta(minutes=5), ENTRY)
    moved = {**ENTRY, "stop": 94.0}
    assert run(tmp_path, T0 + pd.Timedelta(hours=1), moved)["revised"] == 1
    assert run(tmp_path, T0 + pd.Timedelta(hours=2), moved)["revised"] == 0  # noted once
    assert run(tmp_path, T0 + pd.Timedelta(hours=3))["vanished"] == 1          # no longer in the replay
    assert run(tmp_path, T0 + pd.Timedelta(hours=4))["vanished"] == 0
    rows = lines(tmp_path)
    assert rows[0]["stop"] == 95.0  # the first observation is untouched
    assert [r["type"] for r in rows] == ["entry", "revised", "vanished"]
    assert rows[1]["now"] == {"stop": 94.0} and rows[1]["of"] == rows[0]["key"]


def test_each_read_keeps_its_own_events_and_settings(tmp_path):
    daily = Config(setup_tf="1D")
    forward.append({"4h": (Config(), [result(ENTRY)], T0 - pd.Timedelta(days=1)),
                    "daily": (daily, [result(ENTRY)], T0 - pd.Timedelta(days=1))}, T0 + pd.Timedelta(minutes=5), tmp_path)
    a, b = lines(tmp_path)
    assert (a["read"], b["read"]) == ("4h", "daily") and a["key"] != b["key"] and a["settings"] != b["settings"]
