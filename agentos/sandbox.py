"""Where a project's own commands run: its setup, its checks, and the tests written for it.

That is code nobody has read yet, written by a model or fetched from a registry. In a container it sees one checkout
and nothing else of this computer: not your files, logins, other projects, or the repository's git data.
"""
from __future__ import annotations

import asyncio
import hashlib
import os
import secrets
import shutil
import subprocess
from pathlib import Path

from . import system
from .adapters import _spawn, run_shell

# Debian with Node, Python, git and a C toolchain. /home/agent keeps what setup installs for later commands.
DOCKERFILE = """\
FROM node:22-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends python3-pip python3-venv jq && rm -rf /var/lib/apt/lists/*
RUN mkdir -p /home/agent /work/node_modules && chmod 1777 /home/agent /work /work/node_modules
ENV HOME=/home/agent CI=1 PIP_BREAK_SYSTEM_PACKAGES=1 PIP_DISABLE_PIP_VERSION_CHECK=1 NPM_CONFIG_UPDATE_NOTIFIER=false \\
    NPM_CONFIG_PREFIX=/home/agent/.npm-global PATH=/home/agent/.npm-global/bin:/home/agent/.local/bin:/usr/local/bin:/usr/bin:/bin
WORKDIR /work
"""
ABOUT = ("The setup, check and test commands you write don't run on that computer but in a container: {what}. They see only "
         "the project's checkout, at /work. There is no git history in there, and nothing of what's installed on the computer.")


class SandboxError(Exception):
    pass


def engine() -> tuple[str, str]:
    """(docker or podman, "") if one is running and can run Linux containers, else ("", why not)."""
    why = "Docker isn't installed"
    for name in ("docker", "podman"):
        exe = shutil.which(name)
        if not exe:
            continue
        fmt = "{{.OSType}}" if name == "docker" else "{{.Host.OS}}"
        try:
            p = subprocess.run([exe, "info", "--format", fmt], capture_output=True, encoding="utf-8", errors="replace", timeout=15)
        except (OSError, subprocess.TimeoutExpired):
            why = f"{name} doesn't respond"
            continue
        if p.returncode == 0 and p.stdout.strip() == "linux":
            return exe, ""
        why = f"{name} isn't running" if p.returncode else f"{name} is set to Windows containers"
    return "", why


