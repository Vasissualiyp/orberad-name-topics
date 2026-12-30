"""The badge in a real browser: the real server, an agent of the fake harness and a fake model."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api")

from agentctl_core.kernel.paths import Paths
from agentctl_core.testing import browser, plugins
from agentctl_core.testing.web import ServerProcess, pair
from playwright.sync_api import expect

from fakes.model import FakeModel, by_system

pytestmark = pytest.mark.e2e

TREE = Path(__file__).resolve().parents[2]
CONFIG = """[plugins.name-topics]
enabled = true
summary = true
interval_s = 5
summary_words = ["working", "waiting_input", "done", "idle"]

[plugins.name-topics.model]
kind = "http"
url = "{url}"
model = "a-small-model"
"""


@pytest.mark.timeout(300)  # an agent, and four pages one after another
def test_the_badge_comes_to_an_open_list(tmp_path: Path, real_tmux_bin: str) -> None:
    shots = Path(os.environ.get("SHOTS_DIR") or tmp_path)
    shots.mkdir(parents=True, exist_ok=True)
    answer = threading.Event()

    def held(system: str):
        answer.wait(60)
        return by_system(system)

    home = plugins.home_with(TREE)
    env = {**os.environ, "ACTL_HOME": str(home)}
    work = tmp_path / "work"
    work.mkdir()
    with FakeModel(held) as model:
        Paths.from_env(env).config_file.write_text(CONFIG.format(url=model.url))
        task = "please fix the flaky invoice archive tests"
        command = [sys.executable, "-P", "-m", "agentctl_core", "new", "-k", "fake"]
        # the isolation fixture ends the tmux server of this ACTL_HOME only
        env["ACTL_TMUX_BIN"] = real_tmux_bin
        subprocess.run([*command, "-C", str(work), task], env=env, check=True, timeout=60)
        try:
            with ServerProcess(env={"ACTL_HOME": str(home)}) as server:
                _look_at_all(server, answer, shots)
        finally:
            answer.set()
            _end_tmux(env, real_tmux_bin)


def _end_tmux(env: dict, tmux: str) -> None:
    ident = json.loads((Paths.from_env(env).state_dir / "instance.json").read_text())["id"]
    socket = Path(f"/tmp/actl-{os.getuid()}") / f"{ident}.sock"
    subprocess.run([tmux, "-S", str(socket), "kill-server"], capture_output=True, check=False)


def _look_at_all(server, answer: threading.Event, shots: Path) -> None:
    owner = pair(server.url, server.pair_link)
    for size in ("DESKTOP", "PHONE"):
        for scheme in ("light", "dark"):
            link = owner.post("/api/pair", {"via": "click"}).json()["link"]
            viewport = getattr(browser, size)
            with browser.browser_page(viewport=viewport, color_scheme=scheme) as page:
                watch = browser.watch_console(page)
                browser.paired_page(server, page, link)
                expect(page.locator(".card").first).to_be_visible()
                badge = page.locator(".card .badge", has_text="invoice archive")
                if not answer.is_set():
                    expect(badge).to_have_count(0)
                    answer.set()  # the page is open: the badge has to come to it
                # by the card field's refresh: the list paints by itself only every 30 s
                expect(badge).to_be_visible(timeout=10_000)
                # core puts a text of more than 14 characters into the tooltip too
                tooltip = "invoice archive · Runs the fake tests and waits"
                expect(badge).to_have_attribute("title", tooltip)
                page.screenshot(path=shots / f"{size.lower()}-{scheme}.png")
                browser.assert_clean(watch)
