"""One live terminal pane per team member, in tmux, zellij or cmux.

The panes only watch (`agentos watch`). The work happens in the main process, so closing a pane, or
the whole multiplexer, never loses anything.
"""

from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

NAMES = ("tmux", "zellij", "cmux")
INSIDE = {"tmux": "TMUX", "zellij": "ZELLIJ", "cmux": "CMUX_SURFACE_ID"}


class PanesError(Exception):
    pass


def detect() -> str | None:
    """The multiplexer we're running in. cmux comes last: tmux or zellij may be running inside it."""
    found = [n for n in NAMES if os.environ.get(INSIDE[n]) and shutil.which(n)]
    if found[:2] == ["tmux", "zellij"]:  # one started from the other: the nearest parent is ours
        pid = os.getpid()
        while pid > 1:
            try:
                parent, name = run("ps", "-o", "ppid=", "-o", "comm=", "-p", str(pid)).split(None, 1)  # one by one, or a Mac takes the second for the title of the first
                parent = int(parent)
            except (PanesError, ValueError):
                break
            for n in found[:2]:
                if n in name:
                    return n
            pid = parent
    return found[0] if found else None


def run(*argv: str) -> str:
    try:
        p = subprocess.run(argv, capture_output=True, encoding="utf-8", errors="replace", timeout=15)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise PanesError(f"{argv[0]}: {e}") from None
    if p.returncode:
        raise PanesError(f"{' '.join(argv[:3])} failed: {(p.stderr or p.stdout).strip()[:300]}")
    return p.stdout.strip()


class Panes:
    """Opens a tab (tmux: window, cmux: workspace) with a pane per member, adding to it as the team grows."""

    def __init__(self, kind: str, root: Path, run_id: str):
        kind = detect() or "tmux" if kind == "auto" else kind
        if not shutil.which(kind):
            raise PanesError(f"{kind} isn't installed" if detect() or kind != "tmux" else
                             "start this inside tmux, zellij or cmux (or install tmux) to get a pane per agent")
        if kind != "tmux" and not os.environ.get(INSIDE[kind]):
            raise PanesError(f"start this from a terminal inside {kind}: it can't be given panes from outside")
        self.kind, self.root, self.run_id = kind, str(root), run_id
        self.where = ""  # the tab, window or workspace
        self.open: list[str] = []  # members with a pane
        self.surfaces: list[str] = []  # cmux only
        self.hint = f"look for the \"agentos\" {'window' if kind == 'tmux' else 'tab' if kind == 'zellij' else 'workspace'} in {kind}"

    def sync(self, team: list[dict]) -> None:
        for m in team:
            if m["id"] not in self.open:
                self.open.append(m["id"])  # first, so one that fails isn't retried forever
                getattr(self, self.kind)(m["role"], [sys.executable, "-m", "agentos", "watch", m["id"], "--run", self.run_id])

    def tmux(self, role: str, cmd: list[str]) -> None:
        line = shlex.join(cmd)
        if self.where:
            run("tmux", "split-window", "-d", "-t", self.where, "-c", self.root, line)
            run("tmux", "select-layout", "-t", self.where, "tiled")
            return
        if os.environ.get("TMUX"):
            self.where = run("tmux", "new-window", "-d", "-P", "-F", "#{window_id}", "-n", "agentos", "-c", self.root, line)
        else:
            session = f"agentos-{self.run_id}"
            self.where = run("tmux", "new-session", "-d", "-P", "-F", "#{window_id}", "-x", "200", "-y", "50",
                             "-s", session, "-n", "agentos", "-c", self.root, line)
            self.hint = f"tmux attach -t {session}"
        run("tmux", "set-option", "-w", "-t", self.where, "pane-border-status", "top")

    def zellij(self, role: str, cmd: list[str]) -> None:
        if self.where:
            run("zellij", "action", "new-pane", "--no-focus", "--tab-id", self.where, "--name", role,
                "--cwd", self.root, "--", *cmd)
            return
        try:
            self.where = run("zellij", "action", "new-tab", "--no-focus", "--name", "agentos", "--cwd", self.root, "--", *cmd)
        except PanesError as e:
            raise PanesError(f"{e}\nThis needs a recent zellij (tested with 0.46)") from None
        if not self.where.isdigit():
            raise PanesError("zellij didn't say which tab it opened; try a newer version")

    def cmux(self, role: str, cmd: list[str]) -> None:
        line, n = shlex.join(cmd), len(self.surfaces)
        if not n:
            out = run("cmux", "new-workspace", "--name", "agentos", "--cwd", self.root, "--command", line)
            if not (m := re.search(r"workspace:\d+", out)):
                raise PanesError(f"cmux didn't say which workspace it opened: {out[:200]}")
            self.where = m[0]
            m = re.search(r"surface:\d+", out) or re.search(
                r"surface:\d+", run("cmux", "list-pane-surfaces", "--workspace", self.where))
        else:
            # Halve the panes in turn, first across and then down, which keeps them about the same size.
            level = n.bit_length() - 1
            out = run("cmux", "new-split", "down" if level % 2 else "right", "--workspace", self.where,
                      "--surface", self.surfaces[n - (1 << level)], "--command", line)
            m = re.search(r"surface:\d+", out)
        if not m:
            raise PanesError(f"cmux didn't say which terminal it opened: {out[:200]}")
        self.surfaces.append(m[0])
