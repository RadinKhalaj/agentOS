"""Configuration: built-in defaults < packs you added (see packs.py) < ~/.config/agentos/config.toml < <repo>/.agentos/config.toml."""

from __future__ import annotations

import copy
import difflib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import tomllib
from dataclasses import dataclass, field, fields
from pathlib import Path

from . import keys, system


class ConfigError(Exception):
    pass


@dataclass
class Agent:
    name: str
    cli: list[str]  # candidates; the first one installed is used
    model: str = ""
    effort: str = ""
    good_at: str = ""
    price: str = ""  # dollars per million tokens, in / out. Only tells the orchestrator which are cheap
    max_parallel: int = 2
    enabled: bool = True
    command: list[str] = field(default_factory=list)  # only for cli = "command"
    args: list[str] = field(default_factory=list)  # extra flags, passed through
    record: str = ""  # how its work held up so far
    lender: str = ""  # the teammate whose computer and account it runs on. Empty = this one

    def dollars(self) -> float:
        """For a million tokens in and out. Nobody said = the most, so it's never taken for a cheap one."""
        numbers = [float(n) for n in re.findall(r"\d+(?:\.\d+)?", self.price)]
        return sum(numbers) if numbers else 1e9

    def resolve_cli(self) -> str | None:
        """The adapter to use, or None when nothing suitable is installed."""
        if self.lender:
            return self.cli[0]
        for cli in self.cli:
            binary = self.command[0] if cli == "command" and self.command else PLUGINS[cli]["command"][0] if cli in PLUGINS else sys.executable if cli == "simulate" else cli
            if shutil.which(binary):
                return cli
        return None


# Who leads when the user doesn't say: the first of these that's installed.
LEADERS = ["opus", "astra", "grok", "neon", "fable", "sonnet"]
VENDORS = {"anthropic": "opus", "claude": "opus", "openai": "astra", "gpt": "astra", "codex": "astra",
           "google": "neon", "gemini": "neon", "xai": "grok"}
ALL = ("all", "any", "anyone", "everyone", "everything")  # what people say for no limit
REMOVED = {"run.max_parallel": "it's now run.max_agents: the orchestrator picks the team size, up to that many",
           "run.review": "every change is now tested and reviewed by the orchestrator before it is merged"}

DEFAULTS = {
    "orchestrator": {"agent": "auto", "fallback": ["auto"], "effort": "", "instructions": "", "count": 0, "others": [], "lead": "auto", "answer_minutes": 2},
    "run": {
        "only": [],
        "max_agents": 8,
        "max_revisions": 2,
        "max_handovers": 4,
        "max_rounds": 2,
        "check_pushes": True,
        "spend": "balanced",
        "second_review": "auto",
        "qa": "auto",
        "docs": "auto",
        "machines": [],
        "panes": False,
        "task_timeout_min": 30,
        "max_cost_usd": 0,
        "autonomy": "guarded",
        "conflicts": "ask",
        "approve": "marked",
        "land": "auto",
        "port": 7777,
    },
    "project": {"setup": "", "verify": "", "lint": "", "coverage": "", "copy": [".env", ".env.local"]},
    "sandbox": {"containers": "auto", "image": "", "network": True, "memory": ""},
    "checks": {"vulnerabilities": "fix", "lint": "auto", "coverage": "auto", "min_coverage": 0, "outdated": "report"},
    "maintenance": {"minutes": 60, "max_cost_usd": 5},
    "plugins": {},
    "agents": {
        "opus": {
            "cli": "claude", "model": "claude-opus-5-6", "effort": "high", "max_parallel": 3, "price": "4 / 20",
            "good_at": "architecture, tricky backend logic, integration, debugging",
        },
        "fable": {
            "cli": "claude", "model": "claude-fable-5-2", "effort": "high", "max_parallel": 2, "price": "8 / 40",
            "good_at": "the single hardest task: long, ambiguous or algorithmically deep work. "
                       "Slowest and most expensive, so use sparingly",
        },
        "sonnet": {
            "cli": "claude", "model": "claude-sonnet-5-6", "effort": "medium", "max_parallel": 4, "price": "2 / 10",
            "good_at": "fast, well-specified feature work: UI components, CRUD, API routes, tests, docs",
        },
        "astra": {
            "cli": "codex", "model": "gpt-6.3-astra", "effort": "high", "max_parallel": 3, "price": "8 / 40",
            "good_at": "terminal-heavy work, backend services, infra and scripts, hard bug fixes",
        },
        "neon": {
            "cli": ["agy", "gemini"], "model": "gemini-4-neon", "max_parallel": 3, "price": "3 / 15",
            "good_at": "frontend and visual work, multimodal features, large-context reading; good value",
        },
        "grok": {
            "cli": "grok", "model": "grok-4.6", "effort": "high", "max_parallel": 3, "price": "2 / 6",
            "good_at": "quick iteration, scripting and backend work, a second opinion from another vendor",
        },
    },
}

