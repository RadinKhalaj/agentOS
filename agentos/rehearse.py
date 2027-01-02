"""Going through the demo before the day: the project as it is committed is set up in a folder of its own, started and opened, and you see what a
judge would see. No model is needed for that, and everything is stopped and removed afterwards. Or it keeps running, open to anyone with the link.

It runs on this computer and not in a container, because that is where the demo will be. So the commands are shown first, and only the host agrees to them.
"""
from __future__ import annotations

import asyncio
import contextlib
import re
import shutil
import socket
import ssl
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from . import gitops as g
from . import hackathon as H
from . import pulls, running, system
from .adapters import _screen, _spawn, run_shell, secrets
from .coach import Trouble, newest
from .config import Config
from .eyes import small
from .health import BAD, GOOD, UNKNOWN, WARN, item
from .orchestrator import new_run_id
from .share import Tunnel
from .viewer import HOME, LATE, PHONE, WHY, NoPicture, Viewer

SETUP, WAIT, PLAY = 1200, 120, 180  # seconds for setting it up, until it answers, and for something that just runs
STRAY = 8  # seconds before we believe an address it prints that isn't the one we were told
SLOW = 5
UNNAMED = re.compile(r"(?i)^(vite( app)?( ?\+ ?\w+)*|react app|create next app|webpack app|parcel sandbox|new tab|document|untitled.*|svelte app|nuxt|astro|my app|)$")
SAFE = "refs/agentos/safe"  # keeps the last version that went well, so that git doesn't tidy it away
EXAMPLE = re.compile(r"(?i)(^|/)(\.?env[._-]?(example|sample|template|dist)|(example|sample)\.env)$")


class Halt(Exception):
    """There is no point in going on. The last step says why."""


def answers(url: str, wait: float = 1) -> bool:
    """Does anything listen there?"""
    at = urlsplit(url)
    try:
        socket.create_connection((at.hostname, at.port or (443 if at.scheme == "https" else 80)), wait).close()
        return True
    except OSError:
        return False


def get(url: str, wait: float = 60) -> tuple[int, str]:
    """(HTTP status, the page) of something on this computer, so past any proxy and with whatever certificate it has."""
    free = ssl.create_default_context()
    free.check_hostname, free.verify_mode = False, ssl.CERT_NONE
    door = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=free))
    try:
        with door.open(url, timeout=wait) as r:
            return r.status, r.read(2_000_000).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        with e:
            return e.code, ""
    except (OSError, ValueError):
        return 0, ""


