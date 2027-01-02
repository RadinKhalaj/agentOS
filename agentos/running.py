"""Getting the product to run, so that it can be looked at: a folder with pages, or one command that serves them.

The command gets a port of its own in the variable PORT, so that several versions can run next to each other. In the project's settings or the plan it
says what the command is. For a project nobody has said anything about, we can only guess, and a guess runs once the host has agreed to it.

Some products need one certain port, because logging in with another service only comes back to an address that was registered there. Then the command names
it. Only the product in the window gets that one: what runs next to it is given others. And while the demo is shown at the same address, the window makes room.
"""
from __future__ import annotations

import asyncio
import http.client
import json
import re
import secrets
import shutil
import socket
import ssl
import threading
import time
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from . import system
from .adapters import _screen, _spawn, secrets as keys_in

WAIT = 120  # seconds until something has to answer
STRAY = 6  # seconds before a port counts that we neither gave nor know from the command, and until we stop waiting for something better than what answers
SURE = 1  # seconds that are enough if there is a page at a port that it says it's running at
ROOM = 30  # seconds for the demo to take its place, or for what is there to leave it
BLOCK = 10  # ports for one product: PORT, and the ones after it if it has several servers
FIRST, LAST = 31000, 32700  # where those are. Nothing else usually is there
PLACES = ("", "public", "site", "web", "www", "static", "frontend", "client", "app", "src", "dist", "build", "out", "docs")
RAW = re.compile(r"""<script[^>]+src=["']?[^"'\s>]+\.(?:tsx?|jsx|vue|svelte)\b|%PUBLIC_URL%|<app-root>|\{%""", re.I)  # a page that needs a build or a server first
COLOURS = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")
ADDRESS = re.compile(r"(https?)://(?:localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1?\]):(\d{2,5})")
# "Local: http://localhost:5173/", "Running on http://127.0.0.1:5000". Other addresses that are printed can be anyone's.
OWN = re.compile(r"(?i)\b(?:local(?: url)?|loopback|(?:running|listening|serving|start(?:ed|ing))\b[\w ]{0,30}?\b(?:on|at))[ \t]*:?[ \t]+" + ADDRESS.pattern)
ENV = {"BROWSER": "none", "PYTHONUNBUFFERED": "1"}  # don't open one, and say at once where it is
# In a container, many servers only listen to the container itself. This passes on what comes from outside, as soon as something listens at a port.
PASS_ON = ("""if command -v node > /dev/null; then node -e 'const net=require("net"),ip=Object.values(require("os").networkInterfaces()).flat().find(a=>a.family==="IPv4"&&!a.internal)?.address;"""
           """for(const p of process.argv.slice(1).map(Number)){let on=0;setInterval(()=>{for(const h of on?[]:["127.0.0.1","::1"]){const c=net.connect(p,h,()=>{c.destroy();if(on)return;on=1;"""
           """net.createServer(a=>{const b=net.connect(p,h);a.pipe(b).pipe(a);a.on("error",()=>b.destroy());b.on("error",()=>a.destroy())}).on("error",()=>{}).listen(p,ip)}).on("error",()=>{})}},300)}'""")
WEB = re.compile(r"\b(vite|astro|webpack|parcel|ng serve|vue-cli-service serve)\b")  # these want to be told the port
# Where a command says at which port it listens. An address with a scheme is one that it connects to, and DB_PORT is somebody else's.
NAMED = re.compile(r"""(?ix) (?: (?<![\w.-]) (?: --? (?!OTHER) [\w.-]*port[ =] | (?!OTHER) \w*port= ) | (?<![\w-]) -[pl][ =]? | (?<![\w/@.\]-]) (?:localhost|[\d.]{7,15}|\[[\d:]+\]|\*)? :
                         | \b(?:http\.server|runserver)\s+ | \.(?:[cm]?[jt]sx?|py|rb|php|sh)["']?\s+ ) ["']? (?P<port>\d{4,5}) (?![\w.])
                   """.replace("OTHER", r"[\w.-]*(?:db|database|pg|postgres|sql|redis|mongo|mail|smtp|cache|proxy|broker)[\w.-]*port"))
IN_USE = re.compile(r"(?i)^(?!.*\b(?:instead|trying)\b).*(?:EADDRINUSE|address already in use|port(?: \d+)? (?:is|was) already in use|port \d+ is in use by|only one usage of each socket address)")
WHICH = re.compile(r"(?i)\bport\D{0,3}(\d{2,5})\b|:(\d{4,5})\b|, (\d{4,5})\)")

_given: set[int] = set()
_at: dict[int, Running] = {}  # other ports at which something of ours is
_starting: set[Running] = set()  # those we don't know that of yet
_needed: dict[int, bool] = {}  # ports for the demo, and whether it stays there for long
_lock = threading.Lock()


