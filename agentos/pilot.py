"""The way through a hackathon for people who haven't done one: every step with the time it should be done by. And an autopilot that takes these steps
by itself, as far as they don't need a person. Plans and commands still wait for the user's OK, and it always says what it does and why it stopped.
"""
from __future__ import annotations

import threading
import time

from . import hackathon as H
from . import rehearse

ENOUGH, GAIN, ROUNDS = 92, 2, 3  # a score that needs no more work, what a round has to bring for another one, and how many there are at most
EVERY = 1.0


def path(d: dict, sha: str, there: bool, now: float | None = None) -> list[dict]:
    """The steps, with what is done, what is next, and by when."""
    e, now = d["event"], now or time.time()
    judged, demo = d["judged"][-1] if d["judged"] else None, d["rehearsed"][-1] if d["rehearsed"] else None
    by = {m["key"]: m["at"] for m in H.marks(e)}
    whole = e["ends"] - e["since"] if e["ends"] and e["since"] else 0
    early = lambda share: min(e["since"] + share * whole, by["features"]) if whole > 0 else None
    old = lambda x: bool(x) and x.get("sha") != sha
    video = any("video" in s.lower() for s in e["submit"])
    wanted = e["submit"]
    rows = [("event", "event", "Say what the event asks for", "Paste the address of its page, and everything is planned around that.", H.told(e), None, False),
            ("idea", "ideas", "Choose what to build", "Get ideas that fit what is judged and the time you have, or bring your own. You can see one as a sketch before it's built.", there or bool(d["ideas"]), early(0.08), False),
            ("build", "ideas", "Have something to show", "A first version of the one thing people should remember, working from start to finish.", there, early(0.45), False),
            ("judges", "judges", "Let judges look, and do what they say", f"{judged['total']:g} of 100 so far. Two or three rounds are worth it." if judged else "They say what costs you the most points while you can still change it.", bool(judged) and not (judged.get("sha") == sha and judged.get("todo")), by.get("features"), False)]
    if e["prizes"] or e["rules"]:
        rows.append(("prizes", "prizes", "Look at the prizes and the rules", "Which prizes are within reach, and what could get you turned away.", bool(d["fit"]), by.get("features"), False))
    rows += [("rehearsal", "rehearsal", "Rehearse the demo", "The project has changed since the last time, so go through it once more." if old(demo) else "From a fresh copy, the way it will be on the day.", bool(demo and demo.get("ok") and not old(demo)), by.get("freeze"), False),
             ("pitch", "pitch", "Write the pitch and the text to hand in", "What to say, what to show meanwhile, and what they may ask.", bool(d["kit"]), by.get("freeze"), False),
             ("slides", "pitch", "Make the slides", "From the pitch, for the parts that aren't the demo.", bool(d["deck"]), by.get("submit"), True),
             ("film", "rehearsal", "Record the video", "Many events ask for one. It also saves you if the demo fails on stage.", bool(d["film"]), by.get("submit"), not video),
             ("practise", "pitch", "Practise", "Say it out loud with the clock, and answer what the judges may ask.", len(d["grilled"]) >= 3, by.get("submit"), True),
             ("hand", "hand", "Hand it in", "Only you can do that. Most sites let you change it until the end.", bool(wanted) and all(x in d["handed"] for x in wanted), e["ends"] or None, False)]
    out, found = [], False
    for key, part, title, says, done, at, free in rows:
        state = "done" if done else "late" if at and at < now else "" if found or free else "now"
        found = found or state == "now"
        out.append({"key": key, "part": part, "title": title, "says": says, "state": state, "by": at, "free": free})
    return out


def turn(d: dict, sha: str, there: bool, tried: dict[str, int], now: float | None = None) -> dict:
    """What the autopilot does now. `tried` counts what it has done since it was switched on, so that it comes to an end."""
    e, phase = d["event"], H.phase(d["event"], now)
    n = lambda key: tried.get(key, 0)
    do = lambda op, says, **more: {"op": op, "says": says, "key": op, **more}
    team = lambda key, says, text: {"op": "team", "says": says, "key": key, "text": text}
    if not H.told(e):
        return do("stop", "Say first what the event asks for. The address of its page is enough.")
    if phase == "over":
        return do("stop", "The time is over.")
    if not there:
        if not d["ideas"]:
            return do("ideas", "looking for ideas") if not n("ideas") else do("stop", "There are no ideas. Say in the chat what you want to build.")
        i = d["ideas"]["list"][0]
        return do("stop", "The team hasn't built anything yet. Have a look at the chat.") if n("build") else team("build", f"having the team build {i['title']}", "\n\n".join(filter(None, [i["brief"], i["better"]])))
    judged, scores = d["judged"][-1] if d["judged"] else None, [j["total"] for j in d["judged"] if "total" in j]
    if not phase:
        if (not judged or judged.get("sha") != sha) and n("judge") <= n("improve"):
            return do("judge", "asking the judges")
        if judged and judged.get("sha") == sha and judged.get("todo") and n("improve") < ROUNDS and judged["total"] < ENOUGH and (not n("improve") or len(scores) < 2 or scores[-1] - scores[-2] >= GAIN):
            return team("improve", "having the team do what the judges said", H.goal(judged["todo"]))
    if (e["prizes"] or e["rules"]) and not d["fit"] and not n("fit"):
        return do("fit", "comparing it with the prizes and the rules")
    if phase != "freeze" and d["fit"] and not n("rules") and (wrong := broken(d["fit"])):
        return team("rules", "having the team put right what breaks the rules", wrong)
    if phase != "freeze" and n("rules") and d["fit"] and d["fit"].get("sha") != sha and n("fit") < 2:
        return do("fit", "checking the rules once more")
    how = d["start"]
    if not how:
        return do("how", "finding out how the project starts") if not n("how") else do("stop", "Nobody could find out how the project starts. Say it yourself, under Rehearsal.")
    if not how.get("ok"):
        return do("you", "Have a look at the commands that start the project, under Rehearsal. It goes on by itself after that.", part="rehearsal")
    demo = d["rehearsed"][-1] if d["rehearsed"] else None
    if not demo or demo.get("sha") != sha:
        if n("rehearse") < 6:
            return do("rehearse", "rehearsing the demo")
    elif not demo.get("ok"):
        if n("mend") < 3 and (goal := rehearse.todo(demo)):
            return team("mend", "having the team put right what went wrong in the rehearsal", goal)
        return do("stop", "The rehearsal still goes wrong. Have a look at it, under Rehearsal.")
    elif phase != "freeze" and not n("polish") and (goal := rehearse.todo(demo)):
        return team("polish", "having the team do what the rehearsal showed", goal)
    if not d["kit"]:
        return do("kit", "writing the pitch and the text to hand in") if not n("kit") else do("stop", "The pitch couldn't be written. Try it under Pitch.")
    if not d["deck"] and not n("deck"):
        return do("deck", "making the slides")
    if how["address"] and (not d["film"] or d["film"].get("sha") != sha) and n("film") < 2:
        return do("film", "recording the video")
    return do("done", "Everything is ready. What is left is yours: read the text, practise the pitch, and hand it in.", part="hand")