class Stage:
    """The project, set up and running in a folder that is thrown away."""

    def __init__(self, root: Path, cfg: Config, how: dict, steps: list, say, sha: str = "", lasts: bool = False):
        self.root, self.cfg, self.how, self.steps, self.say, self.lasts, self.port = root, cfg, how, steps, say, lasts, 0
        self.url, self.out, self.job, self.hide = "", [], None, []
        self.sha = sha or newest(root)[0]
        self.wt = g.worktree_home(root, f"rehearsal-{self.sha[:8]}-{time.time_ns()}") / "main"

    def step(self, kind: str, title: str, state: str, says: str, detail: str = "", fix: str = "", since: float | None = None) -> None:
        for s in self.hide:
            detail, fix, says = (x.replace(s, "[hidden]") for x in (detail, fix, says))
        self.steps.append({**item(kind, title, state, says, detail, fix), "seconds": round(time.time() - since, 1) if since else None})

    async def build(self) -> None:
        self.say("taking a fresh copy")
        await system.whole(g.add_copy, self.root, self.wt, self.sha)
        if not g.out(self.wt, "ls-files"):
            raise Trouble("there is nothing to start yet. Build something first")
        lent = [n for n in self.cfg.project["copy"] if (self.root / n).is_file() and not (self.wt / n).exists()]
        g.copy_files(self.root, self.wt, lent)
        self.hide = secrets(self.wt, {})
        if lent:
            names, there = ", ".join(lent), any(EXAMPLE.search(f) for f in g.out(self.wt, "ls-files").splitlines())
            self.step("lent", "Keys and settings", GOOD if there else WARN, f"it got your {names}, which {'is' if len(lent) == 1 else 'are'} not in the repository" + ("" if there else ". Whoever clones it has to guess what belongs in there"), "",
                      "" if there else "Add a .env.example with every variable the project reads, without real values, and say in the README where to get them. If one is missing, the project should start anyway and say what doesn't work without it.")
        if setup := self.how["setup"]:
            self.say(f"setting it up: {setup}")
            began = time.time()
            ok, tail = await run_shell(setup, self.wt, SETUP)
            self.step("setup", "Set it up", GOOD if ok else BAD, f"`{setup}` {'works' if ok else 'fails'} in a fresh copy", "" if ok else tail, "" if ok else f"`{setup}` fails in a fresh clone of this project. Make it work.\n\n{tail[-1500:]}", began)
            if not ok:
                raise Halt
        await (self.serve() if self.how["address"] else self.play())

    async def play(self) -> None:
        """Something that isn't a server shows what it does and ends."""
        cmd, began = self.how["start"], time.time()
        self.say(f"starting it: {cmd}")
        ok, tail = await run_shell(cmd, self.wt, PLAY)
        late = "[timed out after" in tail[-60:]
        self.step("start", "Start it", GOOD if ok else BAD, f"`{cmd}` " + ("runs through" if ok else f"was still running after {PLAY // 60} minutes. If it serves something, say at which address" if late else "fails"), _screen(tail),
                  "" if ok or late else f"`{cmd}` is how this project is shown in the demo, and it fails in a fresh clone. Make it work.\n\n{tail[-1500:]}", began)
        if not ok:
            raise Halt

    def printed(self) -> list[str]:
        """Addresses on this computer that it says it has."""
        return [f"{m[1]}://localhost:{m[2]}" for m in re.finditer(r"(https?)://(?:localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1?\]):(\d+)", _screen("\n".join(self.out)))]

    async def serve(self) -> None:
        cmd, url = self.how["start"], self.how["address"]
        port, until = urlsplit(url).port or (443 if url.startswith("https:") else 80), time.time() + running.ROOM
        if not running.need(port, self.lasts):
            self.step("start", "Start it", BAD, f"the demo is already running at {url}, because it's online or being shown. Stop that first")
            raise Halt
        self.port = port
        while (there := await asyncio.to_thread(answers, url)) and running.ours(port) and time.time() < until:
            self.say("the product in the window makes room for it")
            await asyncio.sleep(0.2)
        if there and await asyncio.to_thread(answers, url):
            self.step("start", "Start it", BAD, f"something else is already running at {url}. Stop that and try again. If it's the product in AgentOS's window, start this there, and it makes room by itself")
            raise Halt
        self.say(f"starting it: {cmd}")

        def keep(line: str) -> None:
            self.out.append(line)
            del self.out[:-200]
        began = time.time()
        self.job = asyncio.create_task(_spawn([*system.shell(), f"( {cmd}\n) 2>&1"], self.wt, None, keep, 30 * 86400))
        while not self.job.done() and time.time() - began < WAIT and not self.url:
            for where in [url, *(self.printed() if time.time() - began > STRAY else ())]:
                if await asyncio.to_thread(answers, where) and (await asyncio.to_thread(get, where))[0]:
                    self.url = where
                    break
            else:
                await asyncio.sleep(0.2)
        said = _screen("\n".join(self.out))
        if self.url and not self.job.done():
            self.step("start", "Start it", GOOD, f"`{cmd}` answers at {self.url}" + (f", not at {url}" if self.url != url else ""), "", "", began)
            return
        self.url, over = "", self.job.done()
        self.step("start", "Start it", BAD, f"`{cmd}` " + ("ends right away" if over else f"runs, but nothing answers at {url}"), said,
                  f"`{cmd}` is how this project is started for the demo. In a fresh clone it " + ("ends right away" if over else f"runs, but after {WAIT} seconds nothing answers at {url}") + f". Find out why and fix it.\n\n{said[-1500:]}", began)
        raise Halt

    async def clear(self) -> None:
        if self.job:
            self.job.cancel()
            await asyncio.gather(self.job, return_exceptions=True)
        if self.port:
            running.unneed(self.port)
        await asyncio.to_thread(self._remove)

    def _remove(self) -> None:
        g.remove_worktree(self.root, self.wt)
        shutil.rmtree(self.wt.parent, ignore_errors=True)