CONFIGURABLE = ("cli", "model", "effort", "good_at", "price", "max_parallel", "enabled", "command", "args")
KNOWN_CLIS = {"claude", "codex", "gemini", "agy", "grok", "opencode", "command"}
# CLIs that someone taught AgentOS to use, in a [plugins.NAME] section: how to start it and how to read what it says.
PLUGIN = {"about": str, "install": str, "command": list, "model": list, "effort": list, "resume": list, "readonly": list, "writing": list,
          "output": str, "text": str, "session": str, "cost": str, "tokens": str, "error": str}
PLUGINS: dict[str, dict] = {}  # those in the config that was loaded last

TEMPLATE = """\
# AgentOS config for this project. Everything here is optional: delete what you don't need.
# To reuse settings across hackathons, put the same file at ~/.config/agentos/config.toml
# (on Windows: %APPDATA%\\agentos\\config.toml).

[orchestrator]
agent = "auto"          # designs the team, writes the tests, reviews every change. Any agent below, from any
                        # vendor: "opus", "astra", "neon", "grok"... "auto" = the best one you have installed
fallback = ["auto"]     # who takes over if it's rate limited. "auto" = any other; [] = wait for it instead
effort = ""             # how hard it thinks: "low", "medium" or "high". Empty = as set for that agent below
instructions = ""       # how you want it to lead, e.g. "Keep the team small. Be strict about accessibility."
count = 0               # how many orchestrators share the project, 1 to 5. 0 = the one above decides, and it's usually one
others = []             # who else orchestrates, e.g. ["astra", "grok"]. Then it's exactly these and the one above, unless count is higher
lead = "auto"           # who leads the others, if there are several: one of them by name, "none" = they are equals and decide
                        # together, "auto" = the one above decides
answer_minutes = 2      # if one that doesn't lead the others needs another agent, it asks you. How long you have to answer until the lead
                        # orchestrator decides in your place. 0 = it waits for you

[run]
only = []               # the agents it may use for everything it hands out, e.g. ["astra", "opus", "sonnet"]. Empty = all of them.
                        # Also in the window, and with `agentos only astra opus sonnet`, which win over this
max_agents = 8          # ceiling on team size; the orchestrator decides how many it actually needs
max_revisions = 2       # times a failing task goes back to its agent before the orchestrator reconsiders who does it
max_handovers = 4       # times it may then give the task a fresh start, with the same agent or another one
max_rounds = 2          # follow-up rounds the orchestrator may add at the end
check_pushes = true     # git pre-push hook: nothing leaves this machine without the orchestrator's approval
spend = "balanced"      # which models get the work: "low" = the cheapest that can do it, "best" = the strongest there are
second_review = "auto"  # another model also reads the work before the orchestrator decides. "auto" = for hard tasks,
                        # "always" = for every task, "off" = never
qa = "auto"             # an agent uses the finished product like a person would. "auto" = if several tasks were merged
                        # and there is time, "always", or "off"
docs = "auto"           # keep ARCHITECTURE.md up to date with what was built: "auto" = in projects that have one or that AgentOS started,
                        # "always", or "off"
machines = []           # your other computers that take work too, over SSH, e.g. ["me@desktop"]. AgentOS has to be installed there
task_timeout_min = 30
panes = false            # open a terminal pane per agent when run inside tmux, zellij or cmux
max_cost_usd = 0        # stop launching tasks past this; 0 = no cap (see README: Costs)
autonomy = "guarded"    # "guarded" keeps each CLI's own safety; "yolo" skips all permission checks
approve = "marked"      # whose finished work waits for your OK before it's merged: "marked" = tasks you mark in the window, or ask for, "all" = every task
conflicts = "ask"       # when two agents changed the same lines and one has worked it out: "ask" shows you before it's merged
                        # (not with --yes), "auto" merges it if the tests and the review pass
land = "auto"           # "auto" merges a clean run into your branch; "manual" waits for `agentos land`
port = 7777

[project]
setup = ""              # run in every fresh worktree, e.g. "npm install". Empty = orchestrator decides
verify = ""             # run on the combined result, e.g. "npm test". Empty = orchestrator decides
lint = ""               # linters and type checkers, e.g. "npm run lint". Empty = orchestrator decides
coverage = ""           # runs the tests and writes a coverage report, e.g. "npx vitest run --coverage". Empty = orchestrator decides
copy = [".env", ".env.local"]  # untracked files each worktree needs (never committed)

[checks]
vulnerabilities = "fix"  # looks the dependencies' names and versions up at osv.dev. "fix" = an agent that adds one with a serious
                        # known hole has to replace it, "report" = only tell the orchestrator, "off" = don't look
lint = "auto"           # "auto" = what was clean has to stay clean, "off" = don't run it
coverage = "auto"       # "auto" = measure which lines the tests run, "off" = don't
min_coverage = 0        # percentage of this run's new lines that tests must run, or it doesn't land. 0 = just report it
outdated = "report"     # `agentos health` asks npm and PyPI for newer versions of what the project uses. "off" = don't

[maintenance]            # what one `agentos maintain` may use
minutes = 60
max_cost_usd = 5        # as far as the CLIs report what they cost. 0 = no cap

[sandbox]                # where setup, checks and tests run. (The agents themselves use each CLI's own sandbox.)
containers = "auto"     # "auto" = in a container if Docker or Podman is running, else directly on this computer.
                        # "always" = in a container, or not at all. "off" = directly on this computer
image = ""              # empty = one with Node, Python and a C toolchain. Or your own, e.g. "golang:1.25"
network = true          # false = no internet for these commands, which also means setup can't download anything
memory = ""             # the most each may use, e.g. "4g". Empty = no limit

# Built-in agents: opus, fable, sonnet (claude), astra (codex), neon (agy or gemini), grok (grok).
# Override any field, or switch one off:
#
# [agents.fable]
# enabled = false
#
# Add your own. cli is claude, codex, gemini, agy, grok, opencode, command, or a plugin:
#
# [agents.glm]
# cli = "opencode"
# model = "opencode/glm-5.3-flash-free"
# good_at = "cheap boilerplate"
#
# [agents.aider]
# cli = "command"
# command = ["aider", "--yes", "--no-auto-commits", "--message-file", "{prompt_file}"]
# good_at = "small edits"
#
# Teach AgentOS another CLI, so that several agents can use it, go on where they stopped, and report what they cost:
#
# [plugins.mycli]
# command = ["mycli", "run", "{options}", "--prompt-file", "{prompt_file}"]   # or {prompt}; without either it gets the prompt on stdin
# model = ["--model", "{model}"]          # these are added at {options}, each when it applies
# resume = ["--resume", "{session}"]
# readonly = ["--no-edit"]                # for planning and reviewing
# output = "jsonl"                        # what it prints: "text", "json" or "jsonl"
# text = "result.message"                 # where in that JSON to find things
# session = "session_id"
# cost = "usage.dollars"
#
# [agents.mine]
# cli = "mycli"
# model = "some-model"
"""


