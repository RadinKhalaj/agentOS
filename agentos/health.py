"""How a project is doing: do its tests pass, are there known holes in what it uses, what is out of date, what do the tests miss.

`agentos health` looks at the last commit, in a copy, and uses no model. What it finds is kept in .agentos/health.json, so you can
see how things change. Every finished run adds to that by itself, from the checks it ran anyway.
"""
from __future__ import annotations

import json
import re
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import __version__, audit, system
from . import gitops as g
from .config import Config
from .sandbox import Sandbox, SandboxError

GOOD, WARN, BAD, UNKNOWN = "good", "warn", "bad", "unknown"
KEEP = 100
WORST = (BAD, WARN, GOOD, UNKNOWN)


def _file(root: Path) -> Path:
    return root / ".agentos" / "health.json"


def history(root: Path) -> list[dict]:
    """Oldest first."""
    try:
        found = json.loads(system.read(_file(root)))
        return [h for h in found if isinstance(h, dict) and isinstance(h.get("items"), list)]
    except (OSError, ValueError, TypeError):
        return []


def _keep(root: Path, entry: dict) -> None:
    path = _file(root)
    path.parent.mkdir(exist_ok=True)
    tmp = path.with_suffix(".tmp")
    system.write(tmp, json.dumps([*history(root), entry][-KEEP:]))
    system.swap_in(tmp, path)


def item(kind: str, title: str, state: str, says: str, detail: str = "", fix: str = "") -> dict:
    """`fix` is what an agent would be asked to do about it."""
    return {"id": kind, "title": title, "state": state, "says": says, "detail": detail[-3000:], "fix": fix}


def overall(entry: dict | None) -> str:
    states = {i["state"] for i in entry["items"]} if entry else set()
    return next((s for s in WORST if s in states), UNKNOWN)


def commands(root: Path, cfg: Config) -> dict[str, str]:
    """How to set up, test, lint and measure this project: from its config, else what the last run found out."""
    from .orchestrator import Store, runs_dir
    out = {k: cfg.project[k] for k in ("setup", "verify", "lint", "coverage")}
    for path in sorted(runs_dir(root).glob("*"), reverse=True):
        if all(out.values()):
            break
        try:
            s = Store.peek(path)
            plan = s["plan"] or {}
            tests = [t["tests"]["command"] for t in [*s["tasks"], s["integration"]] if t and t.get("tests") and t["tests"]["paths"] and t["status"] in ("done", "pending")]
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if not s.get("landed"):  # it may be about files that aren't in your branch
            continue
        out = {k: v or plan.get(k, "") for k, v in out.items()}
        if not out["verify"] and tests:  # there is no command for everything, but there are tests
            out["verify"] = " && ".join(dict.fromkeys(tests))
    return out


# ---- what is out of date -------------------------------------------------------------------------

def _wanted(root: Path, sha: str) -> dict[tuple[str, str], str]:
    """{(registry, name): the version in use} for what the project itself asks for, not what that needs in turn."""
    have, _ = audit.packages(root, sha)
    plain = lambda n: re.sub(r"[-_.]+", "-", n).lower()
    locked = {(e, plain(n) if e == "PyPI" else n): v for e, n, v in have}
    asked: set[tuple[str, str]] = set()
    for path in g.git(root, "ls-tree", "-r", "--name-only", "-z", sha).stdout.split("\0"):
        name = path.rsplit("/", 1)[-1]
        if "node_modules/" in path or name not in ("package.json", "pyproject.toml") and not re.fullmatch(r"requirements[\w.-]*\.txt", name):
            continue
        text = g.git(root, "show", f"{sha}:{path}").stdout
        try:
            if name == "package.json":
                d = json.loads(text)
                asked |= {("npm", n) for k in ("dependencies", "devDependencies") for n in d.get(k) or {}}
            else:
                lines = text.splitlines() if name.endswith(".txt") else (tomllib.loads(text).get("project") or {}).get("dependencies") or []
                asked |= {("PyPI", plain(m[0])) for line in lines if (m := re.match(r"[A-Za-z0-9][\w.-]*", line.strip()))}
        except (ValueError, AttributeError, TypeError):
            continue
    return {k: locked[k] for k in sorted(asked) if locked.get(k)}


def _newest(registry: str, name: str) -> str:
    url = f"https://registry.npmjs.org/{urllib.parse.quote(name, safe='@')}/latest" if registry == "npm" else f"https://pypi.org/pypi/{urllib.parse.quote(name)}/json"
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "agentos"}), timeout=20) as r:
        d = json.load(r)
    return str(d["version"] if registry == "npm" else d["info"]["version"])


