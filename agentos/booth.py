"""The Hackathon tab: what it shows, and having something done about it. One thing at a time, in a thread of its own, so the page and a run go on
meanwhile. Being online is apart from that, because it lasts.
"""
from __future__ import annotations

import asyncio
import re
import threading
import time
from pathlib import Path

from . import coach, film, pilot, qr, rehearse, slides
from . import gitops as g
from . import hackathon as H
from .viewer import NoPicture

PLAIN = re.compile(r"""(?ix) ^(readme|licen[cs]e|copying)(\.\w+)?$ | ^\.[^/]+$ | ^\.(agentos|github|vscode|idea)/
                       | \.(md|mdx|txt|rst|pdf|docx?|pptx?|xlsx?|csv|tsv|png|jpe?g|gif|svg|webp|ico|mp[34]|mov|wav|[to]tf|woff2?)$""")  # settings, notes, pictures and data
LASTS = ("online", "show")  # until someone stops it
OWN = {"how", "start", "online", "show", "offline", "film", "auto"}  # these run on the host's computer, or go on by themselves
ASK_AGAIN = 120  # seconds until we ask GitHub again whether everyone can see the repository
WHAT = {"read": "reading about the event", "ideas": "looking for ideas", "judge": "the judges are at it", "how": "finding out how the project starts", "rehearse": "rehearsing", "kit": "writing the submission", "online": "putting it online", "show": "getting it ready to show",
        "fit": "comparing it with the prizes and the rules", "deck": "making the slides", "film": "recording the video", "grill": "thinking about your answer"}