def _ask(*argv: str) -> str:
    try:
        return subprocess.run(system.resolve(list(argv)), env={**os.environ, **keys.env(argv[0])}, capture_output=True, stdin=subprocess.DEVNULL, timeout=10,
                              encoding="utf-8", errors="replace").stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def _codex_models() -> list[tuple[str, str]]:
    try:
        found = [m for m in json.loads(_ask("codex", "debug", "models"))["models"] if m.get("visibility") == "list"]
        return [(m["slug"], m.get("description") or "") for m in sorted(found, key=lambda m: m.get("priority", 99))]
    except (ValueError, KeyError, TypeError, AttributeError):
        return []


def _grok_models() -> list[tuple[str, str]]:
    return [(m, "") for m in re.findall(r"^\s*[*-]\s+(grok-[\w.-]+)", _ask("grok", "models"), re.M)]


# How to find out what else a CLI can run. Claude's has no such command.
LISTS = {"claude": lambda: [("claude-haiku-5-5", "quick, simple and well-specified changes; the cheapest Claude")],
         "codex": _codex_models, "grok": _grok_models}


@dataclass
class Config:
    orchestrator: dict
    run: dict
    project: dict
    sandbox: dict
    checks: dict
    agents: dict[str, Agent]
    extra: dict[str, Agent] = field(default_factory=dict)  # what else the installed CLIs offer. Only used if the user picks it
    maintenance: dict = field(default_factory=lambda: dict(DEFAULTS["maintenance"]))
    only_at: float = 0.0  # when the user said which agents may be used, if that wasn't in a config file. What they said last counts

    def discover(self) -> None:
        """Ask the CLIs which other models this account can use."""
        have = {a.resolve_cli() for a in self.installed().values()}
        known = {a.model for a in self.agents.values()}
        for cli in [c for c in LISTS if c in have]:
            for model, about in LISTS[cli]():
                if model not in known and model not in self.agents:
                    self.extra[model] = Agent(model, [cli], model, "" if cli == "claude" else "high", about, max_parallel=3)
        self.limit(self.run["only"], self.only_at)  # they may have allowed one of these

    def use(self, name: str) -> None:
        """The user picked this one, so from now on it's an agent like the others."""
        if name in self.extra:
            self.agents[name] = self.extra.pop(name)

    def choices(self) -> dict[str, str]:
        """Everything the user can pick, with its model."""
        return {n: a.model for n, a in [*self.installed().items(), *self.extra.items()]}

    def installed(self) -> dict[str, Agent]:
        return {n: a for n, a in self.agents.items() if a.enabled and a.resolve_cli()}

    def find(self, name: str) -> str:
        """An agent by its name, vendor or model id."""
        name = name.strip().lower()
        for n, a in [*self.agents.items(), *self.extra.items()]:
            if name in (n.lower(), a.model.lower()):
                return n
        if VENDORS.get(name) in self.agents:
            return VENDORS[name]
        near = difflib.get_close_matches(name, [*self.agents, *self.extra], 1, 0.7)
        raise ConfigError(f"no agent called {name!r}." + (f" Did you mean {near[0]}?" if near else "") + f" You have: {', '.join(self.agents)}")

    def leaders(self, only=None) -> list[str]:
        """Agents that may orchestrate, best first. Only installed ones. A limit on which may be used goes for all of them, except whom you
        put in charge by name."""
        have, only = self.installed(), self.run["only"] if only is None else only
        order = [n for n in dict.fromkeys([*LEADERS, *self.agents]) if n in have and (not only or n in only)]
        out = order[:1] if self.orchestrator["agent"] == "auto" else [self.find(self.orchestrator["agent"])]
        for name in self.orchestrator["fallback"]:
            out += order if name == "auto" else [n for n in [self.find(name)] if not only or n in only]
        return [n for n in dict.fromkeys(out) if n in have]

    # ---- which agents may be used ----------------------------------------------------------------

    def allows(self, name: str) -> bool:
        return not self.run["only"] or name in self.run["only"]

    def staff(self) -> dict[str, Agent]:
        """The agents that work can go to: installed, and allowed."""
        return {n: a for n, a in self.installed().items() if self.allows(n)}

    def named(self, text: str) -> list[str]:
        """Whom someone means by "astra, opus and sonnet", "not fable", "claude" (all of Anthropic's) or "all" (nobody in particular: no limit)."""
        words = [w for w in re.split(r"[,;\s]+", text.strip().lower()) if w not in ("", "only", "and", "or")]
        if len(words) > 1 and words[0] in ALL:
            words = words[1:]
        if without := bool(words) and words[0] in ("not", "no", "but", "except", "without"):
            words = words[1:]
        if not words:
            raise ConfigError(f"say which, e.g. astra opus sonnet, or all. You have: {', '.join(self.agents)}")
        if words[0] in ALL and not without:
            return []
        names = []
        for w in words:
            one = self.find(w)
            names += [n for n, a in self.agents.items() if set(a.cli) & set(self.agents[one].cli)] if w in VENDORS and w not in self.agents else [one]
        if without and not (names := [n for n in self.installed() if n not in names]):
            raise ConfigError("that leaves nobody")
        return [*dict.fromkeys(names)]

    def mentions(self, text: str, names=()) -> bool:
        """Does it name an agent, more or less? If not, nobody can have asked to use only some of them."""
        known = {k.lower() for k in (*VENDORS, *names, *self.agents, *self.extra, *(a.model for a in [*self.agents.values(), *self.extra.values()])) if k}
        said = {w.rstrip(".-") for w in re.findall(r"[a-z0-9][\w./-]*", text.lower())}
        return bool(said & known) or any(difflib.SequenceMatcher(None, w, k).ratio() >= 0.8 for w in said if 3 < len(w) < 30 for k in known if w[0] == k[0])

    def limit(self, names, when: float = 0.0) -> list[str]:
        """From now on only these may be used, or everyone if there are none. Returns those that don't exist (any more)."""
        kept, gone = [], []
        for n in dict.fromkeys(map(str, names)):
            try:
                n = self.find(n)
            except ConfigError:
                gone.append(n)  # it stays on the list: dropping the last one would lift the limit
            self.use(n)
            kept.append(n)
        self.run["only"], self.only_at = kept, when
        return gone

    def closest(self, name: str, able) -> str:
        """Who can stand in for an agent that may not be used: the one that costs about the same, which says most about how strong it is."""
        have = {**self.extra, **self.agents}
        return min(able, key=lambda n: abs(have[n].dollars() - have[name].dollars()) if n in have and name in have else 1e12)


