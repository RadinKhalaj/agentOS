"""Agents that only pretend. `agentos simulate` runs everything AgentOS does, from the plan to the merge, with these in place of
models: no account, no cost, no network. The project they build is a small one of its own, away from yours. What they say is
made up, but the checkouts, tests, merges and commits are real, so it shows how a run goes and how the window works.

Each turn is this program: the prompt comes in on stdin, and it answers in the format Claude Code uses.
"""
from __future__ import annotations

import argparse
import html
import json
import os
import random
import re
import secrets
import shutil
import socket
import sys
import tempfile
import time
from pathlib import Path

from . import config, files, pretend, prompts, system
from . import gitops as g

AGENTS = {
    "atlas": {"cli": "simulate", "model": "pretend-strong", "effort": "high", "good_at": "pretends to be a strong model", "price": "5 / 25", "max_parallel": 3},
    "swift": {"cli": "simulate", "model": "pretend-quick", "effort": "medium", "good_at": "pretends to be a quick model", "price": "2 / 10", "max_parallel": 4},
    "penny": {"cli": "simulate", "model": "pretend-cheap", "effort": "low", "good_at": "pretends to be a cheap model", "price": "0.5 / 2", "max_parallel": 4},
}
PACE = "AGENTOS_SIMULATE_PACE"  # 1 is about as fast as is nice to watch, 0 doesn't wait at all

# The pieces of the pretend project: title, who does it, minutes, needs, file, what to type while working on it
PIECES = {
    "base": ("Project skeleton", "Foundation engineer", 5, (), "index.html", ["Look at what is there", "Set up the page everything else hangs on"]),
    "look": ("Look and layout", "Interface designer", 10, ("base",), "style.css", ["Pick spacing and colours", "Make it work on a phone", "Check the contrast"]),
    "logic": ("App logic", "Application engineer", 15, ("base",), "app.js", ["Read the conventions", "Write the state and the rules", "Handle odd input"]),
    "data": ("Sample data", "Application engineer", 5, ("base",), "data.js", ["Write a few realistic entries"]),
}
OF = {title: key for key, (title, *_) in PIECES.items()}


PLAIN = """/* A plain start. How it looks comes next. */
body { width: min(46rem, 100% - 3rem); margin: 12vh auto; font: 1.1rem/1.6 system-ui, sans-serif; color: #30363b; background: #f3f4f5; }
h1 { margin: .2em 0; font-size: 2.6rem; line-height: 1.1; }
form { display: flex; flex-wrap: wrap; gap: .6rem; margin: 2rem 0; padding: 1.2rem; border: 2px dashed #b4bbc1; border-radius: .6rem; }
label { flex: 1 0 100%; }
input, button { padding: .6rem .9rem; border: 2px solid #b4bbc1; border-radius: .4rem; background: #fff; color: inherit; font: inherit; }
input { flex: 1; min-width: 0; }
a { color: inherit; }
ul { padding: 0; list-style: none; }
li { display: flex; flex-wrap: wrap; align-items: center; gap: .2rem 1rem; padding: .8rem 0; border-top: 2px dashed #b4bbc1; }
li b { flex: 1 0 60%; }
.picture { display: none; }
"""
LATER = {"style.css": PLAIN, "app.js": "// What it does comes next.\n", "data.js": "// Examples come next.\n"}  # so that the page never asks for a file that isn't there


def content(piece: str, goal: str, said: str, fixed: bool) -> dict[str, str]:
    """The files of one piece. If the user has picked a sketch, they come from there."""
    picked = re.search(rf"^- ({re.escape(files.PLACE)}/sketch[\w-]*\.html)$", said, re.M)
    made = (pretend.apart(system.read(Path(picked[1]))) if picked and Path(picked[1]).is_file() else {}) or pretend.parts(goal)
    file, stamp = PIECES[piece][4], secrets.token_hex(3)
    text = made[file] if piece != "logic" or fixed else made[file].replace(*pretend.CARELESS)
    text += {"base": f"<!-- {stamp} -->\n", "look": f"/* {stamp} */\n"}.get(piece, f"// {stamp}\n")
    return {file: text, **({f: t for f, t in LATER.items() if not Path(f).exists()} if piece == "base" else {})}


def settle() -> dict[str, str]:
    """Files in which somebody else has changed the same place in the meantime: both stay in."""
    both = lambda text: re.sub(r"^<{7}[^\n]*\n(.*?)(?:^\|{7}[^\n]*\n.*?)?^={7}\n(.*?)^>{7}[^\n]*\n", r"\2\1", text, flags=re.M | re.S)
    found = {p.name: system.read(p) for p in Path().iterdir() if p.is_file() and p.suffix in (".html", ".css", ".js", ".md")}
    return {f: both(t) for f, t in found.items() if re.search(r"^<{7} ", t, re.M)}


def noted(said: str) -> dict[str, str]:
    """What the user wants besides, at the end of the page. If a pretend agent understands it, it comes true too."""
    said = " ".join(said.split())[:200]
    out = {"index.html": system.read(Path("index.html")).replace("</footer>", f"  <p>{THEN}{html.escape(said, quote=False)}</p>\n</footer>", 1)}
    if css := pretend.wish(said, "page")[0] if pretend.understood(said) else []:
        out["style.css"] = pretend.restyled(system.read(Path("style.css")) if Path("style.css").is_file() else "", "body", css, said)
    return out


def bolder(style: str, look: int) -> str:
    """Versions that start from the same page each show its headline in a way of their own."""
    return pretend.restyled(style, "h1", pretend.wish("", "heading", "text 54px", look % 3)[0], "")


def placed(said: str, look: int) -> dict[str, str]:
    """What is new in the next version is in another place in each of them: below the headline, across the top, or above the list."""
    before, css = (("  </section>", "font-size: 20px; font-weight: 600; color: var(--mark)"), ("<header>", "margin: 0; padding: 14px 24px; font-size: 22px; font-weight: 800; background: var(--ink); color: var(--back)"),
                   ('  <ul id="list">', "margin: 22px 0 0; color: var(--soft)"))[look % 3]
    page = re.sub(r'<p class="new">.*</p>\n', "", system.read(Path("index.html")))
    return {"index.html": page.replace(before, f'<p class="new">New: {html.escape(" ".join(said.split())[:120], quote=False)}</p>\n{before}', 1),
            "style.css": pretend.restyled(bolder(system.read(Path("style.css")), look), ".new", [css], "")}


