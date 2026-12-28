"""Agents that only pretend. `agentos simulate` runs everything AgentOS does, from the plan to the merge, with these in place of
models: no account, no cost, no network. The project they build is a small one of its own, away from yours. What they say is
made up, but the checkouts, tests, merges and commits are real, so it shows how a run goes and how the window works.

Each turn is this program: the prompt comes in on stdin, and it answers in the format Claude Code uses.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import re
import secrets
import shutil
import socket
import sys
import time
from pathlib import Path

from . import config, system
from . import gitops as g

AGENTS = {
    "atlas": {"cli": "simulate", "model": "pretend-strong", "good_at": "pretends to be a strong model", "price": "5 / 25", "max_parallel": 3},
    "swift": {"cli": "simulate", "model": "pretend-quick", "good_at": "pretends to be a quick model", "price": "2 / 10", "max_parallel": 4},
    "penny": {"cli": "simulate", "model": "pretend-cheap", "good_at": "pretends to be a cheap model", "price": "0.5 / 2", "max_parallel": 4},
}
PACE = "AGENTOS_SIMULATE_PACE"  # 1 is about as fast as is nice to watch, 0 doesn't wait at all

# The pieces of the pretend project: title, who does it, minutes, needs, file, what to type while working on it
PIECES = {
    "base": ("Project skeleton", "Foundation engineer", 5, (), "index.html", ["Look at what is there", "Set up the page everything else hangs on"]),
    "look": ("Look and layout", "Interface designer", 10, ("base",), "style.css", ["Pick spacing and colours", "Make it work on a phone", "Check the contrast"]),
    "logic": ("App logic", "Application engineer", 15, ("base",), "app.js", ["Read the conventions", "Write the state and the rules", "Handle odd input"]),
    "data": ("Sample data", "Application engineer", 5, ("base",), "data.json", ["Write a few realistic entries"]),
}
OF = {title: key for key, (title, *_) in PIECES.items()}


def content(piece: str, goal: str, fixed: bool) -> str:
    goal = " ".join(goal.split())[:200]
    safe = goal.replace("&", "&amp;").replace("<", "&lt;").replace("*/", "")
    stamp = secrets.token_hex(3)
    return {
        "base": f'<!doctype html>\n<html lang="en">\n<meta charset="utf-8">\n<meta name="viewport" content="width=device-width">\n<title>Simulated project</title>\n'
                f'<link rel="stylesheet" href="style.css">\n<main>\n  <h1>A simulated project</h1>\n  <p>You asked for: {safe}</p>\n  <form id="new"><input id="name" aria-label="Name"><button>Add</button></form>\n'
                f'  <ul id="list"></ul>\n</main>\n<script src="app.js"></script>\n<!-- {stamp} -->\n',
        "look": f"/* {stamp} */\n:root {{ color-scheme: light dark; }}\nbody {{ font: 16px/1.5 system-ui, sans-serif; margin: 0; }}\nmain {{ max-width: 40rem; margin: auto; padding: 2rem 1rem; }}\n",
        "logic": f"// {stamp}\nconst list = document.getElementById(\"list\"), field = document.getElementById(\"name\")\nconst add = name => {{ const li = document.createElement(\"li\"); li.textContent = name; list.append(li) }}\n"
                 'document.getElementById("new").onsubmit = e => {\n  e.preventDefault()\n'
                 + ("  const name = field.value.trim()\n  if (!name) return\n  add(name)\n" if fixed else "  add(field.value)\n") + '  field.value = ""\n}\n',
        "data": json.dumps({"made": stamp, "entries": ["First example", "Second example", "Third example"]}, indent=2) + "\n",
    }.get(piece, f"# {goal}\n\nWritten by a simulated agent ({stamp}).\n")


CHECKS = {
    "base": [("the page has a list to fill", 'grep -q \'id="list"\' index.html'), ("it loads the style and the script", "grep -q style.css index.html && grep -q app.js index.html")],
    "look": [("it fits a phone", "grep -q max-width style.css"), ("it follows light and dark", "grep -q color-scheme style.css")],
    "logic": [("adding something shows it", "grep -q append app.js"), ("a name of only spaces is ignored", "grep -q 'trim()' app.js")],
    "data": [("there are entries", "grep -q entries data.json")],
}


def between(text: str, start: str, end: str = "\n# ") -> str:
    return text.split(start, 1)[1].split(end, 1)[0].strip() if start in text else ""


def people(text: str) -> list[str]:
    return re.findall(r"^- ([a-z0-9-]+): .*\(on [^)]*\)(?:, led by .*)?$", text, re.M)


AREAS = {"base": "Interface", "look": "Interface", "logic": "Logic", "data": "Logic"}


def shared(prompt: str, team: list[dict], tasks: list[dict], models: list[str], goal: str) -> dict:
    """Who leads what, if the prompt leaves room for more than one orchestrator. This one asks for a second if the goal does, or if the team is big."""
    said = between(prompt, "# Orchestrators\n")
    mine = re.findall(r"^- (orchestrator-\d+): (?:its part is (.*?)|you choose its part), ", said, re.M)
    many = int(m[1]) if (m := re.search(r"wants exactly (\d+) orchestrators", said)) else int(m[1]) if (m := re.search(r"(?i)\b([2-5]) orchestrators", goal)) else 2 if len({t["owner"] for t in tasks}) >= 6 else 1
    ids = [i for i, _ in mine] + [f"orchestrator-{n}" for n in range(2, 6) if f"orchestrator-{n}" not in dict(mine)][:max(0, many - 1 - len(mine))]
    if not ids:
        return {"leads": [], "head": "none", "own_part": ""}
    parts = dict(zip([*ids], [dict(mine).get(i) or a for i, a in zip(ids, ["Logic", "Guide", "Checks", "Extras"])]))
    whose = {t["id"]: ids[0] if AREAS.get(t["id"]) == "Logic" else ids[1] if t["id"] not in AREAS and len(ids) > 1 else "orchestrator" for t in tasks}
    if len(ids) > 1 and not any(t["id"] not in AREAS for t in tasks):
        whose["data"] = ids[1]
    if len(ids) > 2:
        whose["look"] = ids[2]
    if len(ids) > 3:
        whose[tasks[-1]["id"]] = ids[3]
    for t in tasks:
        t["lead"] = whose[t["id"]]
    for m in team:
        m["leads"] = [*dict.fromkeys(t["lead"] for t in tasks if t["owner"] == m["id"])] or ["orchestrator"]
    return {"leads": [{"id": i, "area": parts[i], "model": models[(n + 1) % len(models)], "effort": "default", "instructions": f"Everything about {parts[i].lower()} is yours."} for n, i in enumerate(ids)],
            "head": "orchestrator" if len(ids) > 1 else "none", "own_part": "Interface"}


def plan(prompt: str, models: list[str]) -> dict:
    goal = between(prompt, "# Goal\n")
    crew = people(between(prompt, "# Team members the user chose\n"))
    size = int(m[1]) if (m := re.search(r"a team of exactly (\d+)", prompt)) else max(3, len(crew))
    team = []
    roles = [("Foundation engineer", "atlas"), ("Interface designer", "swift"), ("Application engineer", "atlas"), *((f"Guide writer {n}", "penny") for n in range(1, 30))]
    for role, model in roles:
        if len(crew) >= size:
            break
        mid = role.lower().replace(" ", "-")
        crew.append(mid)
        team.append({"id": mid, "role": role, "model": model if model in models else models[0], "effort": "default",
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
    return {**more, "summary": "This is a simulation: the agents are pretend, and so is the project. They build a small page with a form and a list, the way a real team would go about it: "
                       "a skeleton first, then the look, the logic and the sample data at the same time.",
            "talks": talks, "conventions": "Plain HTML, CSS and JavaScript, no build step. The form has id \"new\", its field \"name\", and entries go into the list with id \"list\".",
            "setup": "", "verify": "", "lint": "", "coverage": "", "team": team, "tasks": tasks,
            "decisions": [{"title": "Frontend", "decision": "Plain HTML, CSS and JavaScript without a build step", "why": "it's a simulation, and it opens in any browser"}]}


def design(prompt: str) -> dict:
    title = between(prompt, "# Under test: ", "\n")
    piece, mark = OF.get(title, ""), secrets.token_hex(3)
    checks = CHECKS.get(piece) or ([("the page finds what the others made", "test -f index.html && test -f style.css && test -f app.js"), ("the script uses the page's list", "grep -q '\"list\"' app.js")]
                                   if title == "How the pieces work together" else [("there is something in it", "test -s README.md || test -d docs || test -d changes")])
    script = "set -e\n" + "".join(f"{cmd} || {{ echo \"FAILED: {name}\"; exit 1; }}\necho \"ok: {name}\"\n" for name, cmd in checks)
    path = f"tests/{piece or 'more'}_{mark}.sh"
    return {"cases": [{"name": name, "checks": "holds in what was built"} for name, _ in checks], "files": [{"path": path, "content": script}], "command": f"sh {path}", "reason": ""}


def only(text: str, schema: dict) -> list[str]:
    """ "Use only atlas and penny": those that are named after the word."""
    said = re.findall(r"[a-z]+", text.lower().partition("only")[2])
    return [n for n in schema["properties"]["allow"]["items"].get("enum", []) if n in said]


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
    "Designer": ("One field and one button, so nobody has to ask what to do.", "The first screen is empty, and that is the one people see.", "What should I notice first?"),
    "Sponsor": ("Everyone in the room keeps a list like this somewhere.", "Nothing on the first screen is worth remembering yet.", "Why hasn't anybody built this before?"),
    "User": ("I had it working before I read a word about it.", "I can't take anything off the list again.", "Does it still have my list tomorrow, on my phone?"),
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
                "fixes": [{"what": "Fill the list with a few examples on the first visit, so that the page isn't empty.", "criterion": names[0], "why": "the first half minute decides", "minutes": 10}]}
    if kind == "todo":
        return {"todo": [{"what": "Fill the list with the examples from data.json on the first visit.", "criterion": names[0], "why": "nobody remembers an empty page", "minutes": 10},
                         {"what": "Say in one line above the form what the page is for.", "criterion": names[-1], "why": "a judge has thirty seconds", "minutes": 5}],
                "says": "It works, and it is too modest about it. Make the first screen show what it can do. (This is a simulation: the scores are made up.)"}
    if kind == "start":
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        return {"start": f'"{Path(sys.executable).as_posix()}" -m http.server {port} --bind 127.0.0.1', "setup": "", "address": f"http://127.0.0.1:{port}", "pages": [{"path": "/", "shows": "the page with its form and list"}], "needs": []}
    seconds = int(m[1]) if (m := re.search(r"exactly (\d+) seconds", prompt)) else 180
    parts = [("Meet Ada. She keeps her lists on paper, and loses the paper.", "The first screen, already filled with examples.", 1), ("This is all it takes: type a name, press Add, done.", "Add two entries, slowly.", 2),
             ("It is one page, without anything to install, and it works without a network.", "Switch off the Wi-Fi and add another one.", 2), ("Ada hasn't lost a list since.", "Leave the full list on the screen.", 1)]
    return {"tagline": "A list you can't lose", "title": "Simulated project", "story": "## What it does\n\nIt keeps a list. This text was made up by a simulation, so don't hand it in.\n\n## How it's built\n\nPlain HTML, CSS and JavaScript.\n\n## What's next\n\nA real project.",
            "built_with": ["HTML", "CSS", "JavaScript"], "script": [{"seconds": round(seconds * share / 6), "say": say, "show": show} for say, show, share in parts], "backup": "Open index.html from the disk: it needs neither a server nor a network.",
            "asked": [{"question": "What is new about it?", "answer": "Nothing, it's a simulation. A real kit answers this from the code."}, {"question": "What did you build during the event?", "answer": "All of it. The history of the repository shows when."}],
            "missing": ["The names of the people on the team", "A video of two minutes"]}


def answer(kind: str, prompt: str, schema: dict) -> dict:
    if kind in ("facts", "ideas", "choice", "jury", "todo", "start", "kit"):
        return hackathon(kind, prompt, schema)
    if kind == "plan":
        allow = only(between(prompt, "# What has to change\n") or between(prompt, "# Goal\n"), schema)
        return {"allow": allow, **plan(prompt, allow or schema["properties"]["team"]["items"]["properties"]["model"].get("enum") or ["atlas"])}
    if kind == "tests":
        return design(prompt)
    if kind == "review":
        others = schema["properties"].get("tell", {}).get("items", {}).get("properties", {}).get("to", {}).get("enum", [])
        failed = re.search(r"^`[^`\n]+` FAILED", between(prompt, "# Your tests\n"), re.M)
        tell = [{"to": others[0], "what": "The form trims names now, so your side only ever gets clean ones."}] if others and "\n# Task: App logic" in prompt and not failed else []
        return {**({"tell": tell} if others else {}), "verdict": "revise" if failed else "approve", "talk_with": [], "fixer": "",
                "feedback": "A name that is only spaces is added as an empty entry. Trim it, and ignore it if nothing is left." if failed else "It does what the task asks, and the tests pass."}
    if kind == "final":
        bad = "FAILED" in between(prompt, "# Checks on the combined result\n")
        return {"done": not bad, "summary": "The simulation is over. The pretend team planned, built, tested and merged a small page, and it landed as real commits in a project of its own. "
                "Open index.html there to see it. In a real run, this is where the orchestrator tells you what was built and how to run it.", "fix_tests": "", "fix_check": "", "rollback": "",
                "lessons": [], "team": [], "tasks": []}
    if kind == "steer":
        message, crew = re.split(r"\n# Message from [^\n]*\n", prompt, maxsplit=1)[-1].split("\n# ")[0].split("\n\n(The user wrote this to several")[0].strip(), people(between(prompt, "# Your team\n"))
        nothing = {k: "" if schema["properties"][k]["type"] == "string" else [] for k in schema["required"]}
        me = m[1] if (m := re.search(r"You are the ([^\n(]*orchestrator) \(id ", prompt)) else ""
        own = [i for i in re.findall(r"[a-z0-9-]+", between(prompt, "\nYour agents: ", ".")) if i in crew]
        if "\n# Message from the user\n" not in prompt:
            return {**nothing, "reply": "Good to know, thanks. That fits what my agents are building. (Made up, like all of this.)"}
        if message.startswith("I added another orchestrator, with the id "):
            new, busy = message.split("the id ")[1].split(".")[0].split()[0], crew[-1:]
            return {**nothing, "reply": "I made room for the new orchestrator.", "led": [{"member": i, "leads": [new]} for i in busy if " it leads " not in message],
                    "leads": [{"id": new, "area": "" if "its part is" in message else "Extras", "model": "", "effort": "default", "instructions": "" if "Its brief from me" in message else "Look after what nobody else has."}]}
        if message.startswith("After the conversation"):
            return nothing
        if allow := only(message, schema):
            return {**nothing, "reply": f"From now on only {' and '.join(allow)} get work.", "allow": allow}
        asks = message.rstrip().endswith("?") or not crew
        mark = secrets.token_hex(2)
        task = {"id": f"change-{mark}", "title": "Your change", "owner": random.choice(own or crew or ["-"]), "prompt": f"Write changes/{mark}.md about: {message}", "depends_on": [], "files": [f"changes/{mark}.md"],
                "verify": "", "commit": "Add what was asked for on the way", "difficulty": "easy", "minutes": 3, "model": "", "ask_first": False}
        if me and "(The user wrote this to several" in prompt and "You also do what is in nobody's part" not in prompt:
            asks = True  # one of them does it
        return {**nothing, "tasks": [] if asks else [task],
                "reply": (f"This is the {me}. " if me else "") + ("I'm a pretend orchestrator, so I can't really answer that. A real one would look at the project and tell you." if asks else
                "Got it. This is a simulation, so a pretend agent writes your wish down in a file and that gets merged, the way a real change would.")}
    if kind == "part":
        return {"ready": True, "says": "What is mine is merged and its tests pass. It fits what the others made, as far as a simulation can tell."}
    if kind == "talk" and "You are an orchestrator of" in prompt:
        said = between(prompt, "# Said so far\n")
        return {"message": "The script fills the list with the id list and reads the field name. Does the page keep those?" if said == "(nothing yet)" else "Yes, those ids stay as they are. Nothing else crosses between our parts.", "settled": said != "(nothing yet)"}
    if kind == "talk":
        return {"message": random.choice(["I only rely on the ids new, name and list. Classes are yours to choose.", "Agreed. I style by element and by those three ids, so nothing depends on class names."]), "settled": True}
    if kind == "conclude" and "do our parts fit together" in prompt:
        return {"outcome": "The parts fit. The page keeps the ids that the script reads, and nothing else crosses.", "changes": [], "team": [], "tasks": []}
    if kind == "conclude":
        return {"outcome": "Scripts use the ids new, name and list. Class names are only for styling.", "changes": [], "team": [], "tasks": []}
    if kind == "opinion":
        return {"findings": [], "summary": "Nothing stood out. A real second model would read the code independently."}
    if kind == "qa":
        return {"tried": ["Opened the page", "Added an entry", "Added one that is only spaces"], "problems": [], "summary": "It worked as a user would expect, as far as a simulation can tell."}
    if kind == "docs":
        return {"text": "# Architecture\n\nA pretend project, made by `agentos simulate`.\n\n```mermaid\nflowchart LR\n  index.html --> style.css\n  index.html --> app.js\n  app.js --> data.json\n```\n\n"
                        "- `index.html`: the page, with a form and a list\n- `style.css`: how it looks\n- `app.js`: what happens when you add something\n- `data.json`: a few examples\n"}
    if kind == "handover":
        options = schema["properties"]
        return {"finished": False, "owner": options["owner"]["enum"][0], "model": options["model"]["enum"][0], "advice": "Start from the failing test and fix just that.", "role": "", "brief": ""}
    return {"message": "I'm a pretend agent, so take this as an example of where my answer would be.", "change": ""}


KINDS = (("opinion", "findings"), ("qa", "tried"), ("plan", "conventions"), ("handover", "advice"), ("talk", "settled"), ("conclude", "outcome"), ("tests", "cases"), ("review", "verdict"),
         ("final", "done"), ("steer", "reply"), ("docs", "text"), ("answer", "change"), ("part", "ready"), ("facts", "judged_on"), ("ideas", "ideas"), ("choice", "picked"), ("jury", "marks"), ("todo", "todo"),
         ("start", "start"), ("kit", "tagline"))
THINKING = {"plan": 3, "tests": 1.5, "review": 1.5, "final": 2, "talk": 1.5, "ideas": 3, "jury": 3, "kit": 3}


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("name")
    p.add_argument("--schema")
    p.add_argument("--resume", default="")
    args = p.parse_args()
    for stream in (sys.stdin, sys.stdout):
        stream.reconfigure(encoding="utf-8")
    prompt = sys.stdin.read()
    pace = float(os.environ.get(PACE) or 1)
    used = 0

    def emit(**ev) -> None:
        sys.stdout.write(json.dumps(ev) + "\n")
        sys.stdout.flush()

    def wait(seconds: float) -> None:
        time.sleep(seconds * pace * random.uniform(0.7, 1.3))

    def do(what: str, **tool) -> None:
        nonlocal used
        used += random.randint(300, 1500)
        emit(type="assistant", message={"content": [{"type": "tool_use", "id": secrets.token_hex(4), "name": what, "input": tool}]})

    data, text = None, ""
    title = between(prompt, "# Your task: ", "\n")
    piece = OF.get(title, "") or (args.resume.split(".")[1] if args.resume.count(".") == 2 else "") or "other"
    session = args.resume or f"pretend.{piece}.{secrets.token_hex(4)}"
    emit(type="system", subtype="init", session_id=session)
    if args.schema:
        schema = json.loads(Path(args.schema).read_text(encoding="utf-8"))
        kind = next((k for k, key in KINDS if key in schema["required"]), "answer")
        do("Read", file_path="README.md" if kind in ("plan", "docs") else "index.html")
        wait(THINKING.get(kind, 1))
        data = answer(kind, prompt, schema)
        text = json.dumps(data)
    else:
        fixing = "isn't merged yet" in prompt
        steps = ["Read what was wrong", "Fix just that"] if fixing else PIECES[piece][5] if piece in PIECES else ["Read the request", "Write it down"]
        for step in steps:
            emit(type="assistant", message={"content": [{"type": "text", "text": step + "."}]})
            wait(1.5)
            do("Bash", command="ls") if step is steps[0] else None
        goal = between(prompt, "do just your task)\n") or "a small project"
        file = PIECES[piece][4] if piece in PIECES else m[1] if (m := re.search(r"Write (\S+) (?:for|about):", prompt)) else "NOTES.md"
        do("Write", file_path=file)
        old = Path(file).read_text(encoding="utf-8") if fixing and Path(file).exists() and piece == "other" else ""
        Path(file).parent.mkdir(parents=True, exist_ok=True)
        system.write(Path(file), old + content(piece, goal, fixing))
        wait(1)
        text = f"{'Fixed and' if fixing else 'Wrote'} {file}. This was pretend work, so there is nothing to check by hand."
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
    root = home / time.strftime("%Y%m%d-%H%M%S") / "simulated-project"
    root.mkdir(parents=True)
    g.git(root, "init", "-q", "-b", "main")
    for key, fallback in (("user.name", "You"), ("user.email", "you@example.com")):
        if not g.git(root, "config", key, check=False).stdout.strip():
            g.git(root, "config", key, fallback)
    return root


if __name__ == "__main__":
    main()
