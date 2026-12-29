#!/usr/bin/env python3
"""Does a team led by AgentOS build better things than one agent alone? README.md says how this is measured.

    python3 benchmark/bench.py tasks                      what gets built, and how many hidden tests there are
    python3 benchmark/bench.py run NAME --agent sonnet    runs the matches that are still missing in results/NAME, with --together as one project
    python3 benchmark/bench.py grade NAME                 runs the hidden tests again on what was built then
    python3 benchmark/bench.py report NAME                writes results/NAME/README.md and its chart
"""
from __future__ import annotations

import argparse
import io
import json
import os
import platform
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import cell  # noqa: E402
import hidden  # noqa: E402
import report  # noqa: E402
import sides  # noqa: E402
import suites  # noqa: E402
from sides import AGAIN, HERE, ROOT, WORDS, CutOff, Side, kit, who  # noqa: E402

from agentos import __version__, system  # noqa: E402

TASKS, RESULTS = HERE / "tasks", HERE / "results"
MOST = 40  # goes of one agent, whatever is left to spend
PAUSE = 60  # seconds after an outage, and twice that if the next try fails as well
LONGEST = 6 * 3600  # to wait for a plan's limit
SIDES = ("one", "kept", "team")
WHOLE = "project"  # what a match is called that builds several tasks at once
talking, saving = threading.Lock(), threading.RLock()


class Later(Exception):
    """Time's up, so the rest is for the next time."""


def say(*words) -> None:
    with talking:
        print(datetime.now().strftime("%H:%M:%S"), *words, flush=True)


def tasks() -> dict:
    """All of them, and what their tests say about them."""
    return {p.name: hidden.load(p) for p in sorted(TASKS.iterdir()) if (p / "tests.py").exists()}


def measured() -> list[str]:
    return [name for name, t in tasks().items() if not getattr(t, "PRACTICE", False)]


def grade(task: str, files: dict[str, bytes]) -> dict:
    """What fails is tried a second time, so that a hiccup of this computer never counts."""
    with tempfile.TemporaryDirectory(prefix="built-", ignore_cleanup_errors=True) as tmp:
        for name, data in files.items():
            path = Path(tmp) / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        found = hidden.grade(TASKS / task, Path(tmp))
        if any(found.values()):
            again = hidden.grade(TASKS / task, Path(tmp))
            found = {k: v and again[k] for k, v in found.items()}
    wrong = {k: " ".join(v.split())[:160] for k, v in found.items() if v}
    return {"passed": len(found) - len(wrong), "of": len(found), "wrong": wrong}


def judge(record: dict, files: dict[str, bytes]) -> dict:
    """How good a side was. In a project, how good each of its parts is."""
    if "parts" not in record:
        return grade(record["task"], files)
    return {p: grade(p, {name.removeprefix(p + "/"): data for name, data in files.items() if name.startswith(p + "/")}) for p in record["parts"]}


def told(score: dict) -> str:
    return f"{score['passed']} of {score['of']}" if "of" in score else " + ".join(f"{x['passed']} of {x['of']} in {p}" for p, x in score.items())


def pack(path: Path, sources: dict[str, dict[str, bytes]]) -> None:
    new = path.with_suffix(".new")
    with tarfile.open(new, "w:xz") as t:
        for side, files in sources.items():
            for name, data in files.items():
                info = tarfile.TarInfo(f"{side}/{name}")
                info.size = len(data)
                t.addfile(info, io.BytesIO(data))
    new.replace(path)


def unpack(path: Path) -> dict[str, dict[str, bytes]]:
    found: dict[str, dict[str, bytes]] = {side: {} for side in SIDES}
    with tarfile.open(path) as t:
        for m in t.getmembers():
            side, _, name = m.name.partition("/")
            if m.isfile() and side in found and ".." not in Path(name).parts and not Path(name).is_absolute():
                found[side][name] = t.extractfile(m).read()
    return found


def write(path: Path, record: dict) -> None:
    new = path.with_suffix(".new")
    new.write_text(json.dumps(record, indent=1, ensure_ascii=False) + "\n", "utf-8", newline="\n")
    new.replace(path)


def by_team(name: str, side: Side, args) -> tuple[dict, dict]:
    """What AgentOS makes of it, and what was built."""
    team = side.team(args.team)
    team["used"], team["odd"] = side.used()
    say(f"{name}: AgentOS is {team['status']} after {team['seconds'] / 60:.0f} min and ${team['cost']:.2f}, with {team['agents']} agents and {len(team['tasks'])} tasks")
    return {"team": {k: round(v, 4) if isinstance(v, float) else v for k, v in team.items()}}, {"team": side.files()}