def whole(prompt: str, look: int, step, write) -> str:
    """A pretend builder makes a whole version, one piece after the other, so that one can watch it grow. Returns its note. What a real one would still know, it has written down."""
    memo, page = Path(g.out(Path(), "rev-parse", "--git-path", "pretend-version")), Path("index.html")
    memo.parent.mkdir(parents=True, exist_ok=True)
    done, goal, late = json.loads(system.read(memo)) if memo.is_file() else (0, "a small project", page.is_file() and 'class="brand"' in system.read(page) and Path("style.css").is_file())
    goal = between(prompt, "# What the user wants\n") or goal
    picked = next((Path(p) for p in re.findall(rf"^- ({re.escape(files.PLACE)}/sketch[\w-]*\.html)$", goal, re.M) if Path(p).is_file()), None)
    late = late and not picked
    if late:  # what is there stays as it is, and what they want now comes on top
        steps = [("Read what is there", dict), ("Build in what you asked for", lambda: noted(goal)), ("Give it a place in the page", lambda: placed(goal, look)), ("Try it on a phone, and with odd input", dict)]
    else:
        made = (pretend.apart(system.read(picked)) if picked else {}) or pretend.parts(goal, look)
        if picked and look in (1, 2):  # all of them start from the sketch
            made["style.css"] = bolder(made["style.css"], look)
        full, size = made["style.css"], made["style.css"].find(pretend.BASE) + len(pretend.BASE)
        steps = [("Get something on the screen", lambda: {"index.html": made["index.html"], **LATER}), ("Pick colours and letters that fit", lambda: {"style.css": full[:size]}), ("Put everything in its place", lambda: {"style.css": full}),
                 ("Make the main path work, with examples one can believe", lambda: {"data.js": made["data.js"], "app.js": made["app.js"]}),
                 ("Try it on a phone, and with odd input", lambda: {"README.md": f"# {pretend.name_of(goal)}\n\nOpen index.html. What is on the board comes from data.js, app.js does what one can click, and style.css is the look.\n",
                                                                    "tests/page.sh": "set -e\nfor f in index.html style.css data.js app.js; do test -s $f; done\n"})]
    for i, (says, out) in enumerate(steps[done:], done + 1):
        step(says, 1 if i == 1 else (7, 9, 6, 7)[look])
        write(out())
        system.write(memo, json.dumps([i, goal, late]))
    missed = between(prompt, "They liked none of them: ", "\n")
    told = re.search(r"matters for your version:\n\n(.*?)\n\nDo that now|picked your version out of several, and says: (.*?)(?=\n\n|\Z)", prompt, re.S)
    if said := missed or told and (told[1] or told[2]) or "":
        step("Do what you've just said", 2)
        write(noted(said))
    shows = "What you asked for is in it, and everything else is as it was." if late else f"{SHOWS[look]} What people add is only kept until the page is loaded again, so that still has to become real."
    return f"{shows} (This is a simulation.)\n\nSetup: none\nStart: none\nCheck: {'sh tests/page.sh' if Path('tests/page.sh').is_file() else 'none'}"


def touch_up(pointed: re.Match | None, prompt: str) -> tuple[dict[str, str], str]:
    """What a pretend agent does about something the user has pointed at, or wants changed in a sketch: (the files as they are then, what is different)."""
    fact = lambda name: m[1] if (m := re.search(rf"^- {name}: (.*)$", prompt, re.M)) else ""
    sketch = Path("sketch.html").is_file()
    way = next((i for i, manner in enumerate(prompts.MANNERS) if manner in prompt), None)
    what, said = (pointed[1], pointed[2]) if pointed else ("", m[1] if (m := re.search(r"want it changed:\n\n(.*?)(?=\n\n(?:They have pointed|# ))", prompt, re.S)) else "")
    mine = ""
    if later := re.search(r"The user has picked your way out of several, and says: (.*)", prompt):
        said, way = later[1], None
        mine = (re.findall(r"^\+(\S[^{]*?) \{.* !important; \}$", g.out(Path(), "log", "-1", "-p", "--", "style.css"), re.M) or [""])[-1]  # what it changed the last time
    kind, words = (m[1], m[2]) if (m := re.match(r'(?:the|a) (\w+)(?: "(.*)")?', what, re.S)) else ("page", "")
    wide = int(m[1]) if (m := re.search(r"in a window of (\d+) by", fact("Page"))) else 1280
    css, new, now = pretend.wish("" if said == prompts.BETTER else said, kind, fact("How it looks now"), way, wide)
    words = re.sub(r"<[^>]+>", "", fact("Its HTML")) or words
    place = fact("Where it is in the page").split("`")[1] if "`" in fact("Where it is in the page") else mine or "body"
    page = "sketch.html" if sketch else "style.css"
    old = system.read(Path(page)) if Path(page).is_file() else ""
    head, end, rest = old.partition("</style>") if sketch else (old, "", "")
    out = {page: pretend.restyled(head, place, css, said) + end + rest}
    for f in ([page] if sketch else ["index.html", "data.js", "app.js"]) if new and words else ():
        text = out.get(f) or (system.read(Path(f)) if Path(f).is_file() else "")
        if (changed := pretend.reworded(text, html.unescape(words), new)) != text:
            out[f], now = changed, " and ".join(filter(None, [now, f'it says "{new}"']))
            break
    return {f: t for f, t in out.items() if t != (system.read(Path(f)) if Path(f).is_file() else "")}, now


CHECKS = {
    "base": [("the page has a list to fill", 'grep -q \'id="list"\' index.html'), ("it loads the style and the script", "grep -q style.css index.html && grep -q app.js index.html")],
    "look": [("it fits a phone", "grep -q max-width style.css"), ("it follows light and dark", "grep -q color-scheme style.css")],
    "logic": [("adding something shows it", "grep -q append app.js"), ("a name of only spaces is ignored", "grep -q 'trim()' app.js")],
    "data": [("there are entries", "grep -q entries data.js")],
}


def between(text: str, start: str, end: str = "\n# ") -> str:
    return text.split(start, 1)[1].split(end, 1)[0].strip() if start in text else ""


def people(text: str) -> list[str]:
    return re.findall(r"^- ([a-z0-9-]+): .*\(on [^)]*\)(?:, led by .*)?$", text, re.M)


# How the pieces are divided, by how many orchestrators have agents. "" is the guide, if the team is big enough to write one
PARTS = {1: {"Everything": ("base", "look", "logic", "data", "")}, 2: {"App": ("base", "look", "logic", "data"), "Guide": ("",)},
         3: {"Interface": ("base", "look"), "Logic": ("logic", "data"), "Guide": ("",)}, 4: {"Interface": ("base",), "Logic": ("logic", "data"), "Design": ("look",), "Guide": ("",)},
         5: {"Interface": ("base",), "Logic": ("logic",), "Design": ("look",), "Data": ("data",), "Guide": ("",)}}
SMALL = {2: {"Interface": ("base", "look", ""), "Logic": ("logic", "data")}, 3: {"Interface": ("base",), "Logic": ("logic", "data"), "Design": ("look",)}, 4: {"Interface": ("base",), "Logic": ("logic",), "Design": ("look",), "Data": ("data",)}}


def bosses(prompt: str, goal: str, big: bool = False) -> tuple[list[str], str, dict]:
    """The orchestrators there are going to be, who leads them, and the parts the user named. This one asks for a second if the goal does, or if the team is big."""
    said, first = between(prompt, "# Orchestrators\n"), "orchestrator"
    mine = dict(re.findall(r"^- (orchestrator-\d+): (?:its part is (.*?)|you choose its part), ", said, re.M))
    many = 1 if not said else int(m[1]) if (m := re.search(r"wants exactly (\d+) orchestrators", said)) else int(m[1]) if (m := re.search(r"(?i)\b([2-5]) orchestrators", goal)) else 2 if big else 1
    ids = [first, *mine, *[i for i in (f"{first}-{n}" for n in range(2, 6)) if i not in mine][:max(0, many - 1 - len(mine))]]
    head = "none" if "wants no lead orchestrator" in said else m[1] if (m := re.search(r"The user wants (orchestrator-\d+) to be the lead", said)) else first if len(ids) > 2 or "you are the lead orchestrator. That" in said else "none"
    return ids, head if len(ids) > 1 else "none", mine


def shared(prompt: str, team: list[dict], tasks: list[dict], models: list[str], goal: str) -> dict:
    """Who leads what, if the prompt leaves room for more than one orchestrator."""
    ids, head, mine = bosses(prompt, goal, len({t["owner"] for t in tasks}) >= 6)
    if len(ids) == 1:
        return {"leads": [], "head": "none", "own_part": "", "lines": []}
    first, who = ids[0], [i for i in ids if i != head]
    parts = PARTS[len(who)] if any(t["id"].startswith("guide-") for t in tasks) else SMALL.get(len(who), PARTS[len(who)])
    area = {i: mine.get(i) or a for i, a in zip(who, parts)}
    for n, t in enumerate(tasks):
        t["lead"] = next((i for i, pieces in zip(who, parts.values()) if (t["id"] if t["id"] in PIECES else "") in pieces and not t["id"].startswith("next-")), who[n % len(who)])
    for m in team:
        m["leads"] = [*dict.fromkeys(t["lead"] for t in tasks if t["owner"] == m["id"])] or who[:1]
    return {"leads": [{"id": i, "area": area.get(i, ""), "model": models[n % len(models)], "effort": "default", "instructions": f"Everything about {area[i].lower()} is yours." if i in area else ""}
                      for n, i in enumerate(ids) if n], "head": head, "own_part": area.get(first, ""), "lines": []}


