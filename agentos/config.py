"""Configuration: built-in defaults < ~/.config/agentos/config.toml < <repo>/.agentos/config.toml."""

from __future__ import annotations

import copy
import os
import shutil
import tomllib
from dataclasses import dataclass, field
from pathlib import Path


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


DEFAULTS = {
    "orchestrator": {"agent": "opus", "fallback": ["fable", "astra", "sonnet"]},
    "run": {
        "max_parallel": 4,
        "max_revisions": 2,
        "max_rounds": 2,
        "review": True,
        "task_timeout_min": 30,
        "max_cost_usd": 0,
        "autonomy": "guarded",
        "land": "auto",
        "port": 7777,
    },
    "project": {"setup": "", "verify": "", "copy": [".env", ".env.local"]},
    "agents": {
        "opus": {
            "cli": "claude", "model": "claude-opus-5-6", "effort": "high",
            "good_at": "architecture, tricky backend logic, integration, debugging",
        },
        "fable": {
            "cli": "claude", "model": "claude-fable-5-2", "effort": "high", "max_parallel": 1,
            "good_at": "the single hardest task: long, ambiguous or algorithmically deep work. "
                       "Slowest and most expensive, so use sparingly",
        },
        "sonnet": {
            "cli": "claude", "model": "claude-sonnet-5-6", "effort": "medium", "max_parallel": 3,
            "good_at": "fast, well-specified feature work: UI components, CRUD, API routes, tests, docs",
        },
        "astra": {
            "cli": "codex", "model": "gpt-6.3-astra", "effort": "high",
            "good_at": "terminal-heavy work, backend services, infra and scripts, hard bug fixes",
        },
        "neon": {
            "cli": ["agy", "gemini"], "model": "gemini-4-neon",
            "good_at": "frontend and visual work, multimodal features, large-context reading; good value",
        },
    },
}

KNOWN_CLIS = {"claude", "codex", "gemini", "agy", "opencode", "command"}

TEMPLATE = """\
# AgentOS config for this project. Everything here is optional: delete what you don't need.
# To reuse settings across hackathons, put the same file at ~/.config/agentos/config.toml.

[orchestrator]
agent = "opus"                          # plans, reviews every diff, decides when it's done
fallback = ["fable", "astra", "sonnet"] # takes over if that agent is rate limited

[run]
max_parallel = 4        # agents working at once
max_revisions = 2       # times a task is sent back after failing verify or review
max_rounds = 2          # follow-up rounds the orchestrator may add at the end
review = true           # false = merge as soon as verify passes (faster, riskier)
task_timeout_min = 30
max_cost_usd = 0        # stop launching tasks past this; 0 = no cap (see README: Costs)
autonomy = "guarded"    # "guarded" keeps each CLI's own safety; "yolo" skips all permission checks
land = "auto"           # "auto" merges a clean run into your branch; "manual" waits for `agentos land`
port = 7777

[project]
setup = ""              # run in every fresh worktree, e.g. "npm install". Empty = orchestrator decides
verify = ""             # run on the combined result, e.g. "npm test". Empty = orchestrator decides
copy = [".env", ".env.local"]  # untracked files each worktree needs (never committed)

# Built-in agents: opus, fable, sonnet (claude), astra (codex), neon (agy or gemini).
# Override any field, or switch one off:
#
# [agents.fable]
# enabled = false
#
# Add your own. cli is claude, codex, gemini, agy, opencode or command:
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


@dataclass
class Config:
    orchestrator: dict
    run: dict
    project: dict
    agents: dict[str, Agent]

    def installed(self) -> dict[str, Agent]:
        return {n: a for n, a in self.agents.items() if a.enabled and a.resolve_cli()}


def _merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for key, val in over.items():
        out[key] = _merge(out[key], val) if isinstance(val, dict) and isinstance(out.get(key), dict) else val
    return out


def global_path() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "agentos" / "config.toml"


def load(root: Path | None) -> Config:
    data = copy.deepcopy(DEFAULTS)
    paths = [global_path()] + ([root / ".agentos" / "config.toml"] if root else [])
    for path in paths:
        if not path.exists():
            continue
        try:
            data = _merge(data, tomllib.loads(path.read_text()))
        except tomllib.TOMLDecodeError as e:
            raise ConfigError(f"{path}: {e}") from None
    return build(data)


def build(data: dict) -> Config:
    for section in data:
        if section not in DEFAULTS:
            raise ConfigError(f"unknown section [{section}]")
    for section in ("orchestrator", "run", "project"):
        for key, val in data[section].items():
            if key not in DEFAULTS[section]:
                raise ConfigError(f"unknown setting {section}.{key}")
            want = type(DEFAULTS[section][key])
            if not (isinstance(val, want) or (want is int and type(val) is float)):
                raise ConfigError(f"{section}.{key} should be {want.__name__}, got {val!r}")
    if data["run"]["autonomy"] not in ("guarded", "yolo"):
        raise ConfigError('run.autonomy must be "guarded" or "yolo"')
    if data["run"]["land"] not in ("auto", "manual"):
        raise ConfigError('run.land must be "auto" or "manual"')
    if data["run"]["max_parallel"] < 1:
        raise ConfigError("run.max_parallel must be at least 1")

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
    for name in [data["orchestrator"]["agent"], *data["orchestrator"]["fallback"]]:
        if name not in agents:
            raise ConfigError(f"orchestrator refers to unknown agent {name!r}")
    return Config(data["orchestrator"], data["run"], data["project"], agents)
