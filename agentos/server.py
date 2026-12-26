"""Local dashboard. Reads snapshots from the Store; hands user input back to the orchestrator."""

from __future__ import annotations

import hmac
import json
import os
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from . import system
from .orchestrator import Store
from .share import People, Share

UI = Path(__file__).with_name("ui.html")


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = not system.WINDOWS  # there it would let two dashboards share one port


HOST, TEAM, WATCH = "host", "team", "watch"
KINDS = {"message", "approve", "stop", "lead", "team", "talk", "size"}
HOST_ONLY = {"stop"}  # it's their computer


class Dashboard:
    """`send(kind, text, by)` is called from server threads; None makes the dashboard read-only.

    Messages end up steering agents that run commands on this machine, so every API call needs a
    token. It travels in the URL fragment, which browsers never send to servers or other sites.
    The host's token only works on this machine; guests come in through `share` with tokens of their own.
    """

    def __init__(self, store: Store, port: int, send=None, host: str = "", sharable: bool = True):
        self.token = secrets.token_urlsafe(16)
        self.store, self.send = store, send  # both change when one window goes from run to run
        self.lobby: dict | None = None  # set while waiting for a goal: who can lead, and who is going to
        self.host = host or "The host"
        self.sharable = sharable
        self.home = os.environ.pop("AGENTOS_HOME", "")  # the desktop app's start screen, if that is where we came from
        self.people = People()
        self.share = Share(lambda address: self.serve(address, 0, guests=True))
        self.httpd = self.serve("127.0.0.1", port)
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        self.url = f"{self.base}/#{self.token}"

    def role(self, token: str, guests: bool) -> str:
        """Who a token belongs to, or nothing if it isn't valid here."""
        known = self.share.tokens.copy() if guests else {self.token: HOST}
        return next((role for t, role in known.items() if hmac.compare_digest(token.encode(), t.encode())), "")

    def view(self, role: str, since: int) -> bytes:
        store = self.store
        extra = {"live": self.send is not None and role != WATCH, "role": role, "host": self.host, "lobby": self.lobby,
                 "people": self.people.here(), "now": time.time(), "events": store.events[since:since + 2000]}
        if role == HOST and self.sharable:
            extra["share"] = self.share.state
        if role == HOST:
            extra["home"] = self.home
        return f'{{"state":{store.snapshot},{json.dumps(extra)[1:]}'.encode()

    def serve(self, address: str, port: int, guests: bool = False) -> Server:
        dash = self

        class Handler(BaseHTTPRequestHandler):
            timeout = 30

            def log_message(self, *a):
                pass

            def reply(self, code, body: bytes, ctype="application/json"):
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("X-Frame-Options", "DENY")
                self.send_header("Referrer-Policy", "no-referrer")
                self.end_headers()
                self.wfile.write(body)

            def who(self) -> tuple[str, str]:
                """(role, name) of the caller. Replies and returns no role if they aren't allowed in."""
                role = dash.role(self.headers.get("X-Token", ""), guests)
                if not role:
                    self.reply(403, b'{"error":"bad token"}')
                name = " ".join(unquote(self.headers.get("X-Name", "")).split())[:40]
                return role, "" if role == HOST else name or "A teammate"

            def do_GET(self):
                url = urlparse(self.path)
                if url.path == "/":
                    return self.reply(200, UI.read_bytes(), "text/html; charset=utf-8")
                if url.path != "/api/state":
                    return self.reply(404, b"{}")
                role, name = self.who()
                if not role:
                    return
                if self.headers.get("X-Name") is not None:  # a browser, not `agentos say`
                    dash.people.saw(name or dash.host, role)
                try:
                    since = max(0, int(parse_qs(url.query).get("since", ["0"])[0]))
                except ValueError:
                    since = 0
                self.reply(200, dash.view(role, since))

            def do_POST(self):
                role, name = self.who()
                if not role:
                    return
                kind = self.path.removeprefix("/api/")
                try:
                    size = min(int(self.headers.get("Content-Length") or 0), 100_000)
                    text = str(json.loads(self.rfile.read(size) or b"{}").get("text", "")).strip()
                except (ValueError, AttributeError):
                    return self.reply(400, b'{"error":"bad request"}')
                if kind == "share" and dash.sharable:
                    if role != HOST:
                        return self.reply(403, b'{"error":"only the host can share"}')
                    return self.reply(200, json.dumps(dash.share.start(text)).encode())
                if kind not in KINDS or (kind in ("lead", "size") and not dash.lobby):
                    return self.reply(404, b"{}")
                if role == WATCH or role != HOST and kind in HOST_ONLY:
                    return self.reply(403, b'{"error":"your link doesn\'t allow that"}')
                send = dash.send
                if send is None:
                    return self.reply(409, b'{"error":"this run is not active"}')
                if kind == "message" and not text:
                    return self.reply(400, b'{"error":"empty message"}')
                send(kind, text, name)
                self.reply(200, b"{}")

        for candidate in [*(range(port, port + 20) if port else ()), 0]:
            try:
                httpd = Server((address, candidate), Handler)
                break
            except OSError:
                if not candidate:
                    raise
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        return httpd

    def publish(self, path: Path) -> None:
        """Let `agentos say` and `agentos stop` in another terminal find us."""
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump({"pid": os.getpid(), "base": self.base, "token": self.token}, f)

    def close(self) -> None:
        self.share.stop()
        self.httpd.shutdown()
        self.httpd.server_close()
