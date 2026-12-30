"""One model call without tools, bounded in time and output (shared by name-topics and
auto-group; keep both copies identical)."""

from __future__ import annotations

import contextlib
import http.client
import ipaddress
import json
import os
import re
import signal
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit


class OneShotError(Exception):
    """`code`: "config" | "timeout" | "failed" | "too_large" | "http" | "missing"."""

    def __init__(self, code: str, text: str) -> None:
        super().__init__(text)
        self.code, self.text = code, text


@dataclass(frozen=True)
class Backend:
    kind: str  # "http" | "command"
    url: str = ""  # http: base URL, e.g. "http://127.0.0.1:11434" or "https://llm.example.com/v1"
    api: str = "openai"  # http: "openai" | "ollama"
    model: str = ""  # required for http; for command it fills "{model}"
    key_file: str = ""  # http: bearer token from a file only its owner can read
    key_env: str = ""  # http: or from this environment variable
    allow_http: bool = False  # http:// to a host that is not loopback
    command: tuple[str, ...] = ()  # argv template with "{prompt}", "{system}", "{model}"
    output: str = "text"  # command: "text" | "opencode-json" | "claude-json"
    env: Mapping[str, str] = field(default_factory=dict)  # command: extra variables
    timeout_s: float = 60.0  # 1..600
    max_output: int = 65536  # bytes read from the answer, 1024..1048576
    max_tokens: int = 200  # http: asked of the model, 16..4096


SECRET_MODE_MASK = 0o077
DROP_ENV_PREFIXES = ("ORBERAD_", "AGENTS_", "TMUX", "CLAUDE_CODE_", "CODEX_", "OPENCODE_")
_KEPT = (
    "PATH HOME USER LOGNAME LANG LC_ALL LC_CTYPE TZ TMPDIR SHELL "
    "XDG_CONFIG_HOME XDG_DATA_HOME XDG_STATE_HOME XDG_CACHE_HOME SSL_CERT_FILE NIX_SSL_CERT_FILE"
)
KEEP_ENV = tuple(_KEPT.split())
_PLACEHOLDER = re.compile(r"\{(prompt|system|model)\}")
_ENV_NAME = re.compile(r"[A-Z_][A-Z0-9_]{0,63}")
_MAX_KEY = 4096
_MAX_STDERR = 65536


def _bad(why: str) -> OneShotError:
    return OneShotError("config", why)


def _string(values: Mapping[str, Any], name: str, default: str = "") -> str:
    value = values.get(name, default)
    if not isinstance(value, str) or "\0" in value:
        raise _bad(f"model.{name} must be a string")
    return value


def _number(values: Mapping[str, Any], name: str, default: Any, low: int, high: int) -> Any:
    value = values.get(name, default)
    kinds = (int, float) if isinstance(default, float) else (int,)
    if isinstance(value, bool) or not isinstance(value, kinds) or not low <= value <= high:
        raise _bad(f"model.{name} must be a number from {low} to {high}")
    return value


def _loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _http_fields(values: Mapping[str, Any]) -> dict[str, Any]:
    url = _string(values, "url")
    allow_http = values.get("allow_http", False)
    if not isinstance(allow_http, bool):
        raise _bad("model.allow_http must be true or false")
    try:
        parts = urlsplit(url)
        host, _ = parts.hostname, parts.port
    except ValueError:
        raise _bad("model.url is not a valid URL") from None
    if parts.scheme not in ("http", "https") or not host:
        raise _bad("model.url must start with https:// (or http:// for this computer)")
    if "@" in parts.netloc:
        raise _bad("model.url must not hold a user name or password")
    if parts.scheme == "http" and not (allow_http or _loopback(host)):
        raise _bad("model.url: http:// to another computer needs model.allow_http = true")
    api = _string(values, "api", "openai")
    if api not in ("openai", "ollama"):
        raise _bad('model.api must be "openai" or "ollama"')
    if not _string(values, "model"):
        raise _bad("model.model is required")
    return {
        "url": url,
        "api": api,
        "allow_http": allow_http,
        "key_file": _string(values, "key_file"),
        "key_env": _string(values, "key_env"),
    }


def _command_fields(values: Mapping[str, Any]) -> dict[str, Any]:
    command = values.get("command")
    if (
        not isinstance(command, (list, tuple))
        or not command
        or not all(isinstance(word, str) and "\0" not in word for word in command)
    ):
        raise _bad("model.command must be a non-empty list of strings")
    if not command[0] or _PLACEHOLDER.search(command[0]):
        raise _bad("model.command must start with a program")
    output = _string(values, "output", "text")
    if output not in ("text", "opencode-json", "claude-json"):
        raise _bad('model.output must be "text", "opencode-json" or "claude-json"')
    env = values.get("env", {})
    if not isinstance(env, Mapping) or not all(
        isinstance(k, str) and _ENV_NAME.fullmatch(k) and isinstance(v, str) and "\0" not in v
        for k, v in env.items()
    ):
        raise _bad("model.env must be a table of NAME = string")
    return {"command": tuple(command), "output": output, "env": dict(env)}


