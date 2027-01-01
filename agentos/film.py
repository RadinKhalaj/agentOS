"""A video of the demo: the project runs in a browser nobody sees, someone clicks and types in it while the pitch goes on, and the words are shown below.

The browser that shows the project also makes the video out of the pictures, so there is nothing to install. What comes out is a WebM file, which every browser
and every place for videos takes. It has no sound: whoever wants can speak over it in the window.
"""
from __future__ import annotations

import asyncio
import base64
import http.server
import json
import re
import secrets
import shutil
import struct
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from . import coach, rehearse, slides
from . import hackathon as H
from .coach import Trouble
from .config import Config
from .orchestrator import new_run_id
from .prompts import VIDEO
from .viewer import HOME, NoPicture, Viewer

STRIP = 80  # pixels at the bottom for the words
FPS = 15
CARD = 2.5  # seconds for the title before it, and for the end
FIND = 5  # seconds until something has to be there
PAGE = Path(__file__).with_name("film.html")
KEYS = {"Enter": 13, "Tab": 9, "Escape": 27, "ArrowUp": 38, "ArrowDown": 40, "ArrowLeft": 37, "ArrowRight": 39, "Space": 32, "Backspace": 8}

# In every page that is opened: a pointer people can follow, and a way to find what is meant. Links stay in the same tab, because only that is recorded.
HELPER = r"""(() => {
  if (window !== top || window.__film) return
  const box = document.createElement("div"), dot = document.createElement("div"); let x = innerWidth * .6, y = innerHeight * .6; const was = /^film:(\d+),(\d+)$/.exec(window.name); if (was) [x, y] = [+was[1], +was[2]]
  box.style.cssText = "position:fixed;inset:0;pointer-events:none;z-index:2147483647"; dot.style.cssText = "position:absolute;left:0;top:0;width:26px;height:26px;margin:-13px;border-radius:50%;background:rgba(255,176,32,.45);border:3px solid #ff9d00;box-shadow:0 1px 6px rgba(0,0,0,.35);transition:transform .5s cubic-bezier(.3,0,.2,1)"
  box.attachShadow({ mode: "closed" }).append(dot)
  const put = (s = 1) => { if (!box.isConnected) document.documentElement.append(box); dot.style.transform = `translate(${x}px,${y}px) scale(${s})` }
  const seen = e => { const r = e.getBoundingClientRect(), c = getComputedStyle(e); return r.width > 1 && r.height > 1 && c.visibility !== "hidden" && c.display !== "none" }
  const words = e => [e.innerText, e.getAttribute("aria-label"), e.placeholder, e.title, e.name, /^(submit|button|reset)$/.test(e.type) ? e.value : ""].map(t => (t || "").replace(/\s+/g, " ").trim().toLowerCase()).filter(Boolean)
  const find = on => {
    let e = null; try { e = [...document.querySelectorAll(on)].find(seen) } catch { }
    if (e) return e
    const want = on.replace(/\s+/g, " ").trim().toLowerCase(), all = [...document.querySelectorAll("button, a, input, textarea, select, label, summary, [role], [onclick], [tabindex]"), ...document.querySelectorAll("h1, h2, h3, h4, li, td, th, p, span, div")].filter(seen)
    if (!want) return null
    e = all.find(e => words(e).includes(want)) || all.filter(e => words(e).some(t => t.includes(want) && t.length < want.length + 60)).sort((a, b) => a.innerText?.length - b.innerText?.length)[0]
    return e?.tagName === "LABEL" && e.control || e || null
  }
  window.__film = {
    at(on) { const e = find(on); if (!e) return null; e.scrollIntoView({ block: "nearest", behavior: "instant" }); const r = e.getBoundingClientRect(); return { x: Math.min(Math.max(r.left + r.width / 2, 2), innerWidth - 2), y: Math.min(Math.max(r.top + r.height / 2, 2), innerHeight - 2), tag: e.tagName, type: e.type || "" } },
    move(a, b) { x = a; y = b; if (!window.name || window.name.startsWith("film:")) window.name = `film:${Math.round(a)},${Math.round(b)}`; put() }, press() { put(.6); setTimeout(put, 180) },
    fill(on, text) {
      const e = find(on), was = e.value
      if (e.tagName === "SELECT") { const o = [...e.options].find(o => o.text.trim().toLowerCase() === text.trim().toLowerCase() || o.value === text) || [...e.options].find(o => o.text.toLowerCase().includes(text.trim().toLowerCase())); if (!o) return false; e.value = o.value }
      else Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(e, text)
      e.dispatchEvent(new Event("input", { bubbles: true })); e.dispatchEvent(new Event("change", { bubbles: true })); return e.value !== was || e.value === text
    },
    scroll(to) { if (to === "top") scrollTo({ top: 0, behavior: "smooth" }); else if (to === "bottom") scrollTo({ top: document.documentElement.scrollHeight, behavior: "smooth" }); else if (to === "down" || !to) scrollBy({ top: innerHeight * .7, behavior: "smooth" }); else { const e = find(to); if (!e) return false; e.scrollIntoView({ block: "center", behavior: "smooth" }) } return true }
  }
  addEventListener("click", e => { const a = e.target.closest?.("a[target], form[target]"); if (a) a.removeAttribute("target") }, true)
  if (document.documentElement) put(); addEventListener("DOMContentLoaded", () => put())
})()"""