@contextlib.asynccontextmanager
async def stage(root: Path, cfg: Config, how: dict, steps: list, say, sha: str = "", lasts: bool = False):
    if cfg.sandbox["containers"] == "always":
        raise Trouble("this project's commands may only run in containers (sandbox.containers = \"always\"), and this would run them directly on this computer, like in the demo")
    st = Stage(root, cfg, how, steps, say, sha, lasts)
    try:
        await st.build()
        yield st
    finally:
        await asyncio.shield(st.clear())


# ---- the rehearsal -------------------------------------------------------------------------------

def _seen(path: str, r: dict, first: bool) -> tuple[str, str, str, str]:
    """(state, what to say, details, what to ask an agent for) about a page someone looked at."""
    errors = "\n".join(r["errors"][:8])
    fix = f"In the demo, {path} is opened in a browser. "
    if r["why"]:
        return BAD, f"can't be opened: {WHY.get(r['why'], r['why'])}", errors, f"{fix}That doesn't work: {WHY.get(r['why'], r['why'])} ({r['why']}). Find the cause and fix it.\n\n{errors}"
    if r["status"] >= 400:
        return BAD, f"answers with HTTP {r['status']}", errors, f"{fix}It answers with HTTP {r['status']}. Find the cause and fix it.\n\n{errors}"
    if r["blank"]:
        return BAD, "stays empty", errors, f"{fix}Nothing is to be seen on it. Find the cause and fix it.\n\n{errors}"
    if r["errors"]:
        return WARN, f"shows something, with {len(r['errors'])} error{'s' * (len(r['errors']) != 1)}", errors, f"{fix}It shows something, but there are errors. Find the cause and fix it.\n\n{errors}"
    if r["seconds"] > SLOW:
        return WARN, f"takes {r['seconds']:.0f} seconds to open", "", f"{fix}It takes {r['seconds']:.0f} seconds until it shows. Make it quick, or show at once that something is happening."
    if first and UNNAMED.match(r["title"].strip()):
        return WARN, f"the browser's tab says {r['title'].strip()!r}" if r["title"].strip() else "the browser's tab has no title", "", "Give the page a real title and an icon of its own. The browser's tab still shows the ones it came with."
    return GOOD, f"opens as {r['title']!r}" if r["title"] else "opens", "", ""


