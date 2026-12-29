"""Who joins the team while the work is going on.

An orchestrator that is alone, or that leads the others, brings in whom it needs. The others have to ask: you see who it would be, why, and what
they would do, and you say yes or no. Only the work meant for the new agent waits for that, and everything else goes on. If you haven't answered
after two minutes, the lead orchestrator decides in your place, so that nothing stands still while you are away. Where nobody leads the others,
one of them does.

An agent that was asked for is in the team's list from then on, but `gone`, which is what everyone goes by who isn't on the team. `asked` says how
it stands: "open", "no", or "dropped" if nothing was left for it to do."""

from __future__ import annotations

import secrets
import time

from . import notices
from . import prompts as P
from .config import EFFORTS
from .faults import RunFailed
from .leads import listed, on_model, set_effort
from .talks import LEAD, OPEN, YOU

AGENT = "agent"  # what kind of question this is. The others are about merging


def requests(s: dict) -> list[dict]:
    """What orchestrators have asked for and nobody has decided yet, oldest first."""
    return [a for a in s.get("asks") or () if a.get("kind") == AGENT]


def sentences(*parts: str) -> str:
    text = ""
    for p in filter(None, (" ".join(p.split()) for p in parts)):
        text += ("" if not text else " " if text[-1] in ".!?" else ". ") + p
    return text


