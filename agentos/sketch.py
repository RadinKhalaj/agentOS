"""Clickable sketches of an idea, before anything is built: several models make a page each from the same few words, in different directions and at the same time.
You try them out, have one changed, or get more. The team starts from the one you pick, so that everybody knows from the first minute what it's going to be like.
"""
from __future__ import annotations

import asyncio
import hashlib
import io
import json
import re
import secrets
import shutil
import threading
import time
from pathlib import Path

from . import coach, files, pins, system
from . import gitops as g
from . import prompts as P
from .adapters import Turn
from .front import Front
from .viewer import NoPicture

PLACE, PAGE = ".agentos/sketches", "sketch.html"
MOST, SHOWN, KEPT = 4, 3, 12  # sketches made at once, sets that the window offers, and sets that are kept
BIG = 4_000_000  # bytes
NAMES = ("Clear", "Bold", "Simple", "Lively")  # the directions, as the window calls them. What they mean is in P.DIRECTIONS


class Sketches:
    """`config` gives the settings as they are now, `live` shows them, and `send` tells the orchestrator something."""

    def __init__(self, root: Path, config, live=None, helpers=None, send=None):
        self.root, self.config, self.live, self.helpers, self.send = root, config, live, helpers, send
        self.place = root / PLACE
        self.jobs: dict[int, dict] = {}  # what is being made: its thread, and how to stop it
        self.maker: dict[tuple, dict] = {}  # which of them each sketch is with. One can be changed while the others in its set are still being made
        self.lock = threading.RLock()
        self.sets: list[dict] = []  # oldest first
        for path in sorted(self.place.glob("*/sketch.json")):
            try:
                s = json.loads(system.read(path))
                for i in s["items"]:
                    if i["state"] == "busy":
                        i.update(state="ready" if i["sha"] else "failed", error="" if i["sha"] else "it was stopped")
                self.sets.append(s)
            except (OSError, ValueError, KeyError, TypeError):  # damaged
                continue

    # ---- what the window asks for, from other threads ----

    def view(self) -> list[dict]:
        """The latest ones, newest first."""
        with self.lock:
            return json.loads(json.dumps(self.sets[-SHOWN:][::-1]))

    def do(self, d: dict, by: str = "") -> list[dict]:
        op, text = str(d.get("op", "")), "\n".join(" ".join(x.split()) for x in str(d.get("text") or "").splitlines()).strip()[:8000]
        if op == "new":
            if not text:
                raise ValueError("say what it's going to be")
            names = [n for n in d.get("files") or [] if isinstance(n, str) and n == files.clean(n) and (self.root / files.PLACE / n).is_file()][:files.MANY]
            s = {"id": secrets.token_hex(5), "t": time.time(), "text": text, "files": names, "by": by, "items": [], "cost": 0.0, "tokens": 0}
            self._add(s, self._many(d))
            return self.view()
        s = next((s for s in self.sets if s["id"] == d.get("id")), None)
        if not s:
            raise ValueError("there is no such sketch any more")
        item = next((i for i in s["items"] if i["n"] == d.get("n")), None)
        if op == "more":
            self._add(s, self._many(d), text)
        elif op == "drop":
            self._stop(s)
            self._forget(s)
        elif op == "stop":
            self._stop(s)
        elif not item:
            raise ValueError("there is no such sketch any more")
        elif op == "change":
            pin = pins.tidy(json.dumps({"text": text, "pin": d.get("pin")})) if d.get("pin") else None
            with self.lock:
                if item["state"] == "busy":
                    raise ValueError("it's being changed already")
                if not text:
                    raise ValueError("say what should change about it")
                if not item["sha"]:
                    raise ValueError("it isn't ready yet")
                item.update(state="busy", t=time.time(), doing="", asked=[*item["asked"], text][-10:])
                self._start(s, [item], lambda orch, i: P.resketch(s["text"], [*i["asked"]], pin and pins.what(pin), pin))
        elif op == "again":  # it didn't work the first time
            first = self._first(s)
            with self.lock:
                if item["state"] == "failed":
                    item.update(state="busy", t=time.time(), doing="", agent="")
                    self._start(s, [item], first)
        elif op == "take":
            self._take(s, item, by, d.get("race"))
        else:
            raise ValueError("unknown request")
        return self.view()

    def _many(self, d: dict) -> int:
        n = d.get("many")
        return min(max(n, 1), MOST) if type(n) is int else 3

    def _add(self, s: dict, many: int, wish: str = "") -> None:
        """More of them in a set, each in a direction of its own."""
        first = self._first(s)
        with self.lock:
            if len(s["items"]) + many > 12:
                raise ValueError("that's enough for one idea. Say it in other words to start again")
            new = [{"n": len(s["items"]) + k + 1, "as": NAMES[(len(s["items"]) + k) % len(NAMES)], "way": (len(s["items"]) + k) % len(NAMES), "agent": "", "state": "busy", "t": time.time(), "doing": "", "title": "", "says": "",
                    "sha": "", "errors": [], "wrong": "", "error": "", "wide": 0, "fits": True, "asked": [wish] if wish else []} for k in range(many)]
            s["items"] += new
            if s not in self.sets:
                self.sets.append(s)
                for old in self.sets[:-KEPT]:
                    self._forget(old)
            self._start(s, new, first)

    def _first(self, s: dict):
        """What the makers of these are told, and whether there is a project already that it has to fit in with."""
        from .booth import built
        try:
            there = built(self.root, coach.newest(self.root)[0])
        except g.GitError:
            there = False
        return lambda orch, i: P.sketch(s["text"], orch.brief(), P.DIRECTIONS[i["way"]], "\n".join(i["asked"]), there)

    def _forget(self, s: dict) -> None:
        with self.lock:
            self.sets = [x for x in self.sets if x is not s]
        shutil.rmtree(self.place / s["id"], ignore_errors=True)

    def _save(self, s: dict) -> None:
        with self.lock:
            if s in self.sets:
                path = self.place / s["id"] / "sketch.json"
                path.parent.mkdir(parents=True, exist_ok=True)
                tmp = path.with_suffix(".tmp")
                system.write(tmp, json.dumps(s, indent=1))
                system.swap_in(tmp, path)

    def _take(self, s: dict, item: dict, by: str, race: dict | None = None) -> None:
        """The team builds this one: it gets the page and a picture of it. Or several build it at once, as `race` says."""
        page = self.place / s["id"] / str(item["n"]) / "index.html"
        if not item["sha"] or not page.is_file():
            raise ValueError("it isn't ready yet")
        if not self.send or not (send := self.send()):
            raise ValueError("nothing can be started right now")
        data, place = page.read_bytes(), self.root / files.PLACE
        try:
            names = [files.save(place, PAGE, io.BytesIO(data), len(data))]
            if shot := self.live and self.live.album.picture(item["sha"], "desk"):
                names.append(files.save(place, "sketch.jpg", io.BytesIO(shot), len(shot)))
        except files.Refused as e:
            raise ValueError(str(e)) from None
        s["taken"] = item["n"]
        self._save(s)
        text = files.attach(P.build_sketch(s["text"], item["title"], names[0]), [*names, *s["files"]])
        send(*(("race", json.dumps({**race, "text": text})) if race else ("message", text)), by)

    # ---- making them, in threads of their own ----

    def _start(self, s: dict, items: list[dict], prompt) -> None:
        self._save(s)
        job = {"set": s["id"], "task": None, "over": False}
        job["thread"] = threading.Thread(target=self._run, args=(job, s, items, prompt), daemon=True)
        self.jobs[id(job)] = job
        self.maker.update({(s["id"], i["n"]): job for i in items})
        job["thread"].start()

    def _run(self, job: dict, s: dict, items: list[dict], prompt) -> None:
        async def work():
            job["task"] = asyncio.get_running_loop(), asyncio.current_task()
            if not job["over"]:
                await self._make(s, items, prompt)
        why = "it was stopped"
        try:
            asyncio.run(work())
        except asyncio.CancelledError:
            pass
        except Exception as e:  # said where it was asked for
            why = str(e) or type(e).__name__
        finally:
            with self.lock:
                for i in items:
                    if self.maker.get((s["id"], i["n"])) is job:
                        del self.maker[s["id"], i["n"]]
                        if i["state"] == "busy":
                            i.update(state="ready" if i["sha"] else "failed", error=why)
                self.jobs.pop(id(job), None)
                if s not in self.sets:  # dropped meanwhile, and the last of it came after that
                    shutil.rmtree(self.place / s["id"], ignore_errors=True)
            self._save(s)

    def _stop(self, s: dict | None = None) -> list[threading.Thread]:
        """Stop what is being made, of this set or all of it."""
        those = [j for j in [*self.jobs.values()] if not s or j["set"] == s["id"]]
        for job in those:
            job["over"] = True
            if job["task"]:
                loop, task = job["task"]
                try:
                    loop.call_soon_threadsafe(task.cancel)
                except RuntimeError:  # it's just over
                    pass
        return [j["thread"] for j in those]

    def close(self) -> None:
        for thread in self._stop():
            thread.join(15)

    async def _make(self, s: dict, items: list[dict], prompt) -> None:
        async with coach.desk(self.root, self.config(), lambda text: None, coach.newest(self.root)[0], s["files"], self.helpers) as (orch, wt):
            room, doing = coach.Room(orch), {f"sketch-{i['n']}": i for i in items}
            orch.on_event = lambda ev: ev["kind"] in ("tool", "text") and ev["task"] in doing and doing[ev["task"]].update(doing=ev["text"].strip().split("\n")[0][:140])
            line = coach.panel(orch, max(i["n"] for i in items))
            who = lambda i: [i["agent"], *(x for x in line[0] if x != i["agent"])] if i["agent"] else line[i["n"] - 1]  # whoever made it knows it best
            await asyncio.gather(*(self._one(orch, room, s, i, who(i), prompt(orch, i)) for i in items))
            with self.lock:
                s["cost"], s["tokens"] = round(s["cost"] + orch.s["cost"], 4), s["tokens"] + orch.s["tokens"]

    async def _one(self, orch, room, s: dict, item: dict, who: list[str], prompt: str) -> None:
        """One sketch, by the first of these that can make it."""
        name, home = f"sketch-{item['n']}", self.place / s["id"] / str(item["n"])
        wt, page, why = orch.home / name, orch.home / name / PAGE, "nobody could do it"
        try:
            await system.whole(g.add_copy, self.root, wt, "HEAD")
            for agent in who:
                async with room.of(agent):
                    if not (a := orch.choose(agent)):
                        continue
                    item["agent"] = agent
                    if (home / "index.html").is_file():
                        shutil.copyfile(home / "index.html", page)
                    was, session = self._read(page), None
                    for say in (prompt, None):
                        if say is None:  # it opens with errors, or not at all
                            if not (bad := await self._look(item, page)):
                                break
                            say = P.sketch_wrong(bad)
                        r = await orch.call(a, Turn(say, wt, session=session, autonomy=orch.cfg.run["autonomy"], timeout=900), task=name, job="sketch")
                        session = r.session
                        if not r.ok or not session:
                            break
                    data = self._read(page)
                    if not data or data == was:
                        why = f"{agent}: {r.error[:300] if r.error else 'it changed nothing' if data else 'it made no page'}"
                        continue
                    if len(data) > BIG:
                        why = f"{agent}: the page is too big"
                        continue
                    bad = await self._look(item, page)
                    await asyncio.to_thread(self._keep, home, data)
                    title = re.search(rb"(?is)<title[^>]*>(.*?)</title>", data)
                    with self.lock:
                        item.update(state="ready", t=time.time(), sha=hashlib.sha1(data).hexdigest(), says=" ".join((r.text or item["says"]).split())[:300], error="",
                                    title=" ".join(title[1].decode("utf-8", "replace").split())[:80] if title else "", wrong=bad)
                    return self._save(s)
            with self.lock:
                item.update(state="ready" if item["sha"] else "failed", error=why)
        finally:
            await system.whole(orch.clear, wt)

    def _read(self, page: Path) -> bytes:
        return page.read_bytes() if page.is_file() and not page.is_symlink() else b""

    def _keep(self, home: Path, data: bytes) -> None:
        home.mkdir(parents=True, exist_ok=True)
        tmp = home / "index.tmp"
        tmp.write_bytes(data)
        system.swap_in(tmp, home / "index.html")

    async def _look(self, item: dict, page: Path) -> str:
        """Open it, on a computer and on a phone. Returns what is wrong with it."""
        data = self._read(page)
        if not data or not self.live or self.config().checks["browser"] == "off":
            return ""
        sha, seen, place = hashlib.sha1(data).hexdigest(), {}, page.parent / ".agentos" / "look"
        if not (now := self.live.album.have.get(sha)):
            front = Front("")
            try:
                await asyncio.to_thread(self._keep, place, data)
                front.show(folder=place)
                for size in ("desk", "phone"):
                    seen[size] = await asyncio.to_thread(self.live.eyes.look, front.url + "/", size, True)
            except NoPicture:
                return ""
            finally:
                await asyncio.to_thread(front.close)
            now = self.live.album.keep(sha, seen, only="sketch")
        with self.lock:
            item.update(wide=now["wide"], fits=now["fits"], errors=now["errors"])
        return "; ".join(filter(None, [now["says"], *now["errors"][:5]]))
