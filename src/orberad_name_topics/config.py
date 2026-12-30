"""The settings of `[plugins.name-topics]`. A bad value gives its default and a text in `errors`."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, fields
from typing import Any

from orberad_name_topics import oneshot


@dataclass(frozen=True)
class Settings:
    enabled: bool = False
    summary: bool = False
    keywords_fallback: bool = True
    max_per_day: int = 40
    max_per_pass: int = 4
    interval_s: float = 30.0
    topic_min_gap_s: float = 1800.0
    summary_min_gap_s: float = 600.0
    max_input_chars: int = 2000
    summary_words: tuple[str, ...] = ("working", "needs_permission", "waiting_input", "error")
    model: oneshot.Backend | None = None
    model_error: str | None = None
    errors: tuple[str, ...] = ()


def _rule(kind: str, title: str, description: str, low: int | None = None, high: int | None = None):
    rule: dict[str, Any] = {"type": kind, "title": title, "description": description}
    if low is not None:
        rule.update(minimum=low, maximum=high)
    return rule


_RULES = {
    "enabled": _rule("boolean", "Make topics", "Label agents in the background of the web server."),
    "summary": _rule("boolean", "Make summaries", "Also a one-line summary, shown as the tooltip."),
    "keywords_fallback": _rule(
        "boolean", "Keywords without a model", "Use words of the task when no model answers."
    ),
    "max_per_day": _rule("integer", "Calls a day", "Most model calls in one UTC day.", 0, 10000),
    "max_per_pass": _rule("integer", "Calls a pass", "Most model calls in one pass.", 1, 50),
    "interval_s": _rule("number", "Pass every (s)", "Seconds between passes.", 5, 3600),
    "topic_min_gap_s": _rule(
        "number", "Topic gap (s)", "Least seconds between two topics of an agent.", 0, 86400
    ),
    "summary_min_gap_s": _rule(
        "number", "Summary gap (s)", "Least seconds between two summaries of an agent.", 0, 86400
    ),
    "max_input_chars": _rule(
        "integer", "Text sent (characters)", "Most text one call sends.", 200, 8000
    ),
    "summary_words": {
        "type": "array",
        "items": {"type": "string"},
        "title": "Summaries for",
        "description": "Agent states that get a summary, one per line.",
    },
}
# a model name may end up in the arguments of a command, and the Settings page can set it
_MODEL_NAME = re.compile(r"([A-Za-z0-9][A-Za-z0-9._:/@+-]{0,127})?")


def _schema() -> dict[str, Any]:
    """What the Settings page may edit. Where the text is sent and what program runs are left to
    the config file."""
    defaults = {f.name: f.default for f in fields(Settings)}
    properties = {}
    for name, rule in _RULES.items():
        default = defaults[name]
        default = list(default) if isinstance(default, tuple) else default
        properties[name] = {**rule, "default": default, "x-restart": True}
    model = _rule("string", "Model name", "The model to ask. The rest is set in config.toml.")
    properties["model.model"] = {**model, "default": "", "maxLength": 128, "x-restart": True}
    return {"type": "object", "title": "Name topics", "properties": properties}


SCHEMA = _schema()


def parse(section: Mapping[str, Any]) -> Settings:
    """Never raises."""
    values: dict[str, Any] = {}
    errors: list[str] = []
    for name, rule in _RULES.items():
        if name not in section:
            continue
        value = section[name]
        if _fits(value, rule):
            values[name] = tuple(value) if rule["type"] == "array" else value
        else:
            errors.append(f"{name}: {value!r} is not valid, using the default")
    model, model_error = _model(section.get("model", {}))
    return Settings(**values, model=model, model_error=model_error, errors=tuple(errors))


def _model(table: Any) -> tuple[oneshot.Backend | None, str | None]:
    try:
        model = oneshot.backend_from(table)
    except oneshot.OneShotError as error:
        return None, error.text
    if model and not _MODEL_NAME.fullmatch(model.model):
        return None, "model.model is not a model name"
    return model, None


def _fits(value: Any, rule: Mapping[str, Any]) -> bool:
    kind = rule["type"]
    if kind == "boolean":
        return isinstance(value, bool)
    if kind == "array":
        return isinstance(value, (list, tuple)) and all(isinstance(v, str) for v in value)
    wanted = int if kind == "integer" else (int, float)
    if isinstance(value, bool) or not isinstance(value, wanted):
        return False
    return rule["minimum"] <= value <= rule["maximum"]
