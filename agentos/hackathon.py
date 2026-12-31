"""What a project is for, if that is a hackathon: when it ends, how it's judged and by whom, and what there is to win.

All of it is optional. Once it's there, plans fit the time that is left and what counts, and you hear when to stop adding things.
It's kept in the project's .agentos/hackathon.json, which git ignores, together with what came of it: ideas, what the judges
said, rehearsals and the submission.
"""
from __future__ import annotations

import json
import math
import re
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

from . import prompts as P
from . import system

EMPTY = {"name": "", "url": "", "ends": 0.0, "since": 0.0, "demo": 3.0, "criteria": [], "judges": [], "prizes": [], "rules": "", "ai": "", "submit": [], "team": ""}
# What judges look at nearly everywhere, for when nobody says.
USUAL = [{"name": "Idea", "weight": 1.0, "about": "new, and not what every other team has"}, {"name": "Usefulness", "weight": 1.0, "about": "a real problem, solved for someone in particular"},
         {"name": "Execution", "weight": 1.0, "about": "it really works, and it wasn't trivial to build"}, {"name": "Design", "weight": 1.0, "about": "clear and pleasant to use at first sight"},
         {"name": "Demo", "weight": 1.0, "about": "easy to follow, and hard to forget"}]
# Who judges nearly everywhere, and what they look for. The first three when nobody says, and more of them when all we know is how many there are.
JURY = [{"name": "Engineer", "about": "what really works, going by the code, what is only put on for the demo, and what was hard to build"},
        {"name": "Designer", "about": "what someone sees who opens it for the first time: what is this, what do I do first, does it feel finished?"},
        {"name": "Sponsor", "about": "a real problem, something new, and a reason to remember it tomorrow, after thirty pitches today"},
        {"name": "User", "about": "whether it helps with something they really do, and whether they would still use it next week"},
        {"name": "Expert in the field", "about": "whether it is right, what has been tried before, and what would go wrong with it in practice"},
        {"name": "Product manager", "about": "one thing done well for someone in particular, and what was left out on purpose"},
        {"name": "Investor", "about": "who would pay for it, how many of them there are, and why nobody has done it yet"},
        {"name": "Security expert", "about": "what it knows about people and where that goes, and what someone could do with it who means harm"},
        {"name": "AI researcher", "about": "whether a model does something in it that simple rules couldn't, and how the team knows that it is right"},
        {"name": "Accessibility expert", "about": "whether it works without a mouse, for people who don't see or hear well, and on a slow phone"},
        {"name": "Journalist", "about": "the story in one sentence, the person it is about, and the picture that goes with it"},
        {"name": "Organizer", "about": "whether it fits the theme and the rules, and what was built during the event itself"}]
THREE = JURY[:3]
MOST = 12  # judges, because each of them is one more question to a model
# Minutes before the end, for an event of eight hours or more.
STEPS = ((120, "features", "No new features from here on", "Finish, fix and polish what is there."),
         (60, "freeze", "Freeze the code", "Rehearse the demo from a fresh copy, and record a video of it in case something fails."),
         (30, "submit", "Hand it in now", "Most sites let you change it until the end."),
         (10, "last", "Ten minutes left", "What isn't handed in now may not count."))
FULL = 8 * 3600
KEEP = {"judged": 30, "rehearsed": 10, "grilled": 40}
_lock = threading.RLock()
_seen: dict[Path, tuple] = {}


# ---- what is known -------------------------------------------------------------------------------

def moment(text: str, now: float | None = None) -> float:
    """A time as people write it: "2026-03-08 12:00", "18:00" for the next one, "24h" from now, or with a time zone, "2026-03-08T12:00-05:00"."""
    now, text = now or time.time(), text.strip()
    if m := re.fullmatch(r"(?:in\s+|\+)?(\d+(?:\.\d+)?)\s*(m|min|minutes?|h|hours?|d|days?)", text, re.I):
        return now + float(m[1]) * {"m": 60, "h": 3600, "d": 86400}[m[2][0].lower()]
    try:
        if m := re.fullmatch(r"(\d{1,2}):(\d{2})", text):
            t = datetime.fromtimestamp(now).replace(hour=int(m[1]), minute=int(m[2]), second=0, microsecond=0)
            return (t if t.timestamp() > now else t + timedelta(days=1)).timestamp()
        if re.fullmatch(r"\d{4}-\d\d-\d\d", text):
            text += "T23:59"
        return datetime.fromisoformat(text).timestamp()
    except (ValueError, OverflowError, OSError):
        raise ValueError(f"{text[:40]!r} isn't a time I understand. Write it like 2026-11-08 18:00, 18:00 or 24h") from None


