"""Command line entry point."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import shutil
import signal
import sys
import tempfile
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

from . import __version__, config
from . import gitops as g
from .adapters import Turn, run_agent
from .orchestrator import DROPPED, Orchestrator, Store, latest_run, new_state, runs_dir
from .server import Dashboard

COLORS = {"dim": "2", "bold": "1", "red": "31", "green": "32", "yellow": "33", "blue": "34", "magenta": "35", "cyan": "36"}


def paint(text: str, *names: str) -> str:
    if not sys.stdout.isatty() or os.environ.get("NO_COLOR"):
        return text
    return "".join(f"\x1b[{COLORS[n]}m" for n in names) + text + "\x1b[0m"


def plain(text: str) -> str:
    """Agent output is untrusted: drop escape sequences before they reach the terminal."""
    return re.sub(r"\x1b\[[0-9;?]*[ -/]*[@-~]|[\x00-\x08\x0b-\x1f\x7f]", "", text)


class Fail(Exception):
    pass


def repo() -> Path:
    root = g.find_root(Path.cwd())
    if not root:
        raise Fail("not inside a git repository. Run `git init` first.")
    return root


def minutes(text: str) -> float:
    m = re.fullmatch(r"(?:(\d+(?:\.\d+)?)h)?(?:(\d+)m?)?", text.strip().lower())
    if not text.strip() or not m or not any(m.groups()):
        raise argparse.ArgumentTypeError("use something like 90m, 3h or 2h30m")
    value = float(m[1] or 0) * 60 + float(m[2] or 0)
    if value <= 0:
        raise argparse.ArgumentTypeError("must be more than zero")
    return value


# ---- live run ------------------------------------------------------------------------------------

STYLE = {"step": ("blue",), "done": ("green",), "revise": ("yellow",), "warn": ("yellow",), "error": ("red",),
         "review": ("magenta",), "verify": ("cyan",), "result": ("bold",), "chat": ("cyan",), "plan": ("bold",)}


def print_event(ev: dict, verbose: bool) -> None:
    if ev["kind"] in ("text", "tool") and not verbose:
        return
    text = plain(ev["text"])
    if ev["kind"] not in ("result", "plan", "chat", "error"):
        text = text if len(text) < 600 else text[:600] + "…"
    who = "/".join(filter(None, [ev["task"], ev["agent"]]))
    stamp = time.strftime("%H:%M:%S", time.localtime(ev["t"]))
    print(paint(stamp, "dim"), (paint(who, "bold") + " " if who else "") + paint(text, *STYLE.get(ev["kind"], ("dim",))),
          flush=True)


def print_plan(s: dict) -> None:
    plan = s["plan"]
    print()
    for t in s["tasks"]:
        after = f"  after {', '.join(t['depends_on'])}" if t["depends_on"] else ""
        print(f"  {paint(t['agent'].ljust(8), 'cyan')} {paint(t['id'], 'bold')}  {plain(t['title'])}{paint(after, 'dim')}")
        if t["verify"]:
            print(paint(f"           check: {plain(t['verify'])}", "dim"))
    for key in ("setup", "verify"):
        if plan[key]:
            print(paint(f"  project {key}: {plain(plan[key])}", "dim"))
    print("\nEnter " + paint("y", "bold") + " to start, " + paint("n", "bold") +
          " to quit, or say what to change. The check commands above run on this machine.\n", flush=True)


async def drive(root: Path, cfg: config.Config, store: Store, args) -> int:
    loop = asyncio.get_running_loop()
    s = store.state

    def on_event(ev):
        print_event(ev, args.verbose)
        if ev["kind"] == "plan" and not args.yes:
            print_plan(s)

    orch = Orchestrator(root, cfg, store, on_event, auto_approve=args.yes)
    dash = Dashboard(store, cfg.run["port"], lambda kind, text: loop.call_soon_threadsafe(orch.submit, kind, text))
    live = root / ".agentos" / "live.json"
    dash.publish(live)
    print(f"Dashboard: {paint(dash.url, 'bold')}")
    if not args.no_open and sys.stdout.isatty():
        webbrowser.open(dash.url)

    def on_stdin():
        line = sys.stdin.readline()
        if not line:
            loop.remove_reader(sys.stdin)
            return
        line = line.strip()
        if s["status"] == "approval" and line.lower() in ("y", "yes"):
            orch.submit("approve")
        elif s["status"] == "approval" and line.lower() in ("n", "no", "q", "quit"):
            orch.submit("stop")
        elif line and line.lower() not in ("y", "yes"):  # a "y" typed ahead isn't a message
            orch.submit("message", line)

    if sys.stdin.isatty():
        loop.add_reader(sys.stdin, on_stdin)
    if s["status"] == "approval" and not args.yes:  # resumed before it was approved
        print_plan(s)

    job = asyncio.create_task(orch.execute())
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, job.cancel)
    try:
        await job
    except asyncio.CancelledError:
        print("\nStopped. Continue with `agentos resume`.")
    finally:
        live.unlink(missing_ok=True)
        await asyncio.sleep(1.5)  # one last poll, so the dashboard shows how it ended
        dash.close()
    summary(s, orch)
    return 0 if s["status"] == "done" else 1


def summary(s: dict, orch: Orchestrator | None = None) -> None:
    n = sum(t["status"] == "done" for t in s["tasks"])
    print(f"\n{paint(s['status'], 'bold')}: {n}/{len(s['tasks'])} tasks merged, {spend(s)}")
    for t in s["tasks"]:
        if t["status"] not in ("done", "pending"):
            print(f"  {t['status']} {t['id']}: {plain(t['error'])[:300]}" +
                  (f" (work kept on {t['kept_branch']})" if t["kept_branch"] else ""))
    if s["landed"]:
        print(s["landed"])
    elif s["status"] in ("done", "partial"):
        where = f"\nTry it in {orch.integ_wt}, then" if orch else "\nTo"
        print(f"Not in your branch yet.{where} merge it with `agentos land`.")


def spend(s: dict) -> str:
    """Only some CLIs report dollars, so never present the figure as the whole bill."""
    return f"{s['tokens']:,} tokens reported, ${s['cost']:.2f} of it priced by the CLIs"


def ensure_idle(root: Path) -> None:
    live = live_info(root)
    if live:
        raise Fail(f"a run is already active in this repo (pid {live['pid']}). Use `agentos say` or `agentos stop`.")


def live_info(root: Path) -> dict | None:
    try:
        info = json.loads((root / ".agentos" / "live.json").read_text())
        os.kill(info["pid"], 0)
        return info
    except (OSError, ValueError, KeyError):
        return None


def cmd_run(args) -> int:
    goal = " ".join(args.goal).strip()
    if args.file:
        try:
            goal = f"{goal}\n\n{Path(args.file).read_text()}".strip()
        except OSError as e:
            raise Fail(f"can't read {args.file}: {e.strerror}") from None
    if not goal:
        raise Fail('say what to build: agentos run "a habit tracker with streaks", or agentos run -f BRIEF.md')
    if not args.yes and not sys.stdin.isatty():
        print("No terminal to ask for approval on: approve in the dashboard, or pass --yes.")
    root = repo()
    ensure_idle(root)
    cfg = config.load(root)
    print(f"Commits will be by {paint(g.identity(root), 'bold')}")
    if not g.branch_name(root):
        raise Fail("HEAD is detached. Check out a branch first, so there is somewhere to land the work.")
    g.add_excludes(root, cfg.project["copy"])
    if g.ensure_commit(root):
        print("Empty repository: created an initial commit to branch from.")
    if g.out(root, "status", "--porcelain", "--ignore-submodules"):
        print(paint("You have uncommitted changes. Agents start from the last commit and won't see them.", "yellow"))
    state = new_state(root, goal, args.time)
    return asyncio.run(drive(root, cfg, Store(runs_dir(root) / state["id"], state), args))


def pick_run(root: Path, run_id: str | None) -> Path:
    path = runs_dir(root) / run_id if run_id else latest_run(root)
    if not path or not (path / "state.json").exists():
        raise Fail("no such run" if run_id else "no runs yet in this repo")
    return path


def cmd_resume(args) -> int:
    root = repo()
    ensure_idle(root)
    g.identity(root)
    store = Store.open(pick_run(root, args.id))
    s = store.state
    if s["landed"]:
        raise Fail("that run has already landed. Start a new one with `agentos run`.")
    if args.time:
        s["deadline"] = time.time() + args.time * 60
    elif s["deadline"] and s["deadline"] < time.time():
        raise Fail("that run's time is up. Give it more with `agentos resume --time 1h`.")
    for t in s["tasks"]:  # give everything unfinished another go
        if t["status"] != "done" and t["error"] != DROPPED:
            t.update(status="pending", tried=[], revisions=0, conflicts=0, kept_branch="")
    s["status"] = "running" if s["approved"] else "approval" if s["tasks"] else "planning"
    s.update(ended=None, error="")
    return asyncio.run(drive(root, config.load(root), store, args))


def cmd_land(args) -> int:
    root = repo()
    ensure_idle(root)
    g.identity(root)
    store = Store.open(pick_run(root, args.id))
    if store.state["landed"]:
        raise Fail("that run has already landed")
    if not any(t["status"] == "done" for t in store.state["tasks"]):
        raise Fail("that run has no merged tasks to land")
    print(Orchestrator(root, config.load(root), store).land())
    return 0


def cmd_status(args) -> int:
    s = json.loads((pick_run(repo(), args.id) / "state.json").read_text())
    print(f"run {s['id']}: {paint(s['status'], 'bold')}  {s['goal'].splitlines()[0][:80]}")
    for t in s["tasks"]:
        print(f"  {t['status'].ljust(10)} {t['agent'].ljust(8)} {t['id']}  {paint(plain(t['error'])[:120], 'yellow')}")
    print(spend(s))
    return 0


def cmd_ui(args) -> int:
    root = repo()
    if live_info(root):
        raise Fail("a run is active: use the dashboard link it printed")
    dash = Dashboard(Store.open(pick_run(root, args.id)), config.load(root).run["port"])
    print(f"Dashboard (read-only): {dash.url}\nCtrl-C to close.")
    webbrowser.open(dash.url)
    try:
        signal.pause()
    except KeyboardInterrupt:
        pass
    return 0


def cmd_send(kind: str, text: str = "") -> int:
    info = live_info(repo())
    if not info:
        raise Fail("no active run in this repo")
    req = urllib.request.Request(f"{info['base']}/api/{kind}", json.dumps({"text": text}).encode(),
                                 {"X-Token": info["token"], "Content-Type": "application/json"})
    try:
        # Straight to localhost, whatever HTTP_PROXY says.
        urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=5).close()
    except urllib.error.URLError as e:
        raise Fail(f"could not reach the run: {e}") from None
    print("sent")
    return 0


def cmd_clean(args) -> int:
    root = repo()
    ensure_idle(root)
    home = g.worktree_home(root, "x").parent
    branches = g.out(root, "for-each-ref", "--format=%(refname:short)", "refs/heads/agentos/").splitlines()
    trees = sorted(p for p in home.glob("*/*") if p.is_dir())
    if not branches and not trees:
        print("nothing to clean")
        return 0
    print("This deletes agent branches and worktrees, including any work that hasn't landed:")
    for item in [*branches, *map(str, trees)]:
        print(f"  {item}")
    if not args.yes and input("Delete them? [y/N] ").strip().lower() != "y":
        return 1
    for tree in trees:
        g.remove_worktree(root, tree)
    for b in branches:
        g.delete_branch(root, b)
    shutil.rmtree(home, ignore_errors=True)
    return 0


# ---- setup ---------------------------------------------------------------------------------------

def cmd_init(args) -> int:
    root = repo()
    path = root / ".agentos" / "config.toml"
    if path.exists():
        print(f"kept    {path}")
    else:
        path.parent.mkdir(exist_ok=True)
        path.write_text(config.TEMPLATE)
        print(f"created {path} (local to this clone, never committed)")
    g.add_excludes(root, config.load(root).project["copy"])
    print(f"commit-msg hook that drops AI co-author lines: {g.install_hook(root)}")
    print(f"commits will be by {g.identity(root)}\n")
    args.ping = False
    return cmd_doctor(args)


def cmd_doctor(args) -> int:
    root = g.find_root(Path.cwd())
    cfg = config.load(root)
    if root:
        try:
            print(f"git identity: {g.identity(root)}")
        except g.GitError as e:
            print(paint(f"git identity: {e}", "red"))
    ready = cfg.installed()

    async def ping(agent):
        with tempfile.TemporaryDirectory() as tmp:
            g.git(Path(tmp), "init", "-q")
            return await run_agent(agent, Turn("Reply with the single word: ready", Path(tmp), readonly=True,
                                               timeout=120), lambda *a: None)

    async def ping_all():
        return dict(zip(ready, await asyncio.gather(*map(ping, ready.values()))))

    if args.ping:
        print("asking each agent for a one-word reply...")
    results = asyncio.run(ping_all()) if args.ping else {}
    bad = 0
    for name, a in cfg.agents.items():
        role = " (orchestrator)" if name == cfg.orchestrator["agent"] else ""
        label = f"{name.ljust(8)} {a.model.ljust(20)} "
        if not a.enabled:
            print(label + paint("off", "dim") + role)
        elif name not in ready:
            print(label + paint(f"not installed: {' or '.join(a.cli)}", "yellow") + role)
        elif name in results and not results[name].ok:
            bad += 1
            print(label + paint(f"{a.resolve_cli()}: {plain(results[name].error)[:300]}", "red") + role)
        else:
            print(label + paint(f"{a.resolve_cli()}: {'working' if results else 'installed'}", "green") + role)
    if not results:
        print("\nInstalled doesn't mean logged in: `agentos doctor --ping` sends each agent a tiny real request.")
    return 1 if bad or not ready else 0


def main() -> None:
    p = argparse.ArgumentParser(prog="agentos", description="One orchestrator model running a team of coding agents.")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="cmd", required=True, metavar="command")

    def running(sp):
        sp.add_argument("-t", "--time", type=minutes, help="time budget, e.g. 90m or 3h; wraps up when it runs out")
        sp.add_argument("-y", "--yes", action="store_true", help="start without asking you to approve the plan")
        sp.add_argument("-v", "--verbose", action="store_true", help="print everything the agents say and do")
        sp.add_argument("--no-open", action="store_true", help="don't open the dashboard in a browser")

    sp = sub.add_parser("run", help="plan and build something")
    sp.add_argument("goal", nargs="*", help="what to build")
    sp.add_argument("-f", "--file", help="read the goal from a file, such as the hackathon brief")
    running(sp)
    sp = sub.add_parser("resume", help="continue a stopped, failed or partial run")
    sp.add_argument("id", nargs="?")
    running(sp)
    sp = sub.add_parser("say", help="message the orchestrator of the active run")
    sp.add_argument("text", nargs="+")
    sub.add_parser("stop", help="stop the active run (it can be resumed)")
    for name, text in (("land", "merge a run's finished work into your branch"),
                       ("status", "show how a run is going"), ("ui", "reopen the dashboard of a past run")):
        sub.add_parser(name, help=text).add_argument("id", nargs="?")
    sub.add_parser("init", help="write a config and the commit hook for this repo")
    sp = sub.add_parser("doctor", help="check which agents are available")
    sp.add_argument("--ping", action="store_true", help="send each agent a tiny request to prove it works")
    sp = sub.add_parser("clean", help="delete leftover agent branches and worktrees")
    sp.add_argument("-y", "--yes", action="store_true")

    args = p.parse_args()
    commands = {"run": cmd_run, "resume": cmd_resume, "land": cmd_land, "status": cmd_status, "ui": cmd_ui,
                "init": cmd_init, "doctor": cmd_doctor, "clean": cmd_clean,
                "say": lambda a: cmd_send("message", " ".join(a.text)), "stop": lambda a: cmd_send("stop")}
    try:
        sys.exit(commands[args.cmd](args))
    except (Fail, g.GitError, config.ConfigError) as e:
        sys.exit(f"agentos: {e}")
    except KeyboardInterrupt:
        sys.exit(130)
