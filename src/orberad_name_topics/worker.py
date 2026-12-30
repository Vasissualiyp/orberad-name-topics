"""One pass over the fleet: make the topics and summaries that are due."""

from __future__ import annotations

from collections.abc import Callable
from logging import Logger
from typing import Any

from orberad.kernel import clock, redact

from orberad_name_topics import text
from orberad_name_topics.config import Settings
from orberad_name_topics.oneshot import OneShotError
from orberad_name_topics.store import TopicStore, number

LOG_EVERY_S = 600.0


def _skipped(card: Any) -> bool:
    return card.state == "dead" or card.sub or bool(card.parent) or card.host_stale


class Pass:
    def __init__(
        self,
        settings: Settings,
        store: TopicStore,
        *,
        backend: Any,
        ask: Callable[..., str],
        publish: Callable[[dict[str, Any]], None],
        now: Callable[[], float],
        log: Logger,
    ) -> None:
        self.settings, self.store, self.backend = settings, store, backend
        self.ask, self.publish, self.now, self.log = ask, publish, now, log
        self._calls = 0
        self._logged: dict[str, float] = {}  # error code -> when it was last logged
        # (ref, what) -> (hash of the text, when): a failed call is not repeated at once
        self._failed: dict[tuple[str, str], tuple[str, float]] = {}

    def run(self) -> int:
        """The number of entries changed."""
        cards = self.backend.fleet().cards
        candidates = sorted(
            (c for c in cards if not _skipped(c)),
            key=lambda c: clock.parse(c.last_event_at),
            reverse=True,
        )
        self._calls, changed = 0, 0
        for card in candidates:
            if self._calls >= self.settings.max_per_pass:
                break
            try:
                record = {**self.backend.agent(card.ref).record, "place": card.place}
            except Exception:
                self.log.debug("cannot read %s", card.ref, exc_info=True)
                continue
            topic = self._topic(card.ref, record)
            summary = self._summary(card, record)
            if topic or summary:
                changed += 1
                self.publish({"refs": [card.ref]})
        refs = {c.ref for c in cards}
        self.store.prune(refs)
        self._failed = {key: seen for key, seen in self._failed.items() if key[0] in refs}
        return changed

    def _topic(self, ref: str, record: dict[str, Any]) -> bool:
        source = text.topic_source(record)
        if not text.WORD_RE.search(source.lower()):
            return False
        entry = self.store.get(ref) or {}
        if entry.get("topic"):
            made_from = str(entry.get("topic_src") or "")
            if source == made_from or text.overlap(source, made_from) >= 0.5:
                return False
            if self.now() - number(entry.get("topic_at")) < self.settings.topic_min_gap_s:
                return False
        topic, made_by = None, "model"
        if self.settings.model is not None:
            prompt = text.topic_prompt(record, cap=self.settings.max_input_chars)
            topic = self._model(
                (ref, "topic"),
                source=source,
                gap=self.settings.topic_min_gap_s,
                system=text.TOPIC_SYSTEM,
                prompt=prompt,
                parse=text.parse_topic,
            )
        if topic is None and self.settings.keywords_fallback:
            topic, made_by = text.keywords(source)[: text.TOPIC_MAX], "keywords"
        if not topic:
            return False
        self.store.put(ref, topic=topic, topic_src=source, topic_at=self.now(), topic_by=made_by)
        return True

    def _summary(self, card: Any, record: dict[str, Any]) -> bool:
        settings = self.settings
        if (
            not settings.summary
            or settings.model is None
            or card.word not in settings.summary_words
        ):
            return False
        if self._calls >= settings.max_per_pass:
            return False
        source = text.summary_source(record)
        if not source:
            return False
        made_from = text.digest(source)
        entry = self.store.get(card.ref) or {}
        if entry.get("summary_hash") == made_from:
            return False
        if self.now() - number(entry.get("summary_at")) < settings.summary_min_gap_s:
            return False
        summary = self._model(
            (card.ref, "summary"),
            source=source,
            gap=settings.summary_min_gap_s,
            system=text.SUMMARY_SYSTEM,
            prompt=text.summary_prompt(record, cap=settings.max_input_chars),
            parse=text.parse_summary,
        )
        if summary is None:
            return False
        self.store.put(card.ref, summary=summary, summary_hash=made_from, summary_at=self.now())
        return True

    def _model(
        self,
        key: tuple[str, str],
        *,
        source: str,
        gap: float,
        system: str,
        prompt: str,
        parse: Callable[[str], str | None],
    ) -> str | None:
        """One call within the day's cap; None when there is no usable answer."""
        made_from = text.digest(source)
        failed = self._failed.get(key)
        if failed and failed[0] == made_from and self.now() - failed[1] < gap:
            return None
        if not self.store.spend(self.settings.max_per_day):
            return None
        self._calls += 1
        try:
            found = parse(self.ask(self.settings.model, system, prompt))
            problem = ("failed", "the reply has not the asked shape")
        except OneShotError as error:
            found, problem = None, (error.code, error.text)
        if found is None:
            self._failed[key] = (made_from, self.now())
            self._complain(*problem)
        return found

    def _complain(self, code: str, why: str) -> None:
        last = self._logged.get(code)
        if last is not None and self.now() - last < LOG_EVERY_S:
            return
        self._logged[code] = self.now()
        # it may hold what the program wrote to stderr
        self.log.warning("model call failed (%s): %s", code, redact.text(why))
