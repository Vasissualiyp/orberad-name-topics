"""A model server on loopback that answers both API shapes with scripted replies."""

from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any


@dataclass
class Reply:
    content: str = '{"topic": "fake topic"}'
    status: int = 200
    delay: float = 0.0
    raw: bytes | None = None  # sent as the body instead of the API's shape
    headers: dict[str, str] = field(default_factory=dict)


def by_system(system: str) -> Reply:
    """A topic or a summary, as the system prompt asks."""
    if "describe" in system:
        return Reply('{"summary": "Runs the fake tests and waits"}')
    return Reply('{"topic": "invoice archive"}')


class FakeModel:
    def __init__(self, answer: Any = by_system) -> None:
        self.answer = answer  # a Reply, or system prompt -> Reply
        self.requests: list[dict[str, Any]] = []
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                body = json.loads(self.rfile.read(int(self.headers["content-length"])))
                fake.requests.append(
                    {"path": self.path, "headers": dict(self.headers), "body": body}
                )
                reply = fake.answer
                if callable(reply):
                    reply = reply(body["messages"][0]["content"])
                time.sleep(reply.delay)
                message = {"role": "assistant", "content": reply.content}
                if self.path.endswith("/api/chat"):
                    shape: dict[str, Any] = {"message": message}
                else:
                    shape = {"choices": [{"message": message}]}
                data = reply.raw if reply.raw is not None else json.dumps(shape).encode()
                try:
                    self.send_response(reply.status)
                    for name, value in reply.headers.items():
                        self.send_header(name, value)
                    self.send_header("content-length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                except OSError:
                    pass  # the client gave up

            def log_message(self, *args: Any) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def __enter__(self) -> FakeModel:
        return self

    def __exit__(self, *exc: object) -> None:
        self.stop()
