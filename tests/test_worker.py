"""A pass over a fake fleet with a fake model."""

from __future__ import annotations

import logging
from pathlib import Path
from types import SimpleNamespace

import pytest
from orberad.kernel.clock import FakeClock
from orberad.kernel.store import JsonStore

from orberad_name_topics import App, config
from orberad_name_topics.oneshot import OneShotError
from orberad_name_topics.store import TopicStore
from orberad_name_topics.worker import Pass

MODEL = {"kind": "http", "url": "http://127.0.0.1:1", "model": "a-small-model"}


class Fleet:
    def __init__(self) -> None:
        self.cards: list = []
        self.records: dict = {}

    def add(self, name: str, task: str = "fix the invoice archive", **card) -> str:
        ref = f"box1/{name}"
        fields = {
            "ref": ref,
            "state": "working",
            "word": "working",
            "sub": False,
            "parent": None,
            "host_stale": False,
            "place": "~/src/app",
            "last_event_at": "2030-01-01T00:00:00+00:00",
        }
        self.cards.append(SimpleNamespace(**{**fields, **card}))
        self.records[ref] = {"task": task, "last_output": "", "attention": ""}
        return ref

    def fleet(self):
        return SimpleNamespace(cards=tuple(self.cards))

    def agent(self, ref: str):
        return SimpleNamespace(record=self.records[ref])


class World:
    def __init__(self, tmp_path: Path, **settings) -> None:
        self.clock = FakeClock()
        self.fleet = Fleet()
        self.store = TopicStore(JsonStore(tmp_path / "t.json"), now=self.clock.now)
        self.asked: list[str] = []
        self.told: list[dict] = []
        self.answer: object = None
        self.settings = config.parse({"enabled": True, "model": MODEL, **settings})
        self.run = Pass(
            self.settings,
            self.store,
            backend=self.fleet,
            ask=self.ask,
            publish=self.told.append,
            now=self.clock.now,
            log=logging.getLogger("orberad.name-topics"),
        ).run

    def ask(self, _model, system: str, _prompt: str) -> str:
        self.asked.append(system)
        if isinstance(self.answer, Exception):
            raise self.answer
        if self.answer is not None:
            return self.answer
        if "describe" in system:
            return '{"summary": "Working on it"}'
        return '{"topic": "invoice work"}'


def test_a_topic_is_made_once_and_again_only_for_new_text(tmp_path: Path) -> None:
    world = World(tmp_path)
    ref = world.fleet.add("a", "export the invoice solver")
    assert world.run() == 1
    assert world.store.get(ref)["topic"] == "invoice work"
    assert world.store.get(ref)["topic_by"] == "model"
    assert world.told == [{"refs": [ref]}]
    assert world.run() == 0
    world.clock.advance(3600)
    world.fleet.records[ref]["task"] = "export the invoice solver again"  # overlap >= 0.5
    assert world.run() == 0
    world.clock.advance(-3600)
    world.fleet.records[ref]["task"] = "write the release notes"
    assert world.run() == 0  # too soon
    world.clock.advance(1800)
    assert world.run() == 1
    assert len(world.asked) == 2


def test_a_damaged_time_in_the_file_does_not_stop_the_pass(tmp_path: Path) -> None:
    world = World(tmp_path, summary=True)
    ref = world.fleet.add("a", "write the release notes")
    world.store.put(ref, topic="old", topic_src="export the invoice", topic_at="x", summary_at=None)
    assert world.run() == 1
    assert world.store.get(ref)["topic"] == "invoice work"
    assert world.store.get(ref)["summary"] == "Working on it"


def test_stop_words_only_do_not_repeat_calls(tmp_path: Path) -> None:
    world = World(tmp_path, topic_min_gap_s=0)
    world.fleet.add("a", "fix the tests")
    world.run()
    world.run()
    assert len(world.asked) == 1


def test_no_words_no_topic(tmp_path: Path) -> None:
    world = World(tmp_path)
    world.fleet.add("a", "?? 12 !")
    assert world.run() == 0 and world.asked == []


def test_summaries(tmp_path: Path) -> None:
    world = World(tmp_path, summary=True, summary_min_gap_s=600)
    ref = world.fleet.add("a")
    idle = world.fleet.add("b", word="idle")
    world.run()
    assert world.store.get(ref)["summary"] == "Working on it"
    assert "summary" not in world.store.get(idle)
    calls = len(world.asked)
    world.run()
    world.fleet.records[ref]["last_output"] = "done one step"
    world.run()  # changed, but too soon
    assert len(world.asked) == calls
    world.clock.advance(600)
    assert world.run() == 1
    assert len(world.asked) == calls + 1


