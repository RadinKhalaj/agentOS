"""What models do for a hackathon besides building: read what the event asks for, come up with ideas, judge the project like a jury, find out how it
is started, and write the submission. They read a copy of the project that is thrown away, and change nothing in it.
"""
from __future__ import annotations

import asyncio
import contextlib
import html.parser
import re
import shutil
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

from . import gitops as g
from . import hackathon as H
from . import prompts as P
from . import slides
from .adapters import Turn
from .config import LEADERS, Config
from .mainline import there
from .orchestrator import Orchestrator, RunFailed, Store, latest_run, listed, new_run_id, new_state

PICTURES = "_screenshots"
BIG = 3_000_000  # bytes of a web page
WRONG = (KeyError, TypeError, ValueError, AttributeError)


class Trouble(Exception):
    """It didn't work, and the message says why."""


# ---- a place to work -----------------------------------------------------------------------------

def newest(root: Path) -> tuple[str, str]:
    """The commit with the most in it, and what that is: what a team has merged but not landed yet, else the user's branch."""
    head = g.out(root, "rev-parse", "HEAD")
    if path := latest_run(root):
        try:
            s = Store.peek(path)
            if not s["landed"] and any(map(there, s["tasks"])):
                sha = g.git(root, "rev-parse", "-q", "--verify", f"refs/heads/{s['integ']}", check=False).stdout.strip()
                if sha and sha != head and g.contains(root, sha, head):
                    return sha, "with what its team of agents has merged so far"
        except (OSError, *WRONG):
            pass
    return head, "as it is on its main branch"


def claims(root: Path) -> str:
    """What was asked for and what came of it, in the last run."""
    if path := latest_run(root):
        try:
            s = Store.peek(path)
            return "\n\n".join(filter(None, [s["goal"].strip()[:3000], s.get("result") and f"What was built, by their own account: {s['result'].strip()[:2000]}"]))
        except (OSError, *WRONG):
            pass
    return "(Nobody has written that down. See what is there.)"


async def whole(work, *args):
    """Do it in a thread, and to its end even if someone stops us meanwhile: half a copy couldn't be removed."""
    job = asyncio.ensure_future(asyncio.to_thread(work, *args))
    try:
        return await asyncio.shield(job)
    finally:
        await asyncio.wait([job])
        job.exception()


@contextlib.asynccontextmanager
async def desk(root: Path, cfg: Config, say, sha: str = "HEAD", attached=(), helpers=None):
    """An orchestrator without a run: it can ask models about a copy of the project. Nothing of it stays."""
    state = new_state(root, "", None)
    state.update(id=f"coach-{new_run_id()}", files=[*attached])
    store = Store(root / ".agentos" / "checks" / state["id"], state)
    try:
        orch = Orchestrator(root, cfg, store, lambda ev: ev["kind"] in ("tool", "text", "warn", "step") and say(f"{ev['agent'] or 'orchestrator'}: {ev['text'].strip().splitlines()[0][:140] if ev['text'].strip() else ''}"), helpers=helpers)
        orch.patient = False  # someone is waiting for it
        orch.meet_helpers()
        wt = orch.home / "main"
        try:
            if not orch.able():
                raise Trouble(f"none of the agents you allow ({listed(orch.s['only'])}) can work here" if orch.s["only"] else "there is no agent here that can work. See `agentos doctor`")
            await whole(g.add_copy, root, wt, sha)
            yield orch, wt
        except (RunFailed, g.GitError) as e:
            raise Trouble(str(e)) from None
        finally:
            orch.clear(wt)
            shutil.rmtree(orch.home, ignore_errors=True)
    finally:
        store.close()
        shutil.rmtree(store.path, ignore_errors=True)


