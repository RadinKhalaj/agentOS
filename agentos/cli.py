"""Command line entry point."""

from __future__ import annotations

import argparse
import asyncio
import copy
import getpass
import builtins
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path
from types import SimpleNamespace

from . import __version__, app, booth, coach, config, files, film, hackathon, health, keys, mainline, maintain, notices, packs, pilot, pulls, qr, rehearse, simulate, slides, viewer
from . import gitops as g
from . import system
from .adapters import Turn, run_agent
from .panes import NAMES as MULTIPLEXERS, Panes, PanesError
from .gate import check_commit, pushed
from .lend import Lender, Link, Refused
from .mainline import OUT, editions
from .memory import Memory, Record
from .hiring import requests
from .leads import AUTO, MOST, NOBODY, active, arrange, called, choose, everyone, find_lead, head, linked, listed, on_model, own_effort, runs_at
from .orchestrator import LEAD, YOU, Orchestrator, Store, edit_team, go_on, latest_run, new_state, point_at, ready_to_resume, runs_dir, start_race, talked, unfinished
from .pins import choice, counted, mixed
from .prompts import span
from .race import MOST as ENTRIES
from .server import Dashboard
from .talks import OPEN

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


def how_many(text: str) -> int:
    """Orchestrators. 0 = the first one decides."""
    if text.strip().lower() == "auto":
        return 0
    if text.isdigit() and 1 <= int(text) <= MOST:
        return int(text)
    raise argparse.ArgumentTypeError(f"say 1 to {MOST}, or auto")


def how_hard(text: str) -> str:
    """An effort. Empty = as usual for the model."""
    if (effort := config.heard(text)) is None:
        raise argparse.ArgumentTypeError(f"say {config.either([*config.EFFORTS, config.USUAL[0]])}")
    return effort


# ---- live run ------------------------------------------------------------------------------------

STYLE = {"step": ("blue",), "done": ("green",), "revise": ("yellow",), "warn": ("yellow",), "error": ("red",),
         "review": ("magenta",), "verify": ("cyan",), "result": ("bold",), "chat": ("cyan",), "plan": ("bold",), "test": ("cyan",), "audit": ("cyan",),
         "ask": ("yellow", "bold"), "rollback": ("yellow",)}


def print(*args, **kw) -> None:
    """The built-in, except that a terminal closed under us isn't an error: there is still cleaning up to do."""
    try:
        builtins.print(*args, **kw)
    except OSError:
        pass


def print_message(ev: dict) -> None:
    stamp = time.strftime("%H:%M:%S", time.localtime(ev["t"]))
    print(paint(stamp, "dim"), paint(f"{plain(ev.get('by') or ev['sender'])} to {', '.join(ev['to'])}:", "bold"), plain(ev["text"]), flush=True)


def print_event(ev: dict, verbose: bool, here: bool = False) -> None:
    """`here` is the terminal of the run, where a question can be answered."""
    if ev["kind"] in ("text", "tool", "out") and not verbose:
        return
    if ev["kind"] == "msg":
        if verbose or ev["talk"] or "you" in ev["to"]:  # briefs and handoffs are long; what agents say to each other always shows
            print_message(ev)
        return
    text = plain(ev["text"])
    if ev["kind"] == "chat" and ev.get("by"):  # a teammate, not whoever is at this terminal
        text = plain(ev["by"]) + text.removeprefix("you")
    if ev["kind"] not in ("result", "plan", "chat", "error"):
        text = text if len(text) < 600 else text[:600] + "…"
    if ev["kind"] == "ask" and here:
        text += how_to_answer(ev)
    who = "/".join(filter(None, [ev["task"], ev["agent"]]))
    stamp = time.strftime("%H:%M:%S", time.localtime(ev["t"]))
    print(paint(stamp, "dim"), (paint(who, "bold") + " " if who else "") + paint(text, *STYLE.get(ev["kind"], ("dim",))),
          flush=True)


def how_to_answer(ev: dict) -> str:
    """To a question in the run's terminal. About another agent there's only so much time, and with --yes none."""
    if "now" in ev:
        return ". If you're quicker, your yes or no counts."
    if "pick" in ev:
        late = f" If you don't within {span(ev['pick'])}, the orchestrator does." if ev["pick"] else ""
        return ". Try them in the window. To take one, type its number, and what to change if you like: 2: a darker header. Or none, and what you miss: none: too crowded." + late
    if "wait" not in ev:
        return " Type yes or no, or see the changes in the window."
    if ev["wait"] == 0:
        return ""
    late = f" If you don't within {span(ev['wait'])}, the {ev['then']} decides." if ev["wait"] else ""
    return ("" if ev["text"].endswith((".", "!", "?")) else ".") + " Type yes or no." + late


def questions(s: dict, line: str) -> list[dict]:
    """The open questions that a line in the run's terminal answers: "yes" could mean each of them, "yes ID" that one."""
    said, _, which = line.lower().partition(" ")
    return [a for a in s.get("asks") or () if a.get("kind") != mainline.ASK and which.strip() in ("", about(a).lower())] if said in ("y", "yes", "n", "no") else []


def picked(s: dict, line: str) -> dict | str | None:
    """What a line in the run's terminal says about versions to pick from: "2", "2: a darker header", "none" or "none: too crowded". Words if that can't be done, and None if it says nothing about them."""
    m = re.fullmatch(r"(\d|none)\s*(?::\s*(.+))?", line.strip(), re.I | re.S)
    groups = {}
    for t in s["tasks"]:
        if choice(t) and t["status"] in OPEN:
            groups.setdefault(t["way"]["group"], []).append(t)
    if not m or not groups:
        return None
    if len(groups) > 1:
        return "There are several things to pick from right now, so please do that in the window."
    (group, rows), text = next(iter(groups.items())), (m[2] or "").strip()
    if m[1].lower() == "none":
        return {"group": group, "ok": False, "text": text}
    t = next((t for t in rows if t["way"]["n"] == int(m[1])), None)
    if not t or not (t["way"]["ready"] or t.get("race")):
        return f"Number {m[1]} {'is not ready yet' if t else 'is not one of them'}."
    return {"group": group, "ok": True, "pick": t["id"], "text": text}


def about(ask: dict) -> str:
    return ask.get("member") or ask["task"]


def which_one(s: dict, asks: list[dict]) -> str:
    """Nobody should say yes to something else than they mean."""
    rows = []
    for a in asks:
        x = next(x for x in (s["team"] if "member" in a else s["tasks"]) if x["id"] == about(a))
        rows.append(f"  {paint(about(a).ljust(18), 'bold')} " + plain(f"add the {x['role']} that the {called(s, a['boss'])} asks for?" if "member" in a else f"merge {x['title']}?"))
    return f"There are {len(asks)} open questions. Say which one you mean, like this: yes {about(asks[0])}\n" + "\n".join(rows)


def orchestrators(s: dict) -> list[tuple[str, str, str, str]]:
    """Of a run: the id, name, model and part of each. The part only where the name doesn't say it, which is for a lead orchestrator with agents.
    With the model comes how hard it thinks, unless that's as usual."""
    own = lambda i: i == head(s) and any(i in (m.get("leads") or ()) for m in s["team"] if not m.get("gone"))
    rows = [(LEAD, s.get("lead") or {}, s["orchestrator"]), *((x["id"], x, x["on"] or x["agent"]) for x in active(s.get("leads")))]
    return [(i, name[:1].upper() + name[1:], on_model(s, x, on or "?"), x.get("area", "") if own(i) else "") for i, x, on in rows for name in [called(s, i)]]


def print_plan(s: dict) -> None:
    plan = s["plan"]
    if several := len(everyone(s)) > 1:
        print("\nOrchestrators" + (":" if head(s) else ", as equals:"))
        for i, name, on, area in orchestrators(s):
            print(f"  {paint(i.ljust(14), 'yellow')} {plain(name)}{paint(f' on {on}' + (f', {area}' if area else ''), 'dim')}")
    print(f"\nTeam, designed by {paint(s['orchestrator'], 'bold')}:")
    for m in s["team"]:
        if m.get("gone"):
            continue
        under = f", led by the {listed(called(s, i) for i in m.get('leads') or [LEAD])}" if several else ""
        print(f"  {paint(m['id'].ljust(14), 'cyan')} {plain(m['role'])} {paint('on ' + on_model(s, m, m['agent']) + plain(under), 'dim')}")
    print("\nTasks:")
    for t in s["tasks"]:
        after = f"  after {', '.join(t['depends_on'])}" if t["depends_on"] else ""
        print(f"  {paint(t['owner'].ljust(14), 'cyan')} {paint(t['id'], 'bold')}  {plain(t['title'])}{paint(after, 'dim')}")
        if t["verify"]:
            print(paint(f"                 check: {plain(t['verify'])}", "dim"))
    for talk in plan.get("talks", []):
        print(f"  {paint('first', 'bold')}  {', '.join(talk['members'])} talk about: {plain(talk['topic'])}")
    for key in ("setup", "start", "verify"):
        if plan.get(key):
            print(paint(f"  project {key}: {plain(plan[key])}", "dim"))
    print("\nEnter " + paint("y", "bold") + " to start, " + paint("n", "bold") +
          " to quit, or say what to change. The commands above run on this machine.\n", flush=True)


def read_lines(loop, on_line) -> None:
    """Feed typed lines to the event loop. Reads the descriptor directly, because a thread blocked
    inside sys.stdin would crash the interpreter on exit."""
    pending, encoding = b"", sys.stdin.encoding or "utf-8"
    try:
        while data := os.read(sys.stdin.fileno(), 4096):
            *lines, pending = (pending + data).split(b"\n")
            for line in lines:
                loop.call_soon_threadsafe(on_line, line.decode(encoding, "replace"))
    except (OSError, RuntimeError):  # terminal gone, or the loop has finished
        pass


def on_stop(loop, stop) -> None:
    """Call stop(signal) from the event loop on Ctrl-C, or when the terminal is closed."""
    for sig in system.stop_signals():
        if system.WINDOWS:
            signal.signal(sig, lambda n, _: loop.call_soon_threadsafe(stop, n))
        else:
            loop.add_signal_handler(sig, stop, sig)


def host_name(root: Path) -> str:
    return g.git(root, "config", "user.name", check=False).stdout.strip()[:40]


def project(root: Path) -> dict:
    return {"repo": g.remote_repo(root), "branch": g.branch_name(root)}


def show_share(got: dict) -> None:
    if got["error"]:
        print(paint(f"Not shared: {got['error']}", "yellow"))
    elif got["mode"] == "off":
        print("Sharing has ended. The links no longer work.")
    elif got.get("soon"):  # one that has been running since before an update doesn't say it
        print("Your links are on their way. Cloudflare is making their address known, which takes seconds, or when it's busy 2 to 20 minutes.\n"
              "They come here as soon as they work. On the same Wi-Fi there is no wait: agentos share wifi", flush=True)
    else:
        print(f"Teammates can take part:  {paint(got['team'], 'bold')}\n"
              f"Or only watch:            {got['watch']}\n"
              "Whoever has the first link can direct agents on this computer, so send it only to your team.\n"
              f"To work with their own agents and accounts, they run:  agentos join \"{got['team']}\"", flush=True)
        if got["fingerprint"]:
            print("Browsers warn about the certificate, because this computer made it itself. That's expected: choose to continue.\n"
                  f"To be sure it's this computer, compare the certificate's SHA-256: {got['fingerprint']}")


def share_from_the_start(share, mode: str) -> None:
    share.ready = show_share
    show_share(share.start(mode))


async def window(root: Path, cfg: config.Config, args, before: Store | None = None, goal: str = "", says: str = "The last run here was cut off. Picking it up where it was") -> int:
    """A window where you tell the orchestrator what to build, and then what's next, run after run. It starts with the run `before` if there is one to
    go on with, or with the `goal` if one was given in the terminal, where more can be said too then."""
    loop, inbox, me = asyncio.get_running_loop(), asyncio.Queue(), asyncio.current_task()
    if not cfg.installed():
        raise Fail(nobody(cfg))
    crew = who_leads(cfg, args)  # stays from one run to the next
    last = before or last_run(root)  # what is said next goes on from there
    typed = SimpleNamespace(to=lambda line: None) if stays(args) and (goal or before) else None
    if typed:
        threading.Thread(target=read_lines, args=(loop, lambda line: typed.to(line)), daemon=True).start()
    idle = {"id": "", "status": "idle", "goal": "", "created": time.time(), "deadline": None, "ended": None, "team": [],
            "tasks": [], "plan": None, "orchestrator": first(cfg), "integration": None, "cost": 0, "tokens": 0,
            "agents": {}, "chat": [], "result": "", "landed": "", "error": "", "base_branch": g.branch_name(root)}
    shown = last if last and "lines" in last.state and not goal else SimpleNamespace(events=[], snapshot=json.dumps(idle))
    dash = Dashboard(shown, cfg.run["port"], host=host_name(root), again=root / ".agentos" / "live.json")
    dash.project = project(root)
    dash.at(root)
    dash.changed = lambda: loop.call_soon_threadsafe(inbox.put_nowait, ("reload", "", ""))
    connect_machines(dash, cfg, args)
    code = said = None
    try:
        if before:
            print(f"{says}: {dash.url}")
            if not args.no_open:
                webbrowser.open(dash.url)
            code = await drive(root, cfg, before, args, dash, typed)
            if args.quit:
                return code
        while True:
            on_stop(loop, lambda _: me.cancel())
            dash.config = lambda: copy.deepcopy(cfg)
            crew["lead"] = cfg.orchestrator
            lobby = dash.lobby = {**choices(cfg), "crew": crew, "repo": root.name, "team": [], "size": args.agents, "templates": templates(), "simulated": args.simulated, "built": booth.built(root, "HEAD")}
            if args.team:
                start_with(args.team, cfg, lobby)
                args.team = ""
            dash.send = lambda kind, text, by="": loop.call_soon_threadsafe(inbox.put_nowait, (kind, text, by))
            if getattr(args, "auto", False):
                args.auto = False
                dash.booth.pilot.start()
            if typed:
                typed.to = lambda line: line.strip().lower() not in ("", "y", "yes", "n", "no") and inbox.put_nowait(("message", line.strip(), ""))
            if code is None:  # only now is it ready to take a click
                code = 0
                print(f"Dashboard: {paint(dash.url, 'bold')}" if goal else f"Open {paint(dash.url, 'bold')} and tell the orchestrator what to build. Ctrl-C to quit.")
                if args.share:
                    await asyncio.to_thread(share_from_the_start, dash.share, args.share)
                if not args.no_open:
                    webbrowser.open(dash.url)
            else:
                print(f"Say what's next{', here or' if typed else ''} in the window, and it goes on from here. Ctrl-C to quit.")

            def heard():  # `agentos only` or `agentos effort`, in another terminal
                knew = cfg.only_at, cfg.efforts_at
                if (config.remembered(cfg, root).only_at, cfg.efforts_at) != knew:
                    limited(cfg, lobby)
                remind(root, dash.store, said)
                while dash.booth.pilot.news:
                    announce(dash.store, "Autopilot", f"Autopilot: {dash.booth.pilot.news.pop(0)}")
            said = hackathon.passed(hackathon.event(root)) if said is None else said
            while True:
                kind, text, by = await coming(inbox, heard) if not goal else ("race", args.entry, "") if getattr(args, "entry", "") else ("message", goal, "")
                goal = args.entry = ""
                if kind in ("message", "pin", "race"):
                    heard()
                    break
                if kind == "lead" and text in lobby["leaders"]:
                    cfg.use(text)
                    cfg.orchestrator["agent"] = text
                    lobby.update(choices(cfg))
                elif kind == "only":
                    try:
                        config.allow(root, cfg, [cfg.find(n) for n in json.loads(text)])
                        args.only = ""  # what they say now counts
                        limited(cfg, lobby)
                    except (config.ConfigError, ValueError, TypeError, AttributeError) as err:
                        print(paint(f"Which agents may be used stays as it was: {err}", "yellow"))
                elif kind == "effort":
                    try:
                        config.set_efforts(root, cfg, cfg.heed(json.loads(text)))
                        args.effort = ""
                        lobby.update(choices(cfg))
                    except (config.ConfigError, ValueError, TypeError, AttributeError) as err:
                        print(paint(f"How hard they think stays as it was: {err}", "yellow"))
                elif kind == "template":
                    try:
                        start_with(text, cfg, lobby)
                    except (packs.PackError, ValueError) as err:
                        print(paint(f"The team wasn't changed: {err}", "yellow"))
                elif kind == "reload" and not args.simulated:  # packs were added or removed
                    try:
                        new = load_config(root, args)
                    except (config.ConfigError, Fail) as err:
                        print(paint(f"Your settings can't be used: {err}", "red"))
                        continue
                    if (lead := cfg.orchestrator["agent"]) == "auto" or lead in {**new.agents, **new.extra}:
                        new.use(lead)
                        new.orchestrator.update(cfg.orchestrator)
                    cfg = new
                    crew["lead"] = cfg.orchestrator
                    lobby.update(choices(cfg), templates=templates())
                elif kind == "reload":
                    lobby["templates"] = templates()
                elif kind == "size" and text.isdigit():
                    lobby["size"] = min(int(text), 20)
                elif kind == "team":
                    try:
                        e = json.loads(text)
                        if e.get("op") in ("many", "head", "set", "line") or e.get("kind") == LEAD or e.get("id") in everyone(crew):
                            arrange(crew, lobby["team"], e, lobby["models"])
                            for x in (cfg.orchestrator, *crew["leads"]):
                                for n in (x["agent"], *x.get("only", ())):
                                    cfg.use(n)
                            lobby.update(choices(cfg))
                        elif e.get("op") == "remove":
                            lobby["team"] = [m for m in lobby["team"] if m["id"] != e.get("id")]
                        else:
                            edit_team(lobby["team"], e, allowed(cfg), crew["leads"])
                    except (ValueError, AttributeError, TypeError, KeyError, IndexError) as err:
                        print(paint(f"The team wasn't changed: {err}", "yellow"))
            dash.send = None  # until the run is ready to listen
            ensure_idle(root)
            state = fresh(root, text if kind == "message" else "", args, lobby)
            state["by"] = by  # whose idea it was, if a teammate wrote it
            if kind == "pin":
                point_at(root, state, text, cfg, by)
            if kind == "race":
                start_race(root, state, text, cfg)
            if last:
                go_on(state, stands(last))
            now = Store(runs_dir(root) / state["id"], state)
            code = await drive(root, cfg, now, args, dash, typed)
            if last and state["status"] == "answered":
                dash.store = last = only_asked(root, last, now)
            else:
                last = now
            said = state.get("marks")
            cfg.orchestrator.update({k: v for k, v in state.get("lead", {}).items() if k in ("effort", "effort_by", "instructions") or k == "agent" and v})  # it stays as they left it
            if args.quit:
                return code
    except asyncio.CancelledError:
        return code or 0
    finally:
        dash.close()


