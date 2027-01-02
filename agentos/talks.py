"""Conversations between agents.

Agents normally work alone, from a shared set of conventions. When the orchestrator or the user thinks some
of them have to work something out together, they get a conversation: their work is paused, they take turns,
each seeing everything said so far, and the orchestrator writes down what was settled. The outcome binds
everyone from then on, and the work carries on with it.

Orchestrators can take part too, if there are several. Among themselves they all speak at once, because the
work of their agents doesn't stop for it. If one leads the others, they speak to that one and it answers them:
they only hear each other if they have a line of their own, or if somebody has just those two talk.
"""
import asyncio
import re
import time

from . import prompts as P
from .adapters import Turn
from .faults import RunFailed

OPEN = ("pending", "running", "verifying", "testing", "reviewing", "deciding", "merging")
LEAD, YOU, ALL = "orchestrator", "you", "everyone"
ROUNDS = 4  # times each member may speak before the orchestrator decides for them


class Talks:
    def __init__(self, orch):
        self.o = orch
        orch.s.setdefault("talks", [])

    def busy(self) -> set[str]:
        """Members who are in a conversation, so their work has to wait. Everyone's does, if what is being settled is for all of it."""
        going = [talk for talk in self.o.s["talks"] if talk["status"] == "open"]
        return {m["id"] for m in self.o.crew()} if any(talk.get("wait") for talk in going) else {m for talk in going for m in talk["members"]}

    def resolve(self, members, topic) -> tuple[list[str], str]:
        """Check a request for a conversation. Raises ValueError with a message for the user."""
        crew, topic = {m["id"] for m in self.o.crew()}, str(topic).strip()[:4000]
        leads = self.o.leads() if self.o.several() else []
        ids = list(dict.fromkeys(i for m in map(str, members) for i in ([m] if m in crew else self.o.meant(m) if leads else [m]) or [m]))
        if unknown := [m for m in ids if m not in crew and m not in leads]:
            raise ValueError(f"nobody called {', '.join(unknown)} is on the team")
        if len(ids) < 2:
            raise ValueError("a conversation needs at least two agents")
        if not topic:
            raise ValueError("say what they should talk about")
        return ids, topic

    def start(self, members, topic: str, by: str, wait: bool = False) -> bool:
        """Open a conversation. It runs alongside everything else, unless all work has to `wait` for it."""
        o = self.o
        try:
            ids, topic = self.resolve(members, topic)
            if any(t["status"] == "open" and set(t["members"]) == set(ids) for t in o.s["talks"]):
                raise ValueError("they are already talking")
        except (ValueError, TypeError) as e:
            o.log("warn", f"no conversation was started: {e}")
            return False
        talk = {"id": f"talk-{len(o.s['talks']) + 1}", "members": ids, "topic": topic, "by": by, "status": "open",
                "messages": [], "outcome": "", "t": time.time(), **({"wait": True} if wait else {})}
        if o.several() and by == o.head() and any(m["id"] in ids for m in o.crew()):
            talk["by"] = self.chair(talk)  # to its agents it's their own orchestrator who wants this
        o.s["talks"].append(talk)
        who, about = "The orchestrators" if set(ids) == set(o.leads()) else self.names(talk), re.split(r"(?<=[?.])\s", topic, maxsplit=1)[0]
        o.log("talk", f"{who} are talking: {about}")
        o.send(by, ids, topic, talk["id"])
        self.spawn(talk)
        return True

    def spawn(self, talk: dict) -> None:
        self.o.aside(self.run(talk))

    def names(self, talk: dict) -> str:
        roles = [self.o.titled(i) for i in [*(i for i in talk["members"] if self.o.leads_ever(i)), *(m["id"] for m in self.o.s["team"] if m["id"] in talk["members"])]]
        return ", ".join(roles[:-1]) + " and " + roles[-1]

    def present(self, talk: dict) -> list[dict]:
        o = self.o
        return [*({"id": i, "role": o.titled(i), "agent": o.runs_on(i)} for i in o.leads() if i in talk["members"]), *(m for m in o.crew() if m["id"] in talk["members"])]

    def chair(self, talk: dict) -> str:
        """The orchestrator who writes down the outcome: the one of everyone in it, or else whoever acts for all. If others talk without the lead
        orchestrator, it's one of them."""
        o, crew, leads = self.o, [m for m in self.o.crew() if m["id"] in talk["members"]], [i for i in self.o.leads() if i in talk["members"]]
        near = [i for i in o.leads() if all(i in o.led_by(m) for m in crew)] if crew and not leads else leads if o.head() and o.head() not in leads else []
        return talk["by"] if talk["by"] in near else near[0] if near else o.chair()

    def hears(self, who: str, crew: list[dict]) -> list[str]:
        """Who is there when an orchestrator says something in a conversation."""
        ids = [m["id"] for m in crew if m["id"] != who]
        return [i for i in ids if i in self.o.reach(who)] if self.hub(crew) else ids

    def hub(self, crew: list[dict]) -> str:
        """The lead orchestrator, if the others in this conversation speak to that one and not to each other."""
        o, ids = self.o, [m["id"] for m in crew]
        return o.head() if o.head() in ids and {*ids} <= {*o.leads()} and any(b not in o.reach(a) for a in ids for b in ids if a != b) else ""

    def outcomes(self) -> str:
        """What has been settled so far, for the shared conventions."""
        return "".join(f"\n- {self.names(t)}, on \"{t['topic'][:200]}\": {t['outcome']}"
                       for t in self.o.s["talks"] if t["outcome"])

    async def run(self, talk: dict) -> None:
        o = self.o
        try:
            for t in o.s["tasks"]:  # whoever is building stops here and carries on afterwards
                if (talk.get("wait") or t["owner"] in talk["members"]) and t["status"] == "running":
                    await o.interrupt(t, "paused for a conversation")
            settled = await self.discuss(talk)
            await self.conclude(talk, settled)
        except asyncio.CancelledError:
            raise  # stopped: it is still open, and goes on if the run is resumed
        except Exception as e:  # a broken conversation must not keep its members from working
            o.log("warn", f"the conversation ended early: {e}")
            talk["outcome"] = talk["outcome"] or self.transcript(talk)
        talk["status"] = "done"
        o.store.save()

    async def discuss(self, talk: dict) -> bool:
        """Take turns until nobody has anything open. False if they didn't get there."""
        o = self.o
        if all(o.leads_ever(i) for i in talk["members"]):
            return await self.council(talk)
        while len(talk["messages"]) < ROUNDS * len(talk["members"]):
            crew = self.present(talk)
            if len(crew) < 2 or o.out_of_time() or o.over_budget():
                return False
            last = talk["messages"][-len(crew):]
            if len(last) == len(crew) and all(m["settled"] for m in last):
                return True
            m = crew[len(talk["messages"]) % len(crew)]
            said = await self.speak(talk, m, crew)
            if not said:
                return False
            talk["messages"].append({"t": time.time(), "from": m["id"], "text": said["message"], "settled": said["settled"]})
            o.message(m["id"], [c["id"] for c in crew if c is not m], said["message"], talk=talk["id"])
        return all(m["settled"] for m in talk["messages"][-len(self.present(talk)):])

    async def council(self, talk: dict) -> bool:
        """Orchestrators all speak at once, and again as long as something is open. Whoever called them together said it with the topic. If one
        leads the others, it is their turn, then that one's, and so on."""
        o = self.o
        while True:
            crew, last = self.present(talk), talk["messages"][-1]["from"] if talk["messages"] else ""
            if len(crew) < 2 or o.out_of_time() or o.over_budget() or len(talk["messages"]) >= (ROUNDS - 1) * len(crew) - 1:
                return False
            if hub := self.hub(crew):
                turn = [m for m in crew if (m["id"] == hub) == bool(last and last != hub)]
            else:
                turn = [m for m in crew if last or m["id"] != talk["by"]]
            said = await asyncio.gather(*(self.speak(talk, m, crew) for m in turn))
            for m, d in zip(turn, said):
                if d:
                    to = self.hears(m["id"], crew)
                    talk["messages"].append({"t": time.time(), "from": m["id"], "text": d["message"], "settled": d["settled"], "to": to})
                    o.message(m["id"], to, d["message"], talk=talk["id"])
            if not all(said):
                return False
            if all(d["settled"] for d in said):
                return True

    async def speak(self, talk: dict, m: dict, crew: list[dict]) -> dict | None:
        o, asked = self.o, "The user" if talk["by"] == YOU else f"The {self.o.called(talk['by'])}"
        if m["id"] in o.leads():
            try:
                hub = self.hub(crew)
                return await o.think(P.council(o.s["goal"], o.rules(), o.s["team"], o.s["tasks"], crew, talk, self.transcript(talk, m["id"]), ROUNDS - 1, asked, (hub == m["id"]) + 1 if hub else 0),
                                     P.TALK, o.integ_wt, who=m["id"])
            except RunFailed as e:
                o.log("warn", f"the {o.called(m['id'])} couldn't answer: {e}")
                return None
        return await self.turn(m, P.TALK, lambda mine: P.talk(o.s["goal"], o.rules(), m, mine, crew, talk, self.transcript(talk), ROUNDS, asked))

    async def ask(self, m: dict, question: str, by: str = "") -> str:
        """The user wants to hear from this agent itself. Its work goes on meanwhile. Returns what has to change, if anything."""
        o = self.o
        o.message(YOU, [m["id"]], question, by=by)
        said = await self.turn(m, P.ANSWER, lambda mine: P.answer(o.s["goal"], o.rules(), m, mine, o.crew(), question))
        o.message(m["id"], [YOU], said["message"] if said else "I can't answer right now: none of the models I can run on is available.")
        o.store.save()
        return said["change"].strip() if said else ""

    async def turn(self, m: dict, schema: dict, ask) -> dict | None:
        """Let a member say something. It can read, but not change anything."""
        o, mine = self.o, [t for t in self.o.s["tasks"] if t["owner"] == m["id"]]
        # Their own checkout if they have one, so they can look at what they've built so far.
        at = next((t for t in sorted(mine, key=lambda t: bool(t.get("sha"))) if t["status"] in OPEN and (o.home / t["id"] / ".git").exists()), None)
        prompt, cwd, tid = ask(mine), o.home / at["id"] if at else o.integ_wt, at["id"] if at else ""
        for name in dict.fromkeys([m["agent"], *o.staff(o.led_by(m))]):
            if not o.usable(name):
                continue
            # In the session they're building in, unless it's busy: they know their work, and remember this later.
            agent = o.choose(name, at.get("by", "") if at else "").at(o.effort(m, name))
            free = at and at["agent"] == name and at.get("on", "") == agent.lender and at["status"] != "running"
            for session in dict.fromkeys([at["session"] if free else None, None]):
                r = await o.call(agent, Turn(prompt, cwd, session=session, readonly=True, schema=schema, timeout=300),
                                 tid, speaker=m["id"])
                if r.ok and str(r.data["message"]).strip():
                    if session and r.session and at["session"] == session:
                        at["session"] = r.session
                    return r.data
                if not o.up(agent):
                    break
        o.log("warn", f"{m['role']} couldn't answer")
        return None

    def transcript(self, talk: dict, who: str = "") -> str:
        """What was said, or what of it `who` heard."""
        return "\n\n".join(f"{self.o.titled(m['from'])} ({m['from']}): {m['text']}" for m in talk["messages"] if not who or who in (m["from"], *m.get("to", [who])))

    async def conclude(self, talk: dict, settled: bool) -> None:
        """The orchestrator writes down the outcome (or decides, if they couldn't) and who has to change what."""
        o, chair = self.o, self.chair(talk)
        leads = [m["id"] for m in self.present(talk) if m["id"] in o.leads()]
        own = chair if o.several() and leads in ([], [chair]) and all(chair in o.led_by(m) for m in o.crew() if m["id"] in talk["members"]) else ""  # it's all in its own part
        hands, asks = o.hands(chair), o.permission(chair)
        schema = P.hiring(P.CONCLUDE if hands else P.heading(P.CONCLUDE), o.staff([chair]))
        d = await o.think(P.conclude(o.s["goal"], o.rules(), o.s["team"], o.s["tasks"],
                                     o.models(o.able([chair])), talk, self.transcript(talk), settled,
                                     o.minutes_left(), o.s["size"], leads, not o.head(), hands, asks), P.asking(schema) if asks else schema, o.integ_wt, who=chair)
        talk["outcome"] = d["outcome"].strip()
        o.send(chair, talk["members"], talk["outcome"], talk["id"])
        o.log("talk", f"{'settled' if settled else f'decided by the {o.called(chair)}'}: {talk['outcome']}")
        new, recruits = [], []
        if hands:  # only merged work needs a new task, because anything else its owner still changes. Unless somebody was missing for it
            merged, missing = any(t["status"] == "done" or t.get("sha") for t in o.s["tasks"]), {m["id"] for m in d["team"]}
            new, recruits = o.adopt([t for t in d["tasks"] if merged or t["owner"] in missing], d["team"], own)
        o.s["tasks"] += new
        o.hire(recruits, new, who=chair)

        change = {c["member"]: c["what"].strip() for c in d["changes"] if c["what"].strip()}
        if says := {i: P.agreed(talk["topic"], change[i]) for i in leads if i in change and (i != chair or o.hands(i))}:
            for i in says:
                if i != chair:
                    o.send(chair, [i], change[i], talk["id"])
            await o.steer(says, quiet=True, sender=chair if o.head() else "")
        for m in (m for m in self.present(talk) if m["id"] not in leads):
            todo, late = change.get(m["id"], ""), True
            for t in o.s["tasks"]:
                if t["owner"] != m["id"] or t in new:
                    continue
                if todo and t["status"] in OPEN and t["status"] != "pending":  # already being tested: take it back
                    await o.interrupt(t, "changing after a conversation")
                if t["status"] == "pending":
                    late = False
                    if t["started"]:
                        t["told"] = (t.get("told", "") + "\n\n" + P.told(talk["topic"], talk["outcome"], todo)).strip()
            if todo:
                o.send(chair, [m["id"]], todo, talk["id"])
                if late and not any(t["owner"] == m["id"] for t in new):
                    await o.steer(f"After a conversation between agents, {m['id']} has to change this, but their work is already "
                                  f"merged: {todo}\nAdd a task for it if it's really needed. Change nothing else.", quiet=True, who=o.led_by(m)[0])