def next_up(prompt: str, models: list[str]) -> dict:
    """The user goes on after a run. A question is answered, and for anything else there is a small team, chosen for just that."""
    goal = " ".join(between(prompt, "# Goal\n").split("\n\nAttached files")[0].split())
    nothing = {"start_over": False, "summary": "", "talks": [], "conventions": "", "setup": "", "start": "", "verify": "", "lint": "", "coverage": "", "team": [], "tasks": [], "decisions": [], "leads": [], "head": "none", "own_part": "", "lines": []}
    told = between(prompt, "## The last time\n", "\n## ")
    if goal.endswith("?"):
        asked, who = (between("\n" + told, f"\n{start}: ", "\n") for start in ("The user asked", "Who worked on it"))
        return {**nothing, "reply": f"I'm a pretend orchestrator, so take this as an example of an answer. What I remember: you asked for \"{asked[:200]}\", and this team built it: {who[:400] or 'nobody any more'}. A real one also looks into the project."}
    crew, before = people(between(prompt, "# Team members the user chose\n")), re.findall(r"^- ([a-z0-9-]+): (.+?) \(on ([a-z]+)\)", between(prompt, "# Who has worked on this project\n"), re.M)
    ids, head, _ = bosses(prompt, goal)
    size, team, own = int(m[1]) if (m := re.search(r"a team of exactly (\d+)", prompt)) else max(2, len(crew), len(ids) - (head != "none")), [], [*crew]
    fits = "interface-designer" if re.search(r"(?i)colou?r|look|dark|light|style|font|button|page|header|layout|big|small", goal) else "application-engineer"
    for mid, role, model in [*sorted(before, key=lambda p: p[0] != fits)[:1], ("quality-engineer", "Quality engineer", "swift"), *before[::-1], *((f"helper-{n}", f"Helper {n}", "penny") for n in range(1, 30))]:
        if len(own) < size and mid not in own:
            own.append(mid)
            team.append({"id": mid, "role": role, "model": model if model in models else models[0], "effort": "default", "instructions": "Pretend to work with care."})
    base = {"depends_on": [], "verify": "", "difficulty": "easy", "minutes": 4, "model": "", "ask_first": False}
    title = goal[:1].upper() + goal[1:60].rstrip(" .")
    tasks = [{**base, "id": "next-1", "title": title, "owner": own[0], "prompt": f"Add it to index.html: {goal}", "files": ["index.html"], "commit": title}]
    tasks += [{**base, "id": f"next-{n}", "title": "Try it out and note what changed" if n == 2 else f"Notes, part {n - 1}", "owner": c, "prompt": f"Write changes/{secrets.token_hex(2)}.md about: {goal}", "depends_on": ["next-1"] if n == 2 else [],
               "files": ["changes/"], "commit": "Note what changed"} for n, c in enumerate(own[1:], 2)]
    more = shared(prompt, team, tasks, models, goal) if "\n# Orchestrators\n" in prompt else {}
    back, new = [role for mid, role, _ in before if mid in own], [m["role"] for m in team if m["id"] not in {b[0] for b in before}]
    who = " and ".join(filter(None, [f"the {' and the '.join(back)} from before" if back else "", f"the {' and the '.join(new)}, who {'are' if len(new) > 1 else 'is'} new" if new else ""]))
    return {**nothing, **more, "reply": "", "team": team, "tasks": tasks, "conventions": "What was built stays as it is, apart from what this asks for.",
            "summary": f"This goes on from the last run, with a team for just this{': ' + who if who else ''}. Everyone hears first what was done here until now. (Pretend, like everything in a simulation.)"}


def plan(prompt: str, models: list[str]) -> dict:
    if "\n# Where this comes from\n" in prompt and "\n# What has to change\n" not in prompt and f"- {files.PLACE}/sketch" not in prompt:
        return next_up(prompt, models)
    goal = between(prompt, "# Goal\n")
    crew = people(between(prompt, "# Team members the user chose\n"))
    size = int(m[1]) if (m := re.search(r"a team of exactly (\d+)", prompt)) else max(3, len(crew))
    team = []
    roles = [("Foundation engineer", "atlas", ""), ("Interface designer", "swift", ""), ("Application engineer", "atlas", "xhigh"), *((f"Guide writer {n}", "penny", "") for n in range(1, 30))]
    for role, model, effort in roles:
        if len(crew) >= size:
            break
        mid = role.lower().replace(" ", "-")
        crew.append(mid)
        team.append({"id": mid, "role": role, "model": model if model in models else models[0], "effort": effort or "default",
                     "instructions": "Pretend to work with care."})
    owner = lambda role, n: next((c for c in crew if c == role.lower().replace(" ", "-")), crew[n % len(crew)])
    tasks = [{"id": key, "title": title, "owner": owner(role, n), "prompt": f"Write {file} for: {goal}\nIt is one part of a pretend project, so keep it small.",
              "depends_on": list(needs), "files": [file], "verify": "", "commit": f"Add the {title.lower()}", "difficulty": "hard" if key == "logic" else "easy" if key == "data" else "normal",
              "minutes": minutes, "model": "", "ask_first": False} for n, (key, (title, role, minutes, needs, file, _)) in enumerate(PIECES.items())]
    idle = [c for c in crew if c not in {t["owner"] for t in tasks}]
    tasks += [{**tasks[0], "id": f"guide-{n}", "title": f"Guide, part {n}", "owner": c, "prompt": f"Write docs/part-{n}.md for: {goal}", "depends_on": ["base"], "files": [f"docs/part-{n}.md"],
               "commit": f"Add part {n} of the guide", "difficulty": "easy", "minutes": 5} for n, c in enumerate(idle, 1)]
    talks = [{"members": [tasks[1]["owner"], tasks[2]["owner"]], "topic": "Which ids and class names does the script rely on?"}] if tasks[1]["owner"] != tasks[2]["owner"] else []
    more = shared(prompt, team, tasks, models, goal) if "\n# Orchestrators\n" in prompt else {}
    from_sketch = f"- {files.PLACE}/sketch" in goal
    return {**more, "summary": "This is a simulation: the agents are pretend, and so is the project. " + ("They take the sketch you picked apart and build from it, the way a real team would: " if from_sketch else
                       "They build a small board on which people offer something and others take it, the way a real team would go about it: ") + "a skeleton first, then the look, the logic and the sample data at the same time.",
            "reply": "", "start_over": False, "talks": talks, "conventions": "Plain HTML, CSS and JavaScript, no build step. The form has id \"new\", its field \"name\", and entries go into the list with id \"list\". What is on the board comes from data.js.",
            "setup": "", "start": "", "verify": "", "lint": "", "coverage": "", "team": team, "tasks": tasks,
            "decisions": [{"title": "Frontend", "decision": "Plain HTML, CSS and JavaScript without a build step", "why": "it's a simulation, and it opens in any browser"}]}


# What another version is good at, by the idea behind it: what the team takes over from it, and where that is in the page
GOOD = (("everything that's open is in sight at once", "Everything in sight at once", "`.entry span` (text): bold"), ("its headline can be read from the last row", "A headline for the last row", "`h1` (heading): a lot larger"),
        ("there is room around everything", "More room around everything", "`#list` (list): more space"))