# ---- what there is to run ------------------------------------------------------------------------

def site(folder: Path) -> str | None:
    """Where the first page is, if the files are all it takes: no server, and nothing to build. None if there is no such page."""
    for place in PLACES:
        page = folder / place / "index.html"
        try:
            if page.is_file() and not RAW.search(system.read(page)[:200_000]):
                return place
        except (OSError, ValueError):
            pass
    return None


def guess(folder: Path) -> dict | None:
    """{setup, start} of a project with one of the usual layouts."""
    for place in ("", "frontend", "client", "web", "app"):
        at, go = folder / place, f"cd {place} && " if place else ""
        try:
            scripts = json.loads(system.read(at / "package.json")).get("scripts") or {}
        except (OSError, ValueError, AttributeError):
            continue
        name = next((n for n in ("dev", "start", "serve") if isinstance(scripts.get(n), str) and scripts[n].strip()), "")
        if not name:
            continue
        tool = next((t for f, t in (("pnpm-lock.yaml", "pnpm"), ("yarn.lock", "yarn"), ("bun.lock", "bun"), ("bun.lockb", "bun")) if (at / f).is_file()), "npm")
        alone = WEB.search(scripts[name]) and not re.search(r"&|;|\||concurrently|run-p|npm-run-all", scripts[name])
        return {"setup": f"{go}{tool} install", "start": f"{go}{tool} run {name}" + ((" -- " if tool == "npm" else " ") + "--port $PORT" if alone else "")}
    python = "python" if shutil.which("python") or system.WINDOWS else "python3"
    setup = f"{python} -m pip install -r requirements.txt" if (folder / "requirements.txt").is_file() else ""
    if (folder / "manage.py").is_file():
        return {"setup": setup, "start": f"{python} manage.py runserver $PORT"}
    for name in ("main.py", "app.py", "server.py", "api.py", "app/main.py", "src/main.py", "backend/main.py"):
        try:
            text = system.read(folder / name)
        except (OSError, ValueError):
            continue
        module = name.removesuffix(".py").replace("/", ".")
        if m := re.search(r"^(\w+)\s*=\s*FastAPI\(", text, re.M):
            return {"setup": setup, "start": f"{python} -m uvicorn {module}:{m[1]} --port $PORT"}
        if re.search(r"=\s*Flask\(", text):
            return {"setup": setup, "start": f"{python} -m flask --app {module} run --port $PORT"}
        if re.search(r"^\s*(import|from) streamlit\b", text, re.M):
            return {"setup": setup, "start": f"{python} -m streamlit run {name} --server.port $PORT --server.headless true"}
        if re.search(r"^\s*(import|from) gradio\b", text, re.M):
            return {"setup": setup, "start": f"GRADIO_SERVER_PORT=$PORT {python} {name}"}
    return None


# ---- ports ---------------------------------------------------------------------------------------

def unused(port: int) -> bool:
    """Is it free on every address of this computer?"""
    for family, host in ((socket.AF_INET, "0.0.0.0"), (socket.AF_INET6, "::")):
        try:
            with socket.socket(family, socket.SOCK_STREAM) as s:
                if system.WINDOWS:
                    s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                if family == socket.AF_INET6:
                    s.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
                s.bind((host, port))
        except OSError:
            if family == socket.AF_INET:
                return False
            try:  # without IPv6 there is nothing to be in the way
                with socket.socket(family, socket.SOCK_STREAM) as s:
                    s.bind((host, 0))
                return False
            except OSError:
                pass
    return True


def take_ports() -> int:
    """The first of ten in a row that nobody uses. Give them back when you're done."""
    steps = (LAST - FIRST) // BLOCK
    start = secrets.randbelow(steps)
    with _lock:
        for i in range(steps):
            port = FIRST + (start + i) % steps * BLOCK
            if port not in _given and all(unused(p) for p in range(port, port + BLOCK)):
                _given.add(port)
                return port
    raise OSError("no free ports")


def give_back(port: int) -> None:
    with _lock:
        _given.discard(port)


def need(port: int, lasts: bool = False) -> bool:
    """The demo is shown at exactly this port. What the window has there makes room until `unneed`. No if the demo is there already."""
    with _lock:
        if port in _needed:
            return False
        _needed[port] = lasts
        return True


def unneed(port: int) -> None:
    with _lock:
        _needed.pop(port, None)


def needed() -> dict[int, bool]:
    with _lock:
        return dict(_needed)


def ours(port: int) -> bool:
    """Is that a version of the product which the window or a check has started? Or may it be one that is just starting?"""
    with _lock:
        return port in _at or len(_starting) > 0


def moved(cmd: str, last: int) -> str:
    """The same command, with ports from `last` on downwards instead of those it names. The first ones belong to what takes its port from PORT."""
    new: dict[str, int] = {}
    return NAMED.sub(lambda m: m[0][:-len(m["port"])] + str(last - new.setdefault(m["port"], len(new))), cmd)


