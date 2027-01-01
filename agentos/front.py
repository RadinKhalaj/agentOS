"""What stands between the product and the window that shows it. It hands out a folder, or passes on to the command that serves the product.

Either way every page gets one script (page.js), so that the window can say what is where on it, point at it, and have it load again when there is a new
version. The product itself doesn't notice: nothing is drawn in it, addresses are translated in both directions, and while a new version is being put in
place, whoever asks for something waits a moment instead of seeing it fail.
"""
from __future__ import annotations

import html
import http.client
import json
import mimetypes
import os
import re
import socket
import socketserver
import sys
import threading
import time
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

from . import system
from .running import line, listening, trusting

OURS = "/__agentos/"
SCRIPT = Path(__file__).with_name("page.js")
HOLD = 45  # seconds someone waits while a new version is put in place
LONG = 900  # seconds for one answer of the product: what asks a model can take a while
MOST = 200_000_000  # bytes of one request
TYPES = {".html": "text/html; charset=utf-8", ".htm": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".mjs": "text/javascript; charset=utf-8",  # Windows may have other ideas about these
         ".json": "application/json", ".map": "application/json", ".webmanifest": "application/manifest+json", ".svg": "image/svg+xml", ".ico": "image/x-icon", ".wasm": "application/wasm", ".txt": "text/plain; charset=utf-8",
         ".md": "text/plain; charset=utf-8", ".csv": "text/csv; charset=utf-8", ".xml": "text/xml; charset=utf-8", ".webp": "image/webp", ".avif": "image/avif", ".woff2": "font/woff2", ".woff": "font/woff", ".glb": "model/gltf-binary", ".gltf": "model/gltf+json",
         ".webm": "video/webm", ".mp4": "video/mp4", ".m4a": "audio/mp4", ".mp3": "audio/mpeg", ".pdf": "application/pdf"}
HOP = {"connection", "keep-alive", "proxy-connection", "proxy-authenticate", "proxy-authorization", "te", "trailer", "transfer-encoding", "upgrade"}
# These would keep it out of our window, or are only right for the address it thinks it has.
GONE = HOP | {"content-security-policy", "content-security-policy-report-only", "x-frame-options", "strict-transport-security", "cross-origin-opener-policy", "cross-origin-embedder-policy", "cross-origin-resource-policy", "content-length", "date", "server"}
HEAD = re.compile(rb"<head(?:\s[^>]*)?>", re.I)
TOP = re.compile(rb"\s*(?:<!--.*?-->\s*)*(?:<!doctype[^>]*>)?\s*(?:<!--.*?-->\s*)*(?:<html[^>]*>)?", re.I | re.S)
BEGUN = re.compile(rb"<(?:body|script|link|title|meta|style|div|main|p|h1)[\s>]", re.I)


class Adder:
    """Puts our script into a page while it's coming in, before anything else in it can run."""

    def __init__(self, tag: bytes, sure: bool = True):
        self.tag, self.sure, self.held, self.done = tag, sure, b"", False

    def feed(self, data: bytes, last: bool = False) -> bytes:
        if self.done:
            return data
        self.held += data
        if not self.sure and (last or len(self.held) > 200) and not re.match(rb"\s*(?:<!--.*?-->\s*)*<(?:!doctype|html)", self.held, re.I | re.S):
            self.done, data, self.held = True, self.held, b""  # a piece of a page, which something else puts into one
            return data
        if m := HEAD.search(self.held):
            at = m.end()
        elif last or len(self.held) > 65536 or BEGUN.search(self.held):
            at = TOP.match(self.held).end()
        else:
            return b""
        self.done, data, self.held = True, self.held[:at] + self.tag + self.held[at:], b""
        return data


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = not system.WINDOWS  # there it would let two servers share one port
    request_queue_size = 128  # a page asks for many things at once

    def server_bind(self):
        """Without looking up this computer's name, which nothing needs and which can take half a minute on a Mac."""
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]

    def handle_error(self, request, client_address):
        """Browsers hang up all the time, most of all on a certificate they don't know yet."""
        if not isinstance(sys.exception(), (OSError, http.client.HTTPException)):
            super().handle_error(request, client_address)


