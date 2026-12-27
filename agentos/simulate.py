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
    return re.findall(r"^- ([a-z0-9-]+): .*\(on [^)]*\)$", text, re.M)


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
    return {"summary": "This is a simulation: the agents are pretend, and so is the project. They build a small page with a form and a list, the way a real team would go about it: "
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


def answer(kind: str, prompt: str, schema: dict) -> dict:
    if kind == "plan":
        allow = only(between(prompt, "# What has to change\n") or between(prompt, "# Goal\n"), schema)
        return {"allow": allow, **plan(prompt, allow or schema["properties"]["team"]["items"]["properties"]["model"].get("enum") or ["atlas"])}
    if kind == "tests":
        return design(prompt)
    if kind == "review":
        failed = re.search(r"^`[^`\n]+` FAILED", between(prompt, "# Your tests\n"), re.M)
        return {"verdict": "revise" if failed else "approve", "talk_with": [], "fixer": "",
                "feedback": "A name that is only spaces is added as an empty entry. Trim it, and ignore it if nothing is left." if failed else "It does what the task asks, and the tests pass."}
    if kind == "final":
        bad = "FAILED" in between(prompt, "# Checks on the combined result\n")
        return {"done": not bad, "summary": "The simulation is over. The pretend team planned, built, tested and merged a small page, and it landed as real commits in a project of its own. "
                "Open index.html there to see it. In a real run, this is where the orchestrator tells you what was built and how to run it.", "fix_tests": "", "fix_check": "", "rollback": "",
                "lessons": [], "team": [], "tasks": []}
    if kind == "steer":
        message, crew = between(prompt, "# Message from the user\n"), people(between(prompt, "# Your team\n"))
        if allow := only(message, schema):
            return {"reply": f"From now on only {' and '.join(allow)} get work.", "allow": allow, **{k: [] for k in ("ask", "cancel", "assign", "ask_first", "remove", "change", "talks", "decisions", "team", "tasks")}}
        asks = message.rstrip().endswith("?") or not crew
        mark = secrets.token_hex(2)
        task = {"id": f"change-{mark}", "title": "Your change", "owner": random.choice(crew or ["-"]), "prompt": f"Write changes/{mark}.md about: {message}", "depends_on": [], "files": [f"changes/{mark}.md"],
                "verify": "", "commit": "Add what was asked for on the way", "difficulty": "easy", "minutes": 3, "model": "", "ask_first": False}
        return {"reply": "I'm a pretend orchestrator, so I can't really answer that. A real one would look at the project and tell you." if asks else
                "Got it. This is a simulation, so a pretend agent writes your wish down in a file and that gets merged, the way a real change would.",
                "allow": [], "ask": [], "cancel": [], "assign": [], "ask_first": [], "remove": [], "change": [], "talks": [], "decisions": [], "team": [], "tasks": [] if asks else [task]}
    if kind == "talk":
        return {"message": random.choice(["I only rely on the ids new, name and list. Classes are yours to choose.", "Agreed. I style by element and by those three ids, so nothing depends on class names."]), "settled": True}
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
         ("final", "done"), ("steer", "reply"), ("docs", "text"), ("answer", "change"))
THINKING = {"plan": 3, "tests": 1.5, "review": 1.5, "final": 2, "talk": 1.5}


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
