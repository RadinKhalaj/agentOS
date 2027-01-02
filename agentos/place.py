"""Where the product runs: a checkout of its own, in which one version after the other is put in place and served. Nobody's work gets in its way, and nothing
it does ends up in the project.

Either its files are all it takes, or a command serves it. A command only runs once the host has agreed to it: with the plan, in the settings, for the demo,
or in the window.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import time
from concurrent.futures import ThreadPoolExecutor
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


# ---- what npm has installed already --------------------------------------------------------------

PARTS, COMPLETE = "node_modules", ".package-lock.json"  # npm writes the second one into the first when it's done
# Without a lock file, npm would write one from what is there already, and that only fits this computer. Some commands begin with nothing in any case, or don't want what npm has made.
LOCKS, ADDS, ANEW = ("package-lock.json", "npm-shrinkwrap.json"), r"\bnpm\b[^&|;\n]*\s(i|install)\b", r"\bnpm\b[^&|;\n]*\s(ci|clean-install)\b|\b(pnpm|yarn|bun)\b"


def needs(wt: Path, setup: str, box: Sandbox) -> str:
    """Changes when a checkout has to be set up again."""
    h = hashlib.sha256(f"{setup}\0{box.image if box.exe else ''}".encode())
    for f in sorted(x for x in g.out(wt, "ls-files").splitlines() if audit.manifest(x)):
        h.update(f.encode() + b"\0" + (wt / f).read_bytes() if (wt / f).is_file() else b"")
    return h.hexdigest()


def head_start(root: Path, wt: Path, setup: str, box: Sandbox) -> str:
    """To install everything takes npm a while, and the product that runs next to the team has it already. So a new checkout begins with a copy of that, and its setup only adds
    what is different. Nobody works there, so it is as npm has made it. Returns whose it was. Blocks, so it belongs in a thread."""
    if box.exe or not re.search(ADDS, setup) or re.search(ANEW, setup):
        return ""
    mine = [(wt / f).parent / PARTS for f in g.out(wt, "ls-files").splitlines() if Path(f).name in LOCKS]
    if not mine or any(to.exists() for to in mine):
        return ""
    now, have = needs(wt, setup, box), {s: read for s in g.worktree_home(root, "live").glob("*.setup") if s.with_suffix("") != wt and (read := _stamp(s))}
    for stamp in sorted(have, key=lambda s: have[s][0] != now):  # one with exactly the same, or else the product itself
        theirs, made = stamp.with_suffix(""), {}
        if have[stamp][0] != now and theirs.name != "main":
            continue
        try:
            for to in mine:
                at = theirs / to.relative_to(wt)
                if (at / ".prisma").exists():  # made from files of the project, which can be different here
                    raise OSError("it isn't only npm's")
                if (at / COMPLETE).is_file():
                    part = made[to] = wt.parent / f"_parts-{wt.name}-{len(made)}"  # only what is complete gets into the checkout
                    shutil.rmtree(_long(part), ignore_errors=True)
                    _copy(at, part)
            if made and _stamp(stamp) == have[stamp]:  # nothing was installed there meanwhile
                for to, part in made.items():
                    system.swap_in(part, to)
                return theirs.name
        except OSError:  # then everything is installed as usual
            pass
        finally:
            for part in made.values():
                shutil.rmtree(_long(part), ignore_errors=True)
    return ""


def _stamp(path: Path) -> tuple[str, int] | None:
    try:
        return system.read(path), path.stat().st_mtime_ns
    except OSError:
        return None


def _long(path: Path) -> str:
    """Packages lie in packages, and Windows only takes paths of more than 260 characters like this."""
    return f"\\\\?\\{path.absolute()}" if system.WINDOWS else str(path)


def _copy(src: Path, to: Path, hands: int = 4 if system.WINDOWS else 1) -> None:
    """Thousands of small files. Windows lets each of them wait, so there several go at a time. Folders keep their dates, because npm goes by them."""
    top, folders, files = _long(src), [], []

    def walk(a: str, b: str) -> None:
        os.mkdir(b)
        with os.scandir(a) as all_:
            for e in all_:
                here = os.path.join(b, e.name)
                if a == top and e.name.startswith(".") and e.name not in (".bin", COMPLETE):
                    continue  # what tools have put there to be faster the next time
                if e.is_symlink() and not os.path.isabs(leads := os.readlink(e.path)):
                    os.symlink(leads, here)
                elif e.is_symlink() or system.WINDOWS and e.stat(follow_symlinks=False).st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                    raise OSError(f"{e.path} leads into the other checkout")
                elif e.is_dir(follow_symlinks=False):
                    walk(e.path, here)
                else:
                    files.append((e.path, here))
        folders.append((a, b))
    def some(nth: int) -> None:
        for a, b in files[nth::hands]:
            shutil.copy2(a, b)
    walk(top, _long(to))
    with ThreadPoolExecutor(hands) as pool:
        for _ in pool.map(some, range(hands)):
            pass
    for a, b in folders:
        shutil.copystat(a, b)
    done = os.stat(src / COMPLETE)
    os.utime(_long(to), ns=(done.st_atime_ns, done.st_mtime_ns))  # without what came in after npm was done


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
            stamp, now = self.wt.with_suffix(".setup"), needs(self.wt, how["setup"], box)
            if not stamp.is_file() or system.read(stamp) != now:
                self.says = f"setting it up: {how['setup']}"
                stamp.unlink(missing_ok=True)
                await system.whole(head_start, self.root, self.wt, how["setup"], box)
                ok, tail = await box.run(how["setup"], self.wt, SETUP, setup=True)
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

    def _clean(self, tail: str) -> str:
        text = _screen(tail)
        for s in secrets(self.wt, {}):
            text = text.replace(s, "[hidden]")
        return text
