"""Teammates lending their own agents to the session.

`agentos join <link>` on a teammate's computer offers the agents installed there. What that person asks for is then
done by their own agents, with their own login or API key. Where they lack an agent the host's is used, and where the
host lacks it too, another teammate's. Keys never travel: only the task, the project's files and the result do. Files
git ignores, like .env, don't travel either.

A phone can lend too: the phone app (see docs/) does the work itself through an API, without git or a shell. It gets the
files as they are and sends back the ones it changed.

If they agree, the finished result of what they asked for is also pushed to GitHub from their computer, as them.

The host never says what to execute, only which of the offered agents to ask and what. And what comes back is
treated like any agent's work: it is tested and reviewed on the host's side before it is merged.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import http.client
import json
import os
import re
import secrets
import ssl
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

from . import faults, files, system
from . import gitops as g
from .adapters import Result, Turn, run_agent
from .config import EFFORTS, Agent

AWAY = 40  # seconds without a sign of life before a teammate's computer counts as gone
WAIT = 15  # seconds a request for work is held open
LIMIT = 90_000_000  # bytes in one request. Cloudflare's tunnel allows 100 MB
OPEN_WAIT = 300  # seconds the teammate's side keeps trying to get back


# ---- moving a checkout ---------------------------------------------------------------------------

def _git(cwd: Path, *args: str, data: bytes | None = None, env: dict | None = None) -> bytes:
    p = g.patiently(lambda: subprocess.run(["git", "-C", str(cwd), *args], input=data, capture_output=True, env={**os.environ, **(env or {})}))
    if p.returncode:
        raise g.GitError(f"git {args[0]}: {p.stderr.decode('utf-8', 'replace').strip()[-500:]}")
    return p.stdout


ME = {f"GIT_{who}_{what}": val for who in ("AUTHOR", "COMMITTER") for what, val in (("NAME", "AgentOS"), ("EMAIL", "agentos@localhost"))}


def snapshot(wt: Path, parent: str = "") -> str:
    """Everything in a checkout that git doesn't ignore, and the files people attached, as a commit on no branch. Its own index stays as it is."""
    with tempfile.TemporaryDirectory(prefix="agentos-") as tmp:
        env = {**ME, "GIT_INDEX_FILE": str(Path(tmp) / "index")}
        _git(wt, "read-tree", "HEAD", env=env)
        _git(wt, "add", "-A", env=env)
        if attached := files.travelling(wt):
            _git(wt, "add", "-f", "--", *(f":(literal){p}" for p in attached), env=env)
        tree = _git(wt, "write-tree", env=env).decode().strip()
        return _git(wt, "commit-tree", tree, *(["-p", parent] if parent else []), "-m", "snapshot", env=env).decode().strip()


def pack(wt: Path, commit: str, known: str = "", thin: bool = True) -> str:
    revs = commit + (f"\n^{known}" if known else "") + "\n"
    data = _git(wt, "pack-objects", "--revs", "--stdout", "-q", *(["--thin"] if known and thin else []), data=revs.encode())
    if len(data) > LIMIT * 0.7:
        raise g.GitError(f"the project is too big to send ({len(data) // 1_000_000} MB)")
    return base64.b64encode(data).decode()


def unpack(wt: Path, data: str) -> None:
    """Take in what `pack` made. --strict refuses what a hostile sender could put in, like files inside .git."""
    _git(wt, "index-pack", "--stdin", "--fix-thin", "--strict", data=base64.b64decode(data, validate=True))


def files_of(wt: Path, commit: str) -> list[dict]:
    """A commit's files for a helper without git. Big ones are only named."""
    out, total = [], 0
    for line in _git(wt, "ls-tree", "-r", "-l", "-z", commit).decode("utf-8", "replace").split("\0")[:-1]:
        about, path = line.split("\t", 1)
        mode, kind, sha, size = about.split()
        size = int(size) if size.isdigit() else 0
        if kind != "blob" or mode == "120000":
            continue
        f = {"path": path, "size": size}
        if size <= 400_000 and total + size <= 12_000_000:
            total += size
            f["sha"] = sha
        out.append(f)
    wanted = [f["sha"] for f in out if "sha" in f]
    data, at, texts = _git(wt, "cat-file", "--batch", data="".join(f"{s}\n" for s in wanted).encode()), 0, []
    for _ in wanted:
        end = data.index(b"\n", at)
        size = int(data[at:end].split()[2])
        texts.append(base64.b64encode(data[end + 1:end + 1 + size]).decode())
        at = end + size + 2
    for f in out:
        if "sha" in f:
            del f["sha"]
            f["data"] = texts.pop(0)
    return out