def behind(root: Path, sha: str) -> tuple[list[dict], int, int]:
    """(those with a newer version, how many were looked up, how many couldn't be). `major` marks a step that may break things."""
    wanted = _wanted(root, sha)

    def look(key):
        try:
            return _newest(*key)
        except (OSError, ValueError, KeyError, TypeError):
            return ""
    with ThreadPoolExecutor(8) as pool:
        newest = dict(zip(wanted, pool.map(look, wanted)))
    out = []
    for (registry, name), have in wanted.items():
        new = newest[registry, name]
        if new and audit._order(new) > audit._order(have):
            first = lambda v: (audit._order(v)[0] or (0,))[0]
            out.append({"package": name, "has": have, "new": new, "major": first(new) > first(have)})
    return out, len(wanted), sum(not v for v in newest.values())


# ---- looking -------------------------------------------------------------------------------------

def _dependencies(root: Path, sha: str, cfg: Config) -> tuple[list[dict], int | None]:
    if cfg.checks["vulnerabilities"] == "off":
        return [], None
    try:
        r = audit.scan(root, sha)
    except audit.Unreachable as e:
        return [item("holes", "Known vulnerabilities", UNKNOWN, "couldn't be looked up", str(e))], None
    return _holes(r)


def _holes(r: dict) -> tuple[list[dict], int | None]:
    if not r["checked"]:
        return [], None
    found = r["found"]
    serious = [v for v in found if v["malware"] or v["level"] in ("high", "critical")]
    fixable = [v for v in found if v["fix"] or v["malware"]]
    says = f"{len(found)} in {r['checked']} dependencies" if found else f"none in {r['checked']} dependencies"
    return [item("holes", "Known vulnerabilities", BAD if serious else WARN if found else GOOD, says + (f", {len(serious)} serious" if serious else ""), "\n".join(map(audit.about, found[:30])),
                 "Move these dependencies to a version without the known hole, changing the code where that needs it:\n" + "\n".join(f"- {audit.about(v)}" for v in fixable[:30]) if fixable else "")], len(found)


async def check(root: Path, cfg: Config, log=lambda text: None) -> dict:
    """Look at the last commit. Nothing in the project changes."""
    import asyncio
    sha = g.out(root, "rev-parse", "HEAD")
    run, items, numbers = commands(root, cfg), [], {}
    wt = g.worktree_home(root, f"health-{sha[:8]}-{time.time_ns()}") / "main"
    box = Sandbox(cfg.sandbox, f"health-{sha[:8]}", lambda kind, text: log(text))
    g.add_excludes(root)
    try:
        wt.parent.mkdir(parents=True, exist_ok=True)
        g.add_copy(root, wt, sha)
        g.copy_files(root, wt, cfg.project["copy"])
        try:
            await box.ready()
            blocked = ""
        except SandboxError as e:
            blocked = str(e)
        ready = True
        if run["setup"] and not blocked and (run["verify"] or run["lint"] or run["coverage"]):
            log(f"setting up a copy: {run['setup']}")
            ready, tail = await box.run(run["setup"], wt, setup=True)
            if not ready:
                items.append(item("setup", "Setup", BAD, f"`{run['setup']}` fails", tail, f"`{run['setup']}` fails in a fresh checkout. Make it work.\n\n{tail[-1500:]}"))
        for kind, title, command in (("tests", "Tests", run["verify"]), ("lint", "Linters", run["lint"] if cfg.checks["lint"] != "off" else "")):
            if not command:
                if kind == "tests":
                    items.append(item(kind, title, UNKNOWN, "there is no known command for them", "Set `verify` in .agentos/config.toml, or let a run find out."))
            elif blocked or not ready:
                items.append(item(kind, title, UNKNOWN, "couldn't run", blocked or "setup fails"))
            else:
                log(f"running {command}")
                ok, tail = await box.run(command, wt)
                g.scrub(wt)
                items.append(item(kind, title, GOOD if ok else BAD if kind == "tests" else WARN, "pass" if ok else "fail" if kind == "tests" else "found something", "" if ok else tail,
                                  "" if ok else f"`{command}` fails. Find out why and fix the cause, not the check.\n\n{tail[-2000:]}"))
        if run["coverage"] and cfg.checks["coverage"] != "off" and not blocked and ready:
            log(f"running {run['coverage']}")
            before = audit.reports(wt)
            await box.run(run["coverage"], wt)
            if (total := audit.share(audit.read_coverage(wt, [f for f, at in audit.reports(wt).items() if before.get(f) != at]))) is not None:
                numbers["coverage"] = total
        log("looking up the dependencies")
        holes, n = await asyncio.to_thread(_dependencies, root, sha, cfg)
        items += holes
        if n is not None:
            numbers["holes"] = n
        if cfg.checks["outdated"] != "off":
            old, looked, missed = await asyncio.to_thread(behind, root, sha)
            if looked and missed == looked:
                items.append(item("outdated", "Out of date", UNKNOWN, "npm and PyPI couldn't be asked"))
            elif looked:
                major = [d for d in old if d["major"]]
                small = [d for d in old if not d["major"]]
                items.append(item("outdated", "Out of date", WARN if old else GOOD, f"{len(old)} of {looked} have a newer version" + (f", {len(major)} of them a new major one" if major else "") if old else f"all {looked} are the newest",
                                  "\n".join(f"{d['package']} {d['has']}, newest is {d['new']}" + (" (major)" if d["major"] else "") for d in old),
                                  "Update these dependencies, and check that everything still works:\n" + "\n".join(f"- {d['package']} {d['has']} to {d['new']}" for d in small) if small else ""))
                numbers["outdated"] = len(old)
    finally:
        box.drop(wt)
        g.remove_worktree(root, wt)
        import shutil
        shutil.rmtree(wt.parent, ignore_errors=True)
    return _finish(root, items, numbers, sha, "check")