def panel(orch: Orchestrator, n: int) -> list[list[str]]:
    """For each of n: who does it, and who else could. From as many vendors as there are, because they see different things."""
    able = [x for x in dict.fromkeys([*LEADERS, *orch.agents]) if x in orch.able()]
    first = {orch.agents[x].resolve_cli(): x for x in reversed(able)}
    line = [x for x in able if x in first.values()] + [x for x in able if x not in first.values()]
    return [[line[i % len(line)], *(x for x in line if x != line[i % len(line)])] for i in range(n)]


class Room:
    """As many at once as each agent may be used at once, and no more in all than the user lets work at the same time."""

    def __init__(self, orch: Orchestrator):
        self.orch, self.all, self.each = orch, asyncio.Semaphore(orch.cfg.run["max_agents"]), {}

    @contextlib.asynccontextmanager
    async def of(self, name: str):
        each = self.each.setdefault(name, asyncio.Semaphore(self.orch.room(name)))
        async with each, self.all:
            yield


async def ask(room: Room, who: list[str], prompt: str, schema: dict, wt: Path, job: str) -> tuple[str, dict]:
    """The answer of the first of these who can give one."""
    why = "nobody could answer"
    for name in who:
        async with room.of(name):
            if agent := room.orch.choose(name):  # only now, because it may have reached its limit while we waited
                r = await room.orch.call(agent, Turn(prompt, wt, readonly=True, schema=schema, timeout=900), job=job)
                if r.ok and isinstance(r.data, dict):
                    return name, r.data
                why = f"{name}: {r.error[:300]}"
    raise Trouble(why)


async def together(*jobs) -> list:
    """All that worked. If none did, what went wrong with the first."""
    done = await asyncio.gather(*jobs, return_exceptions=True)
    if not (good := [d for d in done if not isinstance(d, BaseException)]):
        raise done[0]
    return good


def usable(what: str):
    """A model's answer can be anything. This turns what can't be used into something to tell the user."""
    @contextlib.contextmanager
    def reading():
        try:
            yield
        except WRONG as e:
            raise Trouble(f"{what} came back in a form that can't be used ({e}). Try again") from None
    return reading()


def _left(e: dict) -> str:
    return f"Submissions close in {H.span(e['ends'] - time.time())}." if e["ends"] > time.time() else ""


def _spent(orch: Orchestrator) -> dict:
    return {"t": time.time(), "cost": round(orch.s["cost"], 4), "tokens": orch.s["tokens"]}


def _text(x) -> str:
    return str(x or "").strip()


# ---- what the event asks for ---------------------------------------------------------------------

class _Reader(html.parser.HTMLParser):
    """What a page says, without what it looks like."""
    SILENT = ("script", "style", "noscript", "svg", "template", "head")
    BREAKS = ("p", "div", "li", "br", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article", "td", "th", "dt", "dd", "header", "footer", "option")

    def __init__(self):
        super().__init__()
        self.out, self.silent = [], 0

    def handle_starttag(self, tag, attrs):
        self.silent += tag in self.SILENT
        if tag in self.BREAKS:
            self.out.append("\n")

    def handle_endtag(self, tag):
        self.silent = max(0, self.silent - (tag in self.SILENT))
        if tag in self.BREAKS:
            self.out.append("\n")

    def handle_data(self, data):
        if not self.silent:
            self.out.append(re.sub(r"\s+", " ", data))


def plain(page: str) -> str:
    reader = _Reader()
    reader.feed(page)
    reader.close()
    return "\n".join(line for x in "".join(reader.out).split("\n") if (line := " ".join(x.split())))


def fetch(url: str) -> str:
    """The text of a web page."""
    host = urlsplit(url).netloc
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; agentos)", "Accept": "text/html, text/plain"}), timeout=20) as r:
            kind, data = r.headers.get_content_type(), r.read(BIG)
            charset = r.headers.get_content_charset() or "utf-8"
    except urllib.error.HTTPError as e:
        with e:
            raise Trouble(f"{host} answered with HTTP {e.code}. Open the page yourself, copy its text and paste that") from None
    except (OSError, ValueError) as e:
        raise Trouble(f"can't reach {host}: {getattr(e, 'reason', None) or e}") from None
    if not kind.startswith("text/") and kind != "application/xhtml+xml":
        raise Trouble(f"that is a file ({kind}), not a page. Use `agentos hackathon -f FILE`, or paste its text")
    try:
        text = data.decode(charset, "replace")
    except LookupError:
        text = data.decode("utf-8", "replace")
    text = plain(text) if "html" in kind else text
    if len(text) < 200:
        raise Trouble("that page only shows its text in a browser. Copy it from there and paste it here")
    return text


