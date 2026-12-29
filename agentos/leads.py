"""Several orchestrators for one project.

Usually there is one. If a project has big parts that can be built side by side, more can share the work: each leads a part, which
means it tests and reviews what is built there, gets what fails to pass, and answers you about it. Each has its own agents, and some
can be shared. How many there are, what runs them and who leads whom is up to you. What you leave open, the first one decides: it is
the one who plans.

One of them can be the lead orchestrator. It leads the others and no agents, unless you give it some: it talks to them, they talk to it,
and each of them to its own agents. It settles what doesn't fit together, and has the last word on what lands. Two of the others talk to
each other directly only if it or you say so (`lines`). Without a lead they are equals: everyone talks to everyone, each decides about its
own part, and nothing lands before all of them say theirs is ready.

They talk before the work starts, whenever something in one part matters to another, and before the end."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass

from . import prompts as P
from .config import EFFORTS, either, nearest, spoken
from .faults import RunFailed
from .talks import ALL, LEAD, OPEN, YOU

MOST = 5  # at once, with the first one
AUTO, NOBODY = "auto", "none"  # who leads the others, besides one of them: the first one decides, or nobody does
ORDER = ("", "first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth")


@dataclass(frozen=True)
class Note:
    """What comes with something that one orchestrator says to another."""
    sender: str
    asked: str = ""  # who wanted it, if the lead orchestrator only passes it on
    hops: int = 1  # how many times it went from one to the next, so that it ends somewhere
    wish: str = ""  # the user's own words, if this comes from them
    by: str = ""  # the teammate who said them


def active(leads) -> list[dict]:
    return [x for x in leads or () if not x.get("gone")]


def everyone(s: dict) -> list[str]:
    """Every orchestrator there is now, the first one first. `s` is a run, or what was chosen for one."""
    return [LEAD, *(x["id"] for x in active(s.get("leads")))]


def head(s: dict) -> str:
    """Who leads the other orchestrators. Empty if they are equals."""
    ids, h = everyone(s), s.get("head", AUTO)
    return LEAD if len(ids) == 1 else "" if h == NOBODY else h if h in ids else LEAD


def linked(s: dict, a: str, b: str) -> bool:
    """Whether two orchestrators talk to each other directly. If one leads the others, everything goes through that one, except between
    those who have a line of their own."""
    h = head(s)
    return not h or h in (a, b) or sorted((a, b), key=number) in (s.get("lines") or ())


def edit_lines(s: dict, ids, on: bool = True) -> bool:
    """Orchestrators may talk to each other directly from now on, or not any more. False if that was so already. Raises ValueError."""
    ids, h = [*dict.fromkeys(ids)], head(s)
    if len(ids) < 2 or any(i not in everyone(s) for i in ids):
        raise ValueError(f"name two orchestrators: {', '.join(everyone(s))}")
    if not h:
        raise ValueError("nobody leads the others, so they all talk to each other directly anyway")
    if not (pairs := [sorted((a, b), key=number) for n, a in enumerate(ids) for b in ids[n + 1:] if h not in (a, b)]):
        raise ValueError("the lead orchestrator talks to all of them directly anyway")
    had = s.get("lines") or []
    s["lines"] = [*had, *(p for p in pairs if p not in had)] if on else [p for p in had if p not in pairs]
    return s["lines"] != had


def number(who: str) -> int:
    n = who.rpartition("-")[2]
    return int(n) if n.isdigit() else 1


def nth(who: str) -> str:
    n = number(who)
    return ORDER[n] if n < len(ORDER) else f"{n}th"


def called(s: dict, who: str) -> str:
    """What an orchestrator is called, as in "the Backend orchestrator"."""
    if len(everyone(s)) == 1 and who == LEAD:
        return LEAD
    if who == head(s):
        return f"lead {LEAD}"
    x = s.get("lead") or {} if who == LEAD else next((x for x in s.get("leads") or () if x["id"] == who), {})
    return f"{x.get('area') or nth(who)} {LEAD}"


def listed(names) -> str:
    names = [*names]
    return " and ".join(filter(None, [", ".join(names[:-1]), *names[-1:]]))


def plain(text: str) -> str:
    return "-".join("".join(c if c.isalnum() else " " for c in text.lower()).split())


def named(leads, who: str, area) -> str:
    """The name of a part, short and different from the others'."""
    text = " ".join(str(area or "").split())[:40].strip()
    text = base = text[:-len(LEAD)].strip() if text.lower().endswith(LEAD) else text
    taken, n = {plain(x.get("area", "")) for x in active(leads) if x.get("id", LEAD) != who}, 2
    while text and plain(text) in taken:
        text, n = f"{base} {n}", n + 1
    return text


