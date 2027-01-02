"""The project as it grows: one version after another, each a task's work on top of the last.

A task's work goes in as soon as it passes its own check and opens in a browser, so that the others can build on it and the user can see it. The orchestrator's
tests and its review follow while everyone goes on working, and bring what they change with them. Nothing leaves here for the user's branch before they are through.

Tasks line up to be merged. Whoever is first gets everyone else's work, and its checks run again on exactly what is about
to become the project. So every version is known to work as far as its checks can tell, and there is always one to go back to."""

from __future__ import annotations

import asyncio
import contextlib
import difflib
import json
import re
import secrets
import time
from pathlib import Path

from . import audit, notices, system
from . import gitops as g
from . import prompts as P
from .faults import RunFailed
from .hiring import requests
from .place import head_start, know
from .talks import OPEN

UNDONE = "undone: the project went back to an earlier version"
SHOWN = 12_000  # characters of a resolved conflict that you get to see
OUT = "out"  # what a version is that takes a task's work out again
ASK = "ways"  # the kind of question about several ways to do the same thing
WANTED = ("the user wants the conflict resolved differently", "the user wants it changed")  # reasons that don't count as failing


def enter(t: dict, status: str) -> None:
    """A task's status changes. When it did is kept, for the timeline."""
    t["status"] = status
    past = t.setdefault("phases", [])
    if not past or past[-1][0] != status:
        past.append([status, round(time.time(), 1)])


def there(t: dict) -> bool:
    """Is its work in the product? That can be before it's tested and approved, and others can build on it all the same."""
    return t.get("status") == "done" or bool(t.get("sha"))


