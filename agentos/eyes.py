"""Opening the product in a browser nobody sees, the way a visitor would: does it come up, on a computer and on a phone, and does anything go wrong on it?
The pictures are for you, for the orchestrator before it merges something, and for teammates who can't open the product itself.
"""
from __future__ import annotations

import base64
import json
import re
import shutil
import threading
import time
from pathlib import Path

from . import system
from .viewer import LATE, PHONE, WHY, NoPicture, Viewer, blank

SIZES = {"desk": (1280, 800), "phone": PHONE}
LATER = 6  # seconds a page gets to show something, if it is empty at first
# What is fading in is shown as it will be. What goes round for ever stays as it is.
STILL = "document.getAnimations?.().forEach(a => { try { if (a.effect.getComputedTiming().endTime < 1e5) a.finish() } catch { } })"


class Eyes:
    """One browser for everything that is looked at, started when it's first needed. Blocks while it looks, so it belongs in a thread."""

    def __init__(self, notes: Path | None = None):
        self.viewer: Viewer | None = None
        self.notes = notes  # where to write down that it runs, in case AgentOS crashes
        self.lock = threading.Lock()
        self.used = 0.0
        self.over = False

    def look(self, url: str, size: str = "desk", pointing: bool = False) -> dict:
        """What a visitor sees at this address. With `pointing` also what is where, so that someone can point at the picture."""
        with self.lock:
            for last in (False, True):
                try:
                    return self._look(url, SIZES[size], pointing)
                except NoPicture:
                    self._end()
                    if last or self.over:
                        raise

    def _look(self, url: str, size: tuple[int, int], pointing: bool) -> dict:
        if self.over:
            raise NoPicture("it's over")
        if not self.viewer:
            from .app import browser
            if not (exe := browser()):
                raise NoPicture("there is no Chrome or Edge on this computer")
            self.viewer = Viewer(exe, notes=self.notes)
            self.viewer.start()
        v, self.used = self.viewer, time.time()
        r = v.look(url, size)
        if r["why"] == LATE:
            raise NoPicture(LATE)
        png, until = r.pop("png"), time.time() + LATER
        do = lambda what: v.ask("Runtime.evaluate", expression=what, returnByValue=True).get("result", {}).get("value")
        shot = lambda **how: base64.b64decode(v.ask("Page.captureScreenshot", **how)["data"])
        if r["why"]:
            return {**r, "picture": b"", "small": b"", "map": []}
        do(STILL)
        while r["blank"] and time.time() < until:  # it may be fetching something, or fading in
            v._until(lambda: False, 0.5)
            do(STILL)
            png = shot(format="png")
            r["blank"] = blank(png)
        r["errors"] = list(dict.fromkeys(v.seen["errors"]))
        part = {"x": 0, "y": 0, "width": size[0], "height": size[1]}
        r["picture"] = shot(format="jpeg", quality=80, clip={**part, "scale": 1})
        r["small"] = shot(format="jpeg", quality=70, clip={**part, "scale": 360 / max(size)})
        r["map"] = do("window.__agentos ? __agentos.map() : []") or [] if pointing else []
        r["over"] = str(do("window.__agentos ? __agentos.over() : ''") or "")
        self.used = time.time()
        return r

    def rest(self, after: float = 40) -> None:
        """Nobody has looked at anything for a while, so the browser can go."""
        if self.viewer and time.time() - self.used >= after and self.lock.acquire(blocking=False):
            try:
                self._end()
            finally:
                self.lock.release()

    def _end(self) -> None:
        if self.viewer:
            self.viewer.close()
            self.viewer = None

    def close(self) -> None:
        self.over = True
        if v := self.viewer:
            v.close()  # also ends whatever it is doing


def wrong(r: dict) -> str:
    """Why this can't be shown to anyone, or nothing if it can."""
    if r["why"]:
        return f"can't be opened: {WHY.get(r['why'], r['why'])}"
    if r.get("over"):
        return f"shows an error instead: {r['over']}"
    return f"answers with HTTP {r['status']}" if r["status"] >= 400 else "stays empty" if r["blank"] else ""


