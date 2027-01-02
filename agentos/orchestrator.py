"""The run loop: design a team, plan, fan out, test, review, merge, repeat until the goal is met.

The rule everything here serves: nothing reaches the user's branch unless the orchestrator has tested
and approved it. When it can't (rate limit, outage), work waits or fails. It is never waved through."""

from __future__ import annotations

import asyncio
import json
import os
import re
import secrets
import shlex
import time
from contextlib import suppress
from dataclasses import replace
from pathlib import Path

from . import gitops as g
from . import prompts as P
from . import faults, files, hackathon, notices, pulls, system
from .adapters import Result, Turn, run_agent
from .audit import manifest
from .config import EFFORTS, LEADERS, Agent, Config, ConfigError, change, fitting, nearest, set_efforts, settings, spoken
from .faults import RunFailed
from .hiring import Hiring, requests
from .leads import AUTO, MOST, NOBODY, Leads, Note, active, called, check_edit, edit_lead, edit_leads, head, listed, named, on_model, own_effort, set_effort
from .mainline import OUT, WANTED, Mainline, enter, listing, there
from .memory import Memory, Record, learned, merge, tidy
from .pins import EXTRA, Pins, Pointed, choice
from .pins import tidy as pin_of, what as pinpoint
from .place import agreed, head_start
from .race import Race
from .race import tidy as entry_of
from .sandbox import Sandbox, SandboxError, sweep
from .sight import WHOLE, Sight
from .talks import ALL, LEAD, OPEN, YOU, Talks

NOTHING = "no files changed"
AGAIN = ("go over it again", "", [])  # not a problem: it's in, and its agent looks at it once more while the others go on
SETTLE = 3  # minutes that the tests and the review of work that is in the product may still take
DROPPED = "dropped by the orchestrator"
NO_TIME, NO_MONEY = "out of time", "cost cap reached"
COOLDOWN = 600  # seconds to leave a rate-limited agent alone
CODE = frozenset(""".py .js .jsx .ts .tsx .mjs .cjs .vue .svelte .go .rs .java .kt .swift .m .rb .php .c .cc .cpp .h .hpp .cs
    .fs .sh .bash .ps1 .sql .lua .dart .scala .ex .exs .erl .clj .hs .ml .r .jl .zig .sol .ipynb""".split())
PAUSE = 5  # seconds before the first of those, and four times as long before each next one
BLIPS = 3  # times to try again when an agent's service can't be reached
REFUSED = 120  # seconds within which a service says that a model doesn't take an effort
THINKING = re.compile(r"effort|think|reason|hard|deep|thorough|careful|quick|fast|slow|cheap|\b(?:low|medium|high|max)", re.I)  # words for how hard a model thinks
TEST_FIXES = 2  # times the orchestrator may correct its own tests before the work goes back instead


class Store:
    """Run state on disk (.agentos/runs/<id>/) plus an in-memory event log the dashboard reads."""

    def __init__(self, path: Path, state: dict):
        self.path, self.state = path, state
        path.mkdir(parents=True, exist_ok=True)
        self.events: list[dict] = []
        log = path / "events.jsonl"
        if log.exists():
            for line in system.read(log).splitlines():
                try:
                    self.events.append(json.loads(line))
                except ValueError:  # cut off by a crash mid-write
                    pass
        self._log = log.open("a", encoding="utf-8")
        self.snapshot = ""
        self.save()

    @classmethod
    def open(cls, path: Path) -> "Store":
        return cls(path, cls.peek(path))

    @staticmethod
    def peek(path: Path) -> dict:
        return json.loads(system.read(path / "state.json"))

    def save(self) -> None:
        # Built on the loop thread and swapped in whole, so the server thread never sees a half-updated state.
        self.snapshot = json.dumps(self.state)
        tmp = self.path / "state.tmp"
        with tmp.open("w", encoding="utf-8", newline="\n") as f:
            f.write(self.snapshot)
            f.flush()
            os.fsync(f.fileno())  # or a power cut could leave an empty file behind the rename
        system.swap_in(tmp, self.path / "state.json")

    def close(self) -> None:
        self._log.close()

    @classmethod
    def note(cls, path: Path, **changes) -> None:
        """Change something about a run that is over."""
        tmp = path / "state.tmp"
        system.write(tmp, json.dumps({**cls.peek(path), **changes}))
        system.swap_in(tmp, path / "state.json")

    def event(self, kind: str, text: str, task: str = "", agent: str = "", lead: bool = False, **extra) -> dict:
        ev = {"n": len(self.events), "t": round(time.time(), 1), "kind": kind, "task": task,
              "agent": agent, "text": text[:12_000 if kind == "msg" else 4000], "lead": lead, **extra}
        self.events.append(ev)
        self._log.write(json.dumps(ev) + "\n")
        self._log.flush()
        return ev


def runs_dir(root: Path) -> Path:
    return root / ".agentos" / "runs"


def latest_run(root: Path) -> Path | None:
    """The run that was started last. By its own record of when, because ids from older versions have no year."""
    def started(path: Path) -> tuple[float, str]:
        try:
            return float(Store.peek(path)["created"]), path.name
        except (OSError, ValueError, KeyError, TypeError):
            return 0.0, path.name  # unreadable, so only if there is nothing better
    return max((p for p in runs_dir(root).glob("*") if (p / "state.json").exists()), key=started, default=None)


def usual(root: Path, cfg: Config) -> dict:
    """How this project is set up, started and checked, going by the last plan for it and the settings. For work that needs no plan of its own."""
    plan = {"conventions": "", "setup": "", "start": "", "verify": "", "lint": "", "coverage": ""}
    for path in sorted((p for p in runs_dir(root).glob("*") if (p / "state.json").exists()), reverse=True)[:20]:
        try:
            if known := Store.peek(path).get("plan"):
                plan |= {k: known.get(k, "") for k in plan}
                break
        except (OSError, ValueError, AttributeError):
            continue
    plan |= {k: cfg.project[k] for k in plan if cfg.project.get(k)}
    return {**plan, "lint": ""} if cfg.checks["lint"] == "off" else plan


def point_at(root: Path, s: dict, text: str, cfg: Config, by: str = "") -> None:
    """A run that is only for something the user has pointed at: it needs no plan and nobody's OK. Raises ValueError."""
    pin = {**pin_of(text), "n": 1, "by": by}
    s.update(goal=f"{pin['text'] or 'Show me something better.'}\n\n(About {pinpoint(pin)}, in the running product.)", plan={**usual(root, cfg), "summary": "", "talks": []}, pins=[pin], quick=True, status="running", approved=True)


def start_race(root: Path, s: dict, text: str, cfg: Config, by: str = "") -> None:
    """A run that begins with several whole versions instead of a plan. Whoever starts it has agreed to what these run. Raises ValueError."""
    r = entry_of(text)
    for name in r["on"]:
        cfg.use(cfg.find(name))
    s.update(goal=s["goal"] or r["text"], plan={**usual(root, cfg), "summary": "", "talks": []}, race={"many": r["many"], "on": [cfg.find(n) for n in r["on"]], "rest": ""}, status="running", approved=True)


def new_run_id() -> str:
    """Sorts by time, to the millisecond, and is never the same twice, also not on two computers sharing a repo."""
    now = time.time()
    return f"{time.strftime('%Y%m%d-%H%M%S', time.gmtime(now))}{int(now * 1000) % 1000:03}-{secrets.token_hex(6)}"


def unfinished(s: dict) -> bool:
    """Was this run cut off? Stopping one, or an error it could report, gives it an end."""
    return s.get("status") in ("planning", "approval", "running") and not s.get("ended")


def talked(s: dict) -> list[str]:
    """The conversation with the user in a run, a line for each thing that was said."""
    you = lambda c: f"{c['by']}, a teammate of the user" if c.get("by") else "The user"
    return [f"- {you(c) if c['who'] == YOU else 'The ' + called(s, c.get('boss', LEAD))}: {' '.join(c['text'].split())[:600]}" for c in s["chat"]]


def carried(s: dict) -> list[dict]:
    """The work that would be missing from the user's branch if someone went on from there after this run: what it merged, and what it took over itself."""
    if s["landed"]:
        return []
    return [*(s.get("onto") or ()), *([{"run": s["id"], "branch": s["integ"]}] if any(not c["undone"] for c in s.get("commits") or ()) else [])]


def go_on(s: dict, last: dict) -> None:
    """The user says what's next after a run. The new one knows what was said, has the files, and starts from the work that is there, also if it hasn't landed."""
    chat = [{**{k: c[k] for k in ("t", "who", "by", "files") if c.get(k)}, "text": c["text"][:4000], "name": called(last, c.get("boss", LEAD)) if c["who"] != YOU else ""} for c in last["chat"]]
    s["earlier"] = [*(last.get("earlier") or ()), {"id": last["id"], "t": last["created"], "goal": last["goal"][:6000], "by": last.get("by", ""), "chat": chat[-40:], "status": last["status"],
                                                   "result": (last["result"] or last["error"])[:4000], "landed": last["landed"], "name": called(last, head(last) or LEAD)}][-6:]
    s["after"], s["onto"] = last["id"], carried(last)
    s["was"] = {"team": [{k: m[k] for k in ("id", "role", "agent", "leads") if k in m} for m in last["team"] if not m.get("gone")], **{k: last.get(k) for k in ("lead", "leads", "head", "orchestrator")}}
    s["files"] = [*dict.fromkeys([*(last.get("files") or ()), *files.split(s["goal"])[1]])]


def ready_to_resume(s: dict) -> None:
    """Give everything that isn't finished another go."""
    for t in s["tasks"]:
        if t["status"] != "done" and t["error"] != DROPPED and not t.get("aside"):
            was = t["status"]
            enter(t, "pending")
            t.update(was=was, tried=[], revisions=0, conflicts=0, handovers=0, kept_branch="", blips=0, stays="")
    s["status"] = "running" if s["approved"] else "approval" if s["tasks"] else "planning"
    s.update(ended=None, error="")


def new_state(root: Path, goal: str, minutes: float | None, team=(), size: int = 0, leads=(), many: int = 1, head: str = AUTO, lines=()) -> dict:
    """`leads` are the orchestrators the user chose besides the first one, `many` is how many there have to be (0 = the first one decides),
    `head` who leads the others, and `lines` who talks to each other directly all the same."""
    run_id = new_run_id()
    return {
        "id": run_id, "goal": goal, "status": "planning", "created": time.time(),
        "deadline": time.time() + minutes * 60 if minutes else None, "ended": None,
        "base_branch": g.branch_name(root), "integ": f"agentos/{run_id}/main",
        "plan": None, "team": [*team], "size": size, "leads": [*leads], "many": many, "head": head, "lines": [*lines], "tasks": [], "orchestrator": "", "integration": None, "talks": [], "approved_sha": "", "checks": [], "round": 0, "cost": 0.0, "tokens": 0,
        "agents": {}, "chat": [], "approved": False, "result": "", "landed": "", "error": "",
    }


TAKEN = (LEAD, f"{LEAD}s", "lead", "main", YOU, ALL, "all")  # so no member can have these


def edit_team(team: list[dict], e: dict, models, leads=()) -> dict:
    """Apply one edit by the user: {"op": "add" | "change" | "remove", "id", "role", "model", "effort", "instructions", "leads"}.
    Returns the member. `leads` are the orchestrators after the first. Raises ValueError with a message for the user."""
    crew = [m for m in team if not m.get("gone")]
    check_edit(e, models)
    if (under := e.get("leads")) is not None:
        have = [LEAD, *(x["id"] for x in active(leads))]
        if not isinstance(under, list) or any(i not in have for i in under):
            raise ValueError(f"an agent can be led by {', '.join(have)}")
        under = [i for i in have if i in under]
    role = " ".join(str(e.get("role") or "").split())[:80]
    if e.get("op") == "add":
        if not role:
            raise ValueError("say what the new agent's role is")
        mid = base = slug(role)
        n = 2
        while mid in TAKEN or re.fullmatch(rf"{LEAD}-\d+", mid) or any(m["id"] == mid for m in team):
            mid, n = f"{base}-{n}", n + 1
        m = {"id": mid, "role": role, "agent": e.get("model") or next(iter(models)), "effort": "",
             "instructions": str(e.get("instructions") or "")[:4000], "by": "user", **({"leads": under, "fixed": True} if under else {})}
        set_effort(m, e.get("effort") or None)
        team.append(m)
        return m
    m = next((m for m in crew if m["id"] == e.get("id")), None)
    if not m:
        raise ValueError(f"nobody called {e.get('id')!r} is on the team")
    if e.get("op") == "remove":
        if len(crew) == 1:
            raise ValueError(f"{m['role']} is the only one left. Add someone else first")
        m["gone"] = True
    elif e.get("op") == "change":
        m.update({"role": role or m["role"], "agent": e.get("model") or m["agent"], "by": "user", **({"leads": under, "fixed": True} if under else {})})
        set_effort(m, e.get("effort"))
        if e.get("instructions") is not None:
            m["instructions"] = str(e["instructions"])[:4000]
        if under == []:  # before a run: left to the plan
            m.pop("leads", None)
            m.pop("fixed", None)
    else:
        raise ValueError("unknown edit")
    return m


def new_task(tid: str, title: str, prompt: str, **kw) -> dict:
    return {"id": tid, "title": title, "owner": "", "agent": "", "prompt": prompt, "depends_on": [], "files": [],
            "verify": "", "commit": title, "round": 0, "status": "pending", "error": "", "note": "", "session": None,
            "tried": [], "revisions": 0, "conflicts": 0, "handovers": 0, "fix": "", "spans": [], "kept_branch": "", "started": False,
            "after": [], "tests": None, "difficulty": "normal", "minutes": 0, "sent": 0, "cost": 0.0, "tokens": 0, "assigned": False, **kw}


GUESS = 15  # minutes, for a task without an estimate


def chains(tasks: list[dict]) -> tuple[dict[str, float], list[str]]:
    """For every open task: the minutes from its start until everything that waits for it is done, one after the other.
    And the longest such chain, which decides when the run can end at the earliest."""
    left = {t["id"]: t for t in tasks if t["status"] in OPEN}
    after = {i: [o["id"] for o in left.values() if i in {*o["depends_on"], *o.get("after", ())}] if not there(left[i]) else [] for i in left}  # nobody waits for what is in
    rest: dict[str, float] = {}

    def length(i: str, seen: frozenset) -> float:
        if i not in rest:
            rest[i] = still(left[i]) + max((length(n, seen | {i}) for n in after[i] if n not in seen), default=0)
        return rest[i]

    for i in left:
        length(i, frozenset((i,)))
    chain, at = [], max((i for i in left if not any(d in left for d in left[i]["depends_on"])), key=rest.get, default=None)
    while at and at not in chain:
        chain.append(at)
        at = max(after[at], key=rest.get, default=None)
    return rest, chain


def took(t: dict) -> float:
    """Minutes that agents have worked on it."""
    return sum((x["end"] or time.time()) - x["start"] for x in t["spans"]) / 60


def still(t: dict) -> float:
    """Minutes that it will need, as far as anyone knows."""
    return SETTLE if there(t) else max((t.get("minutes") or GUESS) - took(t), 1)


def needed(tasks: list[dict], hands: int) -> float:
    """Minutes until all of it is done, if it goes on like it did so far: the longest chain, or the whole work shared by those who do it."""
    done = [t for t in tasks if there(t) and t.get("minutes") and t["spans"]]
    pace = min(max(sum(map(took, done)) / sum(t["minutes"] for t in done), 0.5), 4) if done else 1
    own = [still(t) for t in tasks if t["status"] in OPEN and not there(t)]
    return pace * max(max(chains(tasks)[0].values(), default=0), sum(own) / max(hands, 1))


def overlap(a: dict, b: dict) -> bool:
    """Could they touch the same files? Yes, unless both say which are theirs."""
    if not a["files"] or not b["files"]:
        return True
    parts = lambda f: tuple(p for p in re.split(r"[/\\]+", f) if p not in ("", ".", "**", "*"))
    return any(x[:len(y)] == y or y[:len(x)] == x for x in map(parts, a["files"]) for y in map(parts, b["files"]))


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40].strip("-") or "task"