def rest(prompt: str, schema: dict) -> dict:
    """A version is in the product. What a pretend orchestrator has done next: what the others did better, and a guide."""
    crew, mark, hired = people(between(prompt, "# Your team\n")), secrets.token_hex(2), schema["properties"]["team"]["items"]["properties"]
    base = {"depends_on": [], "verify": "", "difficulty": "easy", "minutes": 4, "model": "", "ask_first": False, "lead": ""}
    others = [(int(n) - 1, name) for name, n in re.findall(r"^## (Version (\d)), by ", prompt, re.M)]
    tasks = [{**base, "id": f"better-{mark}-{way + 1}", "title": GOOD[way][1], "owner": next((c for c in crew if c == f"builder-{way + 1}"), crew[0]), "prompt": f"In the page, change {GOOD[way][2]}\nIt's an idea from {name}.",
              "files": ["style.css"], "commit": GOOD[way][1]} for way, name in others]
    new = {"id": "guide-writer", "role": "Guide writer", "model": next(iter(hired["model"].get("enum") or ["penny"])), "effort": "default", "instructions": "Pretend to work with care.",
           **{k: v for k, v in (("why", "Nobody here has the time to write it down."), ("user_asked", False)) if k in hired}}
    guide = {**base, "id": f"guide-{mark}", "title": "A guide for the first visit", "owner": new["id"], "prompt": f"Write docs/guide-{mark}.md for: {between(prompt, '# What the user wants' + chr(10))}", "files": [f"docs/guide-{mark}.md"], "commit": "Add a guide"}
    return {"says": ("The version you took has what you asked for. The others each had one thing that was better, so those come over now" if others else "The first version has what you asked for") + ", and somebody writes a guide. (Pretend, like everything in a simulation.)",
            "better": [{"version": name, "what": GOOD[way][0], "taken": True, "why": ""} for way, name in others], "conventions": "Plain HTML, CSS and JavaScript, no build step. What is on the board comes from data.js.", "verify": "", "lint": "", "coverage": "",
            "decisions": [], "team": [new], "tasks": [*tasks, guide]}


def design(prompt: str) -> dict:
    title = between(prompt, "# Under test: ", "\n") or between(prompt, "# Task: ", "\n")
    piece, mark = "whole" if WHOLE.fullmatch(title) else OF.get(title, ""), secrets.token_hex(3)
    if piece:
        checks = CHECKS.get(piece) or [c for some in CHECKS.values() for c in some]
    elif title == "How the pieces work together":
        checks = [("the page finds what the others made", "test -f index.html && test -f style.css && test -f app.js"), ("the script uses the page's list", "grep -q '\"list\"' app.js")]
    elif title:
        checks = [("there is something in it", f"test -s README.md || test -d docs || test -d changes || grep -q '{THEN}' index.html")]
    else:  # something small that somebody has pointed at
        there = [f"test -s {f}" for f in ("index.html", "style.css", "data.js", "app.js") if Path(f).is_file()]
        checks = [("everything that the page loads is there", " && ".join(there) or "true")]
    script = "set -e\n" + "".join(f"{cmd} || {{ echo \"FAILED: {name}\"; exit 1; }}\necho \"ok: {name}\"\n" for name, cmd in checks)
    path = f"tests/{piece or 'more'}_{mark}.sh"
    return {"cases": [{"name": name, "checks": "holds in what was built"} for name, _ in checks], "files": [{"path": path, "content": script}], "command": f"sh {path}", "reason": ""}


def only(text: str, schema: dict) -> list[str]:
    """ "Use only atlas and penny": those that are named after the word."""
    said = re.findall(r"[a-z]+", text.lower().partition("only")[2])
    return [n for n in schema["properties"]["allow"]["items"].get("enum", []) if n in said]


HARD = r"\b(low|medium|high|xhigh|extra high|max|usual|default)\b"  # the words for how hard someone should think


def hard(said: str) -> str:
    return {"extra high": "xhigh", "usual": "default"}.get(said.lower(), said.lower())


def efforts(text: str, schema: dict) -> list[dict]:
    """ "atlas at max effort, penny low": how hard everyone on a model should think."""
    names = schema["properties"].get("efforts", {}).get("items", {}).get("properties", {}).get("model", {}).get("enum", [])
    return [{"model": n, "effort": hard(m[1])} for n in names if (m := re.search(rf"(?i)\b{re.escape(n)}\b[^.,;]{{0,30}}?{HARD}", text))]


def one_of(text: str, crew: list[str], me: str) -> list[dict]:
    """ "the interface designer at low effort", or "you ...": how hard one of them should think."""
    names = [(i, i.replace("-", "[ -]")) for i in crew] + [(me, "you|yourself")]
    return [{"id": i, "model": "", "effort": hard(m[1])} for i, name in names if (m := re.search(rf"(?i)\b(?:{name})\b[^.,;]{{0,30}}?{HARD}", text))]


# ---- for a hackathon -----------------------------------------------------------------------------

def _idea(title: str, pitch: str, who: str, wow: str, risk: str, hours: float) -> dict:
    return {"title": title, "pitch": pitch, "who": who, "wow": wow, "fits": "Made up, like everything in a simulation. A real agent says how it does on each thing that is judged.", "prize": "", "risk": risk,
            "hours": hours, "brief": f"Build {title}. {pitch} It is for {who[0].lower() + who[1:]} The moment to show: {wow[0].lower() + wow[1:]}"}


IDEAS = {
    "Start from people": [
        _idea("Second Fridge", "Neighbours see what others are about to throw away, and pick it up in time.", "People who cook for one. Today it ends up in the bin.", "A photo of a full fridge turns into three dinners within walking distance.", "Nobody is there on the first day. Start with one building and sample data.", 5),
        _idea("Plain Letter", "Take a picture of an official letter and hear what it wants from you, in your own language.", "Families who are new in a country. Today a child translates.", "A dense tax letter becomes three spoken sentences and one date in the calendar.", "The reading has to be right. Show the original next to every sentence.", 6),
        _idea("Quiet Route", "The way through town with the least noise.", "Anyone with a baby asleep in the pram. Today they guess.", "Two routes, side by side, played as sound.", "Noise data is thin in small towns. Pick one city that publishes it.", 7)],
    "Start from the demo": [
        _idea("Room Tempo", "The room's phones turn into one instrument.", "Teachers and hosts who want a tired room awake.", "Every judge's phone plays one note of the same song.", "Phones drift apart. Send the clock, not the notes.", 5),
        _idea("Rewind My Day", "Your photos of one day, told as a one-minute story.", "People with four thousand pictures and no album.", "A judge's own last weekend, told back in a minute.", "It needs their photos. Keep a sample day ready.", 6),
        _idea("Loud Label", "Point at any product and hear what is in it, and what that means for you.", "People with allergies, in a shop abroad.", "A foreign packet says: not for you, it has peanuts.", "Light and glare. Bring the packets along.", 5)],
    "Start from what is judged": [
        _idea("Proof Reader", "Shows where each sentence of a report comes from, and which have no source.", "Students and juries who are handed long texts.", "Click a sentence and its source lights up, or nothing does.", "Long documents are slow. Prepare two of them.", 7),
        _idea("Bridge Watch", "Cheap sensors that tell a town which bridge to look at first.", "Towns with two hundred bridges and one engineer.", "Push on a model bridge and the map turns orange.", "Hardware on stage. Have a recording of the signal.", 9),
        _idea("Night Shift", "Swaps shifts fairly, without a chat group.", "Nurses. Today it is forty messages for one evening.", "Three people press yes, and the plan is legal again.", "Rules differ per hospital. Take one set and say so.", 6)],
}