def stays(args) -> bool:
    """Whether someone sits at this terminal who can say what's next when a run is over."""
    return not args.yes and bool(sys.stdin) and sys.stdin.isatty() and sys.stdout.isatty()


def stands(last: Store) -> dict:
    """How a run is now. It can have landed since, from another terminal."""
    try:
        return {**last.state, **Store.peek(last.path)}
    except (OSError, ValueError):
        return last.state


def last_run(root: Path) -> Store | None:
    """The last run here that is over, for whoever goes on from it."""
    for path in sorted((p for p in runs_dir(root).glob("*") if (p / "state.json").exists()), reverse=True)[:20]:
        try:
            s = Store.peek(path)
            if s.get("ended") and "team" in s and s["status"] != "answered" and s.get("kind") != "maintenance":
                store = Store(path, s)
                store.close()
                return store
        except (OSError, ValueError, TypeError):
            continue
    return None


def only_asked(root: Path, last: Store, now: Store) -> Store:
    """They only asked something, so that belongs to the conversation of the run before, and isn't a run of its own."""
    store, s = Store.open(last.path), now.state
    text, names = files.split(s["goal"])
    chat = [{"t": s["created"], "who": YOU, "text": text, "by": s.get("by", ""), **({"files": names} if names else {})}, *s["chat"]]
    store.state["chat"] += chat
    for c in chat:
        store.event("chat", f"{c['who']}: {c['text']}", by=c["by"], boss=LEAD, **({"files": c["files"]} if c.get("files") else {}))
    for k in ("cost", "tokens"):
        store.state[k] += s[k]
    store.save()
    store.close()
    Memory(root).more(store.state["id"], talked(store.state))
    shutil.rmtree(now.path, ignore_errors=True)
    return store


def announce(store, title: str, text: str) -> None:
    """Between two runs it's the window that says something."""
    store.events.append({"n": len(store.events), "t": round(time.time(), 1), "kind": "step", "task": "", "agent": "", "text": text, "lead": False, "tell": (notices.NEEDS, title)})
    print(paint(text, "yellow"))


def remind(root: Path, store, said: list) -> None:
    """When to freeze the code, and when to hand it in."""
    if m := hackathon.news(hackathon.event(root), said):
        announce(store, m["title"], f"{m['title']}. {m['text']}")


async def coming(inbox: asyncio.Queue, meanwhile, every: float = 1.5):
    """The next thing someone does in the window. Has a look at something else until then."""
    job = asyncio.ensure_future(inbox.get())
    try:
        while not (await asyncio.wait({job}, timeout=every))[0]:
            meanwhile()
        return job.result()
    finally:
        job.cancel()


def limited(cfg: config.Config, lobby: dict) -> None:
    """Which agents may be used has changed, so whoever is on another one gets one of these."""
    for m in lobby["team"]:
        if not cfg.allows(m["agent"]):
            m["agent"] = cfg.closest(m["agent"], cfg.staff() or cfg.run["only"])
    lobby.update(choices(cfg))


def nobody(cfg: config.Config) -> str:
    """Why there is no agent to work with."""
    if cfg.installed():
        return f"none of the agents you allow ({', '.join(cfg.run['only'])}) is installed here. Allow others with `agentos only all`"
    return "no agent CLI found. Install at least one, then check with `agentos doctor`"


def first(cfg: config.Config) -> str:
    """Who leads, as far as we know before a run. If nobody here may, a teammate's agent can still turn up."""
    return next(iter(cfg.leaders()), "")


def allowed(cfg: config.Config) -> dict[str, str]:
    """What a member can run on."""
    return {n: m for n, m in cfg.choices().items() if cfg.allows(n)}


def choices(cfg: config.Config) -> dict:
    """What can be picked in the window before a run. Anyone can be put in charge, also if the limit is for the rest."""
    have = cfg.choices()
    return {"leaders": [*dict.fromkeys([*cfg.leaders(), *cfg.installed(), *cfg.extra])], "lead": first(cfg), "leader": cfg.orchestrator, "models": have, "race": {"many": versions(cfg), "on": mixed(cfg.staff(), cfg.staff(), ENTRIES)},
            "extra": [*cfg.extra], "only": cfg.run["only"], "efforts": cfg.efforts, "thinks": {n: {"usual": a.effort, "levels": a.levels()} for n, a in {**cfg.agents, **cfg.extra}.items() if n in have}}


def templates() -> list[dict]:
    """Teams to start with."""
    return [{"id": i, "name": p["name"], "about": p.get("about", ""), "size": len(p["team"])} for i, p in packs.mine().items() if p.get("team")]


def start_with(name: str, cfg: config.Config, lobby: dict) -> None:
    """Put a saved team together on the models there are here. No name takes everyone off again."""
    p = packs.find(name) if name else {}
    lobby["team"] = []
    crew = lobby["crew"]
    was = lobby.setdefault("was", copy.deepcopy({"lead": {k: cfg.orchestrator.get(k, "") for k in ("effort", "effort_by", "instructions", "area")}, **{k: crew[k] for k in ("leads", "head", "many", "lines")}}))
    cfg.orchestrator.update(was["lead"])
    crew.update({k: copy.deepcopy(was[k]) for k in ("leads", "head", "many", "lines")})
    if not p:
        return
    if p.get("leads"):
        crew.update(leads=[], head=AUTO, many=0, lines=[])
        for e in packs.leads(p, cfg):
            arrange(crew, [], e, cfg.choices())
    for e in packs.staff(p, cfg):
        edit_team(lobby["team"], e, allowed(cfg), crew["leads"])
    for x in (*crew["leads"], *lobby["team"]):
        x.pop("effort_by", None)  # like in a plan: what you said about a model counts more
    cfg.orchestrator.update({k: v for k, v in p.get("lead", {}).items() if v}, **({"effort_by": ""} if p.get("lead", {}).get("effort") else {}))


def connect_machines(dash: Dashboard, cfg: config.Config, args) -> None:
    if not args.simulated:
        dash.reach([*cfg.run["machines"], *(args.on or [])], lambda text: print(paint(text, "blue"), flush=True))


async def drive(root: Path, cfg: config.Config, store: Store, args, dash: Dashboard | None = None, typed=None) -> int:
    loop = asyncio.get_running_loop()
    s = store.state

    panes = None
    if args.panes or cfg.run["panes"]:
        try:
            panes = Panes("auto", root, s["id"])
        except PanesError as e:
            if args.panes:
                raise Fail(str(e)) from None

    def on_event(ev):
        nonlocal panes
        print_event(ev, args.verbose, here=True)
        crew = [m for m in s["team"] if not m.get("gone")]
        if panes and s["status"] == "running" and {m["id"] for m in crew} - {*panes.open}:
            try:
                first = not panes.open
                panes.sync(crew)
                if first:
                    print(f"A pane per agent: {paint(panes.hint, 'bold')}")
            except PanesError as e:
                print(paint(f"No more panes, but the run goes on: {plain(str(e))}", "yellow"))
                panes = None
        if ev["kind"] == "plan" and not args.yes or ev["kind"] == "team" and s["status"] == "approval":
            print_plan(s)

    orch = Orchestrator(root, cfg, store, on_event, auto_approve=args.yes, helpers=dash and dash.helpers)
    own_window = dash is None
    live = root / ".agentos" / "live.json"

    def send(kind, text, by=""):
        loop.call_soon_threadsafe(orch.submit, kind, text, by)
    if own_window:
        dash = Dashboard(store, cfg.run["port"], send, host=host_name(root), again=live)
        orch.helpers = dash.helpers
        dash.project = project(root)
        dash.at(root)
        connect_machines(dash, cfg, args)
    else:
        dash.store, dash.send, dash.lobby = store, send, None

    def settings() -> config.Config:
        """As they are at this moment of the run, for what else models are asked meanwhile."""
        now = copy.deepcopy(cfg)
        now.limit(s["only"])
        now.think(s["efforts"], afresh=True)
        if lead := s["lead"]["agent"]:
            now.use(lead)
            now.orchestrator["agent"] = lead
        return now
    dash.config = settings
    dash.publish(live)
    if own_window:
        print(f"Dashboard: {paint(dash.url, 'bold')}")
        if args.share:
            await asyncio.to_thread(share_from_the_start, dash.share, args.share)
    if own_window and not args.no_open and sys.stdout.isatty():
        webbrowser.open(dash.url)

    def on_line(line: str):
        line = line.strip()
        if s["status"] == "approval" and line.lower() in ("y", "yes"):
            orch.submit("approve")
        elif s["status"] == "approval" and line.lower() in ("n", "no", "q", "quit"):
            orch.submit("stop")
        elif those := questions(s, line):
            if len(those) > 1:
                print(which_one(s, those), flush=True)
            else:
                orch.submit("answer", json.dumps({"id": those[0]["id"], "ok": line.lower()[0] == "y"}))
        elif one := picked(s, line):
            print(one, flush=True) if isinstance(one, str) else orch.submit("answer", json.dumps(one))
        elif line and line.lower() not in ("y", "yes"):  # a "y" typed ahead isn't a message
            orch.submit("message", line)

    if typed:
        typed.to = on_line
    elif own_window and sys.stdin and sys.stdin.isatty():
        threading.Thread(target=read_lines, args=(loop, on_line), daemon=True).start()
    if s["status"] == "approval" and not args.yes:  # resumed before it was approved
        print_plan(s)

    async def keep_going():
        """If something breaks inside AgentOS itself, start again from the last saved state."""
        nonlocal orch
        for again in (True, True, False):
            try:
                return await orch.execute()
            except Exception as e:
                on_event(store.event("error", f"something broke inside AgentOS: {type(e).__name__}: {e}"
                                     + (". Going on from the last saved state" if again else ""), trace=traceback.format_exc()[-3000:]))
                if not again:
                    s.update(status="failed", error=f"AgentOS kept breaking: {e}")
                    store.save()
                    return
                ready_to_resume(s)
                orch = Orchestrator(root, cfg, store, on_event, auto_approve=args.yes, helpers=dash.helpers)

    job = asyncio.create_task(keep_going())

    def stop(sig):
        args.quit = sig != signal.SIGINT  # the terminal is gone, so don't wait for another goal
        job.cancel()
    on_stop(loop, stop)
    try:
        await job
    except asyncio.CancelledError:
        print("\nStopped. Continue with `agentos resume`.")
    finally:
        live.unlink(missing_ok=True)
        if own_window:
            await asyncio.sleep(1.5)  # one last poll, so the dashboard shows how it ended
            dash.close()
        store.close()
    if s["status"] != "answered":
        summary(s, orch)
    return 0 if s["status"] in ("done", "answered") else 1


def summary(s: dict, orch: Orchestrator | None = None) -> None:
    mine = counted(s["tasks"])
    print(f"\n{paint(s['status'], 'bold')}: {sum(map(mainline.there, mine))}/{len(mine)} tasks merged, {spend(s)}")
    for t in s["tasks"]:
        if t["status"] not in ("done", "pending") and not t.get("aside"):
            print(f"  {t['status']} {t['id']}: {plain(t['error'])[:300]}" + (f" (work kept on {t['kept_branch']})" if t["kept_branch"] else "") +
                  (". It's in the product, but was never approved" if mainline.there(t) else ""))
    if s.get("pull"):
        print(f"Pull request: {s['pull']['url']}")
    if s["landed"]:
        print(s["landed"])
    elif s.get("kind") == "maintenance" and s["status"] == "done":
        print("It waits for you on a branch of its own. Bring it into yours with `agentos maintain --accept`, or drop it with `--decline`.")
    elif s["status"] in ("done", "partial"):
        tried = orch and orch.home / "_check"
        where = f"\nTry it in {tried if tried.exists() else orch.integ_wt}, then" if orch else "\nTo"
        print(f"Not in your branch yet.{where} merge it with `agentos land`.")
        have = [c for c in editions(s.get("commits", [])) if not c["undone"]]
        if s["status"] == "partial" and have and not have[-1]["good"] and (good := next((c for c in reversed(have[:-1]) if c["good"]), None)):
            print(f"The last version whose checks passed is {good['sha'][:7]} ({plain(good['title'])}). Go back to it with `agentos rollback {good['sha'][:7]}`.")


def spend(s: dict) -> str:
    """Only some CLIs report dollars, so never present the figure as the whole bill."""
    return f"{s['tokens']:,} tokens reported, ${s['cost']:.2f} of it priced by the CLIs"