class Orchestrator(Leads, Hiring, Mainline, Sight, Pins, Race):
    def __init__(self, root: Path, cfg: Config, store: Store, on_event=lambda ev: None, auto_approve=False, helpers=None):
        self.helpers = helpers  # teammates' computers, if the session is shared
        self.root, self.cfg, self.store = root, cfg, store
        self.s = store.state
        self.on_event = on_event
        self.auto_approve = auto_approve
        self.agents = cfg.installed()  # what the team can run on, whoever's account it takes. Ours, where we have it
        self.lent: dict[str, dict[str, Agent]] = {}  # agent -> teammate -> theirs
        self.around: set[str] = set()  # teammates whose computers are connected
        self.machines: set[str] = set()  # those of them that are the host's own
        self.cooling: dict[str, float] = {}
        self.offline: dict[str, str] = {}
        self.jobs: dict[str, asyncio.Task] = {}
        self.returning: list[str] = []  # tasks whose agents have to correct something, and wait for a place
        self.ahead: dict[str, asyncio.Task] = {}  # what comes at the end and has begun already
        self.side: set[asyncio.Task] = set()  # steering conversations in progress
        self.going_on = False  # whether what comes after a first version is being found out
        self.inbox: asyncio.Queue = asyncio.Queue()
        self.rest: dict[str, float] = {}  # minutes of work waiting for each open task
        self.begin()
        self.lead_on()
        self.box = Sandbox(cfg.sandbox, self.s["id"], lambda kind, text: self.log(kind, text))
        self.s.setdefault("checks", [])
        self.s.setdefault("decisions", [])
        self.s.setdefault("cuts", [])  # when we asked to do less, because time is running out
        self.s.setdefault("marks", hackathon.passed(self.contest()))  # what has been said about the hackathon's end
        self.s.setdefault("files", files.split(self.s["goal"])[1])  # what people attached
        self.memory, self.record = Memory(root), Record(pretend=bool(self.s.get("simulated")))
        self.memory.runs = [{**r, "here": r.get("id") in {x["run"] for x in self.s.get("onto") or ()}} for r in self.memory.runs if r.get("id") != self.s["id"]]  # what was done before this one
        self.one_at_a_time = asyncio.Lock()
        self.home = g.worktree_home(root, self.s["id"])
        self.integ_wt = self.home / "main"
        self.warned_cost = False
        self.wants: dict[str, tuple[str, str, bool]] = {}  # of new members until they are hired: what the model called them, why it wants them, and whether the user asked for them
        self.s.setdefault("size", 0)
        self.s.setdefault("usage", [])
        self.s.setdefault("sessions", {})  # what each has used, for CLIs that only report the sum
        self.s.setdefault("hold", cfg.run["approve"] == "all" and not auto_approve)  # the user approves every merge
        self.s.setdefault("lead", {"agent": "", **{k: cfg.orchestrator[k] for k in ("effort", "effort_by", "instructions", "area", "only") if k in cfg.orchestrator}})
        if self.s.get("only_at", 0) <= cfg.only_at:  # else something was said about it during this run, and it still holds
            self.s.update(only=[*cfg.run["only"]], only_at=cfg.only_at)
        if self.s.get("efforts_at", 0) <= cfg.efforts_at:
            self.s.update(efforts={**cfg.efforts}, efforts_at=cfg.efforts_at)
        for name in [self.s["lead"]["agent"], self.s["orchestrator"], *(x[k] for x in self.s["leads"] for k in ("agent", "on")), *(n for x in [self.s["lead"], *self.s["leads"]] for n in x.get("only") or ()), *(m["agent"] for m in self.s["team"]), *self.s["only"]]:
            self.use(name)
        self.talks = Talks(self)
        self.watch()
        self.ready_to_point()
        self.patient = True  # wait for a rate-limited orchestrator instead of giving up
        self.main: asyncio.Task | None = None

    # ---- small helpers -------------------------------------------------------------------------

    def use(self, name: str) -> None:
        self.cfg.use(name)
        if (name not in self.agents or self.agents[name].lender) and name in self.cfg.agents and name in (have := self.cfg.installed()):
            self.agents[name] = have[name]

    def notice(self, text: str) -> None:
        """If the user names one of the other models their CLIs offer, it can be picked."""
        said = re.sub(r"[^a-z0-9.]+", "-", text.lower())
        for name in [n for n in self.cfg.extra if re.search(rf"(?<![\w.]){re.escape(n.lower())}(?![\w]|\.\d)", said)]:
            self.use(name)

    def pickable(self) -> list[str]:
        """What the user can put a member on."""
        return [n for n in [*(n for n in self.agents if not self.lost(n)), *self.cfg.extra] if self.allows(n)]

    # ---- which agents may be used ----------------------------------------------------------------

    def allows(self, name: str, leads=()) -> bool:
        """`leads` are orchestrators whose agents this is about: each can have a limit of its own."""
        return (not self.s["only"] or name in self.s["only"]) and (name in own if (own := self.own(leads)) else True)

    def staff(self, leads=()) -> list[str]:
        """Everything that is handed out goes to one of these: the agents there are, without those the user ruled out."""
        return [n for n in self.agents if self.allows(n, leads)]

    def able(self, leads=()) -> list[str]:
        """Those of them that can work right now."""
        return [n for n in self.staff(leads) if self.usable(n)]

    def may_lead(self, who: str = LEAD) -> list[str]:
        """Who can be this orchestrator, best first: whom the user put in charge, then the others they allow."""
        x, mine = self.lead(who), self.cfg.orchestrator["agent"]
        if x is self.s["lead"]:
            first, others = x["agent"] or ("" if mine == "auto" else self.cfg.find(mine)), self.cfg.leaders(self.s["only"])
        else:
            first = x["agent"] if x["by"] == "user" or self.allows(x["agent"]) else ""
            others = self.cfg.leaders(self.s["only"]) if self.cfg.orchestrator["fallback"] or not first else []
        names = [n for n in dict.fromkeys([first, *others]) if n in self.agents and (n == first or self.allows(n))]
        return names or [n for n in dict.fromkeys([*LEADERS, *self.agents]) if n in self.agents and self.allows(n)]  # the host has none, so a teammate's

    # ---- how hard they think ---------------------------------------------------------------------

    def tuned(self, a: Agent) -> Agent:
        """An agent, thinking as hard as the user wants its model to."""
        return replace(a.at(e), tuned=True) if (e := self.s["efforts"].get(a.name)) and a.levels() else a

    def levels(self, name: str) -> list[str]:
        """How hard a model can be told to think, on anyone's account."""
        have = {e for a in self.accounts(name) or [self.cfg.extra.get(name) or self.cfg.agents[name]] for e in a.levels()}
        return [e for e in EFFORTS if e in have]

    def effort(self, x: dict, name: str) -> str:
        """How hard an orchestrator or an agent is to think on this model, if that isn't up to the model."""
        return own_effort(x, name, self.s["efforts"])

    def set_efforts(self, new: dict, by: str = "", keep: bool = False) -> None:
        """How hard everyone thinks who runs on these models, from their next step on. Nothing = as usual. `keep` for the runs after this one too.
        Raises ValueError."""
        had, now = self.s["efforts"], {}
        for n, effort in new.items():
            a = self.agents.get(name := n if n in self.agents else self.cfg.find(str(n))) or self.cfg.extra.get(name) or self.cfg.agents[name]
            now[name] = fitting(a, effort, self.levels(name))
        if not (now := {n: e for n, e in now.items() if e != had.get(n, "")}):
            return
        self.s.update(efforts={n: e for n, e in {**had, **now}.items() if e}, efforts_at=set_efforts(self.root, self.cfg, now) if keep else time.time())
        self.log("team", f"{by or 'you'} said how hard they think: {listed(f'{n} at {spoken(e)}' for n, e in now.items())}", by=by)
        self.note_agents()
        self.store.save()

    def change_efforts(self, text: str, by: str) -> None:
        """{"opus": "max", "sonnet": ""}, from the window or the terminal."""
        try:
            self.set_efforts(json.loads(text), by, keep=True)
        except (ValueError, TypeError, AttributeError, ConfigError) as err:
            self.log("warn", f"how hard they think stays as it was: {err}")

    def said_efforts(self, raw, text: str, by: str) -> None:
        """The orchestrator understood that the user wants a model to think harder, or less hard. It holds for this run."""
        new = {str(x["model"]): "" if x["effort"] == "default" else x["effort"] for x in raw or ()}
        if not new or not (THINKING.search(text) or self.cfg.mentions(text, self.agents)):
            return
        try:
            self.set_efforts(new, by)
        except (ValueError, ConfigError) as e:
            self.log("warn", f"how hard they think stays as it was: {e}")

    def limit(self, names: list[str], by: str = "", keep: bool = False) -> bool:
        """Use only these agents from now on, or any of them if there are none. `keep` for the runs after this one too."""
        for n in names:
            self.use(n)
        if set(names) == set(self.s["only"]):
            return False
        if names and not any(n in self.agents for n in names):
            raise ValueError(f"none of {', '.join(names)} can work here, so there would be nobody left")
        self.s.update(only=[*names], only_at=time.time())
        if keep:
            self.cfg.limit(names, self.s["only_at"])
            change(self.root, only=[*names], only_at=self.s["only_at"])
        self.log("team", f"{by or 'you'} said which agents may be used: {f'only {listed(names)}' if names else 'all of them'}", by=by)
        for x in active(self.s["leads"]):
            if x["agent"] and x["by"] != "user" and not self.allows(x["agent"]):  # whom they put in charge themselves stays
                x["agent"] = self.cfg.closest(x["agent"], self.staff())
        for who in self.leads():
            if self.runs_on(who) and self.runs_on(who) not in (names := self.may_lead(who)):
                self.put_on(who, names[0])
                self.log("step", f"{names[0]} takes over as {self.called(who)}")
                self.swapped(who)  # also from one that is thinking
        self.note_agents()
        self.store.save()
        return True

    def said_only(self, names, text: str, by: str, who: str = "") -> None:
        """The orchestrator understood that the user limits which agents may be used. A teammate can only rule out more.
        Said to one orchestrator of several, `who`, it's about that one's agents."""
        names = [n for n in dict.fromkeys(map(str, names or [])) if n in self.agents or n in self.cfg.extra]
        had = self.lead(who).get("only") if who else self.s["only"]
        if by and had:
            names = [n for n in names if n in had]
        if not names or not self.cfg.mentions(text, self.agents):
            return
        if who:
            for n in names:
                self.use(n)
            self.lead(who)["only"] = [] if set(names) >= {*self.staff()} else names
            self.log("team", f"{by or 'you'} said which agents the {self.called(who)} may use: {f'only {listed(names)}' if self.lead(who)['only'] else 'all of them'}", by=by)
            return
        try:
            self.limit([] if set(names) >= {*self.agents} else names, by)
        except ValueError as e:
            self.log("warn", f"which agents may be used stays as it was: {e}")

    def ruled_out(self, leads=()) -> list[str]:
        return [n for n in self.agents if not self.allows(n, leads)]

    async def comply(self) -> None:
        """Take work away from agents that may not be used any more."""
        for m in self.crew():
            if not self.allows(m["agent"], self.led_by(m)):
                old, m["agent"] = m["agent"], self.cfg.closest(m["agent"], self.able(self.led_by(m)) or self.staff(self.led_by(m)))
                self.log("team", f"{m['role']} moves from {old} to {m['agent']}")
        for m in self.wanted():
            if not self.allows(m["agent"], self.led_by(m)):
                m["agent"] = self.cfg.closest(m["agent"], self.able(self.led_by(m)) or self.staff(self.led_by(m)))
        for t in self.s["tasks"]:
            if t["status"] in OPEN and not self.allows(t["agent"], self.led_by(self.member(t))):
                await self.release(t)
                if t["status"] in OPEN:
                    self.give(t, self.member(t))
        self.store.save()

    async def change_only(self, text: str, by: str) -> None:
        try:
            names = json.loads(text)
            self.limit([self.cfg.find(n) if n not in self.agents else n for n in names], by, keep=True)
        except (ValueError, TypeError, ConfigError) as err:
            self.log("warn", f"which agents may be used stays as it was: {err}")
            return
        await self.comply()

    def log(self, kind: str, text: str, task: str = "", agent: str = "", lead: bool = False, tell: tuple[str, str] | None = None, **extra) -> None:
        """`lead` marks what the orchestrator itself says and does, as opposed to a team member. If there are several, `boss` says which one it
        was, also for what happened in its part. `tell` makes it news."""
        if tell := tell or notices.about(kind, text, self.s, self.task(task)):
            extra["tell"] = tell
        who = extra.pop("boss", "") or self.boss(self.task(task))
        if self.several() and (lead or kind not in ("text", "tool", "out")):
            extra["boss"] = who
        self.on_event(self.store.event(kind, text, task, agent, lead, **extra))

    def message(self, sender: str, to: list[str], text: str, task: str = "", talk: str = "", by: str = "") -> None:
        """Something one of us said to another. Every one of these is shown to the user."""
        tell = notices.about("msg", text, self.s, to=to)
        self.on_event(self.store.event("msg", text, task, sender=sender, to=to, talk=talk, by=by, **({"tell": tell} if tell else {})))

    def rules(self, before: bool = True) -> str:
        """The conventions, plus what agents have settled between them since. And, unless they hear it anyway, what happened in this project `before`."""
        settled = self.talks.outcomes()
        decided = merge(self.memory.decisions, self.s["decisions"])
        return self.s["plan"]["conventions"] + (f"\n\nDecided for this project:\n{P.decided(decided)}" if decided else "") + (
            f"\n\nLearned in earlier runs of this project:\n{P.learned(self.memory.lessons)}" if self.memory.lessons else "") + (f"\n\nSettled since then (this wins where they differ):{settled}" if settled else "") + self.attached() + (
            f"\n\nWhat happened in this project before:\n{self.story(3500)}" if before and self.memory.runs else "")

    def story(self, most: int = 9000) -> str:
        """What everyone has to know who wasn't there from the start."""
        return P.story(self.memory.runs, most)

    def remember(self) -> None:
        """What later runs should know about this one."""
        s, files_ = self.s, {}
        if not s["tasks"]:
            return
        for c in self.versions():
            files_[c["task"]] = [*dict.fromkeys([*files_.get(c["task"], ()), *g.git(self.root, "diff", "--name-only", "-z", c["parent"], c["sha"], check=False).stdout.split("\0")])]
        try:
            self.memory = Memory(self.root)  # another run may have added to it meanwhile
            self.memory.keep(s, talked(s), {k: [n for n in v if n] for k, v in files_.items()})
        except OSError as e:
            self.log("warn", f"this run won't be remembered for the next one: {e.strerror or e}")

    def attached(self) -> str:
        if not self.s["files"]:
            return ""
        return (f"\n\nFiles the user attached, to open when they matter to your work: {', '.join(f'{files.PLACE}/{n}' for n in self.s['files'])}. "
                "Git ignores that folder: copy what the project needs to where it belongs, and never refer to the folder in code or tests.")

    def decide(self, raw) -> None:
        """Add to the choices everyone builds on."""
        if new := tidy(raw):
            self.s["decisions"] = merge(self.s["decisions"], new)
            for d in new:
                self.log("decision", f"decided: {d['title']}: {d['decision']}")

    def models(self, able=None) -> list[Agent]:
        """What the team can run on right now, and how each has done so far."""
        return [replace(self.tuned(self.agents[n]), record=self.record.says(n)) for n in (self.able() if able is None else able)]

    def submit(self, kind: str, text: str = "", by: str = "") -> None:
        """Input from the terminal or dashboard: approve, stop or message. Loop thread only.
        `by` is the teammate it came from, or nothing for the user whose computer this is."""
        if kind == "stop":
            if self.main:
                self.main.cancel()
            return
        if kind == "answer":
            return self.answer(text, by)
        if kind == "hold":
            return self.hold(text, by)
        if kind == "effort":
            return self.change_efforts(text, by)
        if kind == "team" and self.edit_lead(text, by):
            return  # done on the spot, so it also works while the orchestrator is thinking
        if kind == "message":
            self.s["files"] += [n for n in files.split(text)[1] if n not in self.s["files"]]
        if kind == "pin":
            self.pointed.set()
        self.inbox.put_nowait((kind, text, by))

    def edit_lead(self, text: str, by: str = "") -> bool:
        """The user changed an orchestrator, or who leads the others. False if this edit is about someone else."""
        try:
            e = json.loads(text)
            if e.get("op") == "head":
                self.put_ahead(str(e.get("id")), by)
                return True
            if e.get("op") == "line":
                self.connect([*map(str, e["ids"])], e.get("on") is not False, by=by)
                return True
            if e.get("op") == "add" or e.get("id") not in self.leads() or e.get("op") == "remove" and e["id"] != LEAD:
                return False
            self.lead_changed(e, f"{by or 'you'} changed", by)
        except (ValueError, TypeError, AttributeError, KeyError) as err:
            self.log("warn", f"the orchestrator wasn't changed: {err}")
        return True

    def lead_changed(self, e: dict, says: str, by: str = "") -> None:
        who, models = e["id"], [*(n for n in self.agents if not self.lost(n)), *self.cfg.extra]
        lead = edit_lead(self.s["lead"], e, models, self.s["leads"]) if who == LEAD else edit_leads(self.s, e, models)
        for n in [lead["agent"], *lead.get("only", ())]:
            self.use(n)
        if lead["agent"] and lead["agent"] != self.runs_on(who) and (who == LEAD or lead["on"]):
            self.put_on(who, lead["agent"])
            self.swapped(who)
        self.log("team", f"{says} the {self.called(who)}: {self.runs_on(who) or lead['agent'] or 'same model'}"
                         f"{' at ' + spoken(lead['effort']) if lead['effort'] or e.get('effort') is not None else ''}{', whose agents run on ' + listed(lead['only']) if e.get('only') else ''}", by=by)
        if isinstance(e.get("crew"), list) and self.several():
            self.leads_over(who, e["crew"])
        if e.get("only") is not None or e.get("crew") is not None:
            self.aside(self.comply())
        self.store.save()

    async def ask_lead(self, agent: Agent, turn: Turn, task: str, who: str = LEAD) -> Result | None:
        """One orchestrator turn. None if the user put another model in charge meanwhile."""
        turn_ = asyncio.create_task(self.call(agent, turn, task, **({"boss": who} if who != LEAD else {}), **({"hands": True} if not turn.readonly else {})))
        swap = asyncio.create_task(self.swap(who).wait())
        try:
            await asyncio.wait([turn_, swap], return_when=asyncio.FIRST_COMPLETED)
            return await turn_ if turn_.done() else None
        finally:
            turn_.cancel()
            swap.cancel()
            await asyncio.gather(turn_, swap, return_exceptions=True)

    def task(self, tid: str) -> dict | None:
        return next((t for t in self.s["tasks"] if t["id"] == tid), None)

    def set(self, t: dict, status: str, error: str = "") -> None:
        enter(t, status)
        t["error"] = error
        self.store.save()

    def minutes_left(self) -> float | None:
        return (self.s["deadline"] - time.time()) / 60 if self.s["deadline"] else None

    def out_of_time(self) -> bool:
        return bool(self.s["deadline"]) and time.time() >= self.s["deadline"]

    def contest(self) -> dict:
        """The hackathon this run is for, as far as the user has said."""
        return hackathon.EMPTY if self.s.get("kind") == "maintenance" else hackathon.event(self.root)

    def brief(self) -> str:
        """What the models hear about it."""
        return hackathon.brief(self.contest())

    def clock(self) -> float | None:
        """The minutes left, for whoever plans. When only the event's end sets them and that is hours away, the brief says it better."""
        left = self.minutes_left()
        return None if left and left > 180 and self.s.get("until") == "event" and self.brief() else left

    def tick(self) -> None:
        """Say when it's time to stop adding things, to rehearse, and to hand it in. And if the event's end sets this run's, keep to it."""
        if self.s.get("until") == "event" or not self.s["deadline"]:
            end = hackathon.until(self.contest(), self.s["created"])
            if end != self.s["deadline"]:
                self.s.update(deadline=end, until="event" if end else "")
                self.log("step", f"this run has until {hackathon.at(end)}, because of the hackathon" if end else "this run has no time limit any more")
        if m := hackathon.news(self.contest(), self.s["marks"]):
            self.log("step", f"{m['title']}. {m['text']}", tell=(notices.NEEDS, m["title"]))

    def pace(self) -> None:
        """When what is left won't be done in time, have the orchestrator cut it down while there is still something to choose.
        Otherwise the clock decides, and stops whatever happens to be unfinished."""
        s, left = self.s, self.minutes_left()
        if left is None or left < 3 or self.side or self.paused or len(s["cuts"]) > 1 or s["cuts"] and time.time() - s["cuts"][-1] < 600:
            return
        if not any(there(t) and t["spans"] for t in s["tasks"]) or not any(t["status"] == "pending" and not t["started"] for t in s["tasks"]):
            return  # no idea yet how fast it goes, or nothing left to drop
        need = needed(s["tasks"], min(len(self.crew()), max(self.cfg.run["max_agents"], s["size"])))
        if need > left + max(3, 0.15 * left):
            s["cuts"].append(time.time())
            self.log("step", f"what is left takes about {need:.0f} more minutes, and there are {left:.0f}. The orchestrator decides what to drop", tell=(notices.INFO, "Time is getting short"))
            self.aside(self.steer(dict.fromkeys([i for i in self.leads() if self.crew_of(i)] or [self.chair()], P.late(need, left)), quiet=True))  # each cuts its own part

    def over_budget(self) -> bool:
        cap = self.cfg.run["max_cost_usd"]
        return bool(cap) and self.s["cost"] >= cap

    # ---- whose account ---------------------------------------------------------------------------

    @staticmethod
    def key(a: Agent) -> str:
        """Limits and logins belong to an account, so this is what we remember them by."""
        return f"{a.name}@{a.lender}" if a.lender else a.name

    @staticmethod
    def whose(a: Agent) -> str:
        return f"{a.lender}'s {a.name}" if a.lender else a.name

    def accounts(self, name: str, by: str = "") -> list[Agent]:
        """Everyone's version of an agent: first of whoever asked for the work, then the host's, then other teammates'."""
        have = {**({"": self.agents[name]} if name in self.agents and not self.agents[name].lender else {}), **self.lent.get(name, {})}
        return [have[who] for who in dict.fromkeys([by, "", *sorted(self.machines), *sorted(have)]) if who in have]

    def up(self, a: Agent) -> bool:
        return self.key(a) not in self.offline and self.cooling.get(self.key(a), 0) <= time.time()

    def spread(self, name: str, t: dict) -> Agent | None:
        """Whose version does this task: like `choose`, but the host's own computers share the work between them."""
        first = self.choose(name, t.get("by", ""))
        if not first or first.lender and first.lender not in self.machines:
            return first
        mine = [a for a in self.accounts(name) if self.up(a) and (not a.lender or a.lender in self.machines)]
        if t["session"] and (same := next((a for a in mine if a.lender == t.get("on", "")), None)):
            return self.tuned(same)  # it remembers the work
        busy = [o.get("on", "") for o in map(self.task, self.jobs) if o is not t and o["agent"] == name and o["status"] == "running"]
        return self.tuned(min(mine, key=lambda a: (busy.count(a.lender) / a.max_parallel, not a.lender)))  # when it's equal, away from the one that also runs the tests

    def room(self, name: str) -> int:
        """How many of an agent can work at once, on all of the host's computers."""
        mine = [a for a in self.accounts(name) if a.lender in self.machines or not a.lender]
        return sum(a.max_parallel for a in mine if self.up(a)) or self.agents[name].max_parallel

    def choose(self, name: str, by: str = "") -> Agent | None:
        return next((self.tuned(a) for a in self.accounts(name, by) if self.up(a)), None)

    def usable(self, name: str) -> bool:
        return any(self.up(a) for a in self.accounts(name))

    def lost(self, name: str) -> bool:
        """Nobody can run it until someone does something about it."""
        return all(self.key(a) in self.offline for a in self.accounts(name))

    def meet_helpers(self) -> None:
        """Teammates' computers come and go during a run."""
        for h, here in self.helpers.list() if self.helpers else ():
            if h.own:
                self.machines.add(h.name)
            elif h.author:
                self.s.setdefault("authors", {})[h.name] = h.author
            if here == (h.name in self.around) and all(self.lent.get(n, {}).get(h.name) is a for n, a in h.agents.items()):
                continue
            for name, a in h.agents.items():
                self.lent.setdefault(name, {})[h.name] = a
                if name not in self.agents and (name not in h.more or name in self.s["only"]):
                    self.agents[name] = a
                if here:
                    self.offline.pop(self.key(a), None)
                else:
                    self.offline[self.key(a)] = f"{h.name}'s computer isn't connected"
            (self.around.add if here else self.around.discard)(h.name)
            self.log("team", f"{h.name} joined with {', '.join(n for n in h.agents if n not in h.more)}" if here
                     else f"{h.name}'s computer isn't connected any more", by=h.name)
            self.note_agents()
            self.store.save()

    def note_agents(self) -> None:
        busy = [t["agent"] for t in self.engaged()]
        self.s["agents"] = {
            n: {"model": a.model, "cli": a.resolve_cli(), "allowed": self.allows(n), "running": busy.count(n), "lent": sorted(w for w in self.lent.get(n, {}) if w in self.around),
                "state": "ready" if self.usable(n) else "offline" if self.lost(n) else "limited",
                "why": next((self.offline[self.key(x)] for x in self.accounts(n) if self.key(x) in self.offline), "")}
            for n, a in self.agents.items()}
        self.s["more"] = {n: a.model for n, a in self.cfg.extra.items()}
        self.s["thinks"] = {n: {"usual": a.effort, "levels": self.levels(n)} for n, a in {**self.cfg.extra, **self.agents}.items()}

    async def call(self, agent: Agent, turn: Turn, task: str = "", speaker: str = "", job: str = "", boss: str = "", hands: bool = False) -> Result:
        """Run one agent turn, record its cost and take the agent out of rotation if it can't work.
        `job` is what it was for, if it is neither a member's nor an orchestrator's own. `boss` is which orchestrator's, if not the first,
        and `hands` if it is an orchestrator that can run things and write files."""
        leading = turn.readonly or hands
        if self.s["deadline"] and not leading:
            turn.timeout = min(turn.timeout, max(60, self.s["deadline"] - time.time()))
        def emit(kind, text):
            if kind != "session":
                if not (speaker and kind == "text"):  # what they say is logged as a message
                    self.log(kind, text, task, agent.name, lead=leading and not speaker, **({"boss": boss} if boss else {}))
            elif not leading and (t := self.task(task)):  # remembered right away, so an interrupted task can pick up its session
                t["session"] = text

        if self.s["files"] and turn.cwd.is_relative_to(self.home):
            try:
                await asyncio.to_thread(files.hand_out, self.root, turn.cwd, self.s["files"])
            except OSError as e:
                self.log("warn", f"the attached files couldn't be copied for this agent: {e}", task, agent.name)
        own = next((a for a in self.accounts(agent.name) if a.lender == agent.lender), agent)  # where we keep what we learn about it
        if own.takes is not None and agent.effort in EFFORTS and agent.effort not in own.levels():
            agent = replace(agent, takes=own.takes, effort=own.at(agent.effort).effort)  # it has refused this since then
        began, wanted = time.time(), agent
        turn.before = tuple(self.s["sessions"].get(turn.session) or (0.0, 0))
        while True:
            r = await (self.helpers.run(agent, turn, emit) if agent.lender else run_agent(agent, turn, emit))
            if r.kind != faults.EFFORT or not agent.effort or r.tokens or time.time() - began > REFUSED:
                break  # else its model doesn't take this effort, and nothing was done yet, so it gets the nearest one that it may take
            left = [e for e in agent.levels() if e != agent.effort]
            agent = replace(agent, takes=left, effort=nearest(agent.effort, left) if left and agent.effort in EFFORTS else "")
        if agent is not wanted and r.kind != faults.EFFORT:  # that was it, so it's remembered
            own.takes = agent.takes
            if own.effort == wanted.effort or own.effort in EFFORTS and own.effort not in own.takes:
                own.effort = agent.effort
            self.log("warn", f"{self.whose(agent)} can't be told to think at {spoken(wanted.effort)}, so it goes on at {spoken(agent.effort)}", task, agent.name)
            self.note_agents()
        if agent.lender and agent.lender not in self.machines:  # they pay for it, so it doesn't count towards the host's limit
            lent = self.s.setdefault("lent", {})
            lent[agent.lender] = lent.get(agent.lender, 0) + r.cost
        else:
            self.s["cost"] += r.cost
        self.s["tokens"] += r.tokens
        if r.session and any(r.total):
            self.s["sessions"][r.session] = [*r.total]
        who = speaker or job or (boss or LEAD if leading else (self.task(task) or {}).get("owner", ""))
        self.spent(who, task, agent, r, time.time() - began)
        if t := self.task(task):
            t["cost"], t["tokens"] = t.get("cost", 0) + r.cost, t.get("tokens", 0) + r.tokens
        if r.limited:  # as long as the service says, within reason
            rest = COOLDOWN if r.fault.wait is None else min(max(r.fault.wait, 30), 6 * 3600)
            self.cooling[self.key(agent)] = time.time() + rest
            self.log("warn", f"{self.whose(agent)} is rate limited, resting it for {max(1, round(rest / 60))} min: {r.error[:300]}", task, tell=(notices.INFO, f"{self.whose(agent)} has reached its limit"), rest=round(rest), **r.fault.record())
        elif r.offline:
            self.offline[self.key(agent)] = r.error[:300]
            self.log("warn", f"{self.whose(agent)} is unavailable: {r.fault.advice}. {r.error[:300]}", task, tell=(notices.BAD, f"{self.whose(agent)} can't work"), **r.fault.record())
        self.note_agents()
        self.store.save()
        return r

    def spent(self, who: str, task: str, agent: Agent, r: Result, seconds: float) -> None:
        """Add a turn to what each did for each task, on which model and whose account."""
        key = {"who": who, "task": task, "agent": agent.name, "lender": agent.lender}
        u = next((u for u in self.s["usage"] if key.items() <= u.items()), None)
        if not u:
            self.s["usage"].append(u := {**key, "turns": 0, "failed": 0, "tokens": 0, "cost": 0.0, "seconds": 0.0})
        for k, n in {"turns": 1, "failed": int(not r.ok), "tokens": r.tokens, "cost": r.cost, "seconds": seconds}.items():
            u[k] = round(u[k] + n, 6)

    def score(self, t: dict, merged: bool) -> None:
        """Remember how the model on this task did."""
        mine = [u for u in self.s["usage"] if u["task"] == t["id"] and u["agent"] == t["agent"] and u["who"] in {x["owner"] for x in t["spans"]}]
        self.record.add(t["agent"], t, merged, (sum(u["tokens"] for u in mine), sum(u["cost"] for u in mine)))

    async def think(self, prompt: str, schema: dict, cwd: Path, task: str = "", who: str = "", hands: bool = False) -> dict:
        """Ask the orchestrator, moving down its fallback list on failure. If all that's wrong is a
        rate limit, wait for it to pass. If there are several: `who`, or whoever has the task.
        With `hands` it can also run things and write files there, and whoever asks cleans up after it."""
        errors = []
        while True:
            me = who if who in self.leads() else self.boss(self.task(task))  # it can be taken off meanwhile, and its work goes to another
            lead = self.lead(me)
            names = self.may_lead(me)
            swapped = False
            for name in names:
                if swapped:
                    break
                if not self.usable(name):
                    continue
                for attempt in range(BLIPS + 1):
                    if name != self.runs_on(me):
                        if self.runs_on(me):
                            self.log("step", f"{name} takes over as {self.called(me)}", task, boss=me)
                        self.put_on(me, name)
                    agent = self.choose(name).at(self.effort(lead, name))  # the host's if there is one, because this includes what decides about merging
                    r = await self.ask_lead(agent, Turn(prompt + self.among(me) + P.standing(self.s["lead"]["instructions"], me == LEAD), cwd, readonly=not hands,
                                                        schema=schema, autonomy=self.cfg.run["autonomy"], timeout=900), task, me)
                    if r is None:
                        swapped = True
                        break
                    if r.ok:
                        return {k: v for k, v in r.data.items() if k in schema["properties"]}  # what it wasn't asked for doesn't count
                    errors.append(f"{name}: {r.error[:400]}")
                    if not self.usable(name) or attempt and r.kind != faults.NETWORK:
                        break
                    if r.kind == faults.NETWORK:
                        await self.wait_out(name, attempt, task)
            if swapped:  # start over with whoever leads now
                continue
            back = [self.cooling[k] for n in names for a in self.accounts(n) if (k := self.key(a)) not in self.offline and self.cooling.get(k, 0) > time.time()]
            if not back or not self.patient or self.out_of_time():
                raise RunFailed("no orchestrator could answer.\n" +
                                ("\n".join(errors[-4:]) or (f"You allow only {listed(self.s['only'])}, and none of them can work right now." if self.s["only"] else "None is installed. Try `agentos doctor`.")))
            wait = max(0.0, min(back) - time.time()) + 0.1
            self.log("warn", f"waiting {wait / 60:.0f} min for an orchestrator: nothing is merged without its review", task)
            with suppress(TimeoutError):
                async with asyncio.timeout(wait):
                    await self.swap(me).wait()

    async def wait_out(self, name: str, attempt: int, task: str) -> None:
        pause = PAUSE * 4 ** attempt
        self.log("warn", f"{name} can't reach its service, trying again in {pause:.0f}s", task, fault=faults.NETWORK)
        await asyncio.sleep(pause)

    async def sh(self, cmd: str, wt: Path, what: str, task: str = "") -> tuple[bool, str]:
        """Run one of the project's own commands, and write down exactly which commit it ran on."""
        try:
            await self.box.ready()
        except SandboxError as e:
            raise RunFailed(str(e)) from None
        # HEAD is what was tested, unless files were lying around that aren't in it.
        sha, tree, loose = await asyncio.to_thread(g.where, wt)
        start = time.time()
        ok, tail = await self.box.run(cmd, wt, setup=what == "setup")
        if what != "setup":
            self.s["checks"].append({"t": round(start, 1), "what": what, "task": task, "command": cmd, "sha": sha, "tree": tree, "loose": loose,
                                     "ok": ok, "seconds": round(time.time() - start, 1), "container": self.box.image if self.box.exe else ""})
        return ok, tail

    # ---- planning ------------------------------------------------------------------------------

    def recruit(self, raw: list[dict], team: list[dict], who: str = "", names=None) -> tuple[list[dict], dict[str, str]]:
        """Turn the model's new team members into ours. Returns them, and how their ids changed. `who` is the orchestrator who hires them for
        its own part, if it isn't for everyone's. `names` says which orchestrators the model means, where those aren't our ids."""
        have, rename, new = {*TAKEN, *(m["id"] for m in team)}, {}, []
        team = [m for m in team if not m.get("gone") or m.get("asked") == "open"]
        for r in raw:
            mid = base = slug(str(r["id"]))
            if mid in have and next((m for m in team if m["id"] == mid and m["role"] == r["role"]), None):
                continue  # models like to repeat the existing team
            n = 2
            while mid in have or re.fullmatch(rf"{LEAD}-\d+", mid):
                mid, n = f"{base}-{n}", n + 1
            have.add(mid)
            rename[r["id"]] = mid
            self.wants[mid] = str(r["id"]), str(r.get("why") or ""), r.get("user_asked") is True
            model = str(r["model"])
            leads = [(names or {}).get(str(i), str(i)) for i in r.get("leads") or ()] if not who else [who]
            leads = [i for i in self.leads() if i in leads] if self.several() else []
            if model not in (staff := self.staff(leads)):
                model = next((n for n in staff if model.lower() in (n.lower(), self.agents[n].model.lower())), self.cfg.closest(model, staff))
                self.log("warn", f"{mid} was put on {r['model']!r}; using {model}")
            effort = r["effort"] if r["effort"] in EFFORTS else ""
            m = {"id": mid, "role": str(r["role"]), "agent": model, "effort": effort, "instructions": str(r["instructions"]), **({"leads": leads} if leads else {})}
            if old := self.memory.person(mid, m["role"]):
                m.update(instructions=m["instructions"].strip() or old["instructions"], back=old["tasks"])
            new.append(m)
        return new, rename

    def adopt(self, raw: list[dict], raw_team: list[dict], who: str = "", names=None) -> tuple[list[dict], list[dict]]:
        """Turn the model's tasks and team into ours, repairing what's safely repairable. `who` is the orchestrator who planned them for its
        own part, and then only its own agents can get them."""
        recruits, renamed = self.recruit(raw_team, self.s["team"], who, names)
        members = {m["id"]: m for m in [*(self.crew_of(who) if who else self.crew()), *(m for m in self.wanted() if not who or who in self.led_by(m)), *recruits]}
        if raw and not members:
            raise ValueError("the plan has no team")
        have = {t["id"] for t in self.s["tasks"]} | {"main", "qa", "integration"}  # worktrees that aren't a task's
        rename, new = {}, []
        for r in raw:
            tid = base = slug(str(r["id"]))
            if any(t["id"] == tid and t["prompt"].strip() == str(r["prompt"]).strip() for t in self.s["tasks"]):
                continue  # models like to repeat the existing plan
            n = 2
            while tid in have:
                tid, n = f"{base}-{n}", n + 1
            have.add(tid)
            rename[r["id"]] = tid
            owner = renamed.get(r["owner"], slug(str(r["owner"])))
            if owner not in members:
                owner = next(iter(members))
                self.log("warn", f"{tid} was given to {r['owner']!r}, who isn't on the team; using {owner}")
            new.append(new_task(
                tid, str(r["title"]) or tid, str(r["prompt"]), owner=owner, agent=members[owner]["agent"],
                depends_on=list(r["depends_on"]), files=[str(f) for f in r["files"]], verify=r["verify"],
                commit=r["commit"] or r["title"], round=self.s["round"]))
            t, model = new[-1], str(r.get("model") or "")
            t["difficulty"] = r["difficulty"] if r.get("difficulty") in ("easy", "normal", "hard") else "normal"
            t["minutes"] = min(max(int(r["minutes"]), 0), 600) if type(r.get("minutes")) in (int, float) else 0
            if self.several():
                self.place(t, members[owner], who or (names or {}).get(str(r.get("lead")), str(r.get("lead"))))
            if model in self.able(self.led_by(members[owner])):
                t["agent"] = model
            if r.get("ask_first") is True and not self.auto_approve:  # with --yes nobody may be there to answer
                t["hold"] = True
        for t in new:
            deps = [rename.get(d, d) for d in t["depends_on"]]
            t["depends_on"] = [d for d in dict.fromkeys(deps) if d in have - {"main", "qa", "integration", t["id"]}]
        # Existing tasks can't depend on new ones, so only the new ones can form a cycle.
        settled = {t["id"] for t in self.s["tasks"]}
        left = list(new)
        while left:
            ready = [t for t in left if set(t["depends_on"]) <= settled]
            if not ready:
                raise ValueError("circular dependencies between " + ", ".join(t["id"] for t in left))
            settled |= {t["id"] for t in ready}
            left = [t for t in left if t not in ready]
        return new, recruits

    # ---- the team ------------------------------------------------------------------------------

    def crew(self) -> list[dict]:
        return [m for m in self.s["team"] if not m.get("gone")]

    def load(self, m: dict) -> int:
        return sum(t["owner"] == m["id"] and t["status"] in OPEN and not there(t) for t in self.s["tasks"])

    def engaged(self) -> list[dict]:
        """The tasks whose agents can't start anything else yet. Once the work is in, that's only while they correct something about it."""
        return [t for t in map(self.task, self.jobs) if t["status"] == "running" or not there(t)]

    def at_work(self) -> list[dict]:
        """Those that take up a place. The others only wait for the user."""
        return [t for t in self.engaged() if t["status"] != "deciding"]

    def give(self, t: dict, m: dict) -> None:
        t["owner"], t["agent"], t["session"], t["tried"] = m["id"], m["agent"], None, []
        if self.boss(t) not in (leads := self.led_by(m)):  # whoever leads them takes the task over with them
            t["lead"] = leads[0]

    def rebalance(self, rest: dict[str, float]) -> None:
        """Someone with nothing left to do takes a task that could start now, if its owner is still busy with another."""
        working = self.engaged()
        busy, talking = {t["owner"] for t in working}, self.talks.busy()
        for m in self.crew():
            if self.load(m) or m["id"] in busy | talking or len(working) >= max(self.cfg.run["max_agents"], self.s["size"]):
                continue
            t = max((t for t in self.s["tasks"] if t["status"] == "pending" and t["id"] not in self.jobs and t["owner"] in busy - talking and not t["started"]
                     and not t.get("assigned") and self.boss(t) in self.led_by(m) and all(there(self.task(d)) for d in [*t["depends_on"], *t.get("after", ())])
                     and not any(overlap(t, o) for o in working)), key=lambda t: rest.get(t["id"], 0), default=None)
            if t:
                was = self.member(t)
                model = t["agent"] if t["agent"] != was["agent"] else m["agent"]  # one chosen for the task stays with it
                self.give(t, m)
                t["agent"] = model
                self.log("team", f"{m['role']} has nothing left to do and takes {t['title']} from {was['role']}, who is still busy", t["id"])

    async def interrupt(self, t: dict, why: str) -> None:
        """Stop work on a task for now. Its files and its agent's session stay, so it can carry on."""
        if job := self.jobs.pop(t["id"], None):
            job.cancel()
            await asyncio.gather(job, return_exceptions=True)
            if t["status"] in OPEN:  # else it finished while we were stopping it
                self.set(t, "pending", why)

    async def release(self, t: dict) -> None:
        """Take a task back from whoever is on it. The next one carries on from its files."""
        if there(t) and t.get("ours"):  # nobody is, as long as it's being tested and reviewed
            t["session"] = None
            return
        await self.interrupt(t, "handed over to someone else")
        if t["status"] in OPEN:
            t["session"] = None

    async def dismiss(self, m: dict) -> None:
        """Hand a departing member's open tasks to whoever has the least to do."""
        for t in self.s["tasks"]:
            if t["owner"] == m["id"] and t["status"] in OPEN:
                if t.get("race") and choice(t) and len(self.racing()) > 1:  # the others build one too, so nobody has to go on with this one
                    await self.put_aside([t], t["id"], f"{m['role']} was taken off the team")
                    continue
                await self.release(t)
                if t["status"] in OPEN:
                    heir = min(self.heirs(t), key=self.load)
                    self.give(t, heir)
                    self.log("team", f"{heir['role']} takes over {t['title']}", t["id"])

    async def switch(self, m: dict) -> None:
        """Move a member's open tasks to the model they're on now."""
        for t in self.s["tasks"]:
            if t["owner"] == m["id"] and t["status"] in OPEN and t["agent"] != m["agent"]:
                await self.release(t)
                if t["status"] in OPEN:
                    self.give(t, m)

    def share(self, m: dict) -> None:
        """If a member has nothing to do, give them a waiting task from whoever has the most."""
        waiting = [t for t in self.s["tasks"] if t["status"] == "pending" and t["id"] not in self.jobs and self.boss(t) in self.led_by(m) and not self.waits(t)]
        if self.load(m) or not waiting:
            return
        t = max(waiting, key=lambda t: self.load(self.member(t)))
        if self.load(self.member(t)) > 1:
            self.give(t, m)
            self.log("team", f"{m['role']} takes {t['title']}", t["id"])

    async def edit(self, text: str, by: str = "") -> None:
        """The user changed the team by hand. Whatever they do, every task keeps an owner."""
        try:
            e = json.loads(text)
            if e.get("op") == "add" and e.get("kind") == LEAD:
                return await self.add_lead(e, by)
            if e.get("op") == "remove" and e.get("id") in self.leads():
                return self.drop_lead(e, f"{by or 'you'} took one orchestrator off", by)
            old = next(({**m, "leads": self.led_by(m)} for m in self.crew() if m["id"] == e.get("id")), {})
            m = edit_team(self.s["team"], {**e, "leads": e.get("leads") or None}, self.pickable(), self.s["leads"])
            if self.several() and not m.get("leads"):
                m["leads"] = [self.spare()]
            self.use(m["agent"])
        except (ValueError, KeyError, TypeError, AttributeError) as err:
            self.log("warn", f"the team wasn't changed: {err}")
            return
        if e["op"] == "change":
            if (leads := self.led_by(m)) != old["leads"]:
                m["leads"] = old["leads"]
                self.put_under(m, leads)
                await self.comply()
            if leads == old["leads"] or any(m[k] != old[k] for k in ("role", "agent", "effort", "instructions")):  # else that is all they changed
                self.log("team", f"{by or 'you'} changed {m['role']}: {m['agent']}{' at ' + spoken(m['effort']) if m['effort'] or e.get('effort') is not None else ''}", by=by)
            await self.switch(m)
        else:
            self.s["size"] = len(self.crew())  # they decide how many there are from now on
        if e["op"] == "remove":
            self.log("team", f"{by or 'you'} took {m['role']} off the team", by=by)
            await self.dismiss(m)
        elif e["op"] == "add":
            self.log("team", f"{by or 'you'} added {m['role']}, on {on_model(self.s, m, m['agent'])}", by=by)
            self.store.save()
            if self.s["plan"] and not self.racing():  # else they get something to do once there is a first version
                await self.steer(
                    f"I added {m['role']} (id {m['id']}, on {m['agent']}) to the team. {m['instructions']}\nGive them useful "
                    "work now: hand over pending tasks with `assign`, or add tasks for what is missing or could be better. "
                    "Don't cancel anything, and don't add or remove anyone else.", quiet=True, who=self.led_by(m)[0])
                self.share(m)
        self.store.save()

    def planned(self, talks: list[dict], names: dict) -> list[dict]:
        """The plan's conversations, without any that can't take place. `names` are what the plan calls the orchestrators."""
        crew, out = {*(m["id"] for m in self.crew()), *(self.leads() if self.several() else ())}, []
        for t in talks:
            ids = [i for i in dict.fromkeys(names.get(str(m), slug(str(m))) for m in t["members"]) if i in crew]
            if len(ids) > 1 and t["topic"].strip():
                out.append({"members": ids, "topic": t["topic"].strip(), "by": self.chair()})
        return out

    def meet(self, text: str) -> None:
        """The user wants some agents to talk. Before the start, it waits until the team starts."""
        try:
            e = json.loads(text)
            ids, topic = self.talks.resolve(e["members"], e["topic"])
        except (ValueError, KeyError, TypeError) as err:
            self.log("warn", f"no conversation was started: {err}")
            return
        if self.s["status"] == "approval":
            self.s["plan"]["talks"].append({"members": ids, "topic": topic, "by": YOU})
            self.log("team", "their conversation comes first when the team starts")
            self.store.save()
        else:
            self.talks.start(ids, topic, YOU)

    async def make_plan(self, feedback: str = "", by: str = "") -> None:
        self.s["status"] = "planning"
        self.log("step", "replanning" if feedback else "planning")
        self.notice(f"{self.s['goal']} {feedback}")
        self.store.save()
        previous = json.dumps({**self.s["plan"], **({"leads": active(self.s["leads"]), "head": self.head() or NOBODY, "own_part": self.s["lead"].get("area", "")} if self.several() else {}), "tasks": [
            {k: t[k] for k in ("id", "title", "owner", "lead", "prompt", "depends_on", "files", "verify") if k in t}
            for t in self.s["tasks"]], "team": self.crew()}, indent=1) if self.s["plan"] else None
        chosen = [m for m in self.s["team"] if m.get("gone") or m.get("by") == "user"]
        size = max(self.s["size"], sum(not m.get("gone") for m in chosen)) if self.s["size"] else 0
        leads, open_ = [x for x in active(self.s["leads"]) if x["by"] == "user"], "orchestrat" in feedback.lower()  # what they say now can change everything about it
        many, top = 0 if open_ else self.s["many"], AUTO if self.s.get("headless") else self.s["head"]
        more, names = many != 1 or bool(leads), {}  # else there is one, and nothing to say about it
        after = P.onward(not self.s.get("onto")) if self.s.get("after") else ""
        for attempt in range(2):
            schema = P.hiring(P.PLAN, self.staff(), [*self.agents, *self.cfg.extra])
            if previous or after:
                schema = P.replying(schema, bool(self.s.get("onto")))
            data = await self.think(P.plan(self.s["goal"], self.models(), self.cfg.run["max_agents"], self.clock(),
                                           self.cfg.project, feedback, previous, chosen, size, self.memory, self.cfg.run["spend"], self.ruled_out(), self.brief(),
                                           P.sharing(many, MOST, leads, top, self.s["lead"].get("area", "")) if more else "", after, self.talked_about(feedback) if previous else ""),
                                    P.leading(schema, self.staff()) if more else schema, self.integ_wt)
            self.said_only(data.get("allow"), feedback or self.s["goal"], by)
            self.said_efforts(data.get("efforts"), feedback or self.s["goal"], by)
            await self.comply()
            if (says := str(data.get("reply", "")).strip()) and not data["tasks"]:  # it was a question, or there is nothing to build
                self.s["status"] = "approval" if previous else "answered"
                return self.chat("orchestrator", says)
            if data.get("start_over") and self.s.get("onto"):
                self.start_over()
            try:
                old = self.s["tasks"], self.s["team"], self.s["leads"], self.s["head"]
                self.s["tasks"], self.s["team"] = [], [*chosen]
                if more:
                    self.s["leads"], names = self.appoint(data.get("leads"), leads, (many or MOST) - 1 - len(leads))
                    if open_:  # whom they didn't name again is gone
                        self.s["leads"] = [x for x in self.s["leads"] if x["id"] in names.values()]
                    if top == AUTO or open_:
                        said = str(data.get("head"))
                        self.s["head"] = NOBODY if said == NOBODY else names.get(said, said if said in self.leads() else LEAD)
                    chosen = self.s["team"] = [m if m.get("fixed") else {k: v for k, v in m.items() if k not in ("leads", "placed")} for m in chosen]
                tasks, team = self.adopt(data["tasks"], data["team"], names=names)
                if not tasks:
                    raise ValueError("the plan has no tasks")
                if not attempt and not previous and many > len(self.leads()):
                    raise ValueError(f"the user wants exactly {many} orchestrators, counting you, and this has {len(self.leads())}. Name the others in `leads`")
                break
            except (ValueError, KeyError, TypeError) as e:
                self.s["tasks"], self.s["team"], self.s["leads"], self.s["head"] = old
                if attempt:
                    raise RunFailed(f"the plan was unusable: {e}") from None
                feedback = f"{feedback}\nThe plan was rejected: {e}".strip()
        used = {t["owner"] for t in tasks}
        for t in tasks:
            t["by"] = self.s.get("by", "")
            if (was := next((o for o in old[0] if o["id"] == t["id"]), None)) and "hold" in was:
                t["hold"] = was["hold"]
        self.s["tasks"], self.s["team"] = tasks, [*chosen, *(m for m in team if m["id"] in used)]
        if more:
            self.fill(many, top == AUTO and not open_)
            self.s["headless"] = top == AUTO  # the user left it open, so it is again if they change something about the plan
            if not self.several():
                self.s["head"] = top if top in (NOBODY, LEAD) else AUTO
            elif not self.s["lead"].get("area") and self.crew_of(LEAD):
                self.s["lead"]["area"] = named(self.s["leads"], LEAD, data.get("own_part"))
            if self.s["many"]:
                self.s["many"] = len(self.leads())
            self.link(data.get("lines"), names)
        if size and not previous:  # what the user says while replanning can change the number again
            while len(self.crew()) > size:
                extra = min((m for m in self.crew() if m.get("by") != "user"), key=self.load)
                self.s["team"].remove(extra)
                await self.dismiss(extra)
        for m in self.crew():
            self.share(m)
        self.s["size"] = len(self.crew()) if size else 0
        self.s["plan"] = {"summary": data["summary"], "conventions": data["conventions"],
                          "setup": self.cfg.project["setup"] or data["setup"], "start": self.cfg.project["start"] or str(data.get("start") or "").strip(),
                          "verify": self.cfg.project["verify"] or data["verify"],
                          "lint": (self.cfg.project["lint"] or data.get("lint", "")) if self.cfg.checks["lint"] != "off" else "",
                          "coverage": self.cfg.project["coverage"] or data.get("coverage", ""), "talks": self.planned(data["talks"], names)}
        self.s["decisions"] = tidy(data["decisions"])
        self.s["critical"] = chains(tasks)[1]
        self.s["status"] = "approval"
        if says:
            self.chat("orchestrator", says)
        self.store.save()
        self.log("plan", data["summary"])

    async def approval(self) -> None:
        while not self.auto_approve:
            kind, text, by = await self.inbox.get()
            if kind == "approve":
                if by:
                    self.log("team", f"{by} approved the plan", by=by)
                break
            if kind == "team":
                await self.edit(text, by)
                continue
            if kind == "only":
                await self.change_only(text, by)
                continue
            if kind == "talk":
                self.meet(text)
                continue
            if kind == "rollback":
                continue  # there is nothing to go back to yet
            if kind == "pin":
                self.point(text, by)
                continue
            self.chat("you", text, by)
            who, leads, said = self.addressed(text)
            if who:
                await self.pass_on(who, said, by)
                if not leads:
                    continue
            if leads and LEAD not in leads:  # there is one plan, and the first one makes it
                said = f"(This is for the part of {listed(leads)}.) {said}"
            try:
                await self.make_plan(self.signed(said, by), by)
            except RunFailed as e:
                self.s["status"] = "approval"
                self.chat("orchestrator", f"I couldn't replan, so the previous plan stands: {e}")
        self.s["approved"] = True

    # ---- running tasks -------------------------------------------------------------------------

    def chat(self, who: str, text: str, by: str = "", boss: str = LEAD, **more) -> None:
        """Between you and an orchestrator. `boss` is which one, if there are several."""
        text, names = files.split(text)
        extra = {**more, **({"files": names} if names else {})}
        self.s["chat"].append({"t": time.time(), "who": who, "text": text, "by": by, **extra, **({"boss": boss} if boss != LEAD else {})})
        self.log("chat", f"{who}: {text}", by=by, boss=boss, **extra,
                 **({"tell": (notices.REPLY, f"The {self.called(boss)} answered")} if who == LEAD and self.several() else {}))
        self.store.save()

    def member(self, t: dict) -> dict:
        return next(m for m in self.s["team"] if m["id"] == t["owner"])

    def pick(self, t: dict) -> str | None:
        """A model free to do this task now: the member's own, else a stand-in if that can't work.
        None if there isn't one, or the member is busy with another task."""
        group = (t.get("way") or {}).get("group")  # one agent shows several ways at the same time, each on another model
        if any(o["owner"] == t["owner"] and not (group and (o.get("way") or {}).get("group") == group) for o in self.engaged()):
            return None
        busy = [o["agent"] for o in self.at_work()]

        def free(n):
            return busy.count(n) < self.room(n)

        able = self.able(self.led_by(self.member(t)))
        if t["agent"] in able and t["agent"] not in t["tried"]:
            return t["agent"] if free(t["agent"]) else None
        return next((n for n in able if n not in t["tried"] and free(n)), None)

    def launch(self) -> None:
        if self.paused:
            return
        rest, self.s["critical"] = chains(self.s["tasks"])
        self.rest = rest
        self.start_ready(rest)
        if self.jobs:
            self.rebalance(rest)
            self.start_ready(rest)

    def start_ready(self, rest: dict[str, float]) -> None:
        """Start what can start. What the most work is waiting for goes first."""
        self.settle_rest()
        talking, most = self.talks.busy(), max(self.cfg.run["max_agents"], self.s["size"])
        for t in sorted(self.s["tasks"], key=lambda t: (not t.get("pin"), -rest.get(t["id"], 0))):  # what the user has pointed at is waited for
            if t["status"] != "pending" or t["id"] in self.jobs or t["owner"] in talking:
                continue
            deps = [self.task(d) for d in t["depends_on"]]
            if dead := [d["id"] for d in deps if d["status"] in ("failed", "cancelled", "blocked") and not there(d)]:
                self.set(t, "blocked", f"needs {', '.join(dead)}")
                self.log("warn", f"blocked: needs {', '.join(dead)}", t["id"])
                self.keep_partial(t)
                continue
            if any(o["status"] in OPEN and not there(o) for o in map(self.task, t.get("after", ())) if o):
                continue
            if not all(map(there, deps)) or self.leaving & self.jobs.keys() & {d["id"] for d in deps} or len(self.at_work()) >= most + EXTRA * bool(t.get("pin")) or self.waits(t):
                continue
            if all(self.lost(n) or n in t["tried"] for n in self.staff(self.led_by(self.member(t)))):
                self.set(t, "failed", t["error"] or "no agent left that can take this")
                self.score(t, False)
                self.log("error", f"failed: {t['error']}", t["id"])
                self.see_off(t)
                continue
            if name := self.pick(t):
                if name != t["agent"]:
                    self.log("step", f"{t['owner']} moves from {t['agent']} to {name}", t["id"], name)
                    t["agent"], t["session"] = name, None
                enter(t, "running")
                self.jobs[t["id"]] = asyncio.create_task(self.run_task(t))

    def settle_rest(self) -> None:
        """What was being tested and reviewed when it was interrupted goes on. That needs no agent."""
        for t in self.s["tasks"]:
            if t["status"] == "pending" and t["id"] not in self.jobs and there(t) and t.get("ours") and not t.get("told"):
                enter(t, "reviewing")
                self.jobs[t["id"]] = asyncio.create_task(self.run_task(t))

    async def hand_over(self, t: dict, reason: str, detail: str, m: dict | None) -> None:
        """A task that keeps failing gets a fresh start, with whoever the orchestrator thinks will get it to pass."""
        self.set(t, "reviewing")
        if not m:
            self.score(t, False)
        old, model, advice = (t["owner"], t["agent"]), "", ""
        who = self.boss(t)
        able = self.able([who])
        if not m:
            history = "\n".join(f"- {x['owner']} on {x['agent']}, {(x['end'] or time.time()) - x['start']:.0f}s" for x in t["spans"])
            try:
                d = await self.think(P.handover(self.s["goal"], self.rules(), t, self.s["team"], self.s["tasks"],
                                                self.models(able), reason, detail, history, self.must_ask(who)),
                                     P.choosing(able, self.heirs(t)), self.home / t["id"], t["id"])
                if d["finished"] and reason == NOTHING:  # there is nothing to merge, so nothing gets past the checks
                    self.log("review", f"nothing left to do: {d['advice']}", t["id"])
                    self.finish(t)
                    return
                m = next((m for m in self.heirs(t) if m["id"] == d["owner"]), None)
                if (role := d["role"].strip()) and (not self.refused(role) if self.must_ask(who) else not self.s["size"]):
                    new, _ = self.recruit([{"id": role, "role": role, "model": d["model"], "effort": "default", "instructions": d["brief"]}], self.s["team"], who if self.several() else "")
                    if new and self.must_ask(who):
                        m = new[0]
                        self.request(who, m, f"\"{t['title']}\" isn't passing, and nobody here has the skill it needs.")
                    elif new:
                        m = new[0]
                        self.s["team"].append(m)
                        self.log("team", f"{m['role']} joins the team, on {m['agent']}: nobody here had the skill this needs", t["id"])
                model, advice = d["model"] if d["model"] in able else "", d["advice"].strip()
            except RunFailed as e:
                self.log("warn", f"the orchestrator couldn't decide who continues: {e}", t["id"])
            if not m:  # someone else if there is anyone, and in any case another model
                m = min((m for m in self.heirs(t) if m["id"] != old[0]), key=self.load, default=self.member(t))
                model = next((n for n in able if n != old[1]), "") if m["agent"] == old[1] else ""
        self.give(t, m)
        t["agent"] = model or m["agent"]
        t["handovers"] = t.get("handovers", 0) + 1
        t["revisions"] = t["conflicts"] = 0
        t["sent"] = 0
        t["fix"] = P.fix(reason, detail, there(t)) + (f"\n\n# Advice from the orchestrator\n{advice}" if advice else "")
        if not self.waits(t):
            self.log("team", f"{'gets a fresh start with' if m['id'] == old[0] else 'goes to'} {m['role']}, on {t['agent']}, because it isn't passing yet", t["id"])
            self.message(self.boss(t), [m["id"]], f"Please get \"{t['title']}\" to pass. {reason[0].upper() + reason[1:]}.\n\n{advice or detail}", t["id"])
        self.set(t, "pending", reason)

    def others_open(self, t: dict) -> list[str]:
        """Tasks whose work isn't in yet, unless they are themselves waiting for this one, or for the user to pick one of them."""
        waiting = {t["id"], *(o["id"] for o in self.s["tasks"] if choice(o) or there(o))}
        while more := {o["id"] for o in self.s["tasks"] if o["status"] in OPEN and o["id"] not in waiting
                       and waiting & {*o["depends_on"], *o.get("after", ())}}:
            waiting |= more
        return [o["id"] for o in self.s["tasks"] if o["status"] in OPEN and o["id"] not in waiting]

    def branch(self, t: dict) -> str:
        return f"agentos/{self.s['id']}/{t['id']}"

    def keep_partial(self, t: dict) -> None:
        """Save unfinished work on the task's branch and drop its worktree."""
        wt = self.home / t["id"]
        if not wt.exists():
            return
        try:
            g.collapse(wt, self.branch(t), self.s["integ"])
            if g.out(wt, "diff", "--stat", f"{self.s['integ']}...HEAD"):
                t["kept_branch"] = self.branch(t)
        except g.GitError as e:
            self.log("warn", f"could not save partial work, left it in {wt}: {e}", t["id"])
            return
        self.clear(wt)
        if not t["kept_branch"]:
            g.delete_branch(self.root, self.branch(t))
        self.store.save()

    async def prepare(self, wt: Path, branch: str, start: str, task: str = "") -> None:
        if g.add_worktree(self.root, wt, branch, start):
            g.copy_files(self.root, wt, self.cfg.project["copy"])
            if self.s["plan"] and (setup := self.s["plan"]["setup"]):
                await self.to_the_end(head_start, self.root, wt, setup, self.box)
                ok, tail = await self.sh(setup, wt, "setup")
                if not ok:  # expected before the scaffold exists
                    self.log("warn", f"setup command failed, carrying on: {tail[-300:]}", task)

    def first_prompt(self, t: dict) -> str:
        if t.get("race"):
            return self.brief_for(t)
        notes = [f"## {d['title']}\n{d['note']}" for d in map(self.task, t["depends_on"]) if d["note"]]
        earlier = [f"## {o['title']}\n{o['note']}" for o in self.s["tasks"] if o["owner"] == t["owner"] and there(o) and o is not t
                   and o["note"] and o["id"] not in t["depends_on"]]
        if old := self.memory.person(t["owner"], self.member(t)["role"]):  # they were here in an earlier run
            earlier = [f"## {w['title']} (in an earlier run)\n{w['note']}" for w in old["work"] if w["run"] != self.s["id"]] + earlier
        siblings = [o["title"] for o in self.engaged() if o is not t]
        done = [f"{o['title']}, by the {self.member(o)['role']}" for o in self.s["tasks"] if there(o) and o["owner"] != t["owner"] and o["id"] not in t["depends_on"]]
        return P.worker(self.s["goal"], self.rules(before=False), self.member(t), t, notes, siblings, earlier, self.story(), [m for m in self.crew() if m["id"] != t["owner"]], done)

    def so_far(self, t: dict, most: int = 3000) -> str:
        """The end of what was said and done on a task, for whoever goes on without that memory."""
        lines: list[str] = []
        for e in reversed(self.store.events):
            if e["task"] == t["id"] and e["kind"] in ("text", "tool") and not e["lead"]:
                line = f"- {' '.join(e['text'].split())[:400]}"
                if (most := most - len(line) - 1) < 0:
                    break
                lines.append(line)
        return "\n".join(reversed(lines))

    async def run_task(self, t: dict) -> None:
        try:
            await self._run_task(t)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # one broken task must not take the run down
            self.set(t, "failed", f"{type(e).__name__}: {e}")
            self.log("error", f"failed: {t['error']}", t["id"])
            await self.give_up(t)
        finally:
            self.hands_off(t)

    @staticmethod
    def hands_on(t: dict) -> None:
        """An agent works on it from now on, until `hands_off`."""
        if not t["spans"] or t["spans"][-1]["end"]:
            t["spans"].append({"owner": t["owner"], "agent": t["agent"], "start": time.time(), "end": None})

    @staticmethod
    def hands_off(t: dict) -> None:
        if t["spans"] and not t["spans"][-1]["end"]:
            t["spans"][-1]["end"] = time.time()

    async def a_place(self, t: dict) -> None:
        """Once its work was in, its agent made room for the next task. So when something about it has to be corrected, that waits until there is room again, and goes before
        everything that hasn't started yet."""
        if not there(t):
            return
        self.returning.append(t["id"])
        try:
            while True:
                first = self.returning[:self.returning.index(t["id"])]
                others = [o for o in self.at_work() if o is not t and (o["id"] not in self.returning or o["id"] in first)]
                if len(others) < max(self.cfg.run["max_agents"], self.s["size"]) and sum(o["agent"] == t["agent"] for o in others) < self.room(t["agent"]):
                    return
                await asyncio.sleep(0.2)
        finally:
            self.returning.remove(t["id"])

    def look_again(self, t: dict) -> bool:
        """Whether whoever has just finished should go over it again first. They still know everything about it, so that is quick, and cheaper than
        having it sent back later."""
        how, left = self.cfg.run["self_review"], self.minutes_left()
        return bool(t["session"]) and not t.get("looked") and (there(t) or not t["fix"]) and (how == "always" or how == "auto" and t.get("difficulty") != "easy" and not t.get("race")) and \
            (left is None or left > 10) and not self.over_budget()

    def who_does(self, t: dict) -> Agent:
        """Whoever has this task now, on whose account, and how hard they think."""
        agent = (self.spread(t["agent"], t) or self.tuned(self.agents[t["agent"]])).at(self.effort(self.member(t), t["agent"]))
        if t["session"] and t.get("on", "") != agent.lender:  # the conversation is on another computer
            t["session"] = None
        t["on"] = agent.lender
        return agent

    async def _run_task(self, t: dict) -> None:
        tid, told = t["id"], t.pop("told", "")
        wt, branch, integ = self.home / tid, self.branch(t), self.s["integ"]
        way = t.get("way") or {}
        ours = not told and bool(t.get("ours") or way.get("ready") and not way["picked"])  # the agent was done with it when the run was stopped, and the rest wasn't
        if ours:
            self.log("step", f"goes on: {t['title']}", tid, lead=True)
        else:
            self.hands_on(t)
            agent = self.who_does(t)
            if not (told and t.get("race")):  # they hear what the user says while they build, all at once, and the reply says so
                self.log("step", f"started: {t['title']}" + (f" (on {agent.lender})" if agent.lender in self.machines else f" (on {agent.lender}'s account)" if agent.lender else ""), tid, agent.name)
        if not (wt / ".git").exists():
            t["from"] = g.out(self.root, "rev-parse", integ)
        await self.prepare(wt, branch, integ, tid)

        if t["fix"]:
            reply = t["fix"]
        elif t["session"]:
            reply = "You were interrupted. Carry on from where you left off and finish the task."
        else:
            reply = ""
        if told:  # after a conversation; without a session, the first prompt has the outcome
            reply = f"{t['fix']}\n\n{told}".strip()
        if not t["started"]:
            self.message(self.boss(t), [t["owner"]], f"{t['title']}\n\n{t['prompt']}", tid)
        conflicts: list[str] = t.get("marks", [])
        if t.get("after") and t["started"] and not ours:  # it waited for the others, so give it what they made
            base = g.collapse(wt, branch, integ)
            conflicts = await self.to_the_end(g.catch_up, wt, branch, integ)
            reply += "\n\nWork the others have finished since is now merged into your checkout."
            if conflicts:
                self.clash(t, wt, conflicts, base)
                reply += " These files have conflict markers to resolve, keeping both sides' intent:\n" + "\n".join(conflicts)
        while True:
            if not ours:
                t["ours"] = False
                self.set(t, "running")
                await self.a_place(t)
                self.hands_on(t)
                agent = self.who_does(t)
                if t["session"] and reply:
                    prompt = reply
                elif t["started"]:
                    prompt = P.takeover(self.first_prompt(t), t["error"] or "interrupted", self.so_far(t)) + (f"\n\n{reply}" if reply else "")
                else:
                    prompt = self.first_prompt(t)
                t["started"] = True
                self.set(t, "running")
                r = await self.call(agent, Turn(prompt, wt, session=t["session"], autonomy=self.cfg.run["autonomy"],
                                                timeout=min(self.cfg.run["task_timeout_min"], self.longest(t)) * 60), tid)
                t["session"] = r.session
                if cut := r.kind == faults.TIMEOUT and self.has_something(t, wt):
                    self.log("warn", "its time is over, so what there is now counts", tid, agent.name)
                if not r.ok and not cut:
                    if r.kind == faults.NETWORK and t.get("blips", 0) < BLIPS:
                        await self.wait_out(agent.name, t.get("blips", 0), tid)
                        t["blips"] = t.get("blips", 0) + 1
                        reply = reply or "You were interrupted. Carry on from where you left off and finish the task."
                        continue
                    if r.kind == faults.CONTEXT and t["session"] and not t.get("fresh"):
                        t["fresh"], t["session"], t["error"] = True, None, "the conversation got too long"
                        self.log("warn", f"{agent.name}'s conversation got too long, so it continues in a new one", tid, agent.name, **r.fault.record())
                        continue
                    if (r.limited or r.offline) and self.usable(agent.name):
                        t["session"] = None  # the same agent goes on, on another account
                    elif not r.limited:  # a limited agent may come back to this task later
                        t["tried"].append(agent.name)
                        t["session"] = None
                    self.log("warn", f"{agent.name} stopped, because {r.fault.advice}: {r.error[:500]}", tid, agent.name, **r.fault.record())
                    self.set(t, "pending", f"{agent.name}: {r.error[:300]}")
                    return
                t["note"] = r.text.strip()[-2500:] or ("(Its time was over before it could say anything about it.)" if cut else "")
                if not self.early(t) and self.look_again(t):
                    t["looked"], reply = True, P.look_again()
                    self.log("step", "goes over it once more before it's tested", tid, agent.name)
                    continue
                self.message(t["owner"], [self.boss(t)], t["note"] or "Done.", tid)

            ours, t["ours"] = False, True
            problem = await self.check(t, wt, branch, conflicts)
            if problem is None:
                self.finish(t)
                return
            t["ours"] = False
            if problem is AGAIN:
                t["looked"], reply, conflicts, t["marks"] = True, P.look_again(True), [], []
                self.log("step", "goes over it once more, while the others build on it", tid, t["agent"])
                continue
            reason, detail, conflicts = problem
            t["marks"] = conflicts
            # A conflict isn't the agent's fault, so it has its own allowance.
            count, limit = ("conflicts", 3) if conflicts else ("revisions", self.cfg.run["max_revisions"])
            if reason == NOTHING:  # asking again rarely helps; the orchestrator can tell if it's simply finished
                limit = min(limit, 1)
            if reason not in WANTED:  # a change of mind isn't a failed attempt
                t[count] += 1
                t["sent"] = t.get("sent", 0) + (count == "revisions")
            if t[count] > limit and not conflicts and not t.get("after") and not choice(t) and (others := self.others_open(t)):
                # It may need something a teammate hasn't merged yet, whatever the plan said.
                t["after"], t["revisions"], t["fix"] = others, 0, P.fix(reason, detail, there(t))
                self.log("warn", f"still failing, so it waits for the others' work and tries again: {reason}", tid)
                self.set(t, "pending", "waiting for the others' work")
                return
            fixer = t.pop("fixer", "")
            other = next((m for m in self.heirs(t) if m["id"] == fixer and fixer != t["owner"]), None)
            if (t[count] > limit or other) and not choice(t) and t.get("handovers", 0) < self.cfg.run["max_handovers"]:
                await self.hand_over(t, reason, detail, other)
                return
            if t[count] > limit:
                self.set(t, "failed", f"{reason} (after {limit} {'attempts to resolve' if conflicts else 'revisions'}"
                         f"{', by ' + str(t['handovers'] + 1) + ' agents in turn' if t.get('handovers') else ''})")
                self.score(t, False)
                self.log("error", f"failed: {t['error']}", tid)
                return await self.give_up(t)
            self.log("revise", f"sent back: {reason}\n{detail[:1500]}", tid, t["agent"])
            reply = t["fix"] = P.fix(reason, detail, there(t))
            self.message(self.boss(t), [t["owner"]], f"{'Not approved' if there(t) else 'Not merged'} yet: {reason}\n\n{detail}", tid)
            if (ask := [m for m in t.pop("ask", []) if m != t["owner"]]) and not t.get("talked"):
                t["talked"] = True  # once per task, so a disagreement can't go round in circles
                self.talks.start([t["owner"], *ask], f"About \"{t['title']}\", which I sent back: {detail[:3000]}", self.boss(t))

    # ---- the orchestrator's tests and review -----------------------------------------------------

    def tests_file(self, t: dict) -> Path:
        return self.store.path / "tests" / f"{t['id']}.json"

    def test_files(self, t: dict) -> list[dict]:
        return json.loads(system.read(self.tests_file(t))) if t["tests"] and t["tests"]["paths"] else []

    def all_tests(self, t: dict) -> dict[str, dict]:
        """Every test file the orchestrator has written in this run, and what it's for. `t` can be one that isn't on the list of tasks."""
        return {p: o for o in [*self.s["tasks"], self.s["integration"] or {}, t] if o.get("tests") for p in o["tests"]["paths"]}

    def mends_file(self, t: dict) -> Path:
        return self.store.path / "tests" / f"{t['id']}.others.json"

    def mends(self, t: dict) -> list[dict]:
        """Tests for other work that the orchestrator has corrected along with this, because they were wrong."""
        return json.loads(system.read(self.mends_file(t))) if t.get("mends") else []

    def mended(self, wt: Path, tests, listed=()) -> list[dict]:
        """Which of these tests it has just corrected here. It can also have handed them in as text."""
        changed, said = {*g.unsaved(wt, "-m")}, {g.within(wt, n): text for n, text in listed if text}
        return g.written(wt, [(n, said.get(n, "")) for n in tests if (wt / n).is_file() and (n in changed or n in said and said[n] != system.read(wt / n))], tests)

    def mend(self, t: dict, files: list[dict]) -> None:
        """Keep that. What was for other work goes along with this one, and isn't changed for the others until this is merged."""
        new, mine = {f["path"]: f for f in files}, self.test_files(t)
        if any(f["path"] in new for f in mine):
            system.write(self.tests_file(t), json.dumps([new.pop(f["path"], f) for f in mine]))
        if new:
            new = {**{f["path"]: f for f in self.mends(t)}, **new}
            self.mends_file(t).parent.mkdir(exist_ok=True)
            system.write(self.mends_file(t), json.dumps([*new.values()]))
            t["mends"] = [*new]
        self.log("test", f"corrected its own test{'s' * (len(files) > 1)} in {', '.join(f['path'] for f in files)}", t["id"])

    def share_mends(self, t: dict) -> None:
        """It's merged, so from now on these tests are like that for everyone."""
        self.rewrite(self.mends(t), t)
        t.pop("mends", None)

    def rewrite(self, files: list[dict], t: dict) -> None:
        """From now on, these tests are like that, whatever work they're for."""
        new, tests = {f["path"]: f for f in files}, self.all_tests(t)
        for o in {tests[n]["id"]: tests[n] for n in new if n in tests}.values():
            system.write(self.tests_file(o), json.dumps([new.get(f["path"], f) for f in self.test_files(o)]))

    async def correct_tests(self, what: str, verified: str) -> str:
        """At the end, the orchestrator has found that some of its own tests are wrong. They're corrected right away, before anything runs
        again and before anyone goes on working. Returns what came of it."""
        s, wt = self.s, self.home / "_check"
        if (wt / ".git").exists():
            g.scrub(wt)
            g.git(wt, "checkout", "--detach", s["integ"])
        else:
            await self.copy(wt)
        tests = {p: t for p, t in self.all_tests({}).items() if (wt / p).is_file()}
        have = [*{t["id"]: t for t in tests.values()}.values()]
        try:
            d = await self.think(P.correct_tests(s["goal"], self.rules(), what, [(t["title"], t["tests"]["command"], [p for p in t["tests"]["paths"] if p in tests]) for t in have], verified),
                                 P.MEND, wt, who=self.chair(), hands=True)
            files = self.mended(wt, sorted(tests))
        except (RunFailed, ValueError) as e:
            self.log("warn", f"the orchestrator couldn't correct its tests: {e}")
            return ""
        finally:
            g.scrub(wt)
        better = {c["command"].strip(): c["better"].strip() for c in d["commands"] if c["better"].strip()}
        moved = [t for t in have if better.get(t["tests"]["command"], t["tests"]["command"]) != t["tests"]["command"]]
        for t in moved:
            t["tests"]["command"] = better[t["tests"]["command"]]
        self.rewrite(files, {})
        self.keep_tests(files, "Correct tests", "Corrected tests")
        what = listed([*(f["path"] for f in files), *(f"the command for {t['title']}" for t in moved)])
        self.log("test", f"corrected its own tests: {what}\n{d['summary']}" if what else f"its own tests stay as they are: {d['summary']}")
        return f"You have just {f'corrected your own tests ({what})' if what else 'looked at your own tests again, and left them as they are'}: {d['summary']}"

    def place_tests(self, t: dict, wt: Path) -> None:
        self.put_tests([*self.test_files(t), *self.mends(t)], wt)

    def put_tests(self, files: list[dict], wt: Path) -> None:
        for f in files:
            if (wt / f["path"]).is_symlink() or (wt / f["path"]).is_dir():  # never write through something a worker put there
                raise RunFailed(f"{f['path']} was replaced by a link or folder")
            g.put(wt, f["path"], f["content"])

    async def design_tests(self, t: dict, wt: Path, base: str, verified: str, feedback: str = "", quick: bool = False) -> dict:
        """Have the orchestrator write tests for this work. It does that in the worktree, where it can also run them, and all that stays
        of what it did there are the tests. Code always needs them. With `feedback` it corrects them, or the ones for other work.
        `quick` is for something small, where it gives its verdict in the same go. Returns what it said."""
        self.set(t, "testing")
        if command := (self.s["plan"] or {}).get("coverage"):
            verified += f"\n\nCoverage is measured with `{command}`. Put your tests where that runs them too."
        taken = {p for p, o in self.all_tests(t).items() if o["id"] != t["id"]}
        there = [p for p in sorted(taken) if (wt / p).is_file()]
        mine, fixed = t["tests"]["paths"] if t["tests"] else [], []
        since, to = self.whole(t, wt, base)
        stat, patch = g.diff(wt, since, mine, to=to)
        code = [f for f in g.changed(wt, since, to) if f not in mine and f not in taken and Path(f).suffix.lower() in CODE]
        previous = json.dumps({k: t["tests"][k] for k in ("cases", "paths", "command", "reason")}, indent=1) if t["tests"] else None
        opened = quick and bool(t.get("pin")) and (t.get("look") or {"says": "-"})["says"] == ""
        try:
            for _ in range(3):
                with self.pictures(t["id"] if quick else "", wt, (t.get("look") or {}).get("before", "")) as shown:
                    d = await self.think(P.glance(self.s["goal"], self.rules(), t, stat, patch, t["note"], verified, feedback, shown, opened) if quick else
                                         P.design_tests(self.s["goal"], self.rules(), t["title"], t["prompt"], stat, patch, verified, feedback, previous, there),
                                         P.GLANCE if quick else P.TESTS, wt, t["id"], hands=True)
                if quick and d["verdict"] == "revise":
                    return d
                try:
                    listed = [(str(f["path"]), str(f.get("content") or "")) for f in d["files"]]
                    if folder := g.seen_from(wt, [n for n, _ in listed]):  # and it means the command from there too, unless that says otherwise
                        listed = [(f"{folder}/{n}", text) for n, text in listed]
                        if not re.search(rf"(?<![\w.-]){re.escape(folder)}(?![\w.-])", d["command"]):
                            d["command"] = f"cd {shlex.quote(folder)} && {d['command']}"
                    fixed = self.mended(wt, there, listed)
                    listed = [(n, text) for n, text in listed if g.within(wt, n) not in there]
                    if fixed and not listed and t["tests"] and not {*g.unsaved(wt, "-m")} & {*mine}:
                        files = None  # it was only one of those, so the ones for this work stay as they are
                        break
                    if not listed and (command := d["command"].strip()):  # there is something to run, so they only weren't named
                        listed = [(n, "") for n in dict.fromkeys([*(n for n in mine if (wt / n).is_file()), *(n for n in g.unsaved(wt) if re.search("test|spec", n, re.I) or Path(n).name in command)])]
                    files = g.written(wt, listed, mine)
                    new = [f["path"] for f in files if f["path"] not in mine]  # what came in while these were written counts too
                    if both := next((p for p in new if self.all_tests(t).get(p, t)["id"] != t["id"]), ""):
                        raise ValueError(f"{both} is already used by another task's tests. Take another name")
                    if both := next(iter({*new} & {*g.git(self.root, "ls-tree", "-r", "--name-only", "-z", self.s["integ"]).stdout.split("\0")}), ""):
                        raise ValueError(f"somebody else has made {both} by now, and it's in the product. Take another name")
                    if files and not d["command"].strip():
                        raise ValueError("there is no command to run the tests")
                    if files and not d["cases"]:
                        raise ValueError("the cases they cover aren't listed")
                    if not files and code and not opened:  # a small change to what people see has been looked at
                        raise ValueError(f"there are none, but this work contains code ({', '.join(code[:5])}). Code never "
                                         "lands untested. At the very least, test that it loads and does its main job")
                    if not files and not d["reason"].strip():
                        raise ValueError("there are no tests and no reason why")
                    break
                except (ValueError, KeyError, TypeError) as e:
                    feedback = f"{feedback}\nThe tests were rejected: {e}. What you wrote is still in the current directory.".strip()
            else:
                raise RunFailed(f"the orchestrator could not write usable tests: {feedback}")
        finally:  # what it tried out isn't part of the work
            g.scrub(wt)
        if fixed:
            self.mend(t, fixed)
        if files is None:
            self.place_tests(t, wt)
            self.store.save()
            return d
        for name in set(mine) - {f["path"] for f in files}:
            (wt / name).unlink(missing_ok=True)
        path = self.tests_file(t)
        path.parent.mkdir(exist_ok=True)
        system.write(path, json.dumps(files))
        t["tests"] = {"cases": [{"name": str(c["name"]), "checks": str(c["checks"])} for c in d["cases"]] if files else [],
                      "paths": [f["path"] for f in files], "command": d["command"] if files else "",
                      "reason": d["reason"], "passed": None}
        self.place_tests(t, wt)
        self.store.save()
        n = len(t["tests"]["cases"])
        self.log("test", f"designed {n} test case{'s' * (n != 1)}" if files
                 else f"nothing to test: {d['reason']}", t["id"])
        return d

    async def run_tests(self, t: dict, wt: Path) -> tuple[bool, str]:
        """Run a task's tests. Returns (passed, report for the orchestrator)."""
        tests, ok, tail = t["tests"], True, ""
        if tests["paths"]:
            self.place_tests(t, wt)
            ok, tail = await self.sh(tests["command"], wt, "tests", t["id"])
            sha = tests["sha"] = self.s["checks"][-1]["sha"]
            g.scrub(wt)  # whatever the tests wrote is not part of the work
            self.place_tests(t, wt)
            tests["passed"] = ok
            self.store.save()
            self.log("test", f"{len(tests['cases'])} case{'s' * (len(tests['cases']) != 1)} {'passed' if ok else 'FAILED'}: {tests['command']}" +
                     ("" if ok else f"\n{tail[-1500:]}"), t["id"], sha=sha)
        return ok, P.test_report(tests, ok, tail)

    async def judge(self, t: dict, wt: Path, base: str, verified: str, save=lambda: None) -> tuple[str, str] | None:
        """The gate: tests designed and run by the orchestrator, then its verdict on the work.
        None when approved, else (reason, detail). `save` commits new test files."""
        feedback, other = "", None
        for attempt in range(TEST_FIXES + 1):
            if feedback or not t["tests"]:
                await self.design_tests(t, wt, base, verified, feedback)
                save()
            since, to = self.whole(t, wt, base)
            stat, patch = g.diff(wt, since, t["tests"]["paths"], to=to)
            ok, report = await self.run_tests(t, wt)
            self.set(t, "reviewing")
            if other is None:
                other = await self.second_opinion(t, wt, stat, patch, report)
            who = self.boss(t)
            unchanged = bool(t.get("seen")) and g.same(wt, t["seen"], t["tests"]["paths"])
            others = [p for p, o in sorted(self.all_tests(t).items()) if o["id"] != t["id"] and (wt / p).is_file()]
            with self.pictures(t["id"], wt, (t.get("look") or {}).get("before", "")) as shown:
                v = await self.think(P.review(self.s["goal"], self.rules(), t, stat, patch, t["note"], verified, report, self.s["team"], other, t.get("asked", ()), unchanged, others, shown, there(t)),
                                     P.telling(P.REVIEW, self.reach(who), self.how(who)), wt, t["id"])
            self.tell(who, v.get("tell"))
            self.decide(v.get("decisions"))
            if v["verdict"] == "approve" and ok:
                self.log("review", f"approved: {v['feedback']}", t["id"])
                return None
            if v["verdict"] != "fix_tests" or attempt == TEST_FIXES:
                break
            feedback = v["feedback"]
            self.log("test", f"correcting the tests: {feedback}", t["id"])
        t["ask"], t["fixer"] = (v["talk_with"], v["fixer"]) if v["verdict"] == "revise" else ([], "")
        t["asked"], t["seen"] = [*t.get("asked", []), v["feedback"][:3000]][-5:], g.out(wt, "rev-parse", "HEAD")
        if not ok:
            return "the orchestrator's tests fail", f"{v['feedback']}\n\n{report}"
        return "review asked for changes", v["feedback"]

    async def which_side(self, t: dict, wt: Path, base: str, tail: str, save=lambda: None) -> str | None:
        """Whether the work is wrong or what checks it: the command, which the orchestrator wrote before there was anything to try it on, or one
        of its own tests that the command runs. Returns what's wrong with the work, or None if something else was, and has been corrected."""
        theirs = t["verify"] == self.cfg.project["verify"]  # the user's own command isn't ours to change
        tests = [p for p in sorted(self.all_tests(t)) if (wt / p).is_file()]
        if t.get("corrected", 0) == 2 or theirs and not tests:
            return ""
        since, to = self.whole(t, wt, base)
        stat, patch = g.diff(wt, since, t["tests"]["paths"] if t["tests"] else (), to=to)
        try:
            d = await self.think(P.which_side(self.s["goal"], self.rules(), t, stat, patch, tail, tests, theirs), P.CHECK, wt, t["id"], hands=True)
            fixed = self.mended(wt, tests)
        except (RunFailed, ValueError) as e:
            self.log("warn", f"the orchestrator couldn't look into it: {e}", t["id"])
            return ""
        finally:
            g.scrub(wt)
        command = "" if theirs else d["instead"].strip()
        command = "" if command == t["verify"] else command
        if fixed or command:
            t["corrected"] = t.get("corrected", 0) + 1
        if fixed:
            self.mend(t, fixed)
            self.place_tests(t, wt)
            save()
            if not command:
                self.log("review", f"that was the test's fault, not the work's: {d['why']}", t["id"])
                return None
        if command:
            for x in [t, self.s["plan"], *(o for o in self.s["tasks"] if o["status"] in OPEN)]:
                if x["verify"] == t["verify"] and x is not t:  # the same mistake
                    x["verify"] = command
            t["verify"] = command
            self.log("review", f"the check command was wrong, not the work. From now on it's: {command}\n{d['why']}", t["id"])
            return None
        return d["why"].strip()

    async def second_opinion(self, t: dict, wt: Path, stat: str, patch: str, tested: str) -> str:
        """Another model reads the work, without knowing who made it. What it finds goes to the orchestrator, who decides."""
        how = self.cfg.run["second_review"]
        if how == "off" or how == "auto" and t.get("difficulty") != "hard" or self.over_budget():
            return ""
        makers = {t["agent"], self.runs_on(self.boss(t))}
        same = {self.agents[n].resolve_cli() for n in makers if n in self.agents}  # vendors tend to share blind spots
        able = [n for n in dict.fromkeys([*LEADERS, *self.agents]) if n in self.able([self.boss(t)]) and n not in makers]
        name = next((n for n in able if self.agents[n].resolve_cli() not in same), able[0] if able else "")
        if not name:
            return ""
        agent = self.choose(name, t.get("by", ""))
        r = await self.call(agent, Turn(P.second(self.s["goal"], self.rules(), t, stat, patch, tested), wt, readonly=True, schema=P.OPINION, timeout=600), t["id"], job="opinion")
        try:
            if not r.ok:
                raise ValueError(r.error[:300])
            text, n = P.opinion(name, r.data), len(r.data["findings"])
        except (ValueError, KeyError, TypeError) as e:
            self.log("warn", f"there is no second opinion on this, because {name} couldn't give one: {e}", t["id"])
            return ""
        self.log("opinion", f"second opinion from {name}: {n or 'no'} finding{'s' * (n != 1)}\n{text}", t["id"], lead=True)
        return text

    def followed(self) -> bool:
        """There has been a follow-up for what QA found. One before QA has looked at anything doesn't count, or its first report would be ignored."""
        if not (qa := self.s.get("qa")):
            return self.s["round"] > 0
        return bool(qa.get("before") or qa["problems"] and self.s["round"] > qa.get("round", 0))

    async def quality(self) -> str:
        """An agent uses the combined result like a person would, in a copy that is thrown away."""
        how, s = self.cfg.run["qa"], self.s
        merged = [t for t in s["tasks"] if there(t)]
        small = len(merged) < 2 and (all(t.get("difficulty") == "easy" for t in merged) or not any(Path(f).suffix.lower() in CODE | {".html"} for f in g.changed(self.integ_wt, s["base_sha"])))
        minutes = self.minutes_left()
        if how == "off" or how == "auto" and small or minutes is not None and minutes < 10 or self.over_budget():
            return ""
        at = g.out(self.integ_wt, "rev-parse", "HEAD")
        if (last := s.get("qa")) and (since := self.only_settled_since(last["sha"], at)) is not None:
            return P.qa_report(last["agent"], last, since)  # nothing new has come in
        # On this computer, because it has to run things. Someone other than the orchestrator, who has its own ideas of the work.
        able = [n for n in dict.fromkeys(["sonnet", "astra", *LEADERS, *self.agents]) if n in self.able() and not self.agents[n].lender]
        name = next((n for n in able if n != self.runs_on(self.chair())), able[0] if able else "")
        agent = next((self.tuned(a) for a in self.accounts(name) if not a.lender and self.up(a)), None) if name else None
        if not agent:
            return ""
        wt, branch = self.home / "qa", f"agentos/{s['id']}/qa"
        self.log("step", f"{name} tries out the result like a user would")
        try:
            self.clear(wt)
            g.delete_branch(self.root, branch)
            await self.prepare(wt, branch, at)
            r = await self.call(agent, Turn(P.qa(s["goal"], self.rules(), merged, last), wt, autonomy=self.cfg.run["autonomy"], schema=P.QA,
                                            timeout=min(self.cfg.run["task_timeout_min"], 15, (minutes or 99) / 3) * 60), job="qa")
            if not r.ok:
                raise ValueError(r.error[:300])
            text = P.qa_report(name, r.data)
            s["qa"] = {**{k: r.data[k] for k in ("tried", "problems", "summary")}, "agent": name, "merged": [t["id"] for t in merged],
                       "sha": at, "round": s["round"], "before": bool(last) and self.followed()}
        except (ValueError, KeyError, TypeError, g.GitError) as e:
            self.log("warn", f"nobody tried out the result: {e}")
            return ""
        finally:
            self.clear(wt)
            g.delete_branch(self.root, branch)
        n = len(s["qa"]["problems"])
        self.log("qa", f"{n or 'no'} problem{'s' * (n != 1)} found by using it\n{text}", lead=True)
        return text

    def only_settled_since(self, sha: str, now: str) -> list[str] | None:
        """What has been corrected since that version, if nothing but tests and corrections has come in. None if there is new work, or if nobody can tell."""
        if sha == now:
            return []
        have = self.versions()
        after = next((have[i + 1:] for i, c in enumerate(have) if c["sha"] == sha), None)
        if after is None or any(self.task(c["task"]) and c.get("what") in (None, OUT) for c in after):
            return None
        return [c["title"].removesuffix(": corrections") for c in after if c.get("what") == "corrections"]

    def finish(self, t: dict) -> None:
        self.set(t, "done")
        t["ours"] = False
        if t.get("sha"):  # else there was nothing to do
            self.score(t, True)
        self.shots.pop(t["id"], None)
        self.weigh()
        if t.pop("early", None):
            self.log("step", "tested and approved", t["id"], lead=True, sha=t["sha"])
        else:
            self.log("done", f"merged: {t['title']}", t["id"], t["agent"], sha=t.get("sha", ""))
        self.clear(self.home / t["id"])
        g.delete_branch(self.root, self.branch(t))

    def clear(self, wt: Path) -> None:
        g.remove_worktree(self.root, wt)
        self.box.drop(wt)

    def whole(self, t: dict, wt: Path, base: str) -> tuple[str, str]:
        """From where to where all of a task's work goes in its checkout, also if most of it is in the product already. What others did in between isn't part of it."""
        if not there(t) or not t.get("onto"):
            return base, "HEAD"
        since, head, mine = t["onto"], g.out(wt, "rev-parse", "HEAD"), [c for c in self.versions() if c["task"] == t["id"]]
        if {*g.out(wt, "rev-list", f"{since}..{head}").splitlines()} <= {*(c["sha"] for c in mine), *([head] if head != base else [])}:
            return since, "HEAD"
        return since, g.only(wt, since, {f for c in mine for f in g.touched(wt, c["parent"], c["sha"])} | {*g.touched(wt, base)})

    async def check(self, t: dict, wt: Path, branch: str, conflicts: list[str]):
        """Try it out, then have it tested, reviewed and merged. Unless the user wants to see it before, it goes in as soon as it passes its own check and opens, and the
        tests and the review follow. None when it's through, else (reason, detail, conflicted files)."""
        tid, integ = t["id"], self.s["integ"]
        if left := g.conflict_markers(wt, conflicts):
            return "conflict markers are still in the files", "\n".join(left), conflicts
        self.place_tests(t, wt)  # undoes anything the worker did to them
        base = g.collapse(wt, branch, integ)
        if t.get("race") and not there(t):
            self.heed(t, wt)
        if g.diff(wt, base, t["tests"]["paths"] if t["tests"] else ())[0]:
            if problem := await self.try_out(t, wt, branch, base):
                return problem
        elif not there(t):
            return NOTHING, "The task needs file changes in the current directory. None were found.", []

        if self.early(t):
            await self.agree(t, wt, base)
            if problem := await self.merge(t, wt, branch, base):
                return problem
            self.hands_off(t)
            t["early"], base = True, t["sha"]
            self.log("done", f"merged: {t['title']}. Its tests and the review follow", tid, t["agent"], sha=t["sha"])
            if problem := self.wished(t):
                return problem
            if self.look_again(t):
                return AGAIN
        if t.get("approved") != g.where(wt)[1]:
            small = t.get("pin") or t.get("difficulty") == "easy" and self.cfg.run["second_review"] != "always"
            gate = self.glance if small and not t["tests"] else self.judge
            if problem := await gate(t, wt, base, t.get("seen_to", ""), lambda: g.collapse(wt, branch, integ)):
                return *problem, []
            t["approved"] = g.where(wt)[1]
        if no := await self.agree(t, wt, base):
            return no
        if there(t) and g.out(wt, "rev-parse", "HEAD") == base:  # there is nothing to add
            return None
        return await self.merge(t, wt, branch, base)

    async def try_out(self, t: dict, wt: Path, branch: str, base: str):
        """What can be said about a task's work without asking a model: its own check, whether it opens, linters and dependencies. None if that's fine, and what there is to know about it
        is kept for the review. Else (reason, detail, conflicted files)."""
        tid, integ, own = t["id"], self.s["integ"], self.own_way(t)
        if own or any(manifest(f) for f in g.changed(wt, base)):
            await self.install(wt, tid, own and own["setup"])
        verified = "No check command for this task."
        while t["verify"]:
            self.set(t, "verifying")
            ok, tail = await self.sh(t["verify"], wt, "check", tid)
            g.scrub(wt)  # the work is committed; whatever the check wrote is not part of it
            self.log("verify", f"{'passed' if ok else 'FAILED'}: {t['verify']}", tid, sha=self.s["checks"][-1]["sha"])
            if ok:
                verified = f"`{t['verify']}` passed."
                break
            t["failing"] = t.get("failing", 0) + 1
            if own and t["failing"] > self.cfg.run["max_revisions"]:  # a whole version can be worth looking at all the same
                verified = f"`{t['verify']}` FAILED, also after {t['failing'] - 1} corrections:\n{tail[-3000:]}"
                break
            why = "" if t["failing"] % 2 else await self.which_side(t, wt, base, tail, lambda: g.collapse(wt, branch, integ))  # it fails again, so it may be the command that's wrong
            if why is not None:
                return "the check command failed", f"$ {t['verify']}\n{tail}" + (f"\n\nThe orchestrator has looked into it: {why}" if why else ""), []

        problem, seen = await self.look_at(t, wt, base)
        if problem:
            return *problem, []
        if choice(t) and not own:
            await self.offer(t)
        if not own and (problem := self.wished(t)):
            return problem
        problem, notes = await self.inspect(t, wt, base)
        if problem:
            return *problem, []
        if own:
            if choice(t):
                await self.offer(t)
            if not self.early(t) and (problem := self.wished(t)):  # else it goes in first, so that the others can go on from it
                return problem
            self.settle_on(t)
        t["seen_to"] = "\n\n".join(filter(None, [verified, seen, notes]))
        return None

    # ---- steering and finishing ------------------------------------------------------------------

    async def cancel(self, t: dict, why: str, quiet: bool = False) -> None:
        if t["status"] not in OPEN:
            return
        job = self.jobs.pop(t["id"], None)
        if job:
            job.cancel()
            await asyncio.gather(job, return_exceptions=True)
        if t["status"] in OPEN:  # it may have finished while we were cancelling
            self.set(t, "cancelled", why)
            if not quiet:
                self.log("warn", f"cancelled: {why}", t["id"])
            if why in (NO_TIME, NO_MONEY):  # then what there is counts
                self.keep_partial(t)
            else:
                self.see_off(t)

    def see_off(self, t: dict) -> None:
        """Nobody goes on with this. What it has made is kept, and comes out of the product again if it was in there already."""
        if not t.get("sha"):
            return self.keep_partial(t)
        self.leaving.add(t["id"])
        self.jobs[t["id"]] = asyncio.create_task(self.give_up(t))

    def addressed(self, text: str) -> tuple[list[dict], list[str], str]:
        """`@api: why?` is for that member to answer, `@backend: why?` for the orchestrator of that part, and `@all: why?` for all orchestrators.
        Returns the members, the orchestrators, and the message without the names."""
        who, leads, rest = [], [], text.strip()
        while m := re.match(r"@([\w-]+)[:,]?\s*", rest):
            if one := next((c for c in self.crew() if c["id"] == m[1]), None):
                who.append(one)
            elif some := self.meant(m[1]):
                leads += [i for i in some if i not in leads]
            else:
                break
            rest = rest[m.end():]
        return (who, leads, rest) if rest else ([], [], text)

    async def pass_on(self, who: list[dict], question: str, by: str = "") -> None:
        """Members answer the user themselves. If that means a change, it is their orchestrator who makes it."""
        changes = await asyncio.gather(*(self.talks.ask(m, question, by) for m in who))
        wanted: dict[str, list[str]] = {}
        for m, c in zip(who, changes):
            if c:
                wanted.setdefault(self.led_by(m)[0], []).append(f"- {c}")
        for i, lines in wanted.items():
            if self.s["status"] == "running":
                asked = [m["id"] for m in who if not self.several() or i in self.led_by(m)]
                await self.steer(f"I asked {', '.join(asked)}: {question}\nThat needs this change:\n" + "\n".join(lines), quiet=True, who=i)

    async def steer(self, text: str | dict[str, str], quiet: bool = False, by: str = "", who: str = "", sender: str = "") -> None:
        """Act on a message from the user. If it names nobody, it's for the lead orchestrator, or for all of them if they are equals.
        `quiet` for one we wrote ourselves, after they edited the team: for `who`, or a text for each. `sender` is the orchestrator it comes from,
        if it's from one."""
        says = text if isinstance(text, dict) else {who or self.chair(): text}
        if not quiet:
            self.chat("you", text, by)
            crew, some, said = self.addressed(text)
            if crew:
                await self.pass_on(crew, said, by)
                if not some:
                    return
            says = dict.fromkeys(some or ([self.head()] if self.head() else self.leads()), said if some else text)
        async with self.one_at_a_time:  # so each message is answered knowing what the last one changed
            await self._steer(says, quiet, by, Note(sender, hops=9) if sender else None)

    @staticmethod
    def signed(text: str, by: str) -> str:
        return f"{by}, a teammate of the user, says: {text}" if by else text

    async def _steer(self, says: dict[str, str], quiet: bool, by: str, note: Note | None = None) -> None:
        self.notice("\n".join(says.values()))
        acting, shared = asyncio.Lock(), not quiet and len(says) > 1  # they think side by side, and then change things one after the other

        async def one(who: str, text: str) -> None:
            sent = note if note and note.sender != who else None
            if d := await self.consider(who, text, quiet, by, shared, sent):
                async with acting:
                    await self.act(who, d, text, quiet, by, shared, sent)
        await asyncio.gather(*(one(*x) for x in says.items()))

    def how(self, who: str) -> str:
        """Whether this orchestrator leads the others, or is led by one of them. Empty for equals, and for the only one."""
        return "" if not self.several() or not self.head() else "leads" if who == self.head() else "led"

    async def consider(self, who: str, text: str, quiet: bool, by: str, shared: bool = False, note: Note | None = None) -> dict | None:
        """What an orchestrator wants to do about a message. It can be from another one, and then there is a `note` with it. `shared` if others got it too."""
        how, hands, sender = self.how(who), self.hands(who), note.sender if note else ""
        more = who == self.chair() and not sender and (self.several() or self.s["many"] != 1 or "orchestrat" in text.lower())  # it can also change who leads what
        to = self.reach(who) if not sender else [i for i in self.reach(who) if i != sender] if how == "leads" and note.hops < 9 else [sender] if how == "led" and sender == self.head() and note.hops < 2 else []
        words = not by and bool(note.wish if note else not quiet)  # the user's own, so it can be them who asks for another agent
        schema, race = P.hiring(P.STEER if hands else P.heading(P.STEER), self.staff([who]), [*self.agents, *self.cfg.extra]), self.racing()
        if not (tunes := who == self.chair() and not note and not quiet):
            schema = P.without(schema, "efforts")
        if self.must_ask(who):
            schema = P.asking(schema, words)
        if waits := self.undecided() if not quiet and not by else "":
            schema = P.granting(schema, [a["id"] for a in requests(self.s)])
        if more:
            schema = P.leading(schema, self.staff(), self.leads())
        if how == "leads" and len(self.others(who)) > 1:
            schema = P.lining(schema, self.others(who))
        said = "" if quiet else self.talked_about(text)
        if race:
            schema = P.racing(schema)
        try:
            return await self.think(P.steer(self.s["goal"], self.rules(), self.s["team"], self.s["tasks"],
                                            self.models(self.able([who])), self.signed(text, by) if not note else text,
                                            self.clock(), self.s["size"], self.ruled_out([who]), self.brief(), who, self.called(sender) if sender else "", shared, more,
                                            how == "leads", hands, not self.several(), who == self.chair(), said, how == "led", self.permission(who, words), waits, tunes, len(race)),
                                    P.telling(schema, to, how), self.integ_wt, who=who)
        except RunFailed as e:
            self.chat(LEAD, f"I couldn't act on that: {e}", boss=who)
            return None

    def talked_about(self, text: str, most: int = 12) -> str:
        """The conversation with the user until now, for whoever answers this. They can mean something that was said before."""
        lines = talked(self.s)
        if text and self.s["chat"] and self.s["chat"][-1]["who"] == YOU and self.s["chat"][-1]["text"].endswith(text):
            lines.pop()  # that is the message itself
        return "\n".join(lines[-most:])

    def link(self, raw, names: dict, says: str = "") -> None:
        """Who talks to each other directly, as an orchestrator decided. What makes no sense is left out."""
        for x in raw or ():
            ids = [i for i in dict.fromkeys(names.get(str(i), str(i)) for i in x["who"]) if i in self.leads() and i != self.head()]
            if self.head() and len(ids) > 1:
                self.connect(ids, x["open"] is not False, says or f"the {self.called(self.head())}")

    async def act(self, who: str, d: dict, text: str, quiet: bool, by: str, shared: bool = False, note: Note | None = None) -> None:
        """Do what an orchestrator decided. With several, each only gives work to its own agents and changes its own tasks. The lead orchestrator
        also changes who leads whom, and who is on the team if the user wants that."""
        if who not in self.leads():
            return  # taken off while it was thinking
        chair, leads, own = who == self.chair(), self.how(who) == "leads", who if self.several() else ""
        mine = lambda t: not own or self.boss(t) == own
        crew = lambda: self.crew_of(own) if own and not leads else self.crew()
        names, there = {}, self.leads()
        wish = text if not quiet else note.wish if note else ""  # what the user said that this comes from
        try:
            if not quiet and (chair or not shared):
                self.said_only(d.get("allow"), text, by, "" if chair else who)
                self.said_efforts(d.get("efforts"), text, by)
                await self.comply()
            if d.get("leads"):
                self.s["leads"], names = self.appoint(d["leads"], self.s["leads"], 0 if quiet else MOST - len(there), update=True)
                for i in self.leads():
                    if i not in there:
                        self.lead(i)["agent"] = self.lead(i)["agent"] or self.someone()
                        self.log("team", f"there is another orchestrator now: the {self.called(i)}, on {self.lead(i)['agent']}")
                self.settle(len(there) == 1 and self.several())
                if self.s["many"]:
                    self.s["many"] = len(self.leads())
            if (first := names.get(str(d.get("head")), str(d.get("head") or ""))) in (NOBODY, *self.leads()) and not quiet and self.several() and first != (self.head() or NOBODY):
                self.put_ahead(first, by)
            self.link(d.get("lines"), names)
            new, recruits = self.adopt(d.get("tasks") or [], d.get("team") or [], "" if {*self.leads()} - {*there} else own, names)
        except (ValueError, KeyError, TypeError) as e:
            self.chat(LEAD, f"I couldn't act on that: {e}", boss=who)
            return
        self.decide(d["decisions"])
        for x in d.get("requests") or ():
            if (a := next((a for a in requests(self.s) if a["id"] == x["id"]), None)) and not quiet and not by:
                self.answer_request(a, x["add"] is True)
        for t in new:
            t["by"] = by or (self.s.get("by", "") if not wish else "")
        self.s["tasks"] += new
        self.hire(recruits, new, bool(wish) and not (by and self.must_ask(who)), who, d.get("assign"))
        if new and wish and (later := f"\n\nLater request from the user: {self.signed(wish, by)}") not in self.s["goal"]:
            self.s["goal"] += later
        for x in d.get("led") or ():
            if m := next((m for m in self.crew() if m["id"] == x["member"]), None):
                self.put_under(m, [i for i in (names.get(i, i) for i in x["leads"]) if not quiet or i != self.head()])  # to lead agents itself is up to the user
        for x in d.get("parts") or ():
            if (t := self.task(x["task"])) and t["status"] in OPEN and (i := names.get(x["lead"], x["lead"])) in self.leads() and i != self.boss(t):
                self.belongs(t, i)
                self.log("team", f"belongs to the {self.called(i)} now", t["id"])
        for a in d.get("assign") or ():
            t, m = self.task(a["task"]), next((m for m in (self.crew_of(own) if own else self.crew()) if m["id"] == a["owner"]), None)
            if t and m and mine(t) and t["status"] == "pending" and t["id"] not in self.jobs and t["owner"] != m["id"]:
                self.give(t, m)
                t["assigned"] = True
                self.log("team", f"{m['role']} takes {t['title']}", t["id"])
            elif t and not m and mine(t) and (r := next((r for r in requests(self.s) if r["member"] == a["owner"] and t["id"] not in r["takes"]), None)) and t["owner"] != a["owner"]:
                r["takes"].append(t["id"])  # it gets that too, if it comes
        if not quiet:
            for c in [*({"op": "change", **c, "effort": {"same": None, "default": ""}.get(c["effort"], c["effort"])} for c in d["change"]),
                      *({"op": "remove", "id": i} for i in d["remove"])]:
                try:
                    if c["id"] in self.leads() and (chair or c["op"] == "change" and c["id"] == who):
                        self.lead_changed(c, "changed") if c["op"] == "change" or c["id"] == LEAD else self.drop_lead(c, "no longer needed")
                        continue
                    m = next((m for m in crew() if m["id"] == c["id"]), None)
                    if own and not leads and not m:
                        raise ValueError(f"{c['id']} isn't one of the {self.called(who)}'s agents")
                    if own and not leads and c["op"] == "remove" and len(self.led_by(m)) > 1:  # the others keep it
                        await self.let_go(m, who)
                        continue
                    m = edit_team(self.s["team"], c, self.staff(self.led_by(m) if m else ()))
                except ValueError as e:
                    self.log("warn", f"the team wasn't changed: {e}")
                    continue
                self.log("team", f"{m['role']} " + ("leaves the team" if m.get("gone") else f"is now on {m['agent']}{' at ' + spoken(c['effort']) if c['effort'] is not None else ''}"))
                await (self.dismiss(m) if m.get("gone") else self.switch(m))
                if self.s["size"] or m.get("gone"):
                    self.s["size"] = len(self.crew())
        if not quiet:
            if asked := [m for m in (self.crew_of(who) if shared else self.crew()) if m["id"] in d["ask"]]:
                self.aside(self.pass_on(asked, text, by))
            for talk in d.get("talks") or ():
                ids = [names.get(str(m), slug(str(m))) for m in talk["members"]]
                if far := [i for i in ids if i in self.leads() and i not in (who, *self.reach(who))]:
                    self.tell(who, [{"to": self.head(), "what": f"I have to settle this with the {listed(map(self.called, far))}: {talk['topic']}"}])
                else:
                    self.talks.start(ids, talk["topic"], who)
        if (what := str(d.get("builders") or "").strip()) and self.racing():
            await self.tell_builders(what, wish, by)
        for t in filter(None, map(self.task, d.get("ask_first", []))):
            if not quiet and (mine(t) or leads) and t["status"] in OPEN and not self.held(t):
                self.hold(json.dumps({"task": t["id"], "on": True}), by)
        for tid in d.get("cancel") or ():
            if (t := self.task(tid)) and mine(t) and t["status"] in OPEN:
                await self.cancel(t, DROPPED)
        self.introduce(fresh := [i for i in self.leads() if i not in there])
        for i in fresh:
            if i != self.head() and not any(self.boss(t) == i for t in self.s["tasks"] if t["status"] in OPEN):  # it sees for itself what its part needs
                self.aside(self.hear(i, P.begin(self.lead(i).get("area", "")), Note(self.chair(), wish=wish, by=by)))
        self.tell(who, d.get("tell"), Note(who, note.sender if note and leads else "", (note.hops if note else 0) + 1, wish, by))
        if note:
            reply = d["reply"].strip() or "Thanks, noted."
            self.message(who, [note.sender], reply)
            if note.asked in self.leads() and note.asked != who:  # the lead orchestrator only passed it on, so the answer goes to whoever asked
                self.message(note.sender, [note.asked], f"The {self.called(who)} says: {reply}")
        elif d["reply"].strip() or chair or not shared:
            self.chat(LEAD, d["reply"], boss=who)

    def drain_inbox(self) -> None:
        while not self.inbox.empty():
            kind, text, by = self.inbox.get_nowait()
            if kind == "message":
                job = asyncio.create_task(self.steer(text, by=by))
            elif kind == "team":
                job = asyncio.create_task(self.edit(text, by))
            elif kind == "only":
                job = asyncio.create_task(self.change_only(text, by))
            elif kind == "talk":
                self.meet(text)
            elif kind == "pin":
                self.point(text, by)
            elif kind == "rollback":
                job = asyncio.create_task(self.undo(text, by))
            if kind in ("message", "team", "only", "rollback"):
                self.side.add(job)
                job.add_done_callback(self.side.discard)

    async def work(self) -> None:
        """Run until every task has settled."""
        while True:
            self.meet_helpers()
            self.drain_inbox()
            self.tick()
            for tid in [tid for tid, job in self.jobs.items() if job.done()]:
                del self.jobs[tid]
            if self.out_of_time():
                open_tasks = [t for t in self.s["tasks"] if t["status"] in OPEN]
                if open_tasks:
                    self.log("warn", "time is up: stopping open tasks and wrapping up with what's merged", tell=(notices.BAD, "Time is up"))
                    await asyncio.gather(*(self.cancel(t, NO_TIME) for t in open_tasks))
                await asyncio.gather(*self.jobs.values(), return_exceptions=True)  # what is just being taken out
                self.mind_requests()
                self.mind_ways()
                return
            if self.over_budget():
                if not self.warned_cost:
                    self.warned_cost = True
                    self.log("warn", f"cost cap reached (${self.s['cost']:.2f}): finishing running tasks only", tell=(notices.BAD, "The cost cap is reached"))
                self.settle_rest()
                for t in self.s["tasks"]:
                    if t["status"] == "pending" and t["id"] not in self.jobs:
                        await self.cancel(t, NO_MONEY)
            else:
                self.launch()
                self.pace()
            self.mind_requests()
            self.mind_ways()
            self.mind_race()
            if not self.jobs and not self.side and self.inbox.empty() and not any(
                    t["status"] in OPEN for t in self.s["tasks"]):
                return
            await self.wind_down()
            self.note_agents()
            self.store.save()
            await asyncio.wait([*self.jobs.values(), *self.side], timeout=0.5) if self.jobs or self.side \
                else await asyncio.sleep(0.5)

    # ---- what comes at the end, and begins as soon as it can -------------------------------------

    async def wind_down(self) -> None:
        """Once all the work is in the product, and only tests, reviews and corrections are left, what comes at the end doesn't have to wait for these."""
        open_ = [t for t in self.s["tasks"] if t["status"] in OPEN]
        if any(not there(t) for t in open_):
            return await self.drop_ahead()
        if open_ and not self.side and self.inbox.empty() and not self.only_pins() and not any(t["status"] == "running" and not t["fix"] for t in open_) \
                and not self.out_of_time() and not self.over_budget():
            self.look_ahead()

    def look_ahead(self, again: bool = False) -> None:
        """Three things at the same time: writing down how it's built, designing tests of how the pieces work together, and someone who uses it like a visitor.
        With `again`, what didn't work out the first time gets another try."""
        for name, job in (("docs", self.write_up), ("tests", self.seams), ("qa", self.quality)):
            old = self.ahead.get(name)
            if not old or again and old.done() and (old.cancelled() or old.exception()):
                self.ahead[name] = asyncio.create_task(job())

    async def arrives(self, name: str):
        """Wait for one of them."""
        job = self.ahead[name]
        result = await asyncio.shield(job)
        self.ahead.pop(name, None)
        return result

    async def drop_ahead(self) -> None:
        """Something new comes in, or something goes, so that was too early."""
        jobs, self.ahead = [*self.ahead.values()], {}
        for job in jobs:
            job.cancel()
        await asyncio.gather(*jobs, return_exceptions=True)

    async def seams(self) -> None:
        """Design the tests of how the pieces work together, if there is more than one. They run once everything has settled."""
        merged = [t for t in self.s["tasks"] if there(t)]
        rounds = [t.get("round", 0) for t in merged]  # a single follow-up is built and tested on top of everything, so that already covers how it fits
        if len(merged) < 2 or self.s["integration"] and self.s["integration"]["tests"] or not self.s["integration"] and (max(map(rounds.count, rounds)) < 2 or self.out_of_time()):
            return
        t, wt = self.s["integration"] or new_task(
            "integration", "How the pieces work together",
            "All tasks merged into one project. Each already has its own tests, so test what those can't: the "
            "seams between the pieces, whole user journeys through the project, and failures that cross from "
            "one part to another. The goal and conventions are the spec.\n\nParts:\n" +
            "\n".join(f"- {m['title']}: {', '.join(m['files'])}" for m in merged)), self.home / "_seams"
        try:
            await self.copy(wt)
            await self.design_tests(t, wt, self.s["base_sha"], "Each piece has passed its own check. Everything runs together once your tests are there.")
            self.s["integration"] = t
        finally:
            self.clear(wt)
        self.store.save()

    async def make_up(self) -> None:
        """What went into the product but was never approved, say because you cancelled it, still brings its tests. If it had none yet, it gets them now. It can't land without."""
        for t in [t for t in self.s["tasks"] if t.get("sha") and t["status"] != "done"]:
            late, wt = {**t, "phases": []}, self.home / "_late"
            if not t["tests"]:
                if self.out_of_time() or self.over_budget():
                    continue
                try:
                    await self.copy(wt)
                    await self.design_tests(late, wt, g.out(wt, "rev-parse", "HEAD"), t.get("seen_to") or "Nothing has been run yet.")
                except RunFailed as e:
                    self.log("warn", str(e), t["id"])
                    continue
                finally:
                    self.clear(wt)
                t["tests"] = late["tests"]
            self.keep_tests([*self.test_files(t), *self.mends(late)], "Add tests", f"{t['title']}: tests", t["id"])
            self.share_mends(late)

    async def combined_check(self) -> tuple[bool, str]:
        """Everything we can run against the merged result: the project's own check, every task's
        tests again, and tests of how the pieces work together."""
        plan, wt, merged = self.s["plan"], self.home / "_check", [t for t in self.s["tasks"] if there(t)]
        await self.copy(wt, new=True)  # so it can't pass on something that only happens to lie around here
        bare = [t["title"] for t in merged if t.get("sha") and not t["tests"]]  # it was stopped before it had any
        good, report = not bare, [f"These parts are in the product, but nobody has tested them, so it can't land like this: {', '.join(bare)}"] if bare else []
        commands = {plan["verify"]: "Project check"} if plan["verify"] else {}
        for t in merged:
            if t["tests"] and t["tests"]["paths"]:
                commands.setdefault(t["tests"]["command"], f"Tests for {t['title']}")
        for command, label in commands.items():
            ok, tail = await self.sh(command, wt, "combined")
            good &= ok
            self.log("verify", f"{'passed' if ok else 'FAILED'} on the combined result: {command}" +
                     ("" if ok else f"\n{tail[-1500:]}"), sha=self.s["checks"][-1]["sha"])
            report.append(f"{label}: `{command}` {'passed' if ok else f'FAILED:{chr(10)}{tail[-2500:]}'}")
        g.scrub(wt)

        if (t := self.s["integration"]) and t["tests"] and len(merged) > 1:
            self.keep_tests(self.test_files(t), "Add integration tests", "Tests of how the pieces work together")
            g.scrub(wt)
            g.git(wt, "checkout", "--detach", self.s["integ"])
            ok, text = await self.run_tests(t, wt)
            good &= ok
            g.scrub(wt)
            report.append(f"Your integration tests: {text}")
        if have := self.versions():
            have[-1].update(good=good, whole=good)
        if plan.get("lint"):
            ok, tail = await self.sh(plan["lint"], wt, "lint")
            g.scrub(wt)
            report.append(f"Linters: `{plan['lint']}` {'passed' if ok else f'found something. This alone does not stop it from landing:{chr(10)}{tail[-2500:]}'}")
        enough, covered = await self.coverage(wt)
        good &= enough
        report += filter(None, [covered, (await self.vulnerable(wt, self.s["base_sha"]))[0], await self.open_result(wt)])
        g.scrub(wt)
        return good, "\n\n".join(report) or "Nothing could be run."

    def went(self) -> str:
        """What didn't go smoothly in this run, as facts to learn from."""
        lines = []
        for t in self.s["tasks"]:
            worked = sum((x["end"] or time.time()) - x["start"] for x in t["spans"]) / 60
            why = [" ".join(e["text"].removeprefix("sent back: ").split())[:300] for e in self.store.events if e["kind"] == "revise" and e["task"] == t["id"]]
            facts = [*(f"sent back: {w}" for w in why[:4]), t.get("handovers") and f"given a fresh start {t['handovers']}x",
                     t["status"] in ("failed", "blocked") and f"{t['status']}: {' '.join(t['error'].split())[:300]}",
                     t["minutes"] and worked > 2 * t["minutes"] and worked > 5 and f"took {worked:.0f} min instead of {t['minutes']}"]
            if facts := [f for f in facts if f]:
                lines.append(f"- {t['title']} (on {t['agent']})" + "".join(f"\n  - {f}" for f in facts))
        return "\n".join(lines)

    async def write_up(self) -> tuple[str, str, list[str]]:
        """Bring ARCHITECTURE.md up to date with what was merged: which file it is, what it should say, and which tasks that covers. Nothing if it can stay as it is."""
        how, s, no = self.cfg.run["docs"], self.s, ("", "", [])
        done = sorted(t["id"] for t in s["tasks"] if there(t))
        if how == "off" or done == s.get("documented") or self.out_of_time() or self.over_budget():
            return no
        names = g.git(self.integ_wt, "ls-files", "-z").stdout.split("\0")
        name = next((n for n in names if n.lower() in ("architecture.md", "docs/architecture.md")), "")
        if how == "auto" and not name and any(Path(n).suffix.lower() in CODE for n in g.git(self.integ_wt, "ls-tree", "-r", "--name-only", "-z", s["base_sha"]).stdout.split("\0")):
            return no  # their project, and they keep no such document
        if s.get("documented") and not name:
            return no  # somebody has taken it out since
        path = self.integ_wt / (name or "ARCHITECTURE.md")
        if path.is_symlink():
            return no
        self.log("step", "writing down how the project is built")
        try:
            d = await self.think(P.docs(s["goal"], self.rules(), s["tasks"], system.read(path)[:40_000] if name else "", path.name), P.DOCS, self.integ_wt)
        except RunFailed as e:
            self.log("warn", f"{path.name} wasn't updated: {e}")
            return no
        return path.relative_to(self.integ_wt).as_posix(), d["text"].strip(), done

    def document(self, name: str, text: str, done: list[str]) -> None:
        """Before the last check, so that is what gets checked and reviewed."""
        if done:
            self.s["documented"] = done
        if not text:
            return
        g.scrub(self.integ_wt)
        path, onto = self.integ_wt / name, g.out(self.integ_wt, "rev-parse", "HEAD")
        there_, who = path.exists(), self.s.get("authors", {}).get(self.s.get("by"))
        system.write(path, text + "\n")
        g.git(self.integ_wt, "add", "--", name)
        if g.git(self.integ_wt, "diff", "--cached", "--quiet", check=False).returncode:
            g.git(self.integ_wt, "commit", *([f"--author={who['name']} <{who['email']}>"] if who else []), "-m", f"{'Update' if there_ else 'Add'} {path.name}")
            sha = g.out(self.integ_wt, "rev-parse", "HEAD")
            self.version(sha, onto, "How the project is built", "", good=None)
            self.log("step", f"{'updated' if there_ else 'wrote'} {path.name}")
        self.store.save()

    def keep_tests(self, files: list[dict], message: str, title: str, task: str = "integration") -> None:
        """Commit tests of the whole before they run, so what gets approved is the commit they ran on."""
        g.scrub(self.integ_wt)
        self.put_tests(files, self.integ_wt)
        onto = g.out(self.integ_wt, "rev-parse", "HEAD")
        g.git(self.integ_wt, "add", "-A")
        if g.git(self.integ_wt, "diff", "--cached", "--quiet", check=False).returncode:
            who = self.s.get("authors", {}).get(self.s.get("by"))
            g.git(self.integ_wt, "commit", *([f"--author={who['name']} <{who['email']}>"] if who else []), "-m", message)
            self.version(g.out(self.integ_wt, "rev-parse", "HEAD"), onto, title, task, good=None, what="tests")

    def seal(self) -> None:
        """Record that this exact commit is approved."""
        g.scrub(self.integ_wt)
        sha, _, _ = g.where(self.integ_wt)
        ran = [c for c in self.s["checks"] if c["what"] in ("combined", "tests")]
        if ran and ran[-1]["sha"] != sha:
            raise g.GitError(f"{sha[:7]} isn't the commit the last tests ran on")
        self.s["approved_sha"] = sha
        g.approve(self.root, sha)

    def recover(self) -> None:
        """Pick up the pieces after a crash or power cut: stray processes, locks, and merges we didn't get to record."""
        s, notes = self.s, self.store.path / "running"
        s["queue"], s["asks"] = [], requests(s)
        for a in s["asks"]:  # nobody could answer meanwhile
            self.start_clock(a)
        if n := system.reap(notes):
            self.log("warn", f"ended {n} process{'es' * (n != 1)} left over from before")
        system.Group.notes = notes
        if not self.home.exists():
            return
        sweep(s["id"])
        for lock in g.stale_locks(self.root, [p for p in self.home.iterdir() if (p / ".git").exists()], f"agentos/{s['id']}"):
            lock.unlink(missing_ok=True)
        for t in s["tasks"]:
            wt, was = self.home / t["id"], t.pop("was", "")
            if not (wt / ".git").exists():
                continue
            if was == "merging" and (sha := g.already_merged(wt, self.branch(t), s["integ"])) and sha != t.get("sha"):
                if sha not in [c["sha"] for c in s["commits"]]:
                    self.merged(t, sha, g.out(self.root, "rev-parse", f"{sha}^"))
                if t.get("approved") or "ours" not in t:  # before there was a difference, it always was
                    self.finish(t)
            elif was in ("verifying", "testing"):  # the work was committed by then, and what lies around is from trying it out
                g.scrub(wt)

    async def execute(self) -> None:
        """Everything from planning to landing. Leaves the outcome in state['status']."""
        s = self.s
        self.main = asyncio.current_task()
        try:
            self.meet_helpers()
            if not self.agents:
                raise RunFailed("no agent CLI found. Install at least one of claude, codex, agy, gemini or opencode, "
                                "then check with `agentos doctor`.")
            if not self.staff():
                raise RunFailed(f"you allow only {listed(self.s['only'])}, which can't work here. Allow others in the window, or with `agentos only all`.")
            self.note_agents()
            self.recover()
            self.sweep_branches()
            try:
                await self.box.ready()
                system.commands_elsewhere = self.box.about()
            except SandboxError as e:
                raise RunFailed(str(e)) from None
            await self.set_out()
            if s["status"] in ("planning", "approval"):
                if not (s["status"] == "approval" and s["tasks"]):
                    await self.make_plan(by=s.get("by", ""))
                    if s["status"] == "answered":
                        self.clear(self.integ_wt)
                        return g.delete_branch(self.root, s["integ"])
                await self.approval()
                agreed(self.root, s["plan"])
            s["status"] = "running"
            self.store.save()
            while s["pins"]:
                self.pinned(s["pins"].pop(0))
            fresh = not any(t["started"] for t in s["tasks"]) and not s["talks"] and not s.get("quick") and not s.get("race")
            led = self.several() and bool(self.head())
            if fresh and self.memory.runs:
                self.brief_everyone(P.briefed(self.story()))
            if fresh and s["plan"]["conventions"]:
                self.message(self.chair(), self.others(self.chair()) if led else [ALL], s["plan"]["conventions"])
            if fresh and self.several():
                self.introduce(self.others(self.chair()))
                s["plan"].setdefault("talks", []).insert(0, {"members": self.leads(), "topic": P.FITTING_LED if led else P.FITTING, "by": self.chair(), "wait": True})
            for talk in s["talks"]:
                if talk["status"] == "open":  # interrupted when the run was stopped
                    self.talks.spawn(talk)
            while s["plan"].get("talks"):
                self.talks.start(**s["plan"]["talks"].pop(0))
            await self.comply()  # what may be used can have changed since this run was stopped
            for t in s["tasks"]:
                if t["status"] == "cancelled" and t.get("sha") and not t.get("stays"):  # it was to come out of the product when the run was stopped
                    self.see_off(t)
            if s.get("race") and not self.entries():
                self.line_up()
            await self.rounds()
        except RunFailed as e:
            s["status"], s["error"] = "failed", str(e)
            self.log("error", str(e))
        except asyncio.CancelledError:
            s["status"] = "stopped"
            raise
        finally:
            for job in [*self.jobs.values(), *self.side]:
                job.cancel()
            await asyncio.gather(*self.jobs.values(), *self.side, self.drop_ahead(), return_exceptions=True)
            self.jobs.clear()
            await asyncio.to_thread(self.eyes.close)
            for t in s["tasks"]:
                if t["status"] in OPEN:
                    enter(t, "pending")
            s["ended"] = time.time()
            self.note_agents()
            self.store.save()
            if s["approved"] and s["status"] in ("failed", "stopped"):
                self.remember()

    def start_over(self) -> None:
        """The user doesn't want what was merged before and hasn't landed."""
        self.log("step", f"starting over from {self.s['base_branch']}. What was merged before and hasn't landed stays on {self.s['onto'][-1]['branch']}")
        self.s["onto"] = []
        for r in self.memory.runs:
            r["here"] = False
        g.git(self.integ_wt, "reset", "--hard", g.out(self.root, "rev-parse", "HEAD"))
        self.s["base_sha"] = g.out(self.integ_wt, "rev-parse", "HEAD")

    async def set_out(self) -> None:
        """A run starts from where the user is. If the runs before it merged something that hasn't landed, it goes on from there, together with what the user has added since."""
        s = self.s
        have = [x["branch"] for x in s.get("onto") or () if g.has_branch(self.root, x["branch"])]
        await self.prepare(self.integ_wt, s["integ"], have[-1] if have else "HEAD")
        if s.get("base_sha"):
            return
        if have and g.bring_in(self.integ_wt, g.out(self.root, "rev-parse", "HEAD")):
            self.log("step", "starting from what was merged before, which hasn't landed yet. It lands together with this run")
        elif s.get("onto"):
            s["onto"] = []
            for r in self.memory.runs:
                r["here"] = False
            if have:  # it's at your branch now
                self.log("warn", f"what was merged before hasn't landed, and it doesn't fit your branch any more. So this run starts from your branch. The other work is still on {have[-1]}")
        s["base_sha"] = g.out(self.integ_wt, "rev-parse", "HEAD")

    async def rounds(self) -> None:
        s, test_fixes, since = self.s, 0, ""
        while True:
            await self.work()
            merged = [t for t in s["tasks"] if there(t)]
            if not merged and (s.get("quick") or s.get("race")) and all(t["status"] == "cancelled" for t in s["tasks"]) and not self.out_of_time():  # they changed their mind, or liked none of the ways
                return self.nothing_changed()
            if not merged:
                raise RunFailed("no version was finished, so there is nothing to land" if s.get("race") else "no task finished, so there is nothing to land")
            unfinished = [t["id"] for t in s["tasks"] if t["status"] != "done"]
            try:
                small = self.all_seen()
                if not small:
                    self.look_ahead(again=True)
                    self.document(*await self.unless_pointed(self.arrives("docs")))
                    await self.unless_pointed(self.arrives("tests"))
                    await self.unless_pointed(self.make_up())
                self.log("step", "testing the combined result")
                ok, verified = await self.unless_pointed(self.combined_check())
                verified, since = f"{since}\n\n{verified}" if since else verified, ""
                cut_short = self.out_of_time() or self.over_budget()
                if small and ok and not cut_short:  # each of them was looked at and decided on, on top of everything else
                    if not self.inbox.empty() or self.side:
                        continue
                    s["result"], complete = self.what_changed(), True
                    break
                if not small and (used := await self.unless_pointed(self.arrives("qa"))):  # also if something else fails, so that all of it is put right in one go
                    verified += f"\n\n{used}"
                left = 0 if cut_short else self.cfg.run["max_rounds"] - s["round"]
                said, unready = await self.reports(verified) if self.several() and not cut_short else ("", {})
                if unready and not self.head() and left > 0 and await self.carry_on(unready):
                    continue
                self.log("step", f"{self.called(self.chair())} is reviewing the combined result")
                leads, hands = self.how(self.chair()) == "leads", self.hands(self.chair())
                schema = P.hiring(P.FINAL if hands else P.heading(P.FINAL), self.staff())
                if asks := self.permission(self.chair()):
                    schema = P.asking(schema)
                stuck = ""
                while True:
                    with self.pictures(WHOLE, self.integ_wt) as shown:
                        d = await self.unless_pointed(self.think(P.final(s["goal"], self.rules(), s["team"], s["tasks"],
                                                     self.models(),
                                                     verified + P.shown(shown, True), self.clock(), left, self.s["size"],
                                                     "" if ok else listing([c for c in self.earlier() if c["good"]]), self.went(), self.memory.lessons, self.brief(), P.reported(said, bool(self.head())), leads, hands, asks, self.followed(), stuck),
                                             P.telling(schema, self.others(self.chair()), "leads") if leads else schema, self.integ_wt))
                    mend, todo = not ok and not cut_short and test_fixes < TEST_FIXES, bool(d.get("tasks") or d.get("tell")) and left > 0
                    fix_tests = d["fix_tests"].strip() if mend and self.all_tests({}) else ""
                    check = d.get("fix_check", "").strip() if mend and s["plan"]["verify"] and not self.cfg.project["verify"] else ""
                    check = "" if check == s["plan"]["verify"] else check
                    back = d.get("rollback", "").strip() if not ok and not cut_short else ""
                    done = d["done"] and (ok or not todo)
                    if stuck or cut_short or ok and done or todo or fix_tests or check or back or left <= 0 and not mend or not self.inbox.empty() or self.side:
                        break
                    stuck = P.stuck(d, ok, left > 0, mend, hands)
                    self.log("step", "nothing would come of that answer, so it's asked once more")
            except Pointed:
                await self.drop_ahead()
                self.log("step", "you want something changed, so the last checks come after that")
                continue
            except RunFailed as e:
                await self.drop_ahead()
                self.log("warn", f"not approved, because the final check could not run: {e}")
                complete = False
                s["result"] = "The tasks are merged, but the orchestrator could not do its final check, so nothing has landed."
                break
            s["result"] = d["summary"]
            s["lessons"] = learned(d.get("lessons"))
            self.decide(d.get("decisions"))
            if not cut_short and (not self.inbox.empty() or self.side):
                continue  # the user said something meanwhile
            if d.get("found") and s.get("qa"):
                s["qa"]["found"] = d["found"]
                self.log("qa", "what becomes of these problems:\n" + P.becomes(d["found"]))
            if fix_tests:
                self.log("test", f"correcting its own tests: {fix_tests}")
                since = await self.correct_tests(fix_tests, verified)
            if check:
                s["plan"]["verify"] = check
                s["clean"].pop("verify", None)
                self.log("test", f"correcting the project check: {check}")
            if fix_tests or check:
                test_fixes += 1
                if done or not todo:
                    continue  # else they're tried after the follow-up
            if back:
                try:
                    self.go_back(self.find_version(back))
                except (ValueError, g.GitError) as e:
                    self.log("warn", f"nothing was undone: {e}")
                else:
                    if not todo:
                        continue  # so check what's there now
            if done or not todo:
                waits = [] if self.head() else [f"the {self.called(i)} says: {why}" for i, why in unready.items()]  # equals all have to agree
                if ok and d["done"] and waits:
                    s["result"] += "\n\nThis hasn't landed, because not every orchestrator is ready: " + "; ".join(waits)
                complete = ok and d["done"] and not (cut_short and unfinished) and not waits
                for t in [t for t in merged if t["status"] != "done"] if complete else ():
                    enter(t, "done")
                    t.update(approved=g.where(self.integ_wt)[1], error="", stays="", kept_branch="")
                    self.log("review", "approved after all, in the last review", t["id"])
                    g.delete_branch(self.root, self.branch(t))
                break
            s["round"] += 1
            before = len(s["tasks"])
            try:
                new, recruits = self.adopt(d.get("tasks") or [], d.get("team") or [], self.chair() if leads else "")
                for t in new:
                    t["by"] = s.get("by", "")
                s["tasks"] += new
                self.hire(recruits, new, who=self.chair())
                if d.get("tell"):
                    await self.hand_out(d["tell"])
            except (ValueError, KeyError, TypeError) as e:
                self.log("warn", f"follow-up plan was unusable: {e}")
                complete = False
                break
            if not (new := s["tasks"][before:]):
                s["result"] += "\n\nThis hasn't landed, because something is still missing, and nobody could do anything about it."
                complete = False
                break
            self.log("step", f"follow-up round {s['round']}: " + ", ".join(t["title"] for t in new))
            self.store.save()
        if complete:
            try:
                self.seal()
            except g.GitError as e:
                self.log("warn", f"could not commit the integration tests: {e}")
                complete = False
        s["status"] = "done" if complete else "partial"
        if not complete and (never := [t["title"] for t in s["tasks"] if t.get("sha") and t["status"] != "done"]):
            s["result"] += f"\n\nIn the product, but never approved: {', '.join(never)}."
        self.log("result", s["result"])
        self.store.save()
        self.remember()
        if complete and self.cfg.run["land"] == "auto":
            try:
                self.land()
            except g.GitError as e:
                self.log("warn", f"finished, but not landed: {e}")
            else:
                if not self.pulls_on():
                    await self.push_for(s.get("by", ""))
        if complete and self.pulls_on():
            await self.pull_request()
        if complete and s["landed"] and not s.get("simulated"):
            try:
                from . import health
                await asyncio.to_thread(health.from_run, self.root, s)
            except (OSError, g.GitError, KeyError, TypeError) as e:
                self.log("warn", f"how the project is doing wasn't written down: {e}")

    def nothing_changed(self) -> None:
        self.s.update(status="done", result="Nothing was changed.")
        self.log("result", self.s["result"])
        self.clear(self.integ_wt)
        g.delete_branch(self.root, self.s["integ"])

    def pulls_on(self) -> bool:
        return settings(self.root).get("pull_requests") is True and not self.s.get("simulated")

    async def pull_request(self) -> None:
        self.log("step", "opening a pull request")
        try:
            made = self.s["pull"] = await asyncio.to_thread(pulls.open_for, self.root, self.s)
        except (pulls.PullError, g.GitError, OSError, KeyError, TypeError) as e:
            self.log("warn", f"no pull request was opened: {e}", tell=(notices.BAD, "The pull request didn't work"))
        else:
            self.log("done", (f"added to the open pull request: {made['url']}" if made["added"] else f"opened a pull request: {made['url']}" if made["number"] else
                              f"pushed the branch {made['branch']}. There is no login here that may open a pull request, so finish it at {made['url']}"),
                     tell=(notices.INFO, "The pull request is up to date" if made["added"] else "The pull request is open" if made["number"] else "Finish the pull request"))
        self.store.save()

    async def push_for(self, by: str) -> None:
        """What a teammate asked for goes to GitHub from their computer, with their login. What the host asked for,
        the host pushes, whenever they like."""
        s, branch = self.s, self.s["base_branch"]
        if not by or not self.helpers or not (repo := g.remote_repo(self.root)):
            return
        sha = g.out(self.root, "rev-parse", "HEAD")
        if sha not in g.approved(self.root):  # it landed on top of something that wasn't part of this run
            self.log("warn", f"not pushed: {branch} has commits the orchestrator hasn't checked. Push it yourself with git push")
            return
        ok, why = await self.helpers.push(by, self.root, sha, branch)
        if ok:
            g.git(self.root, "update-ref", f"refs/remotes/origin/{branch}", sha)
            s["pushed"] = f"pushed to {repo} ({branch}) by {by}"
            self.log("done", s["pushed"], sha=sha)
        else:
            self.log("warn", f"not pushed: {why}. Push it yourself with git push")
        self.store.save()

    def land(self) -> str:
        s = self.s
        msg = g.land(self.root, s["base_branch"], s["integ"], s["goal"].strip().splitlines()[0][:70])
        s["landed"] = msg
        self.log("done", msg)
        for wt in (self.integ_wt, self.home / "_check"):
            self.clear(wt)
        g.delete_branch(self.root, s["integ"])
        for x in s.get("onto") or ():  # work of earlier runs that has come along
            try:
                Store.note(self.store.path.parent / x["run"], landed="landed with a later run")
            except (OSError, ValueError):
                pass
        self.store.save()
        self.remember()
        return msg
