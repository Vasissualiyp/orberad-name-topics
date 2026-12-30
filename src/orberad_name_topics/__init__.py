"""Name topics: a topic of two or three words, or a short summary, beside each agent's name."""

from __future__ import annotations

from pathlib import Path
from typing import Any

__version__ = "0.1.0"

STATIC = Path(__file__).resolve().parent / "static"


class App:
    """What the worker and the command share; the service "name-topics.app"."""

    def __init__(self, api: Any) -> None:
        from orberad_name_topics import config, oneshot
        from orberad_name_topics.store import TopicStore

        self.api = api
        self.settings = config.parse(api.settings)
        self.now = api.clock.now
        self.store = TopicStore(api.store("topics"), now=self.now)
        self.ask = oneshot.ask
        self.backend: Any = None  # only where there is a `core.backend`
        self._pass: Any = None

    def work(self, _stop: Any) -> None:
        """One pass of the background worker."""
        if not self.settings.enabled or self.backend is None:
            return
        if self._pass is None:
            self._pass = self._make_pass()
        self._pass.run()

    def _make_pass(self) -> Any:
        from orberad.model.types import Event

        from orberad_name_topics import web
        from orberad_name_topics.worker import Pass

        for problem in (*self.settings.errors, self.settings.model_error):
            if problem:
                self.api.log.warning("settings: %s", problem)

        def publish(data: dict[str, Any]) -> None:
            self.api.bus.publish(Event(web.CHANGED, data))

        return Pass(
            self.settings,
            self.store,
            backend=self.backend,
            ask=self.ask,
            publish=publish,
            now=self.now,
            log=self.api.log,
        )


class Contributor:
    id = "name-topics"
    owner = "name-topics"
    requires: tuple[str, ...] = ()
    optional: tuple[str, ...] = ()

    def register(self, api: Any) -> None:
        from orberad.kernel.contrib import (
            AssetBundle,
            CardField,
            CliCommand,
            SettingsSchema,
            Worker,
        )

        from orberad_name_topics import config, web

        app = App(api)

        def ready(booted: Any) -> None:
            app.backend = booted.services.get("core.backend")

        api.on_ready(ready)
        api.services.provide("name-topics.app", app, version="1.0")
        contribute = api.points.contribute
        contribute("core.settings", SettingsSchema(self.owner, "server", config.SCHEMA))
        field = CardField(self.id, web.card_field(app.store), budget_ms=20, refresh=web.CHANGED)
        contribute("core.card_fields", field)
        contribute("core.workers", Worker(self.id, app.work, every=app.settings.interval_s))
        bundle = AssetBundle(self.owner, str(STATIC), entries=("topics.js",), surface="app")
        contribute("core.assets", bundle)
        command = CliCommand(
            "name-topics",
            "topics and summaries beside agent names",
            "orberad_name_topics.cli:Command",
            inside_agent="allow",
        )
        contribute("core.cli", command)


contributor = Contributor()