def load_config(root: Path, args) -> config.Config:
    args.simulated = simulate.is_one(root)  # then only pretend agents, ever
    if args.simulated:
        cfg = config.remembered(simulate.settings(), root)
    else:
        cfg = config.load(root)
        cfg.discover()
    if getattr(args, "only", ""):
        cfg.limit(cfg.named(args.only), time.time())
    elif gone := cfg.limit(cfg.run["only"], cfg.only_at):
        print(paint(f"You allow {', '.join(gone)}, but there is no such agent here{' any more' if cfg.only_at else ''}. See `agentos only`.", "yellow"))
    if getattr(args, "effort", ""):
        cfg.think(cfg.tuning(args.effort), time.time())
    o = cfg.orchestrator
    if args.orchestrator:
        names = [cfg.find(n) for n in args.orchestrator.split(",") if n.strip()]
        for name in names:
            cfg.use(name)
            if name not in cfg.installed():
                raise Fail(f"{name} can't orchestrate: {' or '.join(cfg.agents[name].cli)} isn't installed, or it's switched off")
        if len(names) > 1 and not hasattr(args, "orchestrators"):
            raise Fail("one orchestrator does this. Name just one")
        o.update(agent=names[0], others=names[1:], lead=o["lead"] if o["lead"] in (AUTO, NOBODY, *names) else AUTO)
    return cfg


def who_leads(cfg: config.Config, args) -> dict:
    """Who orchestrates: what the settings say, and what the command line says instead."""
    o, many = cfg.orchestrator, args.orchestrators
    try:
        if many and len(o["others"]) >= many:
            if args.orchestrator and "," in args.orchestrator:
                raise ValueError(f"you named {len(o['others']) + 1} orchestrators, but asked for {many}")
            o["others"] = o["others"][:many - 1]
        c = choose({**o, "count": o["count"] if many is None else many, "lead": AUTO if args.lead else o["lead"]}, cfg.choices())
        c["lead"] = o
        if many == 0:
            c["many"] = 0
        if args.lead in (AUTO, NOBODY):
            c["head"] = args.lead
        elif args.lead:
            names = [o["agent"], *(x["agent"] for x in c["leads"])]
            c["head"] = find_lead(c, args.lead) or everyone(c)[names.index(cfg.find(args.lead))]
    except ValueError as e:
        raise Fail(str(e) if "is not in list" not in str(e) else f"{args.lead} isn't one of the orchestrators. Name them with -o, the first one first") from None
    return c


def hooks(root: Path, cfg: config.Config, quiet=False) -> None:
    for name, what in (("commit-msg", "drops AI co-author lines"), ("pre-push", "blocks pushes the orchestrator hasn't approved")):
        if name == "pre-push" and not cfg.run["check_pushes"]:
            continue
        result = g.install_hook(root, name)
        if not quiet or result != "installed":
            print(f"{name} hook ({what}): {result}")
            if name == "pre-push" and result != "installed":
                print(paint("  Pushes are NOT checked. Add this line to your own pre-push hook: agentos pre-push", "yellow"))


def ensure_idle(root: Path) -> None:
    live = live_info(root)
    if live:
        raise Fail(f"a run is already active in this repo (pid {live['pid']}). Use `agentos say` or `agentos stop`.")


def ask(info: dict, path: str, body: dict | None = None, timeout: float = 5) -> dict:
    """Call the dashboard of the active run. Raises OSError if it isn't there."""
    req = urllib.request.Request(info["base"] + path, None if body is None else json.dumps(body).encode(),
                                 {"X-Token": info["token"], "Content-Type": "application/json"})
    # Straight to localhost, whatever HTTP_PROXY says.
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=timeout) as r:
        return json.loads(r.read())


def live_info(root: Path) -> dict | None:
    """The active run in this repo, if there is one. Its dashboard answering is the proof: a process id
    can be reused, and on Windows even probing one can kill it."""
    try:
        info = json.loads(system.read(root / ".agentos" / "live.json"))
        ask(info, "/api/state?since=999999999")
        return info
    except (OSError, ValueError, KeyError):
        return None


def cmd_run(args) -> int:
    goal = " ".join(args.goal).strip()
    others = []
    for name in args.file or []:
        try:
            goal = (goal + "\n\n" + Path(name).read_text(encoding="utf-8-sig")).strip()
        except OSError as e:
            raise Fail(f"can't read {name}: {e.strerror}") from None
        except UnicodeDecodeError:  # a PDF or a picture: the agents open it themselves
            others.append(name)
    if goal and not args.yes and getattr(args, "race", None) is None and not sys.stdin.isatty():
        print("No terminal to ask for approval on: approve in the dashboard, or pass --yes.")
    root = repo()
    ensure_idle(root)
    goal = attached(root, goal, others, "Build what the attached files describe.")
    args.quit = False
    cfg = load_config(root, args)
    goal = entry(cfg, args, goal)
    print(f"Commits will be by {paint(g.identity(root), 'bold')}")
    if not g.branch_name(root):
        raise Fail("HEAD is detached. Check out a branch first, so there is somewhere to land the work.")
    g.add_excludes(root, cfg.project["copy"])
    hooks(root, cfg, quiet=True)
    if g.ensure_commit(root):
        print("Empty repository: created an initial commit to branch from.")
    if g.out(root, "status", "--porcelain", "--ignore-submodules"):
        print(paint("You have uncommitted changes. Agents start from the last commit and won't see them.", "yellow"))
    if not args.simulated:
        app.remember(root)
    before = None if args.fresh else cut_off(root)
    if not goal:
        return asyncio.run(window(root, cfg, args, before))
    if before:
        before.close()
        print(paint("The last run here was cut off. To go on with it, stop this one and use `agentos` without a goal.", "yellow"))
    if not cfg.staff():
        raise Fail(nobody(cfg))
    if stays(args):
        return asyncio.run(window(root, cfg, args, goal=goal))
    state = fresh(root, goal, args, before_run(cfg, args))
    if args.entry:
        start_race(root, state, args.entry, cfg)
    return asyncio.run(drive(root, cfg, Store(runs_dir(root) / state["id"], state), args))


def entry(cfg: config.Config, args, goal: str) -> str:
    """What --race asks for is in `args.entry` from now on. Returns the goal, together with what followed --race but belongs to it."""
    race, words = racers(cfg, getattr(args, "race", None))
    goal = f"{words}\n\n{goal}".strip()
    if race and not goal:
        raise Fail(f'say what to build, e.g. agentos {args.cmd} "a map of free study rooms" --race. Or open the window without a goal, and press Race there')
    args.entry = json.dumps({"text": goal, **race}) if race else ""
    return goal


def racers(cfg: config.Config, said: str | None) -> tuple[dict | None, str]:
    """Who builds a whole first version each, from what follows --race: how many, or on which models. Anything else belongs to the goal, and comes back as it is."""
    if said is None:
        return None, ""
    n, on, words = int(said) if said.isdecimal() else 0, [], ""
    if said and not said.isdecimal():
        try:
            on = [cfg.find(x) for x in said.split(",") if x.strip()]
        except config.ConfigError:
            if "," in said and " " not in said:
                raise
            words = said
    if max(n, len(on)) > ENTRIES or said.isdecimal() and not n:
        raise Fail(f"there can be 1 to {ENTRIES} versions at the same time")
    return {"many": n or len(on) or versions(cfg), "on": on}, words


def versions(cfg: config.Config) -> int:
    """How many build a first version if nobody says: one from each vendor there is, because each has a plan of its own that pays for it. But two, else there is nothing to choose from."""
    vendors = {a.resolve_cli() for a in cfg.staff().values()}
    return ENTRIES if vendors == {"simulate"} else min(max(2, len(vendors)), ENTRIES)  # pretending costs nothing


def before_run(cfg: config.Config, args) -> dict:
    """What a run without the window starts with: who orchestrates, and the team if they named one."""
    lobby = {"team": [], "size": args.agents, "crew": who_leads(cfg, args)}
    if args.team:
        start_with(args.team, cfg, lobby)
    return lobby


def begin(root: Path, goal: str, time_: float | None, lobby: dict) -> dict:
    c = copy.deepcopy(lobby["crew"])
    return new_state(root, goal, time_, lobby["team"], lobby["size"], c["leads"], c["many"], c["head"], c["lines"])


def fresh(root: Path, goal: str, args, lobby: dict) -> dict:
    """The state of a run that starts now. If the project is for a hackathon and nobody set a time, it has until the code is frozen."""
    left = None if args.time else hackathon.budget(root)
    state = begin(root, goal, args.time or left, lobby)
    state["simulated"] = args.simulated
    if left:
        state["until"] = "event"
        print(f"This run has until {hackathon.at(state['deadline'])}, because of the hackathon. For less, use --time.")
    return state


def attached(root: Path, text: str, names, *alone) -> str:
    """The text, with files from this computer attached to it."""
    try:
        return files.attach(text, [files.take(root / files.PLACE, Path(n)) for n in names or []], *alone)
    except files.Refused as e:
        raise Fail(str(e)) from None
    except OSError as e:
        raise Fail(f"can't attach {e.filename}: {e.strerror}") from None


def cut_off(root: Path) -> Store | None:
    """The last run, if it was cut off by a crash or a power cut rather than stopped. Ready to go on."""
    try:
        path = latest_run(root)
        s = Store.peek(path) if path else {}
    except (OSError, ValueError):
        return None
    if not unfinished(s) or "team" not in s or s.get("kind") == "maintenance":  # that one starts over when it's time again
        return None
    ready_to_resume(s)
    return Store(path, s)


def pick_run(root: Path, run_id: str | None) -> Path:
    path = runs_dir(root) / run_id if run_id else latest_run(root)
    if not path or not (path / "state.json").exists():
        raise Fail("no such run" if run_id else "no runs yet in this repo")
    return path


def cmd_resume(args) -> int:
    root = repo()
    ensure_idle(root)
    g.identity(root)
    args.quit = False
    store = Store.open(pick_run(root, args.id))
    s = store.state
    if "team" not in s:
        raise Fail("that run is from an older version of AgentOS. Start a new one with `agentos run`.")
    if s["landed"]:
        raise Fail("that run has already landed. Start a new one with `agentos run`.")
    if args.time:
        s["deadline"] = time.time() + args.time * 60
        s["until"] = ""
    elif s.get("until") == "event" and (left := hackathon.budget(root)):
        s["deadline"] = time.time() + left * 60
    elif s["deadline"] and s["deadline"] < time.time():
        raise Fail("that run's time is up. Give it more with `agentos resume --time 1h`.")
    if args.orchestrators is not None or args.lead or "," in (args.orchestrator or ""):
        raise Fail("resume first, and then change who orchestrates: `agentos team add orchestrator`, or in the window")
    if args.orchestrator and "lead" in s:
        s["lead"]["agent"] = ""  # what they ask for now wins over what they chose during the run
    ready_to_resume(s)
    cfg = load_config(root, args)
    if s.get("kind") == "maintenance":
        cfg.run["land"] = "manual"
    elif stays(args):
        return asyncio.run(window(root, cfg, args, store, says="Going on"))
    return asyncio.run(drive(root, cfg, store, args))


def cmd_land(args) -> int:
    root = repo()
    ensure_idle(root)
    g.identity(root)
    store = Store.open(pick_run(root, args.id))
    if store.state["landed"]:
        raise Fail("that run has already landed")
    if not any(map(mainline.there, store.state["tasks"])):
        raise Fail("that run has no merged tasks to land")
    print(Orchestrator(root, config.load(root), store).land())
    if store.state["status"] != "done":
        never = [plain(t["title"]) for t in store.state["tasks"] if mainline.there(t) and t["status"] != "done"]
        print("The orchestrator didn't approve this run as a whole, so it will be checked again when you push." + (f" Never approved: {', '.join(never)}." if never else ""))
    return 0


def check_all(root: Path, cfg: config.Config, targets: list[tuple[str, str]], verbose=False) -> int:
    for sha, label in targets:
        if g.unchecked_base(root, sha) is None:
            continue
        print(f"The orchestrator is checking {sha[:7]} before it goes to {label}. This can take a few minutes.", flush=True)
        ok, why = asyncio.run(check_commit(root, cfg, sha, label, lambda ev: print_event(ev, verbose)))
        if not ok:
            print(paint(f"\nNot approved: {plain(why)}", "red"))
            return 1
        print(paint(f"{sha[:7]} approved", "green"))
    return 0


def cmd_check(args) -> int:
    root = repo()
    cfg = load_config(root, args)
    sha = g.git(root, "rev-parse", "--verify", "-q", f"{args.ref}^{{commit}}", check=False).stdout.strip()
    if not sha:
        raise Fail(f"no commit called {args.ref}")
    if g.unchecked_base(root, sha) is None:
        print("nothing to check: it's already approved, or already on the remote")
        return 0
    return check_all(root, cfg, [(sha, g.branch_name(root) or args.ref)], args.verbose)


def cmd_pre_push(args) -> int:
    """Called by the git hook, with the refs being pushed on stdin."""
    lines = sys.stdin.read().splitlines()
    for var in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_PREFIX"):
        os.environ.pop(var, None)  # set by git for hooks; they would redirect our work in other worktrees
    root = repo()
    cfg = config.load(root)
    if not cfg.run["check_pushes"]:
        return 0
    code = check_all(root, cfg, pushed(lines))
    if code:
        print("Nothing was pushed. Fix it and push again.")
    return code


def cmd_status(args) -> int:
    s = Store.peek(pick_run(repo(), args.id))
    print(f"run {s['id']}: {paint(s['status'], 'bold')}  {s['goal'].splitlines()[0][:80]}")
    for t in s["tasks"]:
        print(f"  {t['status'].ljust(10)} {t.get('owner', t['agent']).ljust(14)} {t['id']}{' (merged)' if mainline.there(t) and t['status'] != 'done' else ''}  {paint(plain(t['error'])[:120], 'yellow')}")
    print(spend(s))
    print_requests(s)
    return 0


def print_requests(s: dict) -> None:
    """The agents that orchestrators ask for, and how to answer. Nobody can once the run is over."""
    if s.get("ended") or not (open_ := requests(s)):
        return
    print("\nAsked for, and waiting for a yes or no:")
    for a in open_:
        m = next(m for m in s["team"] if m["id"] == a["member"])
        late = f". The {called(s, a['turn'])} is deciding now" if a["turn"] else f". The {called(s, a['then'])} decides at {time.strftime('%H:%M:%S', time.localtime(a['until']))} if nobody has by then" if a["until"] else ""
        print(f"{paint(m['id'].ljust(18), 'yellow')} {plain(m['role'])} {paint('on ' + m['agent'] + ', for the ' + plain(called(s, a['boss'])), 'dim')}  {plain(a['why'])}{paint(late, 'dim')}")
    print("Answer with `agentos team approve ID` or `agentos team decline ID`. You can add a few words to either.")


def cmd_checks(args) -> int:
    s = Store.peek(pick_run(repo(), args.id))
    for c in s.get("checks", []):
        mark = paint("passed", "green") if c["ok"] else paint("FAILED", "red")
        print(f"{time.strftime('%H:%M:%S', time.localtime(c['t']))}  {mark}  {c['sha'][:10]}{'+' if c['loose'] else ' '} {(c['task'] or c['what']).ljust(16)} {plain(c['command'])[:120]}")
    for t in s["tasks"]:
        if t.get("sha") and t["status"] != "done":
            print(f"{t['id']} was merged as {t['sha'][:10]}, {'but it was never approved' if s.get('ended') else 'and is not approved yet'}")
        elif t.get("sha"):
            print(f"{t['id']} was merged as {t['sha'][:10]}" + (", with exactly the files its tests ran on" if t.get("exact") else ", together with others' work: see the combined checks" if t["tests"] and t["tests"]["paths"] else ", with nothing in it to test"))
    if s.get("approved_sha"):
        print(f"approved as a whole: {s['approved_sha'][:10]}")
    return 0


