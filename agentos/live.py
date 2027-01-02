"""The product itself, next to the team that builds it: the newest version is always running, and can be looked at and used while the work goes on.

What an agent is in the middle of can be looked at the same way, and so can an earlier version, and several of them side by side. Nothing runs until someone
has the window open.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import threading
import time
from contextlib import suppress
from pathlib import Path

from . import audit, system
from . import gitops as g
from . import place as P
from .coach import newest
from .eyes import Album, Eyes
from .front import Front
from .place import FILES, HOT, LOOKS, UNSEEN, Place
from .running import NAMED, needed, site
from .sandbox import Sandbox, SandboxError, sweep
from .system import whole
from .viewer import NoPicture

MAIN = "main"  # what is merged. Others are "task:" and the task an agent is on, "at:" and a commit, or "sketch:" and which one
AWAY = 120  # seconds after someone has last had the window open until nothing new is started for it
PEEK = 45  # seconds after someone has last looked at another version until it's stopped
MANY = 6  # of those at once
SPARE = 2  # folders of those that stay for a while, because someone may look at the same one again. With everything a project needs in it, each can be big
ASK, BEAT = 5, 0.7  # seconds between two looks at the repository if nothing says that it has changed, and between two rounds
CALM = 8  # seconds that a version stays as it is while someone is building it
NOTICED = 1.5  # seconds until whatever serves the product by then has noticed that files have changed
SOON = 2  # seconds until it's tried again if something of ours was in the way
SHOWN = 60  # pictures of this many versions are offered


class View:
    """One version that can be looked at, at an address of its own."""

    def __init__(self, key: str, place: Place, front: Front):
        self.key, self.place, self.front = key, place, front
        self.job: asyncio.Task | None = None
        self.poke = asyncio.Event()
        self.done: str | None = None  # the version we last did something about
        self.sha = ""  # the one that can be seen
        self.good: tuple[str, dict] | None = None  # the last one that came up, and how
        self.how: dict = FILES
        self.tried: dict | None = None  # how it was to be served when that was last tried
        self.put = 0.0  # when that was
        self.since = time.time()
        self.behind: dict | None = None  # the newest one, if that doesn't come up and this is an older one
        self.fresh = False  # whether someone asked for it to be started again
        self.aside = False  # whether it has made room for the demo, which is shown at the same address
        self.look: asyncio.Task | None = None  # having pictures taken
        self.set("none")

    def set(self, state: str, says: str = "", log: str = "") -> None:
        """"none": there is nothing to see. "ask": the host has to agree to the command first. "busy", "on", or "broken"."""
        self.state, self.place.says, self.log = state, says, log


class Live:
    """`config` gives the settings as they are now."""

    def __init__(self, root: Path, config, dash=None):
        self.root, self.config, self.dash = root, config, dash
        self.home = g.worktree_home(root, "live")
        self.notes = self.home / f"running-{os.getpid()}"  # what it has started. There can be two windows of one project
        self.id = hashlib.sha1(str(root).encode()).hexdigest()
        self.views: dict[str, View] = {}
        self.wanted: dict[str, float] = {}
        self.looked = 0.0
        self.lock = threading.Lock()
        self.thread = self.loop = self.task = self.box = None
        self.over = False
        self.eyes, self.blind, self.album = Eyes(self.notes), "", Album(root)
        self.state: dict = {}  # of the run that is on, or was last
        self._last, self._asked, self._sha, self._said = None, 0.0, "", P.known(root).get("t")

    # ---- what the window asks for, from other threads ----

    @property
    def on(self) -> bool:
        return self.config().run["live"] and not P.known(self.root).get("off")

    def view(self, own: bool, see: str = "") -> dict:
        """How it's going. `see` is what the window shows right now, and can be several, with commas in between."""
        now, seen = time.time(), [k for k in dict.fromkeys(see.split(",")) if k and k != MAIN][:MANY]
        self.looked = now
        if own:  # nobody else can open those
            self.wanted.update(dict.fromkeys(seen, now))
        self._wake()
        views, main = {k: self._about(v, own) for k in seen if (v := self.views.get(k))}, self.views.get(MAIN)
        return {"on": self.on, "main": self._about(main, own) if main else None, "views": views, "blind": self.blind,
                "pictures": [{"sha": sha, **{k: p[k] for k in ("t", "says", "errors", "wide", "fits", "title")}} for sha, p in [*self.album.have.items()][-SHOWN:] if not p.get("only")]}

    def _about(self, v: View, own: bool) -> dict:
        d = {"key": v.key, "state": v.state, "says": v.place.says, "sha": v.sha, "n": v.front.n, "style": v.front.style, "hot": v.front.hot, "t": v.since, "behind": v.behind if v.state == "on" else None}
        if own:  # only the host's own computer can open it
            d.update(url=v.front.url, log=v.log, how=v.how, plain=v.front.plain)
        return d

    def do(self, d: dict, own: bool, by: str = "") -> dict:
        op, see = str(d.get("op", "")), str(d.get("see") or MAIN)
        if not own:
            raise ValueError("only the host can do that, because it runs on their computer")
        if op == "how":  # the host has looked at the command, and perhaps changed it
            line = lambda key: " && ".join(x.strip() for x in str(d.get(key) or "").splitlines() if x.strip())[:1000]
            P.know(self.root, start=line("start"), setup=line("setup"), t=time.time())
        elif op == "find":  # a model finds it out
            self.dash.booth.do({"op": "how"}, own, by)
        elif op == "again":
            self._again(see)
        elif op in ("on", "off"):
            P.know(self.root, off=op == "off")
            self._again()
        else:
            raise ValueError("unknown request")
        return self.view(own, see)

    def _again(self, key: str = "") -> None:
        """Start afresh with it, whatever became of it before."""
        def now() -> None:
            for v in self.views.values():
                if key in ("", v.key):
                    v.done, v.fresh = None, True
                    v.poke.set()
        if self.loop:
            try:
                self.loop.call_soon_threadsafe(now)
            except RuntimeError:  # it's just over
                pass

    def _wake(self) -> None:
        with self.lock:
            if not self.over and not (self.thread and self.thread.is_alive()):
                self.thread = threading.Thread(target=lambda: asyncio.run(self._main()), daemon=True)
                self.thread.start()

    def close(self) -> None:
        with self.lock:
            self.over = True
        self.eyes.close()
        if self.thread:
            if self.loop:
                try:
                    self.loop.call_soon_threadsafe(self._stop)
                except RuntimeError:  # it's just over
                    pass
            self.thread.join(20)

    def _stop(self) -> None:
        if self.task:
            self.task.cancel()

    # ---- its own thread ----

    async def _main(self) -> None:
        self.loop, self.task = asyncio.get_running_loop(), asyncio.current_task()
        try:
            await asyncio.to_thread(system.reap_others, self.home, self.notes)
            await asyncio.to_thread(self._tidy)
            self._open(MAIN, 21000 + int(self.id[:8], 16) % 9000)
            while not self.over:
                now = time.time()
                for key, at in [*self.wanted.items()]:
                    if now - at > PEEK:
                        del self.wanted[key]
                    elif key not in self.views and await asyncio.to_thread(self._source, key):
                        self._open(key)
                for key in [k for k in self.views if k != MAIN and k not in self.wanted]:
                    await self._shut(self.views.pop(key))
                    await asyncio.to_thread(self._tidy, SPARE)
                await asyncio.to_thread(self.eyes.rest)
                await asyncio.sleep(BEAT / 2)
        except asyncio.CancelledError:
            pass
        finally:
            self.task = None  # it stops already, and nothing may interrupt that
            await asyncio.gather(*(self._shut(v) for v in self.views.values()), return_exceptions=True)
            self.views.clear()
            await asyncio.to_thread(self._tidy)

    def _tidy(self, spare: int = 0) -> None:
        """What an agent had or how it was earlier is only worth a folder while someone may look at it again."""
        used = {v.place.wt for v in self.views.values()}
        left = sorted((wt for wt in self.home.glob("peek-*") if wt.is_dir() and wt not in used), key=lambda wt: wt.stat().st_mtime)
        for wt in left[:max(len(left) - spare, 0)]:
            Place(self.root, wt, self.notes).gone()

    def _open(self, key: str, port: int = 0) -> None:
        folder = self.home / (MAIN if key == MAIN else "peek-" + hashlib.sha1(key.encode()).hexdigest()[:10])
        v = View(key, Place(self.root, folder, self.notes), Front(self.dash.base if self.dash else "", port))
        v.front.nothing("There is nothing to see yet.")
        v.job = asyncio.create_task(self._keep(v))
        self.views[key] = v

    async def _shut(self, v: View) -> None:
        for job in (v.look, v.job):
            if job:
                job.cancel()
                await asyncio.gather(job, return_exceptions=True)
        await v.place.stop()
        await asyncio.to_thread(v.front.close)
        if v.place.wt.is_dir():
            os.utime(v.place.wt)  # it was in use until now

    def _folder(self, key: str) -> Path | None:
        """Where an agent works on a task, if it still does. Or where a sketch is."""
        kind, _, what = key.partition(":")
        if kind == "task" and any(t["id"] == what for t in self.state.get("tasks", ())):
            wt = g.worktree_home(self.root, self.state["id"]) / what
            return wt if (wt / ".git").exists() else None
        if kind == "sketch" and re.fullmatch(r"[\w-]{1,60}/\d{1,2}", what):
            return self.root / ".agentos" / "sketches" / what
        return None

    def _task(self, key: str) -> dict:
        kind, _, what = key.partition(":")
        return next((t for t in self.state.get("tasks", ()) if t["id"] == what), {}) if kind == "task" else {}

    def _growing(self, key: str) -> bool:
        """Is it a whole version that someone is in the middle of building?"""
        t = self._task(key)
        return bool(t.get("race")) and t["status"] == "running" and not t.get("sha")

    def _how(self, v: View) -> dict:
        """What serves it. A whole first version is started in a way of its own until it's the product: as its builder says at the end, and before that as it looks. Whoever had it built has agreed to that."""
        t, how = self._task(v.key), P.how(self.root, self.config().project, v.place.wt)
        if not t.get("race") or t.get("sha"):
            return how
        return {**how, **(t.get("how") or {}), "ok": True}

    def _source(self, key: str) -> str:
        """The commit to show. Asking git takes a moment, so only if something may have changed."""
        now, seen = time.time(), self.dash.store.snapshot if self.dash else ""
        if seen is not self._last:
            self._last = seen
            self.state = json.loads(seen) if seen else {}
            self._asked = min(self._asked, now - ASK + 1)  # soon, but not every time
        kind, _, what = key.partition(":")
        if kind == "sketch":
            page = (self._folder(key) or self.root) / "index.html"
            return hashlib.sha1(page.read_bytes()).hexdigest() if page.parent != self.root and page.is_file() else ""
        if kind == "at":
            return what if re.fullmatch(r"[0-9a-f]{40,64}", what) and any(c["sha"] == what for c in self.state.get("commits", ())) else ""
        if key != MAIN:
            return g.snapshot(wt) if (wt := self._folder(key)) else ""
        if now - self._asked > ASK:
            self._asked = now
            try:
                self._sha = newest(self.root)[0]
            except g.GitError:  # nothing is committed yet
                self._sha = ""
        return self._sha

    async def _keep(self, v: View) -> None:
        """Have it show the newest version, for as long as someone is interested."""
        while True:
            try:
                if await self._waits(v):
                    pass
                elif self.on and time.time() - self.looked < AWAY or v.key.startswith("sketch:"):
                    await self._round(v)
                elif not self.on and (v.place.run or v.sha):
                    await v.place.stop()
                    v.sha, v.done = "", None
                    v.front.nothing("This is switched off.")
                    v.set("none")
            except (g.GitError, OSError, SandboxError, ValueError, KeyError) as e:
                v.set("broken", str(e)[:600])
            with suppress(TimeoutError):
                async with asyncio.timeout(BEAT if v.key == MAIN else BEAT * 2):
                    await v.poke.wait()
            v.poke.clear()

    async def _waits(self, v: View) -> bool:
        """The demo is shown at one certain address. What the window has there makes room: until a rehearsal is over, and while the demo is online it's somewhere else."""
        need = needed()
        back = v.aside and not need and (v.state != "on" or v.how["start"] and NAMED.search(v.how["start"]))  # it has to be at the address in its command again
        if back or v.place.run and v.place.run.holds() & {*need}:
            v.front.hold("It goes back to its usual address." if back else "The demo needs this address. This comes back by itself.")
            v.set("busy", "going back to its usual address" if back else "making room for the demo, which needs the same address")
            await v.place.stop()
            v.done, v.aside = None, not back
        v.aside = v.aside and bool(need)
        return v.aside and not all(need.values())

    async def _round(self, v: View) -> None:
        if v.key == MAIN and (said := P.known(self.root).get("t")) != self._said:  # someone has said how it starts. What runs in that way already goes on
            self._said, self._asked = said, 0.0  # it can be for a version that has just come in
            for x in self.views.values():
                if not x.key.startswith("sketch:") and (x.state != "on" or x.behind or x.how != self._how(x)):
                    x.done, x.fresh = None, True
                    x.poke.set()
        sha = await asyncio.to_thread(self._source, v.key)
        if not sha:
            if v.key == MAIN:
                v.set("none")
            return  # an agent's version can still be seen after its work is merged, for as long as someone looks at it
        if sha != v.done and time.time() - v.put < CALM and self._growing(v.key):
            return  # its files change all the time, and nobody can look at something that starts over every second
        if sha == v.done and self._task(v.key).get("how") and v.tried != self._how(v):  # its builder is done, and has said how it's started
            v.done, v.fresh = None, True
        if sha != v.done:
            v.done = sha
            await (self._sketch(v, sha) if v.key.startswith("sketch:") else self._put(v, sha))
            v.put = time.time()
            return
        run = v.place.run
        if run and run.over and v.state == "on":  # it stopped by itself
            log, lasted = run.said(), time.time() - v.since
            v.front.hold("It stopped by itself, and is being started again.")
            await v.place.stop()
            why = await self._serve(v, v.how) if lasted > 30 else f"`{v.how['start']}` stopped by itself"
            v.since = time.time()
            if why:
                v.sha = ""
                v.front.nothing(why)
                v.set("broken", why, log)

    async def _sketch(self, v: View, sha: str) -> None:
        v.front.show(folder=self._folder(v.key))
        v.sha, v.since = sha, time.time()
        v.set("on")

    async def _put(self, v: View, sha: str) -> None:
        """Show this version. If it doesn't come up, the last one that did is shown instead."""
        before, more, place = v.sha and v.state == "on", self.config().project["copy"], v.place
        new = g.git(self.root, "diff", "--name-only", "-z", v.sha, sha, check=False).stdout.split("\0")[:-1] if before else None
        unseen = bool(before) and not v.fresh and all(UNSEEN.search(f) for f in new)
        hot = bool(before and place.run and not place.run.over and not v.fresh) and HOT.search(place.tools(v.how["start"])) and not any(audit.manifest(f) for f in new) and all(LOOKS.search(f) or UNSEEN.search(f) for f in new)
        again, v.fresh = v.fresh, False
        if unseen or hot:
            await whole(place.put, sha, more)
            if unseen and v.key == MAIN and await asyncio.to_thread(self.album.same, v.sha, sha):
                again = None
            v.sha, v.good, v.behind = sha, (sha, v.how), None
            if hot and not unseen:
                v.front.show(to=place.run.at, its=place.run.address, near=place.run.near, hot=True)
                v.since = time.time()
            return self._look(v) if again is not None else None
        v.set("busy", "putting the newest version in place" if before else "getting it ready")
        v.front.hold("The newest version is being put in place.")
        await place.stop()  # before its files change
        await whole(place.put, sha, more)
        v.how = v.tried = self._how(v)
        v.behind = None
        if not v.how["ok"]:
            v.sha = ""
            v.front.nothing("It hasn't been started yet.")
            return v.set("ask")
        style = bool(before) and all(f.endswith(".css") or UNSEEN.search(f) for f in new)
        if why := await self._serve(v, v.how, style):
            log = place.log
            if place.passes and (v.aside or v.key == MAIN):
                v.sha = ""
                v.front.hold("Something else needs the same address for now. This comes back by itself.")
                v.set("busy", "waiting until the demo is over, because it needs the same address" if v.aside else "waiting for the port it needs, which another version of it has for now")
                if not v.aside:  # a check, which doesn't take long
                    await asyncio.sleep(SOON)
                    v.done = None
                return
            if not v.good or v.good[0] == sha and (v.good[1] == v.how or not self._task(v.key).get("race")):  # with a version of its own, what its builder says can be wrong, and how it looked right
                v.sha = ""
                v.front.nothing(why)
                return v.set("broken" if v.how["start"] else "none", why, log)
            v.set("busy", "going back to the version before")
            await whole(place.put, v.good[0], more)
            if worse := await self._serve(v, v.good[1]):
                v.sha = ""
                v.front.nothing(worse)
                return v.set("broken", worse, place.log)
            v.behind, v.how, sha = {"sha": sha, "says": why, "log": log} if sha != v.good[0] else None, v.good[1], v.good[0]
        v.sha, v.good, v.since = sha, (sha, v.how), time.time()
        v.set("on")
        self._look(v, again)

    async def _serve(self, v: View, how: dict, style: bool = False) -> str:
        if not how["start"] and site(v.place.wt) is None:
            return "There is nothing in it yet that opens in a browser."
        return await v.place.serve(how, v.front, await self._sandbox(), style, apart=v.aside or v.key != MAIN)

    async def _sandbox(self) -> Sandbox:
        """Where commands run: in a container, if the project's other commands do."""
        if not self.box:
            box = Sandbox(self.config().sandbox, f"live-{self.id[:12]}")
            if await box.ready():
                await asyncio.to_thread(sweep, box.run_id)
            self.box = box
        return self.box

    # ---- pictures ----

    def _look(self, v: View, again: bool = False) -> None:
        """Have a picture taken of it, on a computer and on a phone, unless there is one already."""
        if v.key == MAIN and (again or not self.album.same(v.sha, v.sha)):
            if v.look:
                v.look.cancel()
            v.look = asyncio.create_task(self._pictures(v, v.sha))

    async def _pictures(self, v: View, sha: str) -> None:
        seen = {}
        if v.front.hot:
            await asyncio.sleep(NOTICED)
        try:
            for size in ("desk", "phone"):
                seen[size] = await asyncio.to_thread(self.eyes.look, v.front.url + "/", size, True)
                if v.sha != sha:
                    return
        except NoPicture as e:
            self.blind = str(e)
            return
        self.blind = ""
        await asyncio.to_thread(self.album.keep, sha, seen)