def _line(x, most: int) -> str:
    return " ".join(str(x or "").split())[:most].strip()


def _number(x, low: float, high: float, otherwise: float) -> float:
    try:
        n = float(x)
    except (TypeError, ValueError):
        return otherwise
    return min(max(n, low), high) if math.isfinite(n) and n > 0 else otherwise


def listed(text: str, weights: bool = False) -> list[dict]:
    """Criteria or prizes as people write them: one per line, like "Impact 30%: who is helped", or without explanations all in one, "Impact 30, Design 20"."""
    lines, rows = [x for x in text.splitlines() if x.strip()], []
    for line in lines[0].split(",") if len(lines) == 1 and ":" not in text else lines:
        name, _, about = re.sub(r"^\s*(?:[-*\u2022]|\d+[.)])\s+", "", line).partition(":")
        m = re.fullmatch(r"(.*?\S)[\s(]+(\d+(?:\.\d+)?)\s*(?:%|points?|pts?\.?)?\)?", name.strip()) if weights else None
        rows.append({"name": m[1] if m else name, "weight": m and m[2], "about": about})
    return rows


_COUNT = {word: n for n, word in enumerate("one two three four five six seven eight nine ten eleven twelve".split(), 1)}


def called(name) -> str:
    """What a judge is, without the article: "an engineer" is Engineer."""
    name = re.sub(r"^(?:an?|the)\s+", "", _line(name, 80), flags=re.I)
    return name[:1].upper() + name[1:]


def jury(x) -> list[dict]:
    """Who judges, as people write it: how many there are, "5", or who they are, "2 engineers, a doctor", or one per line with what they look for
    after a colon. In a list from a form or a model, one that says nothing is still a judge, and gets something the others don't know yet."""
    if isinstance(x, str) and re.fullmatch(r"\s*[0-9]{1,3}\s*", x):
        x = [{"name": ""}] * int(x)
    rows = [r for r in listed(x) if r["name"].strip()] if isinstance(x, str) else [r if isinstance(r, dict) else {"name": r} for r in x if r] if isinstance(x, list) else []
    out = []
    for r in rows[:99]:
        name, n = _line(r.get("name"), 80), 1
        if m := re.fullmatch(rf"([0-9]{{1,2}}|{'|'.join(_COUNT)})\s*[x\u00d7]?\s+(.+)", name, re.I):
            n, name = _COUNT.get(m[1].lower()) or int(m[1]), m[2]
            if n > 1 and len(name.split()) < 3:  # "engineers", but not "physics" or "business"
                name = re.sub(r"(?<=ch)es$|(?<!ic)(?<=[^\Wsiu])s$", "", name)
        out += [{"name": called(name), "about": _line(r.get("about"), 400)} for _ in range(n)]
    rest = [j for j in JURY if j["name"].lower() not in {o["name"].lower() for o in out}]
    for o in out:
        if not o["name"]:
            o["name"] = "Judge" if o["about"] or not rest else rest.pop(0)["name"]
        o["about"] = o["about"] or next((j["about"] for j in JURY if j["name"].lower() == o["name"].lower()), "")
    return out


def tidy(d: dict) -> dict:
    """The facts as they are kept, from what someone typed or a model read on the event's page. A ValueError says what can't be right."""
    if not isinstance(d, dict):
        raise ValueError("this isn't about a hackathon")

    def rows(key: str) -> list[dict]:
        x = d.get(key) or []
        return listed(x, key == "criteria") if isinstance(x, str) else [r if isinstance(r, dict) else {"name": r} for r in x if r] if isinstance(x, list) else []
    criteria: dict[str, dict] = {}
    for r in rows("criteria"):
        if name := _line(r.get("name"), 80):
            criteria.setdefault(name.lower(), {"name": name, "weight": _number(r.get("weight"), 0.01, 1000, 0.0), "about": _line(r.get("about"), 400)})
    given = [c["weight"] for c in criteria.values() if c["weight"]]
    for c in criteria.values():  # where nobody said, it counts like the others
        c["weight"] = c["weight"] or (round(sum(given) / len(given), 2) if given else 1.0)
    ends = d.get("ends") or 0
    ends = moment(ends) if isinstance(ends, str) else _number(ends, 0, 1e11, 0.0)
    if ends > time.time() + 400 * 86400:
        raise ValueError("the end is more than a year away")
    url = _line(d.get("url"), 500)
    submit = d.get("submit") or []
    submit = submit.splitlines() if isinstance(submit, str) else submit if isinstance(submit, list) else []
    return {"name": _line(d.get("name"), 120), "url": url if re.match(r"https?://\S+$", url) else "", "ends": ends, "since": _number(d.get("since"), 0, 1e11, 0.0),
            "demo": _number(d.get("demo"), 0.5, 60, EMPTY["demo"]), "criteria": [*criteria.values()][:12], "judges": jury(d.get("judges"))[:MOST],
            "prizes": [{"name": n, "about": _line(r.get("about"), 400)} for r in rows("prizes") if (n := _line(r.get("name"), 120))][:20],
            "rules": str(d.get("rules") or "").strip()[:4000], "ai": _line(d.get("ai"), 1000), "submit": [s for x in submit if (s := _line(x, 200))][:12], "team": str(d.get("team") or "").strip()[:1000]}