async def read(root: Path, cfg: Config, text: str, say, attached=(), helpers=None) -> dict:
    """The facts of an event, from its page or from what it says about itself. For the user to check, so nothing is kept."""
    url = text.strip() if re.fullmatch(r"https?://\S+", text.strip()) else ""
    if url:
        say(f"reading {urlsplit(url).netloc}")
        text = await asyncio.to_thread(fetch, url)
    async with desk(root, cfg, say, attached=attached, helpers=helpers) as (orch, wt):
        d = await orch.think(P.facts(text[:60_000] or "It is in the attached files.", time.strftime("%A, %Y-%m-%d")), P.FACTS, wt)
    with usable("What the page says"):
        old = H.event(root)
        same = not old["ends"] or old["ends"] > time.time()  # then what someone said about the team and the judges holds, unless the page knows better
        found = {**{k: d.get(k) for k in ("name", "ends", "demo", "prizes", "rules", "ai", "submit")}, "criteria": d.get("judged_on"), "judges": H.jury(d.get("judges")), "url": url}
        if same:
            found.update(team=old["team"], judges=found["judges"] or old["judges"])
        try:
            return H.tidy(found)
        except ValueError:  # the time, which isn't always written so that anyone could understand it
            return H.tidy({**found, "ends": 0})


# ---- ideas ---------------------------------------------------------------------------------------

def _idea(d: dict) -> dict:
    hours = d.get("hours")
    return {**{k: _text(d[k]) for k in ("title", "pitch", "who", "wow", "fits", "prize", "risk", "brief")}, "hours": hours if type(hours) in (int, float) and 0 < hours < 1000 else 0}


async def ideas(root: Path, cfg: Config, wish: str, say, helpers=None) -> dict:
    """Different models look from different sides, and the orchestrator picks what can win."""
    e = H.event(root)
    async with desk(root, cfg, say, helpers=helpers) as (orch, wt):
        there = len(g.out(wt, "ls-files").split("\n")) > 1
        say("thinking of ideas")
        room = Room(orch)
        got = await together(*(ask(room, who, P.ideas(e, _left(e), angle, wish, there), P.IDEAS, wt, "ideas") for who, angle in zip(panel(orch, len(P.ANGLES)), P.ANGLES)))
        with usable("The ideas"):
            found = [{**_idea(i), "by": name} for name, d in got for i in d["ideas"][:4]]
            if not found:
                raise ValueError("there are none")
        say(f"choosing from {len(found)}")
        about = "\n\n".join(f"{n}. {i['title']}: {i['pitch']}\n   For: {i['who']}\n   In the demo: {i['wow']}\n   On what is judged: {i['fits']}\n   Risk: {i['risk']}\n   Hours: {i['hours']:g}" for n, i in enumerate(found, 1))
        try:
            d = await orch.think(P.choose(e, _left(e), wish, about), P.CHOICE, wt)
            with usable("The choice"):
                chosen = {p["number"]: {"score": min(max(int(p["score"]), 0), 100), "why": _text(p["why"]), "better": _text(p["better"])} for p in reversed(d["picked"]) if 0 < p["number"] <= len(found)}
        except (RunFailed, Trouble) as err:  # they are still worth seeing
            say(f"nobody could choose: {err}")
            chosen = {}
        best = sorted(({**found[n - 1], **c} for n, c in chosen.items()), key=lambda i: -i["score"])[:5] or [{**i, "score": None, "why": "", "better": ""} for i in found[:9]]
        out = {**_spent(orch), "wish": wish, "list": best}
    H.update(root, ideas=out)
    return out


