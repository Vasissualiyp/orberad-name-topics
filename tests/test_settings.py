"""A save from the Settings page on the real server, and what a later boot reads."""

from __future__ import annotations

from pathlib import Path

from agentctl_core.kernel.paths import Paths
from agentctl_core.testing import plugins
from agentctl_core.testing.web import ServerProcess, pair

TREE = Path(__file__).resolve().parent.parent
MODEL = """[plugins.name-topics.model]
kind = "http"
url = "http://127.0.0.1:1"
model = "a-small-model"
"""

# where the text goes and what runs or is read on the server: config.toml only
CONFIG_ONLY = (
    ("model", {"kind": "command", "command": ["x"]}),
    ("model.kind", "command"),
    ("model.url", "https://llm.example.com"),
    ("model.api", "openai"),
    ("model.allow_http", True),
    ("model.key_file", "/etc/passwd"),
    ("model.key_env", "HOME"),
    ("model.command", ["x"]),
    ("model.output", "text"),
    ("model.env", {"A": "b"}),
    ("model.timeout_s", 5),
)


def test_a_saved_setting_is_read_at_the_next_boot() -> None:
    home = plugins.home_with(TREE)
    Paths.from_env({"ACTL_HOME": str(home)}).config_file.write_text(MODEL)
    values = {"enabled": True, "max_per_day": 7, "model.model": "another-model"}
    with ServerProcess(env={"ACTL_HOME": str(home)}) as server:
        owner = pair(server.url, server.pair_link)
        saved = owner.post("/api/settings", {"owner": "name-topics", "values": values})
        assert saved.status == 200, saved.body
        for name, value in CONFIG_ONLY:
            refused = owner.post("/api/settings", {"owner": "name-topics", "values": {name: value}})
            assert refused.status == 400, (name, refused.body)
    found = plugins.boot_with(TREE, home=home).services.require("name-topics.app").settings
    assert (found.enabled, found.max_per_day) == (True, 7)
    assert (found.model.model, found.model.url) == ("another-model", "http://127.0.0.1:1")