class Front:
    """`own` is the address of our window, the only one the script talks to. `port` is tried first, so that the product keeps what it stored in the browser."""

    def __init__(self, own: str = "", port: int = 0):
        self.own, self.n = own, 0
        self.folder: Path | None = None
        self.to: tuple[str, int, bool] | None = None
        self.its = ""  # the address the product thinks it has
        self.near = tuple  # the ports of its other parts, as far as they're known by then
        self.plain = False  # whether the last page it handed out is none that our script could be put into
        self.style = self.hot = False  # whether only the looks have changed since the version before, and whether whoever serves it has put the change into open pages already
        self.why = ""
        self.ready = threading.Event()
        self.hosts: dict[int, str] = {}
        for candidate in [*(range(port, port + 30) if port else ()), 0]:
            try:
                self.httpd = Server(("127.0.0.1", candidate), self._handler())
                break
            except OSError:
                if not candidate:
                    raise
        self.port = self.httpd.server_port
        self.url = f"http://127.0.0.1:{self.port}"
        threading.Thread(target=self.httpd.serve_forever, args=(0.25,), daemon=True).start()

    # ---- what is shown ----

    def hold(self, why: str = "") -> None:
        """Something else is being put in place. Who asks meanwhile waits for it."""
        self.why = why
        self.ready.clear()

    def show(self, folder: Path | None = None, to: tuple[str, int, bool] | None = None, its: str = "", near=tuple, style: bool = False, hot: bool = False) -> None:
        """From now on it's this version."""
        self.folder, self.to, self.its, self.near, self.style, self.hot = folder, to, its, near, style, hot
        self.hosts = {}
        self.n += 1
        self.why = ""
        self.ready.set()

    def nothing(self, why: str) -> None:
        """There is nothing to show, and nobody has to wait for it."""
        self.folder = self.to = None
        self.why = why
        self.ready.set()

    def tag(self) -> bytes:
        near = ",".join(map(str, (self.to[1], *self.near()))) if self.to else ""
        return f'<script src="{OURS}page.js" data-own="{html.escape(self.own)}" data-n="{self.n}" data-near="{near}"></script>'.encode()

    def close(self) -> None:
        self.ready.set()
        self.httpd.shutdown()
        self.httpd.server_close()

    # ---- handing it out ----

    def _handler(front):
        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            timeout = 75
            disable_nagle_algorithm = True

            def log_message(self, *a):
                pass

            def any(self):
                if (self.headers.get("Host") or "").lower() not in {f"{h}:{front.port}" for h in ("127.0.0.1", "localhost", "[::1]")}:
                    self.close_connection = True  # a page somewhere else that wants to look in here under a name of its own
                    return self.say(403, "This address is only for this computer.")
                if self.path.startswith(OURS):
                    return self.ours()
                if not front.ready.wait(HOLD):
                    return self.say(503, front.why or "It's being started.")
                if front.to:
                    return self.pass_on(*front.to, self.path, front.its)
                if front.folder:
                    return self.file(front.folder)
                self.say(503, front.why or "There is nothing to see yet.")

            do_GET = do_HEAD = do_POST = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = any

            # ---- answers of our own ----

            def page(self) -> bool:
                """Is this for a whole page, and not for something in one?"""
                wants = self.headers.get("Sec-Fetch-Dest")
                return wants in ("document", "iframe", "frame") if wants else "text/html" in self.headers.get("Accept", "") and not self.headers.get("X-Requested-With")

            def begin(self, code: int, kind: str = "", size: int | None = None, reason: str | None = None) -> None:
                self.send_response_only(code, reason)
                if kind:
                    self.send_header("Content-Type", kind)
                if size is not None:
                    self.send_header("Content-Length", str(size))
                self.ours_only()

            def ours_only(self) -> None:
                """Nobody else's page may show it inside."""
                self.send_header("Content-Security-Policy", "frame-ancestors 'self' http://127.0.0.1:* http://localhost:*")
                if self.close_connection:
                    self.send_header("Connection", "close")

            def reply(self, code: int, body: bytes, kind: str) -> None:
                self.begin(code, kind, len(body))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(body)

            def say(self, code: int, text: str) -> None:
                if self.command not in ("GET", "HEAD"):
                    self.close_connection = True  # what came along with it is still on the line
                if not self.page():
                    return self.reply(code, text.encode(), "text/plain; charset=utf-8")
                again = '<meta http-equiv="refresh" content="3">' if code == 503 else ""
                self.reply(code, (f"<!doctype html><html lang=en><head>{front.tag().decode()}<meta charset=utf-8><meta name=viewport content='width=device-width'>{again}<title>{code}</title>"
                                  "<style>body{font:16px/1.5 system-ui,sans-serif;display:grid;place-content:center;min-height:90vh;margin:0;padding:0 20px;text-align:center;color-scheme:light dark}</style>"
                                  f"</head><body><p>{html.escape(text)}</p></body></html>").encode(), "text/html; charset=utf-8")

            def ours(self):
                what = self.path.removeprefix(OURS).partition("?")[0]
                if what == "page.js":
                    return self.reply(200, SCRIPT.read_bytes(), TYPES[".js"])
                if what == "now":
                    return self.reply(200, json.dumps({"n": front.n, "ready": front.ready.is_set(), "style": front.style, "hot": front.hot}).encode(), "application/json")
                port, _, rest = self.path.removeprefix(OURS + "to/").partition("/")
                if self.path.startswith(OURS + "to/") and port.isdigit() and int(port) in front.near() and front.to:
                    at = front.hosts.get(int(port)) or listening(int(port))
                    if at:
                        front.hosts[int(port)] = at
                        return self.pass_on(at, int(port), False, "/" + rest, f"http://localhost:{port}", front.its, f"{OURS}to/{port}")
                    return self.say(502, f"Nothing answers at port {port}.")
                self.say(404, "There is no such page.")

            # ---- a folder ----

            def file(self, folder: Path):
                if self.command not in ("GET", "HEAD"):
                    return self.say(405, "These are only files, so nothing can be sent here.")
                path = unquote(urlsplit(self.path).path)
                parts = [p for p in path.split("/") if p]
                if any(p.startswith(".") and p != ".well-known" or "\\" in p or ":" in p or "\0" in p for p in parts):  # .env, .git and the way out
                    return self.missing(folder, path)
                at, home = folder.joinpath(*parts), os.path.realpath(folder)
                try:
                    if at.is_dir():
                        if not path.endswith("/"):
                            query = urlsplit(self.path).query
                            self.begin(301, size=0)
                            self.send_header("Location", "/" + "/".join(parts) + "/" + (f"?{query}" if query else ""))
                            return self.end_headers()
                        at /= "index.html"
                    elif not at.exists() and not at.suffix and at.with_suffix(".html").is_file():  # like most places that host pages
                        at = at.with_suffix(".html")
                    real = os.path.realpath(at)
                    if not at.is_file() or os.path.commonpath([home, real]) != home or any(p.startswith(".") and p != ".well-known" for p in Path(os.path.relpath(real, home)).parts):
                        return self.missing(folder, path)
                    self.send(at)
                except (OSError, ValueError) as e:
                    if isinstance(e, (BrokenPipeError, ConnectionError)):
                        raise
                    self.missing(folder, path)

            def missing(self, folder: Path, path: str):
                own = folder / "404.html"
                if self.page() and own.is_file():
                    return self.html(404, own.read_bytes())
                self.say(404, f"There is no {path}")

            def html(self, code: int, data: bytes):
                front.plain = front.plain and not self.page()
                self.reply(code, Adder(front.tag()).feed(data, last=True) if self.page() else data, TYPES[".html"])

            def send(self, at: Path):
                kind = TYPES.get(at.suffix.lower()) or mimetypes.guess_type(at.name)[0] or "application/octet-stream"
                if kind == TYPES[".html"]:
                    return self.html(200, at.read_bytes())
                front.plain = front.plain or self.page()
                with at.open("rb") as f:
                    size = os.fstat(f.fileno()).st_size
                    first, last = 0, size - 1
                    if m := re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range", "").strip()):  # how a video is played
                        if m[1]:
                            first, last = int(m[1]), min(int(m[2] or last), last)
                        elif m[2]:
                            first = max(0, size - int(m[2]))
                        if first > last:
                            self.begin(416, size=0)
                            self.send_header("Content-Range", f"bytes */{size}")
                            return self.end_headers()
                    part = (first, last) != (0, size - 1)
                    self.begin(206 if part else 200, kind, last - first + 1)
                    if part:
                        self.send_header("Content-Range", f"bytes {first}-{last}/{size}")
                    self.send_header("Accept-Ranges", "bytes")
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    if self.command == "HEAD":
                        return
                    f.seek(first)
                    left = last - first + 1
                    while left > 0 and (data := f.read(min(1 << 18, left))):
                        self.wfile.write(data)
                        left -= len(data)
                    if left > 0:  # it got shorter meanwhile
                        self.close_connection = True

            # ---- a command that serves it ----

            def asked(self, its: str, comes_from: str, whole: bool) -> list[tuple[str, str]]:
                """The headers as the product would have got them without us."""
                at, head = f"http://{self.headers['Host']}", []
                for k, v in self.headers.items():
                    low = k.lower()
                    if low in HOP or low == "content-length" or whole and low in ("accept-encoding", "if-none-match", "if-modified-since"):
                        continue
                    if low == "host":
                        v = urlsplit(its).netloc
                    elif low in ("origin", "referer") and v.startswith(at):
                        v = comes_from + v[len(at):]
                    head.append((k, v))
                return head

            def pass_on(self, host: str, port: int, tls: bool, path: str, its: str, comes_from: str = "", under: str = ""):
                """`comes_from` is the address of the page that asks, if that is another one than where it asks, and `under` is where we have the one it asks."""
                comes_from = comes_from or its
                if (self.headers.get("Upgrade") or "").lower() == "websocket":
                    return self.join(host, port, tls, path, self.asked(its, comes_from, False))
                whole, size = self.page(), self.headers.get("Content-Length", "0")
                if "Transfer-Encoding" in self.headers or not size.isdigit() or int(size) > MOST:
                    self.close_connection = True
                    return self.say(413, "That is too much for one request.")
                up = line(host, port, tls, LONG)
                left = int(size)
                try:
                    up.putrequest(self.command, path, skip_host=True, skip_accept_encoding=True)
                    for k, v in self.asked(its, comes_from, whole):
                        up.putheader(k, v)
                    if whole:
                        up.putheader("Accept-Encoding", "identity")
                    if left or self.command in ("POST", "PUT", "PATCH"):
                        up.putheader("Content-Length", str(left))
                    up.endheaders()
                    while left and (data := self.rfile.read(min(left, 1 << 16))):
                        up.send(data)
                        left -= len(data)
                    r = up.getresponse()
                except (OSError, http.client.HTTPException, ValueError) as e:
                    up.close()
                    self.close_connection = self.close_connection or left > 0
                    return self.say(502, f"The product doesn't answer: {e or type(e).__name__}")
                try:
                    self.relay(r, whole, its, under, comes_from)
                except (http.client.HTTPException, zlib.error):
                    self.close_connection = True  # the browser sees that it was cut off
                finally:
                    up.close()

            def relay(self, r: http.client.HTTPResponse, whole: bool, its: str, under: str, comes_from: str):
                own = lambda address: re.compile(rf"https?://(?:localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1\]):{urlsplit(address).port}(?=[/?#]|$)", re.I)
                at, itself, asker = f"http://{self.headers['Host']}", own(its), own(comes_from)
                coding, size = (r.getheader("Content-Encoding") or "").lower(), r.getheader("Content-Length")
                empty = self.command == "HEAD" or r.status in (204, 304) or r.status < 200
                add = whole and not empty and "text/html" in (r.getheader("Content-Type") or "").lower() and coding in ("", "identity", "gzip", "deflate")
                front.plain = not add if whole and not empty else front.plain
                self.send_response_only(r.status, r.reason)
                for k, v in r.getheaders():
                    low = k.lower()
                    if low in GONE or add and low in ("content-encoding", "etag", "last-modified", "accept-ranges"):
                        continue
                    if low == "location":
                        v = itself.sub(at + under, v, count=1) if itself.match(v) else under + v if v.startswith("/") and not v.startswith("//") else v
                    elif low == "access-control-allow-origin" and (itself.match(v) or asker.match(v)):
                        v = at
                    elif low == "set-cookie":
                        v = re.sub(r"(?i);\s*domain=[^;]*", "", v)
                        v = re.sub(r"(?i);\s*path=[^;]*", "; Path=/", v) if under else v
                    self.send_header(k, v)
                known = size is not None and size.isdigit() and not add
                if known:
                    self.send_header("Content-Length", size)
                elif not empty:
                    self.send_header("Transfer-Encoding", "chunked")
                if add:
                    self.send_header("Cache-Control", "no-store")
                self.ours_only()
                self.end_headers()
                if empty:
                    return
                adder, unpack = Adder(front.tag(), bool(self.headers.get("Sec-Fetch-Dest"))) if add else None, zlib.decompressobj(47) if add and coding in ("gzip", "deflate") else None

                def out(data: bytes) -> None:
                    if data:
                        self.wfile.write(data if known else b"%x\r\n%s\r\n" % (len(data), data))
                while data := r.read1(1 << 16):  # as it comes, or nothing that is streamed would move
                    data = unpack.decompress(data) if unpack else data
                    out(adder.feed(data) if adder else data)
                if adder:
                    out(adder.feed(unpack.flush() if unpack else b"", last=True))
                if not known:
                    self.wfile.write(b"0\r\n\r\n")

            def join(self, host: str, port: int, tls: bool, path: str, head: list[tuple[str, str]]):
                """A WebSocket: what either side says goes to the other until one of them leaves."""
                self.close_connection = True
                here, there = self.connection, None
                try:
                    there = socket.create_connection((host, port), 10)
                    if tls:
                        there = trusting().wrap_socket(there, server_hostname="localhost")
                    lines = [f"GET {path} HTTP/1.1", *(f"{k}: {v}" for k, v in head), "Connection: Upgrade", "Upgrade: websocket", "", ""]
                    there.sendall("\r\n".join(lines).encode("latin-1", "replace"))
                except OSError:
                    if there:
                        there.close()
                    return self.say(502, "The product doesn't answer.")
                here.settimeout(None)
                there.settimeout(None)

                def pump(a, b) -> None:
                    try:
                        while data := a.recv(1 << 16):
                            b.sendall(data)
                    except OSError:
                        pass
                    for s in (a, b):
                        try:
                            s.shutdown(socket.SHUT_RDWR)
                        except OSError:
                            pass
                other = threading.Thread(target=pump, args=(here, there), daemon=True)
                other.start()
                pump(there, here)
                other.join(5)
                there.close()

        return Handler


def wait_for(front: Front, n: int, wait: float = 10) -> bool:
    """Until it shows a version after number n."""
    until = time.time() + wait
    while time.time() < until:
        if front.n > n and front.ready.is_set():
            return True
        time.sleep(0.02)
    return False