# ---- the jury ------------------------------------------------------------------------------------

def pictures(root: Path, wt: Path, sha: str, last: dict | None = None) -> str:
    """Put what the last rehearsal saw where a model can look at it, if the project is still the same."""
    last = last or next(iter(H.load(root)["rehearsed"][::-1]), None)
    if not last or last.get("sha") != sha:
        return ""
    lines = []
    for shot in last.get("shots", []):
        source = root / ".agentos" / "rehearsals" / str(last.get("id")) / str(shot.get("file"))
        if source.is_file():
            (wt / PICTURES).mkdir(exist_ok=True)
            shutil.copyfile(source, wt / PICTURES / source.name)
            lines.append(f"- {PICTURES}/{source.name}: {shot.get('shows')}")
    return "\n".join(lines)


def _fixes(raw, names, most: int) -> list[dict]:
    return [{"what": _text(f["what"]), "criterion": f["criterion"] if f["criterion"] in names else "", "why": _text(f["why"]), "minutes": f["minutes"] if type(f["minutes"]) is int and 0 < f["minutes"] < 1000 else 15}
            for f in raw[:most] if _text(f["what"])]


async def judge(root: Path, cfg: Config, say, helpers=None) -> dict:
    """The judges this event has, or the usual three, on different models as far as there are enough, and what to do about what they say."""
    sha, what = newest(root)
    e, kit = H.event(root), H.load(root)["kit"] or {}
    rows, jury, script = e["criteria"] or H.USUAL, e["judges"] or H.THREE, H.script(kit) if kit.get("script") else ""
    names = [c["name"] for c in rows]
    async with desk(root, cfg, say, sha, helpers=helpers) as (orch, wt):
        if not g.out(wt, "ls-files"):
            raise Trouble("there is nothing to judge yet. Build something first")
        shots, schema = pictures(root, wt, sha), P.judging(P.JUDGE, rows)
        say(f"{len(jury)} judges look at it" if len(jury) > 1 else "the judge looks at it")
        room, done = Room(orch), []

        async def one(line, who) -> dict:
            name, d = await ask(room, line, P.judge(e, rows, _left(e), who, what, shots, claims(root), script), schema, wt, "judge")
            with usable("What a judge said"):
                marks = {m["criterion"]: {"criterion": m["criterion"], "score": min(max(float(m["score"]), 0.0), 10.0), "why": _text(m["why"])} for m in reversed(d["marks"]) if m["criterion"] in names}
                if not marks:
                    raise ValueError("no scores")
                out = {"agent": name, "as": who["name"], "marks": [marks[n] for n in names if n in marks], "total": H.total(rows, {n: m["score"] for n, m in marks.items()}),
                       "best": _text(d["best"]), "worst": _text(d["worst"]), "questions": [_text(q) for q in d["questions"][:3]], "fixes": _fixes(d["fixes"], names, 5)}
            done.append(out)
            say(f"{len(done)} of {len(jury)} done. {who['name']}: {out['total']:g} of 100")
            return out
        judges = await together(*(one(line, who) for line, who in zip(panel(orch, len(jury)), jury)))
        total, table = H.verdict(rows, judges)
        fixes = [f for j in judges for f in j.pop("fixes")]
        say("deciding what to do about it")
        said = "\n\n".join(f"{j['as']}, {j['total']:g} of 100\n" + "\n".join(f"- {m['criterion']}: {m['score']:g} of 10. {m['why']}" for m in j["marks"]) + f"\nFor it: {j['best']}\nAgainst it: {j['worst']}" for j in judges)
        try:
            d = await orch.think(P.rank(e, rows, _left(e), said, "\n".join(f"- {f['what']} ({f['criterion']}, about {f['minutes']} min): {f['why']}" for f in fixes) or "(nothing)"), P.judging(P.TODO, rows), wt)
            with usable("What to do next"):
                todo, says = _fixes(d["todo"], names, 8), _text(d["says"])
        except (RunFailed, Trouble) as err:
            say(f"nobody could put it in order: {err}")
            todo, says = H.order(rows, table, fixes)[:6], ""
        out = {**_spent(orch), "sha": sha, "total": total, "marks": table, "judges": judges, "todo": todo, "says": says, "questions": [*dict.fromkeys(q for j in judges for q in j["questions"] if q)],
               "seen": bool(shots), "heard": bool(script), "usual": not e["criteria"], "jury": jury}
    H.update(root, judged=out)
    return out