class Actor:
    """Someone who uses the project the way the scenes say. Whatever can't be done goes to `missed`, and the video goes on."""

    def __init__(self, viewer: Viewer, base: str, folder: Path):
        self.viewer, self.base, self.folder = viewer, base, folder
        self.frames: list[tuple[float, int]] = []
        self.missed: list[str] = []

    def frame(self, data: str) -> None:
        now, n = time.time(), len(self.frames)
        if n and now - self.frames[-1][0] < 0.9 / FPS:  # more than anyone will see: the newest one counts
            now, n = self.frames.pop()
        (self.folder / f"{n}.jpg").write_bytes(base64.b64decode(data))
        self.frames.append((now, n))

    def rest(self, seconds: float) -> None:
        self.viewer._until(lambda: False, max(seconds, 0))

    def js(self, call: str, *args):
        got = self.viewer.ask("Runtime.evaluate", expression=f"{HELPER}; window.__film.{call}({', '.join(json.dumps(a) for a in args)})", returnByValue=True)
        return None if got.get("exceptionDetails") else got.get("result", {}).get("value")

    def open(self, path: str) -> bool:
        url, seen = urljoin(self.base + "/", path.lstrip("/")), self.viewer
        if urlsplit(url).netloc != urlsplit(self.base).netloc:
            return False
        seen.seen = seen._nothing()
        if seen.ask("Page.navigate", 60, url=url).get("errorText"):
            return False
        self.settle()
        return seen.seen["status"] < 400

    def settle(self, wait: float = 6) -> None:
        """Until a page that is being opened is there."""
        seen, still = self.viewer, time.time()

        def finished() -> bool:
            nonlocal still
            if seen.seen["open"] or not seen.seen["loaded"]:
                still = time.time()
            return time.time() - still > 0.3
        seen._until(finished, wait)

    def find(self, on: str) -> dict | None:
        until = time.time() + FIND
        while not (at := self.js("at", on)) and time.time() < until:
            self.rest(0.2)
        return at

    def click(self, at: dict) -> None:
        self.js("move", at["x"], at["y"])
        self.rest(0.55)
        self.js("press")
        mouse = lambda kind, **kw: self.viewer.ask("Input.dispatchMouseEvent", type=kind, x=at["x"], y=at["y"], **kw)
        mouse("mouseMoved")
        mouse("mousePressed", button="left", clickCount=1)
        mouse("mouseReleased", button="left", clickCount=1)
        self.rest(0.25)

    def do(self, act: dict) -> bool:
        do, on, text = act["do"], act["on"], act["text"]
        if do == "open":
            return self.open(on or "/")
        if do == "scroll":
            done = self.js("scroll", on)
            self.rest(0.8)
            return bool(done)
        if do == "press":
            key = {"space": "Space"}.get(on.lower(), on)
            if key not in KEYS:
                return False
            more = {"key": " " if key == "Space" else key, "code": key, "windowsVirtualKeyCode": KEYS[key]}
            self.viewer.ask("Input.dispatchKeyEvent", type="keyDown", **more, **({"text": {"Enter": "\r", "Space": " "}[key]} if key in ("Enter", "Space") else {}))
            self.viewer.ask("Input.dispatchKeyEvent", type="keyUp", **more)
            return True
        if do in ("click", "type"):
            if not (at := self.find(on)):
                return False
            special = do == "type" and (at["tag"] == "SELECT" or at["type"] in ("date", "time", "datetime-local", "month", "week", "range", "color"))
            if special:
                self.js("move", at["x"], at["y"])
                self.rest(0.55)
                return bool(self.js("fill", on, text))
            self.click(at)
            for part in re.findall(r".{1,2}", text, re.S) if do == "type" else ():
                self.viewer.ask("Input.insertText", text=part)
                self.rest(min(0.09, 4 / max(len(text) / 2, 1)))
        return True

    def play(self, scenes: list[list[dict]], long: list[float], say) -> list[float]:
        """When each scene ended. They last at least as long as what is said in them."""
        view = self.viewer
        view.ask("Emulation.setDeviceMetricsOverride", width=VIDEO[0], height=VIDEO[1] - STRIP, deviceScaleFactor=1, mobile=False)
        view.ask("Page.addScriptToEvaluateOnNewDocument", source=HELPER)
        first = scenes[0][0]["on"] if scenes and scenes[0] and scenes[0][0]["do"] == "open" else "/"
        there = self.open(first)
        if not there and first != "/":
            self.missed.append(f"Part 1: couldn't open {first!r}")
            there = self.open("/")
        if not there:
            raise Trouble("the first page can't be opened. Rehearse the demo first, to see why")
        view.frame = self.frame
        view.ask("Page.startScreencast", format="jpeg", quality=88, maxWidth=VIDEO[0], maxHeight=VIDEO[1], everyNthFrame=1)
        self.frame(view.ask("Page.captureScreenshot", format="jpeg", quality=88)["data"])
        began, ends = self.frames[0][0], []
        until = began
        for n, (acts, seconds) in enumerate(zip(scenes, long), 1):
            say(f"recording part {n} of {len(scenes)}")
            start = max(until, time.time())
            until = start + seconds
            gap = max(seconds - 1.5, 0) / max(len(acts), 1)
            for i, act in enumerate(acts):
                self.rest(start + min(0.7, seconds / 4) + i * gap - time.time())
                if n == 1 and not i and act["do"] == "open":
                    continue  # it's open already
                if not self.do(act):
                    self.missed.append(f"Part {n}: couldn't {act['do']} {act['on']!r}")
                elif (host := self.js_host()) not in HOME:
                    self.missed.append(f"Part {n}: {act['do']} {act['on']!r} led away from the project, to {host}")
                    self.open("/")
            self.rest(until - time.time())
            until = max(until, time.time())
            ends.append(until - began)
        view.ask("Page.stopScreencast")
        view.frame = None
        return ends

    def js_host(self) -> str:
        return str(self.viewer.ask("Runtime.evaluate", expression="location.hostname", returnByValue=True).get("result", {}).get("value"))