def cmd_graph(args) -> int:
    """The project's versions, newest first, like `git log --graph`: what was merged, on top of what, and how it did."""
    s = Store.peek(pick_run(repo(), args.id))
    title = {t["id"]: t["title"] for t in s["tasks"]}
    needs = {t["id"]: [title.get(d, d) for d in t["depends_on"]] for t in s["tasks"]}
    if s["landed"]:
        print(f"{paint('●', 'green')}  {s['base_branch']}: {s['landed']}")
    for t in s["tasks"]:
        if mainline.there(t) and t["status"] in ("testing", "reviewing"):  # all of it is in already, and its version says so
            continue
        if t["status"] not in ("done", "cancelled", "blocked", "failed", "pending") or t["status"] == "pending" and t["started"]:
            print(f"│ {paint('○', 'yellow')} {plain(t['title'])}  {paint('being improved' if mainline.there(t) else t['status'], 'yellow')}")
    commits = editions(s.get("commits", []))
    for c in reversed(commits):
        state, color = (("undone", "dim") if c["undone"] else ("all checks passed", "green") if c["whole"] else ("its checks passed", "green") if c["good"]
                        else ("it was never approved", "dim") if c.get("what") == OUT else ("not approved" if s.get("ended") else "still being tested", "yellow") if c.get("open")
                        else ("corrected later", "dim") if c.get("mended") else ("not checked by itself", "dim") if c["good"] is None else ("the project's check doesn't pass here", "yellow"))
        after = f"  builds on {plain(', '.join(needs[c['task']]))}" if needs.get(c["task"]) else ""
        print(f"{paint('○' if c['undone'] else '●', color)}  {plain(c['title'])}  {paint(c['sha'][:7], 'cyan')}  {paint(state, color)}{paint(after, 'dim')}")
    print(f"●  {s['base_branch']}  {paint((s.get('base_sha') or '')[:7], 'cyan')}  {paint('where this run started', 'dim')}")
    if len([c for c in commits if not c["undone"]]) > 1 and not s["landed"]:
        print(paint("Go back to one of them with `agentos rollback COMMIT`", "dim"))
    return 0


def cmd_rollback(args) -> int:
    root = repo()
    if info := live_info(root):
        have = [c for c in Store.peek(latest_run(root)).get("commits", []) if not c["undone"]]
        if args.commit and not any(c["sha"].startswith(args.commit.lower()) for c in have):
            raise Fail(f"no version called {args.commit}. See `agentos graph`")
        ask(info, "/api/rollback", {"text": args.commit})
        print("sent. The orchestrator plans again what the goal still needs")
        return 0
    store = Store.open(pick_run(root, args.id))
    s = store.state
    if s["landed"]:
        raise Fail(f"that run has already landed in {s['base_branch']}. Undo a commit there with `git revert COMMIT`")
    orch = Orchestrator(root, config.load(root), store, lambda ev: print_event(ev, False))
    if not orch.integ_wt.exists():
        raise Fail("that run's checkout is gone, so there is nothing to take back")
    try:
        orch.go_back(orch.find_version(args.commit))
    except ValueError as e:
        raise Fail(str(e)) from None
    print("Merge this version with `agentos land`, or have the rest done again with `agentos resume`.")
    return 0


def cmd_panes(args) -> int:
    root = repo()
    if not live_info(root):
        raise Fail("no active run in this repo")
    path = latest_run(root)
    team = [m for m in Store.peek(path)["team"] if not m.get("gone")]
    if not team:
        raise Fail("the orchestrator hasn't designed the team yet")
    try:
        panes = Panes(args.kind, root, path.name)
        panes.sync(team)
    except PanesError as e:
        raise Fail(str(e)) from None
    print(panes.hint)
    return 0


def cmd_team(args) -> int:
    root = repo()
    if args.op in ("approve", "decline"):
        return cmd_send("answer", json.dumps(team_answer(Store.peek(pick_run(root, None)), args)))
    if args.op:
        return cmd_send("team", json.dumps(team_edit(Store.peek(pick_run(root, None)), args)))
    s = Store.peek(pick_run(root, None))
    several = len(everyone(s)) > 1
    for i, name, on, area in orchestrators(s):
        does = "designs, tests and reviews" if not several else f"{plain(name)}{', for ' + plain(area) if area else ''}"
        line = [called(s, o) for o in everyone(s) if o != i and head(s) and head(s) not in (i, o) and linked(s, i, o)]
        print(f"{paint(i.ljust(18), 'yellow')} {does} {paint('on ' + on + (f', talks directly to the {plain(listed(line))}' if line else ''), 'dim')}")
    for m in s.get("team", []):
        if not m.get("gone"):
            todo = [t["title"] for t in s["tasks"] if t["owner"] == m["id"] and t["status"] != "done"]
            under = f", led by the {listed(called(s, i) for i in m.get('leads') or [LEAD])}" if several else ""
            print(f"{paint(m['id'].ljust(18), 'cyan')} {plain(m['role'])} {paint('on ' + on_model(s, m, m['agent']) + plain(under), 'dim')}"
                  f"{'  ' + plain('; '.join(todo)) if todo else ''}")
    print_requests(s)
    return 0


def team_answer(s: dict, args) -> dict:
    """What `agentos team approve/decline` says about an agent that an orchestrator asks for."""
    open_, words = {a["member"]: a["id"] for a in requests(s)}, [*args.who]
    if not open_:
        raise Fail("nobody is asking for another agent right now")
    who = words.pop(0) if words else next(iter(open_)) if len(open_) == 1 else ""
    if who not in open_:
        raise Fail(f"say which one: {', '.join(open_)}. For example: agentos team {args.op} {next(iter(open_))}")
    return {"id": open_[who], "ok": args.op == "approve", "text": " ".join(words), "model": args.model or "", "effort": args.effort}


def team_edit(s: dict, args) -> dict:
    """What `agentos team add/set/remove/lead/connect/disconnect` asks for, about an agent or an orchestrator."""
    who, op = " ".join(args.who), {"set": "change"}.get(args.op, args.op)
    if not who:
        raise Fail({"add": 'say what their role is, e.g. agentos team add "Mobile developer", or: agentos team add orchestrator',
                    "lead": "say which orchestrator leads the others, or none, or auto. `agentos team` lists them",
                    **dict.fromkeys(("connect", "disconnect"), "say which two orchestrators, e.g. agentos team connect backend app")}.get(args.op, f"say who, e.g. agentos team {args.op} ID. `agentos team` lists them"))
    crew = [m["id"] for m in s.get("team", []) if not m.get("gone")]

    def one(name: str) -> str:
        if i := find_lead(s, name):
            return i
        raise Fail(f"there is no orchestrator called {name!r}. There is: {', '.join(everyone(s))}")
    split = lambda text: [w.strip() for w in text.split(",") if w.strip()]
    if op == "lead":
        return {"op": "head", "id": who if who in (AUTO, NOBODY) else one(who)}
    if op in ("connect", "disconnect"):
        ids = [*dict.fromkeys(one(n) for w in args.who for n in split(w))]
        if len(ids) < 2:
            raise Fail(f"say which two orchestrators, e.g. agentos team {op} backend app. `agentos team` lists them")
        return {"op": "line", "ids": ids, "on": op == "connect"}
    e = {"op": op, "model": args.model, "effort": args.effort, "instructions": args.brief}
    lead = LEAD if op == "add" and who.lower() == LEAD else "" if op == "add" or who in crew else find_lead(s, who)
    if not lead:
        if args.part is not None or args.only is not None or args.agents is not None:
            raise Fail("--part, --only and --agents are for orchestrators")
        return {**e, "role" if op == "add" else "id": who, **({"leads": [one(n) for n in split(args.led_by)]} if args.led_by else {})}
    if args.led_by:
        raise Fail(f"--led-by is for agents. Which orchestrator leads the others: agentos team lead {who}")
    if wrong := [i for i in split(args.agents or "") if i not in crew]:
        raise Fail(f"no {wrong[0]!r} on the team: {', '.join(crew)}")
    try:
        only = None if args.only is None else config.load(None).named(args.only)
    except config.ConfigError:
        only = split(args.only)  # a model of this run that only it knows
    return {**e, "kind": LEAD, **({} if op == "add" else {"id": lead}), "area": args.part, "only": only, "crew": None if args.agents is None else split(args.agents)}


def cmd_say(args) -> int:
    text, to = " ".join(args.text), [n.strip() for n in args.to.split(",") if n.strip()]
    if to:
        root = repo()
        s = Store.peek(path) if live_info(root) and (path := latest_run(root)) else {}
        crew = [m["id"] for m in s.get("team", []) if not m.get("gone")]
        if wrong := [n for n in to if s and n not in crew and n.lower() not in ("all", "everyone") and not find_lead(s, n)]:
            raise Fail(f"there is nobody called {wrong[0]!r}. There is: all, {', '.join([*everyone(s), *crew])}")
        text = "".join(f"@{'all' if n.lower() == 'everyone' else n if n in crew else find_lead(s, n) or n} " for n in to) + text
    return cmd_send("message", text, args.file or ())


def cmd_only(args) -> int:
    """Which agents may be used in this project."""
    root = repo()
    args.orchestrator, args.only = "", ""
    cfg = load_config(root, args)
    info = live_info(root)
    if args.which:
        names = cfg.named(" ".join(args.which))
        if names and not set(names) & {*cfg.choices()} and not info:
            raise Fail(f"{' and '.join(names)} can't work here, so there would be nobody left. `agentos doctor` shows who can")
        if info:  # the window or the run has to know, and remembers it itself
            try:
                ask(info, "/api/only", {"text": json.dumps(names)})
            except OSError as e:
                raise Fail(f"AgentOS is open here, but didn't take it: {e}") from None
            cfg.limit(names)
        else:
            config.allow(root, cfg, names)
    elif info and (path := latest_run(root)) and "only" in (s := Store.peek(path)) and not s["ended"]:
        cfg.limit(s["only"])  # something may have been said about it in this run
    only, have = cfg.run["only"], cfg.installed()
    print("Any agent may be used in this project." if not only else f"The orchestrator uses only these in this project: {paint(', '.join(only), 'bold')}")
    for n, a in [*cfg.agents.items(), *cfg.extra.items()]:
        if n in cfg.extra or a.enabled:
            print(f"  {paint('yes' if cfg.allows(n) and n in have else 'no ', 'green' if cfg.allows(n) and n in have else 'dim')}  {n.ljust(10)} {paint(a.model, 'dim')}" +
                  (paint("  only if you allow it by name", "dim") if n in cfg.extra else "" if n in have else paint("  not installed", "dim")))
    lead = cfg.orchestrator["agent"]
    if only and lead not in ("auto", *only):
        print(f"{lead} is in charge because you chose it, but gets no other work.")
    print("\nChange it: agentos only astra opus sonnet, agentos only not fable, or agentos only all")
    return 0


def there(info: dict) -> dict:
    """Who orchestrates and who works, in the run there is now or as it was chosen for the next one."""
    now = ask(info, "/api/state?since=999999999")
    if not (lobby := now.get("lobby")):
        return now["state"]
    return {**lobby["crew"], "orchestrator": lobby["lead"], **{k: lobby[k] for k in ("team", "efforts", "thinks")}}


def cmd_effort(args) -> int:
    """How hard the models think in this project, and everyone in the run there is now."""
    root = repo()
    args.orchestrator, args.only = "", ""
    cfg, info = load_config(root, args), live_info(root)
    s = there(info) if info else {}
    crew = {m["id"]: m for m in s.get("team", []) if not m.get("gone")}
    if text := " ".join(args.words).strip():
        who, _, effort = re.sub(r"[,;:=\s]+", " ", text).rpartition(" ")
        one = who in crew and who or bool(s) and who.lower() not in (*config.ALL, *cfg.agents, *cfg.extra, *config.VENDORS) and find_lead(s, who)
        if one and config.heard(effort) is not None:  # one of them, whatever it runs on
            kind, new = "team", {"op": "change", "id": one, "effort": config.heard(effort), **({} if one in crew else {"kind": LEAD})}
        else:
            kind, new = "effort", cfg.tuning(text)
        if info:  # the window or the run has to know, and remembers it itself
            try:
                ask(info, f"/api/{kind}", {"text": json.dumps(new)})
            except OSError as e:
                raise Fail(f"AgentOS is open here, but didn't take it: {e}") from None
            time.sleep(0.3)
            s = there(info)
            crew = {m["id"]: m for m in s.get("team", []) if not m.get("gone")}
        if kind == "team":
            pass
        elif info:
            cfg.think(new)
        else:
            config.set_efforts(root, cfg, new)
    elif "efforts" in s:
        cfg.think(s["efforts"], afresh=True)  # something may have been said about it in this run
    have = {n: a for n, a in {**cfg.agents, **cfg.extra}.items() if n in cfg.choices()}
    print("How hard each model thinks in this project:" if have else nobody(cfg))
    for n, a in have.items():
        levels, now = a.levels(), cfg.efforts.get(n)
        now = now and levels and config.nearest(now, levels)
        why = f"you set it, usually {a.effort or 'up to the model'}. " if now else ""
        print(f"  {n.ljust(18)} {paint((now or a.effort or 'as usual').ljust(9), 'bold' if now else 'dim')} " + paint(f"{why}Takes {config.either(levels)}" if levels else config.fixed(a).partition(": ")[2], "dim"))
    if crew or len(everyone(s)) > 1:
        print("\nWho thinks how hard right now:")
        x = {LEAD: s.get("lead") or {}, **{x["id"]: x for x in s.get("leads") or ()}}
        for i, on, one, colour in [*((i, on.partition(" at ")[0], x[i], "yellow") for i, _, on, _ in orchestrators(s)), *((i, m["agent"], m, "cyan") for i, m in crew.items())]:
            effort = runs_at(s, one, on)
            why = "" if not effort else f", as you set for {on}" if not own_effort(one, on, s.get("efforts") or {}) else ", set by you" if one.get("effort_by") == YOU else ", from the plan"
            print(f"  {paint(i.ljust(18), colour)} {config.spoken(effort)}{paint(f' on {on}{why}', 'dim')}")
    print("\nChange it: agentos effort opus max, agentos effort sonnet=low astra=high, or agentos effort all usual" + ("\nOne orchestrator or agent: agentos effort ID high" if crew else ""))
    return 0


# ---- hackathons ----------------------------------------------------------------------------------

def dim(text: str) -> None:
    print(paint(plain(text), "dim"), flush=True)


def about_event(e: dict) -> None:
    weigh = len({c["weight"] for c in e["criteria"]}) > 1
    day = lambda t: time.strftime("%a %d %b %H:%M", time.localtime(t))
    print(paint(plain(e["name"] or "The hackathon"), "bold"))
    for title, text in (("Hand in by", e["ends"] and f"{day(e['ends'])}, {'in ' + hackathon.span(e['ends'] - time.time()) if e['ends'] > time.time() else 'which is over'}"),
                        ("Judged on", ", ".join(c["name"] + (f" {c['weight']:g}" if weigh else "") for c in e["criteria"]) or "nobody said, so the usual things count"),
                        ("Judges", ", ".join(j["name"] for j in e["judges"]) or "nobody said, so an engineer, a designer and a sponsor"), ("Prizes", ", ".join(p["name"] for p in e["prizes"])),
                        ("Demo", f"{e['demo']:g} minutes"), ("To hand in", ", ".join(e["submit"])), ("Rules", " ".join(e["rules"].split())[:300]), ("AI tools", e["ai"]), ("Your team", " ".join(e["team"].split())[:200])):
        if text:
            print(f"  {title.ljust(11)} {plain(text)}")
    for m in hackathon.marks(e):
        if m["at"] > time.time():
            print(paint(f"  {day(m['at'])}  {m['title']}", "dim"))