def test_calls_per_pass_and_newest_first(tmp_path: Path) -> None:
    world = World(tmp_path, max_per_pass=2)
    for hour in range(3):
        world.fleet.add(f"a{hour}", last_event_at=f"2030-01-01T0{hour}:00:00+00:00")
    assert world.run() == 2
    assert set(world.store.all()) == {"box1/a1", "box1/a2"}
    assert world.run() == 1


def test_the_daily_cap_gives_keywords(tmp_path: Path) -> None:
    world = World(tmp_path, max_per_day=1, max_per_pass=1)
    world.fleet.add("a", "solver for waves", last_event_at="2030-01-02T00:00:00+00:00")
    world.fleet.add("b", "please fix the flaky invoice archive tests")
    world.run()
    world.run()
    assert len(world.asked) == 1
    assert world.store.get("box1/b")["topic"] == "flaky invoice archive"
    assert world.store.get("box1/b")["topic_by"] == "keywords"


@pytest.mark.parametrize("answer", [OneShotError("http", "down"), "garbage"])
def test_a_failing_model_gives_keywords_and_one_log_line(tmp_path: Path, answer, caplog) -> None:
    world = World(tmp_path)
    world.answer = answer
    world.fleet.add("a")
    world.fleet.add("b")
    with caplog.at_level(logging.WARNING):
        world.run()
    assert world.store.get("box1/a")["topic"] == "invoice archive"
    assert world.store.spent() == 2  # a useless answer counts
    assert len([r for r in caplog.records if "model call failed" in r.getMessage()]) == 1


def test_a_key_in_a_failure_is_not_logged(tmp_path: Path, caplog) -> None:
    key = "sk-ant-api03-" + "A1b2" * 24
    world = World(tmp_path)
    world.answer = OneShotError("failed", f"bad key {key}")
    world.fleet.add("a")
    with caplog.at_level(logging.WARNING):
        world.run()
    assert "bad key" in caplog.text
    assert key not in caplog.text


def test_a_failed_call_is_not_repeated_at_once(tmp_path: Path) -> None:
    world = World(tmp_path, summary=True, keywords_fallback=False)
    world.answer = OneShotError("timeout", "slow")
    world.fleet.add("a")
    world.run()
    world.run()
    assert len(world.asked) == 2  # one topic, one summary
    assert world.store.all() == {}
    world.clock.advance(1800)
    world.run()
    assert len(world.asked) == 4


def test_without_a_model_keywords_only(tmp_path: Path) -> None:
    world = World(tmp_path, model={}, summary=True)
    ref = world.fleet.add("a")
    world.run()
    assert world.asked == [] and world.store.get(ref)["topic"] == "invoice archive"
    off = World(tmp_path / "off", model={}, keywords_fallback=False)
    off.fleet.add("a")
    assert off.run() == 0


def test_dead_subagents_and_stale_hosts_are_skipped(tmp_path: Path) -> None:
    world = World(tmp_path)
    world.fleet.add("dead", state="dead")
    world.fleet.add("sub", sub=True)
    world.fleet.add("child", parent="box1/x")
    world.fleet.add("stale", host_stale=True)
    assert world.run() == 0 and world.asked == []


def test_an_agent_that_cannot_be_read_is_skipped(tmp_path: Path) -> None:
    world = World(tmp_path)
    world.fleet.add("a")
    del world.fleet.records["box1/a"]
    world.fleet.add("b")
    assert world.run() == 1


def test_disabled_does_nothing() -> None:
    api = SimpleNamespace(
        settings={}, clock=FakeClock(), store=lambda _name: JsonStore(Path("unused"))
    )
    app = App(api)
    app.backend = object()  # would fail if it were used
    app.work(None)


def test_bad_settings_give_defaults_and_errors() -> None:
    found = config.parse(
        {"max_per_day": -1, "interval_s": "x", "enabled": 1, "model": {"kind": "no"}}
    )
    assert (found.max_per_day, found.interval_s, found.enabled) == (40, 30.0, False)
    assert len(found.errors) == 3
    assert found.model is None and "kind" in found.model_error
    assert config.parse({"model": "text"}).model_error
    assert config.parse({"summary_words": ["idle"]}).summary_words == ("idle",)
    properties = config.SCHEMA["properties"]
    assert properties["max_per_day"]["default"] == 40
    assert all(r["title"] and r["description"] and r["x-restart"] for r in properties.values())
    assert [name for name in properties if name.startswith("model")] == ["model.model"]


@pytest.mark.parametrize("name", ["--yolo", "a b", "x;y"])
def test_a_model_name_cannot_be_a_flag_or_a_shell_word(name) -> None:
    found = config.parse({"model": {**MODEL, "model": name}})
    assert found.model is None and found.model_error