async def visit(st: Stage, folder: Path, shots: list) -> None:
    """Open the pages of the demo, the first one also on a phone and without internet."""
    from .app import browser
    pages = st.how["pages"] or [{"path": "/", "shows": "the first page"}]
    full = lambda p: urljoin(st.url + "/", p["path"].lstrip("/"))
    exe = browser()
    if not exe:
        for p in pages:
            began, (status, text) = time.time(), await asyncio.to_thread(get, full(p))
            ok = 0 < status < 400
            st.step("page", f"Open {p['path']}", GOOD if ok else BAD, "answers" if ok else f"answers with HTTP {status}" if status else "doesn't answer", "", "" if ok else f"In the demo, {p['path']} is opened, and it answers with HTTP {status}. Fix it.", began)
        st.step("pictures", "Pictures", UNKNOWN, "there is no Chrome or Edge here, so nobody looked at the pages")
        return
    viewer = Viewer(exe, *(["--ignore-certificate-errors"] if st.url.startswith("https:") else []))

    async def look(name: str, page: dict, title: str, **kw) -> dict:
        r = await asyncio.to_thread(viewer.look, full(page), **kw)
        if r["why"] == LATE and (await asyncio.to_thread(get, full(page), 15))[0]:
            raise NoPicture("the browser doesn't answer")  # because the project does
        if png := r.pop("png"):
            folder.mkdir(parents=True, exist_ok=True)
            (folder / f"{name}.png").write_bytes(png)
            shots.append({"file": f"{name}.png", "shows": title, "phone": name == "phone"})
        return r
    try:
        await asyncio.to_thread(viewer.start)
        outside: list[str] = []
        for n, p in enumerate(pages, 1):
            st.say(f"opening {p['path']}")
            r = await look(str(n), p, f"{p['path']}: {p['shows']}" if p["shows"] else p["path"])
            state, says, detail, fix = _seen(p["path"], r, n == 1)
            st.step("page", f"Open {p['path']}", state, says, detail, fix)
            st.steps[-1]["seconds"] = r["seconds"]
            outside += [h for h in r["hosts"] if h not in outside]
            if n == 1:
                here = r
        if here["blank"] or here["status"] >= 400:
            return  # it isn't any better on a phone
        st.say("looking at it on a phone")
        r = await look("phone", pages[0], "On a phone", size=PHONE)
        why = f"can't be opened: {WHY.get(r['why'], r['why'])}" if r["why"] else "stays empty" if r["blank"] else small(r)
        st.step("phone", "On a phone", WARN if why else GOOD, why or "fits", "" if not why else "Judges often open the link on their phone.", why and f"Opened on a phone (390 pixels wide), {pages[0]['path']} {why}. Make it work there.")
        if outside:
            st.say("trying it without internet")
            names = ", ".join(outside[:6])
            r = await look("alone", pages[0], "Without internet", alone=True)
            new = [e for e in r["errors"] if e not in here["errors"]]
            why = "can't be opened" if r["why"] else "stays empty" if r["blank"] else f"opens with {len(new)} error{'s' * (len(new) != 1)}" if new else ""
            st.step("alone", "Without internet", WARN, f"the first page {why or 'still opens. Compare the pictures'}. It gets things from {names}", "\n".join(new[:8]),
                    f"The network at the event may fail. {f'Without internet the first page {why}, because' if why else 'The first page still opens then, but'} the pages load things from {names}. Keep what they need in the project itself "
                    "(fonts, styles, scripts, pictures), and give what has to come from outside a way to go on without it, such as answers kept from before.\n\n" + "\n".join(new[:8]))
        else:
            st.step("alone", "Without internet", GOOD, "the pages get nothing from the internet by themselves", "What the server behind them asks for isn't covered by this.")
    except NoPicture as e:
        st.step("pictures", "Pictures", UNKNOWN, f"there are no more: {e}")
    finally:
        viewer.close()


async def rehearse(root: Path, cfg: Config, how: dict, say) -> dict:
    """What you'll do on the day, once. The result is kept with the pictures."""
    began, rid, steps, shots = time.time(), new_run_id(), [], []
    folder, ready, sha, moved = root / ".agentos" / "rehearsals" / rid, None, "", ""
    try:
        async with stage(root, cfg, how, steps, say) as st:
            sha, ready, moved = st.sha, round(time.time() - began), st.url if st.url != how["address"] else ""
            if st.url:
                await visit(st, folder, shots)
                if st.job.done():
                    st.step("alive", "Keep it running", BAD, "it stopped while it was being looked at", _screen("\n".join(st.out)), f"`{how['start']}` stops by itself once its pages are opened. Find out why and fix it.\n\n{_screen(chr(10).join(st.out))[-1500:]}")
    except Halt:
        sha = newest(root)[0]
    done = {"id": rid, "t": time.time(), "sha": sha, "ok": not any(s["state"] == BAD for s in steps), "ready": ready, "steps": steps, "shots": shots}
    if moved:
        H.update(root, start={**how, "address": moved})
    if done["ok"] and sha:  # the version to show, whatever happens to the project after this
        g.git(root, "update-ref", SAFE, sha, check=False)
        H.update(root, safe={"sha": sha, "t": done["t"], "id": rid, "how": {**how, **({"address": moved} if moved else {})}})
    d = H.update(root, rehearsed=done)
    kept = {r.get("id") for r in d["rehearsed"]} | {(d["deck"] or {}).get("run")}
    for old in (root / ".agentos" / "rehearsals").glob("*"):  # pictures of those that are no longer listed
        if old.is_dir() and old.name not in kept:
            shutil.rmtree(old, ignore_errors=True)
    return done


