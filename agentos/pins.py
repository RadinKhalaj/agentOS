"""Pointing at something in the running product and saying what should change. That is a task of its own which needs no plan: whoever built that part does it
if they are free, and it goes first. It's tested and checked like everything else, but in one go, so that a small wish stays a matter of minutes.

If someone would rather choose than explain, several models do the same thing in different ways at the same time, and the one they pick is merged.
"""
from __future__ import annotations

import asyncio
import json
import re
import secrets
import time
from pathlib import Path

from . import gitops as g
from . import notices
from . import prompts as P
from . import system
from .config import LEADERS
from .leads import listed
from .mainline import ASK, WANTED
from .place import UNSEEN
from .talks import LEAD, OPEN, YOU

WAYS = (2, 3)
HANDS, EXTRA = 3, 2  # agents that join for this at most, and how many more may work at once because of it
QUICK = ("sonnet", "neon", "swift")  # good at small, visible things, and fast. Otherwise whoever is there
TOUCH, DESIGNS = "touch-up", "designer"
LONG = {"page": 300, "title": 200, "kind": 40, "words": 200, "selector": 600, "html": 1200, "looks": 400, "file": 400, "component": 200, "sha": 64}
# Names of classes that say nothing about where something comes from, because everything uses them.
COMMON = re.compile(r"\d|[:\[\]/.]|^(flex|grid|block|inline|hidden|items|justify|self|text|font|bg|border|rounded|shadow|p[xytrbl]?|m[xytrbl]?|gap|space|w|h|max|min|absolute|relative|fixed|sticky|transition|ease|duration|hover|focus|dark|container|wrapper|active|open)(-|$)")


class Pointed(Exception):
    """The user wants something else changed, so the last checks of everything can wait until that is in."""


def tidy(text: str) -> dict:
    """What someone pointed at and what they said about it, without anything that doesn't belong. Raises ValueError."""
    try:
        d = json.loads(text)
        raw, said, ways = d.get("pin") or {}, " ".join(str(d.get("text") or "").split())[:4000], d.get("ways")
        line = lambda key, most: re.sub(r"[\x00-\x1f\x7f]+", " ", str(raw.get(key) or "")).strip()[:most]
        numbers = lambda key, n: [round(float(x)) for x in raw[key]] if isinstance(raw.get(key), list) and len(raw[key]) == n else []
        pin = {**{k: line(k, n) for k, n in LONG.items()}, "box": numbers("box", 4), "view": numbers("view", 2), "size": "phone" if raw.get("size") == "phone" else "desk"}
    except (ValueError, TypeError, AttributeError, OverflowError):
        raise ValueError("that can't be read") from None
    ways = ways if ways in WAYS else 1
    if not said and ways == 1:
        raise ValueError("say what should change about it")
    if not pin["page"].startswith("/"):
        pin["page"] = "/"
    return {**pin, "text": said, "ways": ways}


def what(pin: dict) -> str:
    """What they pointed at, in a few words."""
    what = pin["kind"] or "part"
    return ("the page" if what == "page" or not pin["selector"] else f"the {what} \"{pin['words'][:60]}\"" if pin["words"] else f"a{'n' * (what[0] in 'aeiou')} {what}") + (f" on {pin['page']}" if pin["page"] != "/" else "")


def terms(pin: dict) -> list[tuple[str, int]]:
    """What to look for in the source to find out where it comes from, and how much each says."""
    tag = (re.match(r"<[^>]*>", pin["html"]) or [""])[0]
    found = lambda name: (re.search(rf'\b{name}="([^"]+)"', tag) or ["", ""])[1]
    out = [(pin["words"].rstrip("… "), 3)] if 2 < len(pin["words"]) <= 90 else [(pin["words"][:40], 3)] if pin["words"] else []
    out += [(found(k), 3) for k in ("id", "data-testid", "placeholder", "aria-label", "alt")]
    out += [(found("src").split("?")[0].rsplit("/", 1)[-1], 2), (found("href"), 1)]
    out += [(c, 1) for c in found("class").split() if len(c) > 3 and not COMMON.search(c)][:4]
    return [*{t: (t, n) for t, n in reversed(out) if len(t) > 2}.values()][::-1][:8]


def choice(t: dict) -> bool:
    """Is it one of several ways to do the same thing, and the user hasn't picked one yet? If it doesn't work out there are others, so nobody waits for it, and it waits for nobody."""
    return bool(t.get("way")) and not t["way"]["picked"]


