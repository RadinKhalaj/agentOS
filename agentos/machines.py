"""Your other computers, taking work over SSH: `agentos run --on me@desktop`, or `machines` in the config.

AgentOS and the agents' CLIs have to be installed and logged in over there. SSH does the rest: it carries the connection, so nothing
has to be shared or opened, and only you can use it. Over there it is the same as `agentos join`: the project's files go there for
each task and the changes come back, to be tested and reviewed here. If the connection drops, its tasks go on somewhere else and
we try to get it back.
"""
from __future__ import annotations

import random
import re
import shutil
import subprocess
import threading
import time

from . import system


def valid(target: str) -> bool:
    return bool(re.fullmatch(r"(?:[\w.-]+@)?[\w.:\[\]-]+", target)) and not target.startswith("-")


class Machines:
    """`person(name)` gives a computer its key, `gone(person)` says it left, and `port` is where it can reach us from this computer."""

    def __init__(self, targets, port: int, person, gone, say=print):
        self.port, self.person, self.gone, self.say = port, person, gone, say
        self.over = threading.Event()
        self.lock = threading.Lock()
        self.running: dict[str, subprocess.Popen] = {}
        self.threads = [threading.Thread(target=self._keep, args=(t,), daemon=True) for t in dict.fromkeys(targets)]
        for t in self.threads:
            t.start()

    def argv(self, target: str, there: int, name: str) -> list[str]:
        join = f"agentos join - --yes --no-open --no-push --name {name}"
        # A login shell, because that is where people's PATH is set. Windows has none, so there the second one runs.
        return ["ssh", "-T", "-o", "BatchMode=yes", "-o", "ExitOnForwardFailure=yes", "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=3",
                "-R", f"127.0.0.1:{there}:127.0.0.1:{self.port}", target, f'sh -lc "{join}" || {join}']

    def _keep(self, target: str) -> None:
        if not valid(target):
            return self.say(f"{target!r} isn't a computer's address. It looks like me@desktop")
        if not shutil.which("ssh"):
            return self.say("your other computers can't be reached, because ssh isn't installed here")
        name = re.sub(r"[^\w.-]", "", target.split("@")[-1])[:40] or "computer"
        person, pause = self.person(name), 5
        while not self.over.is_set():
            there, began, said = random.randint(20_000, 60_000), time.time(), []
            try:
                p = subprocess.Popen(system.resolve(self.argv(target, there, name)), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8", errors="replace", **system.Group.SPAWN)
            except OSError as e:
                return self.say(f"{target} can't be reached: {e}")
            group = system.Group(p.pid)
            with self.lock:
                self.running[target] = p
            try:
                # Through its input and not on the command line, where others on that computer could read it. It leaves when this closes.
                p.stdin.write(f"http://127.0.0.1:{there}/#{person.token}\n")
                p.stdin.flush()
            except OSError:
                pass
            for line in p.stdout:
                said = [*said[-5:], line.strip()]
                if line.startswith("Connected."):
                    self.say(f"{name} is connected and takes work")
            p.wait()
            group.end()
            self.gone(person)
            if self.over.is_set():
                return
            why = "; ".join(filter(None, said))[-400:]
            if "Host key verification failed" in why:
                return self.say(f"{target} isn't known to this computer yet. Run `ssh {target}` once and accept it")
            if "ermission denied" in why:
                return self.say(f"{target} doesn't let us in. It has to work without a password: set up an SSH key for it")
            if re.search(r"agentos: (command )?not found|agentos.*not recognized", why):
                return self.say(f"AgentOS isn't installed on {target}, or not on its PATH")
            pause = 5 if time.time() - began > 60 else min(pause * 2, 120)
            self.say(f"{name} isn't connected: {why or 'the connection ended'}. Trying again in {pause}s")
            self.over.wait(pause)

    def close(self) -> None:
        self.over.set()
        with self.lock:
            running = [*self.running.values()]
        for p in running:
            try:
                p.stdin.close()  # tells the other side to leave
            except OSError:
                pass
        for p in running:
            try:
                p.wait(5)
            except subprocess.TimeoutExpired:
                p.kill()