def listening(port: int, wait: float = 1) -> str:
    """Where something listens at this port: many servers only do on one of the two addresses that "localhost" stands for."""
    for host in ("127.0.0.1", "::1"):
        try:
            socket.create_connection((host, port), wait).close()
            return host
        except OSError:
            pass
    return ""


def trusting() -> ssl.SSLContext:
    """For something on this computer, with a certificate it made itself."""
    anyone = ssl.create_default_context()
    anyone.check_hostname, anyone.verify_mode = False, ssl.CERT_NONE
    return anyone


def line(host: str, port: int, tls: bool, wait: float | None) -> http.client.HTTPConnection:
    return http.client.HTTPSConnection(host, port, timeout=wait, context=trusting()) if tls else http.client.HTTPConnection(host, port, timeout=wait)


def visit(host: str, port: int, tls: bool = False, path: str = "/", wait: float = 60) -> tuple[int, bool]:
    """(HTTP status or 0, whether it's a web page) of what is served there."""
    for _ in range(5):
        c = line(host, port, tls, wait)
        try:
            c.request("GET", path, headers={"Host": f"localhost:{port}", "Accept": "text/html,*/*;q=0.8"})
            r = c.getresponse()
            text, to = r.getheader("Content-Type", "").lower(), r.getheader("Location", "")
            r.read(1 << 20)
        except (OSError, http.client.HTTPException, ValueError):
            return 0, False
        finally:
            c.close()
        if r.status not in (301, 302, 303, 307, 308) or not to:
            return r.status, "text/html" in text
        at = urlsplit(urljoin(f"http://localhost:{port}{path}", to))
        if at.hostname not in ("localhost", "127.0.0.1", "::1") or (at.port or 80) != port:
            return r.status, True  # to a login somewhere else, for example
        path = (at.path or "/") + (f"?{at.query}" if at.query else "")
    return 0, False


# ---- a command that serves it --------------------------------------------------------------------