class Mainline:
    """Part of the Orchestrator, which has the state, the settings and everything that talks to a model."""

    def begin(self) -> None:
        for key in ("commits", "queue", "asks"):
            self.s.setdefault(key, [])
        self.s.setdefault("clean", {})  # does the merged project pass its check and its linters? Missing: nobody looked yet
        self.line: dict[str, asyncio.Future] = {}
        self.merging = ""
        self.answers: dict[str, asyncio.Future] = {}
        self.looking = asyncio.Lock()
        self.leaving: set[str] = set()  # tasks whose work is being taken out again
        self.paused = False

    # ---- the merge queue -------------------------------------------------------------------------

    def move_up(self) -> None:
        """If nobody is merging, let in whoever the most work is waiting for. What only adds to work that is in already comes after that."""
        waiting = [i for i, f in self.line.items() if not f.done()]
        if not self.merging and waiting:
            self.merging = max(waiting, key=lambda i: (not there(self.task(i) or {}), self.rest.get(i, 0)))
            self.line[self.merging].set_result(None)
            waiting.remove(self.merging)
        self.s["queue"] = [*([self.merging] if self.merging else []), *waiting]
        self.store.save()

    @contextlib.asynccontextmanager
    async def turn(self, t: dict):
        """Wait in line to merge. Only one task is at it at a time."""
        self.line[t["id"]] = asyncio.get_running_loop().create_future()
        self.move_up()
        if self.merging != t["id"]:
            self.log("step", f"in line to be merged, behind {(self.task(self.merging) or t)['title']}", t["id"], lead=True)
        try:
            await self.line[t["id"]]
            yield
        finally:
            del self.line[t["id"]]
            if self.merging == t["id"]:
                self.merging = ""
            self.move_up()

    @staticmethod
    async def to_the_end(work, *args):
        """Git can't be interrupted halfway: whoever comes next would find it still at it. So let it finish, then stop."""
        job = asyncio.create_task(asyncio.to_thread(work, *args))
        try:
            return await asyncio.shield(job)
        except asyncio.CancelledError:
            await asyncio.gather(job, return_exceptions=True)
            raise

    def early(self, t: dict) -> bool:
        """Does it go in before the orchestrator has tested and approved it? Not if the user wants to see it first, or how a conflict was resolved."""
        return self.cfg.run["merge"] == "early" and not there(t) and not self.held(t) and not (t.get("clash") and self.asks_about(t))

    def adds(self, t: dict, files: list[str]) -> str:
        """What a commit is, of a task whose work is in already."""
        return "tests" if {*files} <= {*(t["tests"] or {}).get("paths", ()), *t.get("mends", ())} else "corrections"

    def message_for(self, t: dict, wt: Path, base: str) -> str:
        """The commit message. What is added to a task later says so, in the way the first one was written."""
        if not t.get("sha"):
            return t["commit"]
        what = self.adds(t, g.touched(wt, base))
        if m := re.match(r"\w+(\([^()]*\))?!?: (.+)", t["commit"], re.S):
            return f"{'test' if what == 'tests' else 'fix'}{m[1] or ''}: {m[2]}"
        first, *rest = t["commit"].split("\n", 1)
        return "\n".join([f"{first.rstrip(' .:')}: {what}", *rest])

    async def merge(self, t: dict, wt: Path, branch: str, base: str):
        """Merge work, once its checks pass on top of everything merged before it.
        None when merged, else (reason, detail, conflicted files)."""
        integ = self.s["integ"]
        self.set(t, "merging")
        async with self.turn(t):
            onto = g.out(self.root, "rev-parse", integ)
            result, info = await self.to_the_end(g.stage, wt, branch, integ, self.message_for(t, wt, base), self.s.get("authors", {}).get(t.get("by")))
            if result == "conflict":
                self.clash(t, wt, info, base)
                return ("it conflicts with work merged in the meantime",
                        "The other work has been merged into your checkout and these files have conflict markers:\n" +
                        "\n".join(info) + "\nResolve them so that both sides' intent survives.", info)
            if result == "hook":
                return "the repository's commit hook rejected it", info, []
            if problem := await self.recheck(t, wt, base, onto):
                return *problem, []
            job = asyncio.create_task(asyncio.to_thread(g.advance, self.integ_wt, branch))
            try:
                sha = await asyncio.shield(job)
            except asyncio.CancelledError:
                # Too late to stop it, so record what really happened.
                self.merged(t, await job, onto)
                if t.get("approved"):
                    self.finish(t)
                raise
            self.merged(t, sha, onto)
            return None

    async def recheck(self, t: dict, wt: Path, base: str, onto: str) -> tuple[str, str] | None:
        """The same checks once more, if others' work came in since they ran. And the project's own check, which has to
        keep passing once it does: the work that breaks it isn't merged."""
        together = "The others' work is now merged into your checkout, so you can see it there.\n"
        plan, tid = self.s["plan"], t["id"]
        tested = self.tested(t) == g.where(wt)[1]
        if base != onto and not tested:
            if any(audit.manifest(f) for f in g.out(wt, "diff", "--name-only", base, onto).splitlines()):
                await self.install(wt, tid)
            if t["verify"]:
                ok, tail = await self.sh(t["verify"], wt, "check", tid)
                g.scrub(wt)
                if not ok:
                    return "its check command fails together with work merged in the meantime", f"{together}$ {t['verify']}\n{tail}"
            if t["tests"] and t["tests"]["paths"]:
                ok, report = await self.run_tests(t, wt)
                g.scrub(wt)
                self.set(t, "merging")
                if not ok:
                    return "the orchestrator's tests fail together with work merged in the meantime", together + report
            if problem := (await self.look_at(t, wt, onto, together=True))[0]:
                return problem[0], together + problem[1]
            if problem := await self.stays_clean(t, wt, "lint"):
                return problem
        left = self.minutes_left()
        t["works"] = None  # nobody could tell
        if plan["verify"] and (left is None or left > 3):
            t["works"] = False
            if problem := await self.stays_clean(t, wt, "verify"):
                return problem[0], together + problem[1]
            t["works"] = t["clean"]["verify"]
        return None

    def tested(self, t: dict) -> str:
        """The exact files that this task's tests last passed on."""
        last = next((c for c in reversed(self.s["checks"]) if c["task"] == t["id"] and c["what"] == "tests"), None)
        return last["tree"] if last and last["ok"] and not last["loose"] else ""

    def merged(self, t: dict, sha: str, onto: str) -> None:
        """Write down the new version, and how it did."""
        if how := self.own_way(t):  # the product is a different one from now on, so it's started differently
            know(self.root, start=how["start"], setup=how["setup"], t=time.time())
        what = self.adds(t, g.touched(self.integ_wt, onto, sha)) if t.get("sha") else ""
        if not what:
            t["onto"] = onto
        t["sha"] = sha
        t["exact"] = bool(t["tests"] and t["tests"]["paths"]) and self.tested(t) == g.out(self.integ_wt, "rev-parse", f"{sha}^{{tree}}")
        self.s["clean"].update(t.pop("clean", {}))
        self.pictured(t, sha)
        self.share_mends(t)
        t.pop("clash", None)
        works = t.pop("works", None)
        if sha != onto:  # else everything it did was there already
            tested = t["exact"] or not (t["tests"] and t["tests"]["paths"])
            good = tested and works is not False
            if good and (not t.get("approved") or any(there(o) and o["status"] != "done" for o in self.s["tasks"] if o is not t)):
                good = None  # nobody knows yet, because something in it is still being tested
            self.version(sha, onto, f"{t['title']}{what and ': '}{what}", t["id"], good, t.get("from", ""), what, good is None)
        t["from"] = sha

    def version(self, sha: str, onto: str, title: str, task: str, good: bool | None, start: str = "", what: str = "", open: bool = False) -> None:
        """`good` is None if nothing was run on this one by itself, or if it's still `open`. `what` is for commits that only add something to work that is in already."""
        self.same_look(onto, sha)
        self.s["commits"].append({"sha": sha, "parent": onto, "from": start or onto, "title": title, "task": task, "t": round(time.time(), 1),
                                  "good": good, "whole": False, "undone": False, **({"what": what} if what else {}), **({"open": True} if open else {})})

    @staticmethod
    def inside(versions: list[dict]) -> set[str]:
        """The tasks whose work is in the last of these versions."""
        have: set[str] = set()
        for c in versions:
            (have.discard if c.get("what") == OUT else have.add)(c["task"])
        return have

    def weigh(self) -> None:
        """A version is known to work once everything in it has been approved, unless something of that had to be corrected after it."""
        have = self.versions()
        for i, c in enumerate(have):
            if c.get("open"):
                inside, later = self.inside(have[:i + 1]), {x["task"] for x in have[i + 1:] if x.get("what") == "corrections"}
                if all(t["status"] == "done" for t in self.s["tasks"] if t["id"] in inside):
                    c.pop("open")
                    c["good"] = not inside & later or None
                    if inside & later:
                        c["mended"] = True

    # ---- out again ---------------------------------------------------------------------------------

    def built_on(self, t: dict) -> bool:
        """Has anyone who needs this work begun?"""
        return any(t["id"] in {*o["depends_on"], *o.get("after", ())} and (there(o) or o["started"] and o["status"] in OPEN) for o in self.s["tasks"] if o is not t)

    async def give_up(self, t: dict) -> None:
        """Nobody goes on with this, and it was never approved. All of it stays on its branch. What is in the product already comes out again, unless others need it there.
        Then it's for the last review to say what becomes of it."""
        self.hands_off(t)
        self.keep_partial(t)
        if not t.get("sha"):
            return
        self.leaving.add(t["id"])
        try:
            async with self.turn(t):
                why = "others have built on it" if self.built_on(t) else await self.take_out(t)
        except (RunFailed, g.GitError, OSError) as e:
            why = f"it couldn't be taken out: {e}"
        finally:
            self.leaving.discard(t["id"])
        if why:
            t["stays"] = why
            self.log("warn", f"it was never approved, but it stays in the product, because {why}. The last review decides what becomes of it", t["id"])

    async def take_out(self, t: dict) -> str:
        """Returns why it has to stay, or nothing once it's out. This happens in a copy, so that nothing is lost if it's cut off."""
        have, wt = self.versions(), self.home / "_out"
        mine = [c for c in have if c["task"] == t["id"]]
        mine = mine[max((i + 1 for i, c in enumerate(mine) if c.get("what") == OUT), default=0):]
        if not mine:  # everything it did was there already
            t.update(sha="", approved="", ours=False)
            return ""
        onto = g.out(self.root, "rev-parse", self.s["integ"])
        try:
            self.clear(wt)
            await self.to_the_end(g.add_copy, self.root, wt, onto)
            title = t["commit"].splitlines()[0]
            sha = await self.to_the_end(g.take_out, wt, [c["sha"] for c in reversed(mine)], f'Revert "{title}"', self.s.get("authors", {}).get(t.get("by")))
            if not sha:
                return "what was merged after it changes the same places"
            g.copy_files(self.root, wt, self.cfg.project["copy"])
            await self.install(wt, t["id"])
            if why := await self.misses(t, wt, onto, have[have.index(mine[0]) + 1:]):
                return why
            await self.without(t, wt, onto, sha, mine[0]["parent"])
        finally:
            self.clear(wt)
        await self.drop_ahead()
        return ""

    async def misses(self, t: dict, wt: Path, onto: str, later: list[dict]) -> str:
        """Why the project can't do without it, as far as commands and a browser can tell: something that came after it doesn't work any more."""
        check = self.s["plan"]["verify"]
        if check and self.s["clean"].get("verify"):
            ok, _ = await self.sh(check, wt, "check", t["id"])
            g.scrub(wt)
            if not ok:
                return f"the project's own check fails without it: {check}"
        for o in [o for o in self.s["tasks"] if o is not t and there(o) and o["id"] in {c["task"] for c in later} and o["tests"] and o["tests"]["paths"] and o["tests"]["passed"]]:
            self.place_tests(o, wt)
            ok, _ = await self.sh(o["tests"]["command"], wt, "check", t["id"])
            g.scrub(wt)
            if not ok:
                return f'the tests of "{o["title"]}" fail without it'
        return "" if await self.opens_still(wt, onto) else "the product doesn't open in a browser without it"

    async def without(self, t: dict, wt: Path, onto: str, sha: str, before: str) -> None:
        """The project without it is the newest version now. Once that has begun, it's written down, too."""
        async def move() -> None:
            s, branch = self.s, self.branch(t)
            await asyncio.to_thread(g.advance, self.integ_wt, sha)
            clean = s["clean"].get("verify")
            s.update(clean={"verify": True} if clean else {}, approved_sha="")
            if not any(c["task"] == "integration" for c in self.versions()):  # those tests were for everything together
                s["integration"] = None
            self.version(sha, onto, f"{t['title']}: taken out again", t["id"], None, what=OUT, open=clean is not False)
            self.same_look(before, sha)
            self.weigh()
            t.update(sha="", approved="", ours=False, kept_branch=branch)
            tests = self.all_tests(t)  # those for other work that were corrected along with it are as they were, too
            self.rewrite([{"path": p, "content": system.read(self.integ_wt / p)} for p in g.touched(self.integ_wt, onto) if p in tests and tests[p] is not t and (self.integ_wt / p).is_file()], t)
            fits = await asyncio.to_thread(g.keep_whole, wt, branch)
            self.log("step", f"out of the product again: {t['title']}. It was never approved. Its work is kept on {branch}" + ("" if fits else f", and the last changes to it, which don't fit any more, on {branch}-rest"),
                     t["id"], lead=True, sha=sha, tell=(notices.INFO, f"{t['title']} is out of the product again"))
        job = asyncio.create_task(move())
        try:
            await asyncio.shield(job)
        except asyncio.CancelledError:
            await asyncio.gather(job, return_exceptions=True)
            raise

    # ---- what was clean stays clean ----------------------------------------------------------------

    async def install(self, wt: Path, task: str = "", setup: str | None = None) -> None:
        """Setup again, because what the project depends on has changed. `setup` if it isn't done as in the plan."""
        if setup := self.s["plan"]["setup"] if setup is None else setup:
            ok, tail = await self.sh(setup, wt, "setup")
            g.scrub(wt)
            if not ok:
                self.log("warn", f"setup command failed, carrying on: {tail[-300:]}", task)

    async def stays_clean(self, t: dict, wt: Path, what: str) -> tuple[str, str] | None:
        """Run the project's check or linters on a task's work. A problem only if they passed without it."""
        command = self.s["plan"].get(what)
        if not command:
            return None
        ok, tail = await self.sh(command, wt, what, t["id"])
        g.scrub(wt)
        t.setdefault("clean", {})[what] = ok
        if ok:
            return None
        if not await self.was_clean(what):
            t["unclean"] = f"`{command}` fails, but it did before this work too:\n{tail[-1500:]}"
            return None
        name = "the linters" if what == "lint" else "the project's own check"
        self.log("verify", f"FAILED, and it passed before this work: {command}", t["id"], sha=self.s["checks"][-1]["sha"])
        return f"{name} passed before this work and {'fail' if what == 'lint' else 'fails'} with it", f"$ {command}\n{tail}"

    async def was_clean(self, what: str) -> bool:
        async with self.looking:
            if what not in self.s["clean"]:
                wt = self.home / "_before"
                try:
                    await self.copy(wt)
                    self.s["clean"][what] = (await self.sh(self.s["plan"][what], wt, what))[0]
                finally:
                    self.clear(wt)
            return self.s["clean"][what]

    async def copy(self, wt: Path, at: str = "", new: bool = False) -> None:
        """A fresh checkout of the merged project, with nothing left over from earlier work. `at` is for an earlier version of it. `new`: set up like on a computer that has nothing of it yet."""
        self.clear(wt)
        g.add_copy(self.root, wt, at or self.s["integ"])
        g.copy_files(self.root, wt, self.cfg.project["copy"])
        if not new and self.s["plan"]["setup"]:
            await self.to_the_end(head_start, self.root, wt, self.s["plan"]["setup"], self.box)
        await self.install(wt)

    async def inspect(self, t: dict, wt: Path, base: str) -> tuple[tuple[str, str] | None, str]:
        """What can be found without reading the code: (what has to be fixed first, notes for the reviewer)."""
        notes = []
        if any(audit.manifest(f) for f in g.changed(wt, base)):
            text, stop = await self.vulnerable(wt, base, t)
            if stop:
                return ("it adds dependencies with known security holes", "\n".join(stop) + "\n\nUse a version without them, or another package. If another "
                        "package pulls it in, update that one or override the version. Update the lock file too."), ""
            notes.append(text)
        t.pop("unclean", None)
        if problem := await self.stays_clean(t, wt, "lint"):
            return problem, ""
        if self.s["plan"].get("lint"):
            notes.append(t.pop("unclean", "") or f"`{self.s['plan']['lint']}` passed.")
        return None, "\n\n".join(filter(None, notes))

    async def vulnerable(self, wt: Path, base: str, t: dict | None = None) -> tuple[str, list[str]]:
        """Look the dependencies up. (what to tell the orchestrator, what has to go first)"""
        how, task = self.cfg.checks["vulnerabilities"], t["id"] if t else ""
        if how == "off":
            return "", []
        try:
            r = await asyncio.to_thread(audit.scan, wt, "HEAD", base)
        except audit.Unreachable as e:
            self.log("warn", f"the dependencies weren't checked for security holes: {e}", task)
            return f"The dependencies were NOT checked for known vulnerabilities: {e}", []
        if not t:
            self.s["audit"] = r
        if not r["checked"] and not r["unread"]:
            return "No dependency has an exact version in a lock file, so known vulnerabilities weren't looked up." if t else "", []
        found = r["found"]
        new = [v for v in found if v["new"]]
        if r["checked"]:
            self.log("audit", f"{len(new) or 'no'} known vulnerabilit{'y' if len(new) == 1 else 'ies'} in what was added" + (f", {len(found) - len(new)} from before" if len(found) > len(new) else "")
                     + f" ({r['checked']} dependencies checked)" + "".join(f"\n{audit.about(v)}" for v in new[:8]), task, lead=True)
        text = f"Dependencies: {r['checked']} exact versions looked up at osv.dev, {len(found)} known vulnerabilities, {len(new)} of them added by this work." + \
            "".join(f"\n- {'' if v['new'] else '(from before) '}{audit.about(v)}" for v in found[:20])
        if r["unread"]:
            text += f"\nThese couldn't be read: {', '.join(r['unread'])}"
        # Once for each, or work that can't do without it would never get in. After that the orchestrator decides. Malware never gets in.
        told = set(t.get("holes", [])) if t else set()
        stop = [v for v in found if v["stop"] and (v["malware"] or v["id"] not in told)] if how == "fix" else []
        if t and stop:
            t["holes"] = sorted(told | {v["id"] for v in stop})
        return text, [audit.about(v) for v in stop]

    async def coverage(self, wt: Path) -> tuple[bool, str]:
        """Which lines the tests run. (enough, what to tell the orchestrator)"""
        least, command = self.cfg.checks["min_coverage"], self.s["plan"].get("coverage")
        self.s.pop("coverage", None)
        if self.cfg.checks["coverage"] == "off" or not command and not least:
            return True, ""
        lines: audit.Lines = {}
        if command:
            before = audit.reports(wt)
            ok, tail = await self.sh(command, wt, "coverage")
            lines = audit.read_coverage(wt, [f for f, at in audit.reports(wt).items() if before.get(f) != at])
        new = audit.added(wt, self.s["base_sha"])
        total, ours = audit.share(lines), audit.share(lines, new)
        if total is None:
            why = "there is no command for it" if not command else f"`{command}` {'wrote no report that can be read' if ok else 'failed'}"
            self.log("warn", f"test coverage wasn't measured: {why}")
            return not least, f"Test coverage wasn't measured: {why}." + (f" At least {least:g}% is required." if least else "") + (f"\n{tail[-800:]}" if command else "")
        self.s["coverage"] = {"total": total, "new": ours, "gaps": audit.gaps(lines, new), "was": self.covered_before()}
        g.scrub(wt)
        enough = ours is None or ours >= least
        text = (f"Tests run {total:g}% of the code" + (f" (last time {self.s['coverage']['was']:g}%)" if self.s["coverage"]["was"] is not None else "")
                + (f", and {ours:g}% of the lines this run added" if ours is not None else "") + ("" if enough else f". At least {least:g}% of those is required") + ".")
        self.log("verify" if enough else "warn", text)
        return enough, text + ("\nNew lines no test runs:\n" + "\n".join(self.s["coverage"]["gaps"]) if self.s["coverage"]["gaps"] else "")

    def covered_before(self) -> float | None:
        """What the last run that measured it came to."""
        for path in sorted(self.store.path.parent.glob("*/state.json"), key=lambda p: p.stat().st_mtime, reverse=True):
            try:
                if path.parent != self.store.path and (c := json.loads(system.read(path)).get("coverage")):
                    return c["total"]
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                pass
        return None

    # ---- conflicts: an agent resolves them, you have the last word -----------------------------------

    def clash(self, t: dict, wt: Path, files: list[str], since: str) -> None:
        """Remember what a conflict looked like, so that how it was resolved can be shown."""
        others = {c["sha"]: c["title"] for c in self.s["commits"]}
        new = {"files": g.with_markers(wt, files), "with": [others[c] for c in g.who_touched(self.root, since, self.s["integ"], files) if c in others]}
        old = t.get("clash") or {"files": {}, "with": []}
        t["clash"] = {"files": {**new["files"], **old["files"]}, "with": [*dict.fromkeys([*old["with"], *new["with"]])]}

    def held(self, t: dict) -> bool:
        """Does the user want to see this one before it's merged?"""
        return not there(t) and t.get("hold", self.s["hold"])

    def asks_about(self, t: dict) -> bool:
        """Does the user want to see how a conflict was resolved before that goes in? About something they have pointed at, they have said what they want."""
        return self.cfg.run["conflicts"] != "auto" and not self.auto_approve and not t.get("pin")

    def hold(self, text: str, by: str = "") -> None:
        """{"task", "on"} from the window. Without a task it is about all of them."""
        try:
            d = json.loads(text)
            on, t = d["on"] is True, self.task(str(d["task"])) if d.get("task") else None
        except (ValueError, KeyError, TypeError, AttributeError):
            return
        if d.get("task") and (not t or t["status"] not in OPEN or there(t)):
            return
        if t:
            t["hold"] = on
        else:
            self.s["hold"] = on
            for x in self.s["tasks"]:
                x.pop("hold", None)
        who = by or "you"
        self.log("team", f"{who} will approve {'this' if t else 'each task'} before it's merged" if on else f"{who} left {'this' if t else 'merging'} to the orchestrator", t["id"] if t else "", by=by)
        self.store.save()

    async def agree(self, t: dict, wt: Path, base: str):
        """Show the work, or how a conflict was resolved, and wait for a yes. None if it can be merged."""
        clash, tid = t.get("clash"), t["id"]
        if not clash:
            return await self.permit(t, wt, base) if self.held(t) else None
        files = [*clash["files"]]
        if not self.asks_about(t):
            self.log("review", f"conflict in {', '.join(files)} resolved" + (", and it passes its tests and the review" if t.get("approved") else ""), tid, lead=True)
            t.pop("clash")
            return await self.permit(t, wt, base) if self.held(t) else None
        changes = "".join("".join(line if line.endswith("\n") else line + "\n" for line in difflib.unified_diff(
            was.splitlines(True), (system.read(wt / f) if (wt / f).is_file() else "").splitlines(True), f"{f} (both versions)", f"{f} (resolved)")) for f, was in clash["files"].items())
        if self.held(t):  # one question for both
            changes += "\n" + await asyncio.to_thread(self.shown, wt, base)
        ok, text, by = await self.question(t, {"files": files, "with": clash["with"], "diff": changes, "look": self.looks(t)}, f"changed the same lines of {', '.join(files)} as {' and '.join(clash['with']) or 'work merged before it'}. It's resolved, and passes its tests and "
                 "the review. Merge it?")
        self.log("review" if ok else "revise", f"{by or 'you'} {'approved how the conflict was resolved' if ok else 'want the conflict resolved differently'}"
                 + (f": {text}" if text else ""), tid, lead=True, by=by)
        if ok:
            t.pop("clash")
            return None
        return WANTED[0], (text or "They didn't say how. Look at what both sides were meant to do, and find another way.") + \
            f"\n\nThe conflict was in: {', '.join(files)}", files

    @staticmethod
    def shown(wt: Path, base: str) -> str:
        return g.out(wt, "diff", "--no-color", "--no-ext-diff", base, "HEAD")

    async def question(self, t: dict, ask: dict, says: str) -> tuple[bool, str, str]:
        """Ask the user something about a task that is ready to be merged. (yes, what they said, who)"""
        ask = {"id": secrets.token_hex(4), "task": t["id"], "t": round(time.time(), 1), **ask}
        if len(ask["diff"]) > SHOWN:
            ask["diff"] = ask["diff"][:SHOWN] + "\n[cut here: see the files for the rest]"
        self.answers[ask["id"]] = asyncio.get_running_loop().create_future()
        self.s["asks"].append(ask)
        self.set(t, "deciding")
        self.log("ask", says, t["id"], lead=True, ask=ask["id"])
        try:
            return await self.answers[ask["id"]]
        finally:
            del self.answers[ask["id"]]
            self.s["asks"].remove(ask)
            self.store.save()

    @staticmethod
    def looks(t: dict) -> dict:
        """Which pictures show the product with this work, and without it."""
        return {k: (t.get("look") or {}).get(k, "") for k in ("sha", "before")}

    async def permit(self, t: dict, wt: Path, base: str):
        """The user wanted to see this before it's merged. None if they agree."""
        files = await asyncio.to_thread(g.changed, wt, base)
        diff = await asyncio.to_thread(self.shown, wt, base)
        ok, text, by = await self.question(t, {"files": files, "with": [], "diff": diff, "hold": True, "look": self.looks(t)},
                                           f"is ready: it passes its tests and the review, and changes {len(files)} file{'s' * (len(files) != 1)}. Merge it?")
        self.log("review" if ok else "revise", f"{by or 'you'} {'approved it' if ok else 'want it changed'}" + (f": {text}" if text else ""), t["id"], lead=True, by=by)
        if ok:
            return None
        return WANTED[1], text or "They didn't say what. Look at it again with the goal in mind, and say in your note what you changed.", []

    def answer(self, text: str, by: str = "") -> None:
        """{"id", "ok", "text"}, from the window or the terminal. About another agent there can be a "model" and an "effort" for it too."""
        try:
            d = json.loads(text)
            if a := next((a for a in requests(self.s) if a["id"] == d.get("id")), None):
                return self.answer_request(a, d.get("ok") is True, str(d.get("text") or "").strip()[:4000], by, str(d.get("model") or ""), effort=d.get("effort"))
            if a := next((a for a in self.s["asks"] if a.get("kind") == ASK and (a["id"] == d.get("id") or a["group"] == d.get("group"))), None):
                return self.choose_way(a, d, by)
            if d.get("group") and not d.get("id"):  # they pick one of several versions before any of them is finished
                return self.choose_way({"group": str(d["group"]), "turn": ""}, d, by)
            asked = self.answers.get(str(d.get("id")))
            if asked and not asked.done():  # else someone was quicker
                asked.set_result((d.get("ok") is True, str(d.get("text") or "").strip()[:4000], by))
        except (ValueError, AttributeError):
            pass

    # ---- going back --------------------------------------------------------------------------------

    def versions(self) -> list[dict]:
        """The project's versions that still count, oldest first."""
        return [c for c in self.s["commits"] if not c["undone"]]

    def last_good(self) -> dict | None:
        return next((c for c in reversed(self.versions()) if c["good"]), None)

    def earlier(self) -> list[dict]:
        """Those before the one you have. Tests that were added since don't make another product of it."""
        have = self.versions()
        while have and have.pop().get("what") == "tests":
            pass
        return have

    def find_version(self, name: str) -> dict:
        """By the start of its commit, or the last good one before the current. Raises ValueError."""
        have = self.versions()
        if not name:
            found = [c for c in self.earlier() if c["good"]][-1:]
            if not found:
                raise ValueError("there is no earlier version whose checks passed")
        else:
            found = [c for c in have if len(name) >= 4 and c["sha"].startswith(name.lower())]
            if len(found) != 1:
                raise ValueError(f"no version called {name}. There is: {', '.join(c['sha'][:7] for c in have) or 'none yet'}")
        if found[0] not in self.earlier():
            raise ValueError("that is the version you have")
        return found[0]

    def go_back(self, to: dict) -> list[dict]:
        """Take the project back to an earlier version. Nothing may be running. Returns the undone tasks."""
        s, have = self.s, self.versions()
        stays, after = have[:have.index(to) + 1], have[have.index(to) + 1:]
        inside = self.inside(stays)
        undone = [t for t in s["tasks"] if t["id"] in self.inside(have) - inside and there(t)]
        n = 1 + sum(1 for b in g.out(self.root, "for-each-ref", "--format=x", f"refs/heads/agentos/{s['id']}/undone-*").splitlines())
        keep = f"agentos/{s['id']}/undone-{n}"
        g.git(self.root, "branch", keep, s["integ"])
        for t in undone:  # what was still being changed about it isn't in there
            self.keep_partial(t)
        moved = []
        for t in s["tasks"]:  # unfinished work built on what goes away has to come along
            wt = self.home / t["id"]
            if t["status"] in OPEN and t not in undone and (wt / ".git").exists():
                base = g.collapse(wt, self.branch(t), s["integ"])
                if not g.contains(self.root, to["sha"], base):
                    moved.append((t, wt, base))
        g.scrub(self.integ_wt)
        g.git(self.integ_wt, "reset", "--hard", to["sha"])
        for t, wt, base in moved:
            try:
                files = g.carry_over(wt, self.branch(t), base, to["sha"])
            except g.GitError as e:
                self.log("warn", f"its unfinished work doesn't fit the earlier version, so it starts again: {e}", t["id"])
                files = []
            t["from"] = to["sha"]
            t["told"] = "The project went back to an earlier version, so work of others that you built on may be gone. Your own changes are still in your checkout."
            if files:
                self.clash(t, wt, files, base)
                t["marks"] = files
                t["told"] += " These files have conflict markers to resolve:\n" + "\n".join(files)
        for c in after:
            c["undone"] = True
        for t in undone:
            enter(t, "cancelled")
            t.update(error=UNDONE, kept_branch=t["kept_branch"] or keep, sha="", approved="", ours=False, session=None, started=False, fix="", revisions=0, conflicts=0, handovers=0, tried=[])
        s.update(approved_sha="", integration=None, qa=None, clean={}, result="" if s["ended"] else s["result"])
        for t in [t for t in s["tasks"] if t["id"] in inside]:
            t["sha"] = next(c["sha"] for c in reversed(stays) if c["task"] == t["id"])
            if t["status"] == "done" and any(c["task"] == t["id"] and c.get("what") == "corrections" for c in after):  # it was only approved with these
                enter(t, "pending")
                t.update(approved="", ours=True, revisions=0, conflicts=0, handovers=0, tried=[])
        # Tests come after the work they are for, so those of work that stays can be gone with the rest.
        if lost := [f for t in s["tasks"] if t["status"] == "done" for f in self.test_files(t) if not (self.integ_wt / f["path"]).exists()]:
            self.keep_tests(lost, "Add tests", "Tests of what was kept")
        if s["status"] == "done":
            s["status"] = "partial"
        self.log("rollback", f"back to {to['title']} ({to['sha'][:7]}). Undone: {', '.join(c['title'] for c in after if c.get('what') != 'tests')}. That work is kept on {keep}", lead=True)
        self.store.save()
        return undone

    async def undo(self, name: str, by: str = "") -> None:
        """The user wants an earlier version back, in the middle of a run."""
        async with self.one_at_a_time:
            try:
                to = self.find_version(name)
            except ValueError as e:
                self.log("warn", f"nothing was undone: {e}")
                return
            self.paused, going = True, [t for t in self.s["tasks"] if t["id"] in self.leaving & self.jobs.keys()]
            try:
                for t in [t for t in self.s["tasks"] if t["id"] in self.jobs]:
                    await self.interrupt(t, "the project goes back to an earlier version")
                undone = self.go_back(self.find_version(to["sha"]))  # it may have been merged while we were stopping it
            except (ValueError, g.GitError) as e:
                self.log("warn", f"nothing was undone: {e}")
                return
            finally:
                self.paused = False
                for t in [t for t in going if t.get("sha")]:
                    self.see_off(t)
            if undone:
                await self._steer(dict.fromkeys(map(self.boss, undone), f"I took the project back to the version \"{to['title']}\", which undid: {', '.join(t['title'] for t in undone)}. The status of these tasks says so, "
                                  "and what depends on them is blocked. Add new tasks for whatever the goal still needs, in a way that avoids what went wrong. "
                                  "If you can't tell what I had against it, say so and ask."), True, by)

    def sweep_branches(self) -> None:
        """Delete what earlier runs left behind, but only what can't be missed: they have landed, and the work is in your branch."""
        def over(run: str) -> bool:
            try:
                return run != self.s["id"] and bool(json.loads(system.read(self.store.path.parent / run / "state.json"))["landed"])
            except (OSError, ValueError, KeyError, TypeError):
                return False
        old = [p for p in self.home.parent.glob("*") if p.is_dir() and over(p.name)] if self.home.parent.exists() else []
        for wt in [w for p in old for w in p.iterdir() if (w / ".git").exists()]:
            if g.contains(self.root, "HEAD", g.where(wt)[0]) and not g.where(wt)[2]:
                g.remove_worktree(self.root, wt)
        for name in (gone := g.finished_branches(self.root, over)):
            g.delete_branch(self.root, name)
        if gone:
            self.log("step", f"cleaned up {len(gone)} branch{'es' * (len(gone) != 1)} of earlier runs, whose work is already in yours")


def editions(commits: list[dict]) -> list[dict]:
    """The versions as people get to see them, oldest first. Tests that came in after the work they are for don't make another product of it, so what they say about it counts for
    the version before."""
    out: list[dict] = []
    onto: dict[str, str] = {}
    for c in commits:
        parent = onto.get(c["parent"], c["parent"])
        if c.get("what") != "tests":
            out.append(dict(c))
            continue
        onto[c["sha"]] = parent
        last = next((x for x in out if x["sha"] == parent), None)
        if last and not c["undone"]:
            last["whole"] = last["whole"] or c["whole"]
            if c["good"] and last["good"] is None:
                last["good"] = True
                last.pop("open", None)
    return out


def listing(versions: list[dict]) -> str:
    return "\n".join(f"- {c['sha'][:7]}: {c['title']}" for c in versions)
