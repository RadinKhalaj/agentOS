"""The Hackathon tab: what it shows, and having something done about it. One thing at a time, in a thread of its own, so the page and a run go on
meanwhile. Being online is apart from that, because it lasts.
"""
from __future__ import annotations

import asyncio
import re
import threading
import time
from pathlib import Path

from . import coach, qr, rehearse
from . import gitops as g
from . import hackathon as H

PLAIN = re.compile(r"(?i)^(readme|licen[cs]e|copying)(\.\w+)?$|^\.git\w+$|^\.agentos/")  # not a project yet
ASK_AGAIN = 120  # seconds until we ask GitHub again whether everyone can see the repository
WHAT = {"read": "reading about the event", "ideas": "looking for ideas", "judge": "the judges are at it", "how": "finding out how the project starts", "rehearse": "rehearsing", "kit": "writing the submission", "online": "putting it online"}


def built(root: Path, sha: str) -> bool:
    """Is there more than a README?"""
    return any(not PLAIN.search(f) for f in g.git(root, "ls-tree", "-r", "--name-only", sha, check=False).stdout.splitlines())


def advise(d: dict, sha: str, there: bool, now: float | None = None) -> dict:
    """What to do next, and in which part of the tab that is."""
    e, phase = d["event"], H.phase(d["event"], now)
    judged, demo = d["judged"][-1] if d["judged"] else None, d["rehearsed"][-1] if d["rehearsed"] else None
    say = lambda part, says: {"part": part, "says": says}
    if not H.told(e):
        return say("event", "Say what the event asks for. The address of its page is enough, and from then on everything is planned around it.")
    if phase == "over":
        return say("", "It's over. From here on this is a project like any other.")
    if not there:
        return say("ideas", "Pick an idea and have the team build it." if d["ideas"] else "Nothing is built yet. Get ideas that fit what is judged, or say in the chat what you want to build.")
    if phase != "freeze":
        if not judged:
            return say("judges", "There is something to show. Let the judges have a look at it.")
        if judged.get("sha") == sha and judged.get("todo"):
            return say("judges", "The judges said what to change. Have the team do that.")
    if not demo:
        return say("rehearsal", "Rehearse the demo. That starts a fresh copy of the project, the way it will be on the day.")
    if demo.get("sha") == sha and not demo.get("ok"):
        return say("rehearsal", "The rehearsal went wrong. Have the team put that right, then rehearse again.")
    if not d["kit"]:
        return say("pitch", "Write what to hand in and what to say on stage.")
    if demo.get("sha") != sha and phase:
        return say("rehearsal", "The project has changed since the last rehearsal. Go through it once more.")
    if judged and judged.get("sha") != sha and not phase:
        return say("judges", "The project has changed since the judges saw it. Ask them again.")
    return say("hand", "Go through the list and hand it in. Most sites let you change it until the end.")


def sat(judged: dict) -> list[str]:
    """Who gave these scores. Only those from the same kinds of judges can be compared."""
    return sorted(H.called(j.get("as")) for j in judged.get("judges", []))