def backend_from(values: Mapping[str, Any]) -> Backend | None:
    """The `model` table of a plugin's settings; None when no kind is named."""
    if not isinstance(values, Mapping):
        raise _bad("model must be a table")
    kind = values.get("kind", "")
    if kind == "":
        return None
    if kind not in ("http", "command"):
        raise _bad('model.kind must be "http" or "command"')
    fields = _http_fields(values) if kind == "http" else _command_fields(values)
    return Backend(
        kind=kind,
        model=_string(values, "model"),
        timeout_s=_number(values, "timeout_s", 60.0, 1, 600),
        max_output=_number(values, "max_output", 65536, 1024, 1048576),
        max_tokens=_number(values, "max_tokens", 200, 16, 4096),
        **fields,
    )


def _token(backend: Backend, env: Mapping[str, str]) -> str:
    if backend.key_file:
        try:
            with open(os.path.expanduser(backend.key_file), "rb") as handle:
                info = os.fstat(handle.fileno())
                data = handle.read(_MAX_KEY + 1)
        except OSError:
            raise _bad("model.key_file cannot be read") from None
        if info.st_mode & SECRET_MODE_MASK:
            raise _bad("model.key_file must be readable by its owner only (chmod 600)")
        if len(data) > _MAX_KEY:
            raise _bad("model.key_file is too large")
        token = data.decode("ascii", "replace").strip()
    elif backend.key_env:
        token = env.get(backend.key_env, "").strip()
    else:
        return ""
    if not token or not token.isascii() or not token.isprintable():
        raise _bad("the model key is empty or not a token")
    return token


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None  # the 3xx answer is then an error


def _post(url: str, body: dict[str, Any], token: str, backend: Backend) -> bytes:
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    handlers: list[Any] = [_NoRedirect()]
    if _loopback(urlsplit(url).hostname or ""):
        handlers.append(urllib.request.ProxyHandler({}))  # never through a proxy
    opener = urllib.request.build_opener(*handlers)
    deadline = time.monotonic() + backend.timeout_s
    # the scheme was checked by backend_from
    request = urllib.request.Request(url, json.dumps(body).encode(), headers, method="POST")  # noqa: S310
    received = bytearray()
    try:
        with opener.open(request, timeout=backend.timeout_s) as reply:
            while part := reply.read1(65536):
                received += part
                if len(received) > backend.max_output:
                    raise OneShotError("too_large", "the model's answer is too large")
                if time.monotonic() > deadline:
                    raise OneShotError("timeout", "the model server took too long")
    except urllib.error.HTTPError as error:
        error.close()
        raise OneShotError("http", f"the model server answered {error.code}") from None
    except (OSError, http.client.HTTPException) as error:
        reason = getattr(error, "reason", error)
        if isinstance(reason, TimeoutError):
            raise OneShotError("timeout", "the model server took too long") from None
        raise OneShotError("failed", f"cannot reach the model server: {reason}") from None
    except ValueError:
        raise _bad("model.url cannot be requested") from None
    return bytes(received)


def _ask_http(backend: Backend, system: str, prompt: str, env: Mapping[str, str]) -> str:
    messages = [{"role": "system", "content": system}, {"role": "user", "content": prompt}]
    body: dict[str, Any] = {"model": backend.model, "messages": messages, "stream": False}
    if backend.api == "openai":
        path = "/chat/completions"
        body.update(temperature=0, max_tokens=backend.max_tokens)
    else:
        path = "/api/chat"
        body["options"] = {"temperature": 0, "num_predict": backend.max_tokens}
    raw = _post(backend.url.rstrip("/") + path, body, _token(backend, env), backend)
    try:
        data = json.loads(raw)
        if backend.api == "openai":
            content = data["choices"][0]["message"]["content"]
        else:
            content = data["message"]["content"]
    except (ValueError, LookupError, TypeError, RecursionError):
        content = None
    if not isinstance(content, str):
        raise OneShotError("failed", "the model server's answer has an unexpected shape")
    return content


def clean_env(env: Mapping[str, str], extra: Mapping[str, str]) -> dict[str, str]:
    """The kept variables of `env`, then `extra`."""
    kept = {n: env[n] for n in KEEP_ENV if n in env and not n.startswith(DROP_ENV_PREFIXES)}
    return {**kept, **extra}


