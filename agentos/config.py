"""Configuration: built-in defaults < ~/.config/agentos/config.toml < <repo>/.agentos/config.toml."""

from __future__ import annotations

import copy
import json
import os
import re
import shutil
import subprocess
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from . import system


class ConfigError(Exception):
    pass


@dataclass
class Agent:
    name: str
    cli: list[str]  # candidates; the first one installed is used
    model: str = ""
    effort: str = ""
    good_at: str = ""
    max_parallel: int = 2
    enabled: bool = True
    command: list[str] = field(default_factory=list)  # only for cli = "command"
    args: list[str] = field(default_factory=list)  # extra flags, passed through

    def resolve_cli(self) -> str | None:
        """The adapter to use, or None when nothing suitable is installed."""
        for cli in self.cli:
            binary = self.command[0] if cli == "command" and self.command else cli
            if shutil.which(binary):
                return cli
        return None


# Who leads when the user doesn't say: the first of these that's installed.
LEADERS = ["opus", "astra", "grok", "neon", "fable", "sonnet"]
VENDORS = {"anthropic": "opus", "claude": "opus", "openai": "astra", "gpt": "astra", "codex": "astra",
           "google": "neon", "gemini": "neon", "xai": "grok"}
REMOVED = {"run.max_parallel": "it's now run.max_agents: the orchestrator picks the team size, up to that many",
           "run.review": "every change is now tested and reviewed by the orchestrator before it is merged"}

DEFAULTS = {
    "orchestrator": {"agent": "auto", "fallback": ["auto"], "effort": "", "instructions": ""},
    "run": {
        "max_agents": 8,
        "max_revisions": 2,
        "max_handovers": 4,
        "max_rounds": 2,
        "check_pushes": True,
        "panes": False,
        "task_timeout_min": 30,
        "max_cost_usd": 0,
        "autonomy": "guarded",
        "land": "auto",
        "port": 7777,
    },
    "project": {"setup": "", "verify": "", "copy": [".env", ".env.local"]},
    "agents": {
        "opus": {
            "cli": "claude", "model": "claude-opus-5-6", "effort": "high", "max_parallel": 3,
            "good_at": "architecture, tricky backend logic, integration, debugging",
        },
        "fable": {
            "cli": "claude", "model": "claude-fable-5-2", "effort": "high", "max_parallel": 2,
            "good_at": "the single hardest task: long, ambiguous or algorithmically deep work. "
                       "Slowest and most expensive, so use sparingly",
        },
        "sonnet": {
            "cli": "claude", "model": "claude-sonnet-5-6", "effort": "medium", "max_parallel": 4,
            "good_at": "fast, well-specified feature work: UI components, CRUD, API routes, tests, docs",
        },
        "astra": {
            "cli": "codex", "model": "gpt-6.3-astra", "effort": "high", "max_parallel": 3,
            "good_at": "terminal-heavy work, backend services, infra and scripts, hard bug fixes",
        },
        "neon": {
            "cli": ["agy", "gemini"], "model": "gemini-4-neon", "max_parallel": 3,
            "good_at": "frontend and visual work, multimodal features, large-context reading; good value",
        },
        "grok": {
            "cli": "grok", "model": "grok-4.6", "effort": "high", "max_parallel": 3,
            "good_at": "quick iteration, scripting and backend work, a second opinion from another vendor",
        },
    },
}

KNOWN_CLIS = {"claude", "codex", "gemini", "agy", "grok", "opencode", "command"}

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

[run]
max_agents = 8          # ceiling on team size; the orchestrator decides how many it actually needs
max_revisions = 2       # times a failing task goes back to its agent before the orchestrator reconsiders who does it
max_handovers = 4       # times it may then give the task a fresh start, with the same agent or another one
max_rounds = 2          # follow-up rounds the orchestrator may add at the end
check_pushes = true     # git pre-push hook: nothing leaves this machine without the orchestrator's approval
task_timeout_min = 30
panes = false            # open a terminal pane per agent when run inside tmux, zellij or cmux
max_cost_usd = 0        # stop launching tasks past this; 0 = no cap (see README: Costs)
autonomy = "guarded"    # "guarded" keeps each CLI's own safety; "yolo" skips all permission checks
land = "auto"           # "auto" merges a clean run into your branch; "manual" waits for `agentos land`
port = 7777

[project]
setup = ""              # run in every fresh worktree, e.g. "npm install". Empty = orchestrator decides
verify = ""             # run on the combined result, e.g. "npm test". Empty = orchestrator decides
copy = [".env", ".env.local"]  # untracked files each worktree needs (never committed)

