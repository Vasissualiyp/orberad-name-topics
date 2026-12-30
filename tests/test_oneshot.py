"""oneshot: the settings of a backend, both HTTP APIs, commands and JSON in replies."""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from fakes.model import FakeModel, Reply
from orberad_name_topics import oneshot
from orberad_name_topics.oneshot import OneShotError, ask, backend_from, extract_json


def code_of(fn, *args, **kwargs) -> str:
    with pytest.raises(OneShotError) as found:
        fn(*args, **kwargs)
    return found.value.code


def http(url: str, **extra):
    return backend_from({"kind": "http", "url": url, "model": "a-small-model", **extra})


def program(tmp_path: Path, body: str, **extra):
    path = tmp_path / "program"
    path.write_text("#!/bin/sh\n" + body)
    path.chmod(0o755)
    words = extra.pop("words", [])
    return backend_from({"kind": "command", "command": [str(path), *words], **extra})


def test_no_kind_means_no_backend() -> None:
    assert backend_from({}) is None
    assert backend_from({"kind": ""}) is None


@pytest.mark.parametrize(
    "values",
    [
        {"kind": "other"},
        {"kind": "http", "url": "ftp://llm.example.com", "model": "m"},
        {"kind": "http", "url": "http://192.0.2.10", "model": "m"},
        {"kind": "http", "url": "https://alice:pw@llm.example.com", "model": "m"},
        {"kind": "http", "url": "https://llm.example.com"},
        {"kind": "http", "url": "https://llm.example.com", "model": "m", "api": "x"},
        {"kind": "http", "url": "https://llm.example.com", "model": "m", "timeout_s": 0},
        {"kind": "http", "url": "https://llm.example.com", "model": "m", "max_tokens": True},
        {"kind": "command"},
        {"kind": "command", "command": []},
        {"kind": "command", "command": ["{prompt}"]},
        {"kind": "command", "command": ["x\0"]},
        {"kind": "command", "command": ["x"], "output": "xml"},
        {"kind": "command", "command": ["x"], "env": {"lower": "1"}},
    ],
)
def test_refused_tables(values) -> None:
    assert code_of(backend_from, values) == "config"


def test_plain_http_needs_loopback_or_the_word() -> None:
    assert http("http://192.0.2.10", allow_http=True).allow_http
    for url in ("http://127.0.0.1:11434", "http://localhost:1", "http://[::1]:2"):
        assert http(url).url == url


MESSAGES = [{"role": "system", "content": "sys"}, {"role": "user", "content": "hi"}]


def test_openai_request_and_key(tmp_path: Path) -> None:
    key = tmp_path / "key"
    key.write_text("abc123\n")
    key.chmod(0o600)
    with FakeModel(Reply("answer")) as model:
        backend = http(model.url + "/v1", key_file=str(key), max_tokens=50)
        assert ask(backend, "sys", "hi") == "answer"
        seen = model.requests[0]
        assert seen["path"] == "/v1/chat/completions"
        assert seen["headers"]["Authorization"] == "Bearer abc123"
        assert seen["body"] == {
            "model": "a-small-model",
            "messages": MESSAGES,
            "temperature": 0,
            "max_tokens": 50,
            "stream": False,
        }
        key.chmod(0o644)
        assert code_of(ask, backend, "sys", "hi") == "config"


def test_ollama_request_and_key_env() -> None:
    with FakeModel(Reply("answer")) as model:
        backend = http(model.url, api="ollama", key_env="MY_KEY")
        assert ask(backend, "sys", "hi", env={"MY_KEY": "k"}) == "answer"
        seen = model.requests[0]
        assert seen["path"] == "/api/chat"
        assert seen["headers"]["Authorization"] == "Bearer k"
        assert seen["body"] == {
            "model": "a-small-model",
            "messages": MESSAGES,
            "stream": False,
            "options": {"temperature": 0, "num_predict": 200},
        }


@pytest.mark.parametrize(
    "reply, extra, code",
    [
        (Reply(status=302, headers={"location": "http://127.0.0.1:1/"}), {}, "http"),
        (Reply(status=500), {}, "http"),
        (Reply(delay=1.5), {"timeout_s": 1}, "timeout"),
        (Reply("x" * 5000), {"max_output": 1024}, "too_large"),
        (Reply(raw=b'{"other": 1}'), {}, "failed"),
        (Reply(raw=b"not json"), {}, "failed"),
    ],
)
def test_http_failures(reply, extra, code) -> None:
    with FakeModel(reply) as model:
        assert code_of(ask, http(model.url, **extra), "s", "p") == code
        assert len(model.requests) == 1  # a redirect was not followed