def with_changes(wt: Path, base: str, changes: list) -> str:
    """`base` with the files a helper changed ({path, data}, or no data if deleted), as a commit. Git itself refuses
    paths that lead out of the project or into .git."""
    modes = {p: m.split()[0] for m, _, p in (x.partition("\t") for x in _git(wt, "ls-tree", "-r", "-z", base).decode("utf-8", "surrogateescape").split("\0") if x)}
    with tempfile.TemporaryDirectory(prefix="agentos-") as tmp:
        env = {**ME, "GIT_INDEX_FILE": str(Path(tmp) / "index")}
        _git(wt, "read-tree", base, env=env)
        for c in changes:
            path, data = str(c["path"]), c.get("data")
            if modes.get(path, "100644") not in ("100644", "100755"):
                raise g.GitError(f"{path} isn't a normal file")
            if data is None:
                _git(wt, "update-index", "--force-remove", "--", path, env=env)
            else:
                sha = _git(wt, "hash-object", "-w", "--stdin", data=base64.b64decode(data, validate=True)).decode().strip()
                _git(wt, "update-index", "--add", "--cacheinfo", f"{modes.get(path, '100644')},{sha},{path}", env=env)
        tree = _git(wt, "write-tree", env=env).decode().strip()
        return _git(wt, "commit-tree", tree, "-p", base, "-m", "snapshot", env=env).decode().strip()


def pair(x) -> tuple[float, int]:
    """What a session has used, in dollars and tokens, as the other computer says."""
    return (float(x[0]), int(x[1])) if isinstance(x, list) and len(x) == 2 and all(type(n) in (int, float) and 0 <= n < 1e15 for n in x) else (0.0, 0)


def bring_in(wt: Path, base: str, result: str) -> None:
    """Make a checkout that still looks like `base` look like `result`."""
    if not re.fullmatch(r"[0-9a-f]{40,64}", result):
        raise g.GitError("not a commit")
    gone, new = [], []
    parts = _git(wt, "diff", "--name-status", "--no-renames", "-z", base, result).decode("utf-8", "surrogateescape").split("\0")
    for status, path in zip(parts[::2], parts[1::2]):
        if path.startswith(files.PLACE + "/"):  # only sent along to be read
            continue
        (gone if status == "D" else new).append(path)
    for path in gone:
        (wt / path).unlink(missing_ok=True)
    if new:
        _git(wt, "checkout", result, "--pathspec-from-file=-", "--pathspec-file-nul",
             data="\0".join(f":(literal){p}" for p in new).encode("utf-8", "surrogateescape"))


# ---- the host's side -----------------------------------------------------------------------------

@dataclass
class Job:
    id: str
    ask: dict  # what is sent
    emitted: list = field(default_factory=list)
    done: dict | None = None
    cancelled: bool = False


@dataclass
class Helper:
    """One teammate's computer."""
    name: str
    agents: dict[str, Agent]
    more: set[str]  # those of `agents` that are only used when someone picks them
    author: dict | None = None  # who their commits are by
    pushes: str = ""  # the branch they agreed to push to
    plain: bool = False  # it has no git, so it gets plain files
    queue: list[Job] = field(default_factory=list)
    jobs: dict[str, Job] = field(default_factory=dict)
    seen: float = 0
    left: bool = False
    own: bool = False  # it's another of the host's own computers

    def here(self) -> bool:
        return not self.left and time.time() - self.seen < AWAY


