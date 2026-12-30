"""The store: the day's budget, pruning, and memory in step with the file."""

from __future__ import annotations

import json
from pathlib import Path

from agentctl_core.kernel.clock import FakeClock, parse
from agentctl_core.kernel.store import JsonStore

from actl_name_topics.store import TopicStore

DAY = 86400


def make(tmp_path: Path, clock: FakeClock) -> TopicStore:
    return TopicStore(JsonStore(tmp_path / "topics.json", clock=clock), now=clock.now)


def test_budget_is_per_utc_day(tmp_path: Path) -> None:
    clock = FakeClock(parse("2030-01-01T23:59:00"))
    store = make(tmp_path, clock)
    assert [store.spend(2), store.spend(2), store.spend(2)] == [True, True, False]
    assert store.spent() == 2
    assert make(tmp_path, clock).spent() == 2  # in the file
    clock.advance(120)
    assert store.spent() == 0
    assert store.spend(2)
    assert not store.spend(0)


def test_memory_and_file_agree(tmp_path: Path) -> None:
    clock = FakeClock()
    store = make(tmp_path, clock)
    store.put("box1/a", topic="invoice")
    store.put("box1/a", summary="s")
    saved = json.loads((tmp_path / "topics.json").read_text())["agents"]
    assert saved == store.all()
    assert store.get("box1/a") == {"topic": "invoice", "summary": "s", "seen_at": clock.now()}
    store.get("box1/a")["topic"] = "changed"
    assert store.get("box1/a")["topic"] == "invoice"
    assert store.get("box1/none") is None


def test_prune_after_seven_days_unseen(tmp_path: Path) -> None:
    clock = FakeClock()
    store = make(tmp_path, clock)
    store.put("box1/live", topic="a")
    store.put("box1/gone", topic="b")
    for _ in range(6):
        clock.advance(DAY + 1)
        store.prune({"box1/live"})
    assert set(store.all()) == {"box1/live", "box1/gone"}
    clock.advance(2 * DAY)
    store.prune({"box1/live"})
    assert set(store.all()) == {"box1/live"}
    clock.advance(5 * DAY)
    store.prune(set())  # seen until a moment ago
    assert set(store.all()) == {"box1/live"}


def test_a_corrupt_file_counts_as_empty(tmp_path: Path) -> None:
    (tmp_path / "topics.json").write_text("{not json")
    store = make(tmp_path, FakeClock())
    assert store.all() == {} and store.spent() == 0
    assert store.spend(1)