def extract_json(text: str) -> dict[str, Any] | None:
    """The whole text as a JSON object, else the first object found inside it."""
    try:
        value = json.loads(text.strip())
        return value if isinstance(value, dict) else None
    except (ValueError, RecursionError):
        pass
    decoder = json.JSONDecoder()
    start = text.find("{")
    for _ in range(100):  # bounded: every failed try may scan far
        if start < 0:
            break
        try:
            value, _end = decoder.raw_decode(text, start)
        except (ValueError, RecursionError):
            value = None
        if isinstance(value, dict):
            return value
        start = text.find("{", start + 1)
    return None


def _kill_group(process: subprocess.Popen[bytes]) -> None:
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(process.pid, signal.SIGKILL)


def _feed(pipe: Any, data: bytes) -> None:
    with contextlib.suppress(OSError):  # the program need not read its input
        pipe.write(data)
    with contextlib.suppress(OSError):
        pipe.close()


def _drain(pipe: Any, kept: bytearray, limit: int, child: Any, kill: bool) -> None:
    with pipe:
        while part := os.read(pipe.fileno(), 65536):
            kept += part[: max(0, limit + 1 - len(kept))]
            if kill and len(kept) > limit:
                _kill_group(child)


def run_bounded(
    argv: Sequence[str],
    *,
    input: bytes | None,
    timeout: float,
    max_output: int,
    cwd: str,
    env: Mapping[str, str],
) -> tuple[int, bytes, bytes]:
    """Run a program in its own process group, bounded in time and in what is kept of it."""
    try:
        process = subprocess.Popen(  # noqa: S603 - the owner's command, without a shell
            list(argv),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=cwd,
            env=dict(env),
            start_new_session=True,
        )
    except FileNotFoundError:
        raise OneShotError("missing", f"{argv[0]} is not installed") from None
    except (OSError, ValueError) as error:
        raise OneShotError("failed", f"cannot run {argv[0]}: {error}") from None
    out, err = bytearray(), bytearray()
    jobs = (
        (_feed, process.stdin, input or b""),
        (_drain, process.stdout, out, max_output, process, True),
        (_drain, process.stderr, err, _MAX_STDERR, process, False),
    )
    threads = [threading.Thread(target=job[0], args=job[1:], daemon=True) for job in jobs]
    try:
        for thread in threads:
            thread.start()
        try:
            process.wait(timeout)
        except subprocess.TimeoutExpired:
            raise OneShotError("timeout", f"{argv[0]} took longer than {timeout:g} s") from None
        for thread in threads:
            thread.join(0.5)  # something the program started may hold the pipes open
    finally:
        _kill_group(process)
        process.wait()
        for thread in threads:
            if thread.is_alive():
                thread.join(1.0)
    if len(out) > max_output:
        raise OneShotError("too_large", f"{argv[0]} printed too much")
    return process.returncode, bytes(out), bytes(err[:_MAX_STDERR])


def _reply_of(output: str, stdout: str) -> str | None:
    if output == "text":
        return stdout
    if output == "claude-json":
        found = extract_json(stdout)
        result = found.get("result") if found else None
        return result if isinstance(result, str) else None
    last = None
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if not isinstance(event, dict) or not isinstance(event.get("part"), dict):
            continue
        part = event["part"]
        if "text" in (event.get("type"), part.get("type")) and isinstance(part.get("text"), str):
            last = part["text"]
    return last


def _ask_command(backend: Backend, system: str, prompt: str, env: Mapping[str, str]) -> str:
    values = {"prompt": prompt, "system": system, "model": backend.model}
    values = {name: value.replace("\0", "") for name, value in values.items()}
    # one pass, so that a placeholder inside a value stays as it is
    argv = [_PLACEHOLDER.sub(lambda m: values[m[1]], word) for word in backend.command]
    stdin = b""
    if not any("{prompt}" in word for word in backend.command):
        stdin = f"{system}\n\n{prompt}".encode("utf-8", "replace")
    with tempfile.TemporaryDirectory(prefix="orberad-oneshot-", ignore_cleanup_errors=True) as cwd:
        status, stdout, stderr = run_bounded(
            argv,
            input=stdin,
            timeout=backend.timeout_s,
            max_output=backend.max_output,
            cwd=cwd,
            env=clean_env(env, backend.env),
        )
    if status != 0:
        lines = stderr.decode("utf-8", "replace").strip().splitlines()
        first = " ".join(lines[0].split())[:200] if lines else ""
        raise OneShotError("failed", f"{argv[0]} ended with {status}: {first}".rstrip(": "))
    reply = _reply_of(backend.output, stdout.decode("utf-8", "replace"))
    if reply is None:
        raise OneShotError("failed", f"{argv[0]} printed no {backend.output} reply")
    return reply


def ask(backend: Backend, system: str, prompt: str, *, env: Mapping[str, str] | None = None) -> str:
    """The model's reply text; OneShotError on any failure."""
    env = os.environ if env is None else env
    if backend.kind == "http":
        return _ask_http(backend, system, prompt, env)
    return _ask_command(backend, system, prompt, env)