def about_path(rows: list[dict]) -> None:
    """The way through the event, with what is done and what is next."""
    print()
    for r in rows:
        word, color = {"done": ("done", "green"), "now": ("next", "bold"), "late": ("late", "red")}.get(r["state"], ("", "dim"))
        print(f"  {paint(word.ljust(5), color)} {r['title'].ljust(46)} {paint('by ' + hackathon.at(r['by']) if r['by'] and r['state'] != 'done' else '', 'dim')}{paint('  if you like', 'dim') if r['free'] and r['state'] != 'done' else ''}")


def about_steps(items: list[dict]) -> None:
    for i in items:
        word, color = {"good": ("ok", "green"), "warn": ("look", "yellow"), "bad": ("BAD", "red")}.get(i["state"], ("?", "dim"))
        print(f"{paint(word.ljust(5), color)} {i['title'].ljust(34)} {plain(i['says'])}")
        if i["detail"] and i["state"] == "bad":
            dim("\n".join(f"        {x}" for x in i["detail"].strip().splitlines()[-12:]))


def have_done(root: Path, args, goal: str) -> int:
    """Have the team do this: the one that is at work, or a new one."""
    if live_info(root):
        return cmd_send("message", goal)
    args.goal, args.file = [goal], []
    return cmd_run(args)


def cmd_hackathon(args) -> int:
    """Everything that helps at a hackathon besides building. The same as the tab in the dashboard."""
    root = repo()
    g.ensure_commit(root)
    g.add_excludes(root)
    words, (first, *more) = ("ideas", "judges", "prizes", "rehearse", "online", "show", "pitch", "slides", "video", "questions", "check", "auto", "over"), args.words or [""]
    do, rest = (first, " ".join(more)) if first in words else ("", " ".join(args.words))
    if rest and not do and not args.file and "://" not in rest and len(rest) < 40:
        raise Fail(f"{rest!r} is neither one of {', '.join(words)}, nor enough to say what the event asks for. For that, paste its address or its text")
    if rest and do == "judges":
        raise Fail(f"to say who judges: agentos hackathon --jury \"{rest}\" judges")
    facts = {k: v for k, v in (("ends", args.ends), ("name", args.name), ("criteria", args.judged_on), ("demo", args.demo)) if v}
    if args.jury:
        facts["judges"] = [j for text in args.jury for j in hackathon.jury(text)]  # none at all is an answer too: the usual ones
    known = hackathon.load(root)
    try:
        if facts:
            known["event"] = hackathon.save(root, {**known["event"], **facts})
        if do == "over":
            hackathon.update(root, event=dict(hackathon.EMPTY), handed=[])
            print("From here on this is a project like any other.")
            return 0
        if do == "check":
            about_steps(rehearse.checklist(root))
            return 0
        if do == "auto":
            return autopilot(root, args, known)
        if do in ("pitch", "slides", "video") and known[{"pitch": "kit", "slides": "deck", "video": "film"}[do]] and not args.again or do == "prizes" and args.fix and known["fit"]:
            pass
        elif do or rest or args.file:
            args.only = args.only or ""
            cfg = load_config(root, args)
            if not do:
                return read_event(root, cfg, args, rest)
            if do == "ideas" and not (args.build and known["ideas"]):
                known["ideas"] = asyncio.run(coach.ideas(root, cfg, rest, dim))
            elif do == "judges" and not (args.fix and known["judged"]):
                known["judged"].append(asyncio.run(coach.judge(root, cfg, dim)))
            elif do in ("online", "show", "video") or do == "rehearse" and not (args.fix and known["rehearsed"]):
                again, args.again = args.again, args.again and do != "video"
                how, sha, safe = agreed(root, cfg, args, known["start"]), "", known["safe"]
                if not how:
                    return 1
                if do == "video":
                    known["film"] = asyncio.run(film.film(root, cfg, how, dim, again=again))
                    return show_video(root, args, known)
                if do == "show" and safe and not args.newest and not args.start and safe["sha"] != coach.newest(root)[0]:
                    how, sha = safe["how"], safe["sha"]
                    print(f"This is the version that went well in the rehearsal, {hackathon.at(safe['t'])}. For the newest one, add --newest.")
                if do in ("online", "show"):
                    return asyncio.run(getattr(rehearse, do)(root, cfg, how, dim, now_online if do == "online" else now_shown, sha)) or 0
                known["rehearsed"].append(asyncio.run(rehearse.rehearse(root, cfg, how, dim)))
            elif do == "pitch":
                known["kit"] = asyncio.run(coach.kit(root, cfg, dim))
            elif do == "prizes":
                known["fit"] = asyncio.run(coach.fit(root, cfg, dim))
            elif do == "slides":
                known["deck"] = asyncio.run(coach.deck(root, cfg, dim))
            elif do == "questions":
                return practise(root, cfg)
    except (coach.Trouble, ValueError) as e:
        raise Fail(str(e)) from None
    if not do:
        if hackathon.told(known["event"]):
            about_event(known["event"])
        sha = coach.newest(root)[0]
        there = booth.built(root, sha)
        if hackathon.told(known["event"]):
            about_path(pilot.path(known, sha, there))
        print(f"\n{booth.advise(known, sha, there)['says']}\nThe commands: agentos hackathon URL, {', '.join(words)}")
        return 0
    return {"ideas": show_ideas, "judges": show_judges, "rehearse": show_rehearsal, "pitch": show_pitch, "prizes": show_prizes, "slides": show_slides, "video": show_video}[do](root, args, known)


def autopilot(root: Path, args, known: dict) -> int:
    """Switch it on in the window that is open, or open one."""
    if not hackathon.told(known["event"]):
        raise Fail("say first what the event asks for: agentos hackathon https://the-events-page")
    if info := live_info(root):
        ask(info, "/api/hackathon", {"op": "auto", "on": True})
        print("It's on. See the window, under Hackathon.")
        return 0
    args.goal, args.file, args.auto = [], [], True
    return cmd_run(args)


def practise(root: Path, cfg: config.Config) -> int:
    """One question after the other, until the user has had enough."""
    follow = None
    while True:
        d = hackathon.load(root)
        q = follow or next(iter(hackathon.pool(d["judged"][-1] if d["judged"] else None, d["kit"], d["grilled"])), None)
        if not q:
            print("There are no more questions. More come from: agentos hackathon judges" if d["grilled"] else "Nobody has asked anything yet. The questions come from: agentos hackathon judges, or agentos hackathon pitch")
            return 0
        print(f"\n{paint(plain(q['as']), 'bold')}: {plain(q['question'])}")
        try:
            said = input("You (Enter alone ends it): ").strip()
        except EOFError:
            said = ""
        if not said:
            return 0
        r = asyncio.run(coach.grill(root, cfg, q["question"], q["as"], said, dim))
        print(f"\n{paint(str(r['points']) + ' of 10', 'bold')}" + "".join(f"\n  {sign} {plain(r[k])}" for sign, k in (("+", "good"), ("-", "improve")) if r[k]) + (f"\n  For example: {plain(r['example'])}" if r["example"] else ""))
        follow = {"as": r["as"], "question": r["follow"]} if r["follow"] else None


def read_event(root: Path, cfg: config.Config, args, text: str) -> int:
    """From the address of its page, from files, or from what it says about itself."""
    others = []
    for name in args.file or []:
        try:
            text += "\n\n" + Path(name).read_text(encoding="utf-8-sig")
        except UnicodeDecodeError:
            others.append(name)
        except OSError as e:
            raise Fail(f"can't read {name}: {e.strerror}") from None
    found = asyncio.run(coach.read(root, cfg, text, dim, files.split(attached(root, "-", others))[1]))
    print()
    about_event(found)
    if not args.yes and not sure("\nIs that right? Then everything is planned around it."):
        print("Nothing was kept. You can also fill it in yourself: in the dashboard, under Hackathon.")
        return 1
    hackathon.save(root, found)
    print("Kept." + ("" if found["ends"] else " It doesn't say when it ends, so say that yourself: agentos hackathon --ends 18:00") + "\nNext: agentos hackathon ideas, or tell the orchestrator what to build.")
    return 0


def agreed(root: Path, cfg: config.Config, args, how: dict | None) -> dict | None:
    """How the project is started, once the user has seen it."""
    if args.start:
        how = {**hackathon.tidy_start({"start": args.start, "setup": args.setup, "address": args.address, "pages": args.page or ["/"]}), "ok": True}
        hackathon.update(root, start=how)
        return how
    if not how or args.again:
        how = asyncio.run(coach.starting(root, cfg, dim))
    print()
    for title, text in (("Set it up", how["setup"]), ("Start it", how["start"]), ("Opens at", how["address"] and " ".join([how["address"], *(p["path"] for p in how["pages"])])), ("It needs", "; ".join(how["needs"]))):
        if text:
            print(f"  {title.ljust(10)} {plain(text)}")
    if not how.get("ok") and not args.yes and not sure("Run this on this computer, in a fresh copy of the project?"):
        print("Nothing was started. To use other commands: agentos hackathon rehearse --start COMMAND --address http://localhost:3000")
        return None
    how["ok"] = True
    hackathon.update(root, start=how)
    return how


def now_shown(url: str) -> None:
    print(f"\nIt's ready, at {paint(url, 'bold')}. It stays there for as long as this keeps running, whatever happens to the project. Ctrl-C ends it.", flush=True)
    if sys.stdout.isatty():
        webbrowser.open(url)


def now_online(url: str) -> None:
    print(f"\nAnyone can open it here, for as long as this keeps running: {paint(url, 'bold')}\n")
    try:
        code = qr.printed(url)
        code.encode(sys.stdout.encoding or "ascii")
        print(code)
    except ValueError:  # this terminal can't draw it
        pass
    print("Ctrl-C takes it off again.", flush=True)


def show_ideas(root: Path, args, known: dict) -> int:
    found = known["ideas"]["list"]
    if args.build:
        if not 0 < args.build <= len(found):
            raise Fail(f"there are ideas 1 to {len(found)}")
        i = found[args.build - 1]
        return have_done(root, args, "\n\n".join(filter(None, [i["brief"], i["better"]])))
    for n, i in enumerate(found, 1):
        print(f"\n{n}. {paint(plain(i['title']), 'bold')}{'' if i['score'] is None else paint('  ' + str(i['score']) + ' of 100', 'dim')}\n   {plain(i['pitch'])}")
        for title, text in (("For", i["who"]), ("In the demo", i["wow"]), ("Risk", i["risk"]), ("Prize", i["prize"]), ("Why", i["why"]), ("Better", i["better"]), ("Hours", f"{i['hours']:g}" if i["hours"] else "")):
            if text:
                print(f"   {title.ljust(12)} {paint(plain(text), 'dim')}")
    print("\nHave one built: agentos hackathon ideas --build 1")
    return 0


def show_judges(root: Path, args, known: dict) -> int:
    j = known["judged"][-1]
    if args.fix:
        if not j["todo"]:
            raise Fail("the judges had nothing to change")
        return have_done(root, args, hackathon.goal(j["todo"]))
    before = known["judged"][-2] if len(known["judged"]) > 1 else None
    print(f"\n{paint(format(j['total'], 'g') + ' of 100', 'bold')}" + (f", after {before['total']:g} before" + (", from other judges" if booth.sat(before) != booth.sat(j) else "") if before else ""))
    if len(j["judges"]) < len(j["jury"]):
        print(paint(f"  {len(j['judges'])} of {len(j['jury'])} judges answered", "yellow"))
    for r in j["marks"]:
        print(f"  {r['name'].ljust(24)} {r['score']:4g}  {paint('from ' + format(r['low'], 'g') + ' to ' + format(r['high'], 'g'), 'dim')}")
    for x in j["judges"]:
        print(f"\n{paint(plain(x['as']), 'bold')} ({x['agent']}), {x['total']:g}\n  + {plain(x['best'])}\n  - {plain(x['worst'])}" + "".join(f"\n  ? {plain(q)}" for q in x["questions"]))
    if j["says"]:
        print(f"\n{plain(j['says'])}")
    for n, t in enumerate(j["todo"], 1):
        print(f"  {n}. {plain(t['what'])} {paint(str(t['minutes']) + ' min', 'dim')}")
    print("\nThese are models, so take the scores as a rough guide." + (" Have the team do what they said: agentos hackathon judges --fix" if j["todo"] else ""))
    return 0


def show_rehearsal(root: Path, args, known: dict) -> int:
    r = known["rehearsed"][-1]
    if args.fix:
        if not (goal := rehearse.todo(r)):
            raise Fail("nothing went wrong in the last rehearsal")
        return have_done(root, args, goal)
    print()
    about_steps(r["steps"])
    if r["shots"]:
        print(f"\nPictures: {root / '.agentos' / 'rehearsals' / r['id']}")
    if rehearse.todo(r):
        print("Have the team put this right: agentos hackathon rehearse --fix")
    return 0 if r["ok"] else 1


def show_pitch(root: Path, args, known: dict) -> int:
    print(f"\n{plain(hackathon.pitch(known['kit']))}\nThe text to hand in: {root / '.agentos' / 'submission.md'}\nThe pitch: {root / '.agentos' / 'pitch.md'}\nPractise it with a clock in the dashboard, under Hackathon. Have it written again: agentos hackathon pitch --again")
    return 0


def show_prizes(root: Path, args, known: dict) -> int:
    f = known["fit"]
    if args.fix:
        if not (goal := pilot.broken(f)):
            raise Fail("nothing was broken that a team of agents could put right")
        return have_done(root, args, goal)
    for c in f["chances"]:
        word, color = {"close": ("close", "green"), "possible": ("possible", "yellow"), "far": ("far", "dim")}[c["reach"]]
        print(f"\n{paint(plain(c['prize']), 'bold')}  {paint(word, color)}" + (f"\n  + {plain(c['has'])}" if c["has"] else "") + (f"\n  - {plain(c['needs'])} {paint(str(c['minutes']) + ' min', 'dim')}" if c["needs"] else ""))
    if f["demands"]:
        print()
        about_steps([{"state": {"met": "good", "broken": "bad"}.get(x["state"], "warn"), "title": x["what"], "says": x["why"], "detail": ""} for x in f["demands"]])
    if f["says"]:
        print(f"\n{plain(f['says'])}")
    print("\nThis is what a model makes of it, so read the rules yourself too." + (" Have the team put right what is broken: agentos hackathon prizes --fix" if pilot.broken(f) else ""))
    return 0


def show_slides(root: Path, args, known: dict) -> int:
    print()
    if known["kit"] and known["deck"].get("said") != hackathon.script(known["kit"]):
        print(paint("The pitch has changed since they were made.", "yellow"))
    for n, s in enumerate(known["deck"]["slides"], 1):
        print(f"{n}. {paint(plain(s['title'] or '(a picture)'), 'bold')}" + "".join(f"\n   - {plain(p)}" for p in s["points"]))
    print(f"\nThe slides: {slides.path(root)}")
    if exe := app.browser():
        try:
            out = root / ".agentos" / "slides.pdf"
            out.write_bytes(slides.pdf(root, exe))
            print(f"As a PDF:   {out}")
        except (viewer.NoPicture, OSError) as e:
            print(paint(f"There is no PDF: {e}", "yellow"))
    print("Open them in a browser. The arrow keys turn the pages, F fills the screen, S opens what to say, with a clock. Have them made again: agentos hackathon slides --again")
    return 0


