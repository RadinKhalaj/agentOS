"""Local dashboard. Reads snapshots from the Store; hands user input back to the orchestrator."""

from __future__ import annotations

import hmac
import json
import os
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import system
from .orchestrator import Store

UI = Path(__file__).with_name("ui.html")


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = not system.WINDOWS  # there it would let two dashboards share one port


class Dashboard:
    """`send(kind, text)` is called from server threads; None makes the dashboard read-only.

    Messages end up steering agents that run commands on this machine, so every API call needs a
    token. It travels in the URL fragment, which browsers never send to servers or other sites.
    """

    def __init__(self, store: Store, port: int, send=None):
        self.token = secrets.token_urlsafe(16)
        self.store, self.send = store, send  # both change when one window goes from run to run
        self.lobby: dict | None = None  # set while waiting for a goal: who can lead, and who is going to
        dash = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def reply(self, code, body: bytes, ctype="application/json"):
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                self.wfile.write(body)

            def allowed(self) -> bool:
                if hmac.compare_digest(self.headers.get("X-Token", "").encode(), dash.token.encode()):
                    return True
                self.reply(403, b'{"error":"bad token"}')
                return False

            def do_GET(self):
                url = urlparse(self.path)
                if url.path == "/":
                    return self.reply(200, UI.read_bytes(), "text/html; charset=utf-8")
                if url.path != "/api/state":
                    return self.reply(404, b"{}")
                if not self.allowed():
                    return
                try:
                    since = max(0, int(parse_qs(url.query).get("since", ["0"])[0]))
                except ValueError:
                    since = 0
                store = dash.store
                events = store.events[since:since + 2000]
                body = f'{{"live":{json.dumps(dash.send is not None)},"lobby":{json.dumps(dash.lobby)},"state":{store.snapshot},"events":{json.dumps(events)}}}'
                self.reply(200, body.encode())

            def do_POST(self):
                if not self.allowed():
                    return
                kind = {"/api/message": "message", "/api/approve": "approve", "/api/stop": "stop",
                        "/api/lead": "lead", "/api/team": "team", "/api/talk": "talk", "/api/size": "size"}.get(self.path)
                if not kind or (kind in ("lead", "size") and not dash.lobby):
                    return self.reply(404, b"{}")
                if dash.send is None:
                    return self.reply(409, b'{"error":"this run is not active"}')
                try:
                    size = min(int(self.headers.get("Content-Length") or 0), 100_000)
                    text = str(json.loads(self.rfile.read(size) or b"{}").get("text", "")).strip()
                except (ValueError, AttributeError):
                    return self.reply(400, b'{"error":"bad request"}')
                if kind == "message" and not text:
                    return self.reply(400, b'{"error":"empty message"}')
                dash.send(kind, text)
                self.reply(200, b"{}")

        for candidate in [*range(port, port + 20), 0]:
            try:
                self.httpd = Server(("127.0.0.1", candidate), Handler)
                break
            except OSError:
                continue
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        self.url = f"{self.base}/#{self.token}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def publish(self, path: Path) -> None:
        """Let `agentos say` and `agentos stop` in another terminal find us."""
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump({"pid": os.getpid(), "base": self.base, "token": self.token}, f)

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