# What each kind of judge likes about the pretend project, what they miss, and what they would ask
SAYS = {
    "Engineer": ("There is nothing to install, and it runs without a network.", "Whatever you added is gone after a reload.", "What did you build during the event, and what was there before?"),
    "Designer": ("One field and one button, so nobody has to ask what to do.", "What is gone tonight looks the same as what is there all week.", "What should I notice first?"),
    "Sponsor": ("Everyone in the room has needed this at least once.", "I can't see yet how people would find out about it.", "Why hasn't anybody built this before?"),
    "User": ("I had it working before I read a word about it.", "I can't take back what I put in by mistake.", "Does it still know tomorrow what I added, on my phone?"),
    "Investor": ("It is small enough to try with real people this week.", "It doesn't say who would pay for it.", "How many people have this problem, and what do they pay for today?"),
}


def hackathon(kind: str, prompt: str, schema: dict) -> dict:
    """What the jury and everyone else around an event would say."""
    if kind == "facts":
        said = between(prompt, "# The event\n", "\0")
        found = re.findall(r"([A-Z][\w &/-]{2,40}?)[ \t:(]+(\d{1,3})\s*%", said)
        who, many = re.search(r"(?im)^\W*(?:the )?(?:judges|jury)\s*:\s*(\S.*)$", said), re.search(r"(?i)\b(\d{1,2}) judges\b", said)
        return {"judged_on": [{"name": n.strip(), "weight": int(w), "about": ""} for n, w in found] or [{"name": n, "weight": 0, "about": a} for n, a in (("Originality", "how new it is"), ("Technology", "how well it is made"), ("Impact", "whom it helps"))],
                "judges": [{"name": n, "about": ""} for n in re.split(r",\s*(?:and\s+)?|\s+and\s+", who[1].strip(" ."))] if who else [{"name": "", "about": ""}] * int(many[1]) if many else [],
                "name": next((x.strip("#* ")[:60] for x in said.splitlines() if x.strip("#* ")), "A pretend hackathon"), "ends": "", "demo": 3, "prizes": [], "rules": "", "ai": "",
                "submit": ["A public repository", "A video of two minutes"]}
    if kind == "ideas":
        return {"ideas": next((i for start, i in IDEAS.items() if start in prompt), IDEAS["Start from people"])}
    if kind == "choice":
        n = len(re.findall(r"^\d+\. ", between(prompt, "# Proposals\n"), re.M))
        best = random.sample(range(1, n + 1), min(n, 5))
        return {"picked": [{"number": i, "score": 84 - 7 * k, "why": "This is a simulation, so the order is by chance. A real orchestrator compares them with what judges have seen before.", "better": ""} for k, i in enumerate(best)]}
    names = schema["properties"].get("fixes", schema["properties"].get("todo", {})).get("items", {}).get("properties", {}).get("criterion", {}).get("enum") or ["Idea"]
    if kind == "jury":
        who = between(prompt, "Your speciality: ", ". ")
        short = who if who[1:2].isupper() else who[:1].lower() + who[1:]
        best, worst, question = SAYS.get(who) or ("It says at once what it is for.", f"Nothing in it shows yet that {'an' if short[:1].lower() in 'aeio' else 'a'} {short} had a say in it.", f"Which {short} have you shown this to, and what did they say?")
        return {"marks": [{"criterion": n, "score": round(random.uniform(5, 8) - len(who) % 4 / 2, 1), "why": "Made up: a real judge says here what they saw."} for n in names], "best": best,
                "worst": worst, "questions": [question, "Who would use this next week?"],
                "fixes": [{"what": "Put what runs out today first, and say so on it.", "criterion": names[0], "why": "the first half minute decides", "minutes": 10}]}
    if kind == "todo":
        return {"todo": [{"what": "Keep what people add when the page is loaded again.", "criterion": names[0], "why": "every judge reloads at some point", "minutes": 10},
                         {"what": "Put what runs out today first, and say so on it.", "criterion": names[-1], "why": "a judge has thirty seconds", "minutes": 5}],
                "says": "It works, and it is too modest about it. Make the first screen show what it can do. (This is a simulation: the scores are made up.)"}
    if kind == "fit":
        names = schema["properties"]["chances"]["items"]["properties"]["prize"].get("enum", [])
        reach = ["close", "possible", "far"]
        page = Path("index.html")
        done = page.is_file() and "breaks rules of the event" in page.read_text(encoding="utf-8")  # what was asked for ends up on the page
        asked = [x.strip() for x in between(prompt, "\nTo hand in: ", "\n").split(";") if x.strip()]
        return {"chances": [{"prize": n, "reach": reach[i % 3], "has": "The first screen already does the heart of it." if i % 3 < 2 else "", "needs": ["", "Show on the first screen what the prize is about, with one real example.", ""][i % 3], "minutes": [0, 20, 0][i % 3]} for i, n in enumerate(names)],
                "demands": [{"what": "The README says how to start it", "state": "met" if done else "broken", "why": "It does now." if done else "There is no README a judge could follow.", "fix": "Write a README.md: in one sentence what this is, how to open it, and what is special about how it's built."},
                            {"what": "Everyone on the team signed up", "state": "open", "why": "Only you can know that.", "fix": ""},
                            *({"what": a, "state": "open" if "video" in a.lower() else "met", "why": "It's yours to hand in." if "video" in a.lower() else "It's there.", "fix": ""} for a in asked)],
                "says": "Go for the first one, because it's nearly there. (This is a simulation: a real model reads your project and the event's rules for that.)"}
    if kind == "deck":
        first = next(iter(re.findall(r"^- _screenshots/(\S+):", prompt, re.M)), "")
        said = re.findall(r"^\*\*\d+:\d\d\*\* (.*)$", prompt, re.M) + [""] * 4
        return {"accent": "#c83a17", "slides": [{"kind": "title", "title": "Ask, and somebody has it", "points": ["Simulated project"], "picture": "", "say": said[0]}, {"kind": "words", "title": "It was next door all along", "points": ["Everyone in the room has something to give", "Nobody knows who needs it", "Group chats forget it by evening"], "picture": "", "say": said[1]},
                                                {"kind": "demo", "title": "Let me show you", "points": [], "picture": "", "say": said[1]}, {"kind": "picture", "title": "One page, nothing to install", "points": ["It works without a network", "It opens on any phone"], "picture": first, "say": said[2]},
                                                {"kind": "end", "title": "Ada had an answer before her tea was cold", "points": ["github.com/you/simulated-project"], "picture": "", "say": said[3]}]}
    if kind == "walk":
        act = lambda do, on="", text="": {"do": do, "on": on, "text": text}
        return {"scenes": [{"acts": [act("open", "/")]}, {"acts": [act("type", "#name", "Three jars of jam"), act("click", "Add"), act("type", "#name", "Two folding chairs"), act("click", "Add")]}, {"acts": [act("type", "#name", "An hour of help, offline too"), act("press", "Enter")]}, {"acts": []}]}
    if kind == "grill":
        said = between(prompt, "# They answered\n")
        good = len(said.split()) >= 12
        return {"points": random.randint(7, 9) if good else random.randint(3, 5), "good": "You came to the point at once." if good else "", "improve": "Say one number or one name, so that it sticks." if good else "That is over before I know what you mean. Say who it helps, and how you know.",
                "example": "Ada threw away two dinners last week, and her neighbour went out to buy one. Since Friday nothing of hers has ended up in the bin. (Made up, like everything here.)", "follow": "" if good else "Who have you shown this to?"}
    if kind == "start":
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        return {"start": f'"{Path(sys.executable).as_posix()}" -m http.server {port} --bind 127.0.0.1', "setup": "", "address": f"http://127.0.0.1:{port}", "pages": [{"path": "/", "shows": "the board with its entries"}], "needs": []}
    seconds = int(m[1]) if (m := re.search(r"exactly (\d+) seconds", prompt)) else 180
    parts = [("Meet Ada. She asked in three group chats, and nobody answered.", "The first screen, already full of life.", 1), ("This is all it takes: say what it is, press Add, done.", "Add two entries, slowly.", 2),
             ("It is one page, without anything to install, and it works without a network.", "Switch off the Wi-Fi and add another one.", 2), ("Ada had an answer before her tea was cold.", "Leave the full board on the screen.", 1)]
    return {"tagline": "Ask, and somebody has it", "title": "Simulated project", "story": "## What it does\n\nPeople offer something, and others take it. This text was made up by a simulation, so don't hand it in.\n\n## How it's built\n\nPlain HTML, CSS and JavaScript.\n\n## What's next\n\nA real project.",
            "built_with": ["HTML", "CSS", "JavaScript"], "script": [{"seconds": round(seconds * share / 6), "say": say, "show": show} for say, show, share in parts], "backup": "Open index.html from the disk: it needs neither a server nor a network.",
            "asked": [{"question": "What is new about it?", "answer": "Nothing, it's a simulation. A real kit answers this from the code."}, {"question": "What did you build during the event?", "answer": "All of it. The history of the repository shows when."}],
            "missing": ["The names of the people on the team", "A video of two minutes"]}