# Built-in agents: opus, fable, sonnet (claude), astra (codex), neon (agy or gemini), grok (grok).
# Override any field, or switch one off:
#
# [agents.fable]
# enabled = false
#
# Add your own. cli is claude, codex, gemini, agy, grok, opencode or command:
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
"""


def _ask(*argv: str) -> str:
    try:
        return subprocess.run(system.resolve(list(argv)), capture_output=True, stdin=subprocess.DEVNULL, timeout=10,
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
    agents: dict[str, Agent]
    extra: dict[str, Agent] = field(default_factory=dict)  # what else the installed CLIs offer. Only used if the user picks it

    def discover(self) -> None:
        """Ask the CLIs which other models this account can use."""
        have = {a.resolve_cli() for a in self.installed().values()}
        known = {a.model for a in self.agents.values()}
        for cli in [c for c in LISTS if c in have]:
            for model, about in LISTS[cli]():
                if model not in known and model not in self.agents:
                    self.extra[model] = Agent(model, [cli], model, "" if cli == "claude" else "high", about, 3)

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
        raise ConfigError(f"no agent called {name!r}. You have: {', '.join(self.agents)}")

    def leaders(self) -> list[str]:
        """Agents that may orchestrate, best first. Only installed ones."""
        have = self.installed()
        order = [n for n in dict.fromkeys([*LEADERS, *self.agents]) if n in have]
        out = []
        for name in [self.orchestrator["agent"], *self.orchestrator["fallback"]]:
            out += order if name == "auto" and out else order[:1] if name == "auto" else [self.find(name)]
        return [n for n in dict.fromkeys(out) if n in have]


def _merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for key, val in over.items():
        out[key] = _merge(out[key], val) if isinstance(val, dict) and isinstance(out.get(key), dict) else val
    return out


def global_path() -> Path:
    if not os.environ.get("XDG_CONFIG_HOME") and os.name == "nt" and os.environ.get("APPDATA"):
        return Path(os.environ["APPDATA"]) / "agentos" / "config.toml"
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "agentos" / "config.toml"


def load(root: Path | None) -> Config:
    data = copy.deepcopy(DEFAULTS)
    paths = [global_path()] + ([root / ".agentos" / "config.toml"] if root else [])
    for path in paths:
        if not path.exists():
            continue
        try:
            data = _merge(data, tomllib.loads(path.read_text(encoding="utf-8-sig")))
        except tomllib.TOMLDecodeError as e:
            raise ConfigError(f"{path}: {e}") from None
    return build(data)


def build(data: dict) -> Config:
    for section in data:
        if section not in DEFAULTS:
            raise ConfigError(f"unknown section [{section}]")
    for section in ("orchestrator", "run", "project"):
        for key, val in data[section].items():
            if why := REMOVED.get(f"{section}.{key}"):
                raise ConfigError(f"{section}.{key} no longer exists: {why}")
            if key not in DEFAULTS[section]:
                raise ConfigError(f"unknown setting {section}.{key}")
            want = type(DEFAULTS[section][key])
            if not (isinstance(val, want) or (want is int and type(val) is float)):
                raise ConfigError(f"{section}.{key} should be {want.__name__}, got {val!r}")
    if data["orchestrator"]["effort"] not in ("", "low", "medium", "high"):
        raise ConfigError('orchestrator.effort must be "low", "medium" or "high"')
    if data["run"]["autonomy"] not in ("guarded", "yolo"):
        raise ConfigError('run.autonomy must be "guarded" or "yolo"')
    if data["run"]["land"] not in ("auto", "manual"):
        raise ConfigError('run.land must be "auto" or "manual"')
    if data["run"]["max_agents"] < 1:
        raise ConfigError("run.max_agents must be at least 1")

    agents = {}
    for name, spec in data["agents"].items():
        spec = dict(spec)
        cli = spec.pop("cli", None)
        if not cli:
            raise ConfigError(f"agents.{name} needs a cli")
        cli = [cli] if isinstance(cli, str) else list(cli)
        if bad := set(cli) - KNOWN_CLIS:
            raise ConfigError(f"agents.{name}.cli: unknown {sorted(bad)}, expected {sorted(KNOWN_CLIS)}")
        try:
            agents[name] = Agent(name=name, cli=cli, **spec)
        except TypeError as e:
            raise ConfigError(f"agents.{name}: {e}") from None
        if "command" in cli and not agents[name].command:
            raise ConfigError(f"agents.{name}: cli = \"command\" needs a command list")
        if agents[name].max_parallel < 1:
            raise ConfigError(f"agents.{name}.max_parallel must be at least 1")
    cfg = Config(data["orchestrator"], data["run"], data["project"], agents)
    for name in [data["orchestrator"]["agent"], *data["orchestrator"]["fallback"]]:
        if name != "auto":
            cfg.find(name)
    return cfg