def tidy_start(d: dict) -> dict:
    """How the project is started for the demo, as a model found out or someone typed it."""
    if not isinstance(d, dict):
        raise ValueError("this isn't about starting a project")
    line = lambda key: " && ".join(x.strip() for x in str(d.get(key) or "").splitlines() if x.strip())[:1000]
    address = _line(d.get("address"), 200).rstrip("/")
    if address:
        at = urlsplit(address if "://" in address else f"http://{address}")
        try:
            port = {"http": at.port or 80, "https": at.port or 443}[at.scheme]
            name = {"localhost": "localhost", "0.0.0.0": "localhost", "127.0.0.1": "127.0.0.1", "::1": "[::1]"}[at.hostname]
        except (KeyError, ValueError):
            raise ValueError("the address has to be on this computer, like http://localhost:3000") from None
        address = f"{at.scheme}://{name}:{port}"
    if not line("start"):
        raise ValueError("there is no command that starts it")
    pages, given = [], d.get("pages") or []
    if isinstance(given, str):  # one per line, "/map: the map with three routes"
        given = [{"path": m[1], "shows": m[2]} for x in given.splitlines() if (m := re.fullmatch(r"\s*(\S+?)(?::?\s+(.*))?\s*", x))]
    for p in given if isinstance(given, list) else []:
        p = p if isinstance(p, dict) else {"path": p}
        path = str(p.get("path") or "").strip()
        path = "/" + (urlsplit(path)._replace(scheme="", netloc="").geturl() if "://" in path.split("?")[0] else path).lstrip("/")
        pages.append({"path": re.sub(r"\s", "%20", path)[:300], "shows": _line(p.get("shows"), 200)})
    needs = d.get("needs") if isinstance(d.get("needs"), list) else []
    return {"start": line("start"), "setup": line("setup"), "address": address, "pages": pages[:5], "needs": [n for x in needs if (n := _line(x, 200))][:12]}


def _file(root: Path) -> Path:
    return root / ".agentos" / "hackathon.json"


def load(root: Path, sure: bool = False) -> dict:
    """Everything there is about it. If the file is damaged, that is nothing. With `sure`, one that is there but can't be read is an error."""
    try:
        d = json.loads(system.read(_file(root)))
    except FileNotFoundError:
        d = {}
    except OSError:
        if sure:
            raise
        d = {}
    except ValueError:
        d = {}
    d = d if isinstance(d, dict) else {}
    try:
        event = tidy(d.get("event") or {})
    except ValueError:
        event = dict(EMPTY)
    many = lambda key: [x for x in d.get(key) or [] if isinstance(x, dict)] if isinstance(d.get(key), list) else []
    one = lambda key: d[key] if isinstance(d.get(key), dict) else None
    handed = d.get("handed") if isinstance(d.get("handed"), list) else []
    return {"event": event, "ideas": one("ideas"), "judged": many("judged"), "start": one("start"), "rehearsed": many("rehearsed"), "kit": one("kit"), "fit": one("fit"),
            "deck": one("deck"), "walk": one("walk"), "film": one("film"), "safe": one("safe"), "grilled": many("grilled"), "handed": [str(x) for x in handed]}


def update(root: Path, **new) -> dict:
    """Change some of it. Whatever has a limit in KEEP is added to what was there."""
    with _lock:
        d = load(root, True)  # what we can't read we'd lose
        for key, value in new.items():
            d[key] = [*d[key], value][-KEEP[key]:] if key in KEEP else value
        path = _file(root)
        path.parent.mkdir(exist_ok=True)
        tmp = path.with_suffix(".tmp")
        system.write(tmp, json.dumps(d))
        system.swap_in(tmp, path)
        _seen.pop(root, None)
        return d


