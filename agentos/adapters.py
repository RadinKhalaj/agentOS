"""One adapter per agent CLI: how to launch it headless and how to read its output."""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from . import config, faults, keys, system
from .config import Agent
from .faults import Fault

@dataclass
class Turn:
    """One request to an agent."""
    prompt: str
    cwd: Path
    readonly: bool = False
    schema: dict | None = None
    session: str | None = None
    autonomy: str = "guarded"
    timeout: float = 1800
    before: tuple[float, int] = (0.0, 0)  # what its session had used until now: dollars and tokens


@dataclass
class Result:
    ok: bool = False
    text: str = ""
    data: dict | None = None
    session: str | None = None
    cost: float = 0.0
    tokens: int = 0
    total: tuple[float, int] = (0.0, 0)  # what the CLI says about the whole session, if that's what it reports
    all_tokens: int = 0  # of this turn, with the cached ones
    error: str = ""
    finished: bool = False  # the CLI reported a proper end of turn
    chunks: list[str] = field(default_factory=list)
    commands: set[str] = field(default_factory=set)  # calls whose output is worth showing
    fault: Fault | None = None  # set whenever `ok` is False

    def count(self, before: tuple[float, int]) -> None:
        """Claude Code and Codex report what the whole session has used so far. Claude Code only does since 2.1.277, which shows in the tokens."""
        cost, tokens = self.total
        if cost:
            self.cost = cost - before[0] if cost >= before[0] and tokens >= before[1] + self.all_tokens else cost
        elif tokens:
            self.tokens = tokens - before[1] if tokens >= before[1] else tokens

    def fail(self, message: str, cli: str, kind: str = "", code: int | None = None) -> "Result":
        self.ok, self.error, self.fault = False, message, faults.fault(message, cli, kind, code)
        return self

    @property
    def limited(self) -> bool:
        return not self.ok and self.kind == faults.LIMITED

    @property
    def offline(self) -> bool:
        """It can't work until the user does something about it."""
        return not self.ok and self.kind in (faults.AUTH, faults.MODEL, faults.MISSING, faults.AWAY)

    @property
    def kind(self) -> str:
        return self.fault.kind if self.fault else ""


Emit = Callable[[str, str], None]  # (kind, text); kind is "text", "tool", "out", "warn" or "session"
SECRET = re.compile(r"KEY|TOKEN|SECRET|PASSW|CREDENTIAL|PRIVATE", re.I)


def secrets(cwd: Path, env: dict[str, str]) -> list[str]:
    """Values that must not show up on anyone's screen: keys in the environment and in the project's .env files."""
    pairs = [*os.environ.items(), *env.items()]
    for path in cwd.glob(".env*"):
        try:
            lines = system.read(path).splitlines() if path.is_file() and path.stat().st_size < 100_000 else []
        except (OSError, ValueError):
            continue
        pairs += [(k.removeprefix("export ").strip(), v.strip().strip("'\"")) for k, eq, v in (x.partition("=") for x in lines) if eq]
    found = {v for k, v in pairs if len(v) >= 8 and (SECRET.search(k) and not os.path.exists(v) or re.search(r"://[^/\s:]*:[^/\s@]+@", v))}
    return sorted(found, key=len, reverse=True)


def _screen(output) -> str:
    """The end of what a command printed, without colours and progress bars."""
    if isinstance(output, list):  # content blocks
        output = "\n".join(str(b.get("text", "")) for b in output if isinstance(b, dict))
    text = re.sub(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)", "", str(output or ""))
    lines = [x.rsplit("\r", 1)[-1].rstrip() for x in text.replace("\r\n", "\n").strip("\n").split("\n")]
    cut = "\n".join(lines[-40:])[-2500:]
    return ("…\n" if len(lines) > 40 or len(cut) == 2500 else "") + cut


def _short(value, n=300) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    text = " ".join(text.split())
    return text if len(text) <= n else text[: n - 1] + "…"


def _tool_line(name: str, args) -> str:
    if isinstance(args, dict):
        for key in ("command", "file_path", "filePath", "path", "pattern", "query", "url", "description"):
            if args.get(key):
                return f"{name}: {_short(args[key])}"
    return f"{name}: {_short(args)}" if args else name


class Adapter:
    jsonl = True

    def build(self, a: Agent, t: Turn, tmp: Path) -> tuple[list[str], str]:
        """Return (argv, stdin)."""
        raise NotImplementedError

    def parse(self, ev: dict, r: Result, emit: Emit) -> None:
        raise NotImplementedError


