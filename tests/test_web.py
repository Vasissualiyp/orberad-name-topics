"""The card field."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from agentctl_core.kernel.clock import FakeClock
from agentctl_core.kernel.store import JsonStore

from actl_name_topics import web
from actl_name_topics.store import TopicStore


def make(tmp_path: Path) -> TopicStore:
    clock = FakeClock()
    store = TopicStore(JsonStore(tmp_path / "t.json"), now=clock.now)
    store.put("box1/a", topic="invoice work", topic_src="x", summary="")
    clock.advance(10)
    store.put("box1/b", topic="solver", summary="Waits for you")
    store.put("box1/c", summary="no topic")
    return store


def test_card_field(tmp_path: Path) -> None:
    field = web.card_field(make(tmp_path))
    assert field(SimpleNamespace(host="box1", key="a")) == {"topic": "invoice work"}
    assert field(SimpleNamespace(host="box1", key="b")) == {
        "topic": "solver",
        "summary": "Waits for you",
    }
    assert field(SimpleNamespace(host="box1", key="c")) is None
    assert field(SimpleNamespace(host="box1", key="z")) is None


def test_a_damaged_entry_still_gives_text(tmp_path: Path) -> None:
    store = TopicStore(JsonStore(tmp_path / "t.json"), now=FakeClock().now)
    store.put("box1/a", topic=5, summary=["x"])
    assert web.card_field(store)(SimpleNamespace(host="box1", key="a")) == {
        "topic": "5",
        "summary": "['x']",
    }
    store.put("box1/b", topic="b")
    file = JsonStore(tmp_path / "t.json")
    data = file.read()
    data["agents"]["box1/b"]["seen_at"] = "yesterday"  # edited by hand
    file.write(data)
    again = TopicStore(file, now=FakeClock().now)
    again.prune({"box1/a"})  # an unreadable time counts as long ago
    assert list(again.all()) == ["box1/a"]
