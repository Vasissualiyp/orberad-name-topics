"""`actl name-topics` as a process."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from agentctl_core.kernel.paths import Paths
from agentctl_core.testing.web import PERSON

from actl_name_topics.store import TopicStore
from fakes.model import FakeModel, Reply

TREE = Path(__file__).resolve().parent.parent


def configure(url: str = "", **settings) -> None:
    lines = ["[plugins]", f"paths = [{json.dumps(str(TREE))}]", "[plugins.name-topics]"]
    lines += [f"{key} = {json.dumps(value)}" for key, value in settings.items()]
    if url:
        lines += ["[plugins.name-topics.model]", 'kind = "http"', 'api = "ollama"']
        lines += [f'url = "{url}"', 'model = "a-small-model"']
    paths = Paths.from_env()
    paths.config_dir.mkdir(parents=True, exist_ok=True)
    paths.config_file.write_text("\n".join(lines) + "\n")


def actl(*argv: str, expect: int = 0, agent: bool = False) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    # The tests may run inside an agent: PERSON stands in for the person.
    how = ["-m", "agentctl_core"] if agent else ["-c", PERSON]
    if agent:
        env["ACTL_AGENT"] = "claude-0a1b2c3d4e5f"
    done = subprocess.run(
        [sys.executable, "-P", *how, "name-topics", *argv],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert done.returncode == expect, done.stdout + done.stderr
    return done


def test_listing() -> None:
    configure("http://127.0.0.1:1", enabled=True)
    from agentctl_core.kernel.store import JsonStore

    path = Paths.from_env().plugin_state_dir / "name-topics" / "topics.json"
    store = TopicStore(JsonStore(path), now=lambda: 1_900_000_000.0)
    store.put("box1/claude-a", topic="invoice work", topic_by="model", topic_at=1_900_000_000.0)
    store.put("box1/claude-b", topic="damaged", topic_by=None, topic_at="x")  # still listed
    said = actl().stdout
    assert "box1/claude-b  damaged" in said
    assert "box1/claude-a  invoice work  model" in said
    assert "model: http ollama a-small-model, calls today: 0/40" in said
    data = json.loads(actl("--json").stdout)
    assert data["model"] == {"kind": "http", "api": "ollama", "model": "a-small-model"}
    assert data["topics"][0]["topic"] == "invoice work"
    assert data["enabled"] is True and data["spent"] == 0 and data["model_error"] is None


def test_listing_without_anything() -> None:
    configure()
    said = actl().stdout
    assert "model: none, calls today: 0/40" in said and "not enabled" in said


def test_a_trial_call_and_its_cap() -> None:
    with FakeModel() as model:
        configure(model.url, max_per_day=2)
        assert actl("test", "export the invoice").stdout == "invoice archive\n"
        data = json.loads(actl("test", "export the invoice", "--json").stdout)
        assert data == {"topic": "invoice archive", "error": None}
        data = json.loads(actl("test", "again", "--json", expect=3).stdout)
        assert data["error"]["code"] == "daily_cap"
        assert len(model.requests) == 2
        assert "calls today: 2/2" in actl().stdout


@pytest.mark.parametrize("reply", [Reply(status=500), Reply("nonsense")])
def test_a_failing_model(reply) -> None:
    with FakeModel(reply) as model:
        configure(model.url)
        assert "failed (" in actl("test", "x y", expect=3).stdout


def test_without_a_model() -> None:
    configure()
    assert "no model configured" in actl("test", "x", expect=2).stderr


def test_not_inside_an_agent() -> None:
    with FakeModel() as model:
        configure(model.url)
        assert "an agent cannot run" in actl("test", "x", expect=3, agent=True).stderr
        assert model.requests == []