def test_nothing_listens() -> None:
    with FakeModel() as model:
        url = model.url
    assert code_of(ask, http(url), "s", "p") == "failed"


def test_prompt_on_stdin(tmp_path: Path) -> None:
    assert ask(program(tmp_path, "cat"), "sys", "hi") == "sys\n\nhi"


def test_prompt_as_one_argument_runs_nothing(tmp_path: Path) -> None:
    prompt = "a \"b\" 'c' $(touch nothing) `x`\n{model} {system}"
    backend = program(tmp_path, 'printf "%s|%s" "$#" "$1"', words=["{prompt}"])
    assert ask(backend, "sys", prompt) == f"1|{prompt}"
    backend = program(tmp_path, 'printf "%s" "$1"', words=["--m={model}"], model="m1")
    assert ask(backend, "s", "p") == "--m=m1"


def test_empty_directory_and_clean_environment(tmp_path: Path) -> None:
    seen = tmp_path / "seen"
    backend = program(tmp_path, f'pwd > "{seen}"; ls -A >> "{seen}"; env', env={"EXTRA_ONE": "yes"})
    env = {**os.environ, "ORBERAD_AGENT": "x", "ORBERAD_HOME": "y", "TMUX": "t", "TMUX_PANE": "p"}
    env["OPENCODE_X"] = "z"
    reply = ask(backend, "s", "p", env=env)
    names = {line.partition("=")[0] for line in reply.splitlines()}
    assert not names & {"ORBERAD_AGENT", "ORBERAD_HOME", "TMUX", "TMUX_PANE", "OPENCODE_X"}
    assert "EXTRA_ONE=yes" in reply and "PATH" in names
    lines = seen.read_text().splitlines()
    assert len(lines) == 1  # nothing in it
    assert "orberad-oneshot-" in lines[0] and not Path(lines[0]).exists()


def test_clean_env_keeps_only_the_listed_names() -> None:
    env = {"PATH": "p", "SECRET": "s", "CODEX_HOME": "c"}
    assert oneshot.clean_env(env, {"A": "1"}) == {"PATH": "p", "A": "1"}


def test_timeout_kills_the_whole_group(tmp_path: Path) -> None:
    pid = tmp_path / "pid"
    backend = program(tmp_path, f'sleep 5 &\necho $! > "{pid}"\nwait', timeout_s=1)
    started = time.monotonic()
    assert code_of(ask, backend, "s", "p") == "timeout"
    assert time.monotonic() - started < 2.5
    child = Path("/proc") / pid.read_text().strip() / "stat"
    for _ in range(50):
        if not child.exists() or child.read_text().split()[2] == "Z":
            return
        time.sleep(0.05)
    pytest.fail("the child of the program is still running")


def test_command_failures(tmp_path: Path) -> None:
    missing = backend_from({"kind": "command", "command": [str(tmp_path / "nothing")]})
    with pytest.raises(OneShotError, match="is not installed") as found:
        ask(missing, "s", "p")
    assert found.value.code == "missing"
    with pytest.raises(OneShotError, match="bad thing") as found:
        ask(program(tmp_path, "echo bad thing >&2; exit 3"), "s", "p")
    assert found.value.code == "failed"
    assert code_of(ask, program(tmp_path, "yes", max_output=1024), "s", "p") == "too_large"


def test_opencode_output(tmp_path: Path) -> None:
    lines = [
        '{"type": "step", "part": {"type": "step-start"}}',
        '{"type": "text", "part": {"type": "text", "text": "first"}}',
        "noise",
        '{"type": "text", "part": {"type": "text", "text": "the last"}}',
        '{"type": "step", "part": {"type": "step-finish"}}',
    ]
    body = "cat <<'END'\n" + "\n".join(lines) + "\nEND\n"
    assert ask(program(tmp_path, body, output="opencode-json"), "s", "p") == "the last"
    assert code_of(ask, program(tmp_path, "echo {}", output="opencode-json"), "s", "p") == "failed"


def test_claude_output(tmp_path: Path) -> None:
    body = 'echo \'{"type": "result", "result": "done"}\''
    assert ask(program(tmp_path, body, output="claude-json"), "s", "p") == "done"
    assert code_of(ask, program(tmp_path, "echo hi", output="claude-json"), "s", "p") == "failed"


@pytest.mark.parametrize(
    "text, value",
    [
        ('{"a": 1}', {"a": 1}),
        ('```json\n{"a": 1}\n```', {"a": 1}),
        ('Sure: {"a": 1} there.', {"a": 1}),
        ('{"a": 1} {"b": 2}', {"a": 1}),
        ('[{"a": 1}]', None),
        ("garbage {", None),
        ("", None),
    ],
)
def test_extract_json(text, value) -> None:
    assert extract_json(text) == value