def by_one(name: str, side: Side, team: dict) -> tuple[dict, dict]:
    """What one agent makes of it. It then goes on until it has used as much as AgentOS did."""
    goes, still = [side.go(WORDS)], 0
    one = side.files()
    say(f"{name}: one agent has built it in {goes[0]['seconds'] / 60:.0f} min and ${goes[0]['cost']:.2f}")
    first = side.used()[0]
    key = "cost" if team["cost"] and goes[0]["cost"] else "tokens"
    while sum(g[key] for g in goes) < team[key] and still < 2 and len(goes) < MOST:
        goes.append(side.go(AGAIN, goes[-1]["session"]))
        still = 0 if goes[-1]["changed"] else still + 1
    used, odd = side.used()
    say(f"{name}: and has checked it {len(goes) - 1} more times, for ${sum(g['cost'] for g in goes):.2f} in all")
    goes = [{k: round(v, 4) if isinstance(v, float) else v for k, v in g.items() if k != "session"} for g in goes]
    return {"one": {**{k: goes[0][k] for k in ("seconds", "cost", "tokens")}, "used": first},
            "kept": {**{k: round(sum(g[k] for g in goes), 4) for k in ("seconds", "cost", "tokens")}, "used": used, "odd": odd, "goes": goes}}, {"one": one, "kept": side.files()}


def match(out: Path, task: str, n: int, a, args, tools: Path, facts: dict) -> None:
    """Both sides build the same thing, one after the other. What's finished is kept, in case the rest is cut off."""
    name = f"{task}-{n}"
    half, record, sources = out / f"{name}.half", {"task": task, "n": n, **({"parts": args.tasks.split(",")} if args.together else {})}, {}
    what = [TASKS / p for p in record["parts"]] if args.together else TASKS / task
    if half.exists():
        record, sources = json.loads(half.read_text("utf-8")), unpack(half.with_suffix(".tar.xz"))
    for who_, play in ("team", lambda side: by_team(name, side, args)), ("one", lambda side: by_one(name, side, record["team"])):
        if who_ in record:
            continue
        if args.ends and time.monotonic() > args.ends:
            raise Later
        begun = datetime.now(timezone.utc).isoformat(timespec="seconds")
        base = Path(tempfile.mkdtemp(prefix=f"{name}-{who_}-", dir=args.folder)).resolve()
        side = None
        try:
            side = Side(base / "side", what, tools, a, args.hidden)
            found, files = play(side)
        finally:
            if side:
                side.close(args.keep)
            if not args.keep:
                shutil.rmtree(base, ignore_errors=True)
        record |= {**facts, "begun": record.get("begun", begun), **found}
        sources |= files
        with saving:
            pack(half.with_suffix(".tar.xz"), sources)
            write(half, record)
    record["score"] = {s: judge(record, sources[s]) for s in SIDES}
    with saving:
        write(out / f"{name}.json", record)
        half.unlink()
    say(f"{name}: " + ", ".join(f"{report.NAMES[s]} {told(record['score'][s])}" for s in SIDES))


def wait(stop: threading.Event, seconds: float) -> None:
    stop.wait(seconds)