def heard(schema: dict) -> list[str]:
    """The orchestrators this one can tell something."""
    return schema["properties"].get("tell", {}).get("items", {}).get("properties", {}).get("to", {}).get("enum", [])


def my_id(prompt: str) -> str:
    return m[1] if (m := re.search(r"^You are the .+? orchestrator \(id ([\w-]+)", prompt, re.M)) else "orchestrator"


def part_of(prompt: str) -> str:
    """The part of the orchestrator who is asked."""
    return m[1] if (m := re.search(r"^You are the (.+?) orchestrator \(id ", prompt, re.M)) else ""


def steer(prompt: str, schema: dict) -> dict:
    """What an orchestrator does about a message."""
    sender, message = (m := re.search(r"\n# Message from the ([^\n]*)\n(.*?)(?=\n# |\n\n\(The user wrote this to several|\Z)", prompt, re.S))[1], m[2].strip()
    crew, others, me = people(between(prompt, "# Your team\n")), heard(schema), part_of(prompt)
    nothing = {k: "" if schema["properties"][k]["type"] == "string" else [] for k in schema["required"]}
    own, mark = [i for i in re.findall(r"[a-z0-9-]+", between(prompt, "\nYour agents: ", ".")) if i in crew], secrets.token_hex(2)
    task = {"id": f"change-{mark}", "title": "Your change", "owner": random.choice(own or crew or ["-"]), "prompt": f"Write changes/{mark}.md about: {message}", "depends_on": [], "files": [f"changes/{mark}.md"],
            "verify": "", "commit": "Add what was asked for on the way", "difficulty": "easy", "minutes": 3, "model": "", "ask_first": False, "lead": ""}
    asks, hired = message.rstrip().endswith("?"), schema["properties"].get("team", {}).get("items", {}).get("properties", {})
    wants = "why" in hired  # it can't just add an agent, but it can ask for one

    def agent(role: str, title: str, about: str, why: str, brief: str) -> dict:
        new = {"id": f"extra-{mark}", "role": role, "model": next(iter(hired["model"]["enum"]), ""), "effort": "default", "instructions": brief, **{k: v for k, v in (("why", why), ("user_asked", False)) if k in hired}}
        return {"team": [new], "tasks": [{**task, "title": title, "owner": new["id"], "prompt": f"Write changes/{mark}.md {about}"}]}
    if message.startswith("You have just joined"):
        return {**nothing, "reply": f"I {'asked for' if wants else 'brought in'} an agent for my part.",
                **agent(f"{me} engineer" if me else "Extra engineer", f"First piece of {me.lower() or 'the new part'}", f"for: {me or 'the new part'}", "My part has nobody to work on it yet.", "Pretend to work with care.")}
    if wants and crew and sender != "user" and TESTER not in prompt:  # once in a run, one of them would like somebody
        return {**nothing, "reply": "Good to know, thanks. One more thing: nobody here has tried the page without seeing it, so I'd like someone for that.",
                **agent(TESTER, "Works with a screen reader", "about: how the page sounds to someone who can't see it", "Nobody here knows how the page sounds to someone who can't see it.", "Go through every field and button as a screen reader does. Say what is missing in plain words.")}
    if ids := schema["properties"].get("requests", {}).get("items", {}).get("properties", {}).get("id", {}).get("enum"):  # the user can answer in the chat, too
        if said := re.match(r"(?i)\W*(yes|yeah|ok|okay|sure|add|no|nope|don'?t)\b", message):
            yes = said[1].lower() not in ("no", "nope", "don't", "dont")
            return {**nothing, "reply": "They're on the team now." if yes else "Then we do it with who we have.", "requests": [{"id": i, "add": yes} for i in ids]}
    if sender != "user" and sender.startswith("lead "):  # what it passes on from another part is only to know. What comes from the user is work
        if message.startswith(FROM) and not asks and crew and "tasks" in schema["properties"]:
            return {**nothing, "reply": "An agent of mine is on it.", "tasks": [{**task, "prompt": f"Write changes/{mark}.md about: {message.removeprefix(FROM)}"}]}
        return {**nothing, "reply": "Good to know, thanks. That fits what my agents are building."}
    if sender != "user":
        if others:
            return {**nothing, "reply": "Thanks. I passed it on to whoever builds on it.", "tell": [{"to": others[0], "what": f"From the {sender}: {message}"}]}
        return {**nothing, "reply": "Good to know, thanks. That fits what my agents are building. (Made up, like all of this.)"}
    if message.startswith("I added another orchestrator, with the id "):
        new, busy = message.split("the id ")[1].split(".")[0].split()[0], crew[-1:]
        return {**nothing, "reply": "I made room for the new orchestrator.", "led": [{"member": i, "leads": [new]} for i in busy if " it leads " not in message],
                "leads": [{"id": new, "area": "" if "its part is" in message else "Extras", "model": "", "effort": "default", "instructions": "" if "Its brief from me" in message else "Look after what nobody else has."}]}
    if message.startswith("After the conversation"):
        return nothing
    if allow := only(message, schema):
        return {**nothing, "reply": f"From now on only {' and '.join(allow)} get work.", "allow": allow}
    if "leads" in schema["properties"] and re.search(r"(?i)\b(another|one more|an extra) orchestrator", message):
        return {**nothing, "reply": "There is another orchestrator now. It brings in whom it needs. (Pretend, like everything here.)",
                "leads": [{"id": "orchestrator-9", "area": "Extras", "model": schema["properties"]["leads"]["items"]["properties"]["model"]["enum"][-1], "effort": "default", "instructions": "Look after what nobody else has."}]}
    this = f"This is the {me} orchestrator. " if me else ""
    if "builders" in schema["properties"] and not asks:  # whole versions are being built, and everyone who builds one hears it
        return {**nothing, "reply": f"{this}Everyone who builds a version knows it now. (Pretend, so they only understand simple wishes: {pretend.KNOWN}.)", "builders": message}
    if re.search(r"(?i)\beffort\b|\bthink", message) and (new := {"efforts": efforts(message, schema), "change": one_of(message, crew, my_id(prompt))}) and any(new.values()):
        return {**nothing, **{k: v for k, v in new.items() if k in nothing}, "reply": this + "Done. It counts from the next step on, and what is being worked on right now goes on as it was."}
    if asks or not crew:
        return {**nothing, "reply": this + "I'm a pretend orchestrator, so I can't really answer that. A real one would look at the project and tell you."}
    if "tasks" not in schema["properties"]:
        names = dict(re.findall(r"^- (orchestrator(?:-\d+)?): the (.+?), on ", prompt, re.M))
        to = next((i for i in others if names.get(i, "").split()[0].lower() in message.lower()), others[0])
        return {**nothing, "reply": f"{this}Got it. I passed it on to the {names.get(to, to)}. This is a simulation, so one of its agents writes your wish down in a file, and that gets merged the way a real change would.",
                "tell": [{"to": to, "what": FROM + message}]}
    if me and "(The user wrote this to several" in prompt and "You also do what is in nobody's part" not in prompt:  # one of them does it
        return {**nothing, "reply": f"{this}Nothing changes in my part."}
    return {**nothing, "tasks": [task], "reply": this + "Got it. This is a simulation, so a pretend agent writes your wish down in a file and that gets merged, the way a real change would."}