# ---- what you switched on or off for one project ------------------------------------------------------

def _switches(root: Path) -> Path:
    return root / ".agentos" / "project.json"


def settings(root: Path) -> dict:
    """What you chose for this project, on this computer. Never part of the repository, so nobody else can choose it for you."""
    try:
        d = json.loads(system.read(_switches(root)))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def change(root: Path, **new) -> dict:
    d = {**settings(root), **new}
    path = _switches(root)
    path.parent.mkdir(exist_ok=True)
    tmp = path.with_suffix(".tmp")
    system.write(tmp, json.dumps(d, indent=1))
    system.swap_in(tmp, path)
    return d


def allow(root: Path, cfg: Config, names) -> None:
    """Which agents may be used in this project, from now on and in every run."""
    now = time.time()
    cfg.limit(names, now)
    change(root, only=cfg.run["only"], only_at=now)


def remembered(cfg: Config, root: Path | None) -> Config:
    """With what you chose for this project."""
    d = settings(root) if root else {}
    if isinstance(d.get("only"), list):
        cfg.limit(d["only"], d["only_at"] if isinstance(d.get("only_at"), (int, float)) else 1.0)
    return cfg


def _merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for key, val in over.items():
        out[key] = _merge(out[key], val) if isinstance(val, dict) and isinstance(out.get(key), dict) else val
    return out


