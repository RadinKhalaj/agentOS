"""The quickest way from an idea to something that runs: no plan to wait for. Several models each build the whole first version at the same time, you watch them grow
next to each other, and take the one you like. From there it's a team again: while that version is tested and reviewed, the orchestrator looks at all of them, and has
built what the goal still needs and what the others did better, side by side on top of it.

With a single builder nobody has to choose, which is right for small things.
"""
from __future__ import annotations

import asyncio
import json
import re
import time
from pathlib import Path

from . import gitops as g
from . import prompts as P
from .faults import RunFailed
from .leads import listed
from .mainline import there
from .pins import HURRY, choice, new_task
from .place import how as served
from .running import guess, site
from .talks import LEAD, OPEN

MOST = 3  # versions at the same time
RACE, BUILDER = "race", "builder"
AIM, LEAST = (10, 20), 5  # minutes a version should take if there is time, and if there isn't
SHARE = 0.35  # of the time that is left, which a first version may take at most
ENOUGH = 12  # minutes that have to be left for anything else to be worth starting
SAYS = re.compile(r"(?i)[\W\d_]*(setup|start|check)[\W_]*:(.*)")
BELOW = re.compile(r"\s*(?:```.*\n((?:(?!\s*```).*\n)+)\s*```|`([^`\n]+)`\s*(?:\n|\Z))")
NONE = re.compile(r"(?i)(none|nothing|not?|n/?a)\b|\W*$")
PAGE = re.compile(r"(?i)((open|start|xdg-open)\s+)?[\w./\\-]*\.html?\b.*")  # opening a file isn't serving anything


def tidy(text: str) -> dict:
    """What someone wants to have built, by how many, and on which models if they said so. Raises ValueError."""
    try:
        d = json.loads(text)
        goal, many, on = str(d.get("text") or "").strip(), d.get("many", MOST), [str(n) for n in d.get("on") or ()]
    except (ValueError, TypeError, AttributeError):
        raise ValueError("that can't be read") from None
    if not goal:
        raise ValueError("say what to build")
    if type(many) is not int or not 1 <= many <= MOST or len(on) > MOST:
        raise ValueError(f"there can be up to {MOST} versions at the same time")
    return {"text": goal, "many": max(many, len(on)), "on": on}


def commands(note: str) -> dict[str, str]:
    """What the lines at the end of a builder's note say about how it's set up, started and checked. Empty for what it doesn't take, and what they don't mention isn't in there."""
    out, lines = {}, note.splitlines()
    for i, line in enumerate(lines):
        if not (m := SAYS.match(line)):
            continue
        what, said = m[1], m[2]
        if not said.strip("*_` \t") and (b := BELOW.match("\n".join(lines[i + 1:]))):  # the line only names it, and it's in a block below
            said = " && ".join(x.strip().removeprefix("$ ") for x in (b[1] or b[2]).splitlines() if x.strip() and not x.lstrip().startswith("#"))
        quoted = re.search(r"`+([^`]+)`+", said)
        said = (quoted[1] if quoted else re.sub(r"\s+\([^()&|;$]*\)\W*$", "", said.strip().strip("*").strip())).strip().removeprefix("$ ")
        said = re.sub(r"^<([^<>]*)>$", r"\1", said)
        out[what.lower()] = "" if NONE.match(said) or what.lower() == "start" and PAGE.fullmatch(said) else said[:500]
    return out


