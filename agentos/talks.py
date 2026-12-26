"""Conversations between agents.

Agents normally work alone, from a shared set of conventions. When the orchestrator or the user thinks some
of them have to work something out together, they get a conversation: their work is paused, they take turns,
each seeing everything said so far, and the orchestrator writes down what was settled. The outcome binds
everyone from then on, and the work carries on with it.
"""
import asyncio
import time

from . import prompts as P
from .adapters import Turn

OPEN = ("pending", "running", "verifying", "testing", "reviewing", "merging")
LEAD, YOU, ALL = "orchestrator", "you", "everyone"
ROUNDS = 4  # times each member may speak before the orchestrator decides for them


class Talks:
    def __init__(self, orch):
        self.o = orch
        orch.s.setdefault("talks", [])

    def busy(self) -> set[str]:
        """Members who are in a conversation, so their work has to wait."""
        return {m for talk in self.o.s["talks"] if talk["status"] == "open" for m in talk["members"]}

    def resolve(self, members, topic) -> tuple[list[str], str]:
        """Check a request for a conversation. Raises ValueError with a message for the user."""
        crew, topic = {m["id"]: m for m in self.o.crew()}, str(topic).strip()[:4000]
        ids = list(dict.fromkeys(str(m) for m in members))
        if unknown := [m for m in ids if m not in crew]:
            raise ValueError(f"nobody called {', '.join(unknown)} is on the team")
        if len(ids) < 2:
            raise ValueError("a conversation needs at least two agents")
        if not topic:
            raise ValueError("say what they should talk about")
        return ids, topic

    def start(self, members, topic: str, by: str) -> bool:
        """Open a conversation. It runs alongside everything else."""
        o = self.o
        try:
            ids, topic = self.resolve(members, topic)
            if any(t["status"] == "open" and set(t["members"]) == set(ids) for t in o.s["talks"]):
                raise ValueError("they are already talking")
        except (ValueError, TypeError) as e:
            o.log("warn", f"no conversation was started: {e}")
            return False
        talk = {"id": f"talk-{len(o.s['talks']) + 1}", "members": ids, "topic": topic, "by": by, "status": "open",
                "messages": [], "outcome": "", "t": time.time()}
        o.s["talks"].append(talk)
        o.log("talk", f"{self.names(talk)} are talking: {topic}")
        o.message(by, ids, topic, talk=talk["id"])
        self.spawn(talk)
        return True

    def spawn(self, talk: dict) -> None:
        job = asyncio.create_task(self.run(talk))
        self.o.side.add(job)
        job.add_done_callback(self.o.side.discard)

    def names(self, talk: dict) -> str:
        roles = [m["role"] for m in self.o.s["team"] if m["id"] in talk["members"]]
        return ", ".join(roles[:-1]) + " and " + roles[-1]

    def present(self, talk: dict) -> list[dict]:
        return [m for m in self.o.crew() if m["id"] in talk["members"]]

    def outcomes(self) -> str:
        """What has been settled so far, for the shared conventions."""
        return "".join(f"\n- {self.names(t)}, on \"{t['topic'][:200]}\": {t['outcome']}"
                       for t in self.o.s["talks"] if t["outcome"])

    async def run(self, talk: dict) -> None:
        o = self.o
        try:
            for t in o.s["tasks"]:  # whoever is building stops here and carries on afterwards
                if t["owner"] in talk["members"] and t["status"] == "running":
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

    async def speak(self, talk: dict, m: dict, crew: list[dict]) -> dict | None:
        return await self.turn(m, P.TALK, lambda mine: P.talk(
            self.o.s["goal"], self.o.rules(), m, mine, crew, talk, self.transcript(talk), ROUNDS))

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
        at = next((t for t in mine if t["status"] in OPEN and (o.home / t["id"] / ".git").exists()), None)
        prompt, cwd, tid = ask(mine), o.home / at["id"] if at else o.integ_wt, at["id"] if at else ""
        for name in dict.fromkeys([m["agent"], *o.agents]):
            if not o.usable(name):
                continue
            # In the session they're building in, unless it's busy: they know their work, and remember this later.
            agent = o.choose(name, at.get("by", "") if at else "")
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

    def transcript(self, talk: dict) -> str:
        role = {m["id"]: m["role"] for m in self.o.s["team"]}
        return "\n\n".join(f"{role[m['from']]} ({m['from']}): {m['text']}" for m in talk["messages"])

    async def conclude(self, talk: dict, settled: bool) -> None:
        """The orchestrator writes down the outcome (or decides, if they couldn't) and who has to change what."""
        o = self.o
        d = await o.think(P.conclude(o.s["goal"], o.rules(), o.s["team"], o.s["tasks"],
                                     [a for n, a in o.agents.items() if o.usable(n)], talk, self.transcript(talk), settled,
                                     o.minutes_left(), o.s["size"]), P.hiring(P.CONCLUDE, o.agents), o.integ_wt)
        talk["outcome"] = d["outcome"].strip()
        o.message(LEAD, talk["members"], talk["outcome"], talk=talk["id"])
        o.log("talk", f"{'settled' if settled else 'decided by the orchestrator'}: {talk['outcome']}")
        # Only work that is already merged needs a new task; anything else its owner still changes.
        merged = any(t["status"] == "done" for t in o.s["tasks"])
        new, recruits = o.adopt(d["tasks"], d["team"]) if merged else ([], [])
        o.hire(recruits, new)
        o.s["tasks"] += new

        change = {c["member"]: c["what"].strip() for c in d["changes"] if c["what"].strip()}
        for m in self.present(talk):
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
                o.message(LEAD, [m["id"]], todo, talk=talk["id"])
                if late and not any(t["owner"] == m["id"] for t in new):
                    await o.steer(f"After a conversation between agents, {m['id']} has to change this, but their work is already "
                                  f"merged: {todo}\nAdd a task for it if it's really needed. Change nothing else.", quiet=True)