def global_path() -> Path:
    if not os.environ.get("XDG_CONFIG_HOME") and os.name == "nt" and os.environ.get("APPDATA"):
        return Path(os.environ["APPDATA"]) / "agentos" / "config.toml"
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "agentos" / "config.toml"


def added() -> list[tuple[Path, dict]]:
    """What the packs you added set, for all projects."""
    out = []
    for path in sorted(global_path().with_name("packs").glob("*.toml")):
        try:
            pack = tomllib.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue  # `agentos packs` says so. One bad file shouldn't stop everything
        over = {**shared(pack.get("settings")), **{k: pack[k] for k in ("agents", "plugins") if k in pack}}
        before = dict(PLUGINS)
        _learn(over)  # its agents may run on the plugins it brings
        if over and not problems(over):
            out.append((path, over))
        else:
            PLUGINS.clear()
            PLUGINS.update(before)
    return out


# What a pack may set. Nothing that decides what is allowed, where work goes, or which commands a project runs: that's yours alone.
SHARED = {"orchestrator": ("effort", "instructions"), "checks": ("min_coverage",),
          "run": ("max_agents", "max_revisions", "max_handovers", "max_rounds", "spend", "second_review", "qa", "docs", "task_timeout_min")}


def shared(settings) -> dict:
    """The part of some settings that a pack may have."""
    settings = settings if isinstance(settings, dict) else {}
    picked = {s: {k: v for k, v in settings[s].items() if k in keys_} for s, keys_ in SHARED.items() if isinstance(settings.get(s), dict)}
    return {s: v for s, v in picked.items() if v}


def _learn(over: dict) -> None:
    for name, spec in (over.get("plugins") or {}).items() if isinstance(over.get("plugins"), dict) else ():
        if not _plugin_problems(name, spec):
            PLUGINS[name] = spec