def find_lead(s: dict, name: str) -> str:
    """An orchestrator by what someone calls it: its id, its number, its part, or "lead". Empty if there is none."""
    name = plain(name)
    if name in ("lead", "main", f"lead-{LEAD}"):
        return head(s)
    if name != LEAD:
        name = name.removesuffix(f"-{LEAD}")
    rows = [(LEAD, (s.get("lead") or {}).get("area", "")), *((x["id"], x["area"]) for x in active(s.get("leads")))]
    return next((i for i, area in rows if name and name in (i, str(number(i)), nth(i), plain(area or ""))), "")


def check_edit(e: dict, models) -> None:
    if e.get("model") and e["model"] not in models:
        raise ValueError(f"{e['model']} isn't available here. Choose from {', '.join(models)}")
    if e.get("effort") not in (None, "", *EFFORTS):
        raise ValueError(f"effort is {either(EFFORTS)}")
    if (only := e.get("only")) is not None:
        if not isinstance(only, list):
            raise ValueError("say as a list which models its agents may use")
        if wrong := [str(n) for n in only if n not in models]:
            raise ValueError(f"{listed(wrong)} {'is' if len(wrong) == 1 else 'are'}n't available here. Choose from {', '.join(models)}")


def set_effort(x: dict, effort: str | None, by: str = YOU) -> None:
    """How hard an orchestrator or an agent is to think, or nothing for as usual. None = nothing was said about it."""
    if effort is not None:
        x.update(effort=effort, effort_by=by)


def own_effort(x: dict, model: str, efforts: dict) -> str:
    """How hard one of them is to think, if that isn't up to the model it runs on. What you said about it counts first, then what you said about its
    model (`efforts`), and then what the plan says."""
    return x.get("effort") or "" if x.get("effort_by") == YOU or model not in efforts else ""


def runs_at(s: dict, x: dict, model: str) -> str:
    """How hard one of them thinks in a run, on this model. Empty = as usual for the model."""
    efforts = s.get("efforts") or {}
    wish, levels = own_effort(x, model, efforts) or efforts.get(model, ""), (s.get("thinks") or {}).get(model, {}).get("levels")
    return wish if levels is None else nearest(wish, levels) if wish and levels else ""


def on_model(s: dict, x: dict, model: str) -> str:
    """What one of them runs on, for people: "opus", or "opus at max effort" if it isn't as usual."""
    return f"{model} at {spoken(effort)}" if (effort := runs_at(s, x, model)) else model


def _set(x: dict, e: dict) -> None:
    set_effort(x, e.get("effort"))
    if e.get("instructions") is not None:
        x["instructions"] = str(e["instructions"]).strip()[:4000]
    if e.get("only") is not None:
        x["only"] = [*dict.fromkeys(e["only"])]


def edit_lead(lead: dict, e: dict, models, leads=()) -> dict:
    """Apply the user's edit to the first orchestrator: its model, effort, standing instructions, part, and what its agents may run on."""
    if e.get("op") != "change":
        raise ValueError("the team needs an orchestrator. You can put another model in charge instead")
    check_edit(e, models)
    if e.get("model"):
        lead["agent"] = e["model"]
    if e.get("area") is not None:
        lead["area"] = named(leads, LEAD, e["area"])
    _set(lead, e)
    return lead


def edit_leads(s: dict, e: dict, models) -> dict:
    """Apply the user's edit to one of the others: {"op": "add" | "change" | "remove", "id", "area", "model", "effort", "instructions", "only"}.
    Returns it. What is empty is left to the first one. Raises ValueError with a message for the user."""
    check_edit(e, models)
    leads = s.setdefault("leads", [])
    if e.get("op") == "add":
        if len(everyone(s)) >= MOST:
            raise ValueError(f"there can be {MOST} orchestrators at most")
        x = new_lead(leads, "", e.get("model") or "", "user")
        x["area"] = named([s.get("lead") or {}, *leads], x["id"], e.get("area"))
        leads.append(x)
    else:
        x = next((x for x in active(leads) if x["id"] == e.get("id")), None)
        if not x:
            raise ValueError(f"there is no orchestrator called {e.get('id')!r}")
        if e.get("op") == "remove":
            x["gone"] = True
            s["lines"] = [p for p in s.get("lines") or () if x["id"] not in p]
            if s.get("head") == x["id"]:
                s["head"] = AUTO
            return x
        if e.get("op") != "change":
            raise ValueError("unknown edit")
        x.update(area=x["area"] if e.get("area") is None else named([s.get("lead") or {}, *leads], x["id"], e["area"]),
                 agent=x["agent"] if e.get("model") is None else e["model"], by="user")
    _set(x, {**e, "effort": e.get("effort") or None} if e["op"] == "add" else e)
    return x