class Hiring:
    """Part of the Orchestrator, which has the state, the settings and everything that talks to a model."""

    # ---- who has to ask, and whom ------------------------------------------------------------------

    def must_ask(self, who: str) -> bool:
        """Whether an orchestrator needs a yes for another agent. Before the start nobody does: the user looks at the whole plan then."""
        return self.s["status"] == "running" and self.several() and who != self.head()

    def stand_in(self, who: str) -> str:
        """Who decides about a request of this orchestrator if the user doesn't: the lead one, or without one another of them."""
        return who if who == self.head() else self.head() or next(iter(self.others(who)), who)

    def patience(self) -> float | None:
        """The minutes the user has to answer. None if it waits until they do. With --yes nobody may be there, so it doesn't wait at all."""
        return 0 if self.auto_approve else self.cfg.orchestrator["answer_minutes"] or None

    def permission(self, who: str, words: bool = False) -> str:
        """For the prompts: how this orchestrator gets another agent, if it can't just add one. `words` if it has the user's own words before it."""
        return P.permission(self.called(self.stand_in(who)), self.patience(), words) if self.must_ask(who) else ""

    def wanted(self) -> list[dict]:
        return [m for m in self.s["team"] if m.get("asked") == "open"]

    def waits(self, t: dict) -> bool:
        """Whether a task is for an agent that nobody has said yes or no to yet."""
        return self.member(t).get("asked") == "open"

    def refused(self, role: str) -> bool:
        return any(m.get("asked") == "no" and m["role"].casefold() == role.casefold() for m in self.s["team"])

    def undecided(self) -> str:
        """For the prompts: what the user can still answer."""
        return P.open_requests([(a["id"], self.called(a["boss"]), m["role"], m["agent"], a["why"]) for a in requests(self.s) for m in [self.member({"owner": a["member"]})]])

    def meant_for(self, a: dict) -> list[dict]:
        """The work that waits for an agent, and what it would take over from others if they haven't started with it."""
        return [t for t in self.s["tasks"] if t["owner"] == a["member"] and t["status"] in OPEN or t["id"] in a["takes"] and self.untouched(t)]

    def untouched(self, t: dict) -> bool:
        return t["status"] == "pending" and not t["started"] and t["id"] not in self.jobs

    # ---- asking ------------------------------------------------------------------------------------

    def hire(self, recruits: list[dict], tasks: list[dict], asked: bool = False, who: str = "", assign=()) -> None:
        """Take on new members, unless the user fixed the number and didn't ask for this. `who` is the orchestrator that wants them: if it can't
        decide that by itself, it asks for them, with the new `tasks` for them and those it wants to `assign` to them."""
        for m in recruits:
            name, why, theirs = self.wants.pop(m["id"], ("", "", False))
            mine = [t for t in tasks if t["owner"] == m["id"]]
            if who and self.must_ask(who) and not (asked and theirs):
                over = [t["id"] for a in assign or () if str(a["owner"]) in (name, m["id"]) and (t := self.task(str(a["task"]))) and self.untouched(t) and self.boss(t) == who]
                if self.refused(m["role"]):
                    for t in mine:
                        self.back(t, who)
                elif mine or over:
                    self.request(who, m, why, over)
            elif self.s["size"] and not asked:
                for t in mine:
                    self.give(t, min(self.heirs(t), key=self.load))
            elif mine or asked:
                self.s["team"].append(m)
                self.log("step", f"{m['id']} joins the team: {m['role']}, on {m['agent']}")
        if self.s["size"]:
            self.s["size"] = len(self.crew())

    def request(self, who: str, m: dict, why: str, takes=()) -> None:
        """Ask the user for another agent."""
        m.update(gone=True, asked="open")
        if not m.get("leads"):
            m["leads"] = [who]
        self.s["team"].append(m)
        a = {"id": secrets.token_hex(4), "kind": AGENT, "t": round(time.time(), 1), "boss": who, "member": m["id"], "why": " ".join(why.split())[:1000], "takes": [*takes]}
        self.start_clock(a)
        self.s["asks"].append(a)
        title, wait = f"The {self.called(who)} asks for another agent", self.patience()
        self.log("ask", sentences(title, f"{m['role']}, on {on_model(self.s, m, m['agent'])}", a["why"]), boss=who, ask=a["id"], then=self.called(a["then"]), wait=wait, tell=(notices.INFO if wait == 0 else notices.NEEDS, title))
        self.store.save()

    def start_clock(self, a: dict) -> None:
        """`minutes` is how long the user has, `until` when that's over, `then` who decides after it, and `turn` is set once they do."""
        wait = self.patience()
        a.update(minutes=wait, until=None if wait is None else time.time() + wait * 60, then=self.stand_in(a["boss"]), turn="")

    def mind_requests(self) -> None:
        """What was asked for and isn't needed any more is dropped, and what has waited long enough gets decided."""
        late: dict[str, list[dict]] = {}
        for a in requests(self.s):
            m = self.member({"owner": a["member"]})
            if a["boss"] not in self.leads():  # it was taken off, and another one has its part now
                a["boss"] = self.led_by(m)[0]
            if not self.meant_for(a):
                self.drop_request(a, m)
                continue
            a["then"] = a["turn"] or self.stand_in(a["boss"])
            if a["until"] and time.time() >= a["until"] and not a["turn"]:
                a["turn"] = a["then"]
                late.setdefault(a["then"], []).append(a)
        for who, those in late.items():
            if waited := self.patience():
                self.log("ask", f"No answer within {P.span(waited)}, so the {self.called(who)} decides now about the {listed([self.member({'owner': a['member']})['role'] for a in those])}",
                         boss=who, ask=those[0]["id"], now=self.called(who), tell=(notices.INFO, f"It's up to the {self.called(who)} now"))
            self.aside(self.decide_for_user(who, those))

    def drop_request(self, a: dict, m: dict) -> None:
        self.s["asks"].remove(a)
        m["asked"] = "dropped"
        if not any(t["owner"] == m["id"] for t in self.s["tasks"]):
            self.s["team"].remove(m)
        self.log("team", f"nobody has to decide about the {m['role']} any more, because there is nothing left for it to do", boss=a["boss"])
        self.store.save()

    # ---- the answer --------------------------------------------------------------------------------

    async def decide_for_user(self, who: str, those: list[dict]) -> None:
        """The user hasn't answered, so another orchestrator does. If the user is quicker after all, that counts."""
        those, says = [a for a in those if a in self.s["asks"]], {}
        if ask := [a for a in those if a["boss"] != who]:  # else it leads the others by now, or is the only one left, and needs nobody's yes
            rows = []
            for a in ask:
                m, work = self.member({"owner": a["member"]}), self.meant_for(a)
                rows.append({"id": a["id"], "who": self.called(a["boss"]), "member": m, "why": a["why"], "work": [t for t in work if t["owner"] == m["id"]], "takes": [t for t in work if t["owner"] != m["id"]],
                             "crew": [(x["role"], self.load(x)) for x in self.crew_of(a["boss"])]})
            try:
                d = await self.think(P.permit(self.s["goal"], self.rules(), self.s["team"], self.s["tasks"], self.models(dict.fromkeys(n for r in rows if (n := r["member"]["agent"]) in self.agents)), rows,
                                              self.clock(), self.s["size"], self.brief(), bool(self.head()), self.patience()), P.deciding(a["id"] for a in ask), self.integ_wt, who=who)
                says = {str(x["id"]): x for x in d["requests"]}
            except RunFailed as e:
                self.log("warn", f"the {self.called(who)} couldn't decide about another agent, so the answer is no: {e}", boss=who)
        for a in those:
            x = says.get(a["id"], {"add": a["boss"] == who, "why": ""})
            self.answer_request(a, x["add"] is True, str(x["why"]).strip(), who=who)

    def answer_request(self, a: dict, ok: bool, text: str = "", by: str = "", model: str = "", who: str = "", effort: str | None = None) -> None:
        """Yes or no to another agent: from the user, or a teammate `by` name, or from the orchestrator `who` in their place. `model` if they want it on
        another one than it was asked for, and `effort` if they say how hard it thinks."""
        s = self.s
        if a not in s["asks"]:
            return  # someone was quicker
        m, boss, work = self.member({"owner": a["member"]}), a["boss"], self.meant_for(a)
        s["asks"].remove(a)
        if ok:
            del m["gone"], m["asked"]
            staff, had = self.staff(self.led_by(m)), m["agent"]
            m["agent"] = model if model in staff else had if had in staff else self.cfg.closest(had, staff)
            set_effort(m, effort if effort in ("", *EFFORTS) else None)
            for t in work:
                if t["owner"] != m["id"]:
                    self.give(t, m)
                    t["assigned"] = True
                elif t["agent"] == had or t["agent"] not in staff:
                    t["agent"] = m["agent"]
            if s["size"]:
                s["size"] = len(self.crew())
            self.hand_down()  # whoever asked can lead the others by now, and then one of those gets the agent
        else:
            m.update(asked="no", said=text[:300])
        heirs = [] if ok else [*dict.fromkeys(self.back(t, boss) for t in work if t["owner"] == m["id"])]
        rest, asker, on = f"The work goes to {listed(heirs)}" if heirs else "", f"the {self.called(boss)}", on_model(s, m, m["agent"])
        if who:
            late = f"You didn't answer within {P.span(minutes)}, so " if (minutes := self.patience()) else ""
            self.chat(LEAD, sentences(f"{late}I decided: {asker} {'gets' if ok else 'does not get'} the {m['role']} it asked for{', on ' + on if ok else ''}" if who != boss else
                                      f"{late}{'the' if late else 'The'} {m['role']} I asked for joins the team, on {on}", text, rest), boss=who)
            if who != boss:
                self.message(who, [boss], sentences(f"{'Yes' if ok else 'No'} to the {m['role']}", text))
        else:
            name = by or "you"
            said = f"{', and said' if ok else ''}: {text}" if text else ""
            self.log("team", sentences((f"{name} added {m['role']}, on {on}, which {asker} asked for" if ok else f"{name} said no to the {m['role']} that {asker} asked for") + said, rest), boss=boss, by=by)
            if text:
                self.message(YOU, [boss], text, by=by)
                self.aside(self.steer({boss: P.answered(m["role"], ok, text)}, quiet=True, by=by))
        self.store.save()

    def back(self, t: dict, who: str) -> str:
        """The agent this was meant for doesn't come. Another one of the same orchestrator does it, or if it has none, it shares one. Returns whose it is now."""
        last = t["spans"][-1] if t["spans"] else {}
        crew = self.crew_of(who) or self.crew()
        m = min((m for m in crew if m["id"] != last.get("owner")), key=self.load, default=None) or min(crew, key=self.load)
        self.give(t, m)
        if t["agent"] == last.get("agent"):  # it has failed there already
            t["agent"] = next((n for n in self.able(self.led_by(m)) if n != last["agent"]), t["agent"])
        if self.several() and who in self.leads():
            self.belongs(t, who)
        return m["role"]