class Helpers:
    """Who lends what. Called from the web server's threads and from the orchestrator's loop."""

    def __init__(self):
        self.lock = threading.Condition()
        self.all: dict[str, Helper] = {}  # by name, which is unique in a session

    def offer(self, name: str, d: dict, own: bool = False) -> None:
        """A teammate's computer joins, or comes back."""
        agents, more = {}, set()
        for a in (d.get("agents") or [])[:100]:
            if not (isinstance(a, dict) and re.fullmatch(r"[\w.-]{1,60}", str(a.get("name", "")))):
                raise ValueError("bad agent")
            clean = {k: " ".join(str(a.get(k, "")).split())[:n] for k, n in (("cli", 20), ("model", 80), ("effort", 20), ("good_at", 300))}
            parallel = a.get("max_parallel")
            takes = [e for e in EFFORTS if e in a["takes"]] if isinstance(a.get("takes"), list) else [*EFFORTS[:3]]  # an older AgentOS doesn't say, and knows these
            agents[a["name"]] = Agent(a["name"], [clean["cli"]], clean["model"], clean["effort"], good_at=clean["good_at"], lender=name, takes=takes,
                                      max_parallel=min(max(parallel, 1), 20) if type(parallel) is int else 1)
            if a.get("more"):
                more.add(a["name"])
        who = d.get("author") if isinstance(d.get("author"), dict) else {}
        author = {k: " ".join(re.sub(r"[<>\x00-\x1f]", " ", str(who.get(k) or "")).split())[:100] for k in ("name", "email")}
        with self.lock:
            if old := self.all.get(name):  # it was restarted, so it knows nothing of what it was doing
                self._drop(old)
            self.all[name] = Helper(name, agents, more, author if all(author.values()) else None, str(d.get("pushes") or ""), bool(d.get("plain")), seen=time.time(), own=own)

    def _drop(self, h: Helper) -> None:
        h.left = True
        for job in h.jobs.values():
            job.cancelled = True
        self.lock.notify_all()

    def leave(self, name: str) -> None:
        with self.lock:
            if h := self.all.get(name):
                self._drop(h)

    def next(self, name: str) -> dict | None:
        """The next thing to do, held open for a while if there is nothing."""
        with self.lock:
            h = self.all.get(name)
            if not h or h.left:
                return None
            h.seen = time.time()
            self.lock.wait_for(lambda: h.queue or h.left, WAIT)
            h.seen = time.time()
            while h.queue:
                job = h.queue.pop(0)
                if not job.cancelled:
                    return {"job": {"id": job.id, **job.ask}}
            return {"job": None}

    def report(self, name: str, d: dict) -> dict:
        """What an agent does while it works, and its result at the end."""
        with self.lock:
            h = self.all.get(name)
            job = h.jobs.get(str(d.get("job"))) if h else None
            if h:
                h.seen = time.time()
            if not job or job.cancelled:
                return {"cancel": True}
            for e in d.get("events") or []:
                kind, text = e
                if kind in ("text", "tool", "out", "warn", "session"):
                    job.emitted.append((kind, str(text)[:20_000]))
            if isinstance(d.get("result"), dict):
                job.done = d["result"]
            return {"cancel": False}

    def list(self) -> list[tuple[Helper, bool]]:
        """Everyone who lends, and whether their computer is connected."""
        with self.lock:
            return [(h, h.here()) for h in self.all.values()]

    def summary(self) -> dict[str, list[str]]:
        return {h.name: [a for a in h.agents if a not in h.more] for h, here in self.list() if here}

    async def _do(self, h: Helper, ask: dict, emit, timeout: float) -> dict:
        """Have a teammate's computer do something, and wait for what comes back."""
        job = Job(secrets.token_hex(8), ask)
        with self.lock:
            h.jobs[job.id] = job
            h.queue.append(job)
            self.lock.notify_all()
        until = time.time() + timeout
        try:
            while True:
                with self.lock:
                    new, job.emitted = job.emitted, []
                for kind, text in new:
                    emit(kind, text)
                if job.done is not None:
                    return job.done
                if not h.here():
                    return {"error": f"{h.name}'s computer disconnected", "kind": faults.AWAY}
                if time.time() > until:
                    return {"error": "no answer in time", "kind": faults.TIMEOUT}
                await asyncio.sleep(0.1)
        finally:
            with self.lock:
                job.cancelled = job.done is None
                h.jobs.pop(job.id, None)

    async def run(self, agent: Agent, turn: Turn, emit) -> Result:
        """Like `run_agent`, on the computer of whoever lends this agent."""
        h, cli = self.all.get(agent.lender), agent.cli[0]
        if not h or not h.here() or agent.name not in h.agents:
            return Result().fail(f"{agent.lender}'s computer isn't connected", cli, faults.AWAY)
        try:
            base = await asyncio.to_thread(snapshot, turn.cwd)
            files = await asyncio.to_thread(files_of if h.plain else pack, turn.cwd, base)
        except g.GitError as e:
            return Result().fail(str(e), cli, faults.CRASH)
        done = await self._do(h, {
            "agent": agent.name, "effort": agent.effort, "prompt": turn.prompt, "readonly": turn.readonly, "schema": turn.schema,
            "session": turn.session, "before": [*turn.before], "timeout": turn.timeout, "place": hashlib.sha256(str(turn.cwd).encode()).hexdigest()[:24],
            "commit": base, "files": files}, emit, turn.timeout + 120)
        return await asyncio.to_thread(self._result, done, turn, base, cli)

    async def push(self, name: str, root: Path, commit: str, branch: str) -> tuple[bool, str]:
        """Have a teammate push a finished commit with their own GitHub login. Returns (done, what happened)."""
        h = self.all.get(name)
        if not h or not h.here():
            return False, f"{name}'s computer isn't connected"
        if h.pushes != branch:
            return False, f"{name} hasn't agreed to pushing {branch} from their computer"
        known = g.git(root, "rev-parse", "-q", "--verify", f"refs/remotes/origin/{branch}", check=False).stdout.strip()
        try:
            files = await asyncio.to_thread(pack, root, commit, known, False)
        except g.GitError as e:
            return False, str(e)
        d = await self._do(h, {"push": branch, "commit": commit, "files": files}, lambda kind, text: None, 600)
        return bool(d.get("ok")), str(d.get("error") or "")[:1000]

    @staticmethod
    def _result(d: dict, turn: Turn, base: str, cli: str) -> Result:
        def number(key):
            return d[key] if type(d.get(key)) in (int, float) and d[key] >= 0 else 0
        r = Result(total=pair(d.get("total")), text=str(d.get("text") or ""), session=str(d["session"]) if d.get("session") else None, cost=number("cost"), tokens=int(number("tokens")))
        r.data = d.get("data") if isinstance(d.get("data"), dict) else None
        if d.get("files") and not turn.readonly:  # also when it failed: half the work is better than none
            try:
                if isinstance(d["files"], list):
                    result = with_changes(turn.cwd, base, d["files"])
                else:
                    unpack(turn.cwd, d["files"])
                    result = str(d.get("commit"))
                bring_in(turn.cwd, base, result)
            except (g.GitError, ValueError, OSError, KeyError, TypeError, AttributeError) as e:
                return r.fail(f"its files couldn't be used: {e}", cli, faults.CRASH)
        if not d.get("ok"):
            return r.fail(str(d.get("error") or "it failed")[:2000], cli, d["kind"] if d.get("kind") in faults.ADVICE else "")
        from .adapters import emptied, missing_keys
        if turn.schema:
            if missing_keys(r.data, turn.schema):
                return r.fail("reply was not the JSON asked for", cli, faults.REPLY)
            r.data = emptied(r.data, turn.schema)
        r.ok = True
        return r


