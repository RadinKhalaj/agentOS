"""Nothing is merged that breaks what people see. Before a task's work goes in, it's opened in a browser nobody sees, on a computer and on a phone, and compared
with how the product was before. What no longer opens, stays empty or has new errors goes back to its agent at once, without asking a model. And whoever
reviews the work gets the pictures.
"""
from __future__ import annotations

import asyncio
import contextlib
import re
import time
from pathlib import Path

from . import gitops as g
from . import notices
from . import place as W
from . import prompts as P
from .eyes import Album, Eyes, about, small, wrong
from .front import Front
from .mainline import there
from .running import site
from .viewer import NoPicture

PICTURES = P.SHOTS  # where whoever reviews the work finds them. They never become part of it
START = 90  # seconds for the command that serves it
PAGES = 3  # besides the first page, this many
MOST = 8  # errors that are named
NAMED = re.compile(r"(?im)^\W*look at\b\W*(?:the page\b\W*)?[`\"']?(/[^\s`\"'<>|),]*)")
MISSING = re.compile(r"answers with HTTP (404|405|5\d\d)|can't load|can't be reached|Failed to fetch|NetworkError|Load failed")
AGAIN = {"broken": 2, "errors": 1, "phone": 1}  # times one task is sent back for it. After that the orchestrator decides
WHOLE = "everything together"


def plain(error: str) -> str:
    """The same error in another version, at another address, is still the same error."""
    error = re.sub(r"\bhttps?://[^/\s\"')]+", "", error)
    return re.sub(r"[?#][^\s\"')]*|(?<=[-.])[0-9a-zA-Z_]{8,}(?=\.(?:js|css|mjs|map)\b)|:\d+(?::\d+)?\b|\b[0-9a-f]{8,}\b", "", error).strip()


def faults(now: dict) -> tuple[str, list[str]]:
    """(why it can't be shown to anyone, or nothing if it can, and the errors in it) of what `open` has seen."""
    if now["why"]:
        return now["why"], []
    desk, phone = now["seen"]["desk"], now["seen"]["phone"]
    more = [f"{page}: {e}" for page, r in now["pages"].items() for e in filter(None, [wrong(r), *r["errors"]])]
    return wrong(desk) or wrong(phone) and f"{wrong(phone)} on a phone", list(dict.fromkeys([*desk["errors"], *phone["errors"], *more]))