SHOWS = ("What is open is always in sight, and adding something is never more than one field away.", "One sentence fills the screen, so that the last row of the room knows what it's about.",
         "One question, one line to write on, and nothing that has to be explained.", "Everything on it gets a picture of its own, so the board looks full of life from the first entry on.")
FROM, THEN, TESTER = "The user wants this: ", "Then you asked for: ", "Accessibility tester"
WHOLE = re.compile(r"(Build the )?(first|next) version|Version \d", re.I)


def answer(kind: str, prompt: str, schema: dict) -> dict:
    if kind in ("facts", "ideas", "choice", "jury", "todo", "start", "kit", "fit", "deck", "walk", "grill"):
        return hackathon(kind, prompt, schema)
    if kind == "plan":
        said = between(prompt, "# What has to change\n") or between(prompt, "# Goal\n")
        allow = only(said, schema)
        return {"allow": allow, "efforts": efforts(said, schema), **plan(prompt, allow or schema["properties"]["team"]["items"]["properties"]["model"].get("enum") or ["atlas"])}
    if kind == "rest":
        return rest(prompt, schema)
    if kind == "pick":
        return {"pick": schema["properties"]["pick"]["enum"][0], "why": "It shows at first sight what it's for, and everything on it works. (Pretend: a real orchestrator tries out all of them.)"}
    if kind == "tests":
        return design(prompt)
    if kind == "glance":
        small = "\n# Task: " in prompt  # a task of the plan, not something they have pointed at
        tests = design(prompt) if small or "no browser has opened it" in prompt else {"cases": [], "files": [], "command": "", "reason": "It only changes how something looks or what it says, and it has been opened in a browser."}
        return {"verdict": "approve", "feedback": "It does what the task asks." if small else "It does what you said, and everything around it is as it was.", **tests}
    if kind == "review":
        others = heard(schema)
        failed = re.search(r"^`[^`\n]+` FAILED", between(prompt, "# Your tests\n"), re.M)
        tell = [{"to": others[0], "what": "The form trims names now, so your side only ever gets clean ones."}] if others and "\n# Task: App logic" in prompt and not failed else []
        return {**({"tell": tell} if others else {}), "verdict": "revise" if failed else "approve", "decisions": [], "talk_with": [], "fixer": "",
                "feedback": "A name that is only spaces is added as an empty entry. Trim it, and ignore it if nothing is left." if failed else "It does what the task asks, and the tests pass."}
    if kind == "final":
        bad = "FAILED" in between(prompt, "# Checks on the combined result\n")
        return {"found": [], "done": not bad, "summary": "That's done too. Open index.html in the simulated project: what you asked for is noted there. Say what's next, and it goes on from here with whoever fits." if "\nWhat happened in this project before:\n" in prompt else
                "The simulation is over. The pretend team planned, built, tested and merged a small page, and it landed as real commits in a project of its own. "
                "Open index.html there to see it. In a real run, this is where the orchestrator tells you what was built and how to run it. You can go on from here: say what's next.", "fix_tests": "", "fix_check": "", "rollback": "",
                "decisions": [], "lessons": [], "team": [], "tasks": [], "tell": []}
    if kind == "steer":
        return steer(prompt, schema)
    if kind == "permit":
        return {"requests": [{"id": i, "add": True, "why": "It can start right away, and nobody else has the time."} for i in re.findall(r"^## (\w+): the ", prompt, re.M)]}
    if kind == "part":
        return {"ready": True, "says": "What is mine is merged and its tests pass. It fits what the others made, as far as a simulation can tell."}
    if kind == "talk" and "You are an orchestrator of" in prompt:
        start = between(prompt, "# Said so far\n") == "(nothing yet)"
        if "\nThe others have answered you" in prompt:
            return {"message": "The page keeps the ids new, name and list, and the script goes by those. Whoever changes a label says so to me, and I pass it on. Nothing else crosses between your parts.", "settled": True}
        if "\nYou are talking to the lead" in prompt:
            area = part_of(prompt)
            return {"message": "The page has a form with the id new, its field name, and a list with the id list. Who fills the list?" if area == "Interface" else
                    "The script fills the list with the id list, and reads the field name. The page has to keep those." if area == "Logic" else "I build on what the others make, so I need to know when a name or a label changes.", "settled": False}
        return {"message": "The script fills the list with the id list and reads the field name. Does the page keep those?" if start else "Yes, those ids stay as they are. Nothing else crosses between our parts.", "settled": not start}
    if kind == "talk":
        return {"message": random.choice(["I only rely on the ids new, name and list. Classes are yours to choose.", "Agreed. I style by element and by those three ids, so nothing depends on class names."]), "settled": True}
    if kind == "conclude" and ("do our parts fit together" in prompt or "does your part fit the others" in prompt):
        return {"outcome": "The parts fit. The page keeps the ids that the script reads, and nothing else crosses.", "changes": [], "team": [], "tasks": []}
    if kind == "conclude":
        return {"outcome": "Scripts use the ids new, name and list. Class names are only for styling.", "changes": [], "team": [], "tasks": []}
    if kind == "opinion":
        return {"findings": [], "summary": "Nothing stood out. A real second model would read the code independently."}
    if kind == "qa":
        return {"tried": ["Opened the page", "Added an entry, and took one", "Added one that is only spaces"], "problems": [], "summary": "It worked as a user would expect, as far as a simulation can tell."}
    if kind == "check":
        return {"instead": "", "why": "The check is right, so start from what it says."}
    if kind == "docs":
        return {"text": "# Architecture\n\nA pretend project, made by `agentos simulate`.\n\n```mermaid\nflowchart LR\n  index.html --> style.css\n  index.html --> app.js\n  app.js --> data.js\n```\n\n"
                        "- `index.html`: the page, with a form and the board\n- `style.css`: how it looks\n- `app.js`: what happens when you add or take something\n- `data.js`: a few examples\n"}
    if kind == "handover":
        options = schema["properties"]
        return {"finished": False, "owner": options["owner"]["enum"][0], "model": options["model"]["enum"][0], "advice": "Start from the failing test and fix just that.", "role": "", "brief": ""}
    return {"message": "I'm a pretend agent, so take this as an example of where my answer would be.", "change": ""}


KINDS = (("rest", "better"), ("pick", "pick"), ("glance", "verdict cases"), ("opinion", "findings"), ("qa", "tried"), ("plan", "conventions"), ("handover", "advice"), ("talk", "settled"), ("conclude", "outcome"), ("tests", "cases"), ("review", "verdict"),
         ("final", "done"), ("steer", "reply"), ("docs", "text"), ("answer", "change"), ("part", "ready"), ("facts", "judged_on"), ("ideas", "ideas"), ("choice", "picked"), ("jury", "marks"), ("todo", "todo"),
         ("start", "start"), ("kit", "tagline"), ("permit", "requests"), ("check", "instead"), ("fit", "chances"), ("deck", "slides"), ("walk", "scenes"), ("grill", "improve"))