class Booth:
    """`config` gives the settings as they are now, and `helpers` are the teammates' computers that lend their agents."""

    def __init__(self, root: Path, config, helpers=None):
        self.root, self.config, self.helpers = root, config, helpers
        self.jobs: dict[str, dict] = {}  # "work" and "online"
        self.trouble: dict | None = None  # what went wrong last
        self.draft: dict | None = None  # what was read about the event, until someone has looked at it
        self.url = ""  # where it's online
        self.known = {"repo": "", "at": 0.0, "public": None}
        self.checked = "", False  # whether there is anything in the commit we looked at last
        self.lock = threading.Lock()

    # ---- having something done ----

    def start(self, what: str, make, by: str = "") -> None:
        """`make(say)` is what to await."""
        slot = "online" if what == "online" else "work"
        with self.lock:
            if slot in self.jobs:
                raise ValueError(f"one thing at a time: {WHAT[self.jobs[slot]['what']]}")
            job = self.jobs[slot] = {"what": what, "says": "", "t": time.time(), "by": by, "task": None, "over": False}
            job["thread"] = threading.Thread(target=self._run, args=(slot, job, make), daemon=True)
        self.trouble = None
        job["thread"].start()

    def _run(self, slot: str, job: dict, make) -> None:
        async def work():
            job["task"] = asyncio.get_running_loop(), asyncio.current_task()
            if not job["over"]:
                await make(lambda text: job.update(says=text))
        try:
            asyncio.run(work())
        except asyncio.CancelledError:
            pass
        except Exception as e:  # shown on the page, which is where it was asked for
            self.trouble = {"what": job["what"], "says": str(e) or type(e).__name__, "t": time.time()}
        finally:
            with self.lock:
                del self.jobs[slot]
            if slot == "online":
                self.url = ""

    def stop(self, slot: str) -> None:
        if (job := self.jobs.get(slot)) and not job["over"]:  # a second time would also stop it from removing what it made
            job.update(over=True, says="stopping")
            if job["task"]:
                loop, task = job["task"]
                try:
                    loop.call_soon_threadsafe(task.cancel)
                except RuntimeError:  # it's just over
                    pass

    def close(self) -> None:
        jobs = [*self.jobs.values()]
        for slot in ("work", "online"):
            self.stop(slot)
        for job in jobs:  # they still remove what they started
            job["thread"].join(15)

    # ---- what can be asked for ----

    def do(self, d: dict, own: bool, by: str = "") -> dict:
        root, op, cfg = self.root, str(d.get("op", "")), self.config
        text = str(d.get("text") or "").strip()
        if op in ("how", "start", "online", "offline", "forget") and not own:
            raise ValueError("only the host can do that, because it runs on their computer" if op != "forget" else "only the host can do that")
        if op == "save":
            H.save(root, d.get("event"))
            self.draft = None
        elif op == "drop":
            self.draft = None
        elif op == "forget":
            H.update(root, event=dict(H.EMPTY), handed=[])
        elif op == "read":
            if not text:
                raise ValueError("paste the address of the event's page, or what it says")

            async def reading(say):
                self.draft = await coach.read(root, cfg(), text, say, helpers=self.helpers)
            self.start("read", reading, by)
        elif op == "ideas":
            self.start("ideas", lambda say: coach.ideas(root, cfg(), text[:4000], say, helpers=self.helpers), by)
        elif op == "jury":
            H.seat(root, d.get("judges"))
        elif op == "judge":
            self.start("judge", lambda say: coach.judge(root, cfg(), say, helpers=self.helpers), by)
        elif op == "how":
            self.start("how", lambda say: coach.starting(root, cfg(), say, helpers=self.helpers), by)
        elif op == "start":  # the host looked at the commands, and perhaps changed them
            H.update(root, start={**H.tidy_start(d.get("start")), "ok": True})
        elif op in ("rehearse", "online"):
            how = H.load(root)["start"]
            if not how or not how.get("ok"):
                raise ValueError("the host has to look at the commands first, because they run on their computer")
            if op == "online":
                self.start("online", lambda say: rehearse.online(root, cfg(), how, say, lambda url: setattr(self, "url", url)), by)
            else:
                self.start("rehearse", lambda say: rehearse.rehearse(root, cfg(), how, say), by)
        elif op == "kit":
            self.start("kit", lambda say: coach.kit(root, cfg(), say, helpers=self.helpers), by)
        elif op == "keep":
            H.keep_kit(root, H.tidy_kit(H.load(root)["kit"], d.get("kit")))
        elif op == "tick":
            handed = [x for x in H.load(root)["handed"] if x != text]
            H.update(root, handed=[*handed, text[:200]][-40:] if d.get("on") and text else handed)
        elif op == "stop":
            self.stop("work")
        elif op == "offline":
            self.stop("online")
        else:
            raise ValueError("unknown request")
        return self.view(own, bool(d.get("list")))

    # ---- what there is to see ----

    def public(self, repo: str) -> bool | None:
        """Can everyone see the repository? The answer comes later, so that the page doesn't have to wait for GitHub."""
        if repo != self.known["repo"]:
            self.known = {"repo": repo, "at": 0.0, "public": None}
        if time.time() - self.known["at"] > ASK_AGAIN:
            known = self.known
            known["at"] = time.time()
            threading.Thread(target=lambda: known.update(public=rehearse.public(repo)), daemon=True).start()
        return self.known["public"]

    def view(self, own: bool, check: bool = False) -> dict:
        """`check` goes through the list for handing it in, which takes a little longer."""
        work, on, now = self.jobs.get("work"), self.jobs.get("online"), time.time()  # first: what isn't going on any more has left its result
        d = H.load(self.root)
        e, sha = d["event"], coach.newest(self.root)[0]
        if self.checked[0] != sha:
            self.checked = sha, built(self.root, sha)
        judged, demo, kit, how = d["judged"][-1] if d["judged"] else None, d["rehearsed"][-1] if d["rehearsed"] else None, d["kit"], d["start"]
        jury, scores = e["judges"] or H.THREE, [j for j in d["judged"] if "total" in j]
        return {
            "event": e, "told": H.told(e), "phase": H.phase(e, now), "marks": H.marks(e), "usual": [c["name"] for c in H.USUAL], "draft": self.draft, "own": own,
            "jury": jury, "kinds": H.JURY, "most": H.MOST, "ideas": d["ideas"],
            "scores": [[j["t"], j["total"]] for j in scores], "others": len(scores) > 1 and sat(scores[-1]) != sat(scores[-2]),
            "judged": judged and {**judged, "now": judged.get("sha") == sha, "same": judged.get("jury", H.THREE) == jury, "goal": H.goal(judged["todo"]) if judged.get("todo") else ""},
            "start": how, "demos": len(d["rehearsed"]), "demo": demo and {**demo, "now": demo.get("sha") == sha, "goal": rehearse.todo(demo)},
            "kit": kit and {**kit, "now": kit.get("sha") == sha, "submission": H.submission(kit), "pitch": H.pitch(kit)},
            "list": rehearse.checklist(self.root, self.public) if check else None, "handed": d["handed"],
            "next": advise(d, sha, self.checked[1], now),
            "doing": work and {"what": work["what"], "title": WHAT[work["what"]], "says": work["says"], "t": work["t"], "by": work["by"]}, "trouble": self.trouble,
            "online": on and {"url": self.url, "says": on["says"], "qr": qr.path(self.url) if self.url else None}}

    def shot(self, run: str, file: str) -> bytes | None:
        """A picture from a rehearsal."""
        path = self.root / ".agentos" / "rehearsals" / run / file
        return path.read_bytes() if re.fullmatch(r"[\w-]{1,80}", run) and re.fullmatch(r"\w{1,20}\.png", file) and path.is_file() else None