def load(root: Path | None) -> Config:
    PLUGINS.clear()
    data = copy.deepcopy(DEFAULTS)
    data["agents"].update({n: a for n, a in keys.agents().items() if n not in data["agents"]})
    if "google" in keys.saved():
        data["agents"]["neon"]["cli"] = ["gemini", "agy"]  # the other one only takes a Google login
    for _, over in added():
        _learn(over)
        data = _merge(data, over)
    for path in [global_path()] + ([root / ".agentos" / "config.toml"] if root else []):
        try:
            over = tomllib.loads(path.read_text(encoding="utf-8-sig"))
        except FileNotFoundError:
            continue
        except tomllib.TOMLDecodeError as e:
            raise ConfigError(f"{path}: {e}") from None
        except UnicodeDecodeError:
            raise ConfigError(f"{path}: this isn't a UTF-8 text file") from None
        except OSError as e:
            raise ConfigError(f"{path}: {e.strerror}") from None
        _learn(over)
        if wrong := problems(over):  # by file, so it's clear which one to fix
            raise ConfigError(f"{path}:" + "".join(f"\n  - {w}" for w in wrong))
        for name, spec in over.get("agents", {}).items():
            before = data["agents"].get(name, {})
            if spec.get("model", before.get("model")) != before.get("model"):
                before.pop("price", None)  # that was the other model's
        data = _merge(data, over)
    return remembered(build(data), root)


CHOICES = {"orchestrator.effort": ("", "low", "medium", "high"), "run.autonomy": ("guarded", "yolo"), "run.land": ("auto", "manual"),
           "run.spend": ("low", "balanced", "best"), "run.second_review": ("auto", "always", "off"), "run.qa": ("auto", "always", "off"), "run.conflicts": ("ask", "auto"), "run.approve": ("marked", "all"), "run.docs": ("auto", "always", "off"), "checks.outdated": ("report", "off"),
           "checks.vulnerabilities": ("fix", "report", "off"), "checks.lint": ("auto", "off"), "checks.coverage": ("auto", "off"),
           "sandbox.containers": ("auto", "always", "off")}
LIMITS = {"orchestrator.count": (0, 5), "orchestrator.answer_minutes": (0, 1440), "run.max_agents": (1, 100), "run.max_revisions": (0, 20), "run.max_handovers": (0, 50), "run.max_rounds": (0, 20),
          "run.task_timeout_min": (1, 1440), "run.max_cost_usd": (0, None), "run.port": (1, 65535), "maintenance.minutes": (5, 1440), "maintenance.max_cost_usd": (0, None), "checks.min_coverage": (0, 100), "agents.max_parallel": (1, 50)}
_NAMES = {str: "text in quotes", int: "a whole number", float: "a number", bool: "true or false", list: "a list of texts", dict: "a [section]"}


def _known(what: str, name: str, options) -> str:
    near = difflib.get_close_matches(str(name), options, 1, 0.7)
    return f"unknown {what}" + (f". Did you mean {near[0]}?" if near else f". There is: {', '.join(options)}")


def _type_problem(where: str, val, want: type) -> str:
    """bool counts as int in Python, and `max_agents = true` shouldn't mean 1."""
    ok = (type(val) in (int, float) if want is float else isinstance(val, list) and all(isinstance(x, str) for x in val) if want is list
          else type(val) is want)
    return "" if ok else f"{where} should be {_NAMES[want]}, not {val!r}"


def _value_problem(where: str, limit: str, val) -> str:
    if limit in CHOICES and val not in CHOICES[limit]:
        return f"{where} should be {' or '.join(repr(c) for c in CHOICES[limit])}, not {val!r}"
    low, high = LIMITS.get(limit, (None, None))
    if low is not None and val < low or high is not None and val > high:
        return f"{where} should be {f'at least {low}' if high is None else f'from {low} to {high}'}, not {val}"
    return ""


def problems(over: dict) -> list[str]:
    """Everything that's wrong with a config file, so it can be fixed in one go."""
    found = []
    for section, values in over.items():
        if section not in DEFAULTS:
            found.append(f"[{section}]: {_known('section', section, DEFAULTS)}")
        elif not isinstance(values, dict):
            found.append(f"{section} should be a [section], not {values!r}")
        elif section == "agents":
            for name, spec in values.items():
                found += _agent_problems(name, spec)
        elif section == "plugins":
            for name, spec in values.items():
                found += _plugin_problems(name, spec)
        else:
            for key, val in values.items():
                where = f"{section}.{key}"
                if why := REMOVED.get(where):
                    found.append(f"{where} no longer exists: {why}")
                elif key not in DEFAULTS[section]:
                    found.append(f"{where}: {_known('setting', key, DEFAULTS[section])}")
                else:
                    want = float if where in ("orchestrator.answer_minutes", "maintenance.max_cost_usd", "maintenance.minutes", "run.max_cost_usd", "run.task_timeout_min", "checks.min_coverage") else type(DEFAULTS[section][key])
                    found.append(_type_problem(where, val, want) or _value_problem(where, where, val))
    return [f for f in found if f]