class Running:
    """One command, from its start to its end. Everything it has started ends with it."""

    def __init__(self, cmd: str, wt: Path, box=None, notes: Path | None = None, apart: bool = False):
        self.cmd, self.wt, self.box, self.notes = cmd, wt, box if box and box.exe else None, notes
        self.apart = apart or bool(self.box)  # not at the ports the command names, but at others. A container only has those it was given
        self.named: list[int] = []
        self.taken: set[int] = set()  # those that something else had before this was started
        self.port, self.out, self.job, self.name = 0, [], None, ""
        self.at: tuple[str, int, bool] | None = None  # (host, port, https)
        self.more: set[int] = set()  # ports outside of those it was given at which its other servers are
        self.pages: dict[int, float] = {}  # since when there is a page at a port that it says it's running at
        self.watch: asyncio.Task | None = None
        self.hide = keys_in(wt, {})
        self.began = self.first = 0.0

    def _keep(self, line: str) -> None:
        self.out.append(COLOURS.sub("", line))
        del self.out[:-300]

    def said(self) -> str:
        """The end of what it printed."""
        text = _screen("\n".join(self.out))
        for s in self.hide:
            text = text.replace(s, "[hidden]")
        return text

    def printed(self, own: bool = False) -> list[tuple[int, bool]]:
        """(port, https) of the addresses on this computer that it mentions, or only of those it says it's running at. A container only has the ports it was given: at any other one there
        is something else."""
        its = range(self.port, self.port + BLOCK) if self.box else range(1, 65536)
        return list(dict.fromkeys((int(m[2]), m[1].lower() == "https") for m in (OWN if own else ADDRESS).finditer("\n".join(self.out)) if int(m[2]) in its))

    def blocked(self) -> tuple[str, bool]:
        """(What is in the way, whether that is something of ours) if it doesn't come up because a port that it wants is in use."""
        said = [x for x in self.out if IN_USE.search(x)]
        if not said:
            return "", False
        port = next(iter([*(int("".join(m.groups(""))) for m in map(WHICH.search, said) if m), *self.named, *(p for p, _ in self.printed())]), 0)
        who = "the demo" if port in needed() else "another version of it" if ours(port) else ""
        return f"{who or 'something else on this computer'} already uses " + (f"port {port}" if port else "the port it wants"), bool(who)

    @property
    def over(self) -> bool:
        return self.job is None or self.job.done()

    @property
    def address(self) -> str:
        """What it takes its own address for."""
        return f"http{'s' * self.at[2]}://localhost:{self.at[1]}" if self.at else ""

    async def start(self, wait: float = WAIT) -> bool:
        """Until it can be looked at, or it's clear that it can't."""
        until = time.time() + ROOM
        while time.time() < until and not await asyncio.to_thread(lambda: all(listening(p, 0.3) for p in needed())):
            await asyncio.sleep(0.1)  # the demo takes its place first
        try:
            return await self._start(wait)
        except asyncio.CancelledError:
            await asyncio.shield(self.stop())
            raise
        finally:
            with _lock:
                _starting.discard(self)

    async def _start(self, wait: float) -> bool:
        self.port = take_ports()
        with _lock:
            _starting.add(self)
        if self.apart:
            self.cmd = moved(self.cmd, self.port + BLOCK - 1)
        self.named = list(dict.fromkeys(int(m["port"]) for m in NAMED.finditer(self.cmd)))
        self.taken = await asyncio.to_thread(lambda: {p for p in self.named if listening(p, 0.3)})
        env = {**ENV, "PORT": str(self.port)}
        if self.box:
            self.name = f"agentos-{self.box.run_id}-{secrets.token_hex(4)}"
            ports = range(self.port, self.port + BLOCK)
            argv = self.box.argv(f"{PASS_ON} {' '.join(map(str, ports))} & fi\n{self.cmd}", self.wt, self.name, {**env, "HOST": "0.0.0.0"}, ports)
        else:
            argv = [*system.shell(), f"( {self.cmd}\n) 2>&1"]
        self.began = time.time()
        self.job = asyncio.create_task(_spawn(argv, self.wt, None, self._keep, 30 * 86400, env, self.notes))
        while not self.job.done() and time.time() - self.began < wait:
            if at := await asyncio.to_thread(self._find):
                self.at = at
                with _lock:
                    _at.update(dict.fromkeys(self.holds(), self))
                self.watch = asyncio.create_task(self._rest())
                return True
            if time.time() - self.began > 3 * STRAY and self.blocked()[0]:  # some wait for a change then, instead of ending
                break
            await asyncio.sleep(0.15)
        if self.job.done() and (e := self.job.exception()):
            self._keep(f"it can't be started: {e}")
        return False

    def _find(self) -> tuple[str, int, bool] | None:
        """Where it can be seen, once that is clear. What shows a page counts more than what only answers, like an API."""
        now, best, others, its = time.time(), None, self._others(), [(self.port, False), *((p, False) for p in self.named)]
        late = now - self.began > STRAY or bool(self.first)
        for port, tls in dict.fromkeys([*its, *self.printed(own=not late)]):
            if port in others or not (host := listening(port)):
                continue
            status, page = visit(host, port, tls)
            if not status:
                continue
            good = (page + 1) * (status < 400) * 2 + page
            if not late and (port, tls) not in its and (good < 5 or now - self.pages.setdefault(port, now) < SURE):
                continue  # something better may be just about to come up
            if best is None or good > best[0]:
                best = good, (host, port, tls)
        if best:
            self.first = self.first or now
            if best[0] == 5 or time.time() - self.first > STRAY:
                return best[1]
        return None

    def _others(self) -> set[int]:
        """Ports at which there is something else. What answers there isn't this."""
        with _lock:
            return {*self.taken, *_needed, *(p for p, run in _at.items() if run is not self)}

    def near(self) -> tuple[int, ...]:
        """Where else parts of it can be. They may come up later than the page, and say then where they are."""
        its = {*range(self.port, self.port + BLOCK), *self.named, *(p for p, _ in self.printed())}
        return tuple(sorted(its - {self.at[1]} - self._others())) if self.at else ()

    async def _rest(self) -> None:
        """Find out which of those ports are taken by it and not only mentioned, so that nobody thinks that somebody else is there."""
        wait = 0.2
        while True:
            maybe = [p for p in self.near() if p not in self.more and not self.port <= p < self.port + BLOCK]
            there = await asyncio.gather(*(asyncio.to_thread(listening, p, 0.3) for p in maybe))
            with _lock:
                if not _starting - {self}:  # else it may be one of those that is there now
                    self.more |= {p for p, host in zip(maybe, there) if host and _at.get(p, self) is self}
                    _at.update(dict.fromkeys(self.holds(), self))
            await asyncio.sleep(wait)
            wait = min(wait * 2, 10)

    def holds(self) -> set[int]:
        """Ports it has that it wasn't given."""
        return {p for p in (self.at[1], *self.more) if not self.port <= p < self.port + BLOCK} if self.at else set()

    async def stop(self) -> None:
        if self.watch:
            self.watch.cancel()
            await asyncio.gather(self.watch, return_exceptions=True)
            self.watch = None
        if self.job:
            self.job.cancel()
            await asyncio.gather(self.job, return_exceptions=True)
            if self.name:  # stopping the client doesn't stop the container
                await asyncio.to_thread(self.box._quietly, "rm", "-f", self.name)
        give_back(self.port)
        with _lock:
            for p in [p for p, run in _at.items() if run is self]:
                del _at[p]
        self.port, self.at = 0, None