# ---- what can be won, and what is allowed --------------------------------------------------------

async def fit(root: Path, cfg: Config, say, helpers=None) -> dict:
    """Which prizes are within reach, and what the rules say against it."""
    sha, _ = newest(root)
    e = H.event(root)
    if not (e["prizes"] or e["rules"] or e["submit"] or e["ai"]):
        raise Trouble("nobody has said yet what there is to win, or what the rules are. Say that under Event first")
    names = [p["name"] for p in e["prizes"]]
    async with desk(root, cfg, say, sha, helpers=helpers) as (orch, wt):
        if not g.out(wt, "ls-files"):
            raise Trouble("there is nothing to look at yet. Build something first")
        say("comparing the project with the prizes and the rules")
        d = await orch.think(P.fit(e, _left(e), claims(root)), P.prizes(P.FIT, names), wt)
        with usable("What can be won"):
            found = {c["prize"]: {"prize": c["prize"], "reach": c["reach"], "has": _text(c["has"]), "needs": _text(c["needs"]) if c["reach"] != "far" else "", "minutes": max(0, int(c["minutes"]))} for c in reversed(d["chances"])}
            out = {**_spent(orch), "sha": sha, "says": _text(d["says"]), "chances": sorted((found[n] for n in dict.fromkeys(names) if n in found), key=lambda c: ("close", "possible", "far").index(c["reach"])),
                   "demands": sorted(({k: _text(x[k]) for k in ("what", "state", "why", "fix")} for x in d["demands"][:30] if _text(x["what"])), key=lambda x: ("broken", "open", "met").index(x["state"]))}
    H.update(root, fit=out)
    return out


# ---- starting it, and presenting it --------------------------------------------------------------

async def starting(root: Path, cfg: Config, say, helpers=None) -> dict:
    """The commands for a rehearsal. Nothing runs until the user has agreed to them."""
    sha, _ = newest(root)
    async with desk(root, cfg, say, sha, helpers=helpers) as (orch, wt):
        if not g.out(wt, "ls-files"):
            raise Trouble("there is nothing to start yet. Build something first")
        say("finding out how it starts")
        d = await orch.think(P.starting(claims(root)), P.START, wt)
        with usable("How it starts"):
            how = {**H.tidy_start(d), "ok": False}
    H.update(root, start=how)
    return how