class Sight:
    """Part of the Orchestrator, which has the state, the settings and the checkouts."""

    def watch(self) -> None:
        self.eyes, self.album, self.blind, self.peeking = Eyes(), Album(self.root), "", asyncio.Lock()
        self.shots: dict[str, list[tuple[str, str, bytes]]] = {}  # by task: the file, what it shows, and the picture

    def serving(self, wt: Path, how: dict | None = None) -> dict | None:
        """How to open what is in this folder, if that isn't said. None if there is nothing to open, nobody has agreed to the command, or nobody can look."""
        left, plan = self.minutes_left(), self.s["plan"] or {}
        if self.cfg.checks["browser"] == "off" or self.blind or left is not None and left < 2:
            return None
        how = how or ({"start": plan["start"], "setup": plan.get("setup", ""), "ok": True} if plan.get("start") else W.how(self.root, self.cfg.project, wt))
        if not how["ok"] or not how["start"] and site(wt) is None or how["start"] and self.box.exe and not self.box.network:
            return None
        return how

    async def open(self, wt: Path, pages=(), how: dict | None = None) -> dict | None:
        """Start what is in this folder and look at it: {why, log, how, seen: {desk, phone}, pages}. None if that isn't possible."""
        if not (how := self.serving(wt, how)):
            return None
        async with self.peeking:  # one at a time: each is a server and a browser
            place, front = W.Place(self.root, wt, self.store.path / "running"), Front()
            try:
                if why := await place.serve(how, front, self.box, ready=True, wait=START, apart=True):
                    return {"why": why, "log": place.log, "how": how, "seen": {}, "pages": {}, "blocked": place.blocked}
                async def look(path: str, size: str) -> dict:
                    return await asyncio.to_thread(self.eyes.look, front.url + path, size, path == "/")
                desk = await look("/", "desk")
                phone = desk if desk["why"] else await look("/", "phone")
                more = {p: await look(p, "desk") for p in [p for p in dict.fromkeys(pages) if p != "/"][:PAGES]}
                return {"why": "", "log": place.run.said() if place.run else "", "how": how, "seen": {"desk": desk, "phone": phone}, "pages": more}
            except NoPicture as e:
                self.blind = str(e)
                self.log("warn", f"what is built can't be looked at before it's merged, because {e}. Everything else is checked as usual")
                return None
            finally:
                await asyncio.shield(place.stop())
                await asyncio.to_thread(front.close)

    def keep_look(self, key: str, sha: str, now: dict) -> dict:
        """The pictures, for the window and for whoever reviews this. Returns what is worth knowing about it."""
        desk, phone = (now["seen"].get(k) or {"why": "-"} for k in ("desk", "phone"))
        if desk["why"] or phone["why"]:
            self.shots.pop(key, None)
            return about(now["seen"]) if now["seen"] else {}
        self.shots[key] = [("now-computer.jpg", "how it is now, on a computer", desk["picture"]), ("now-phone.jpg", "how it is now, on a phone", phone["picture"]),
                           *((f"now-page-{i}.jpg", f"the page {page}", r["picture"]) for i, (page, r) in enumerate(now["pages"].items(), 1) if r["picture"])]
        return self.album.keep(sha, now["seen"], **({} if key == WHOLE else {"only": "task"}))

    async def look_at(self, t: dict, wt: Path, base: str, together: bool = False) -> tuple[tuple[str, str] | None, str]:
        """Open a task's work like a visitor would: (what has to be fixed first, notes for the reviewer). `together` is once others' work is in there too."""
        whole = self.own_way(t)  # a whole version, which has to open also if nothing did before it, and is there to be looked at in any case
        if not whole and all(W.UNSEEN.search(f) for f in g.out(wt, "diff", "--name-only", base, "HEAD").splitlines()):
            return None, ""
        tid, sha, last = t["id"], g.out(wt, "rev-parse", "HEAD"), t.get("look")
        if together and last and not last["says"] and not last["errors"] and self.same_to_see(last["sha"], sha):  # what has come in meanwhile, such as tests, doesn't show
            return None, ""
        pages = [p for p in [(t.get("pin") or {}).get("page", ""), *NAMED.findall(t["note"])] if p.startswith("/")]
        now = await self.open(wt, pages, whole)
        g.scrub(wt)
        if not now:
            return None, ""
        if now.get("blocked"):  # that says nothing about this work
            self.log("verify", f"can't be opened in a browser for now: {now['blocked']}", tid, sha=sha)
            return None, self.in_the_way(now)
        (bad, errors), d = faults(now), self.keep_look(tid, sha, now)
        was = await self.looked_before(base) if bad or errors else self.album.have.get(base)
        known = {plain(e) for e in (was or {}).get("errors", ())}
        new = [e for e in errors if plain(e) not in known]
        before = (t.get("look") or {}).get("before", "") if there(t) else base if base in self.album.have else ""
        t["look"] = {"sha": sha, "before": before, "t": round(time.time(), 1), "says": bad, "errors": new[:MOST]}
        self.store.save()
        opened, waiting = bool(whole) or bool(was) and not was["says"], not together and bool(self.others_open(t))
        serious = [e for e in new if not (waiting and MISSING.search(e))] if opened else []  # what can't be loaded may be what someone else is still working on
        words = self.in_words(now, bad, new, was)
        tight = small(d) if opened and not bad and not (was and small(was)) else ""
        if kind := "broken" if bad and opened else "errors" if serious else "phone" if tight else "":
            sent = t.setdefault("unsightly", {})
            sent[kind] = sent.get(kind, 0) + 1
            head = {"broken": "it opened in a browser before this work, and doesn't any more", "errors": "it has errors in a browser that weren't there before this work",
                    "phone": f"it fitted on a phone before this work, and now it {tight}"}[kind] if was and not was["says"] else {"broken": "it doesn't open in a browser", "errors": "it has errors in a browser", "phone": f"on a phone it {tight}"}[kind]
            self.log("verify", f"FAILED: {head}" + (f": {bad or serious[0]}" if kind != "phone" else ""), tid, sha=sha)
            if sent[kind] <= AGAIN[kind]:
                return (head, words + ("\nIf something can't be loaded only because others are still working on it, have the page cope without it, and say so in your note." if any(map(MISSING.search, new)) else "")), ""
        else:
            self.log("verify", f"doesn't open in a browser yet: {bad}" if bad else "opens in a browser, on a computer and on a phone" + (f", with {len(new)} new error{'s' * (len(new) != 1)}" if new else ""), tid, sha=sha)
        return None, words

    async def looked_before(self, base: str) -> dict | None:
        """How the product was without this work, so that nobody is blamed for what was there already."""
        if (have := self.album.have.get(base)) or base in self.s.setdefault("unopened", []):
            return have
        async with self.looking:
            wt = self.home / "_before"
            try:
                await self.copy(wt, base)
                now = await self.open(wt)
            finally:
                self.clear(wt)
        if now and now["seen"] and not now["seen"]["desk"]["why"] and not now["seen"]["phone"]["why"]:
            return self.album.keep(base, now["seen"])
        if not (now and now.get("blocked")):
            self.s["unopened"].append(base)
        return None

    async def opens_still(self, wt: Path, onto: str) -> bool:
        """Something was taken out of the project in this copy. Does it open all the same, if it did with it?"""
        now = await self.open(wt)
        if not now or now.get("blocked"):
            return True
        bad, _ = faults(now)
        if not bad:
            self.album.keep(g.out(wt, "rev-parse", "HEAD"), now["seen"])
        return not bad or not (was := await self.looked_before(onto)) or bool(was["says"])

    @staticmethod
    def in_the_way(now: dict) -> str:
        return (f"AgentOS couldn't open it in a browser, because `{now['how']['start']}` always wants the same port, and {now['blocked']}. Several versions run next to each other, so "
                "whatever listens should take its port from the environment variable PORT if that is set. Until it does, nobody sees what a change does to the pages before it's merged.")

    @staticmethod
    def in_words(now: dict, bad: str, new: list[str], was: dict | None) -> str:
        start, phone, lines = now["how"]["start"], now["seen"].get("phone"), []
        lines.append("AgentOS has opened it in a browser, on a computer and on a phone" + (f", started with `{start}`. " if start else ". ") +
                     (f"It doesn't work: {bad}." + ("" if was and not was["says"] else " There was nothing that opened before this, either.") if bad else "It comes up on both."))
        if bad and now["log"]:
            lines.append(f"What it printed:\n{now['log'][-2500:]}")
        if new:
            lines.append(f"Errors in the browser{' that were not there before' if was else ''}:\n" + "\n".join(f"- {e}" for e in new[:MOST]))
        if phone and not phone["why"] and (tight := small(phone)):
            lines.append(f"On a phone it {tight}." + (" It didn't fit before, either." if was and small(was) else ""))
        return "\n".join(lines)

    @contextlib.contextmanager
    def pictures(self, key: str, wt: Path, before: str = ""):
        """For as long as someone reviews it, the pictures lie in the folder they look at. Yields what to tell them about these."""
        shots = [*self.shots.get(key, ())]
        if shots and before and (old := self.album.picture(before, "desk")):
            shots.append(("before-computer.jpg", "how it was without this work, on a computer", old))
        with self.laid_out(wt, shots) as says:
            yield says

    @contextlib.contextmanager
    def laid_out(self, wt: Path, shots):
        """The same for any pictures: (the file, what it shows, the picture)."""
        place, mine = wt / PICTURES, []
        try:
            if shots and not place.is_symlink() and not place.exists():
                place.mkdir()
                for name, _, data in shots:
                    (place / name).write_bytes(data)
                    mine.append(place / name)
            yield "\n".join(f"- {PICTURES}/{name}: {says}" for name, says, _ in shots) if mine else ""
        finally:
            for path in mine:
                path.unlink(missing_ok=True)
            if mine:
                with contextlib.suppress(OSError):
                    place.rmdir()

    def pictured(self, t: dict, sha: str) -> None:
        """What was merged looks exactly like what we have looked at, so those are the pictures of this version too."""
        look = (t.get("look") or {}).get("sha", "")
        self.same_look(look, sha)

    def same_look(self, of: str, sha: str) -> None:
        """If nothing in between shows, the pictures of one version are also those of the other."""
        with contextlib.suppress(g.GitError, OSError):
            if "only" in self.album.have.get(sha, ()):  # it was opened just like that before it went in
                self.album.same(sha, sha)
            elif of in self.album.have and sha not in self.album.have and self.same_to_see(of, sha):
                self.album.same(of, sha)

    def same_to_see(self, a: str, b: str) -> bool:
        """Nobody who uses the product sees a difference between these two versions."""
        return all(W.UNSEEN.search(f) for f in g.out(self.root, "diff", "--name-only", a, b).splitlines())

    async def open_result(self, wt: Path) -> str:
        """Everything together, the way people will open it. For the last review, which decides what it means if that doesn't work."""
        if not (now := await self.open(wt)):
            return ""
        if now.get("blocked"):
            self.log("verify", f"the combined result can't be opened in a browser for now: {now['blocked']}")
            return self.in_the_way(now)
        sha, (bad, errors) = g.out(wt, "rev-parse", "HEAD"), faults(now)
        self.keep_look(WHOLE, sha, now)
        self.s["opens"] = {"sha": sha, "says": bad, "errors": errors[:MOST], "t": round(time.time(), 1)}
        self.log("verify", f"FAILED: the combined result doesn't open in a browser: {bad}" if bad else
                 "the combined result opens in a browser, on a computer and on a phone" + (f", with {len(errors)} error{'s' * (len(errors) != 1)}" if errors else ""),
                 sha=sha, **({"tell": (notices.BAD, "The product doesn't open")} if bad else {}))
        return f"In a browser: {self.in_words(now, bad, errors, None).replace(' There was nothing that opened before this, either.', '')}" + (
            "\nPeople will open it in exactly this way. So if that is what was asked for, it isn't done while it doesn't open." if bad else "")
