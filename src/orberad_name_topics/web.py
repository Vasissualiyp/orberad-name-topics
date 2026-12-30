"""What the web server shows: the card field."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from orberad_name_topics.store import TopicStore

# Published by the worker with {"refs": [ref]}: core computes the cards of `refs` again.
CHANGED = "name-topics.changed"


def card_field(store: TopicStore) -> Callable[[Any], dict[str, str] | None]:
    def field(rec: Any) -> dict[str, str] | None:
        entry = store.get(f"{rec.host}/{rec.key}")
        if not entry or not entry.get("topic"):
            return None
        found = {"topic": str(entry["topic"])}
        if entry.get("summary"):
            found["summary"] = str(entry["summary"])
        return found

    return field