def _agent_problems(name: str, spec) -> list[str]:
    where = f"agents.{name}"
    if not isinstance(spec, dict):
        return [f"{where} should be a section, [{where}], not {spec!r}"]
    if not re.fullmatch(r"[\w.-]+", name):
        return [f"{where}: a name can have letters, digits, '.', '-' and '_'"]
    types = {f.name: {"str": str, "int": int, "bool": bool}.get(str(f.type), list) for f in fields(Agent) if f.name in CONFIGURABLE}
    found = []
    for key, val in spec.items():
        if key not in types:
            found.append(f"{where}.{key}: {_known('setting', key, types)}")
        elif key == "cli":
            clis = [val] if isinstance(val, str) else val
            found.append(_type_problem(f"{where}.cli", clis, list) or ("" if clis else f"{where}.cli is empty") or
                         next((f"{where}.cli: {_known('CLI ' + repr(c), c, sorted([*KNOWN_CLIS, *PLUGINS]))}" for c in clis if c not in KNOWN_CLIS and c not in PLUGINS and c != "simulate"), ""))
        else:
            found.append(_type_problem(f"{where}.{key}", val, types[key]) or _value_problem(f"{where}.{key}", f"agents.{key}", val))
    if name not in DEFAULTS["agents"] and "cli" not in spec:
        found.append(f"{where} needs a cli: {', '.join(sorted([*KNOWN_CLIS, *PLUGINS]))}")
    if spec.get("cli") in ("command", ["command"]) and not spec.get("command"):
        found.append(f"{where}: cli = \"command\" needs a command list")
    return found


def _plugin_problems(name: str, spec) -> list[str]:
    where = f"plugins.{name}"
    if not isinstance(spec, dict):
        return [f"{where} should be a section, [{where}], not {spec!r}"]
    if not re.fullmatch(r"[a-z0-9][\w.-]*", name) or name in (*KNOWN_CLIS, "simulate"):
        return [f"{where}: pick another name, in small letters, that isn't one of the built-in CLIs"]
    found = [f"{where}.{k}: {_known('setting', k, PLUGIN)}" if k not in PLUGIN else _type_problem(f"{where}.{k}", v, PLUGIN[k]) for k, v in spec.items()]
    if not spec.get("command") or not isinstance(spec["command"], list):
        found.append(f"{where} needs a command list")
    out = spec.get("output", "text")
    if out not in ("text", "json", "jsonl"):
        found.append(f"{where}.output should be 'text', 'json' or 'jsonl', not {out!r}")
    elif out != "text" and not spec.get("text"):
        found.append(f"{where}.text should say where in the JSON its answer is")
    return [f for f in found if f]


def build(data: dict) -> Config:
    if wrong := problems(data):
        raise ConfigError("\n".join(wrong))
    agents = {name: Agent(name=name, **{**spec, "cli": [spec["cli"]] if isinstance(spec["cli"], str) else list(spec["cli"])})
              for name, spec in data["agents"].items()}
    o = dict(data["orchestrator"])
    cfg = Config(o, data["run"], data["project"], data["sandbox"], data["checks"], agents, maintenance=data["maintenance"])
    for name in o["fallback"]:
        if name != "auto":
            cfg.find(name)
    o["others"] = [cfg.find(n) for n in o["others"]]
    o.update({k: cfg.find(o[k]) for k in ("agent", "lead") if o[k] not in ("auto", "none")})
    if len(o["others"]) > LIMITS["orchestrator.count"][1] - 1:
        raise ConfigError(f"orchestrator.others can have up to {LIMITS['orchestrator.count'][1] - 1} names: there are {LIMITS['orchestrator.count'][1]} orchestrators at most, with the first one")
    if o["lead"] not in ("auto", "none", o["agent"], *o["others"]):
        raise ConfigError(f"orchestrator.lead should be \"none\", \"auto\" or one of the orchestrators ({', '.join([o['agent'], *o['others']])}), not {o['lead']!r}")
    cfg.limit(cfg.run["only"])
    return cfg
