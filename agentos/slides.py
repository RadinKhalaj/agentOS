"""The slides for the pitch: one page that needs nothing else, so it opens on any computer and without a network. A PDF comes from the same page."""
from __future__ import annotations

import base64
import html
import json
import re
from pathlib import Path

from . import hackathon as H
from . import system
from .viewer import Viewer

KINDS = ("title", "words", "picture", "demo", "end")
LOOKS = ("light", "dark", "colour")
MOST = 20
USUAL = "#2f5bd7"
KIND = {"png": "image/png", "jpg": "image/jpeg"}


def tidy(d: dict, old: dict | None = None) -> dict:
    """The slides as they are kept, from what a model or someone in the window made of them."""
    if not isinstance(d, dict) or not isinstance(d.get("slides"), list):
        raise ValueError("these aren't slides")
    old, line = old or {}, lambda x, most: " ".join(str(x or "").split())[:most]
    rows = []
    for s in d["slides"][:MOST]:
        points = s.get("points") or []
        points = points.splitlines() if isinstance(points, str) else points
        picture = str(s.get("picture") or "")
        rows.append({"kind": s["kind"] if s.get("kind") in KINDS else "words", "title": line(s.get("title"), 120), "points": [p for x in points if (p := line(re.sub(r"^\s*[-*]\s+", "", str(x)), 160))][:6],
                     "picture": picture if re.fullmatch(r"\w{1,20}\.png", picture) else "", "say": str(s.get("say") or "").strip()[:3000]})
    rows = [r for r in rows if r["title"] or r["points"] or r["picture"]]
    if not rows:
        raise ValueError("there has to be at least one slide with something on it")
    accent = str(d.get("accent") or old.get("accent") or "").strip().lower()
    look = d.get("look") or old.get("look")
    return {"accent": accent if re.fullmatch(r"#[0-9a-f]{6}", accent) else USUAL, "look": look if look in LOOKS else LOOKS[0], "slides": rows}


