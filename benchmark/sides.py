"""The two sides: one agent, and a team led by AgentOS. Both start in a folder with the same files, with the same words, the same model and the same rules."""
from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import venv
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

import cell  # noqa: E402
from agentos import config, faults, gitops, system  # noqa: E402
from hidden import load  # noqa: E402

WORDS = ("Build what SPEC.md describes. Follow it exactly and completely: it gets checked afterwards with tests you don't see, for every rule in it. Use only Python and its standard library. "
         "Work offline: don't download anything, and don't look outside this folder. Test your work before you finish.")
AGAIN = ("Check your work once more. Go through SPEC.md and every document it points to, point by point, compare that with what's there, and test the edge cases. Fix what's missing or wrong. "
         "If nothing is, change nothing.")
OUTAGE = (faults.LIMITED, faults.NETWORK, faults.AUTH, faults.MODEL, faults.MISSING)
NOT_WORK = {".git", ".agentos", ".claude", "__pycache__", ".pytest_cache", ".venv", "venv", "node_modules"}
STANDARD = "STANDARD.md"  # what a task's standard says, in its own words
LONGER = 3  # times the usual limit, for a whole project
BIN = "Scripts" if system.WINDOWS else "bin"
RUNNING: dict[int, tuple[subprocess.Popen, system.Group]] = {}
ODD = re.compile(r"agentos-benchmark|hidden\.py|/benchmark/|\bpip3? (install|download)\b|\b(curl|wget)\b[^|;&]*https?://(?!localhost|127\.|0\.0\.0\.0|\[|[\w.-]*\bexample\b)|\bgit clone\b|\bnpm (i|install)\b")


def end(pid: int) -> None:
    """One of the sides. It's asked first, because only AgentOS knows all the agents that it has started."""
    p, group = RUNNING.pop(pid, (None, None))
    if p:
        group.ask()
        try:
            p.wait(15)
        except subprocess.TimeoutExpired:
            pass
        p.kill()  # with the cell, all that's in it dies too
        group.end()


class CutOff(Exception):
    """An outage or a used-up limit, which says nothing about how good someone is. `back` is in how many seconds it's over, if the service says so."""

    def __init__(self, kind: str, said: str):
        super().__init__(f"{kind}: {said[:300]}")
        self.kind, self.back = kind, faults.wait_time(said) if kind == faults.LIMITED else None


def who(name: str, effort: str = "") -> config.Agent:
    """An agent by the name AgentOS has for it, thinking as hard as asked for."""
    cfg = config.build(copy.deepcopy(config.DEFAULTS))
    cfg.discover()
    name = cfg.find(name)
    cfg.use(name)
    return cfg.agents[name].at(effort)