class Sandbox:
    """`mode` is "auto" (containers if there is an engine), "always" (or nothing runs) or "off"."""

    def __init__(self, settings: dict, run_id: str, log=lambda kind, text: None):
        self.mode, self.image, self.network, self.memory = (settings[k] for k in ("containers", "image", "network", "memory"))
        self.run_id, self.log = run_id, log
        self.exe = ""
        self.lock = asyncio.Lock()
        self.known = self.mode == "off"

    async def ready(self) -> bool:
        """Whether commands run in containers. The first time, this makes the image."""
        async with self.lock:
            if self.known:
                return bool(self.exe)
            exe, why = await asyncio.to_thread(engine)
            if exe:
                why = await self._prepare(exe)
            if why and self.mode == "always":
                raise SandboxError(f"commands may only run in containers (sandbox.containers = \"always\"), but {why}")
            self.known = True
            if why:
                self.log("warn", f"setup, checks and tests run directly on this computer, not in a container: {why}")
            else:
                self.exe = exe
                self.log("step", "setup, checks and tests run in containers")
            return bool(self.exe)

    async def _prepare(self, exe: str) -> str:
        """Make sure there is an image. Returns what went wrong, if anything."""
        ours = not self.image
        if ours:
            self.image = f"agentos-sandbox:{hashlib.sha256(DOCKERFILE.encode()).hexdigest()[:12]}"
        have = await asyncio.to_thread(subprocess.run, [exe, "image", "inspect", self.image], capture_output=True)
        if have.returncode == 0:
            return ""
        self.log("step", "getting the container image ready. This takes a few minutes, but only the first time")
        tail: list[str] = []
        argv = [exe, "build", "-t", self.image, *_proxy("--build-arg"), "-"] if ours else [exe, "pull", self.image]
        try:
            code, err = await _spawn(argv, Path.home(), DOCKERFILE if ours else "", tail.append, 1200)
        except OSError as e:
            return str(e)
        return "" if code == 0 else f"the container image couldn't be made: {(err or chr(10).join(tail)).strip()[-400:]}"

    def about(self) -> str:
        """For the models that write the commands."""
        if not self.exe:
            return ""
        ours = self.image.startswith("agentos-sandbox:")
        return ABOUT.format(what="Debian with bash, node 22, npm, python3, pip, git, make, gcc and jq" if ours else f"the image {self.image}")

    def _volumes(self, wt: Path) -> list[str]:
        key = "agentos-" + hashlib.sha256(str(wt).encode()).hexdigest()[:16]
        return [f"{key}-home:/home/agent",
                # Packages built for this computer don't work in Linux, and the other way round.
                *([] if os.name == "posix" and os.uname().sysname == "Linux" else [f"{key}-modules:/work/node_modules"])]

    def argv(self, cmd: str, wt: Path, name: str, env: dict | None = None, ports=()) -> list[str]:
        """`ports` are those that can be reached from this computer, and only from there."""
        podman = Path(self.exe).stem == "podman"
        # As the user, so files it makes are theirs, and never with more rights than needed.
        user = f"{os.getuid()}:{os.getgid()}" if hasattr(os, "getuid") else "1000:1000"
        argv = [self.exe, "run", "--rm", "--init", "--name", name, "--label", f"agentos.run={self.run_id}", "--user", user,
                "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--pids-limit", "2048", "-v", f"{wt}:/work", "-w", "/work"]
        if (wt / ".git").is_file():  # it tells git on this computer where to look, so nothing in there may change it
            argv += ["-v", f"{wt / '.git'}:/work/.git:ro"]
        for v in self._volumes(wt):
            argv += ["-v", v]
        if user.startswith("0:"):  # pip would install where only this one container sees it
            argv += ["-e", "PIP_USER=1"]
        if podman:
            argv += ["--userns", "keep-id", "--security-opt", "label=disable"]
        if self.memory:
            argv += ["--memory", self.memory]
        argv += _proxy("-e") if self.network else ["--network", "none"]
        argv += [x for k, v in (env or {}).items() for x in ("-e", f"{k}={v}")] + [x for p in ports if self.network for x in ("-p", f"127.0.0.1:{p}:{p}")]
        return [*argv, self.image, "/bin/sh", "-c", f"( {cmd}\n) 2>&1"]

    async def run(self, cmd: str, wt: Path, timeout: float = 600, setup: bool = False) -> tuple[bool, str]:
        """Run a command in a checkout. Returns (passed, tail of output). With CI set, tests that wait for the next change end by themselves, but some package managers don't install anything new."""
        cmd = f"{'unset CI' if setup else 'export CI=1'}\n{cmd}"
        if not await self.ready():
            return await run_shell(cmd, wt, timeout)
        name, out, code = f"agentos-{self.run_id}-{secrets.token_hex(4)}", [], None

        def keep(line):
            out.append(line)
            del out[:-150]
        try:
            code, err = await _spawn(self.argv(cmd, wt, name), wt, "", keep, timeout)
            if err.strip():
                out.append(err)
        except OSError as e:
            return False, str(e)
        finally:
            if code is None:  # stopping the client doesn't stop the container
                self._quietly("rm", "-f", name)
        tail = "\n".join(out)[-6000:]
        return code == 0, tail if code is not None else f"{tail}\n[timed out after {timeout:.0f}s]"

    def _quietly(self, *args: str) -> None:
        try:
            subprocess.run([self.exe, *args], capture_output=True, timeout=30)
        except (OSError, subprocess.SubprocessError):
            pass

    def drop(self, wt: Path) -> None:
        """The checkout is gone, so what was installed for it can go too."""
        if self.exe:
            self._quietly("volume", "rm", "-f", *(v.split(":")[0] for v in self._volumes(wt)))


def _proxy(flag: str) -> list[str]:
    """If this computer needs a proxy to get out, so does the container."""
    names = ("HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "no_proxy")
    return [x for n in names if os.environ.get(n) and "127.0.0.1" not in os.environ[n] and "localhost" not in os.environ[n]
            for x in (flag, f"{n}={os.environ[n]}")]


def sweep(run_id: str) -> None:
    """After a crash: end containers this run left behind."""
    for name in ("docker", "podman"):
        if exe := shutil.which(name):
            try:
                ids = subprocess.run([exe, "ps", "-aq", "--filter", f"label=agentos.run={run_id}"], capture_output=True,
                                     text=True, timeout=15).stdout.split()
                if ids:
                    subprocess.run([exe, "rm", "-f", *ids], capture_output=True, timeout=60)
            except (OSError, subprocess.SubprocessError):
                pass