def built(root: Path, sha: str) -> bool:
    """Is there something of a product yet? What it's going to be made from doesn't count."""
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

    def __init__(self, root: Path, config, helpers=None, team=None):
        self.root, self.config, self.helpers = root, config, helpers
        self.pilot = pilot.Pilot(self, team)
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
        slot = "online" if what in LASTS else "work"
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
        self.pilot.stop()
        jobs = [*self.jobs.values()]
        for slot in ("work", "online"):
            self.stop(slot)
        for job in jobs:  # they still remove what they started
            job["thread"].join(15)

    # ---- what can be asked for ----

    def do(self, d: dict, own: bool, by: str = "") -> dict:
        root, op, cfg = self.root, str(d.get("op", "")), self.config
        text = str(d.get("text") or "").strip()
        if op in (*OWN, "forget") and not own:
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
        elif op in ("rehearse", "online", "show", "film"):
            known = H.load(root)
            how, safe = known["start"], known["safe"] if d.get("safe") else None
            if not how or not how.get("ok"):
                raise ValueError("the host has to look at the commands first, because they run on their computer")
            if op in LASTS:
                run, how, sha = getattr(rehearse, op), safe["how"] if safe else how, safe["sha"] if safe else ""
                self.start(op, lambda say: run(root, cfg(), how, say, lambda url: setattr(self, "url", url), sha), by)
            elif op == "film":
                self.start("film", lambda say: film.film(root, cfg(), how, say, helpers=self.helpers, again=bool(d.get("again"))), by)
            else:
                self.start("rehearse", lambda say: rehearse.rehearse(root, cfg(), how, say), by)
        elif op == "kit":
            self.start("kit", lambda say: coach.kit(root, cfg(), say, helpers=self.helpers), by)
        elif op == "fit":
            self.start("fit", lambda say: coach.fit(root, cfg(), say, helpers=self.helpers), by)
        elif op == "deck":
            self.start("deck", lambda say: coach.deck(root, cfg(), say, helpers=self.helpers), by)
        elif op == "keepdeck":
            if not (old := H.load(root)["deck"]):
                raise ValueError("there is nothing to change yet")
            slides.keep(root, {**old, **slides.tidy(d.get("deck") or {}, old)})
        elif op == "grill":
            question, who = str(d.get("question") or "").strip()[:1000], str(d.get("as") or "").strip()[:80]
            if not text or not question:
                raise ValueError("say what you would answer")
            self.start("grill", lambda say: coach.grill(root, cfg(), question, who, text[:4000], say, helpers=self.helpers), by)
        elif op == "auto":
            self.pilot.start() if d.get("on") else self.pilot.stop("You switched it off.")
        elif op == "keep":
            H.keep_kit(root, H.tidy_kit(H.load(root)["kit"], d.get("kit")))
        elif op == "tick":
            handed = [x for x in H.load(root)["handed"] if x != text]
            H.update(root, handed=[*handed, text[:200]][-40:] if d.get("on") and text else handed)
        elif op == "stop":
            self.pilot.stop("You stopped what it was doing.")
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

    def standing(self) -> tuple[dict, str, bool]:
        """(everything that is known, the newest commit, whether there is a project in it)"""
        d, sha = H.load(self.root), coach.newest(self.root)[0]
        if self.checked[0] != sha:
            self.checked = sha, built(self.root, sha)
        return d, sha, self.checked[1]

    def view(self, own: bool, check: bool = False) -> dict:
        """`check` goes through the list for handing it in, which takes a little longer."""
        work, on, now = self.jobs.get("work"), self.jobs.get("online"), time.time()  # first: what isn't going on any more has left its result
        d, sha, there = self.standing()
        e, p = d["event"], self.pilot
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
            "next": advise(d, sha, there, now), "path": pilot.path(d, sha, there, now), "pilot": {"on": p.on, "says": p.says, "t": p.t, "part": p.part, "log": p.log, "can": bool(p.team and p.team.send)},
            "fit": d["fit"] and {**d["fit"], "now": d["fit"].get("sha") == sha, "goal": pilot.broken(d["fit"])},
            "deck": d["deck"] and {**{k: v for k, v in d["deck"].items() if k != "said"}, "now": not kit or d["deck"].get("said") == H.script(kit)}, "looks": slides.LOOKS,
            "film": d["film"] and {**{k: v for k, v in d["film"].items() if k != "said"}, "now": d["film"].get("sha") == sha and (not kit or d["film"].get("said") == H.script(kit))},
            "safe": d["safe"] and {"t": d["safe"]["t"], "now": d["safe"]["sha"] == sha}, "grilled": d["grilled"][-12:], "asks": H.pool(judged, kit, d["grilled"])[:12],
            "doing": work and {"what": work["what"], "title": WHAT[work["what"]], "says": work["says"], "t": work["t"], "by": work["by"]}, "trouble": self.trouble,
            "online": on and {"url": self.url, "says": on["says"], "what": on["what"], "qr": qr.path(self.url) if self.url and on["what"] == "online" else None}}

    def file(self, what: str) -> tuple[bytes, str] | None:
        """(what is in it, its type): the slides as a page or a PDF, or the video."""
        from .app import browser
        if what == "slides" and slides.path(self.root).is_file():
            return slides.path(self.root).read_bytes(), "text/html; charset=utf-8"
        if what == "pdf" and slides.path(self.root).is_file():
            if not (exe := browser()):
                raise ValueError("a PDF needs Chrome or Edge on the host's computer. You can also open the slides and print them")
            try:
                return slides.pdf(self.root, exe), "application/pdf"
            except NoPicture as e:
                raise ValueError(str(e)) from None
        if what == "video" and (made := H.load(self.root)["film"]) and (path := film.place(self.root) / Path(str(made["file"])).name).is_file():
            return path.read_bytes(), "video/webm"
        return None

    def shot(self, run: str, file: str) -> bytes | None:
        """A picture from a rehearsal."""
        path = self.root / ".agentos" / "rehearsals" / run / file
        return path.read_bytes() if re.fullmatch(r"[\w-]{1,80}", run) and re.fullmatch(r"\w{1,20}\.png", file) and path.is_file() else None