def _finish(root: Path, items: list[dict], numbers: dict, sha: str, by: str) -> dict:
    if "coverage" in numbers:
        was = next((h["numbers"]["coverage"] for h in reversed(history(root)) if "coverage" in h.get("numbers", {})), None)
        fell = was is not None and numbers["coverage"] < was - 2
        items.append(item("coverage", "Covered by tests", WARN if fell else GOOD, f"{numbers['coverage']:g}% of the code" + (f", down from {was:g}%" if fell else ""), "",
                          f"The tests used to run {was:g}% of the code and now run {numbers['coverage']:g}%. Add tests for what they miss, starting with what matters most." if fell else ""))
    tracked = g.git(root, "ls-files", "-z").stdout.split("\0")
    leaked = [f for f in tracked if re.fullmatch(r"\.env(\.(local|production|development))?|id_(rsa|ed25519)", f.rsplit("/", 1)[-1])]
    if leaked:
        items.append(item("secrets", "Secrets in git", BAD, f"{', '.join(leaked[:5])} {'is' if len(leaked) == 1 else 'are'} committed",
                          "Whoever can read the repository can read these, also in its history. Change the keys that are in them.",
                          f"Take {', '.join(leaked)} out of git, add {'it' if len(leaked) == 1 else 'them'} to .gitignore and leave an example without real values. Don't touch the history. Say in your summary that the keys have to be changed."))
    if not any(re.fullmatch(r"readme(\.\w+)?", f, re.I) for f in tracked) and len(tracked) > 3:
        items.append(item("readme", "Readme", WARN, "there is none", "", "Write a short README: what this is, how to install it, how to run it and how to test it. Check every command in it."))
    entry = {"t": time.time(), "sha": sha, "by": by, "items": items, "numbers": numbers, "version": __version__}
    _keep(root, entry)
    return entry


def from_run(root: Path, s: dict) -> dict | None:
    """What a finished run found out anyway. Only if it is in your branch now: this is about your project."""
    if not s.get("landed") or g.out(root, "rev-parse", "HEAD") != s.get("approved_sha"):
        return None
    items, numbers = [], {}
    ran = [c for c in s["checks"] if c["sha"] == s["approved_sha"] and c["what"] in ("combined", "tests", "lint")]
    if tests := [c for c in ran if c["what"] != "lint"]:
        last = {c["command"]: c for c in tests}.values()
        bad = [c["command"] for c in last if not c["ok"]]
        items.append(item("tests", "Tests", BAD if bad else GOOD, "fail" if bad else "pass", "\n".join(bad)))
    if lint := next((c for c in reversed(ran) if c["what"] == "lint"), None):
        items.append(item("lint", "Linters", GOOD if lint["ok"] else WARN, "pass" if lint["ok"] else "found something", "", "" if lint["ok"] else f"`{lint['command']}` finds something. Fix it."))
    if s.get("audit"):
        holes, n = _holes(s["audit"])
        items += holes
        if n is not None:
            numbers["holes"] = n
    if s.get("coverage"):
        numbers["coverage"] = s["coverage"]["total"]
    return _finish(root, items, numbers, s["approved_sha"], "run") if items else None


def todo(entry: dict) -> list[dict]:
    """What an agent could do something about, worst first."""
    return sorted((i for i in entry["items"] if i["fix"] and i["state"] in (BAD, WARN)), key=lambda i: WORST.index(i["state"]))


def goal(entry: dict) -> str:
    """What to ask a team for, to put right what was found."""
    parts = "\n\n".join(f"## {i['title']}: {i['says']}\n{i['fix']}" for i in todo(entry))
    return ("Maintenance: put right what the last check of this project found.\n\n" + parts +
            "\n\nKeep every change as small as it can be, change nothing else, and keep how the project behaves. If something can't be put right without a decision by the user, leave it and say so in your summary.")