def show_video(root: Path, args, known: dict) -> int:
    f = known["film"]
    if f.get("sha") != coach.newest(root)[0] or known["kit"] and f.get("said") != hackathon.script(known["kit"]):
        print(paint("The project or the pitch has changed since it was recorded.", "yellow"))
    print(f"\nThe video, {f['seconds'] // 60}:{f['seconds'] % 60:02}: {film.place(root) / f['file']}")
    for m in f["missed"]:
        print(paint(f"  {plain(m)}", "yellow"))
    print("It has captions and no sound. In the window, under Hackathon, you can speak over it. Have it made again: agentos hackathon video --again")
    return 0


def cmd_simulate(args) -> int:
    """Everything `agentos run` does, with agents that only pretend, in a project of its own."""
    root = simulate.project()
    os.chdir(root)
    g.add_excludes(root)
    g.ensure_commit(root)
    args.quit, args.on = False, []
    cfg = load_config(root, args)
    print(f"This is a simulation: the agents are pretend and cost nothing. Their project is in {root}")
    goal = entry(cfg, args, " ".join(args.goal).strip())
    if not goal or stays(args):
        return asyncio.run(window(root, cfg, args, goal=goal))
    state = begin(root, goal, args.time, before_run(cfg, args))
    state["simulated"] = True
    if args.entry:
        start_race(root, state, args.entry, cfg)
    return asyncio.run(drive(root, cfg, Store(runs_dir(root) / state["id"], state), args))


def show_pack(e: dict) -> None:
    where = {"built in": "comes with AgentOS", "yours": "yours", "community": "added" if e.get("added") else ""}.get(e["where"], "")
    print(f"{paint(e['id'].ljust(18), 'cyan')} {plain(e['name'])}" + paint(f"  {', '.join(e['kinds'])}{'  ' + where if where else ''}", "dim") + (f"\n{' ' * 19}{plain(e['about'])}" if e["about"] else ""))


def sure(question: str) -> bool:
    try:
        return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:  # nobody is there to answer
        print("\nNo terminal to ask on, so nothing was done. Pass --yes to go ahead.")
        return False


def add_pack(where: str, yes: bool) -> int:
    p = packs.fetch(where)
    print(paint(plain(p["name"]), "bold") + (f", by {plain(p['author'])}" if p.get("author") else "") + (f"\n{plain(p['about'])}" if p.get("about") else ""))
    for line in packs.about(p):
        print(f"  {plain(line)}")
    if runs := packs.commands(p):
        print(paint("It has this computer run these commands when its agents are used. Only go on if you trust whoever made it:", "yellow"))
        for line in runs:
            print(f"  {plain(line)}")
    for n, x in p.get("plugins", {}).items():
        if x.get("install") and not shutil.which(x["command"][0]):
            print(f"{n} isn't installed here yet. Its author says: {plain(x['install'])}")
    pid = packs.slug(p["name"]) if re.match(r"https?:", where) or Path(where).suffix == ".toml" else packs.slug(where)
    if (packs.folder() / f"{pid}.toml").exists():
        print("It replaces the one you have by that name.")
    if not yes and not sure("Add it?"):
        return 1
    packs.save(p, pid)
    print(f"Added {pid}." + (f" Start with this team: agentos run --team {pid}" if p.get("team") else " It's used in all your projects.") + f" Take it off again: agentos packs remove {pid}")
    return 0


def cmd_packs(args) -> int:
    if args.do and not args.name:
        raise Fail(f"say which, e.g. agentos packs {args.do} web-app")
    if args.do == "add":
        return add_pack(args.name, args.yes)
    if args.do == "remove":
        print("Removed." if packs.remove(args.name) else "You haven't added one by that name.")
        return 0
    if args.do == "save":
        s = Store.peek(pick_run(repo(), None))
        path = packs.save(packs.of_team(args.name, s.get("team", []), s.get("lead"), args.about, s))
        print(f"Saved the team of the last run. Start with it in any project: agentos run --team {path.stem}")
        return 0
    if args.do == "show":
        if args.name not in (have := packs.mine()):
            raise Fail(f"there is no {args.name!r}. You have: {', '.join(have)}")
        print(packs.dump(have[args.name]), end="")
        return 0
    for e in packs.listed():
        show_pack(e)
    for pid, why in packs.broken():
        print(f"{paint(pid.ljust(18), 'red')} {plain(why)}")
    print("\nStart with a team: agentos run --team web-app. More from others: agentos community")
    return 0


def cmd_community(args) -> int:
    if args.do == "add":
        if not args.name:
            raise Fail("say which. `agentos community` lists them")
        return add_pack(args.name, args.yes)
    if args.do == "share":
        have = packs.mine()
        p = next((p for i, p in have.items() if args.name.strip().lower() in (i, p["name"].lower())), None) or (packs.fetch(args.name) if args.name.endswith(".toml") else None)
        if not p:
            raise Fail(f"say which of yours: {', '.join(p.stem for p in packs.folder().glob('*.toml')) or 'you have none yet. Save one with agentos packs save NAME'}")
        if not p.get("about"):
            raise Fail("say what it's for first: agentos packs save NAME --about \"...\"")
        url = packs.propose(p)
        print(f"GitHub opens with the file filled in. Press \"Propose changes\" there: it's on the list once that is accepted.\n{url}")
        if "/upload/" in url:
            print(f"It is too long to fill in, so upload this file there: {packs.folder() / (packs.slug(p['name']) + '.toml')}")
        webbrowser.open(url)
        return 0
    d = packs.community_listed()
    for e in d["packs"]:
        show_pack(e)
    if d["note"]:
        print(paint(d["note"], "yellow"))
    print("\nAdd one with `agentos community add NAME`. Share your own with `agentos community share NAME`." if d["packs"] else "The list is empty so far. Share the first one with `agentos community share NAME`.")
    return 0


def cmd_export(args) -> int:
    root = g.find_root(Path.cwd())
    if args.team:
        p, left = packs.find(args.team), []
    else:
        p, left = packs.of_config(args.name or "My AgentOS setup", root)
    path = Path(args.file)
    if path.exists() and not args.yes and not sure(f"{path} exists. Replace it?"):
        return 1
    system.write(path, packs.dump(p))
    print(f"Wrote {path}. On another computer: agentos import {path.name}")
    for x in left:
        print(paint(f"Left out {x}", "yellow"))
    return 0


def cmd_health(args) -> int:
    root = repo()
    cfg = config.load(root)
    if not args.last:
        g.ensure_commit(root)
        if g.out(root, "status", "--porcelain", "--ignore-submodules"):
            print(paint("You have uncommitted changes. This looks at the last commit.", "yellow"))
        entry = asyncio.run(health.check(root, cfg, lambda text: print(paint(text, "dim"), flush=True)))
    elif not (past := health.history(root)):
        raise Fail("this project hasn't been looked at yet. Leave out --last")
    else:
        entry = past[-1]
    color = {"good": "green", "warn": "yellow", "bad": "red", "unknown": "dim"}
    mark = {"good": "ok", "warn": "look", "bad": "BAD", "unknown": "?"}
    print()
    for i in entry["items"]:
        print(f"{paint(mark[i['state']].ljust(5), color[i['state']])} {i['title'].ljust(24)} {plain(i['says'])}")
        if i["detail"] and i["state"] != "good":
            print(paint("\n".join(f"        {plain(x)}" for x in i["detail"].strip().splitlines()[-12:]), "dim"))
    if health.todo(entry):
        print("\nHave a team put this right, on a branch of its own: agentos maintain")
    return 1 if health.overall(entry) == "bad" else 0