def todo(entry: dict) -> str:
    """What to ask the team for, to put right what went wrong."""
    wrong = [s for s in entry["steps"] if s["fix"] and s["state"] in (BAD, WARN)]
    parts = "\n\n".join(f"## {s['title']}: {s['says']}\n{s['fix']}" for s in sorted(wrong, key=lambda s: s["state"] != BAD))
    return ("We rehearsed the demo from a fresh copy of the project. Put right what went wrong, with small changes, and keep everything else as it is:\n\n" + parts) if parts else ""


# ---- open to everyone ----------------------------------------------------------------------------

async def show(root: Path, cfg: Config, how: dict, say, up, sha: str = "") -> None:
    """Keep it running on this computer, for the demo, until this is cancelled. It's in a folder of its own, so nobody's work on the project gets in the way."""
    steps: list[dict] = []
    try:
        async with stage(root, cfg, how, steps, say, sha, lasts=True) as st:
            if not st.url:
                raise Trouble("there is nothing to open: this project doesn't serve any pages")
            up(st.url)
            await asyncio.wait([st.job])
            raise Trouble("it stopped by itself:\n" + _screen("\n".join(st.out))[-1500:])
    except Halt:
        raise Trouble(f"{steps[-1]['title']}: {steps[-1]['says']}\n{steps[-1]['detail'][-1500:]}".strip()) from None


async def online(root: Path, cfg: Config, how: dict, say, up, sha: str = "") -> None:
    """Keep it running on this computer, at an address anyone can open, until this is cancelled. `up` gets the address."""
    steps: list[dict] = []
    try:
        async with stage(root, cfg, how, steps, say, sha, lasts=True) as st:
            if not st.url:
                raise Trouble("there is nothing to open: this project doesn't serve any pages")
            at, tunnel = urlsplit(st.url), Tunnel()
            say("opening an address on the internet")
            try:
                # Many dev servers only answer to the name they know themselves by, and only at the newer or the older kind of address behind it.
                address = await asyncio.to_thread(tunnel._open_tunnel, st.url, "--http-host-header", at.netloc, *(["--no-tls-verify"] if at.scheme == "https" else []))
                say("Cloudflare is making the address known. That takes seconds, or when it's busy 2 to 20 minutes")
                ends = [st.job, asyncio.create_task(asyncio.to_thread(tunnel.tunnel.wait))]
                known = asyncio.create_task(asyncio.to_thread(tunnel._until_it_opens, address, tunnel.tunnel))
                await asyncio.wait([*ends, known], return_when=asyncio.FIRST_COMPLETED)
                if known.done() and known.result():
                    up(address)
                    await asyncio.wait(ends, return_when=asyncio.FIRST_COMPLETED)
                raise Trouble("it stopped by itself:\n" + _screen("\n".join(st.out))[-1500:] if st.job.done() else
                              "the connection to Cloudflare has ended by itself, and the address is gone with it. Put it online again for a new one")
            except OSError as e:
                raise Trouble(str(e)) from None
            finally:
                tunnel.over = True
                tunnel._end_tunnel()
    except Halt:
        raise Trouble(f"{steps[-1]['title']}: {steps[-1]['says']}\n{steps[-1]['detail'][-1500:]}".strip()) from None


# ---- handing it in -------------------------------------------------------------------------------

def public(repo: str) -> bool | None:
    """Can anyone see it on GitHub? None if that can't be found out."""
    try:
        with urllib.request.urlopen(urllib.request.Request(f"https://github.com/{repo}", method="HEAD", headers={"User-Agent": "agentos"}), timeout=8) as r:
            return r.status == 200
    except urllib.error.HTTPError as e:
        with e:
            return False if e.code == 404 else None
    except (OSError, ValueError):
        return None


