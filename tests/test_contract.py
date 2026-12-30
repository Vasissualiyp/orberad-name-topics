"""Core accepts the tree and holds everything it contributes."""

from __future__ import annotations

from pathlib import Path

import pytest
from agentctl_core.kernel.paths import Paths
from agentctl_core.testing import plugins

TREE = Path(__file__).resolve().parent.parent


def test_the_tree_passes_the_check() -> None:
    assert plugins.contract(TREE) == []


@pytest.mark.parametrize("config", ["", "[plugins.name-topics]\nenabled = true\ninterval_s = 5\n"])
def test_everything_is_registered(config: str, tmp_path: Path) -> None:
    home = tmp_path / "home-with-config"
    paths = Paths.from_env({"ACTL_HOME": str(home)})
    paths.config_dir.mkdir(parents=True)
    paths.config_file.write_text(config)
    found = plugins.boot_with(TREE, home=home)
    assert plugins.report_of(found, "name-topics").status == "ok"
    items = found.points.items
    (field,) = [f for f in items("core.card_fields") if f.id == "name-topics"]
    assert field.refresh == "name-topics.changed"
    # the card field is the only way to the page
    assert not [r for r in items("core.routes") if "name-topics" in r.path]
    assert not [e for e in items("core.sse_events") if "name-topics" in e.name]
    (worker,) = [w for w in items("core.workers") if w.id == "name-topics"]
    assert worker.every == (5 if config else 30.0)
    (bundle,) = [a for a in items("core.assets") if a.owner == "name-topics"]
    assert bundle.surface == "app"
    assert all(Path(bundle.directory, entry).is_file() for entry in bundle.entries)
    assert "name-topics" in [c.name for c in items("core.cli")]
    assert "name-topics" in [s.owner for s in items("core.settings")]
    found.services.require("name-topics.app", ">=1,<2")