class Claude(Adapter):
    def build(self, a, t, tmp):
        argv = ["claude", "-p", "--output-format", "stream-json", "--verbose",
                "--settings", json.dumps({"attribution": {"commit": "", "pr": ""}})]
        if a.model:
            argv += ["--model", a.model]
        if a.effort:
            argv += ["--effort", a.effort]
        if t.readonly:
            argv += ["--tools", "Read,Glob,Grep", "--strict-mcp-config", "--permission-prompts", "none"]
        elif t.autonomy == "yolo":
            argv += ["--permission-mode", "bypassPermissions"]
        else:
            argv += ["--permission-mode", "auto", "--permission-prompts", "none"]
        if t.schema:
            argv += ["--json-schema", json.dumps(t.schema)]
        if t.session:
            argv += ["--resume", t.session]
        return argv, t.prompt

    def parse(self, ev, r, emit):
        kind = ev.get("type")
        r.session = ev.get("session_id") or r.session
        if kind == "assistant":
            for block in ev.get("message", {}).get("content") or []:
                if block.get("type") == "text" and block.get("text", "").strip():
                    emit("text", block["text"])
                elif block.get("type") == "tool_use" and block.get("name") != "StructuredOutput":
                    emit("tool", _tool_line(block.get("name", "tool"), block.get("input")))
                    if (block.get("input") or {}).get("command"):
                        r.commands.add(block.get("id"))
        elif kind == "user":
            content = ev.get("message", {}).get("content")
            for block in content if isinstance(content, list) else []:
                if block.get("type") == "tool_result" and block.get("tool_use_id") in r.commands and (out := _screen(block.get("content"))):
                    emit("out", out)
        elif kind == "result":
            r.finished = True
            r.text = ev.get("result") or ""
            r.data = ev.get("structured_output")
            u, models = ev.get("usage") or {}, (ev.get("modelUsage") or {}).values()
            r.tokens += (u.get("input_tokens") or 0) + (u.get("output_tokens") or 0)
            r.all_tokens += sum(u.get(k) or 0 for k in ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
            if cost := ev.get("total_cost_usd"):  # if it says this more than once, the last one has it all
                r.total = cost, sum(m.get(k) or 0 for m in models for k in ("inputTokens", "outputTokens", "cacheReadInputTokens", "cacheCreationInputTokens"))
            if ev.get("is_error"):
                r.error = r.text or "; ".join(map(str, ev.get("errors") or [])) or ev.get("subtype", "error")


class Grok(Claude):
    """xAI's Grok Build. Its streaming-messages-json output is the same wire format Claude Code uses."""

    def build(self, a, t, tmp):
        path = tmp / "prompt.md"
        system.write(path, t.prompt)
        argv = ["grok", "--no-auto-update", "--output-format", "streaming-messages-json", "--prompt-file", str(path)]
        if a.model:
            argv += ["-m", a.model]
        if a.effort:
            argv += ["--reasoning-effort", a.effort]
        if t.readonly:
            argv += ["--tools", "read_file,grep,list_dir"]
        elif t.autonomy == "yolo":
            argv += ["--always-approve"]
        else:
            argv += ["--permission-mode", "auto"]
            if sys.platform != "linux" or shutil.which("bwrap"):  # on Linux it won't start without bubblewrap
                argv += ["--sandbox", "workspace"]
        if t.schema:
            argv += ["--json-schema", json.dumps(t.schema)]
        if t.session:
            argv += ["--resume", t.session]
        return argv, ""


class Codex(Adapter):
    def build(self, a, t, tmp):
        argv = ["codex", "exec", "--json", "--skip-git-repo-check", "-C", str(t.cwd)]
        if a.model:
            argv += ["-m", a.model]
        if a.effort:
            argv += ["--effort", a.effort]
        if t.readonly:
            argv += ["-s", "read-only"]
        elif t.autonomy == "yolo":
            argv += ["--dangerously-bypass-approvals-and-sandbox"]
        else:  # the sandbox blocks the network by default, which would break npm/pip installs
            argv += ["-s", "workspace-write", "-c", "sandbox_workspace_write.network_access=true"]
        if t.schema:
            path = tmp / "schema.json"
            system.write(path, json.dumps(t.schema))
            argv += ["--output-schema", str(path)]
        if t.session:
            argv += ["resume", t.session]
        return argv + ["-"], t.prompt

    def parse(self, ev, r, emit):
        kind = ev.get("type")
        item = ev.get("item") or {}
        if kind == "thread.started":
            r.session = ev.get("thread_id")
        elif kind == "item.started" and item.get("type") == "command_execution":
            emit("tool", f"shell: {_short(item.get('command', ''))}")
        elif kind == "item.completed":
            if item.get("type") == "agent_message":
                r.text = item.get("text", "")
                emit("text", r.text)
            elif item.get("type") == "file_change":
                emit("tool", "edit: " + _short(", ".join(c.get("path", "") for c in item.get("changes") or [])))
            elif item.get("type") == "command_execution":
                out, code = _screen(item.get("aggregated_output")), item.get("exit_code")
                if out or code:
                    emit("out", "\n".join(filter(None, [out, f"[exit code {code}]" if code else ""])))
        elif kind == "turn.completed":
            r.finished = True
            u = ev.get("usage") or {}
            r.total = 0.0, (u.get("input_tokens") or 0) + (u.get("output_tokens") or 0)
        elif kind == "turn.failed":
            r.error = _short((ev.get("error") or {}).get("message") or ev, 1000)
        elif kind == "error":  # includes transient reconnect notices, so not fatal by itself
            emit("warn", _short(ev.get("message") or ev))


class Gemini(Adapter):
    def build(self, a, t, tmp):
        argv = ["gemini", "--skip-trust", "-o", "stream-json"]
        if a.model:
            argv += ["-m", a.model]
        mode = "plan" if t.readonly else "yolo" if t.autonomy == "yolo" else "auto_edit"
        argv += ["--approval-mode", mode]
        if t.session:
            argv += ["--resume", t.session]
        return argv, t.prompt

    def parse(self, ev, r, emit):
        kind = ev.get("type")
        if kind == "init":
            r.session = ev.get("session_id")
        elif kind == "message" and ev.get("role") == "assistant":
            r.chunks.append(ev.get("content") or "")
        elif kind == "tool_use":
            self._flush(r, emit)
            emit("tool", _tool_line(ev.get("tool_name", "tool"), ev.get("parameters")))
            if (ev.get("parameters") or {}).get("command"):
                r.commands.add(ev.get("tool_id"))
        elif kind == "tool_result":
            if ev.get("tool_id") in r.commands and (out := _screen(ev.get("output") or (ev.get("error") or {}).get("message"))):
                emit("out", out)
        elif kind == "error":
            emit("warn", _short(ev.get("message") or ev))
        elif kind == "result":
            self._flush(r, emit)
            r.finished = True
            r.tokens += (ev.get("stats") or {}).get("total_tokens") or 0
            if ev.get("status") != "success":
                r.error = _short((ev.get("error") or {}).get("message") or ev, 1000)

    @staticmethod
    def _flush(r, emit):
        """Text arrives as deltas; the message after the last tool call is the answer."""
        text = "".join(r.chunks).strip()
        r.chunks.clear()
        if text:
            r.text = text
            emit("text", text)


class OpenCode(Adapter):
    def build(self, a, t, tmp):
        argv = ["opencode", "run", "--format", "json", "--dir", str(t.cwd)]
        if a.model:
            argv += ["-m", a.model]
        if a.effort:
            argv += ["--variant", a.effort]
        if t.readonly:
            argv += ["--agent", "plan"]
        elif t.autonomy == "yolo":
            argv += ["--auto"]
        if t.session:
            argv += ["-s", t.session]
        return argv, t.prompt

    def parse(self, ev, r, emit):
        r.session = ev.get("sessionID") or r.session
        kind, part = ev.get("type"), ev.get("part") or {}
        if kind == "text":
            r.text = part.get("text", "")
            emit("text", r.text)
        elif kind == "tool_use":
            state = part.get("state") or {}
            emit("tool", _tool_line(part.get("tool", "tool"), state.get("input")))
            if (state.get("input") or {}).get("command") and (out := _screen(state.get("output") or state.get("error"))):
                emit("out", out)
        elif kind == "step_finish":
            r.finished = True
            r.cost += part.get("cost") or 0
            tok = part.get("tokens") or {}
            r.tokens += (tok.get("input") or 0) + (tok.get("output") or 0)
        elif kind == "error":
            r.error = _short(ev.get("error") or ev, 1000)


class Agy(Adapter):
    """Google Antigravity CLI. Plain text output, so no live tool feed and no session resume."""
    jsonl = False

    def build(self, a, t, tmp):
        argv = ["agy", "--output-format", "text"]
        if a.model:
            argv += ["--model", a.model]
        if a.effort:
            argv += ["--effort", a.effort]
        if t.readonly:
            argv += ["--mode", "plan"]
        elif t.autonomy == "yolo":
            argv += ["--dangerously-skip-permissions"]
        else:
            argv += ["--mode", "auto"]
        argv += ["--print-timeout", f"{int(t.timeout)}s"]
        prompt = t.prompt
        if len(prompt.encode()) > 25_000:  # too long for a command line, on Windows above all
            path = t.cwd / ".agentos" / "prompt.md"  # inside the workspace it may read; ignored by git
            path.parent.mkdir(exist_ok=True)
            system.write(path, prompt)
            prompt = "Read .agentos/prompt.md in the current directory and do exactly what it says."
        return argv + [*a.args, "-p", prompt], ""


class Command(Adapter):
    """Any program: gets the prompt via {prompt_file}, {prompt} or stdin; exit code 0 means success."""
    jsonl = False

    def build(self, a, t, tmp):
        path = tmp / "prompt.md"
        system.write(path, t.prompt)
        argv = fill(a.command, {"{prompt_file}": str(path), "{prompt}": t.prompt, "{model}": a.model, "{effort}": a.effort or "medium"})
        uses_prompt = any("{prompt" in arg for arg in a.command)
        return argv, "" if uses_prompt else t.prompt


def fill(argv: list[str], values: dict[str, str]) -> list[str]:
    """Put the values in, all in one go, so that placeholders inside the prompt itself stay as they are."""
    any_of = "|".join(map(re.escape, values))
    return [re.sub(any_of, lambda m: values[m[0]], arg) for arg in argv]


def dig(data, path: str):
    """What is at "a.b.0.c" in some JSON, or None."""
    for part in path.split(".") if path else ():
        if isinstance(data, dict) and part in data:
            data = data[part]
        elif isinstance(data, list) and part.isdigit() and int(part) < len(data):
            data = data[int(part)]
        else:
            return None
    return data if path else None


class Plugin(Command):
    """A CLI described in a [plugins.NAME] section of the config."""

    def __init__(self, spec: dict):
        self.spec = spec
        self.jsonl = spec.get("output") == "jsonl"

    def build(self, a, t, tmp):
        path = tmp / "prompt.md"
        system.write(path, t.prompt)
        s = self.spec
        options = [*(s.get("model", []) if a.model else []), *(s.get("effort", []) if a.effort else []), *(s.get("resume", []) if t.session else []),
                   *(s.get("readonly", []) if t.readonly else s.get("writing", [])), *a.args]
        at = s["command"].index("{options}") if "{options}" in s["command"] else len(s["command"])
        argv = [*s["command"][:at], *options, *s["command"][at + 1:]]
        values = {"{prompt_file}": str(path), "{prompt}": t.prompt, "{model}": a.model, "{effort}": a.effort, "{session}": t.session or ""}
        return fill(argv, values), "" if any("{prompt" in x for x in argv) else t.prompt

    def parse(self, ev, r, emit):
        s = self.spec
        if (text := dig(ev, s.get("text", ""))) and isinstance(text, str):
            r.text = text
            if self.jsonl:
                emit("text", text)
        r.session = str(dig(ev, s.get("session", "")) or "") or r.session
        for key in ("cost", "tokens"):
            if type(n := dig(ev, s.get(key, ""))) in (int, float) and n >= 0:
                setattr(r, key, n)
        if error := dig(ev, s.get("error", "")):
            r.error = _short(error, 1000)

    def finish(self, r: Result, plain: list[str], code: int | None) -> None:
        r.finished = code == 0
        if self.spec.get("output") == "json" and isinstance(whole := extract_json("\n".join(plain)), dict):
            self.parse(whole, r, lambda *_: None)
        elif not self.jsonl:
            r.text = "\n".join(plain)


class Simulated(Claude):
    """Agents that only pretend, for `agentos simulate`. See simulate.py."""

    def build(self, a, t, tmp):
        # From wherever this AgentOS is, also when it isn't installed.
        start = f"import sys; sys.path.insert(0, {str(Path(__file__).resolve().parent.parent)!r}); from agentos.simulate import main; main()"
        argv = [sys.executable, "-P", "-c", start, a.name, *(["--effort", a.effort] if a.effort else [])]
        if t.schema:
            system.write(tmp / "schema.json", json.dumps(t.schema))
            argv += ["--schema", str(tmp / "schema.json")]
        return argv + (["--resume", t.session] if t.session else []), t.prompt


def adapter_for(cli: str) -> Adapter:
    return ADAPTERS.get(cli) or Plugin(config.PLUGINS[cli])


ADAPTERS: dict[str, Adapter] = {
    "claude": Claude(), "grok": Grok(), "codex": Codex(), "gemini": Gemini(),
    "opencode": OpenCode(), "agy": Agy(), "command": Command(), "simulate": Simulated(),
}


def extract_json(text: str) -> dict | None:
    """Find the JSON object in a reply from a CLI that has no schema support."""
    decoder = json.JSONDecoder()
    best = None
    pos = text.find("{")
    while pos != -1:
        try:
            obj, end = decoder.raw_decode(text, pos)
            if isinstance(obj, dict) and (best is None or end - pos > best[0]):
                best = (end - pos, obj)
            pos = text.find("{", end)
        except ValueError:
            pos = text.find("{", pos + 1)
    return best[1] if best else None


def missing_keys(data, schema: dict) -> list[str]:
    if not isinstance(data, dict):
        return list(schema["required"])
    return [k for k in schema["required"] if k not in data]


_QUOTES = re.compile("[\"'`\u201c\u201d\u2018\u2019]+")
_NOTHING = re.compile("[\"'`(<\\[]*(empty( string)?|none|null|n/a|nothing|not applicable)[\"'`)>\\]]*\\.?", re.I)


def emptied(data, schema: dict, about: str = ""):
    """Told to leave something empty, some models write "" or (empty) there. Taken by its word, that would be a command to run or a correction to make."""
    about = schema.get("description") or about
    if isinstance(data, dict):
        inner = schema.get("properties") or {}
        return {k: emptied(v, inner.get(k) or {}) for k, v in data.items()}
    if isinstance(data, list):
        return [x for v in data if (x := emptied(v, schema.get("items") or {}, about)) != ""]
    if data is None and schema.get("type") == "string":
        return ""
    if isinstance(data, str) and (_QUOTES.fullmatch(data.strip()) or "empty" in about.lower() and '"none"' not in about and _NOTHING.fullmatch(data.strip())):
        return ""
    return data


async def _spawn(argv, cwd, stdin: str | None, on_line, timeout: float, env: dict | None = None, notes: Path | None = None) -> tuple[int | None, str]:
    """Run a process in its own group. Returns (exit code or None on timeout, stderr tail). Without `stdin` its input
    stays open with nothing in it: many dev servers end when that closes. `notes` is for what isn't part of a run, see system.Group.

    The whole group is killed at the end, so dev servers an agent left behind can't hold ports or
    keep our pipes open.
    """
    kw = dict(cwd=cwd, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
              stderr=asyncio.subprocess.PIPE, limit=64 * 1024 * 1024, env={**os.environ, **(env or {})}, **system.Group.SPAWN)
    system.hold_shell()
    proc = await asyncio.create_subprocess_exec(*system.resolve(argv), **kw)
    group = system.Group(proc.pid, notes)
    err: list[str] = []

    async def exited() -> int:
        # Not proc.wait(): on Python 3.11 that also waits for our pipes, which a leftover child can hold open.
        while proc.returncode is None:
            await asyncio.sleep(0.05)
        return proc.returncode

    async def ended() -> None:
        """Let all of it end by itself, for some seconds: a dev server tidies up first, and the next one in the same folder is refused if this one couldn't."""
        group.ask()
        until = time.monotonic() + 3
        while time.monotonic() < until and (proc.returncode is None or await asyncio.to_thread(group.here)):
            await asyncio.sleep(0.05)

    async def pump(stream, sink):
        while True:
            try:
                line = await stream.readline()
            except ValueError:  # a single line over the limit
                continue
            if not line:
                return
            sink(line.decode("utf-8", "replace").rstrip("\r\n"))

    def keep_err(line):
        err.append(line)
        del err[:-60]

    async def feed():
        if stdin is None:
            return
        try:
            proc.stdin.write(stdin.encode())
            await proc.stdin.drain()
        except (BrokenPipeError, ConnectionResetError):
            pass
        proc.stdin.close()

    tasks = [asyncio.create_task(c) for c in (pump(proc.stdout, on_line), pump(proc.stderr, keep_err), feed())]
    try:
        try:
            code = await asyncio.wait_for(exited(), timeout)
        except asyncio.TimeoutError:
            code = None
            group.ask()
        # Normally the pipes close with the process; a leftover child can hold them open.
        await asyncio.wait(tasks, timeout=2)
        if await asyncio.to_thread(group.here):  # a server someone has left running
            await ended()
        return code, "\n".join(err)
    except asyncio.CancelledError:
        await ended()
        raise
    finally:
        group.end()
        for task in tasks:
            task.cancel()


async def run_agent(agent: Agent, turn: Turn, emit: Emit) -> Result:
    cli = agent.resolve_cli()
    if not cli:
        return Result().fail(f"no CLI installed for {agent.name} ({', '.join(agent.cli)})", "", faults.MISSING)
    adapter = adapter_for(cli)
    plugin = isinstance(adapter, Plugin)
    prompt = turn.prompt
    if turn.schema and cli not in ("claude", "codex", "grok", "simulate"):
        prompt += ("\n\nReply with ONLY one JSON object matching this JSON Schema, no prose and no code fence:\n"
                   + json.dumps(turn.schema))
        turn = Turn(**{**turn.__dict__, "prompt": prompt})
    r = Result()
    hide, show = secrets(turn.cwd, keys.env(cli)), emit

    def emit(kind: str, text: str) -> None:
        if kind != "session":
            for s in hide:
                text = text.replace(s, "[hidden]")
        show(kind, text)

    plain: list[str] = []
    odd: list[str] = []

    def on_line(line: str):
        if not line.strip():
            return
        if adapter.jsonl:
            try:
                ev = json.loads(line)
            except ValueError:
                ev = None
            if isinstance(ev, dict):
                known = r.session
                try:
                    adapter.parse(ev, r, emit)
                except (AttributeError, KeyError, TypeError, ValueError) as e:  # a new version of the CLI may say things differently
                    if not odd:
                        emit("warn", f"{cli} sent something unexpected ({type(e).__name__}: {e}): {_short(line)}")
                    odd.append(line)
                    return
                if r.session and r.session != known:
                    emit("session", r.session)
                return
            plain.append(line)  # banners and crash output
            del plain[:-40]
        else:
            plain.append(line)
            if not plugin or adapter.spec.get("output", "text") == "text":
                emit("text", line)

    with tempfile.TemporaryDirectory(prefix="agentos-", ignore_cleanup_errors=True) as tmp:
        argv, stdin = adapter.build(agent, turn, Path(tmp))
        if cli not in ("agy", "command", "simulate") and not plugin and agent.args:
            argv[2 if cli in ("codex", "opencode") else 1:0] = agent.args
        try:
            code, err = await _spawn(argv, turn.cwd, stdin, on_line, turn.timeout, keys.env(cli))
        except OSError as e:
            return r.fail(f"could not start {cli}: {e}", cli, faults.MISSING if isinstance(e, system.LaunchError) else faults.CRASH)

    r.count(turn.before)
    if plugin:
        adapter.finish(r, plain, code)
        if r.session:
            emit("session", r.session)
    elif not adapter.jsonl:
        r.text, r.finished = "\n".join(plain), code == 0
    if code is None:
        return r.fail(f"timed out after {turn.timeout / 60:.0f} min", cli, faults.TIMEOUT)
    if r.error:
        return r.fail(r.error, cli, code=code)
    if code != 0 or not r.finished:
        text = "\n".join(filter(None, [err.strip(), "\n".join(plain[-15:])]))[-1500:]
        return r.fail(text or f"{cli} exited with {code}", cli, code=code)
    if turn.schema:
        if missing_keys(r.data, turn.schema):
            r.data = extract_json(r.text)
        if gone := missing_keys(r.data, turn.schema):
            return r.fail(f"reply was not the JSON asked for (missing {', '.join(gone)})", cli, faults.REPLY, code)
        r.data = emptied(r.data, turn.schema)
    r.ok = True
    return r


async def run_shell(cmd: str, cwd: Path, timeout: float = 600) -> tuple[bool, str]:
    """Run a setup/verify command. Returns (passed, tail of output)."""
    out: list[str] = []

    def keep(line):
        out.append(line)
        del out[:-150]

    try:
        code, _ = await _spawn([*system.shell(), f"( {cmd}\n) 2>&1"], cwd, "", keep, timeout)
    except OSError as e:
        return False, str(e)
    tail = "\n".join(out)[-6000:]
    return code == 0, tail if code is not None else f"{tail}\n[timed out after {timeout:.0f}s]"