async def kit(root: Path, cfg: Config, say, helpers=None) -> dict:
    """What to hand in, and what to say on stage."""
    sha, _ = newest(root)
    e, last = H.event(root), next(iter(H.load(root)["judged"][::-1]), None)
    judged = last and "\n".join(filter(None, [last.get("says"), *(f"- They would ask: {q}" for q in last.get("questions", []))]))
    async with desk(root, cfg, say, sha, helpers=helpers) as (orch, wt):
        if not g.out(wt, "ls-files"):
            raise Trouble("there is nothing to present yet. Build something first")
        shots = pictures(root, wt, sha)
        say("writing the submission")
        d = await orch.think(P.kit(e, _left(e), claims(root), judged, shots), P.KIT, wt)
        with usable("The submission"):
            out = {**_spent(orch), "sha": sha, **{k: _text(d[k]) for k in ("title", "tagline", "story", "backup")}, "built_with": [_text(x) for x in d["built_with"]], "missing": [_text(x) for x in d["missing"]],
                   "script": [{"seconds": min(max(int(p["seconds"]), 1), 3600), "say": _text(p["say"]), "show": _text(p["show"])} for p in d["script"]],
                   "asked": [{"question": _text(q["question"]), "answer": _text(q["answer"])} for q in d["asked"]]}
            if not out["title"] or not out["script"]:
                raise ValueError("it has no title or no pitch")
    H.keep_kit(root, out)
    return out


def _kit(root: Path) -> dict:
    if not (k := H.load(root)["kit"]):
        raise Trouble("write the pitch first, because this is made from it")
    return k


async def deck(root: Path, cfg: Config, say, helpers=None) -> dict:
    """The slides for the pitch."""
    k, (sha, _) = _kit(root), newest(root)
    last = next((r for r in reversed(H.load(root)["rehearsed"]) if r.get("shots")), None)
    async with desk(root, cfg, say, sha, helpers=helpers) as (orch, wt):
        shots = pictures(root, wt, last["sha"], last) if last else ""
        say("making the slides")
        d = await orch.think(P.deck(H.event(root), H.script(k), H.submission(k), shots), P.SLIDES, wt)
        with usable("The slides"):
            there = {s["file"] for s in last["shots"]} if last else set()
            rows = [{**s, "picture": Path(str(s["picture"])).name if Path(str(s["picture"])).name in there else ""} for s in d["slides"]]
            out = {**_spent(orch), **slides.tidy({"accent": d["accent"], "slides": rows}), "run": last["id"] if last else "", "said": H.script(k)}
    slides.keep(root, out)
    return out


async def walk(root: Path, cfg: Config, how: dict, say, helpers=None) -> dict:
    """What is done on the screen in the video, part by part."""
    d, k, (sha, _) = H.load(root), _kit(root), newest(root)
    old = d["film"] or {}
    async with desk(root, cfg, say, sha, helpers=helpers) as (orch, wt):
        say("deciding what to show in the video")
        got = await orch.think(P.walk(H.script(k), how, "\n".join(f"- {t}" for t in old.get("missed", []))), P.WALK, wt)
        with usable("What to show"):
            scenes = [[{x: _text(a[x]) for x in ("do", "on", "text")} for a in s["acts"][:8]] for s in got["scenes"]][:len(k["script"])]
            out = {**_spent(orch), "sha": sha, "said": H.script(k), "scenes": scenes + [[]] * (len(k["script"]) - len(scenes))}
    H.update(root, walk=out)
    return out


# ---- practising what they ask --------------------------------------------------------------------

async def grill(root: Path, cfg: Config, question: str, who: str, answer: str, say, helpers=None) -> dict:
    """What a judge makes of an answer, and what they would ask next."""
    sha, _ = newest(root)
    d, e = H.load(root), H.event(root)
    judge = next((j for j in [*e["judges"], *H.JURY] if j["name"].lower() == who.lower()), {"name": who or "Judge", "about": ""})
    async with desk(root, cfg, say, sha, helpers=helpers) as (orch, wt):
        say(f"{judge['name']} thinks about your answer")
        got = await orch.think(P.grill(e, judge, claims(root), [t for t in d["grilled"][-4:] if t.get("as") == judge["name"]], question, answer), P.GRILL, wt)
        with usable("What the judge said"):
            out = {**_spent(orch), "as": judge["name"], "question": question, "answer": answer, "points": min(max(int(got["points"]), 0), 10), **{k: _text(got[k]) for k in ("good", "improve", "example", "follow")}}
    H.update(root, grilled=out)
    return out
