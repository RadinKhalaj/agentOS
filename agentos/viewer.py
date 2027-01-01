"""A browser nobody sees, to look at a page like a visitor would: a picture of it, the errors in it, and what it needs from the internet.

It's the Chrome or Edge that is on this computer, with an empty profile, driven over its DevTools connection.
"""
from __future__ import annotations

import base64
import http.client
import json
import os
import queue
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import zlib
from pathlib import Path
from urllib.parse import urlsplit

from . import system

START, ANSWER, LOAD, SETTLE = 60, 30, 60, 6  # seconds: until it runs, for one command, for a page, and for what a page still does after loading
LATE = f"nothing comes within {LOAD} seconds"
QUIET = 0.6  # without any request going on, a page counts as finished
DESK, PHONE = (1500, 1000), (390, 844)
HOME = ("localhost", "127.0.0.1", "::1", "0.0.0.0")
WHY = {"net::ERR_ABORTED": "the browser gets nothing it could show, or a download", "net::ERR_CONNECTION_REFUSED": "nothing answers there any more", "net::ERR_EMPTY_RESPONSE": "the answer is empty",
       "net::ERR_TOO_MANY_REDIRECTS": "it sends the browser round in circles", "net::ERR_INTERNET_DISCONNECTED": "it goes to a page on the internet", "net::ERR_SSL_PROTOCOL_ERROR": "it goes to https, which nothing there speaks"}


class NoPicture(Exception):
    """The message says why."""


class Late(NoPicture):
    """It didn't answer in time."""