def checklist(root: Path, look=public) -> list[dict]:
    """What can be checked before it's handed in, without a model. `look` finds out whether everyone can see a repository."""
    d, out = H.load(root), []
    git = lambda *a: g.git(root, *a, check=False).stdout.strip()
    head, files = git("rev-parse", "HEAD"), git("ls-files").splitlines()
    loose = [x for x in g.git(root, "status", "--porcelain", check=False).stdout.splitlines() if not x[3:].startswith(".agentos")]
    out.append(item("commit", "Everything is committed", WARN if loose else GOOD, f"{len(loose)} file{'s' * (len(loose) != 1)} {'is' if len(loose) == 1 else 'are'} not" if loose else "yes", "\n".join(loose[:20])))
    try:
        repo = pulls.where(root)
    except pulls.PullError:
        repo = ""
    branch = g.branch_name(root)
    if git("remote"):
        there = git("rev-parse", "-q", "--verify", f"refs/remotes/{git('config', f'branch.{branch}.remote') or 'origin'}/{branch}")
        ahead = git("rev-list", "--count", f"{there}..HEAD") if there else ""
        out.append(item("push", "Everything is pushed", GOOD if ahead == "0" else WARN, "yes" if ahead == "0" else f"{ahead} commit{'s' * (ahead != '1')} {'is' if ahead == '1' else 'are'} only on this computer. Run git push" if ahead else f"{branch} was never pushed. Run git push -u origin {branch}"))
    else:
        out.append(item("push", "Everything is pushed", WARN, "this project has no remote repository yet"))
    if repo:
        seen = look(repo)
        out.append(item("public", "The repository is public", GOOD if seen else UNKNOWN if seen is None else WARN, "yes" if seen else "GitHub couldn't be asked" if seen is None else f"github.com/{repo} is private, so judges can't see it"))
    readme = next((f for f in files if re.fullmatch(r"(?i)readme(\.\w+)?", f)), "")
    text, start = " ".join(system.read(root / readme).split()) if readme and (root / readme).is_file() else "", d["start"] and d["start"].get("start")
    says = not start or any(" ".join(p.split()) in text for p in re.split(r"&&|;|\|\|", start) if len(p.split()) > 1)
    out.append(item("readme", "The README says how to start it", GOOD if text and says else WARN, "yes" if text and says else "there is no README" if not text else f"it doesn't mention `{start}`", "",
                    "" if text and says else "Bring the README up to date for judges: in one sentence what this is, a picture of it, how to start it in a fresh clone" + (f" (`{start}`)" if start else "") + ", and what is special about how it's built. Check every command in it."))
    licensed = any(re.fullmatch(r"(?i)(licen[cs]e|copying)(\.\w+)?", f) for f in files)
    out.append(item("license", "It has a license", GOOD if licensed else UNKNOWN, "yes" if licensed else "no. Some events ask for one"))
    last = d["rehearsed"][-1] if d["rehearsed"] else None
    fresh = last and last.get("sha") == head
    out.append(item("rehearsal", "The demo was rehearsed", GOOD if fresh and last["ok"] else BAD if fresh else WARN, "yes, with what is committed now" if fresh and last["ok"] else "it went wrong" if fresh else "not since the last change" if last else "not yet"))
    kit = d["kit"]
    out.append(item("kit", "The text and the pitch are written", GOOD if kit else WARN, "yes" if kit else "not yet"))
    film, video = d["film"], any("video" in x.lower() for x in d["event"]["submit"])
    out.append(item("film", "There is a video of the demo", GOOD if film and film.get("sha") == head else WARN if video or film else UNKNOWN, ("yes" if film.get("sha") == head else "the project has changed since it was recorded") if film else "not yet, and they ask for one" if video else "no. It helps if the demo fails"))
    if d["fit"] and (wrong := [x["what"] for x in d["fit"]["demands"] if x["state"] == "broken"]):
        out.append(item("rules", "It keeps to the rules", BAD if d["fit"].get("sha") == head else WARN, "not when it was last looked at: " + ", ".join(wrong)))
    return out
