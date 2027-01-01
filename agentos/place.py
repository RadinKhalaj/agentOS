"""Where the product runs: a checkout of its own, in which one version after the other is put in place and served. Nobody's work gets in its way, and nothing
it does ends up in the project.

Either its files are all it takes, or a command serves it. A command only runs once the host has agreed to it: with the plan, in the settings, for the demo,
or in the window.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import time
from pathlib import Path

from . import audit, system
from . import gitops as g
from . import hackathon as H
from .adapters import _screen, secrets
from .front import Front
from .running import Running, guess, site
from .sandbox import Sandbox

SETUP, START = 1200, 90  # seconds
# Nobody who uses the product sees a change in these.
UNSEEN = re.compile(r"(?i)(^|/)(readme|licen[cs]e|changelog|architecture|contributing)(\.\w+)?$|(^|/)(tests?|__tests__|spec|e2e|\.github|\.vscode)/|[._](test|spec)\.\w+$|(^|/)test_\w+\.py$|(^|/)\.git\w+$|(^|/)\.editorconfig$")
# Tools that put changed files into the running page by themselves, and the files they do that with.
HOT = re.compile(r"\b(vite|next|nuxt|astro|react-scripts|webpack|parcel|svelte-kit|ng serve|vue-cli-service)\b")
LOOKS = re.compile(r"(?i)\.(css|scss|sass|less|html?|jsx|tsx|vue|svelte|astro|svg|png|jpe?g|gif|webp|avif|ico|mdx?|txt|woff2?|ttf|mp3|mp4|webm|glb)$")
FILES = {"start": "", "setup": "", "ok": True}


# ---- what starts it ------------------------------------------------------------------------------

def _note(root: Path) -> Path:
    return root / ".agentos" / "product.json"


def known(root: Path) -> dict:
    """What the host has agreed to, and when: {start, setup, t}. "off": they don't want it to run."""
    try:
        d = json.loads(system.read(_note(root)))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def know(root: Path, **new) -> None:
    path = _note(root)
    path.parent.mkdir(exist_ok=True)
    tmp = path.with_suffix(".tmp")
    system.write(tmp, json.dumps({**known(root), **new}, indent=1))
    system.swap_in(tmp, path)


def how(root: Path, project: dict, wt: Path) -> dict:
    """The command that serves what is in this folder, what has to be done before it, and whether the host has agreed to that. No command: its files are all it takes."""
    said, demo = known(root), H.load(root)["start"]
    if project["start"]:
        return {"start": project["start"], "setup": project["setup"], "ok": True}
    if said.get("t"):
        return {"start": str(said.get("start") or ""), "setup": str(said.get("setup") or ""), "ok": True}
    if demo and demo.get("ok") and demo.get("address"):
        return {"start": demo["start"], "setup": demo["setup"], "ok": True}
    if site(wt) is not None:
        return FILES
    if demo and demo.get("address"):
        return {"start": demo["start"], "setup": demo["setup"], "ok": False}
    return {**found, "ok": False} if (found := guess(wt)) else FILES


def agreed(root: Path, plan: dict) -> None:
    """A plan was approved, and with it what starts the product. That counts until someone says something else."""
    if plan.get("start"):
        know(root, start=plan["start"], setup=plan.get("setup", ""), t=time.time())


# ---- a checkout for it ---------------------------------------------------------------------------

class Place:
    def __init__(self, root: Path, wt: Path, notes: Path):
        self.root, self.wt, self.notes = root, wt, notes
        self.run: Running | None = None
        self.says = self.log = ""  # what is being done, and what was printed if it went wrong
        self.blocked, self.passes = "", False  # what had the port that it wants, if that was the reason, and whether that is something of ours

    def put(self, sha: str, more=()) -> list[str] | None:
        """Put this version in the folder, together with `more` files that aren't part of it, such as keys. Returns the files that are different from what
        was there, or None if there was nothing."""
        new = None
        if (self.wt / ".git").exists():
            try:
                new = g.put_at(self.wt, sha)
            except g.GitError:  # something is wrong with the folder, so it gets a new one
                pass
        if new is None:
            g.remove_worktree(self.root, self.wt)
            g.add_copy(self.root, self.wt, sha)
        tracked = set(g.out(self.wt, "ls-files").splitlines())
        for name in more:
            if name not in tracked and (self.root / name).is_file():
                (self.wt / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(self.root / name, self.wt / name)
        return new

    def gone(self) -> None:
        """Nobody needs it any more."""
        g.remove_worktree(self.root, self.wt)
        self.wt.with_suffix(".setup").unlink(missing_ok=True)

    def tools(self, start: str) -> str:
        """The command, with the scripts of the project that it runs."""
        try:
            scripts = json.loads(system.read(self.wt / "package.json")).get("scripts") or {}
        except (OSError, ValueError, AttributeError):
            scripts = {}
        return " ".join([start, *(str(x) for k, x in scripts.items() if re.search(rf"\b{re.escape(k)}\b", start))])

    async def serve(self, how: dict, front: Front, box: Sandbox, style: bool = False, ready: bool = False, wait: float = START, apart: bool = False) -> str:
        """Have what is in the folder shown. `ready`: it has been set up already. `apart`: the ports in the command belong to another version. Returns why that doesn't work, if it doesn't."""
        self.log, self.blocked, self.passes = "", "", False
        if not how["start"]:
            if (place := site(self.wt)) is None:
                return "There is nothing in it yet that opens in a browser."
            front.show(folder=self.wt / place, style=style)
            return ""
        if box.exe and not box.network:
            return "It can't be opened, because the commands of this project run in containers without a network (sandbox.network in the settings)."
        if how["setup"] and not ready:
            stamp, now = self.wt.with_suffix(".setup"), self._needs(how["setup"], box)
            if not stamp.is_file() or system.read(stamp) != now:
                self.says = f"setting it up: {how['setup']}"
                stamp.unlink(missing_ok=True)
                ok, tail = await box.run(how["setup"], self.wt, SETUP)
                if not ok:
                    self.log = self._clean(tail)
                    return f"`{how['setup']}` doesn't work"
                system.write(stamp, now)
        self.says = f"starting it: {how['start']}"
        self.run = run = Running(how["start"], self.wt, box, self.notes, apart)
        if await run.start(wait):
            front.show(to=run.at, its=run.address, near=run.near)
            return ""
        over, self.log, port, (self.blocked, self.passes) = run.over, run.said(), run.port, run.blocked()
        await self.stop()
        if self.blocked:
            return f"`{how['start']}` can't start, because {self.blocked}"
        return f"`{how['start']}` ends right away" if over else f"`{how['start']}` runs, but nothing answers at the port it was given ({port}, in $PORT)"

    async def stop(self) -> None:
        if self.run:
            run, self.run = self.run, None
            await run.stop()

    def _needs(self, setup: str, box: Sandbox) -> str:
        """Changes when it has to be set up again."""
        h = hashlib.sha256(f"{setup}\0{box.image if box.exe else ''}".encode())
        for f in sorted(x for x in g.out(self.wt, "ls-files").splitlines() if audit.manifest(x)):
            h.update(f.encode() + b"\0" + (self.wt / f).read_bytes() if (self.wt / f).is_file() else b"")
        return h.hexdigest()

    def _clean(self, tail: str) -> str:
        text = _screen(tail)
        for s in secrets(self.wt, {}):
            text = text.replace(s, "[hidden]")
        return text