# ---- the teammate's side -------------------------------------------------------------------------

class Refused(Exception):
    pass


class _Pinned(http.client.HTTPSConnection):
    """The host's own certificate isn't signed by anyone, but the link says which one it is."""
    pin = ""

    def connect(self):
        super().connect()
        got = hashlib.sha256(self.sock.getpeercert(True)).hexdigest()
        if not got.startswith(self.pin):
            self.close()
            raise Refused("this isn't the computer the link is for. Someone on the network may be listening in")


class Link:
    """A connection to the host, from the link they shared."""

    def __init__(self, link: str):
        m = re.fullmatch(r"(https?://[^/#\s]+)/?#([\w-]+(?:\.([0-9a-f]{32}))?)", link.strip())
        if not m:
            raise Refused("that isn't a link from AgentOS's Share button. Put it in quotes")
        self.base, self.token, pin = m[1], m[2], m[3]
        self.nearby = bool(pin)  # only works on the host's own network
        if not self.base.startswith("https://") and not re.match(r"http://(127\.0\.0\.1|localhost):", self.base):
            raise Refused("that link isn't encrypted")
        handlers = []
        if pin:
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            context.check_hostname, context.verify_mode = False, ssl.CERT_NONE  # _Pinned checks it instead
            conn = type("Conn", (_Pinned,), {"pin": pin})

            class Handler(urllib.request.HTTPSHandler):
                def https_open(self, req):
                    return self.do_open(conn, req, context=context)
            handlers = [Handler(), urllib.request.ProxyHandler({})]  # it's on this network
        self.opener = urllib.request.build_opener(*handlers)

    def post(self, path: str, body: dict, timeout: float = 60) -> dict:
        req = urllib.request.Request(self.base + path, json.dumps(body).encode(), {"X-Token": self.token, "User-Agent": "agentos"})
        try:
            with self.opener.open(req, timeout=timeout) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            with e:
                text = e.read(2000)
            if e.code not in (400, 403, 404, 409, 413):
                raise OSError(f"HTTP {e.code}") from None
            try:
                why = json.loads(text)["error"]
            except (ValueError, KeyError, TypeError):
                why = f"HTTP {e.code}"
            raise Refused("the host ended your access, or the link is old" if why == "bad token" else why) from None