def cmd_maintain(args) -> int:
    if not args.scheduled:
        return maintenance(repo(), args)
    if system.WINDOWS and sys.stdout is None:  # started by the system through pythonw. See app.Project about the console
        return subprocess.run([str(Path(sys.executable).with_name("python.exe")), "-P", "-m", "agentos", "maintain", "--scheduled", args.scheduled], creationflags=subprocess.CREATE_NO_WINDOW,
                              stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode
    if not system.WINDOWS:
        app.shell_environment()
    root = maintain.project(args.scheduled)
    os.chdir(root)
    try:
        return maintenance(root, args)
    except (Fail, g.GitError, config.ConfigError, system.LaunchError) as e:
        maintain.tell(f"{root.name}: maintenance couldn't start", str(e))
        raise


def maintenance(root: Path, args) -> int:
    if args.every:
        print(f"Maintenance runs {maintain.schedule(root, args.every, args.at, args.day)}. If something has to be put right, it's done on a branch and you are told." if args.every != "never" else
              "It doesn't run by itself any more." if maintain.unschedule(root) else "It wasn't scheduled.")
        return 0
    if args.accept or args.decline:
        ensure_idle(root)
        found = maintain.waiting(root)
        if not found:
            raise Fail("there is no maintenance waiting for you")
        if args.decline:
            maintain.decline(root)
            print("Dropped. Your branch is as it was.")
            return 0
        store = Store.open(found[0])
        try:
            print(Orchestrator(root, config.load(root), store).land())
        finally:
            store.close()
        return 0
    if live_info(root):
        if args.scheduled:
            return 0
        raise Fail("a run is active here. Do this when it's over")
    cfg = load_config(root, args)
    if not g.branch_name(root):
        raise Fail("HEAD is detached. Check out a branch first")
    g.identity(root)
    g.add_excludes(root, cfg.project["copy"])
    hooks(root, cfg, quiet=True)
    g.ensure_commit(root)
    print("Looking at how the project is doing...")
    entry = asyncio.run(health.check(root, cfg, lambda text: print(paint(text, "dim"), flush=True)))
    for i in health.todo(entry):
        print(f"  {i['title']}: {plain(i['says'])}")
    if why := maintain.why_not(root, entry):
        print(f"No agents were started: {why}.")
        return 0
    if not cfg.leaders():
        raise Fail(nobody(cfg))
    cfg.run.update(land="manual", max_cost_usd=cfg.maintenance["max_cost_usd"])
    args.__dict__.update(yes=True, no_open=True, share=None, panes=False, on=[], quit=False)
    state = new_state(root, health.goal(entry), args.time or cfg.maintenance["minutes"])
    state.update(kind="maintenance", simulated=args.simulated)
    code = asyncio.run(drive(root, cfg, Store(runs_dir(root) / state["id"], state), args))
    if args.scheduled:
        ready = maintain.summary(root)
        maintain.tell(f"{root.name}: maintenance is ready" if ready else f"{root.name}: maintenance didn't finish",
                      (ready["says"] + " Open AgentOS to accept it.") if ready else state["error"] or state["result"] or "Open AgentOS to see why.")
    return code


def cmd_pulls(args) -> int:
    root = repo()
    if args.how == "on":
        repo_ = pulls.where(root)
        config.change(root, pull_requests=True)
        print(f"From now on, every finished and approved run is pushed to {repo_} as a branch, and a pull request is opened, as you and without asking.")
        if not pulls.token(repo_.split("/")[0]):
            print(paint("There is no GitHub login here that may open one. Sign in with `gh auth login`. Until then the branch is pushed, and you get a link to open it.", "yellow"))
    elif args.how == "off":
        config.change(root, pull_requests=False)
        print("No more pull requests by themselves.")
    else:
        d = config.settings(root)
        print("On: every finished run becomes a pull request." if d.get("pull_requests") else "Off. Switch it on with `agentos pull-requests on`.")
        if d.get("pull"):
            print(f"The last one: {d['pull']['url']}")
    return 0


def cmd_projects(args) -> int:
    if args.forget:
        print("It's off the list. The project itself is still there." if app.forget(args.forget) else "It isn't on the list.")
        return 0
    for p in (have := app.projects()):
        words = [app.SAYS.get(p["status"], p["status"])]
        if p["live"]:
            words = [f"working, {p['done']} of {p['tasks']} merged" if p["tasks"] else "open"] + ([paint("needs you", "yellow", "bold")] if p["needs"] else [])
        if p["maintenance"]:
            words.append(paint("maintenance waits for you", "yellow"))
        if p["health"] in ("bad", "warn"):
            words.append(paint({"bad": "has problems", "warn": "could use a look"}[p["health"]], "red" if p["health"] == "bad" else "yellow"))
        print(f"{paint(p['name'].ljust(24), 'bold')} {', '.join(w for w in words if w)}\n  {paint(p['path'], 'dim')}" + (f"\n  {plain(p['goal'])}" if p["goal"] else ""))
    if not have:
        print("No projects yet. They are added when you first use `agentos` in one.")
    return 0


def cmd_app(args) -> int:
    return app.run()


def cmd_desktop(args) -> int:
    if args.remove:
        for place in app.uninstall():
            print(f"removed {place}")
        return 0
    for place in app.install():
        print(f"added {place}")
    print("Open AgentOS from its icon. It's also in your system's list of apps.")
    return 0


def cmd_share(args) -> int:
    info = live_info(repo())
    if not info:
        raise Fail("no active run in this repo. You can also share from the start: agentos run --share")
    show_share(got := ask(info, "/api/share", {"text": args.how}, timeout=60))
    if not got.get("soon"):
        return 0
    try:
        while got.get("soon"):
            time.sleep(1)
            got = ask(info, "/api/state?since=999999999")["share"]
    except KeyboardInterrupt:
        print("It stays shared. Under Share, the window shows the links once they work.")
        return 0
    except OSError:
        raise Fail("AgentOS isn't running any more, so nothing is shared") from None
    show_share(got)
    return 0


def cmd_join(args) -> int:
    cfg = config.load(None)
    cfg.discover()
    wanted = [n.strip() for n in args.agents.split(",") if n.strip()]
    for n in wanted:
        cfg.use(n)
    have = cfg.installed()
    if missing := [n for n in wanted if n not in have]:
        raise Fail(f"{', '.join(missing)} can't be used here. Installed: {', '.join(have) or 'none'}")
    agents, more = ({n: have[n] for n in wanted}, {}) if wanted else (have, cfg.extra)

    def yes(question: str) -> bool:
        return args.yes or input(f"{question} [y/N] ").strip().lower() in ("y", "yes")

    def mine(key: str) -> str:
        return g.git(Path.home(), "config", key, check=False).stdout.strip()
    try:
        remote = args.link == "-"  # started over SSH by our user's other computer, see machines.py
        link = Link(sys.stdin.readline() if remote else args.link)
        print((f"What you ask for in this session will be done by your own agents: {', '.join(agents)}\n"
               "They run on this computer with your logins or API keys, on your plan or credit. Your keys stay here.\n"
               "They also step in when the host or another teammate lacks one of them, so the others can cause use too.\n"
               if agents else "No agent CLI is installed here, so the host's agents do what you ask for.\n")
              + "Agents run commands. Only join people you trust.")
        if not yes("Go ahead?"):
            return 1
        me = link.post("/api/join", {"name": args.name or mine("user.name") or getpass.getuser()})
        link.token = me["token"]
        own = me["can"] == ["lend"]  # the link is for one of the host's own computers
        if own:
            if not agents:
                raise Fail("no agent CLI is installed on this computer, so there is nothing it could do")
            args.no_push = args.no_open = True
            print("This computer now takes work from the session, as one of its host's own.")
        if "lend" not in me["can"]:
            raise Fail("this link is only for watching. Ask for the one to take part")
        repo, branch, author = str(me["repo"]), str(me["branch"]), {"name": mine("user.name"), "email": mine("user.email")}
        if not re.fullmatch(r"[\w.-]+(/[\w.~-]+){2,}", repo) or not re.fullmatch(r"[\w./-]+", branch) or branch.startswith("-") or args.no_push:
            repo = branch = ""
        if repo:
            print(f"\nThe project is {plain(repo)}. What you ask for can be pushed there, to {plain(branch)}, from this computer with your own\n"
                  "GitHub login, once it is finished, tested and approved. Nobody asks you again before each push.")
            if not yes("Allow that?"):
                repo = branch = ""
        if all(author.values()) and not own:
            print(f"Commits for what you ask for will be by {author['name']} <{author['email']}>, from your git settings.")
        url = f"{link.base}/#{link.token}"
        print(f"\nYou are in as {plain(me['name'])}. Your page: {url}")
        if not args.no_open:
            webbrowser.open(url)
        lender = Lender(link, {**agents, **more}, more, author, repo, branch)

        async def go():
            loop, me = asyncio.get_running_loop(), asyncio.current_task()
            on_stop(loop, lambda _: me.cancel())
            if remote:  # when the other side is gone, so are we
                def last():
                    while sys.stdin.readline():
                        pass
                    loop.call_soon_threadsafe(me.cancel)
                threading.Thread(target=last, daemon=True).start()
            await lender.run()
        try:
            asyncio.run(go())
        except (asyncio.CancelledError, KeyboardInterrupt):
            print("\nLeft the session." + (f" Your CLIs reported ${lender.cost:.2f} of use." if lender.cost else ""))
    except Refused as e:
        raise Fail(str(e)) from None
    except OSError as e:
        raise Fail(f"can't reach the host: {e}") from None
    return 0


def _said(*argv: str) -> tuple[int, str]:
    p = subprocess.run(system.resolve(list(argv)), capture_output=True, stdin=subprocess.DEVNULL, encoding="utf-8", errors="replace")
    return p.returncode, p.stdout or ""


# How to see whether a CLI is signed in, and how to sign in where there is no browser: with a link or a code. Gemini's CLI is for API keys.
SIGN_IN = {"anthropic": ("Claude", lambda: _said("claude", "auth", "status")[0] == 0, ["claude", "auth", "login"]),
           "openai": ("ChatGPT", lambda: _said("codex", "login", "status")[0] == 0, ["codex", "login", "--device-auth"]),
           "google": ("Gemini", lambda: bool(os.environ.get("GEMINI_API_KEY")), None),
           "xai": ("Grok", lambda: "not authenticated" not in (_said("grok", "models")[1] or "not authenticated"), ["grok", "login", "--device-auth"])}


def ask_key(service: str) -> bool:
    """Ask for a service's API key, check it and keep it."""
    s = keys.SERVICES[service]
    while True:
        key = getpass.getpass(f"{s.title} API key, from {s.site} (it stays hidden; Enter to skip): ").strip()
        if not key:
            return False
        try:
            if wrong := keys.works(service, key):
                print(paint(f"{wrong}. Check that you copied all of it.", "red"))
                continue
        except (OSError, ValueError) as e:
            print(paint(f"It couldn't be checked, but is kept: {plain(str(e))}", "yellow"))
        break
    picked = []
    if s.cli == "opencode":  # it has no agents of its own yet
        have = keys.models(service, key) if shutil.which("opencode") else []
        if have:
            print(f"It has {len(have)} models, such as {', '.join(have[:12])}")
        unclear = True
        while unclear or not picked:
            unclear = False
            words = input(("Also" if picked else "Models to use, separated by commas (part of a name is enough)") + ": ").split(",")
            for w in filter(None, (w.strip() for w in words)):
                match = [m for m in have if w in (m, m.split("/", 1)[1])] or [m for m in have if w.lower() in m.lower()]
                if len(match) > 1:
                    unclear = True
                    print(f"{w} could be: {', '.join(match[:20])}")
                elif match or not have:
                    picked.append(match[0] if match else f"{service}/{w.removeprefix(service + '/')}")
                else:
                    unclear = True
                    print(f"There is no {w}.")
    keys.save(service, key, dict.fromkeys(picked))
    print(paint(f"Added {s.title}.", "green"))
    return True


def cmd_memory(args) -> int:
    memory = Memory(repo())
    if args.forget:
        print("Forgotten." if memory.forget(args.forget) else f"There is nothing called {args.forget!r}.")
        return 0
    day = lambda t: time.strftime("%d %b %Y", time.localtime(t)) if t else ""
    for title, lines in (
            ("Decided", [f"{d['title']}: {d['decision']}" + (f"\n    because {d['why']}" if d.get("why") else "") for d in memory.decisions]),
            ("Learned", [f"{x['title']}: {x['lesson']}" for x in memory.lessons]),
            ("Who has worked here", [f"{p['id']}: {p['role']}, on {p['agent']}. {p['tasks']} merged, last: {p['work'][-1]['title']}" for p in memory.people]),
            ("Earlier runs", [f"{day(r.get('t'))}: {' '.join(r['goal'].split())[:100]} ({r.get('status', '')})" for r in memory.runs]),
            ("Models, in all your projects", [f"{n}: {said}" for n in Record().all() if (said := Record().says(n))])):
        if lines:
            print(paint(title, "bold") + "\n  " + "\n  ".join(lines) + "\n")
    if not (memory.decisions or memory.people or memory.runs or memory.lessons):
        print("Nothing is remembered about this project yet. That starts when its first run is over.")
    return 0


def cmd_keys(args) -> int:
    if args.do and args.service not in keys.SERVICES:
        raise Fail(f"say which service: {', '.join(keys.SERVICES)}")
    if args.do == "add":
        s = keys.SERVICES[args.service]
        if not ask_key(args.service):
            return 1
        if not shutil.which(s.cli):
            print(f"It's used through `{s.cli}`, which isn't installed yet: npm install -g {s.package}")
        return 0
    if args.do == "remove":
        print("Removed." if keys.remove(args.service) else "There was no key for it.")
        return 0
    have = keys.saved()
    for n, s in keys.SERVICES.items():
        text = "key added" + (f", for {', '.join(have[n]['models'])}" if have[n]["models"] else "") if n in have else "no key"
        print(f"{n.ljust(11)} {s.title.ljust(20)} {paint(text, 'green' if n in have else 'dim')}")
    print("\nAdd one with `agentos keys add openai`. You don't need one where you are logged in with a subscription; if you have both, the key is used.")
    return 0


def cmd_connect(args) -> int:
    """`agentos join`, for a computer that is new: signs in to the CLIs first. Made for a cloud computer opened from a phone."""
    cloud = os.environ.get("CODESPACES") == "true"
    tmux = shutil.which("tmux") if cloud and not os.environ.get("TMUX") else None  # so it goes on when the phone's screen is off
    if tmux and subprocess.run([tmux, "has-session", "-t", "agentos"], capture_output=True).returncode == 0:
        return subprocess.run([tmux, "attach", "-t", "agentos"]).returncode

    def yes(question: str) -> bool:
        return input(f"{question} [Y/n] ").strip().lower() in ("", "y", "yes")
    print(paint("Bring your own agents into a teammate's session", "bold"))
    text = args.link or input("Paste the session link (press \"Copy my link\" on the session page): ").strip().strip('"')
    try:
        link = Link(text)
    except Refused as e:
        raise Fail(str(e)) from None
    if cloud and link.nearby:
        raise Fail("that link only works on the host's Wi-Fi, and this computer is in the cloud. Ask the host to share with \"From anywhere\"")
    ready = set()
    for service, (name, signed_in, login) in SIGN_IN.items():
        cli = keys.SERVICES[service].cli
        if not shutil.which(cli):
            continue
        ok = service in keys.saved() or signed_in()
        if not ok:
            how = input(f"{name}: " + ("[1] sign in with your account, [2] use an API key" if login else "[2] use an API key") + ", or Enter to skip: ").strip()
            if how == "1" and login:
                subprocess.run(system.resolve(login))
                ok = signed_in()
            elif how == "2":
                ok = ask_key(service)
        print(f"{name}: {paint('ready', 'green') if ok else 'not used'}")
        ready |= {cli} if ok else set()
    others = [n for n, s in keys.SERVICES.items() if s.cli == "opencode"]
    if shutil.which("opencode"):
        while (more := input(f"Another service with an API key ({', '.join(others)}), or Enter to go on: ").strip().lower()):
            if more in others:
                ask_key(more)
        ready |= {"opencode"} if any(n in keys.saved() for n in others) else set()
    names = [n for n, a in config.load(None).installed().items() if a.resolve_cli() in ready]
    if not names:
        raise Fail("no agent is ready on this computer. Run `agentos connect` again when you're ready")
    more = []
    if cloud and shutil.which("gh"):
        # What a codespace starts with can only push to the repository it was made from.
        for key in ("GITHUB_TOKEN", "GH_TOKEN"):
            os.environ.pop(key, None)
        if subprocess.run(["gh", "auth", "status"], capture_output=True).returncode and \
                yes("Sign in to GitHub, so finished work you asked for is pushed with your account?"):
            subprocess.run(["gh", "auth", "login", "-h", "github.com", "-p", "https", "-w"])
        if subprocess.run(["gh", "auth", "status"], capture_output=True).returncode or subprocess.run(["gh", "auth", "setup-git"]).returncode:
            more = ["--no-push"]
    argv = [sys.executable, "-m", "agentos", "join", text, "--agents", ",".join(names), "--no-open", *more]
    return subprocess.run([tmux, "new-session", "-s", "agentos", *argv] if tmux else argv).returncode


def cmd_talk(args) -> int:
    if args.words:
        *members, topic = args.words
        if len(members) < 2:
            raise Fail('name at least two agents and a topic: agentos talk api frontend "agree on the error format"')
        return cmd_send("talk", json.dumps({"members": members, "topic": topic}))
    for line in system.read(pick_run(repo(), None) / "events.jsonl").splitlines():
        ev = json.loads(line)
        if ev["kind"] == "msg":
            print_message(ev)
        elif ev["kind"] == "chat":
            print_event(ev, True)
    return 0


def cmd_watch(args) -> int:
    """Follow one team member, or everyone, until the run ends."""
    path = pick_run(repo(), args.run)
    s = Store.peek(path)
    me = next((m for m in s.get("team", []) if m["id"] == args.member), None)
    if args.member and not me:
        raise Fail(f"no {args.member!r} on the team: {', '.join(m['id'] for m in s.get('team', [])) or 'nobody yet'}")
    if me:
        title = f"{plain(me['role'])} ({me['agent']})"
        if sys.stdout.isatty():
            print(f"\033]2;{title}\007", end="")
        print(paint(title, "bold"))
    try:
        with open(path / "events.jsonl", encoding="utf-8") as log:
            pending = ""
            while True:
                ended = s["ended"] or s["status"] in ("done", "partial", "failed", "stopped")
                pending += log.read()
                *lines, pending = pending.split("\n")
                if lines:
                    s = Store.peek(path)  # tasks may have been added
                mine = {t["id"] for t in s["tasks"] if me and t["owner"] == me["id"]}
                for ev in map(json.loads, lines):
                    if not me or (me["id"] in [ev["sender"], *ev["to"]] if ev["kind"] == "msg" else ev["task"] in mine):
                        print_event(ev, True)
                if ended and not lines:
                    break
                time.sleep(0.5)
                s = Store.peek(path)
        print(paint(f"\nThe run has ended: {s['status']}.", "bold"))
        if sys.stdin.isatty() and sys.stdout.isatty():
            input("Press Enter to close. ")
    except (KeyboardInterrupt, EOFError):
        pass
    return 0


def cmd_ui(args) -> int:
    root = repo()
    if live_info(root):
        raise Fail("a run is active: use the dashboard link it printed")
    dash = Dashboard(Store.open(pick_run(root, args.id)), config.load(root).run["port"], sharable=False)
    print(f"Dashboard (read-only): {dash.url}\nCtrl-C to close.")
    webbrowser.open(dash.url)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        pass
    return 0


def cmd_send(kind: str, text: str = "", attach=()) -> int:
    root = repo()
    info = live_info(root)
    if not info:
        raise Fail("no active run in this repo")
    if kind == "message" and not text.strip() and not attach:
        raise Fail("say what? For example: agentos say \"make it blue\"")
    names = files.split(attached(root, "-", attach))[1]
    try:
        ask(info, f"/api/{kind}", {"text": text, "files": names})
    except urllib.error.URLError as e:
        raise Fail(f"could not reach the run: {e}") from None
    print("sent")
    return 0


def cmd_clean(args) -> int:
    root = repo()
    ensure_idle(root)
    home = g.worktree_home(root, "x").parent
    branches = g.out(root, "for-each-ref", "--format=%(refname:short)", "refs/heads/agentos/").splitlines()
    trees = sorted(p for p in home.glob("*/*") if p.is_dir() and not p.name.startswith("running"))  # those only have notes in them
    sent = sorted(p for p in (root / files.PLACE).glob("*") if p.is_file())
    drawn = [p for n in ("sketches", "product") if (p := root / ".agentos" / n).is_dir()]
    if not branches and not trees and not sent and not drawn:
        print("nothing to clean")
        return 0
    more = [x for x, there in (("the copies of files you attached", sent), ("sketches and pictures of the product", drawn)) if there]
    print("This deletes agent branches and worktrees, including any work that hasn't landed" + "".join(f", and {x}" for x in more) + ":")
    for item in [*branches, *map(str, [*trees, *sent, *drawn])]:
        print(f"  {item}")
    if not args.yes and input("Delete them? [y/N] ").strip().lower() != "y":
        return 1
    for tree in trees:
        g.remove_worktree(root, tree)
    for b in branches:
        g.delete_branch(root, b)
    shutil.rmtree(home, ignore_errors=True)
    for p in sent:
        p.unlink(missing_ok=True)
    for p in drawn:
        shutil.rmtree(p, ignore_errors=True)
    return 0


# ---- setup ---------------------------------------------------------------------------------------

def cmd_init(args) -> int:
    root = repo()
    path = root / ".agentos" / "config.toml"
    if path.exists():
        print(f"kept    {path}")
    else:
        path.parent.mkdir(exist_ok=True)
        system.write(path, config.TEMPLATE)
        print(f"created {path} (local to this clone, never committed)")
    cfg = config.load(root)
    g.add_excludes(root, cfg.project["copy"])
    hooks(root, cfg)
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
    leaders = cfg.leaders()

    async def ping(agent):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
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
        role = "  <- orchestrator" if leaders[:1] == [name] else ""
        label = f"{name.ljust(8)} {a.model.ljust(20)} "
        if not a.enabled:
            print(label + paint("off", "dim") + role)
        elif name not in ready:
            print(label + paint(f"not installed: {' or '.join(a.cli)}", "yellow") + role)
        elif not cfg.allows(name) and name not in results:
            print(label + paint("not used, because you allow only others: agentos only", "dim") + role)
        elif name in results and not results[name].ok:
            bad += 1
            print(label + paint(f"{a.resolve_cli()}: {plain(results[name].error)[:300]}", "red") + role)
        else:
            print(label + paint(f"{a.resolve_cli()}: {'working' if results else 'installed'}", "green") + role)
    cfg.discover()
    if have := keys.saved():
        print(f"\nAPI keys added: {', '.join(keys.SERVICES[n].title for n in have)}")
    if cfg.extra:
        print(f"\nYou can also pick: {', '.join(cfg.extra)}")
    if not results:
        print("\nInstalled doesn't mean logged in: `agentos doctor --ping` sends each agent a tiny real request.")
    return 1 if bad or not ready else 0


def main() -> None:
    p = argparse.ArgumentParser(prog="agentos", description="One orchestrator model running a team of coding agents.")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="cmd", required=True, metavar="command")

    def leading(sp, more=""):
        sp.add_argument("-o", "--orchestrator", metavar="AGENT",
                        help="who orchestrates: an agent, vendor or model, e.g. astra, google, grok" + more)

    def racing(sp):
        sp.add_argument("--race", nargs="?", const="", metavar="HOW",
                        help="no plan: several models each build the whole first version at the same time, you take one, and the team goes on from there. How many (1 to 3), or which, e.g. opus,astra")

    def running(sp):
        leading(sp, ". Several with commas, e.g. opus,astra: the first one plans")
        sp.add_argument("--orchestrators", type=how_many, default=None, metavar="N",
                        help="how many orchestrators share the project, 1 to 5. auto (the default): the first one decides, and it's usually one")
        sp.add_argument("--lead", default="", metavar="WHO", help="with several orchestrators: which one leads the others, or none if they are equals. auto (the default): the first one decides")
        sp.add_argument("--panes", action="store_true",
                        help="a live terminal pane per agent, in tmux, zellij or cmux")
        sp.add_argument("--only", default="", metavar="AGENTS",
                        help="the agents it may use for this run, e.g. astra,opus,sonnet or \"not fable\". For every run: agentos only")
        sp.add_argument("--effort", default="", metavar="HOW",
                        help="how hard the models think in this run, e.g. \"opus max\" or \"opus xhigh, sonnet low\". For every run: agentos effort")
        sp.add_argument("-n", "--agents", type=int, default=0, metavar="N",
                        help="exactly this many agents; the orchestrator decides if left out")
        sp.add_argument("-t", "--time", type=minutes, help="time budget, e.g. 90m or 3h; wraps up when it runs out")
        sp.add_argument("-y", "--yes", action="store_true", help="start without asking you to approve the plan")
        sp.add_argument("-v", "--verbose", action="store_true", help="print everything the agents say and do")
        sp.add_argument("--share", nargs="?", const="wifi", choices=("wifi", "internet"), metavar="wifi|internet",
                        help="let teammates join from their own computers")
        sp.add_argument("--fresh", action="store_true", help="don't pick up a run that was cut off by a crash")
        sp.add_argument("--team", default="", metavar="NAME", help="start with a saved team, from `agentos packs`")
        sp.add_argument("--on", action="append", metavar="USER@COMPUTER", help="another computer of yours that takes work too, over SSH. Can be repeated")
        sp.add_argument("--no-open", action="store_true", help="don't open the dashboard in a browser")

    sp = sub.add_parser("run", help="plan and build something; without a goal, opens a window to talk to the orchestrator")
    sp.add_argument("goal", nargs="*", help="what to build")
    sp.add_argument("-f", "--file", action="append", help="read the goal from a file, such as the hackathon brief. PDFs and pictures work too. Can be repeated")
    racing(sp)
    running(sp)
    sp = sub.add_parser("simulate", help="try everything out with pretend agents: no account, no cost, a project of its own")
    sp.add_argument("goal", nargs="*", help="what to pretend to build; without it, opens the window")
    racing(sp)
    running(sp)
    sp = sub.add_parser("hackathon", help="win it: read what the event asks for, get ideas, let judges look, rehearse the demo, write the pitch",
                        description="Say what the event is about, and everything is planned around that: agentos hackathon https://its-page. Then one of these words: ideas (or: ideas about TOPIC), judges, "
                                    "prizes (which are within reach, and what the rules say), rehearse, show (on the day, the version that went well), online (the project at an address anyone can open), pitch, slides, "
                                    "video, questions (practise what the judges may ask), check (before you hand it in), auto (take these steps by itself, as far as possible), over (it's a project like any other again).")
    sp.add_argument("words", nargs="*", metavar="WORD", help="the event's address or what it says, or one of the words above. Without any: how it stands")
    sp.add_argument("-f", "--file", action="append", help="read what the event asks for from a file. Can be repeated")
    sp.add_argument("--ends", metavar="WHEN", help="when it has to be handed in, e.g. 18:00, \"2026-11-08 12:00\" or 24h")
    sp.add_argument("--name", help="what the event is called")
    sp.add_argument("--judged-on", metavar="WHAT", help="e.g. \"Originality 40, Technology 30, Impact 30\"")
    sp.add_argument("--jury", "--judges", action="append", metavar="WHO", help="who judges: how many, e.g. 5, or who they are, e.g. \"2 engineers, a doctor, an investor\", or one of them and what they look for, "
                    "e.g. \"doctor: is it safe for patients\". Can be repeated. 0 is the usual three again")
    sp.add_argument("--demo", type=float, metavar="MINUTES", help="how long you have to show your project")
    sp.add_argument("--build", type=int, default=0, metavar="N", help="for ideas: have this one built")
    sp.add_argument("--fix", action="store_true", help="for judges, prizes and rehearse: have the team do what came of the last one")
    sp.add_argument("--again", action="store_true", help="for rehearse: find out again how it starts. For pitch, slides and video: make it again")
    sp.add_argument("--newest", action="store_true", help="for show: the newest version, not the last one that went well in a rehearsal")
    sp.add_argument("--start", default="", metavar="COMMAND", help="for rehearse: how the project is started, if you know better")
    sp.add_argument("--setup", default="", metavar="COMMAND", help="with --start: what has to run once before")
    sp.add_argument("--address", default="", metavar="URL", help="with --start: where it can be opened, e.g. http://localhost:3000")
    sp.add_argument("--page", action="append", metavar="PATH", help="with --start: a page you show, e.g. /map. Can be repeated")
    running(sp)
    sp = sub.add_parser("only", help="which agents may be used in this project, e.g. only astra opus sonnet, only not fable, only all")
    sp.add_argument("which", nargs="*", metavar="AGENT", help="names, a vendor, or all; without any, shows how it is")
    sp = sub.add_parser("effort", help="how hard the models think in this project, e.g. effort opus max, effort sonnet=low astra=high, effort all usual",
                        description=f"How hard a model thinks: {config.either(config.EFFORTS)}, or usual, which is what its settings say. More takes longer and costs more. "
                                    "In a run, it can also be one orchestrator or agent, by its id from `agentos team`.")
    sp.add_argument("words", nargs="*", metavar="AGENT HOW", help="a name, a vendor or all, and how hard. Several one after another. Without any, shows how it is")
    sp = sub.add_parser("packs", help="saved teams, agents and settings: list, show, add, remove, or save the last run's team")
    sp.add_argument("do", nargs="?", choices=("add", "remove", "save", "show"))
    sp.add_argument("name", nargs="?", default="", help="its name. For add: a file, a web address, or one from the community")
    sp.add_argument("--about", default="", help="for save: what it's good for")
    sp.add_argument("-y", "--yes", action="store_true", help="add it without asking")
    sp = sub.add_parser("community", help="teams, agents and settings others have shared: list, add one, or share yours")
    sp.add_argument("do", nargs="?", choices=("add", "share"))
    sp.add_argument("name", nargs="?", default="")
    sp.add_argument("-y", "--yes", action="store_true", help="add it without asking")
    sp = sub.add_parser("export", help="write your agents and settings to a file, to use on another computer")
    sp.add_argument("file", nargs="?", default="agentos-setup.toml")
    sp.add_argument("--name", default="", help="what to call it")
    sp.add_argument("--team", default="", metavar="NAME", help="just this saved team instead")
    sp.add_argument("-y", "--yes", action="store_true", help="replace the file without asking")
    sp = sub.add_parser("import", help="add agents, settings or a team from a file or a web address")
    sp.add_argument("name", metavar="FILE")
    sp.add_argument("-y", "--yes", action="store_true", help="add it without asking")
    sp = sub.add_parser("health", help="how the project is doing: tests, linters, known holes, what is out of date. Uses no model")
    sp.add_argument("--last", action="store_true", help="show the last result instead of looking again")
    sp = sub.add_parser("maintain", help="have what `health` finds put right, on a branch that waits for you. Once, or by itself")
    sp.add_argument("--every", choices=("day", "week", "never"), help="have it run by itself")
    sp.add_argument("--at", default="03:17", metavar="HH:MM", help="for --every: when (default 03:17)")
    sp.add_argument("--day", default="Monday", choices=maintain.DAYS, metavar="WEEKDAY", help="for --every week (default Monday)")
    sp.add_argument("--accept", action="store_true", help="bring what was done into your branch")
    sp.add_argument("--decline", action="store_true", help="drop what was done")
    sp.add_argument("--scheduled", default="", help=argparse.SUPPRESS)
    sp.add_argument("-t", "--time", type=minutes, help="time budget (default: from the config, an hour)")
    sp.add_argument("-v", "--verbose", action="store_true")
    leading(sp)
    sp = sub.add_parser("pull-requests", help="open a pull request after every finished run of this project: on or off")
    sp.add_argument("how", nargs="?", choices=("on", "off"))
    sp = sub.add_parser("projects", help="all your projects on this computer, and how each is doing")
    sp.add_argument("--forget", default="", metavar="FOLDER", help="take one off the list")
    sub.add_parser("app", help="open AgentOS in its own window, starting with your projects")
    sp = sub.add_parser("desktop", help="put an AgentOS icon on your desktop")
    sp.add_argument("--remove", action="store_true", help="take it off again")
    sp = sub.add_parser("resume", help="continue a stopped, failed or partial run")
    sp.add_argument("id", nargs="?")
    running(sp)
    sp = sub.add_parser("say", help="message the orchestrator of the active run, or one or all of several")
    sp.add_argument("text", nargs="*")
    sp.add_argument("--to", default="", metavar="WHO", help="all, or who: an orchestrator by its part, id or number, or an agent by its id. Several with commas")
    sp.add_argument("-f", "--file", action="append", help="attach a file, such as a picture or a PDF. Can be repeated")
    sp = sub.add_parser("team", help="show the team, or change it: add ROLE, set ID, remove ID, add orchestrator, lead ID, connect ID ID, approve ID, decline ID")
    sp.add_argument("op", nargs="?", choices=("add", "set", "remove", "lead", "connect", "disconnect", "approve", "decline"))
    sp.add_argument("who", nargs="*", help="the new agent's role, or an existing one's id. \"orchestrator\" for one that leads. For lead: which orchestrator leads the others, none, or auto. "
                    "For connect: two orchestrators who talk to each other directly from now on, not only through the lead orchestrator. "
                    "For approve or decline: an agent that an orchestrator asks for, and a few words if you like")
    sp.add_argument("-m", "--model", help="which agent does the work: opus, astra, grok, ...")
    sp.add_argument("-e", "--effort", type=how_hard, metavar="HOW", help="how hard they think: low, medium, high, xhigh, max, or usual, which is as for everyone on that model")
    sp.add_argument("-b", "--brief", help="standing instructions for this agent")
    sp.add_argument("--led-by", default="", metavar="WHO", help="for an agent: the orchestrator who leads it. Several with commas share it")
    sp.add_argument("--part", metavar="NAME", help="for an orchestrator: its part of the project, e.g. Backend")
    sp.add_argument("--agents", metavar="IDS", help="for an orchestrator: the agents it leads, with commas")
    sp.add_argument("--only", metavar="AGENTS", help="for an orchestrator: what its agents may run on, e.g. astra,sonnet, or all")
    sp = sub.add_parser("share", help="let teammates join the active run from their own computers: wifi, internet or off")
    sp.add_argument("how", nargs="?", default="wifi", choices=("wifi", "internet", "off"))
    sp = sub.add_parser("talk", help="have agents talk to each other: ID ID \"TOPIC\"; alone, show everything that was said")
    sp.add_argument("words", nargs="*", metavar="ID ID TOPIC")
    sp = sub.add_parser("panes", help="open a live terminal pane per agent for the active run")
    sp.add_argument("kind", nargs="?", default="auto", choices=("auto", *MULTIPLEXERS))
    sp = sub.add_parser("watch", help="follow one agent's work in this terminal")
    sp.add_argument("member", nargs="?", help="who, from `agentos status`; everyone if left out")
    sp.add_argument("--run", metavar="ID", help="default: the latest run")
    sub.add_parser("stop", help="stop the active run (it can be resumed)")
    for name, text in (("land", "merge a run's finished work into your branch"),
                       ("status", "show how a run is going"), ("ui", "reopen the dashboard of a past run")):
        sub.add_parser(name, help=text).add_argument("id", nargs="?")
    sp = sub.add_parser("check", help="have the orchestrator test and review commits you haven't pushed yet")
    sp.add_argument("ref", nargs="?", default="HEAD")
    sp.add_argument("-v", "--verbose", action="store_true")
    leading(sp)
    sub.add_parser("pre-push", help="used by the git hook")
    sub.add_parser("init", help="write a config and the git hooks for this repo")
    sp = sub.add_parser("doctor", help="check which agents are available")
    sp.add_argument("--ping", action="store_true", help="send each agent a tiny request to prove it works")
    sp = sub.add_parser("checks", help="every check and test that ran, with the exact commit it ran on")
    sp.add_argument("id", nargs="?")
    sp = sub.add_parser("graph", help="the project's versions in a run, what each builds on, and which passed their checks")
    sp.add_argument("id", nargs="?")
    sp = sub.add_parser("rollback", help="take a run that hasn't landed back to an earlier version")
    sp.add_argument("commit", nargs="?", default="", help="from `agentos graph`; the last good one before the current if left out")
    sp.add_argument("--run", dest="id", metavar="ID", help="default: the latest run")
    sp = sub.add_parser("join", help="take part in a teammate's session with your own agents and accounts")
    sp.add_argument("link", help="the link they shared, in quotes")
    sp.add_argument("--agents", default="", help="which ones, e.g. opus,astra (default: all that are installed)")
    sp.add_argument("--name", default="", help="the name the team sees")
    sp.add_argument("-y", "--yes", action="store_true", help="don't ask first")
    sp.add_argument("--no-push", action="store_true", help="never push to GitHub from this computer")
    sp.add_argument("--no-open", action="store_true", help="don't open the browser")
    sp = sub.add_parser("connect", help="sign in to your agents and join a teammate's session, step by step")
    sp.add_argument("link", nargs="?", default="", help="the link they shared, in quotes")
    sp = sub.add_parser("keys", help="API keys for OpenAI, Gemini, Claude, Grok and other services: add or remove one, or list them")
    sp.add_argument("do", nargs="?", choices=["add", "remove"])
    sp.add_argument("service", nargs="?", default="", help=", ".join(keys.SERVICES))
    sp = sub.add_parser("memory", help="what is remembered about this project: decisions, who worked on it, earlier runs")
    sp.add_argument("--forget", default="", metavar="WHAT", help="the title of a decision or something learned, someone's id, or all")
    sp = sub.add_parser("clean", help="delete leftover agent branches and worktrees, and files you attached")
    sp.add_argument("-y", "--yes", action="store_true")

    system.setup_console()
    for sig in system.stop_signals():  # so that agents are always stopped with us
        signal.signal(sig, signal.default_int_handler)
    args = p.parse_args(sys.argv[1:] or ["run"])
    commands = {"hackathon": cmd_hackathon, "simulate": cmd_simulate, "only": cmd_only, "effort": cmd_effort, "packs": cmd_packs, "community": cmd_community, "export": cmd_export, "import": lambda a: add_pack(a.name, a.yes), "health": cmd_health,
                "maintain": cmd_maintain, "pull-requests": cmd_pulls, "projects": cmd_projects, "run": cmd_run, "resume": cmd_resume, "land": cmd_land, "status": cmd_status, "checks": cmd_checks, "graph": cmd_graph, "rollback": cmd_rollback, "join": cmd_join, "connect": cmd_connect, "keys": cmd_keys, "memory": cmd_memory, "ui": cmd_ui,
                "check": cmd_check, "panes": cmd_panes, "watch": cmd_watch, "team": cmd_team, "talk": cmd_talk, "share": cmd_share, "app": cmd_app, "desktop": cmd_desktop, "pre-push": cmd_pre_push,
                "init": cmd_init, "doctor": cmd_doctor, "clean": cmd_clean,
                "say": cmd_say, "stop": lambda a: cmd_send("stop")}
    try:
        sys.exit(commands[args.cmd](args))
    except (Fail, g.GitError, config.ConfigError, system.LaunchError, app.AppError, packs.PackError, maintain.ScheduleError, pulls.PullError) as e:
        sys.exit(f"agentos: {e}")
    except KeyboardInterrupt:
        sys.exit(130)