def _light(colour: str) -> float:
    """How bright it is, from 0 to 1, the way contrast is measured."""
    part = [int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    return sum(k * (x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4) for k, x in zip((0.2126, 0.7152, 0.0722), part))


def contrast(a: str, b: str) -> float:
    x, y = sorted((_light(a), _light(b)), reverse=True)
    return (x + 0.05) / (y + 0.05)


def readable(colour: str, ground: str, least: float = 4.5) -> str:
    """The colour, made darker or lighter until it can be read on that ground."""
    to = 0 if _light(ground) > 0.4 else 255
    for step in range(21):
        part = [round(int(colour[i:i + 2], 16) + (to - int(colour[i:i + 2], 16)) * step / 20) for i in (1, 3, 5)]
        if contrast(new := "#" + "".join(f"{x:02x}" for x in part), ground) >= least:
            return new
    return "#000000" if to == 0 else "#ffffff"


def colours(deck: dict) -> dict:
    ground, ink = {"light": ("#ffffff", "#14161c"), "dark": ("#101218", "#f3f4f7")}.get(deck["look"], (deck["accent"], ""))
    ink = ink or ("#ffffff" if contrast("#ffffff", ground) >= contrast("#101218", ground) else "#101218")
    return {"ground": ground, "ink": ink, "accent": ink if deck["look"] == "colour" else readable(deck["accent"], ground)}


CSS = """
* { box-sizing: border-box; margin: 0; } html, body { height: 100%; background: #000; overflow: hidden; font-family: "Segoe UI", system-ui, -apple-system, "Helvetica Neue", Arial, sans-serif; }
section { position: absolute; left: 50%; top: 50%; width: 1280px; height: 720px; transform: translate(-50%, -50%) scale(var(--fit, 1)); background: GROUND; color: INK; padding: 84px 96px; display: none; flex-direction: column; justify-content: center; overflow: hidden; }
section.on { display: flex; } h1 { font-size: 84px; line-height: 1.08; letter-spacing: -.02em; font-weight: 750; text-wrap: balance; overflow-wrap: anywhere; } h2 { font-size: 60px; line-height: 1.12; letter-spacing: -.015em; font-weight: 700; text-wrap: balance; overflow-wrap: anywhere; }
ul { list-style: none; padding: 0; margin-top: 44px; display: grid; gap: 22px; } li { font-size: 36px; line-height: 1.3; padding-left: 40px; position: relative; overflow-wrap: anywhere; } li::before { content: ""; position: absolute; left: 0; top: .52em; width: 18px; height: 6px; border-radius: 3px; background: ACCENT; }
.title ul, .end ul { gap: 12px; margin-top: 30px; } .title li, .end li { padding: 0; } .title li::before, .end li::before { display: none; } .title::before, .end::before { content: ""; width: 96px; height: 12px; border-radius: 6px; background: ACCENT; margin-bottom: 44px; }
.demo { align-items: center; text-align: center; } .demo h2 { font-size: 96px; color: ACCENT; } .demo ul { justify-items: center; } .demo li { padding: 0; } .demo li::before { display: none; }
.with { display: none; grid-template-columns: 1fr 1.25fr; gap: 56px; align-items: center; padding: 64px 72px; } section.with.on { display: grid; } .with h2 { font-size: 48px; } .with li { font-size: 30px; } .with img { display: block; box-shadow: 0 0 0 1.5px #8a90a055; width: 100%; max-height: 592px; object-fit: contain; border-radius: 12px; }
.with.alone { grid-template-columns: 1fr; grid-template-rows: auto minmax(0, 1fr); gap: 32px; } .with.alone img { height: 100%; max-height: 500px; } #n { position: fixed; right: 18px; bottom: 12px; color: #9aa0ad; font-size: 14px; } body.still #n { display: none; }
@page { size: 1280px 720px; margin: 0; } @media print { html, body { height: auto; overflow: visible; background: none; } section, section.with { position: relative; left: 0; top: 0; transform: none; break-after: page; display: flex; -webkit-print-color-adjust: exact; print-color-adjust: exact; } section.with { display: grid; } section:last-of-type { break-after: auto; } #n { display: none; } }
"""
SCRIPT = """
const all = [...document.querySelectorAll("section")], notes = NOTES, n = document.getElementById("n"); let at = 0, other = null, since = 0, quiet = 0
const clock = s => `${s / 60 | 0}:${String(s % 60 | 0).padStart(2, "0")}`
function go(to) { at = Math.max(0, Math.min(all.length - 1, to)); all.forEach((s, i) => s.classList.toggle("on", i === at)); n.textContent = `${at + 1} / ${all.length}`; if (at && !since) since = Date.now(); tell(); moved() }
function moved() { document.body.classList.remove("still"); clearTimeout(quiet); quiet = setTimeout(() => document.body.classList.add("still"), 2500) }
function fit() { document.body.style.setProperty("--fit", Math.min(innerWidth / 1280, innerHeight / 720)) }
function tell() { if (!other || other.closed) return; const d = other.document; d.getElementById("say").textContent = notes[at] || "(Nothing to say here.)"; d.getElementById("next").textContent = at + 1 < all.length ? "Next: " + (all[at + 1].querySelector("h1, h2")?.textContent || "a picture") : "This is the last one."; d.getElementById("where").textContent = `${at + 1} of ${all.length}` }
function speaker() {
  other = open("", "notes", "width=760,height=560"); if (!other) return
  other.document.body.innerHTML = '<style>body { font: 26px/1.45 system-ui, sans-serif; margin: 0; padding: 22px 28px; background: #14161c; color: #f3f4f7 } header { display: flex; justify-content: space-between; color: #a6acb9; font-size: 18px } #time { font-size: 34px; color: #fff } #say { white-space: pre-line; margin: 18px 0 } #next { color: #a6acb9; font-size: 18px }</style><header><b id="time">0:00</b><span id="where"></span></header><p id="say"></p><p id="next"></p>'
  other.document.title = "What to say"; other.onkeydown = key; tell()
}
function key(e) {
  if (["ArrowRight", "ArrowDown", "PageDown", " ", "Enter"].includes(e.key)) go(at + 1); else if (["ArrowLeft", "ArrowUp", "PageUp", "Backspace"].includes(e.key)) go(at - 1); else if (e.key === "Home") go(0); else if (e.key === "End") go(all.length - 1)
  else if (e.key === "f") document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen(); else if (e.key === "s") speaker(); else if (e.key === "0") since = Date.now(); else return
  e.preventDefault()
}
setInterval(() => { if (other && !other.closed) other.document.getElementById("time").textContent = clock(since ? (Date.now() - since) / 1000 : 0) }, 500)
let from = null; addEventListener("keydown", key); addEventListener("resize", fit); addEventListener("mousemove", moved); addEventListener("touchstart", e => { from = e.touches[0].clientX }, { passive: true })
addEventListener("touchend", e => { if (from === null) return; const by = e.changedTouches[0].clientX - from; from = null; if (Math.abs(by) > 40) { e.preventDefault(); go(at + (by < 0 ? 1 : -1)) } }, { passive: false }); addEventListener("click", e => go(at + (e.clientX < innerWidth / 3 ? -1 : 1)))
fit(); go(0)
"""


def page(deck: dict, title: str, pictures: dict[str, bytes]) -> str:
    """All of it in one file. `pictures` by file name."""
    esc, parts = html.escape, []
    for s in deck["slides"]:
        big = "h1" if s["kind"] in ("title", "end") else "h2"
        words = (f"<{big}>{esc(s['title'])}</{big}>" if s["title"] else "") + ("<ul>" + "".join(f"<li>{esc(p)}</li>" for p in s["points"]) + "</ul>" if s["points"] else "")
        if data := pictures.get(s["picture"]):
            image = f'<img alt="" src="data:image/png;base64,{base64.b64encode(data).decode()}">'
            parts.append(f'<section class="{s["kind"]} with{"" if s["points"] else " alone"}"><div>{words}</div>{image}</section>')
        else:
            parts.append(f'<section class="{s["kind"]}">{words}</section>')
    css, notes = CSS, json.dumps([s["say"] for s in deck["slides"]]).replace("<", "\\u003c")
    for name, value in colours(deck).items():
        css = css.replace(name.upper(), value)
    return (f'<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>{esc(title)}</title><style>{css}</style></head>\n<body>\n' + "\n".join(parts) +
            f'\n<div id="n"></div>\n<script>{SCRIPT.replace("NOTES", notes, 1)}</script>\n</body></html>\n')


def made(root: Path, deck: dict) -> str:
    folder = root / ".agentos" / "rehearsals" / re.sub(r"[^\w-]", "", str(deck.get("run") or "none"))
    there = {s["picture"]: f.read_bytes() for s in deck["slides"] if s["picture"] and (f := folder / s["picture"]).is_file()}
    return page(deck, (H.load(root)["kit"] or {}).get("title") or deck["slides"][0]["title"] or "Slides", there)


def path(root: Path) -> Path:
    return root / ".agentos" / "slides.html"


def keep(root: Path, deck: dict) -> None:
    H.update(root, deck=deck)
    system.write(path(root), made(root, deck))


def pdf(root: Path, exe: str) -> bytes:
    """One slide on each page. Needs a browser."""
    viewer = Viewer(exe)
    try:
        viewer.start()
        viewer.ask("Page.navigate", 60, url=path(root).as_uri())
        viewer._until(lambda: viewer.seen["loaded"], 60)
        return base64.b64decode(viewer.ask("Page.printToPDF", 60, printBackground=True, preferCSSPageSize=True)["data"])
    finally:
        viewer.close()
