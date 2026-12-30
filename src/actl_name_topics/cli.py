"""`actl name-topics`: the cached topics, and one trial call of the configured model."""

from __future__ import annotations

import argparse
import json
import unicodedata
from typing import Any, TextIO

from agentctl_core.agents import rails
from agentctl_core.kernel import redact
from agentctl_core.kernel import text as ktext
from agentctl_core.kernel.errors import Refused

from actl_name_topics import text
from actl_name_topics.oneshot import OneShotError
from actl_name_topics.store import number

NO_MODEL = "no model configured: see [plugins.name-topics.model]"


def _clean(said: str) -> str:
    """Text that someone else wrote, made safe to print."""
    kept = (c for c in ktext.strip_ansi(said) if not unicodedata.category(c).startswith("C"))
    return "".join(kept)


def _emit(out: TextIO, data: dict[str, Any]) -> None:
    print(json.dumps(data, separators=(",", ":")), file=out)


class Command:
    @staticmethod
    def configure(parser: argparse.ArgumentParser) -> None:
        actions = parser.add_subparsers(dest="action", metavar="test")
        trial = actions.add_parser("test", help="ask the model for the topic of TEXT, once")
        trial.add_argument("text", metavar="TEXT")

    @staticmethod
    def run(args: argparse.Namespace, out: TextIO) -> int:
        app = args.booted.services.require("name-topics.app", ">=1,<2")
        if args.action == "test":
            return _test(app, args, out)
        return _list(app, args, out)


def _model(settings: Any) -> dict[str, str] | None:
    model = settings.model
    if model is None:
        return None
    api = model.api if model.kind == "http" else ""
    return {"kind": model.kind, "api": api, "model": model.model}


def _model_line(settings: Any) -> str:
    model = _model(settings)
    if model is None:
        return "none"
    middle = model["api"] or settings.model.command[0]
    return " ".join(filter(None, (model["kind"], middle, model["model"])))


def _age(seconds: float) -> str:
    for unit, size in (("d", 86400), ("h", 3600), ("m", 60)):
        if seconds >= size:
            return f"{int(seconds // size)}{unit}"
    return f"{max(0, int(seconds))}s"


def _list(app: Any, args: argparse.Namespace, out: TextIO) -> int:
    settings = app.settings
    topics = [
        {
            "ref": ref,
            "topic": str(entry["topic"]),
            "by": str(entry.get("topic_by") or ""),
            "at": number(entry.get("topic_at")),
            "summary": str(entry.get("summary") or ""),
        }
        for ref, entry in sorted(app.store.all().items())
        if entry.get("topic")
    ]
    if args.json:
        data = {
            "enabled": settings.enabled,
            "model": _model(settings),
            "model_error": settings.model_error,
            "spent": app.store.spent(),
            "max_per_day": settings.max_per_day,
            "topics": topics,
        }
        _emit(out, data)
        return 0
    for row in topics:
        age = _age(app.now() - row["at"])
        parts = (row["ref"], row["topic"], row["by"], age, row["summary"])
        print(_clean("  ".join(filter(None, parts))), file=out)
    if not settings.enabled:
        print("not enabled: set enabled = true in [plugins.name-topics]", file=out)
    for problem in (*settings.errors, settings.model_error):
        if problem:
            print(_clean(f"settings: {problem}"), file=out)
    line = f"model: {_model_line(settings)}, calls today: "
    print(_clean(f"{line}{app.store.spent()}/{settings.max_per_day}"), file=out)
    return 0


def _ask_topic(app: Any, task: str) -> str:
    settings = app.settings
    if not app.store.spend(settings.max_per_day):
        raise OneShotError("daily_cap", "today's model calls are used up (max_per_day)")
    record = {"task": task}
    prompt = text.topic_prompt(record, cap=settings.max_input_chars)
    topic = text.parse_topic(app.ask(settings.model, text.TOPIC_SYSTEM, prompt))
    if topic is None:
        raise OneShotError("failed", "the reply is not a topic")
    return topic


def _test(app: Any, args: argparse.Namespace, out: TextIO) -> int:
    # an agent must not spend the owner's model calls
    if rails.cli_actor().agent is not None:
        raise Refused("inside_agent", "an agent cannot run `actl name-topics test`")
    if app.settings.model is None:
        why = app.settings.model_error
        raise Refused("bad_request", f"{NO_MODEL} ({why})" if why else NO_MODEL)
    topic, error = None, None
    try:
        topic = _ask_topic(app, args.text)
    except OneShotError as failure:
        error = {"code": failure.code, "text": redact.text(failure.text)}
    if args.json:
        _emit(out, {"topic": topic, "error": error})
    elif error:
        print(_clean(f"failed ({error['code']}): {error['text']}"), file=out)
    else:
        print(topic, file=out)
    return 3 if error else 0  # 3: refused or failed