class Lender:
    """Does the work the host asks for, with the agents on this computer."""

    def __init__(self, link: Link, agents: dict[str, Agent], more=(), author: dict | None = None, repo: str = "", branch: str = "", say=print):
        self.link, self.agents, self.more, self.author, self.say = link, agents, set(more), author, say
        self.repo, self.branch = repo, branch  # the only place we push to, because that's what our user agreed to
        self.home = system.cache_dir() / "lent" / hashlib.sha256(link.token.encode()).hexdigest()[:16]
        self.jobs: set[asyncio.Task] = set()
        self.places: dict[str, asyncio.Lock] = {}
        self.cost = 0.0

    async def _post(self, path: str, body: dict) -> dict:
        """Keeps trying through a bad connection, but not for ever."""
        until, pause = time.time() + OPEN_WAIT, 1
        while True:
            try:
                return await asyncio.to_thread(self.link.post, path, body)
            except (OSError, http.client.HTTPException, ValueError) as e:
                if time.time() > until:
                    raise Refused(f"the host can't be reached any more ({e}). If they share again, ask for the new link") from None
                if pause == 1:
                    self.say("Lost the connection to the host. Trying again...")
                await asyncio.sleep(pause)
                pause = min(pause * 2, 20)

    async def run(self) -> None:
        offer = {"agents": [{"name": n, "cli": a.resolve_cli(), "model": a.model, "effort": a.effort, "takes": a.levels(), "good_at": a.good_at, "max_parallel": a.max_parallel, "more": n in self.more}
                            for n, a in self.agents.items()], "author": self.author, "pushes": self.branch if self.repo else ""}
        await self._post("/api/lend/offer", offer)
        self.say("Connected. Keep this running while you work together. Ctrl-C to stop.")
        try:
            while True:
                d = await self._post("/api/lend/next", {})
                if "job" not in d:  # the host was away for so long that it forgot us
                    await self._post("/api/lend/offer", offer)
                elif d["job"]:
                    task = asyncio.create_task(self.work(d["job"]))
                    self.jobs.add(task)
                    task.add_done_callback(self.jobs.discard)
        finally:
            for task in self.jobs:
                task.cancel()
            await asyncio.gather(*self.jobs, return_exceptions=True)
            try:
                await asyncio.to_thread(self.link.post, "/api/lend/leave", {}, 5)
            except (OSError, Refused, http.client.HTTPException, ValueError):
                pass

    def _place(self, d: dict) -> Path:
        """Our own copy of the checkout, brought to the state the host sent. What git ignores stays, like installed packages."""
        place, commit = str(d["place"]), str(d["commit"])
        if not re.fullmatch(r"[0-9a-f]{24}", place) or not re.fullmatch(r"[0-9a-f]{40,64}", commit):
            raise g.GitError("bad request")
        wt = self.home / place
        if not (wt / ".git").exists():
            wt.mkdir(parents=True, exist_ok=True)
            _git(wt, "init", "-q")
        unpack(wt, d["files"])
        _git(wt, "reset", "-q", "--hard", commit)
        _git(wt, "clean", "-fdq")
        return wt

    def push(self, d: dict) -> dict:
        """Push to the one repository and branch our user agreed to, never by force."""
        commit = str(d["commit"])
        if not self.repo or d["push"] != self.branch or not re.fullmatch(r"[0-9a-f]{40,64}", commit):
            return {"ok": False, "error": "they haven't agreed to that push"}
        host, path = self.repo.split("/", 1)
        env = {"GIT_TERMINAL_PROMPT": "0", "GIT_SSH_COMMAND": os.environ.get("GIT_SSH_COMMAND", "ssh -o BatchMode=yes")}
        at = self.home / "push"
        at.mkdir(parents=True, exist_ok=True)
        _git(at, "init", "-q", "--bare")
        wrong = ""
        for url in (f"https://{host}/{path}.git", f"git@{host}:{path}.git"):  # whichever their login works with
            try:
                if _git(at, "ls-remote", url, f"refs/heads/{self.branch}", env=env).strip():
                    _git(at, "fetch", "-q", "--no-tags", url, f"+refs/heads/{self.branch}:refs/heads/theirs", env=env)
            except g.GitError as e:
                wrong = wrong or str(e)
                continue
            unpack(at, d["files"])
            _git(at, "push", "-q", url, f"{commit}:refs/heads/{self.branch}", env=env)
            self.say(f"Pushed {commit[:7]} to {self.repo} ({self.branch}) with your account.")
            return {"ok": True}
        return {"ok": False, "error": wrong}

    async def work(self, d: dict) -> None:
        async with self.places.setdefault(str(d.get("place", "push")), asyncio.Lock()):
            await self._work(d)

    async def _work(self, d: dict) -> None:
        events: list = []
        me = asyncio.current_task()
        stopped = False

        async def tell():
            nonlocal stopped
            since = said = time.time()
            while True:
                await asyncio.sleep(1)
                if time.time() - said > 300:  # a cloud computer that prints nothing for long is taken for idle and stopped
                    said = time.time()
                    self.say(f"{d.get('agent', 'push')}: still working ({(said - since) / 60:.0f} min)")
                new, events[:] = events[:], []
                if (await self._post("/api/lend/report", {"job": d["id"], "events": new}))["cancel"]:
                    stopped = True
                    turn.cancel()
                    return

        async def do() -> dict:
            if "push" in d:
                return await asyncio.to_thread(self.push, d)
            agent = self.agents.get(str(d["agent"]))
            if not agent:
                return {"ok": False, "kind": faults.MISSING, "error": "not one of the agents on offer"}
            agent = agent.at(d.get("effort"))
            wt = await asyncio.to_thread(self._place, d)
            self.say(f"{agent.name}: {'answering a question' if d['readonly'] else 'working'}")
            # Always guarded, whatever the host uses for their own agents: this isn't their computer.
            r = await run_agent(agent, Turn(str(d["prompt"]), wt, bool(d["readonly"]), d.get("schema"), d.get("session"), "guarded",
                                            min(float(d["timeout"]), 6 * 3600), pair(d.get("before"))), lambda kind, text: events.append([kind, text]))
            self.cost += r.cost
            out = {"ok": r.ok, "text": r.text, "data": r.data, "session": r.session, "cost": r.cost, "tokens": r.tokens, "total": [*r.total], "error": r.error, "kind": r.kind}
            if not d["readonly"]:
                out["commit"] = await asyncio.to_thread(snapshot, wt, str(d["commit"]))
                out["files"] = await asyncio.to_thread(pack, wt, out["commit"], str(d["commit"]))
            self.say(f"{agent.name}: {'done' if r.ok else 'stopped: ' + r.fault.advice}")
            return out

        turn, teller = asyncio.create_task(do()), asyncio.create_task(tell())
        try:
            try:
                result = await turn
            except asyncio.CancelledError:
                if stopped and not me.cancelling():
                    return
                raise
            except (g.GitError, OSError, ValueError, KeyError, TypeError) as e:
                result = {"ok": False, "kind": faults.CRASH, "error": f"{type(e).__name__}: {e}"}
            teller.cancel()
            await self._post("/api/lend/report", {"job": d["id"], "events": events, "result": result})
        except Refused:
            pass  # the main loop hears the same
        finally:
            turn.cancel()
            teller.cancel()
            await asyncio.gather(turn, teller, return_exceptions=True)