def broken(fit: dict) -> str:
    """What to ask the team for, so that nobody can turn the project away."""
    rows = [f"- {x['what']}: {x['fix']}" for x in fit["demands"] if x["state"] == "broken" and x["fix"]]
    return "The project breaks rules of the event, or lacks what has to be handed in. Put this right, with small changes, and keep everything else as it is:\n\n" + "\n".join(rows) if rows else ""


class Pilot:
    """Takes the steps one after the other. `booth` does the work, `team` is where a run can be started: `free()`, `tell(text)` and `status()`."""
    MAY_FAIL = ("fit", "deck", "film")  # it's better with them, but it goes on without

    def __init__(self, booth, team):
        self.booth, self.team = booth, team
        self.on, self.says, self.t, self.part = False, "", 0.0, ""
        self.log: list[dict] = []
        self.news: list[str] = []  # what the user should hear about even if they aren't looking
        self.lock, self.n = threading.Lock(), 0

    def start(self) -> None:
        if not self.team:
            raise ValueError("this needs the window of a project that is open")
        with self.lock:
            if self.on:
                return
            self.on, self.log, self.part, self.n = True, [], "", self.n + 1
            self.say("looking at what is there")
        threading.Thread(target=self._run, args=(self.n,), daemon=True).start()

    def say(self, text: str, part: str = "") -> None:
        if text != self.says:
            self.says, self.t, self.part = text, time.time(), part

    def stop(self, why: str = "", part: str = "", tell: bool = False) -> None:
        with self.lock:
            if self.on:
                self.on = False
                self.say(why, part)
                if tell:
                    self.news.append(why)

    def _note(self, text: str) -> None:
        self.log = [*self.log, {"t": time.time(), "says": text}][-40:]

    def _run(self, n: int) -> None:
        tried: dict[str, int] = {}
        doing: dict | None = None
        waited = ""
        here = lambda: self.on and self.n == n
        try:
            while here():
                time.sleep(EVERY)
                if "work" in self.booth.jobs:
                    continue
                if not self.team.free():
                    if not doing or doing["op"] != "team":
                        self.say("waiting until the team is done")
                    elif self.team.status() == "approval":
                        self.say("The team has a plan. It waits for your OK, in the chat.")
                    else:
                        self.say(doing["says"])
                    continue
                if doing and not here():
                    return
                if doing and doing["op"] == "team" and (how := self.team.status()) not in ("done", "idle"):
                    return self.stop(f"The team's work ended early ({how}). Have a look at the chat, then switch it on again.", tell=True)
                if doing and doing["op"] != "team" and self.booth.trouble and self.booth.trouble["t"] >= doing["t"]:
                    why = self.booth.trouble["says"]
                    if doing["op"] not in self.MAY_FAIL:
                        return self.stop(f"It didn't work: {why}", tell=True)
                    self._note(f"Went on without it: {why}")
                doing = None
                d, sha, there = self.booth.standing()
                todo = turn(d, sha, there, tried)
                if todo["op"] in ("stop", "done"):
                    if here():
                        self._note(todo["says"])
                    return self.stop(todo["says"], todo.get("part", ""), tell=True)
                if todo["op"] == "you":
                    self.say(todo["says"], todo["part"])
                    if waited != todo["says"]:
                        waited = todo["says"]
                        self.news.append(waited)
                    continue
                with self.lock:  # so that nothing begins once it's switched off
                    if not here():
                        return
                    self.say(todo["says"])
                    doing = {**todo, "t": time.time()}
                    if todo["op"] == "team":
                        self.team.tell(todo["text"])
                    else:
                        try:
                            self.booth.do({"op": todo["op"]}, True, "Autopilot")
                        except ValueError:  # someone was quicker
                            doing = None
                            continue
                    tried[todo["key"]] = tried.get(todo["key"], 0) + 1
                    self._note(todo["says"][0].upper() + todo["says"][1:])
        except Exception as e:  # shown on the page
            self.stop(f"It stopped because of a problem: {str(e) or type(e).__name__}", tell=True)