# ---- the words -----------------------------------------------------------------------------------

def pieces(text: str, most: int = 92) -> list[str]:
    """What is said, in pieces of one or two lines: by sentence, and what is still too long by comma, then by word."""
    out: list[str] = []
    for sentence in re.split(r"(?<=[.!?])\s+", " ".join(text.split())):
        now = ""
        parts = [sentence] if len(sentence) <= most else [w for part in re.split(r"(?<=[,:;])\s+", sentence) for w in ([part] if len(part) <= most else part.split())]
        for part in parts:
            if now and len(now) + 1 + len(part) > most:
                out.append(now)
                now = ""
            now = f"{now} {part}".strip()
        if now:
            out.append(now)
    return out


def captions(script: list[dict], ends: list[float]) -> list[list]:
    """[from, to, words], shared out over each part by how long they are to say."""
    out, start = [], 0.0
    for part, end in zip(script, ends):
        rows = pieces(part["say"])
        whole, at = sum(len(r) + 12 for r in rows) or 1, start
        for r in rows:
            to = at + (end - start) * (len(r) + 12) / whole
            out.append([round(at, 2), round(to, 2), r])
            at = to
        start = end
    return out


# ---- the file ------------------------------------------------------------------------------------

def _size(n: int) -> bytes:
    return (0x0100000000000000 | n).to_bytes(8, "big")