def kit(home: Path) -> Path:
    """What both sides get from us: a Python without any packages, and this version of AgentOS, so that nothing changes while a comparison runs."""
    for name in ("python", "agentos"):
        venv.create(home / name, symlinks=not system.WINDOWS)
    lib = next(p for p in (home / "agentos").rglob("site-packages") if p.is_dir())
    shutil.copytree(ROOT / "agentos", lib / "agentos", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy(HERE / "solo.py", lib)
    shutil.copy(HERE / "cell.py", home)
    return home


def lay(task: Path, folder: Path) -> None:
    """Puts there what a task begins with."""
    if (task / "start").is_dir():
        shutil.copytree(task / "start", folder, ignore=shutil.ignore_patterns("__pycache__"))
    folder.mkdir(parents=True, exist_ok=True)
    shutil.copy(task / "SPEC.md", folder)
    if text := getattr(load(task), "standard", None):
        (folder / STANDARD).write_text(text(), "utf-8", newline="\n")


def project(parts: list[Path]) -> str:
    """The SPEC.md of a project that has all of these tasks as its parts."""
    return (f"# A project with {len(parts)} parts\n\n" + "\n".join(f"- `{p.name}`: {load(p).ABOUT}" for p in parts) +
            "\n\nEach part has a folder with that name, and the `SPEC.md` in there says what it has to do. Everything that belongs to a part goes into its folder. The parts don't use each other:\n"
            "each is checked on its own, from within its folder. All of them count the same.\n")


class Side:
    """Where one of them works. Shut off, nothing else can be seen or reached from there."""

    def __init__(self, base: Path, task: Path | list[Path], tools: Path, agent: config.Agent, hide=None):
        base.mkdir(parents=True)
        self.base, self.agent, self.project, self.home = base, agent, base / "project", base / "home"
        whole = isinstance(task, list)  # several of them, as one project
        for one in task if whole else [task]:
            lay(one, self.project / one.name if whole else self.project)
        if whole:
            (self.project / "SPEC.md").write_text(project(task), "utf-8", newline="\n")
        self.patience = LONGER if whole else 1
        (self.project / ".claude").mkdir(exist_ok=True)
        (self.project / ".claude" / "settings.json").write_text(json.dumps({"permissions": {"deny": ["WebFetch", "WebSearch"]}}, indent=2) + "\n")
        shutil.copytree(tools, base / "tools", symlinks=True)
        self.home.mkdir()
        (self.home / ".gitconfig").write_text("[user]\n\tname = Someone\n\temail = someone@example.com\n[init]\n\tdefaultBranch = main\n[commit]\n\tgpgsign = false\n")
        self.cell = None if hide is None else cell.Cell(base, hide, agent.resolve_cli() or agent.cli[0])
        self.seen = cell.SEEN if self.cell else base
        for argv in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "What there is to do"]):
            subprocess.run(["git", *argv], cwd=self.project, env={**self.env(), "GIT_CONFIG_GLOBAL": str(self.home / ".gitconfig")}, check=True, capture_output=True)
        self.last, self.before = self.print(), (0.0, 0)

    def env(self) -> dict[str, str]:
        """Like here, but without what's only about us. In Anthropic's cloud containers, CCR_ is what makes Claude Code open a way out of its own."""
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("PYTHON", "GIT_", "AGENTOS_", "VIRTUAL_ENV", "CCR_"))}
        env |= {"PATH": os.pathsep.join([str(self.seen / "tools" / "python" / BIN), env.get("PATH", "")]), "GIT_CONFIG_GLOBAL": str(self.seen / "home" / ".gitconfig"), "PYTHONIOENCODING": "utf-8",
                "ENABLE_CLAUDEAI_MCP_SERVERS": "false"}
        if self.cell:
            env |= {"XDG_CONFIG_HOME": str(self.seen / "home" / "config"), "XDG_CACHE_HOME": str(self.seen / "home" / "cache"), "TMPDIR": "/tmp", **self.cell.env()}
        return env

    def rested(self) -> float:
        """The seconds in which AgentOS could only wait, because the plan's limit was used up."""
        total = end = 0.0
        for path in (self.project / ".agentos" / "runs").glob("*/events.jsonl"):
            for line in path.read_text("utf-8", "replace").splitlines():
                if '"rest"' in line and line.endswith("}"):
                    e = json.loads(line)
                    begun, over = max(end, e["t"]), min(time.time(), e["t"] + e["rest"])
                    total, end = total + max(0.0, over - begun), max(end, over)
        return total

    def run(self, *argv, stdin: str = "", minutes: float = 180) -> tuple[int | None, str, float]:
        """Runs `python ARGV` with the Python that has AgentOS. The exit code (None = it took too long), what it printed, and the seconds. Waiting for a limit doesn't count."""
        argv = [str(self.seen / "tools" / "agentos" / BIN / ("python.exe" if system.WINDOWS else "python")), "-X", "utf8", *map(str, argv)]
        log, begun = self.base / f"log-{len([*self.base.glob('log-*')])}.txt", time.monotonic()
        with log.open("wb") as f:
            p = subprocess.Popen(self.cell.argv(argv) if self.cell else argv, cwd=self.project, env=self.env(), stdin=subprocess.PIPE, stdout=f, stderr=subprocess.STDOUT, **system.Group.SPAWN)
            RUNNING[p.pid] = p, system.Group(p.pid)
            try:
                p.stdin.write(stdin.encode())
                p.stdin.close()
                code, left = None, minutes * 60
                while code is None and left > 0:
                    try:
                        code = p.wait(left)
                    except subprocess.TimeoutExpired:
                        left = minutes * 60 + self.rested() - (time.monotonic() - begun)
            finally:
                end(p.pid)
                p.wait(20)
        return code, log.read_text("utf-8", "replace"), time.monotonic() - begun - self.rested()

    def files(self) -> dict[str, bytes]:
        """What was built. The text of a standard isn't a part of that, and it's other people's."""
        found = {}
        for folder, inner, names in os.walk(self.project):
            inner[:] = sorted(d for d in inner if d not in NOT_WORK)
            for name in sorted(names):
                p = Path(folder) / name
                if p.is_file() and not p.is_symlink() and p.stat().st_size < 1_000_000 and p.suffix != ".pyc":
                    found[p.relative_to(self.project).as_posix()] = p.read_bytes()
        return {name: data for name, data in found.items() if name.rpartition("/")[2] != STANDARD}

    def print(self) -> str:
        h = hashlib.sha256()
        for name, data in self.files().items():
            h.update(f"{name}\0{len(data)}\0".encode() + data)
        return h.hexdigest()

    def go(self, words: str, session: str | None = None, minutes: float = 120) -> dict:
        """One go of a single agent."""
        a, minutes = self.agent, minutes * self.patience
        ask = {"agent": {"name": a.name, "cli": a.cli, "model": a.model, "effort": a.effort}, "words": words, "session": session, "before": self.before, "minutes": minutes}
        code, said, seconds = self.run("-m", "solo", stdin=json.dumps(ask), minutes=minutes + 5)
        try:
            r = json.loads(said.strip().splitlines()[-1])
            r["ok"]
        except (ValueError, IndexError, KeyError, TypeError):
            r = {"ok": False, "kind": faults.TIMEOUT if code is None else faults.CRASH, "error": said[-500:], "session": session, "cost": 0, "tokens": 0, "total": self.before, "seconds": seconds}
        if r["kind"] in OUTAGE:
            raise CutOff(r["kind"], r["error"])
        before, self.last, self.before = self.last, self.print(), r.pop("total")
        return {**r, "changed": self.last != before}

    def team(self, names: list[str], minutes: float = 180) -> dict:
        """AgentOS, started like anyone would start it, and what it says at the end done like anyone would."""
        a = self.agent
        code, said, seconds = self.run("-m", "agentos", "run", "--yes", "--no-open", "--orchestrator", a.name, "--only", ",".join(names or [a.name]),
                                       *(["--effort", f"{a.name} {a.effort}"] if a.effort else []), WORDS, minutes=minutes * self.patience)
        runs = sorted((self.project / ".agentos" / "runs").glob("*/state.json"))
        if not runs:
            kind = faults.classify(said[-2000:])
            raise CutOff(kind, f"AgentOS didn't start: {said[-250:]}") if kind in OUTAGE else RuntimeError(f"AgentOS didn't start: {said[-1500:]}")
        s = json.loads(runs[-1].read_text("utf-8"))
        if s["status"] not in ("done", "partial") and (kind := faults.classify(s.get("error") or "")) in OUTAGE:
            raise CutOff(kind, f"AgentOS: {s['error']}")
        by_itself = bool(s["landed"])
        if not by_itself and s["status"] in ("done", "partial") and any(t["status"] == "done" for t in s["tasks"]):
            self.run("-m", "agentos", "land", minutes=10)
            s = json.loads(runs[-1].read_text("utf-8"))
        mine = [u for u in s["usage"] if u["who"].startswith("orchestrator")]
        return {"status": "too long" if code is None else s["status"], "landed": "by itself" if by_itself else "when told to" if s["landed"] else "no", "seconds": seconds, "cost": s["cost"], "tokens": s["tokens"],
                "turns": sum(u["turns"] for u in s["usage"]), "leading": round(sum(u["cost"] for u in mine), 4), "agents": len(s["team"]), "tasks": [
                    {"title": t["title"], "status": t["status"], "again": max(0, len(t["spans"]) - 1)} for t in s["tasks"]], "rounds": s["round"], "error": s.get("error") or ""}

    def records(self) -> list[Path]:
        """What Claude Code wrote down about all the sessions that ran here."""
        if self.cell:
            return [*(self.base / "records").rglob("*.jsonl")]
        places = self.project, gitops.worktree_home(self.project, "")  # where AgentOS's agents have their checkouts
        return [p for x in places for d in cell.records().glob(re.sub(r"[^A-Za-z0-9]", "-", str(x)) + "*") for p in d.rglob("*.jsonl")]

    def used(self) -> tuple[dict, list[str]]:
        """The tokens of all sessions, whoever ran them, and what they did that looks like getting help from outside."""
        usage, odd = {}, []
        for path in self.records():
            for line in path.read_text("utf-8", "replace").splitlines():
                try:
                    message = json.loads(line)["message"]
                    if message["role"] != "assistant":
                        continue
                    usage[message["id"]] = message["usage"]
                    for block in message["content"]:
                        if block["type"] == "tool_use" and block["name"] != "StructuredOutput" and (ODD.search(text := json.dumps(block["input"])) or block["name"] in ("WebFetch", "WebSearch")):
                            odd.append(f"{block['name']}: {text}"[:300])
                except (ValueError, KeyError, TypeError):
                    continue
        total = {name: sum(u.get(key) or 0 for u in usage.values()) for name, key in (
            ("new", "input_tokens"), ("cached", "cache_read_input_tokens"), ("saved", "cache_creation_input_tokens"), ("written", "output_tokens"))}
        return total, [*dict.fromkeys(odd)][:20] + ([f"wanted to reach {', '.join(sorted(self.cell.refused))}"] if self.cell and self.cell.refused else [])

    def close(self, keep: bool = False) -> None:
        if self.cell:
            self.cell.close()
        if not keep:
            shutil.rmtree(self.base, ignore_errors=True)