def choose(o: dict, models) -> dict:
    """Who orchestrates, as the settings say: how a run starts, and what the window shows before one. `o` is the [orchestrator] section,
    which describes the first one, and `many` = 0 leaves it to that one how many there are."""
    c: dict = {"lead": o, "leads": [], "head": AUTO, "many": o.get("count", 0), "lines": []}
    names = o.get("others") or []
    for name in names[:MOST - 1]:  # one that isn't here on this computer stays open
        edit_leads(c, {"op": "add", "model": name if name in models else ""}, models)
    if names:
        c["many"] = max(c["many"], len(everyone(c)))
    if (who := o.get("lead", AUTO)) in (AUTO, NOBODY):
        c["head"] = who
    else:
        c["head"] = everyone(c)[[o["agent"], *names].index(who)]
    seats(c)
    return c


def seats(c: dict) -> None:
    """Whom the user wants but says nothing about is there too, without a model or a part. The plan fills that in."""
    while c["many"] > len(everyone(c)):
        c["leads"].append(new_lead(c["leads"], "", "", "user"))


def arrange(c: dict, team: list[dict], e: dict, models) -> None:
    """Before a run: the user's edit to who orchestrates. `c` is from `choose`, `team` the agents they chose already. Besides what `edit_leads`
    takes there are {"op": "many", "id": "3"}, {"op": "head", "id": ...}, {"op": "line", "ids": [two of them], "on"}, {"op": "set", "many", "head",
    "rows"} for all of it at once, and `crew`: the ids of the agents an orchestrator leads. A row has "id", "model", "area" and "effort"."""
    op, who = e.get("op"), str(e.get("id"))
    if op == "set":
        new = {"lead": {**c["lead"]}, "leads": [{**x} for x in c["leads"]], "head": AUTO, "many": 0, "lines": [*c.get("lines", ())]}
        rows = e["rows"]
        edit_lead(new["lead"], {"op": "change", **{k: rows[0].get(k) for k in ("model", "area", "effort")}}, models)
        new["leads"] = [x for x in new["leads"] if x["id"] in {r["id"] for r in rows}]
        ids = [LEAD]
        for r in rows[1:]:
            x = edit_leads(new, {"op": "change" if r["id"] else "add", **{k: r.get(k) for k in ("id", "model", "area", "effort")}}, models)
            ids.append(x["id"])
        new["many"] = max(int(e["many"]), len(ids)) if e["many"] else 0
        if new["many"] > MOST:
            raise ValueError(f"there can be {MOST} orchestrators at most")
        new["head"] = e["head"] if e["head"] in (AUTO, NOBODY) else ids[int(e["head"]) - 1]
        c["lead"].update(new.pop("lead"))
        c.update(new)
    elif op == "many":
        if not who.isdigit() or int(who) > MOST:
            raise ValueError(f"there can be 1 to {MOST} orchestrators, or 0 to leave it open")
        c["many"] = int(who)
        for x in active(c["leads"])[int(who) - 1:] if int(who) else ():
            x["gone"] = True
    elif op == "head":
        edit_head(c, who)
    elif op == "line":
        edit_lines(c, e["ids"], e.get("on") is not False)
    elif who == LEAD and op != "add":
        edit_lead(c["lead"], e, models, c["leads"])
    else:
        x = edit_leads(c, e, models)
        who = x["id"]
        c["many"] = max(c["many"], len(everyone(c))) if op == "add" else c["many"] - 1 if op == "remove" and c["many"] > 1 else c["many"]
    c["leads"] = active(c["leads"])
    seats(c)
    if not c["many"]:  # it's open how many there are, so nobody is there about whom they said nothing
        c["leads"] = [x for x in c["leads"] if x["agent"] or x["area"] or x["instructions"] or x["only"] or x["id"] == c["head"] or any(x["id"] in (m.get("leads") or ()) for m in team)
                      or x["id"] == who and op in ("add", "change")]
    have = everyone(c)
    if c["head"] not in (AUTO, NOBODY, *have):
        c["head"] = AUTO
    c["lines"] = [p for p in c.get("lines") or () if {*p} <= {*have}]
    for m in team:
        under = {*(m.get("leads") or ())}
        if isinstance(e.get("crew"), list):
            under = under | {who} if m["id"] in e["crew"] else under - {who}
        m["leads"] = [i for i in have if i in under and c["many"] != 1]
        m["fixed"] = True
        if not m["leads"]:
            del m["leads"], m["fixed"]  # the plan says so then


def edit_head(s: dict, who: str) -> str:
    """The user says which orchestrator leads the others: an id, "none" or "auto"."""
    if who not in (AUTO, NOBODY, *everyone(s)):
        raise ValueError(f"there is no orchestrator called {who!r}")
    s["head"] = who
    return who