class Race:
    """Part of the Orchestrator, which has the state, the settings and everything that talks to a model."""

    def entries(self) -> list[dict]:
        """Every whole version someone has built or is building."""
        return [t for t in self.s["tasks"] if t.get("race")]

    def racing(self) -> list[dict]:
        """Those that are still being built or looked at, as long as none of them is in the product."""
        mine = self.entries()
        return [] if any(map(there, mine)) else [t for t in mine if t["status"] in OPEN]

    # ---- the start ---------------------------------------------------------------------------------

    def line_up(self, again: str = "", by: str = "") -> None:
        """Everyone who builds a version, each on a model of its own. `again` is what the user misses in those they have seen."""
        from .booth import built  # which needs this module first
        s, turn = self.s, 1 + len({(t.get("way") or {}).get("group") for t in self.entries()})
        on, group = self.entrants(), f"{RACE}-{turn}" if turn > 1 else RACE
        late, n, project = built(self.root, s["integ"]), len(on), self.cfg.project
        which = "next" if late else "first"
        if again and (wish := f"\n\nLater request from the user, who has seen {len(self.entries())} versions and liked none of them: {self.signed(again, by)}") not in s["goal"]:
            s["goal"] += wish
        if not s["orchestrator"]:  # nobody has asked it anything yet, but who leads is to be seen from the start
            s["orchestrator"] = next(filter(self.usable, self.may_lead()), "")
        names = []
        for i, name in enumerate(on):
            m = self.builder(i, name)
            t = new_task(f"{group}-{'abc'[i]}" if n > 1 else group, f"Version {i + 1}" if n > 1 else f"{which.capitalize()} version", P.entry(late, i, n), owner=m["id"], agent=name, minutes=AIM[0], race=True,
                         late=late, verify=s["plan"]["verify"] if late else project["verify"], by=by or s.get("by", ""), round=s["round"], commit=f"Build the {which} version", **({"missed": again} if again else {}),
                         **({"way": {"group": group, "n": i + 1, "of": n, "ready": False, "picked": False}} if n > 1 else {}))
            self.add_pin(t, m, False)
            names.append(name)
        self.log("step", (f"{n} builders each make the whole {which} version at the same time, on {listed(names)}. Take the one you like, whenever you like" if n > 1 else
                          f"{names[0]} builds the whole {which} version in one go, and the team goes on from there"))
        self.store.save()

    def entrants(self) -> list[str]:
        """The models they're on: those the user has picked, and for the rest as many different ones as there are."""
        r = self.s["race"]
        for name in r["on"]:
            self.use(name)
        able = self.staff()
        on = [n for n in r["on"] if n in able][:r["many"]]
        more = [n for n in self.different(len(able)) if n not in on] or self.different(1)
        return on + [more[i % len(more)] for i in range(r["many"] - len(on))]

    def builder(self, i: int, name: str) -> dict:
        role = "Builder" + (f" {i + 1}" if i else "")
        if m := next((m for m in self.crew() if m.get("race") and m["role"] == role), None):
            m["agent"] = name
            return m
        have, n = {m["id"] for m in self.s["team"]}, i + 1
        while (mid := f"{BUILDER}-{n}" if n > 1 else BUILDER) in have:
            n += 1
        leads = [self.spare()] if self.several() else []
        m = {"id": mid, "role": role, "agent": name, "effort": "", "instructions": "", "race": True, **({"leads": leads} if leads else {})}
        self.s["team"].append(m)
        return m

    def brief_for(self, t: dict) -> str:
        """What a builder is told."""
        way, left, now = t.get("way") or {}, self.minutes_left(), time.time()
        at = lambda minutes: time.strftime("%H:%M", time.localtime(now + minutes * 60))
        if left is None:
            clock = (f"It's {at(0)} now. Aim for {AIM[0]} to {AIM[1]} minutes, so be done by about {at(AIM[1])}. Stop earlier if the main path works and looks finished, because a team goes on from there.")
        else:
            most = max(LEAST, min(AIM[1] + 5, SHARE * left))
            clock = f"It's {at(0)} now, and everything has to be finished at {at(left)}. So be done with this by {at(most)}, whatever isn't in it then: a team goes on from there, and it needs its time too."
        now = self.runs_now(t, self.home / t["id"])
        runs = listed(f"{what} with `{now[k]}`" for k, what in (("setup", "set up"), ("start", "started"), ("verify", "checked")) if now[k])
        return P.race(self.s["goal"], self.rules(before=False), self.brief(), self.story(), way.get("n", 1) - 1, way.get("of", 1), clock, bool(t.get("late")), t.get("missed", ""), runs)

    # ---- a version says itself how it's started ----------------------------------------------------

    def runs_now(self, t: dict, wt: Path) -> dict[str, str]:
        """How the product was set up, started and checked before this version. If there is none yet, that's what you have set."""
        plan = self.s["plan"]
        if not t.get("late"):
            return {k: self.cfg.project[k] for k in ("setup", "start", "verify")}
        how = served(self.root, self.cfg.project, wt)
        return {"setup": how["setup"] or plan["setup"], "start": how["start"], "verify": plan["verify"]}

    def heed(self, t: dict, wt: Path) -> None:
        """How this version is set up, started and checked, as its builder says. What you have set counts more. What they don't say stays as it was before, and if nothing was there it can often be seen."""
        was, mine, now = t.get("said", {}), self.cfg.project, self.runs_now(t, wt)
        said = {**was, **commands(t["note"])}
        how = {k: said.get(k, now[k]) for k in ("start", "setup")}
        if not how["start"] and site(wt) is None:  # no file in it opens by itself
            seen = now if now["start"] else guess(wt) or how
            how = {"start": seen["start"], "setup": seen["setup"] or how["setup"]}
        t["said"], t["how"] = said, {"start": mine["start"] or how["start"], "setup": mine["setup"] or how["setup"], "ok": True}
        if not mine["verify"] and said.get("check") != was.get("check") and (said["check"] or not t.get("late")):  # else it may have been put right since
            t["verify"] = said["check"]

    def longest(self, t: dict) -> float:
        """Minutes that someone may work on it in one go. If the run has an end, a first version can't take all of it: what there is by then counts."""
        left = self.minutes_left()
        return float("inf") if left is None or not t.get("race") or there(t) else max(1.5, min(1.5 * max(LEAST, SHARE * left), left - HURRY))

    def has_something(self, t: dict, wt: Path) -> bool:
        """Whether there is anything of a first version yet, for when its builder is stopped."""
        return bool(t.get("race")) and not there(t) and bool(g.out(wt, "status", "--porcelain") or g.out(wt, "diff", "--stat", f"{self.s['integ']}...HEAD"))

    def own_way(self, t: dict) -> dict | None:
        """How a version is started that isn't in the product yet."""
        return t.get("how") if t.get("race") and not there(t) else None

    def settle_on(self, t: dict) -> None:
        """This version becomes the product, so what sets it up, starts it and checks it counts for everyone."""
        plan, how = self.s["plan"], t["how"]
        plan.update(start=how["start"], setup=how["setup"], verify=t["verify"])
        self.s["clean"].pop("verify", None)

    # ---- what the user says meanwhile --------------------------------------------------------------

    async def tell_builders(self, what: str, wish: str, by: str = "") -> None:
        """It changes what has to be built, so everyone who builds a version hears it, also those who were done, and goes on from where they are."""
        those = self.racing()
        if wish and (later := f"\n\nLater request from the user: {self.signed(wish, by)}") not in self.s["goal"]:
            self.s["goal"] += later
        self.message(self.chair(), [t["owner"] for t in those], what)
        for t in those:
            if t.get("way"):
                t["way"]["ready"] = False
                self.no_ways_left(t["way"]["group"])
            await self.interrupt(t, "the user wants something else")
            if t["status"] in OPEN:
                t["told"] = f"{t.get('told', '')}\n\n{P.meanwhile(what)}".strip()
        self.store.save()

    # ---- and then it's a team again ----------------------------------------------------------------

    def mind_race(self) -> None:
        """Once a version is in the product, everyone else can go on from it."""
        r = self.s.get("race")
        if r and not r["rest"] and not self.going_on and (t := next((t for t in self.entries() if there(t)), None)):
            self.going_on = True
            self.aside(self.build_on(t))

    async def build_on(self, t: dict) -> None:
        """Find out what this version still needs, and hand that out."""
        s, r, left = self.s, self.s["race"], self.minutes_left()
        try:
            while any(o["status"] in OPEN for o in self.entries() if o is not t):  # they are just being put aside
                await asyncio.sleep(0.1)
            if left is not None and left < ENOUGH or self.over_budget():
                r["rest"] = "skipped"
                return self.log("step", "there is no time for more, so this version is the result" if not self.over_budget() else "the cost cap is reached, so this version is the result")
            self.log("step", f"{self.called(self.chair())} looks at what comes next" + (", and at what the others did better" if self.rivals(t) else ""))
            d, new, recruits = await self.what_next(t)
            self.take_over(d, new, recruits, t)
        except (ValueError, KeyError, TypeError, g.GitError, OSError, RunFailed) as e:
            r["rest"] = "failed"
            self.log("warn", f"what comes next couldn't be planned, so the version you have is the result: {e}")
        finally:
            self.going_on = False
            self.send_home(t)
            self.store.save()

    def rivals(self, t: dict) -> list[dict]:
        """The versions that were to be had instead of this one. Not those of an earlier round, because the user liked none of them."""
        return [o for o in self.entries() if o is not t and t.get("way") and (o.get("way") or {}).get("group") == t["way"]["group"]]

    def shots_of(self, t: dict) -> list[tuple[str, str, bytes]]:
        """The pictures of a version, for whoever compares it with others."""
        sha = (t.get("look") or {}).get("sha", "")
        return [(f"{t['id']}-{name}.jpg", f"on a {name}", data) for size, name in (("desk", "computer"), ("phone", "phone")) if sha and (data := self.album.picture(sha, size))]

    async def what_next(self, t: dict) -> tuple[dict, list[dict], list[dict]]:
        """Ask for it. Raises what goes wrong, the second time."""
        s, wt, wrong = self.s, self.home / "_next", ""
        schema = P.hiring(P.REST, self.staff())
        if asks := self.permission(self.chair()):
            schema = P.asking(schema)
        others = [o for o in self.rivals(t) if o["note"] and o.get("kept_branch")]
        rows = [{"title": o["title"] if choice(o) or not o.get("way") else f"Version {o['way']['n']}", "agent": o["agent"], "n": (o.get("way") or {}).get("n", 1), "note": o["note"], "branch": o["kept_branch"], "shots": self.shots_of(o)} for o in others]
        await self.copy(wt)
        try:
            with self.laid_out(wt, [x for row in rows for x in row["shots"]] + self.shots_of(t)):
                for attempt in range(2):
                    d = await self.think(P.rest(s["goal"], self.rules(), self.brief(), t, self.shots_of(t), rows, s["team"], s["size"], self.models(), self.cfg.run["max_agents"], self.clock(), s["plan"],
                                                self.cfg.run["spend"], self.ruled_out(), self.talked_about(""), wrong, asks), schema, wt, who=self.chair(), hands=True)
                    try:
                        return d, *self.adopt(d["tasks"], d["team"])
                    except (ValueError, KeyError, TypeError) as e:
                        if attempt:
                            raise
                        wrong = str(e)
        finally:
            self.clear(wt)
        raise ValueError(wrong)

    def take_over(self, d: dict, new: list[dict], recruits: list[dict], t: dict) -> None:
        """What was planned becomes work, and everyone hears what holds from now on."""
        s, plan, mine, size = self.s, self.s["plan"], self.cfg.project, self.s["size"]
        for x in new:
            x["by"], x["depends_on"] = s.get("by", ""), [t["id"], *(i for i in x["depends_on"] if i != t["id"])]
        s["tasks"] += new
        room = max(0, size - len(self.crew())) if size else len(recruits)
        if size and room:
            self.hire(recruits[:room], new, True, who=self.chair())
        self.hire(recruits[room:] if size else recruits, new, who=self.chair())
        plan.update(summary=d["says"], conventions=d["conventions"], coverage=mine["coverage"] or d["coverage"], lint=(mine["lint"] or d["lint"]) if self.cfg.checks["lint"] != "off" else "")
        if not mine["verify"] and d["verify"].strip() not in ("", plan["verify"]):
            plan["verify"] = d["verify"].strip()
            s["clean"].pop("verify", None)
        self.decide(d["decisions"])
        s["race"]["rest"] = "planned" if new else "nothing"
        better = [f"- {x['version']}: {x['what']}" + ("" if x["taken"] else f" (not taken over: {x['why']})") for x in d["better"]]
        self.chat(LEAD, d["says"].strip() + ("\n\nWhat the others did better:\n" + "\n".join(better) if better else ""), boss=self.chair())
        if new:
            if d["conventions"].strip():
                self.brief_everyone(d["conventions"])
            self.log("step", "what comes next: " + ", ".join(x["title"] for x in new))

    def send_home(self, t: dict) -> None:
        """Whoever built another version and has nothing else to do leaves, except if the team would get smaller than the user wants it."""
        gone, size = [], self.s["size"]
        for m in [m for m in self.crew() if m.get("race") and m["id"] != t["owner"] and not self.load(m)][::-1]:
            if not size or len(self.crew()) > size:
                m.update(gone=True, asked="dropped")
                gone.append(m["role"])
        if gone:
            self.log("team", f"{listed(gone[::-1])} {'leave' if len(gone) > 1 else 'leaves'} the team, because {'their versions are' if len(gone) > 1 else 'that version is'} put aside")
        if size:
            self.s["size"] = len(self.crew())