def _el(kind: str, data) -> bytes:
    data = data if isinstance(data, bytes) else data.encode() if isinstance(data, str) else data.to_bytes(max(1, (data.bit_length() + 7) // 8), "big")
    return bytes.fromhex(kind) + _size(len(data)) + data


def webm(chunks: list[tuple[int, bool, bytes]], codec: str, size: tuple[int, int], seconds: float) -> bytes:
    """Put encoded pictures, (milliseconds, whether it stands alone, data), into a file. A list of where to start is in front, so one can jump in it."""
    groups: list[list] = []
    for c in chunks:
        if c[1] or not groups or c[0] - groups[-1][0][0] > 30_000:
            groups.append([])
        groups[-1].append(c)
    clusters = [_el("1f43b675", _el("e7", g[0][0]) + b"".join(_el("a3", b"\x81" + (t - g[0][0]).to_bytes(2, "big") + (b"\x80" if key else b"\0") + data) for t, key, data in g)) for g in groups]
    info = _el("1549a966", _el("2ad7b1", 1_000_000) + _el("4489", struct.pack(">d", seconds * 1000)) + _el("4d80", "AgentOS") + _el("5741", "AgentOS"))
    tracks = _el("1654ae6b", _el("ae", _el("d7", 1) + _el("73c5", 1) + _el("83", 1) + _el("9c", b"\0") + _el("86", codec) + _el("e0", _el("b0", size[0]) + _el("ba", size[1]))))
    cues = lambda places: _el("1c53bb6b", b"".join(_el("bb", _el("b3", g[0][0].to_bytes(8, "big")) + _el("b7", _el("f7", 1) + _el("f1", at.to_bytes(8, "big")))) for g, at in zip(groups, places)))
    at, places = len(info) + len(tracks) + len(cues([0] * len(groups))), []
    for c in clusters:
        places.append(at)
        at += len(c)
    head = _el("1a45dfa3", _el("4286", 1) + _el("42f7", 1) + _el("42f2", 4) + _el("42f3", 8) + _el("4282", "webm") + _el("4287", 4) + _el("4285", 2))
    return head + _el("18538067", info + tracks + cues(places) + b"".join(clusters))


def encode(viewer: Viewer, folder: Path, job: dict, say) -> bytes:
    """Have the browser make a video of the pictures. It fetches them from here and sends back what comes out."""
    key, got, state = secrets.token_urlsafe(16), [], {"codec": "", "failed": "", "done": False, "parts": 0}

    # Everything is behind a key, because other pages on this computer could ask too.
    class Desk(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def out(self, code: int, body: bytes = b"", kind: str = "text/plain"):
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == f"/{key}/":
                return self.out(200, PAGE.read_bytes(), "text/html; charset=utf-8")
            if self.path == f"/{key}/job":
                return self.out(200, json.dumps(job).encode(), "application/json")
            if m := re.fullmatch(rf"/{re.escape(key)}/(\d+)\.jpg", self.path):
                return self.out(200, (folder / f"{m[1]}.jpg").read_bytes(), "image/jpeg")
            self.out(404)

        def do_POST(self):
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            what = self.path.removeprefix(f"/{key}/")
            if what == f"video/{state['parts']}":
                state["parts"] += 1
                at = 0
                while at < len(body):
                    long, ms, alone = int.from_bytes(body[at:at + 4], "big"), int.from_bytes(body[at + 4:at + 8], "big"), body[at + 8]
                    got.append((ms, bool(alone), body[at + 9:at + 9 + long]))
                    at += 9 + long
                if got:
                    state["at"] = got[-1][0] / 1000
            elif what in ("codec", "failed", "done"):
                state[what] = body.decode("utf-8", "replace") or True
            elif not what.startswith("video/"):  # a part that we have already is fine: only the answer got lost
                return self.out(404)
            self.out(200)
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Desk)
    httpd.daemon_threads = True
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        viewer.seen = viewer._nothing()
        viewer.ask("Page.navigate", 60, url=f"http://127.0.0.1:{httpd.server_address[1]}/{key}/")
        last, told = time.time(), -1
        while not state["done"] and not state["failed"]:
            viewer._until(lambda: state["done"] or state["failed"], 0.5)
            if len(got) != told:
                told, last = len(got), time.time()
                say(f"making the video, {min(99, round(100 * state.get('at', 0) / job['seconds']))}%")
            if time.time() - last > 90:
                raise NoPicture("the browser takes too long to make the video")
        if state["failed"] or not got:
            raise NoPicture(f"the browser can't make a video: {state['failed'] or 'nothing came out'}")
        return webm(got, state["codec"], VIDEO, job["seconds"])
    finally:
        httpd.shutdown()
        httpd.server_close()


# ---- all of it -----------------------------------------------------------------------------------

def place(root: Path) -> Path:
    return root / ".agentos" / "video"


def lengths(script: list[dict]) -> list[float]:
    """Seconds for each part. The title and the end come out of the time there is, because a video that is too long isn't looked at."""
    whole = sum(p["seconds"] for p in script)
    share = max(whole - 2 * CARD, whole * 0.6) / whole
    return [p["seconds"] * share for p in script]


async def film(root: Path, cfg: Config, how: dict, say, helpers=None, again: bool = False) -> dict:
    """Record it, from the pitch as it is now. `again` also decides anew what to show."""
    from .app import browser
    exe = browser()
    if not exe:
        raise Trouble("this needs Chrome or Edge on this computer, and there is neither")
    d = H.load(root)
    kit, walk, deck = coach._kit(root), d["walk"], d["deck"] or {}
    if not how["address"]:
        raise Trouble("there is nothing to record: this project doesn't serve any pages. Record your screen yourself, and say what the pitch says")
    if again or not walk or walk.get("sha") != coach.newest(root)[0] or walk.get("said") != H.script(kit) or (d["film"] or {}).get("missed"):
        walk = await coach.walk(root, cfg, how, say, helpers=helpers)
    steps: list[dict] = []
    folder = Path(tempfile.mkdtemp(prefix="agentos-video-"))
    viewer = Viewer(exe, *(["--ignore-certificate-errors"] if how["address"].startswith("https:") else []))
    try:
        async with rehearse.stage(root, cfg, how, steps, say) as st:
            actor = Actor(viewer, st.url, folder)
            await asyncio.to_thread(viewer.start)
            ends = await asyncio.to_thread(actor.play, walk["scenes"], lengths(kit["script"]), say)
        colour = slides.colours({"accent": deck.get("accent") or slides.USUAL, "look": "dark"})
        began, whole = actor.frames[0][0], ends[-1] + 2 * CARD
        job = {"fps": FPS, "width": VIDEO[0], "height": VIDEO[1], "strip": STRIP, "card": CARD, "seconds": round(whole, 2), "title": kit["title"], "tagline": kit["tagline"], "accent": colour["accent"],
               "frames": [[round(t - began + CARD, 3), n] for t, n in actor.frames], "words": [[a + CARD, b + CARD, w] for a, b, w in captions(kit["script"], ends)]}
        data = await asyncio.to_thread(encode, viewer, folder, job, say)
        name = f"{new_run_id()}.webm"
        place(root).mkdir(parents=True, exist_ok=True)
        (place(root) / name).write_bytes(data)
        out = {"t": time.time(), "sha": st.sha, "file": name, "seconds": round(whole), "bytes": len(data), "missed": actor.missed, "said": H.script(kit)}
    except NoPicture as e:
        raise Trouble(str(e)) from None
    except rehearse.Halt:
        raise Trouble(f"{steps[-1]['title']}: {steps[-1]['says']}") from None
    finally:
        await asyncio.shield(asyncio.to_thread(viewer.close))
        shutil.rmtree(folder, ignore_errors=True)
    H.update(root, film=out)
    for old in place(root).glob("*.webm"):
        if old.name != name:
            old.unlink(missing_ok=True)
    return out
