"""The pure texts: words, keywords, prompts and replies."""

from __future__ import annotations

import pytest

from orberad_name_topics import text

KEY = "sk-ant-" + "a1" * 20


def test_words_overlap_and_keywords() -> None:
    assert text.words("Please fix THE invoice, an ox") == {"invoice"}
    assert text.overlap("invoice archive", "invoice import") == pytest.approx(1 / 3)
    assert text.overlap("", "invoice") == 0.0
    said = "please fix the flaky invoice archive tests"
    assert text.keywords(said) == "flaky invoice archive"
    assert text.keywords("invoice invoice parser") == "invoice parser"
    assert len(text.digest("x")) == 16


def test_sources() -> None:
    assert text.topic_source({"task": "", "last_prompt": "a\n  b"}) == "a b"
    assert len(text.topic_source({"task": "x" * 500})) == 200
    record = {"task": "t", "last_output": "o" * 900, "attention": ""}
    assert text.summary_source(record) == "t\n" + "o" * 800


@pytest.mark.parametrize(
    "reply, topic",
    [
        ('{"topic": "invoice archive tests"}', "invoice archive tests"),
        ('{"topic": "Invoice C++"}', "invoice c++"),
        ('Here: {"topic": "invoice"} done', "invoice"),
        ('{"topic": "one two three four"}', None),
        ('{"topic": "' + "abcdefghij " * 2 + 'abcdefg"}', None),  # 29 characters
        ('{"topic": "<b>invoice"}', None),
        ('{"topic": ""}', None),
        ('{"topic": 3}', None),
        ("invoice archive", None),
    ],
)
def test_parse_topic(reply, topic) -> None:
    assert text.parse_topic(reply) == topic


def test_parse_summary() -> None:
    assert text.parse_summary('{"summary": "Runs\\n the\\n tests"}') == "Runs the tests"
    assert len(text.parse_summary('{"summary": "' + "x" * 300 + '"}')) == 120
    assert text.parse_summary('{"summary": "a\\u0007b"}') is None
    assert text.parse_summary('{"summary": "  "}') is None
    assert text.parse_summary('{"other": "x"}') is None


@pytest.mark.parametrize("make", [text.topic_prompt, text.summary_prompt])
def test_prompts_are_redacted_and_capped(make) -> None:
    record = {
        "task": f"use this key:\n{KEY}",
        "last_prompt": "p" * 280 + " " + KEY,
        "last_output": "o" * 780 + " " + KEY,
        "attention": "",
        "place": "~/src/app",
    }
    prompt = make(record, cap=2000)
    assert prompt.count("\nDATA: ") == 1  # the instruction also names DATA:
    assert "sk-ant-" not in prompt and "‹redacted:anthropic›" in prompt
    assert len(make({"task": "y" * 5000}, cap=600)) == 600