def save(root: Path, facts: dict) -> dict:
    """The user said what it's about."""
    with _lock:
        new, old = tidy(facts), load(root)["event"]
        if len(jury(facts.get("judges"))) > MOST:
            raise ValueError(f"that is more than {MOST} judges, and each of them is one more question to a model")
        fresh = not old["since"] or old["ends"] and old["ends"] < time.time() < new["ends"]  # else it's the same event, and how long that is hasn't changed
        new["since"] = time.time() if fresh else old["since"]
        return update(root, event=new)["event"]


def seat(root: Path, judges) -> dict:
    """The user said who judges. The rest of what is known about the event stays."""
    with _lock:
        return save(root, {**load(root)["event"], "judges": judges})


def event(root: Path) -> dict:
    """Just the facts. This is asked all the time, so the file is only read when it has changed."""
    try:
        at = _file(root).stat()
        key = at.st_ino, at.st_mtime_ns, at.st_size  # it's a new file each time, and two of them can be from the same moment
    except OSError:
        return dict(EMPTY)
    if (known := _seen.get(root)) and known[0] == key:
        return known[1]
    found = load(root)["event"]
    _seen[root] = key, found
    return found


def told(e: dict) -> bool:
    """Has anyone said what it's about?"""
    return bool(e["name"] or e["ends"] or e["criteria"] or e["judges"] or e["prizes"] or e["rules"] or e["submit"])


# ---- the clock -----------------------------------------------------------------------------------

def marks(e: dict) -> list[dict]:
    """What to do when, counted back from the end. If the whole event is short, these are closer together."""
    if not e["ends"]:
        return []
    scale = min(1.0, max(e["ends"] - e["since"], 0.0) / FULL)
    return [{"key": key, "at": e["ends"] - max(minutes * scale, 2) * 60, "title": title if key != "last" or scale == 1 else "Last call", "text": text} for minutes, key, title, text in STEPS]


def passed(e: dict) -> list[str]:
    """Which of these it is too late for already."""
    return [m["key"] for m in marks(e) if m["at"] <= time.time()]


def news(e: dict, said: list) -> dict | None:
    """What it has become time for since the last look. `said` holds what was announced before, and is brought up to date."""
    done = passed(e)
    new = [m for m in marks(e) if m["key"] in done and m["key"] not in said]
    said[:] = done
    return new[-1] if new and e["ends"] > time.time() else None


def phase(e: dict, now: float | None = None) -> str:
    """"" while there is time, then "features" (no more of them), "freeze", and "over"."""
    now = now or time.time()
    if not e["ends"]:
        return ""
    passed = [m["key"] for m in marks(e) if m["at"] <= now]
    return "over" if e["ends"] <= now else "freeze" if "freeze" in passed else "features" if passed else ""


def until(e: dict, start: float | None = None) -> float | None:
    """When a run that starts now has to be done: in time to rehearse, or at least to hand in what there is."""
    start = start or time.time()
    return next((m["at"] for m in marks(e) if m["key"] != "features" and m["at"] - start >= 300), None)


def budget(root: Path) -> float | None:
    """Minutes for a run that starts now, if the event sets a limit."""
    end = until(event(root))
    return (end - time.time()) / 60 if end else None


def at(t: float) -> str:
    """The time of day, and which day if that isn't today."""
    return time.strftime("%H:%M" if time.localtime(t)[:3] == time.localtime()[:3] else "%a %H:%M", time.localtime(t))


def span(seconds: float) -> str:
    minutes = max(0, round(seconds / 60))
    days, hours, rest = minutes // 1440, minutes % 1440 // 60, minutes % 60
    return f"{days} d {hours} h" if days else f"{hours} h {rest} min" if hours and rest else f"{hours} h" if hours else f"{rest} min"


def brief(e: dict, now: float | None = None) -> str:
    """What the models hear about it. Nothing once it's over: from then on it's a project like any other."""
    now = now or time.time()
    if not told(e) or phase(e, now) == "over":
        return ""
    left = ""
    if e["ends"]:
        frozen = next(m["at"] for m in marks(e) if m["key"] == "freeze")
        left = f"Submissions close in {span(e['ends'] - now)}." + (f" The code is frozen {span(e['ends'] - frozen)} before that, to rehearse and hand it in." if frozen > now else "")
    return P.hackathon(e, left, phase(e, now), e["ends"] - now > 3 * 3600 if e["ends"] else False)


# ---- how it does ---------------------------------------------------------------------------------

def total(criteria: list[dict], scores: dict[str, float]) -> float:
    """Of 100, from scores out of 10."""
    known = [(c["weight"], scores[c["name"]]) for c in criteria if c["name"] in scores]
    return round(10 * sum(w * s for w, s in known) / sum(w for w, _ in known), 1) if known else 0.0