def new_lead(leads: list[dict], area: str, agent: str, by: str = "") -> dict:
    """`on` is the model that leads right now, which is another one while its own can't work."""
    n = max([1, *(number(x["id"]) for x in leads)]) + 1  # never one that was used before
    return {"id": f"{LEAD}-{n}", "area": area, "agent": agent, "effort": "", "instructions": "", "only": [], "by": by, "on": ""}


class Leads:
    """Part of the Orchestrator, which has the state, the settings and everything that talks to a model."""

    def lead_on(self) -> None:
        self.s.setdefault("leads", [])
        self.s.setdefault("many", 1)  # a run from before there could be several. 0 = the first one decides
        self.s.setdefault("head", AUTO)
        self.s.setdefault("lines", [])  # who talks to each other directly although one leads them all
        self.swaps: dict[str, asyncio.Event] = {}  # set when the user puts another model in an orchestrator's place

    # ---- who leads what ----------------------------------------------------------------------------

    def leads(self) -> list[str]:
        return everyone(self.s)

    def several(self) -> bool:
        return len(self.leads()) > 1

    def head(self) -> str:
        return head(self.s)

    def chair(self) -> str:
        """Who does what one has to do for all: the lead orchestrator, or else the first one."""
        return self.head() or LEAD

    def others(self, who: str) -> list[str]:
        return [i for i in self.leads() if i != who]

    def reach(self, who: str) -> list[str]:
        """Whom an orchestrator talks to directly."""
        return [i for i in self.others(who) if linked(self.s, who, i)]

    def workers(self) -> list[str]:
        """Who has agents. The lead orchestrator has the others instead, and gets agents only from the user."""
        return self.others(self.head()) or self.leads()

    def hands(self, who: str) -> bool:
        """Whether an orchestrator gives work to agents itself. A lead orchestrator does only if the user put some under it."""
        return not self.several() or who != self.head() or bool(self.crew_of(who))

    def spare(self) -> str:
        """Who takes on what nobody has: the first one, or if that isn't one of the workers, whoever has the fewest agents."""
        return min(self.workers(), key=lambda i: len(self.crew_of(i))) if self.several() and self.head() else LEAD

    def lead(self, who: str = LEAD) -> dict:
        """An orchestrator's settings. The first one stands in for one that is gone."""
        return next((x for x in active(self.s["leads"]) if x["id"] == who), self.s["lead"])

    def leads_ever(self, who: str) -> bool:
        """Whether this is or was an orchestrator, and not a member."""
        return who == LEAD or any(x["id"] == who for x in self.s["leads"])

    def called(self, who: str) -> str:
        return called(self.s, who)

    def titled(self, who: str) -> str:
        """Anyone's name, to start a line with."""
        name = self.called(who) if self.leads_ever(who) else next((m["role"] for m in self.s["team"] if m["id"] == who), who)
        return name[:1].upper() + name[1:]

    def meant(self, name: str) -> list[str]:
        """The orchestrators someone means by a name."""
        return self.leads() if plain(name) in ("all", f"{LEAD}s") else [*filter(None, [find_lead(self.s, name)])]

    def runs_on(self, who: str = LEAD) -> str:
        """The model that leads right now. Empty if it hasn't been asked anything yet."""
        return self.s["orchestrator"] if self.lead(who) is self.s["lead"] else self.lead(who)["on"]

    def put_on(self, who: str, name: str) -> None:
        if self.lead(who) is self.s["lead"]:
            self.s["orchestrator"] = name
        else:
            self.lead(who)["on"] = name

    def swap(self, who: str) -> asyncio.Event:
        return self.swaps.setdefault(who, asyncio.Event())

    def swapped(self, who: str) -> None:
        """Whoever is waiting for this one wakes up, and asks the new one."""
        self.swaps.pop(who, asyncio.Event()).set()

    def boss(self, t: dict | None) -> str:
        """Whose part a task belongs to. That one tests and reviews it. What is no task's is for the one who acts for all."""
        who = t.get("lead", LEAD) if t else ""
        return who if who in self.leads() else self.chair()

    def led_by(self, m: dict) -> list[str]:
        """Who leads an agent. More than one if they share it."""
        return [i for i in self.leads() if i in (m.get("leads") or ())] or self.workers()[:1]

    def crew_of(self, who: str) -> list[dict]:
        return [m for m in self.crew() if who in self.led_by(m)]

    def heirs(self, t: dict) -> list[dict]:
        """Who can take a task over: agents of the same orchestrator, if it has any."""
        return self.crew_of(self.boss(t)) or self.crew()

    def own(self, leads) -> set[str]:
        """The models these orchestrators may put their agents on, if each has such a limit. Empty if there is none, or if nothing in it can be used."""
        sets = [set(self.lead(i).get("only") or ()) for i in leads] if self.several() else []
        return {n for n in set().union(*sets) if n in self.agents and (not self.s["only"] or n in self.s["only"])} if sets and all(sets) else set()

    def put_under(self, m: dict, leads, quiet: bool = False) -> None:
        """Say who leads an agent. The work it still has goes to one of them. What the user said about it counts from then on, so whoever calls this
        for the user marks it as `fixed`."""
        leads = [i for i in self.leads() if i in leads] or [self.spare()]
        if leads == self.led_by(m):
            return
        m["leads"] = leads
        m.pop("home", "")
        for t in self.s["tasks"]:
            if t["owner"] == m["id"] and t["status"] in OPEN and self.boss(t) not in leads:
                t["lead"] = leads[0]
        if not quiet:
            self.log("team", f"{m['role']} is {'shared by' if len(leads) > 1 else 'led by'} {listed(f'the {self.called(i)}' for i in leads)} now")

    def leads_over(self, who: str, ids) -> None:
        """The user wants an orchestrator to lead exactly these agents from now on. Whoever else leads them still does."""
        for m in self.crew():
            if (m["id"] in ids) != (who in self.led_by(m)):
                self.put_under(m, [i for i in self.led_by(m) if i != who] + ([who] if m["id"] in ids else []))
                m["fixed"] = True

    async def let_go(self, m: dict, who: str) -> None:
        """One of those who share an agent doesn't need it any more. The others keep it."""
        for t in self.s["tasks"]:
            if t["owner"] == m["id"] and t["status"] in OPEN and self.boss(t) == who and (rest := [x for x in self.crew_of(who) if x is not m]):
                await self.release(t)
                if t["status"] in OPEN:
                    self.give(t, min(rest, key=self.load))
                    self.log("team", f"{self.member(t)['role']} takes over {t['title']}", t["id"])
        self.put_under(m, [i for i in self.led_by(m) if i != who])

    def place(self, t: dict, m: dict, who: str) -> None:
        """Whose part a new task is: that of whom it says, if they lead the agent who does it. Where nobody said who leads an agent,
        it's whoever has work for them."""
        who = who if who in self.leads() else self.spare()
        if m.get("leads") and not m.get("placed"):
            t["lead"] = who if who in self.led_by(m) else self.led_by(m)[0]
            return
        had = m.get("leads") or (self.led_by(m) if self.s["status"] != "planning" and m in self.crew() else [])
        m.update(leads=[i for i in self.leads() if i in (*had, who)], placed=True)
        t["lead"] = who

    def belongs(self, t: dict, who: str) -> None:
        """A task is part of this orchestrator's work from now on. If its agent isn't led by that one yet, they share it."""
        m = self.member(t)
        if who not in self.led_by(m):
            m["leads"] = [i for i in self.leads() if i in (*self.led_by(m), who)]
        t["lead"] = who

    # ---- what they are told about each other -------------------------------------------------------

    def parts(self) -> list[dict]:
        """Everyone who leads, for the prompts."""
        return [{"id": i, "title": self.called(i), "on": self.runs_on(i) or x["agent"], "area": x.get("area", ""), "brief": x["instructions"] if i != LEAD else "",
                 "crew": [(m["id"], [self.called(o) for o in self.led_by(m) if o != i]) for m in self.crew_of(i)], "only": sorted(self.own([i]))}
                for i in self.leads() for x in [self.lead(i)]]

    def between(self, who: str) -> list[str]:
        """What they said to each other last, outside of conversations: what came out of those is in the conventions. If one leads the others,
        each knows only what it said or heard itself."""
        have, out, known = self.leads(), [], (self.s["plan"] or {}).get("conventions")
        for e in reversed(self.store.events):
            if e["kind"] == "msg" and not e.get("talk") and e.get("sender") in have and e["text"] != known and (to := [i for i in e.get("to", ()) if i in have]) and (not self.head() or who in (e["sender"], *to)):
                out.append(f"The {self.called(e['sender'])} to the {listed(map(self.called, to))}: {' '.join(e['text'].split())[:500]}")
                if len(out) == (10 if who == self.head() else 6):
                    break
        return out[::-1]

    def among(self, who: str) -> str:
        if not self.several() or self.s["status"] == "planning":
            return ""
        pairs = [f"the {self.called(a)} and the {self.called(b)}" for a, b in self.s["lines"] if a in self.leads() and b in self.leads() and self.head() not in (a, b)]
        return P.among(who, self.parts(), self.between(who), self.head(), self.chair(), [self.called(i) for i in self.reach(who) if i != self.head()], pairs)

    def introduce(self, leads) -> None:
        """Whoever acts for all tells others what is theirs."""
        for i in leads:
            x = self.lead(i)
            crew = [m["role"] + (f" (shared with the {listed(self.called(o) for o in also)})" if (also := [o for o in self.led_by(m) if o != i]) else "") for m in self.crew_of(i)]
            self.message(self.chair(), [i], P.yours(x.get("area", ""), x["instructions"] if i != LEAD else "", crew))

    def brief_everyone(self, text: str) -> None:
        """Whoever acts for all tells the others, and each tells its own agents."""
        chair = self.chair()
        if not self.several():
            return self.message(chair, [ALL], text)
        self.message(chair, self.others(chair), text)
        for i in self.leads():
            if crew := [m["id"] for m in self.crew() if self.led_by(m)[0] == i]:
                self.message(i, crew, text)

    # ---- how many there are ------------------------------------------------------------------------

    def someone(self) -> str:
        """A model for an orchestrator that was left open: a strong one that isn't leading yet, if there is one."""
        names, used = self.may_lead(), {self.runs_on(i) or self.lead(i)["agent"] for i in self.leads()}
        return next((n for n in names if n not in used), names[0] if names else "")

    def appoint(self, raw, kept: list[dict], room: int, update: bool = False) -> tuple[list[dict], dict[str, str]]:
        """Turn the orchestrators that the first one asks for into ours. `kept` are there already: only what is still open about them is
        filled in, or with `update` whatever it says. Returns all of them, and which id stands for which."""
        leads, names, me = [{**x} for x in kept], {}, {"id": LEAD, "area": self.s["lead"].get("area", "")}
        for r in raw or ():
            rid, model = str(r["id"]), str(r["model"])
            if rid == LEAD or rid in names:
                continue
            here = active(leads)
            x = next((x for x in here if x["id"] == rid), None) or next((x for x in here if not x["area"] and x["id"] not in names.values()), None)
            if not x:
                if room <= 0:
                    self.log("warn", f"there is no room for another orchestrator, so the first one leads this too: {r['area']}")
                    names[rid] = LEAD
                    continue
                room -= 1
                x = new_lead(leads, "", "")
                leads.append(x)
            names[rid] = x["id"]
            if (update and model or not x["agent"]) and model != x["agent"]:
                staff = self.staff()
                x["agent"] = model if model in staff else self.cfg.closest(model, staff)
            said = {"area": named([me, *leads], x["id"], r["area"]), "instructions": str(r["instructions"]).strip()[:4000]}
            if r["effort"] in EFFORTS and x.get("effort_by") != YOU:
                said["effort"] = r["effort"]
            x.update({k: v for k, v in said.items() if v and (update or not x[k])})
        return leads, names

    def fill(self, many: int, free: bool = False) -> None:
        """After planning: there are as many orchestrators as the user wants, or as the first one asked for, and each has something to do.
        `free` if it was up to the first one whether one of them leads the others: two are always equals then."""
        s = self.s
        idle = lambda: [i for i in self.leads() if not any(self.boss(t) == i for t in s["tasks"])]

        def two() -> None:
            if free and max(many, len(self.leads())) == 2:
                s["head"] = NOBODY
        two()
        self.hand_down()
        if not many:
            s["leads"] = [x for x in s["leads"] if x.get("gone") or x["by"] == "user" or x["id"] == self.head() or x["id"] not in idle()]
        while many > len(self.leads()):
            s["leads"].append(new_lead(s["leads"], "", ""))
        two()
        self.hand_down()
        for i in idle():
            if i != self.head():
                self.halve(i)
        for x in active(s["leads"]):
            x["agent"] = x["agent"] or self.someone()
        self.settle()

    def hand_down(self) -> list[dict]:
        """The lead orchestrator leads the others. The agents it has go to them, with their work, unless the user put them there. Returns those."""
        h, moved = self.head(), []
        for m in self.crew() if h and self.several() else ():
            if h in self.led_by(m) and not m.get("fixed"):
                m["leads"] = [i for i in self.led_by(m) if i != h] or [self.spare()]
                moved.append(m)
                for t in self.s["tasks"]:
                    if t["owner"] == m["id"] and t["status"] in OPEN and self.boss(t) == h:
                        t["lead"] = m["leads"][0]
        return moved

    def settle(self, first: bool = False) -> None:
        """Write down who leads whom. With one orchestrator there is nothing to write down. `first` if there was only one until now: what there
        is stays with it, and they are equals until someone says otherwise."""
        if first and self.s["head"] == AUTO:
            self.s["head"] = NOBODY
        for x in [*self.s["team"], *(t for t in self.s["tasks"] if t["status"] in OPEN)]:
            x.pop("placed", None)
            if not self.several():
                for k in ("lead",) if "owner" in x else ("leads", "fixed", "home"):
                    x.pop(k, None)
            elif "owner" in x:
                x["lead"] = LEAD if first else self.boss(x)
            else:
                x["leads"] = [LEAD] if first else [i for i in self.leads() if i in (x.get("leads") or ())] or [self.spare()]

    def halve(self, who: str) -> None:
        """Give an orchestrator without work half of what the busiest one has: some of its agents, or if it has only one, that one is shared.
        It's shared too if the user said who leads them."""
        most = max(([t for t in self.s["tasks"] if t["status"] in OPEN and self.boss(t) == i and not self.waits(t)] for i in self.others(who)), key=len, default=[])
        if not most:
            return
        was, crew = self.boss(most[0]), [*dict.fromkeys(t["owner"] for t in most)]
        if free := [i for i in crew if not self.member({"owner": i}).get("fixed")][-(len(crew) // 2):] if len(crew) > 1 else []:
            for m in (self.member({"owner": i}) for i in free):
                m["leads"] = [i for i in self.leads() if i in (*(o for o in self.led_by(m) if o != was), who)]
                for t in most:
                    if t["owner"] == m["id"]:
                        t["lead"] = who
            return
        for t in most[(len(most) + 1) // 2:]:
            self.belongs(t, who)
        m = self.member(most[0])
        m["leads"] = [i for i in self.leads() if i in (*self.led_by(m), who)]

    async def add_lead(self, e: dict, by: str = "") -> None:
        """The user wants another orchestrator."""
        alone = not self.several()
        x = edit_leads(self.s, e, self.pickable())
        self.use(x["agent"])
        self.s["many"] = len(self.leads())  # they decide how many there are from now on
        self.log("team", f"{by or 'you'} added another orchestrator{', for ' + x['area'] if x['area'] else ''}{', on ' + on_model(self.s, x, x['agent']) if x['agent'] else ''}", by=by)
        self.settle(alone)
        if e.get("crew"):
            self.leads_over(x["id"], e["crew"])
        self.hand_down()
        self.store.save()
        if not self.s["plan"]:
            return
        await self.steer(P.joined(x, [m["id"] for m in self.crew_of(x["id"])], bool(self.head())), quiet=True)
        if x["id"] not in self.leads():
            return  # gone again meanwhile
        if x["id"] != self.head() and not any(self.boss(t) == x["id"] for t in self.s["tasks"] if t["status"] in OPEN):
            self.halve(x["id"])
        x = self.lead(x["id"])
        x["agent"] = x["agent"] or self.someone()
        self.introduce([x["id"]])
        self.store.save()

    def drop_lead(self, e: dict, says: str, by: str = "") -> None:
        """One orchestrator fewer. Its agents and their work go to whoever else leads them, or to one of the others. If it was the lead
        orchestrator, the rest are equals from now on."""
        name, led = self.called(e["id"]), self.head() == e["id"]
        x = edit_leads(self.s, {**e, "op": "remove"}, self.pickable())
        if led:
            self.s["head"] = NOBODY
        self.s["many"] = len(self.leads())
        self.log("team", f"{says}: the {name}", by=by)
        for m in [*self.crew(), *self.wanted()]:
            if x["id"] in (m.get("leads") or ()):
                m["leads"] = [i for i in m["leads"] if i != x["id"]] or [self.spare()]
        for t in self.s["tasks"]:
            if t.get("lead") == x["id"] and t["status"] in OPEN:
                t["lead"] = self.led_by(self.member(t))[0]
        self.settle()
        self.swapped(x["id"])
        self.store.save()

    def put_ahead(self, who: str, by: str = "") -> None:
        """Who leads the others, or that nobody does. Whoever does it hands its agents to them, and gets them back when it doesn't any more."""
        had = self.head()
        edit_head(self.s, who)
        self.s["headless"] = who == AUTO
        for m in self.crew() if self.several() else ():
            if (home := m.get("home")) and home == had != self.head() and home in self.leads():
                self.put_under(m, [home], quiet=True)
        moved = self.hand_down()
        for m in moved:
            m["home"] = self.head()
        self.log("team", f"{by or 'you'} " + (f"made this one the lead orchestrator: {self.lead(who).get('area') or 'the ' + nth(who) + ' one'}, on {self.runs_on(who) or self.lead(who)['agent'] or 'an open model'}"
                                              if who in self.leads() else "said that the orchestrators are equals, and decide together" if who == NOBODY else
                                              "left it to the first orchestrator whether one leads the others")
                 + "".join(f". {m['role']} is led by the {listed(map(self.called, self.led_by(m)))} now" for m in moved), by=by)
        self.store.save()

    def connect(self, ids, on: bool = True, says: str = "", by: str = "") -> None:
        """Two of the others talk to each other directly from now on, or through the lead orchestrator again."""
        if edit_lines(self.s, ids, on):
            who = listed(f"the {self.called(i)}" for i in dict.fromkeys(ids))
            self.log("team", f"{says or by or 'you'} {'let' if on else 'had'} {who} talk {'to each other directly from now on' if on else 'through the lead orchestrator again'}", by=by)
            self.store.save()

    # ---- between them ------------------------------------------------------------------------------

    def aside(self, work) -> None:
        """Do something next to everything else. The run waits for it before it ends."""
        job = asyncio.create_task(work)
        self.side.add(job)
        job.add_done_callback(self.side.discard)

    def send(self, who: str, to, text: str, talk: str = "") -> None:
        """Say something to anyone. If one orchestrator leads the others, it takes the way everything takes then: agents hear it from an orchestrator
        of their own, and orchestrators who don't talk to each other directly hear it from the lead one."""
        says: dict[str, list[str]] = {who: []}
        crew = {m["id"]: self.led_by(m) for m in self.crew()} if self.head() and self.several() and who in self.leads() else {}

        def say(a: str, b: str) -> None:
            if b != a and b not in says.setdefault(a, []):
                says[a].append(b)
        for i in to:
            near = who if who in crew.get(i, [who]) else crew[i][0]  # who tells them
            for b in (near, i) if i in crew else (i,):
                a = near if b == i and i in crew else who
                if crew and b in self.leads() and b not in (a, *self.reach(a)):
                    say(a, self.head())
                    a = self.head()
                say(a, b)
        for a, those in says.items():
            if those:
                self.message(a, those, text, talk=talk)

    def tell(self, who: str, words, note: Note | None = None) -> None:
        """What one orchestrator wants others to know. Each looks at what it means for its own part, and answers. What is for someone it doesn't
        talk to directly goes to the lead orchestrator, who passes it on."""
        for w in words or ():
            to, what = str(w["to"]), str(w["what"]).strip()
            if what and to in self.leads() and to not in (who, *self.reach(who)):
                to, what = self.head(), f"For the {self.called(to)}: {what}"
            if what and to != who and to in self.leads():
                self.message(who, [to], what)
                self.aside(self.hear(to, what, note or Note(who)))

    async def hear(self, who: str, what: str, note: Note) -> None:
        async with self.one_at_a_time:
            await self._steer({who: what}, True, note.by, note)

    async def hand_out(self, words) -> None:
        """Every task has finished or stopped, and the lead orchestrator says what is still missing in which part. Each of the others adds the work
        for its own."""
        who, says = self.head(), {}
        for w in words:
            if (to := str(w["to"])) in self.others(who) and (what := str(w["what"]).strip()):
                self.message(who, [to], what)
                says[to] = f"{says[to]}\n\n{what}" if to in says else what
        async with self.one_at_a_time:
            await self._steer({i: P.missing(what) for i, what in says.items()}, True, "", Note(who, hops=9))

    async def reports(self, verified: str) -> tuple[str, dict[str, str]]:
        """Before the whole is decided on, the others say how their parts are. Returns that, and what those say who aren't ready."""
        unready = {}

        async def one(i: str) -> str:
            mine = [t for t in self.s["tasks"] if self.boss(t) == i]
            if not mine:
                return ""
            try:
                d = await self.think(P.part(self.s["goal"], self.rules(), mine, verified, self.called(self.chair()) if self.head() else ""), P.PART, self.integ_wt, who=i)
            except RunFailed as e:
                self.log("warn", f"the {self.called(i)} couldn't say how its part is: {e}")
                return f"- The {self.called(i)} couldn't be asked. Its tasks: {', '.join(t['id'] for t in mine)}"
            self.message(i, [self.chair()], d["says"])
            if not d["ready"]:
                unready[i] = d["says"]
            return f"- The {self.called(i)} says that its part is {'ready' if d['ready'] else 'NOT ready'}: {d['says']}"
        return "\n".join(filter(None, await asyncio.gather(*map(one, self.others(self.chair()))))), unready

    async def carry_on(self, unready: dict[str, str]) -> bool:
        """Equals who aren't ready add what is missing in their own parts. False if they didn't."""
        s, before = self.s, len(self.s["tasks"])
        s["round"] += 1
        await self.steer({i: P.unready(says) for i, says in unready.items()}, quiet=True)
        if new := s["tasks"][before:]:
            self.log("step", f"follow-up round {s['round']}: " + ", ".join(t["title"] for t in new))
        else:
            s["round"] -= 1
        self.store.save()
        return bool(new)
