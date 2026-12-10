import http.server
import json
import threading
from pathlib import Path

import pytest

EXAMPLES_DIR = Path(__file__).resolve().parent.parent / "examples"


@pytest.fixture
def examples_dir() -> Path:
    return EXAMPLES_DIR


class _RecordingHandler(http.server.BaseHTTPRequestHandler):
    """Stub HTTP server shared by the GitHub/Slack reporter tests and the
    'tfdrift report' end-to-end CLI tests.

    Each instance is configured (via class attributes set per-server) with a
    queue of canned ``(status, body)`` responses consumed in request order,
    and records every request it receives (method, path, headers, parsed
    JSON body) so tests can assert on exactly what the reporters sent.
    """

    responses: list[tuple[int, object]] = []
    received: list[dict] = []

    def _handle(self) -> None:
        length = int(self.headers.get("Content-Length", 0))
        raw_body = self.rfile.read(length) if length else b""
        try:
            body = json.loads(raw_body) if raw_body else None
        except json.JSONDecodeError:
            body = raw_body.decode(errors="replace")

        self.received.append(
            {
                "method": self.command,
                "path": self.path,
                "headers": dict(self.headers),
                "body": body,
            }
        )

        status, response_body = self.responses.pop(0)
        if isinstance(response_body, bytes):
            payload = response_body
        elif isinstance(response_body, str):
            payload = response_body.encode()
        else:
            payload = json.dumps(response_body).encode()

        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self) -> None:
        self._handle()

    def do_POST(self) -> None:
        self._handle()

    def do_PATCH(self) -> None:
        self._handle()

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002 - matches base signature
        pass


@pytest.fixture
def http_stub_server():
    """Factory fixture: call it with a list of (status, body) tuples to get
    back ``(base_url, received_requests)`` for a running local HTTP server
    that serves those responses in order. Servers are torn down automatically
    at the end of the test."""

    servers: list[http.server.HTTPServer] = []

    def _start(responses: list[tuple[int, object]]):
        received: list[dict] = []
        handler = type(
            "_ConfiguredRecordingHandler",
            (_RecordingHandler,),
            {"responses": responses, "received": received},
        )
        server = http.server.HTTPServer(("127.0.0.1", 0), handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        servers.append(server)
        return f"http://127.0.0.1:{server.server_port}", received

    yield _start

    for server in servers:
        server.shutdown()
        server.server_close()