def small(look: dict) -> str:
    """What is wrong with it on a phone, or nothing if it fits."""
    return "isn't made for phones, so everything is tiny" if not look["fits"] else f"is {look['wide']} pixels wider than the screen" if look["wide"] > 2 else ""


def about(seen: dict) -> dict:
    """What is worth knowing about a version, from what was seen of it on a computer and on a phone."""
    desk, phone = seen["desk"], seen["phone"]
    return {"t": time.time(), "says": wrong(desk) or wrong(phone) and f"{wrong(phone)} on a phone", "title": desk["title"], "errors": list(dict.fromkeys(desk["errors"] + phone["errors"]))[:12],
            "wide": phone["wide"], "fits": phone["fits"]}


KEPT = 60  # pictures of this many versions
ABOUT = {"t", "says", "errors", "wide", "fits", "title"}
_writing = threading.Lock()


class Album:
    """Pictures of the product's versions, by their commits: for the window, for teammates, and to compare the next one with. The window and a run both add to it."""

    def __init__(self, root: Path):
        self.place = root / ".agentos" / "product"
        self._read: tuple[tuple, dict] = (), {}

    @property
    def have(self) -> dict[str, dict]:
        """What is known about each version there are pictures of, oldest first."""
        path = self.place / "pictures.json"
        try:
            at = path.stat()
            if (at := (at.st_ino, at.st_mtime_ns, at.st_size)) != self._read[0]:  # it's a new file each time, and two of them can be from the same moment
                self._read = at, {k: v for k, v in json.loads(system.read(path)).items() if isinstance(v, dict) and ABOUT <= v.keys()}
        except (OSError, ValueError, AttributeError):
            return {}
        return self._read[1]

    def keep(self, sha: str, seen: dict, **more) -> dict:
        """`seen` is how it looks on a computer ("desk") and on a phone. `only` says what it is if it's no version of the product: a "task" that isn't merged, or a
        "sketch". Returns what is worth knowing about it."""
        self.place.mkdir(parents=True, exist_ok=True)
        for size, r in seen.items():
            (self.place / f"{sha[:12]}-{size}.jpg").write_bytes(r["picture"])
            system.write(self.place / f"{sha[:12]}-{size}.json", json.dumps(r["map"]))
        (self.place / f"{sha[:12]}-small.jpg").write_bytes(seen["desk"]["small"])
        return self._add(sha, {**about(seen), **more})

    def same(self, old: str, new: str) -> bool:
        """Nobody who looks at it sees a difference between these two, so the pictures of one are those of the other, and `new` is a version of the product. Returns
        whether there are any. Both can be the same: a task is often merged just as it was when its picture was taken."""
        if not (have := self.have.get(old)):
            return "only" not in self.have.get(new, {"only": ""})
        if old != new:
            for path in self.place.glob(f"{old[:12]}-*"):
                shutil.copy2(path, self.place / path.name.replace(old[:12], new[:12], 1))
        if old != new or "only" in have:
            self._add(new, {**{k: v for k, v in have.items() if k != "only"}, "t": time.time()})
        return True

    def _add(self, sha: str, what: dict) -> dict:
        with _writing:
            pics = {k: p for k, p in self.have.items() if k != sha}
            pics[sha] = what
            for old in [*pics][:-KEPT]:
                del pics[old]
                for path in self.place.glob(f"{old[:12]}-*"):
                    path.unlink(missing_ok=True)
            tmp = self.place / "pictures.tmp"
            system.write(tmp, json.dumps(pics))
            system.swap_in(tmp, self.place / "pictures.json")  # only now, because from here on someone may ask for them
            self._read = (), {}
        return what

    def picture(self, sha: str, size: str) -> bytes | None:
        path = self.place / f"{sha[:12]}-{size}.jpg"
        return path.read_bytes() if re.fullmatch(r"[0-9a-f]{12,64}", sha) and size in ("desk", "phone", "small") and path.is_file() else None

    def map(self, sha: str, size: str) -> list:
        """What is where on that picture."""
        try:
            return json.loads(system.read(self.place / f"{sha[:12]}-{size}.json")) if re.fullmatch(r"[0-9a-f]{12,64}", sha) and size in ("desk", "phone") else []
        except (OSError, ValueError):
            return []