def run(args) -> int:
    a, out = who(args.agent, args.effort), RESULTS / args.name
    if not a.resolve_cli():
        raise SystemExit(f"{a.cli[0]} isn't installed.")
    shut = cell.possible() and not args.open
    if not shut:
        print("The sides can't be shut off from each other here (that takes Linux, and root), so the matches run one after another, and it's up to the models not to look anywhere else.")
        args.at_once = 1
    out.mkdir(parents=True, exist_ok=True)
    if any(("parts" in r) != args.together or args.together and r["parts"] != args.tasks.split(",") for r in report.load(out)):
        raise SystemExit(f"{args.name} has matches of another kind already. Take another name for these.")
    args.folder = Path(args.folder or tempfile.mkdtemp(prefix="agentos-bench-")).resolve()
    args.folder.mkdir(parents=True, exist_ok=True)
    args.ends = time.monotonic() + 60 * args.minutes if args.minutes else 0
    args.hidden = [p.resolve() for p in (ROOT, suites.cache(), args.folder, *map(Path, args.hide)) if p.exists()] if shut else None
    have, chosen = tasks(), args.tasks.split(",")
    if unknown := [x for x in chosen if x not in have]:
        raise SystemExit(f"There is no task called {unknown[0]!r}. There are: {', '.join(have)}")
    for name in chosen:  # so that nothing has to be downloaded in the middle of it
        for part in ("standard", "cases"):
            if hasattr(have[name], part):
                getattr(have[name], part)()
    hidden.bare_python()
    tools = kit(Path(tempfile.mkdtemp(prefix="kit-", dir=args.folder)))
    git = lambda *argv: subprocess.run(["git", *argv], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    facts = {"agent": {"name": a.name, "model": a.model, "effort": a.effort, "cli": a.resolve_cli()}, "may_use": args.team or [a.name], "shut_off": shut, "at_once": args.at_once,
             "versions": {"agentos": __version__, "commit": git("rev-parse", "HEAD"), "changed": bool(git("status", "--porcelain", "--", "agentos", "benchmark", ":!benchmark/results")),
                          "cli": subprocess.run(system.resolve([a.resolve_cli(), "--version"]), stdin=subprocess.DEVNULL, capture_output=True, text=True).stdout.strip()[:60], "python": platform.python_version(), "system": platform.platform()}}
    todo = [(task, n) for n in range(1, args.times + 1) for task in ([WHOLE] if args.together else chosen) if not (out / f"{task}-{n}.json").exists()]
    say(f"{len(todo)} matches to go, {args.at_once} at once, with {a.model}{f' at {a.effort} effort' if a.effort else ''}")
    stop, late, why = threading.Event(), [], []

    def one(what) -> None:
        tries = 0
        while not stop.is_set():
            try:
                return match(out, *what, a, args, tools, facts)
            except Later:
                return late.append(what)
            except CutOff as e:
                say(f"{what[0]}-{what[1]} was cut off and doesn't count: {e}")
                with talking, (out / "cut-off.jsonl").open("a", encoding="utf-8", newline="\n") as f:
                    f.write(json.dumps({"task": what[0], "n": what[1], "when": datetime.now(timezone.utc).isoformat(timespec="seconds"), "why": e.kind}) + "\n")
                back = e.back or 0
                tries = 0 if back > PAUSE else tries + 1  # a limit that says when it's back isn't an outage
                if tries == 3 or back > LONGEST:
                    why.append("the same match was cut off three times" if tries else f"the limit is only back in {back / 3600:.0f} hours")
                    return stop.set()
                if args.ends and time.monotonic() + back > args.ends:
                    return late.append(what)
                if back:
                    say(f"{what[0]}-{what[1]} goes on in {back / 60:.0f} min, when the limit is back")
                wait(stop, back + PAUSE * tries)

    with ThreadPoolExecutor(args.at_once) as pool:
        [*pool.map(one, todo)]
    if why:
        print(f"Stopped, because {why[0]}. The same command goes on where this ended.")
    if late:
        print(f"Time's up, with {len(late)} still to do. The same command goes on where this ended.")
    return int(stop.is_set())


def regrade(args) -> int:
    """With nothing else going on, so this is what counts."""
    for path in sorted((RESULTS / args.name).glob("*.json")):
        record, sources = json.loads(path.read_text("utf-8")), unpack(path.with_suffix(".tar.xz"))
        before = {s: told(x) for s, x in record["score"].items()}
        record["score"] = {s: judge(record, sources[s]) for s in SIDES}
        now = {s: told(x) for s, x in record["score"].items()}
        say(path.stem, ", ".join(f"{report.NAMES[s]} {now[s]}" for s in SIDES), "" if now == before else "(it was different before)")
        with saving:
            write(path, record)
    return 0


def broken(task: Path, change: tuple, work: Path) -> Path:
    """The solution that's known to be right, with one mistake in it."""
    file, old, new, *_ = change
    shutil.copytree(task / "reference", work, ignore=shutil.ignore_patterns("__pycache__"))
    text = (work / file).read_text("utf-8")
    if old not in text:
        raise SystemExit(f"{task.name}: this isn't in {file}: {old}")
    (work / file).write_text(text.replace(old, new, 1), "utf-8")
    return work


def mistakes(names: list[str]) -> int:
    """Whether the hidden tests notice each of the single mistakes that are in mistakes.py."""
    missed = 0
    for path in [TASKS / n for n in names] if names else sorted(p.parent for p in TASKS.glob("*/mistakes.py")):
        with tempfile.TemporaryDirectory(prefix="broken-", ignore_cleanup_errors=True) as tmp, ThreadPoolExecutor(2) as pool:
            changes = hidden.load(path, "mistakes").CHANGES
            found = [*pool.map(lambda i: sum(map(bool, hidden.grade(path, broken(path, changes[i], Path(tmp) / str(i))).values())), range(len(changes)))]
        quiet = [c for c, n in zip(changes, found) if not n]
        print(f"{path.name:<10} {len(changes)} mistakes, {len(changes) - len(quiet)} noticed", *(f"\n    not noticed: {c[2].strip()[:100]!r}" + (f", because {c[3]}" if len(c) > 3 else "") for c in quiet), flush=True)
        missed += sum(len(c) < 4 for c in quiet)
    return int(bool(missed))


def stoppable() -> None:
    """If someone stops this, nothing it has started goes on, because that would only cost money."""
    def over(*_):
        saving.acquire(timeout=2)  # what's cut off now must not count
        for _, group in [*sides.RUNNING.values()]:
            group.ask()
        for pid in [*sides.RUNNING]:
            sides.end(pid)
        for p in [*hidden.RUNNING.values()]:
            hidden.stop(p)
        os.write(1, b"Stopped. The same command goes on where this ended.\n")
        os._exit(130)
    for s in (signal.SIGINT, signal.SIGTERM):
        signal.signal(s, over)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="do", required=True)
    sub.add_parser("tasks")
    sp = sub.add_parser("check", help="runs the hidden tests on the solutions that are known to be right")
    sp.add_argument("tasks", nargs="*")
    sp.add_argument("--python", help="one that has the libraries which the standards' solutions need")
    sub.add_parser("mistakes", help="puts single mistakes into those solutions, and says which ones the tests notice").add_argument("tasks", nargs="*")
    sp = sub.add_parser("run")
    sp.add_argument("name")
    sp.add_argument("--agent", required=True, help="who does the work on both sides: opus, sonnet, astra, or a model")
    sp.add_argument("--effort", default="", help="low to max")
    sp.add_argument("--team", type=lambda x: x.split(","), default=[], help="whom AgentOS may use, if that's not just the same one, e.g. opus,sonnet")
    sp.add_argument("--tasks", default=",".join(measured()))
    sp.add_argument("--together", action="store_true", help="all tasks at once, as one project with that many parts")
    sp.add_argument("--times", type=int, default=0, help="how often each task is built (3), or the project (5)")
    sp.add_argument("--at-once", type=int, default=2)
    sp.add_argument("--minutes", type=float, default=0, help="start nothing new after this long")
    sp.add_argument("--hide", action="append", default=[], help="another folder nobody may see. Can be repeated")
    sp.add_argument("--open", action="store_true", help="don't shut them off")
    sp.add_argument("--folder", help="where they work meanwhile")
    sp.add_argument("--keep", action="store_true", help="don't remove that afterwards")
    for name in ("grade", "report"):
        sub.add_parser(name).add_argument("name")
    args = p.parse_args(argv)
    if args.do == "tasks":
        for name, t in tasks().items():
            print(f"{name:<12} {len(t.cases()) if hasattr(t, 'cases') else len(hidden.tests_of(t)):>5} hidden tests  {t.ABOUT}{' (practice)' if getattr(t, 'PRACTICE', False) else ''}")
        return 0
    if args.do == "check":
        if args.python:
            hidden.bare_python = lambda: args.python
        bad = 0
        for name in args.tasks or tasks():
            found = hidden.grade(TASKS / name, TASKS / name / "reference")
            wrong = {k: v for k, v in found.items() if v}
            bad += len(wrong)
            print(f"{name:<12} {len(found) - len(wrong)} of {len(found)}", *(f"\n    {k}: {v[:150]}" for k, v in wrong.items()))
        return int(bool(bad))
    if args.do == "mistakes":
        return mistakes(args.tasks)
    if args.do == "run":
        args.times = args.times or (5 if args.together else 3)
        return run(args)
    if args.do == "grade":
        return regrade(args)
    report.save(RESULTS / args.name)
    print((RESULTS / args.name / "README.md").read_text("utf-8"))
    return 0


if __name__ == "__main__":
    stoppable()
    sys.exit(main())