THINKING = {"plan": 3, "rest": 3, "pick": 2, "tests": 1.5, "review": 1.5, "final": 2, "talk": 1.5, "permit": 4, "ideas": 3, "jury": 3, "kit": 3, "fit": 3, "deck": 3, "walk": 2, "grill": 2}


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("name")
    p.add_argument("--effort", default="", choices=("", *config.EFFORTS))
    p.add_argument("--schema")
    p.add_argument("--resume", default="")
    args = p.parse_args()
    for stream in (sys.stdin, sys.stdout):
        stream.reconfigure(encoding="utf-8")
    prompt = sys.stdin.read()
    more = {"low": 0.8, "xhigh": 1.2, "max": 1.4}.get(args.effort, 1)  # who thinks harder takes longer, and uses more
    pace = float(os.environ.get(PACE) or 1) * more
    used = 0

    def emit(**ev) -> None:
        sys.stdout.write(json.dumps(ev) + "\n")
        sys.stdout.flush()

    def wait(seconds: float) -> None:
        time.sleep(seconds * pace * random.uniform(0.7, 1.3))

    def do(what: str, **tool) -> None:
        nonlocal used
        used += int(random.randint(300, 1500) * more)
        emit(type="assistant", message={"content": [{"type": "tool_use", "id": secrets.token_hex(4), "name": what, "input": tool}]})

    data, text = None, ""
    title = between(prompt, "# Your task: ", "\n")
    piece = OF.get(title, "") or (args.resume.split(".")[1] if args.resume.count(".") == 2 else "") or "other"
    way = next((i for i, idea in enumerate(prompts.ENTRIES) if idea in prompt), 3)  # of several versions, or the only one
    if prompt.startswith(prompts.race("", "", "", "", 0, 1, "", False)[:60]):
        piece = f"race{(way + 3) % 4 if 'They liked none of them: ' in prompt else way}"
    session = args.resume or f"pretend.{piece}.{secrets.token_hex(4)}"
    emit(type="system", subtype="init", session_id=session)
    if args.schema:
        schema = json.loads(Path(args.schema).read_text(encoding="utf-8"))
        kind = next((k for k, keys in KINDS if {*keys.split()} <= {*schema["required"]}), "answer")
        do("Read", file_path="README.md" if kind in ("plan", "docs") else "index.html")
        wait(THINKING.get(kind, 1))
        data = answer(kind, prompt, schema)
        text = json.dumps(data)
    elif piece.startswith("race"):
        def step(says: str, seconds: float) -> None:
            emit(type="assistant", message={"content": [{"type": "text", "text": says + "."}]})
            wait(seconds)

        def write(out: dict[str, str]) -> None:
            for file, written in out.items():
                do("Write", file_path=file)
                Path(file).parent.mkdir(parents=True, exist_ok=True)
                system.write(Path(file), written)
        text = whole(prompt, int(piece[4:]), step, write)
    elif any(prompt.startswith(prompts.look_again(inside)[:40]) for inside in (False, True)):
        for step in ("Read the task again", "Try everything once more"):
            emit(type="assistant", message={"content": [{"type": "text", "text": step + "."}]})
            wait(1)
        text = (f"Wrote {PIECES[piece][4]}. " if piece in PIECES else "") + "I went over it once more, and it's all there. This was pretend work, so there is nothing to check by hand."
    else:
        fixing = "isn't merged yet" in prompt or "isn't approved yet" in prompt
        pointed = re.search(r"has pointed at (.+?), and says what should change:\n\n(.*?)\n\n- Page: ", prompt, re.S)
        drawing = next((i for i, d in enumerate(prompts.DIRECTIONS) if d in prompt), 0) if prompt.startswith(prompts.sketch("", "", "", "", False)[:60]) else None
        touching = pointed or prompt.startswith(prompts.resketch("", [""])[:60]) or piece == "other" and "The user has picked your way out of several" in prompt
        steps = ["Think about who it's for", "Draw the first screen", "Make everything work that one can click", "Look at it on a phone"] if drawing is not None else ["Find where it comes from", "Change it"] if touching else \
            ["Read what was wrong", "Fix just that"] if fixing else PIECES[piece][5] if piece in PIECES else ["Read the request", "Write it down"]
        for step in steps:
            emit(type="assistant", message={"content": [{"type": "text", "text": step + "."}]})
            wait(1.5)
            do("Bash", command="ls") if step is steps[0] else None
        goal = between(prompt, "do just your task)\n") or "a small project"
        page, note, place = re.search(r"^Add it to index\.html: (.*)$", prompt, re.M), "", re.search(r"^In the page, change `(.+?)` \((\w+)\): (.*)$", prompt, re.M)
        if out := settle() if fixing else {}:
            note = "Somebody else had changed the same place, so I kept both."
        elif drawing is not None:
            wait(2 + 2 * drawing)
            out, note = {"sketch.html": pretend.sketch(between(prompt, "# The idea\n"), drawing)}, SHOWS[drawing]
            if said := between(prompt, "# What they want to see now\n"):
                out["sketch.html"] = pretend.restyled(out["sketch.html"].partition("</style>")[0], "body", pretend.wish(said, "page")[0], said) + "</style>" + out["sketch.html"].partition("</style>")[2]
        elif touching:
            out, now = touch_up(pointed, prompt)
            note = f"Now it's {now}." if now and not now.startswith("it says") else f"Now {now}." if now else "It's like that now."
        elif piece in PIECES:
            out = content(piece, goal, prompt, fixing)
        elif page and Path("index.html").is_file():
            out = noted(page[1])
        elif place and Path("style.css").is_file():
            out = {"style.css": pretend.restyled(system.read(Path("style.css")), place[1], pretend.wish(place[3], place[2], "text 54px" if place[2] == "heading" else "")[0], title)}
        else:
            file = m[1] if (m := re.search(r"Write (\S+) (?:for|about):", prompt)) else "NOTES.md"
            out = {file: (system.read(Path(file)) if fixing and Path(file).is_file() else "") + f"# {' '.join(goal.split())[:200]}\n\nWritten by a simulated agent ({secrets.token_hex(3)}).\n"}
        for file, written in out.items():
            do("Write", file_path=file)
            Path(file).parent.mkdir(parents=True, exist_ok=True)
            system.write(Path(file), written)
        wait(1)
        text = note or f"{'Fixed' if fixing else 'Wrote'} {' and '.join([*out][:2])}. This was pretend work, so there is nothing to check by hand."
    used += len(prompt) // 4 + len(text) // 4
    emit(type="result", is_error=False, result=text, structured_output=data, total_cost_usd=0, usage={"input_tokens": used, "output_tokens": 0}, session_id=session)


# ---- setting one up ------------------------------------------------------------------------------

def settings() -> config.Config:
    """Only pretend agents, and nothing that would need the network or anything else to be installed."""
    data = config._merge(config.DEFAULTS, {"checks": {"vulnerabilities": "off", "lint": "off", "coverage": "off", "outdated": "off"}, "sandbox": {"containers": "off"},
                                           "run": {"check_pushes": False}})
    data["agents"] = {n: dict(a) for n, a in AGENTS.items()}
    return config.build(data)


def is_one(root: Path) -> bool:
    """Whether this project was made for a simulation. Real agents never start in one."""
    return system.cache_dir().resolve() / "simulations" in Path(root).resolve().parents


def project() -> Path:
    """A fresh project for a simulation. Those of earlier ones are thrown away, except the last."""
    home = system.cache_dir() / "simulations"
    home.mkdir(parents=True, exist_ok=True)
    from .cli import live_info
    for old in sorted(p for p in home.iterdir() if p.is_dir())[:-1]:
        if live_info(old / "simulated-project"):
            continue
        shutil.rmtree(old, ignore_errors=True)
    root = Path(tempfile.mkdtemp(prefix=time.strftime("%Y%m%d-%H%M%S-"), dir=home)) / "simulated-project"  # two can start in the same second
    root.mkdir()
    g.git(root, "init", "-q", "-b", "main")
    for key, fallback in (("user.name", "You"), ("user.email", "you@example.com")):
        if not g.git(root, "config", key, check=False).stdout.strip():
            g.git(root, "config", key, fallback)
    return root


if __name__ == "__main__":
    main()