class Pins:
    """Part of the Orchestrator, which has the state, the settings and everything that talks to a model."""

    def ready_to_point(self) -> None:
        self.pointed = asyncio.Event()
        self.picks: dict[str, asyncio.Future] = {}  # by task: the user's word about this way of doing it
        self.s.setdefault("pins", [])  # from before the work has started

    # ---- what they want becomes work ---------------------------------------------------------------

    def point(self, text: str, by: str = "") -> None:
        """Someone pointed at something and said what should change."""
        self.pointed.clear()
        try:
            pin = tidy(text)
        except ValueError as e:
            return self.log("warn", f"nothing was changed: {e}")
        pin.update(n=self.number(), by=by)
        self.chat(YOU, pin["text"] or f"Show me {pin['ways']} ways to do this.", by, pin={k: pin[k] for k in ("n", "kind", "words", "page", "ways")})
        if self.s["status"] != "running":  # there is a plan to agree to first, and the tasks can still change
            self.s["pins"].append(pin)
            self.chat(LEAD, "I'll have that done as soon as the work starts.")
            return
        self.pinned(pin)

    def number(self) -> int:
        return 1 + max((p["n"] for p in [*self.s["pins"], *(t["pin"] for t in self.s["tasks"] if t.get("pin"))]), default=0)

    def pinned(self, pin: dict) -> None:
        """Hand it out."""
        by, where = pin["by"], self.traces(pin)
        wish = f"\n\nLater request from the user, about {what(pin)}: {self.signed(pin['text'] or 'something better', by)}"
        if wish not in self.s["goal"] and (self.s["tasks"] or not self.s.get("quick")):  # else the goal is just that
            self.s["goal"] += wish
        title = pin["text"][:1].upper() + pin["text"][1:60].rstrip(" .,") + ("…" if len(pin["text"]) > 60 else "") if pin["text"] else f"A better {pin['kind'] or 'page'}"
        rest = {"pin": pin, "by": by, "difficulty": "easy", "minutes": 4, "round": self.s["round"]}
        if pin["ways"] == 1:
            m = self.hand([f for f, _ in where])
            t = new_task(f"pin-{pin['n']}", title, P.pinned(pin, what(pin), where), owner=m["id"], agent=m["agent"], **rest)
            self.add_pin(t, m)
        else:
            group, m = f"pin-{pin['n']}", self.hand([], True)
            on = self.different(pin["ways"], self.led_by(m))
            self.log("step", f"{m['role']} does it in {pin['ways']} ways at the same time, on {listed(on)}: {title}")
            for i, name in enumerate(on):
                t = new_task(f"{group}-{'abc'[i]}", f"{title}, way {i + 1}", P.pinned(pin, what(pin), where, i), owner=m["id"], agent=name, **rest,
                             way={"group": group, "n": i + 1, "of": pin["ways"], "ready": False, "picked": False})
                t["commit"] = title
                self.add_pin(t, m, False)
        self.store.save()

    def add_pin(self, t: dict, m: dict, says: bool = True) -> None:
        if self.several():
            self.place(t, m, self.led_by(m)[0])
        self.s["tasks"].append(t)
        if says:
            self.log("step", f"{m['role']} takes it", t["id"], t["agent"])

    def traces(self, pin: dict) -> list[tuple[str, str]]:
        """Where in the source it may come from: (file, the line that says so), the most likely first."""
        have, ref = {*g.out(self.root, "ls-tree", "-r", "--name-only", self.s["integ"]).splitlines()}, self.s["integ"]
        out: dict[str, list] = {}
        parts = re.sub(r"(:\d+){1,2}$", "", pin["file"]).replace("\\", "/").split("/")
        if its := next((p for i in range(len(parts)) if (p := "/".join(parts[i:])) in have), ""):  # the framework knows, but from where it runs
            line = re.search(r":(\d+)(:\d+)?$", pin["file"])
            out[its] = [99, f"{its}:{line[1]}" if line else its]
        made = [(f"(function|class|const|let|var) +{name}", weight) for name, weight in zip(re.findall(r"[A-Za-z_]\w{2,}", pin["component"].replace(" in ", " ")), (5, 2))]
        for how, term, weight in [*(("-F", *x) for x in terms(pin)), *(("-wE", *x) for x in made)]:  # not every computer's git knows \b
            hits = set()  # once in a file says as much as a hundred times
            for hit in g.git(self.root, "grep", "-n", "-I", how, "-e", term, ref, "--", check=False).stdout.splitlines():
                file, _, rest = hit.removeprefix(f"{ref}:").partition(":")
                if file not in hits and len(hits) < 30 and file in have and not UNSEEN.search(file) and not re.search(r"(^|/)(dist|build|vendor|node_modules)/|[.-]lock\b|lock\.(json|yaml)$|\.min\.", file):
                    hits.add(file)
                    had = out.setdefault(file, [0, file])
                    had[0] += weight
                    had[1] = f"{file}:{' '.join(rest.split())[:160]}" if had[1] == file else had[1]
        return [(f, says) for f, (_, says) in sorted(out.items(), key=lambda x: -x[1][0])[:4]]

    def different(self, n: int, leads=()) -> list[str]:
        """Models for n agents that do the same thing, from as many vendors as there are, because they see things differently."""
        able = [x for x in dict.fromkeys([*LEADERS, *self.agents]) if x in self.able(leads)] or self.staff(leads)
        first = {self.agents[x].resolve_cli(): x for x in reversed(able)}
        line = [x for x in able if x in first.values()] + [x for x in able if x not in first.values()]
        return [line[i % len(line)] for i in range(n)]

    def hand(self, files: list[str], ways: bool = False) -> dict:
        """Who does it: whoever worked on that file last, if they are free. Else anyone who is, else one more for just such things, else whoever has the least to do."""
        busy = {self.task(i)["owner"] for i in self.jobs} | self.talks.busy() | {t["owner"] for t in self.s["tasks"] if t.get("pin") and t["status"] in OPEN}
        free = [m for m in self.crew() if m["id"] not in busy and m["agent"] in self.able(self.led_by(m))]
        if not ways:  # who shows several ways does nothing else
            for c in reversed([c for c in self.versions() if c["task"]]):
                t = self.task(c["task"])
                if t and (m := next((m for m in free if m["id"] == t["owner"]), None)) and {*files[:2]} & {*g.out(self.root, "diff", "--name-only", c["parent"], c["sha"]).splitlines()}:
                    return m
            if free or (back := self.from_before(files) if not self.crew() else None):
                return min(free, key=self.load) if free else back
        mine = [m for m in self.crew() if re.fullmatch(rf"{re.escape(DESIGNS if ways else TOUCH)}(-\d+)?", m["id"])]
        if room := [m for m in mine if m["id"] not in busy]:
            return room[0]
        if self.s["size"] and self.crew() or len(mine) >= HANDS:
            return min(free or self.crew(), key=self.load)
        return self.join(ways)

    def from_before(self, files: list[str]) -> dict | None:
        """Whoever built that in an earlier run."""
        for built in [b for r in reversed(self.memory.runs) for b in reversed(r.get("built") or ()) if {*files[:2]} & {*b["files"]}]:
            if (p := next((p for p in self.memory.people if p["role"] == built["by"]), None)) and p["agent"] in self.able():
                m = {**{k: p[k] for k in ("id", "role", "agent", "effort", "instructions")}, "back": p["tasks"]}
                self.s["team"].append(m)
                self.log("team", f"{m['role']} is back, on {m['agent']}, because that part is theirs")
                return m
        return None

    def join(self, ways: bool = False) -> dict:
        """One more agent, for small things in a product that is already there, or to show several ways to do something."""
        have, n, kind = {m["id"] for m in self.s["team"]}, 1, DESIGNS if ways else TOUCH
        while (mid := f"{kind}-{n}" if n > 1 else kind) in have:
            n += 1
        leads = [self.spare()] if self.several() else []
        able = self.able(leads) or self.staff(leads)
        name = next((x for x in QUICK if x in able), able[0])
        m = {"id": mid, "role": kind.capitalize() + (f" {n}" if n > 1 else ""), "agent": name, "effort": "medium" if "medium" in self.levels(name) else "", "instructions": P.TOUCH_UP, **({"leads": leads} if leads else {})}
        self.s["team"].append(m)
        self.log("team", f"{m['role']} joins the team{'' if ways else f', on {name}'}: {'to show you several ways to do something' if ways else 'for what you point at while the others are busy'}")
        return m

    # ---- a gate of its own ---------------------------------------------------------------------------

    async def glance(self, t: dict, wt: Path, base: str, verified: str, save) -> tuple[str, str] | None:
        """The orchestrator's tests and its verdict in one go, which is enough for something small. If anything is wrong with that, the usual way follows."""
        d = await self.design_tests(t, wt, base, verified, quick=True)
        save()
        if d["verdict"] == "revise":
            t["asked"] = [*t.get("asked", []), d["feedback"][:3000]][-5:]
            return "review asked for changes", d["feedback"]
        ok, _ = await self.run_tests(t, wt)
        if not ok:
            return await self.judge(t, wt, base, verified, save)
        self.log("review", f"approved: {d['feedback']}", t["id"])
        return None

    # ---- several ways --------------------------------------------------------------------------------

    def ways(self, group: str) -> list[dict]:
        return [t for t in self.s["tasks"] if (t.get("way") or {}).get("group") == group]

    async def offer(self, t: dict) -> tuple[str, str, list] | None:
        """One of several ways is ready to be looked at, so wait until the user has picked one. None if it's this one. The others are taken back."""
        way = t["way"]
        way["ready"] = True
        self.picks[t["id"]] = asyncio.get_running_loop().create_future()
        ask = next((a for a in self.s["asks"] if a.get("kind") == ASK and a["group"] == way["group"]), None)
        if not ask:
            ask = {"id": secrets.token_hex(4), "kind": ASK, "group": way["group"], "task": t["id"], "t": round(time.time(), 1)}
            self.s["asks"].append(ask)
        self.set(t, "deciding")
        self.log("step", "ready to be looked at", t["id"], t["agent"])
        try:
            says, by = await self.picks[t["id"]]
        finally:
            self.picks.pop(t["id"], None)
        way["picked"], t["title"] = True, t["commit"]
        self.log("review", f"{by or 'you'} picked way {way['n']} of {way['of']}, by {t['agent']}" + (f": {says}" if says else ""), t["id"], lead=True, by=by)
        return (WANTED[1], f"The user has picked your way out of several, and says: {says}", []) if says else None

    def no_ways_left(self, group: str) -> None:
        """Nobody has to be asked any more."""
        self.s["asks"] = [a for a in self.s["asks"] if a.get("kind") != ASK or a["group"] != group]
        self.store.save()

    def mind_ways(self) -> None:
        """Say so once all that will come are there. If none is left, there is nothing to ask any more."""
        for a in [a for a in self.s["asks"] if a.get("kind") == ASK]:
            left = [t for t in self.ways(a["group"]) if t["status"] in OPEN]
            if not left:
                self.no_ways_left(a["group"])
            elif not a.get("all") and all(t["way"]["ready"] for t in left):
                a["all"], title, n = True, "Pick the one you like", len(left)
                self.log("ask", f"{title}: {n} way{'s' * (n != 1)} to do it {'are' if n != 1 else 'is'} ready to be tried out", ask=a["id"], tell=(notices.NEEDS, title))

    def choose_way(self, a: dict, d: dict, by: str = "") -> None:
        """{"pick": the task, "text"}, or without a task if they like none of them."""
        group, says = self.ways(a["group"]), " ".join(str(d.get("text") or "").split())[:4000]
        chosen = next((t for t in group if t["id"] == d.get("pick") and t["id"] in self.picks and not self.picks[t["id"]].done()), None)
        if not chosen and d.get("ok") is not False:
            return  # someone was quicker, or it isn't ready yet
        self.no_ways_left(a["group"])

        async def drop() -> None:
            rest = [t for t in group if t is not chosen and t["status"] in OPEN]
            for t in rest:
                await self.cancel(t, f"you picked {chosen['way']['n']} of {chosen['way']['of']}" if chosen else "you liked none of them", quiet=True)
            if rest:
                self.log("step", ("the other one is" if chosen and len(rest) == 1 else "the other ones are" if chosen else "all of them are") + " put aside", (chosen or group[0])["id"])
            if not chosen and says:
                pin = group[0]["pin"]
                self.pinned({**pin, "n": self.number(), "text": f"{pin['text']} (I have seen {len(group)} ways to do this and liked none of them: {says})".strip(), "by": by})
        if chosen:
            self.picks[chosen["id"]].set_result((says, by))
        self.aside(drop())

    # ---- not waiting for it --------------------------------------------------------------------------

    async def unless_pointed(self, work):
        """Checking everything once more is for nothing as soon as the user wants something changed. So that stops then, and comes after it."""
        job, sign = asyncio.ensure_future(work), asyncio.ensure_future(self.pointed.wait())
        try:
            await asyncio.wait([job, sign], return_when=asyncio.FIRST_COMPLETED)
            if job.done():
                return job.result()
            raise Pointed
        finally:
            for x in (job, sign):
                x.cancel()
            await asyncio.gather(job, sign, return_exceptions=True)

    def only_pins(self) -> bool:
        return all(t.get("pin") for t in self.s["tasks"])

    def what_changed(self) -> str:
        """The result of a run that was only for what the user has pointed at."""
        done, left = ([t for t in self.s["tasks"] if t["status"] in x and not (t.get("way") and x[0] != "done")] for x in (("done",), ("failed", "blocked")))
        line = lambda t: f"- {what(t['pin'])[:1].upper()}{what(t['pin'])[1:]}: {t['pin']['text'] or 'something better'}"
        return "Changed what you pointed at:\n" + "\n".join(map(line, done)) + ("\n\nThis didn't work out:\n" + "\n".join(f"{line(t)} ({t['error']})" for t in left) if left else "")


def new_task(*a, **kw) -> dict:
    from .orchestrator import new_task  # which needs this module first
    return new_task(*a, **kw)
