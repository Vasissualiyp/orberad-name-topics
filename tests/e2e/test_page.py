"""The plugin on core's Plugins page, served from this tree, with its generated settings.

The real server: the fixture server's Plugins page lists only its own made-up plugins.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api")

from agentctl_core.testing import browser, plugins
from agentctl_core.testing.web import ServerProcess
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e

TREE = Path(__file__).resolve().parents[2]


def test_the_plugins_page_shows_it_with_its_settings(tmp_path: Path) -> None:
    shots = Path(os.environ.get("SHOTS_DIR") or tmp_path)
    shots.mkdir(parents=True, exist_ok=True)
    home = plugins.home_with(TREE)
    cookies = None
    with ServerProcess(env={"ACTL_HOME": str(home)}) as server:
        for size in ("DESKTOP", "PHONE"):
            for scheme in ("light", "dark"):
                viewport = getattr(browser, size)
                with browser.browser_page(viewport=viewport, color_scheme=scheme) as page:
                    watch = browser.watch_console(page)
                    if cookies is None:  # the pairing link is good once
                        browser.paired_page(server, page)
                        cookies = page.context.cookies()
                    else:
                        page.context.add_cookies(cookies)
                    page.goto(server.url + "app/plugins")
                    row = page.locator("section[data-plugin='name-topics']")
                    expect(row).to_have_attribute("data-state", "ok")
                    expect(row).to_contain_text("Name topics")
                    name = f"{size.lower()}-{scheme}"
                    row.scroll_into_view_if_needed()
                    page.screenshot(path=shots / f"plugins-{name}.png", full_page=True)
                    row.get_by_role("link", name="Settings").click()
                    part = page.locator('.setting-part[data-owner="name-topics"]')
                    expect(part).to_be_in_viewport()
                    expect(part.get_by_label("Calls a day", exact=True)).to_have_value("40")
                    expect(part.get_by_label("Model name", exact=True)).to_have_value("")
                    page.screenshot(path=shots / f"settings-{name}.png")
                    browser.assert_clean(watch)
