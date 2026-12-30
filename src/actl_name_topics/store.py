"""The cached topics and the day's count of model calls, in one JSON file."""

from __future__ import annotations

from collections.abc import Callable, Collection
from datetime import UTC, datetime
from typing import Any

from agentctl_core.kernel.store import JsonStore

KEEP_S = 604800.0  # seven days
_TOUCH_S = 86400.0  # how stale `seen_at` of a live agent may get


def _entries(data: dict[str, Any]) -> dict[str, dict[str, Any]]:
    found = data.get("agents")
    if not isinstance(found, dict):
        return {}
    return {ref: entry for ref, entry in found.items() if isinstance(entry, dict)}


def number(value: Any) -> float:
    """A number of the file; 0 when it holds something else there."""
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else 0


class TopicStore:
    def __init__(self, store: JsonStore, *, now: Callable[[], float]) -> None:
        self._store, self._now = store, now
        self._data: dict[str, Any] | None = None

    def _memory(self) -> dict[str, Any]:
        if self._data is None:
            self._data = self._store.read()
        return self._data

    def _update(self, fn: Callable[[dict[str, Any]], dict[str, Any] | None]) -> bool:
        """Change the file and keep memory in step; False when `fn` wrote nothing."""
        wrote = False

        def change(data: dict[str, Any]) -> dict[str, Any] | None:
            nonlocal wrote
            new = fn(data)
            wrote = new is not None
            return new

        # memory is replaced, never changed in place: other threads read it
        self._data = self._store.update(change)
        return wrote

    def _today(self) -> str:
        return datetime.fromtimestamp(self._now(), UTC).date().isoformat()

    def get(self, ref: str) -> dict[str, Any] | None:
        entry = _entries(self._memory()).get(ref)
        return dict(entry) if entry is not None else None

    def all(self) -> dict[str, dict[str, Any]]:
        return {ref: dict(entry) for ref, entry in _entries(self._memory()).items()}

    def _spent_in(self, data: dict[str, Any]) -> int:
        budget = data.get("budget")
        if not isinstance(budget, dict) or budget.get("day") != self._today():
            return 0
        return int(number(budget.get("n")))

    def spend(self, cap: int) -> bool:
        """Book one model call, unless today's cap is reached."""

        def book(data: dict[str, Any]) -> dict[str, Any] | None:
            used = self._spent_in(data)
            if used >= cap:
                return None
            return {**data, "budget": {"day": self._today(), "n": used + 1}}

        return self._update(book)

    def spent(self) -> int:
        return self._spent_in(self._memory())

    def put(self, ref: str, **fields: Any) -> None:
        def change(data: dict[str, Any]) -> dict[str, Any]:
            entries = _entries(data)
            entries[ref] = {**entries.get(ref, {}), **fields, "seen_at": self._now()}
            return {**data, "agents": entries}

        self._update(change)

    def prune(self, live: Collection[str], *, older_than_s: float = KEEP_S) -> None:
        """Forget agents that have not been in the fleet for `older_than_s`."""
        now = self._now()

        def stale(ref: str, entry: dict[str, Any]) -> bool:
            age = now - number(entry.get("seen_at"))
            return age > (min(_TOUCH_S, older_than_s / 2) if ref in live else older_than_s)

        if not any(stale(ref, entry) for ref, entry in _entries(self._memory()).items()):
            return

        def change(data: dict[str, Any]) -> dict[str, Any]:
            kept = {}
            for ref, entry in _entries(data).items():
                if not stale(ref, entry):
                    kept[ref] = entry
                elif ref in live:
                    kept[ref] = {**entry, "seen_at": now}
            return {**data, "agents": kept}

        self._update(change)