class _Socket:
    """Just enough of a WebSocket to talk to a browser on this computer."""

    def __init__(self, port: int, path: str):
        self.sock = socket.create_connection(("127.0.0.1", port), ANSWER)
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall(f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n".encode())
        self.file = self.sock.makefile("rb")
        if b" 101 " not in self.file.readline():
            raise NoPicture("the browser doesn't let itself be driven")
        while self.file.readline().strip():
            pass
        self.sock.settimeout(None)
        self.heard: queue.Queue = queue.Queue()
        threading.Thread(target=self._listen, daemon=True).start()

    def _frame(self, op: int, data: bytes) -> None:
        n, mask = len(data), os.urandom(4)
        size = bytes([0x80 | n]) if n < 126 else b"\xfe" + n.to_bytes(2, "big") if n < 65536 else b"\xff" + n.to_bytes(8, "big")
        self.sock.sendall(bytes([0x80 | op]) + size + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

    def _read(self, n: int) -> bytes:
        data = self.file.read(n)
        if len(data) < n:
            raise ConnectionError
        return data

    def _listen(self) -> None:
        whole = b""
        try:
            while True:
                first, size = self._read(2)
                size &= 127
                if size > 125:
                    size = int.from_bytes(self._read(2 if size == 126 else 8), "big")
                data, op = self._read(size), first & 15
                if op == 8:
                    raise ConnectionError
                if op == 9:
                    self._frame(10, data)
                elif op != 10:
                    whole += data
                    if first & 128:
                        self.heard.put(json.loads(whole))
                        whole = b""
        except (OSError, ValueError):
            self.heard.put(None)

    def send(self, message: dict) -> None:
        self._frame(1, json.dumps(message).encode())

    def next(self, wait: float) -> dict | None:
        """What it says next, or None if that takes too long."""
        try:
            said = self.heard.get(timeout=max(wait, 0))
        except queue.Empty:
            return None
        if said is None:
            self.heard.put(None)
            raise NoPicture("the browser stopped")
        return said

    def close(self) -> None:
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.sock.close()


class Viewer:
    """Blocks while it works, so it belongs in a thread. Closing it from another one ends whatever it is doing."""

    def __init__(self, exe: str, *flags: str, notes: Path | None = None):
        self.exe, self.flags, self.notes = exe, flags, notes
        self.home = tempfile.mkdtemp(prefix="agentos-viewer-")
        self.line = self.proc = self.group = None
        self.n, self.closed = 0, False
        self.frame = None  # gets each picture while the page is being recorded
        self.seen = self._nothing()

    @staticmethod
    def _nothing() -> dict:
        return {"open": {}, "hosts": [], "errors": [], "status": 0, "loaded": False, "alone": False}

    def start(self) -> None:
        try:
            self.proc = subprocess.Popen(
                [self.exe, "--headless=new", "--remote-debugging-port=0", f"--user-data-dir={self.home}", f"--window-size={DESK[0]},{DESK[1]}", "--hide-scrollbars", "--mute-audio", "--no-first-run",
                 "--no-default-browser-check", "--disable-extensions", "--disable-sync", "--disable-background-networking", "--disable-component-update", "--disable-default-apps",
                 "--use-mock-keychain", "--password-store=basic",  # else a Mac or Linux may ask the user for a password, and no page opens until then
                 "--disable-backgrounding-occluded-windows", "--disable-renderer-backgrounding",
                 *self.flags, *os.environ.get("AGENTOS_BROWSER_FLAGS", "").split(), "about:blank"],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **system.Group.SPAWN)
            self.group = system.Group(self.proc.pid, self.notes)
            if self.closed:  # meanwhile
                raise NoPicture("the browser stopped")
            port = self._port()
            self.line = _Socket(port, self._tab(port))
            for domain in ("Page", "Runtime", "Network"):
                self.ask(f"{domain}.enable", START)
            self.ask("Network.setCacheDisabled", cacheDisabled=True)
        except (OSError, http.client.HTTPException, ValueError, KeyError) as e:
            self.close()
            raise NoPicture(f"the browser couldn't be started: {e}") from None
        except NoPicture:
            self.close()
            raise

    def _port(self) -> int:
        until = time.time() + START
        while time.time() < until and self.proc.poll() is None:
            try:
                return int(system.read(Path(self.home, "DevToolsActivePort")).split()[0])
            except (OSError, ValueError, IndexError):
                time.sleep(0.05)
        raise NoPicture("the browser didn't start" if self.proc.poll() is None else "the browser ended right away")

    def _tab(self, port: int) -> str:
        """The address of the empty page it starts with."""
        for _ in range(50):
            line = http.client.HTTPConnection("127.0.0.1", port, timeout=ANSWER)
            try:
                line.request("GET", "/json/list")
                pages = [t for t in json.loads(line.getresponse().read()) if t.get("type") == "page"]
            finally:
                line.close()
            if pages:
                return urlsplit(pages[0]["webSocketDebuggerUrl"]).path
            time.sleep(0.1)
        raise NoPicture("the browser has no page")

    def ask(self, method: str, wait: float = ANSWER, **params) -> dict:
        n, until = self._say(method, **params), time.time() + wait
        while said := self.line.next(until - time.time()):
            if said.get("id") == n:
                if "error" in said:
                    raise NoPicture(f"the browser says: {said['error'].get('message')}")
                return said.get("result") or {}
            self._note(said)
        raise Late(f"the browser doesn't answer ({method})")

    def _say(self, method: str, **params) -> int:
        self.n += 1
        self.line.send({"id": self.n, "method": method, "params": params})
        return self.n

    def _note(self, said: dict) -> None:
        """Something happened on the page."""
        kind, p, seen = said.get("method", ""), said.get("params") or {}, self.seen
        if kind == "Network.requestWillBeSent":
            url = urlsplit(p["request"]["url"])
            if url.scheme in ("http", "https", "ws", "wss"):
                seen["open"][p["requestId"]] = p["request"]
                if url.hostname not in HOME and url.hostname not in seen["hosts"]:
                    seen["hosts"].append(url.hostname)
        elif kind in ("Network.loadingFinished", "Network.loadingFailed"):
            was = seen["open"].pop(p["requestId"], None)
            if was and kind.endswith("Failed") and not p.get("canceled") and not seen["alone"] and (host := urlsplit(was["url"]).hostname) not in HOME:
                seen["errors"].append(f"{host} can't be reached")
        elif kind == "Network.responseReceived":
            url, status = urlsplit(p["response"]["url"]), p["response"]["status"]
            if p.get("type") == "Document" and not seen["status"]:
                seen["status"] = status
            elif status >= 400 and url.hostname in HOME and url.path != "/favicon.ico":
                seen["errors"].append(f"{url.path[:120]} answers with HTTP {status}")
        elif kind == "Runtime.exceptionThrown":
            d = p["exceptionDetails"]
            seen["errors"].append(((d.get("exception") or {}).get("description") or d.get("text") or "an error in a script").split("\n")[0][:300])
        elif kind == "Page.loadEventFired":
            seen["loaded"] = True
        elif kind == "Page.javascriptDialogOpening":  # nobody is there to close it
            self._say("Page.handleJavaScriptDialog", accept=True)
            seen["errors"].append(f"it opens a message box: {str(p.get('message'))[:120]}")
        elif kind == "Page.screencastFrame":
            self._say("Page.screencastFrameAck", sessionId=p["sessionId"])
            if self.frame:
                self.frame(p["data"])
        elif kind == "Fetch.requestPaused":
            if urlsplit(p["request"]["url"]).hostname in (*HOME, None):
                self._say("Fetch.continueRequest", requestId=p["requestId"])
            else:
                self._say("Fetch.failRequest", requestId=p["requestId"], errorReason="InternetDisconnected")

    def look(self, url: str, size: tuple[int, int] = DESK, alone: bool = False) -> dict:
        """Open a page. `alone` is without internet: it only gets what this computer serves. If it can't be opened, `why` says why."""
        self.ask("Page.navigate", url="about:blank")
        phone = size == PHONE
        self.ask("Emulation.setDeviceMetricsOverride", width=size[0], height=size[1], deviceScaleFactor=2 if phone else 1, mobile=phone)
        self.ask("Fetch.enable") if alone else self.ask("Fetch.disable")
        self.seen = {**self._nothing(), "alone": alone}
        began = time.time()
        try:  # it answers once something of the page has come
            why = self.ask("Page.navigate", LOAD, url=url).get("errorText")
        except Late:
            why = LATE
        if why:
            return {"why": why, "png": b"", "title": "", "wide": 0, "fits": False, "blank": True, "seconds": round(time.time() - began, 1), "status": self.seen["status"], "errors": list(dict.fromkeys(self.seen["errors"])),
                    "hosts": self.seen["hosts"], "loaded": False}
        self._until(lambda: self.seen["loaded"], LOAD)
        took, still = time.time() - began, time.time()

        def finished() -> bool:
            nonlocal still
            if self.seen["open"]:
                still = time.time()
            return time.time() - still > QUIET
        self._until(finished, SETTLE)  # some never are, because they keep a connection open
        says = ("(() => { const all = document.documentElement, cut = [all, document.body].some((e) => e && /hidden|clip/.test(getComputedStyle(e).overflowX)); "  # then what sticks out is meant to
                "return {title: document.title, wide: cut ? 0 : all.scrollWidth, fits: !!document.querySelector('meta[name=viewport]')}; })()")
        page = self.ask("Runtime.evaluate", expression=says, returnByValue=True).get("result", {}).get("value") or {}
        png = base64.b64decode(self.ask("Page.captureScreenshot", format="png")["data"])
        return {"why": "", "png": png, "title": str(page.get("title") or ""), "wide": max(int(page.get("wide") or 0) - size[0], 0), "fits": bool(page.get("fits")), "blank": blank(png), "seconds": round(took, 1),
                "status": self.seen["status"], "errors": list(dict.fromkeys(self.seen["errors"])), "hosts": self.seen["hosts"], "loaded": self.seen["loaded"]}

    def _until(self, done, wait: float) -> None:
        until = time.time() + wait
        while not done() and time.time() < until:
            if said := self.line.next(min(0.1, until - time.time())):
                self._note(said)

    def close(self) -> None:
        self.closed = True
        if self.line:
            self.line.close()
        if self.group:
            self.group.end()
            try:
                self.proc.wait(5)
            except subprocess.TimeoutExpired:
                pass
        for _ in range(20):  # Windows lets go of its files a little later
            shutil.rmtree(self.home, ignore_errors=True)
            if not os.path.exists(self.home):
                break
            time.sleep(0.1)


def blank(png: bytes) -> bool:
    """Is there nothing to see? That is when every row of the picture has only one colour."""
    at, data, width, bpp = 8, b"", 0, 4
    while at + 8 <= len(png):
        size, kind = int.from_bytes(png[at:at + 4], "big"), png[at + 4:at + 8]
        part = png[at + 8:at + 8 + size]
        if kind == b"IHDR":
            width, bpp = int.from_bytes(part[:4], "big"), {2: 3, 6: 4, 0: 1, 4: 2}.get(part[9], 0)
            if part[8] != 8 or not bpp or part[12]:
                return False  # not the kind a browser makes
        elif kind == b"IDAT":
            data += part
        at += size + 12
    rows, long = zlib.decompress(data), width * bpp
    if not long:
        return False
    nothing = bytes(long - bpp)
    for start in range(0, len(rows) - long, long + 1):
        row = rows[start + 1:start + 1 + long]
        if row != row[:bpp] * width if rows[start] == 0 else row[bpp:] != nothing:  # how a row of one colour looks, not compared or compared with what is next to it
            return False
    return True