def verdict(criteria: list[dict], judges: list[dict]) -> tuple[float, list[dict]]:
    """What several judges make of it together, and for each criterion how far they are apart."""
    rows = []
    for c in criteria:
        if given := [m["score"] for j in judges for m in j["marks"] if m["criterion"] == c["name"]]:
            rows.append({"name": c["name"], "weight": c["weight"], "score": round(sum(given) / len(given), 1), "low": min(given), "high": max(given)})
    return total(criteria, {r["name"]: r["score"] for r in rows}), rows


def order(criteria: list[dict], rows: list[dict], fixes: list[dict]) -> list[dict]:
    """What to do first, if no model can say: where the most points are to be had, and of that what is quick."""
    have, weight = {r["name"]: r["score"] for r in rows}, {c["name"]: c["weight"] for c in criteria}
    return sorted(fixes, key=lambda f: (-weight.get(f["criterion"], 0) * (10 - have.get(f["criterion"], 5)), f["minutes"]))


def goal(todo: list[dict]) -> str:
    """What to ask the team for, to do better with the judges."""
    return ("Improve the project for the judges. Do these, the first ones first, and nothing else:\n\n" +
            "\n".join(f"{n}. {t['what']}" + (f" ({t['why']})" if t.get("why") else "") for n, t in enumerate(todo, 1)) +
            "\n\nKeep everything working that works now: it has to be ready to show at any moment.")


# ---- the submission ------------------------------------------------------------------------------

def tidy_kit(old: dict | None, new: dict) -> dict:
    """The submission, with what someone changed in it."""
    if not old or not isinstance(new, dict):
        raise ValueError("there is nothing to change yet")
    text = lambda x, most: str(x or "").strip()[:most]
    out = {**old, **{k: text(new[k], most) for k, most in (("title", 120), ("tagline", 300), ("story", 30_000), ("backup", 2000)) if k in new}}
    if isinstance(new.get("script"), list):
        out["script"] = [{"seconds": round(_number(p.get("seconds"), 1, 3600, 30)), "say": text(p.get("say"), 5000), "show": text(p.get("show"), 1000)} for p in new["script"][:40] if isinstance(p, dict)]
    if not out["title"] or not out["script"]:
        raise ValueError("it needs a title and something to say")
    return out


def seconds(kit: dict) -> int:
    return sum(p["seconds"] for p in kit["script"])


def pool(judged: dict | None, kit: dict | None, asked: list[dict]) -> list[dict]:
    """What to practise with: what the judges asked, then what else they may ask. What was answered already isn't in it."""
    rows = [{"as": j["as"], "question": q} for j in (judged or {}).get("judges", []) for q in j.get("questions", [])]
    rows += [{"as": "Judge", "question": q["question"]} for q in (kit or {}).get("asked", [])]
    left: dict[str, dict] = {}
    for r in rows:
        if r["question"] and r["question"] not in {a.get("question") for a in asked}:
            left.setdefault(r["question"], r)
    return [*left.values()]


def submission(kit: dict) -> str:
    """The text to paste into the event's form, as Markdown."""
    return "\n\n".join(filter(None, [f"# {kit['title']}", kit["tagline"] and f"**{kit['tagline']}**", kit["story"].strip(), kit["built_with"] and "## Built with\n\n" + ", ".join(kit["built_with"])])) + "\n"


def script(kit: dict) -> str:
    """What is said on stage and shown meanwhile, and how long that takes."""
    at, lines = 0, []
    for part in kit["script"]:
        lines.append(f"**{at // 60}:{at % 60:02}** {part['say']}\n\n*Show: {part['show']}*")
        at += part["seconds"]
    return "\n\n".join([f"{at // 60}:{at % 60:02} in all", *lines])


def pitch(kit: dict) -> str:
    """What to say and show, and what to be ready for."""
    return "\n\n".join(filter(None, [f"# {kit['title']}: the pitch", script(kit), kit["backup"] and f"## If something fails\n\n{kit['backup']}",
                                     kit["asked"] and "## What they may ask\n\n" + "\n\n".join(f"**{q['question']}**\n\n{q['answer']}" for q in kit["asked"]),
                                     kit["missing"] and "## Only you can fill this in\n\n" + "\n".join(f"- {m}" for m in kit["missing"])])) + "\n"


def keep_kit(root: Path, kit: dict) -> None:
    update(root, kit=kit)
    system.write(root / ".agentos" / "submission.md", submission(kit))
    system.write(root / ".agentos" / "pitch.md", pitch(kit))
