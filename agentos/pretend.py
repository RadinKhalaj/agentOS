"""What the pretend agents of a simulation build: a board on which people offer something and others take it.

It's a real page that runs in any browser. Its markup, style, script and content are written by different pretend agents, so it
grows with every merge the way a real product does. The style comes in several looks, which is also what the sketches are: if one
of them was picked, the pretend team takes that one apart and builds from it. Simple wishes about it ("green", "larger", other
words in quotes) come true as well.
"""
from __future__ import annotations

import html
import json
import re

# What is on the board, by what the goal is about: what it says at the top, the question, an example, what one does with an entry and what that leads to
BOARDS = {
    r"food|fridge|meal|cook|kitchen|recipe|groc|eat": ("Too good to throw away", "What do you have?", "Half a lasagne, until tonight", "Pick it up", "Reserved", (
        ("Half a lasagne, still warm", "Ada, number 12", "until 9 pm"), ("Five ripe avocados", "Tomek, number 4", "today"), ("Sourdough, baked this morning", "Ines, number 31", "until tomorrow"),
        ("A crate of apples", "Yusuf, number 8", "all week"), ("Tomato soup for two", "Mara, number 17", "until 8 pm"), ("A third of a birthday cake", "Lena, number 5", "until tomorrow"),
        ("Far too much basil", "Priya, number 12", "today"), ("Muesli, opened yesterday", "Jonas, number 22", "all week"))),
    r"shift|nurse|hospital|rota|ward": ("Nobody works two nights in a row", "Which shift do you need covered?", "Saturday night, ward 3", "I'll take it", "Covered", (
        ("Saturday night, ward 3", "Ada", "in two days"), ("Monday early, ward 1", "Tomek", "in four days"), ("Sunday late, emergency", "Ines", "in three days"),
        ("Friday night, ward 3", "Yusuf", "tomorrow"), ("Tuesday early, children's ward", "Mara", "in five days"), ("New Year's Eve, any ward", "Lena", "next week"))),
    "": ("Ask, and somebody has it", "What do you need?", "Two folding tables until Sunday", "I can help", "Sorted", (
        ("A ride to the station at six", "Ada", "today"), ("Somebody who speaks Polish", "Tomek", "this week"), ("Two folding tables", "Ines", "until Sunday"),
        ("An hour of help with a form", "Yusuf", "tomorrow"), ("A charger for an old phone", "Mara", "today"), ("Honest words about a first draft", "Lena", "until Friday"))),
}
PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width">
<title>{name}</title>
<link rel="stylesheet" href="style.css">
</head>
<body>
<header>
  <a class="brand" href="">{name}</a>
  <p id="count"></p>
</header>
<main>
  <section class="top">
    <h1>{says}</h1>
    <p class="about">{goal}</p>
  </section>
  <form id="new">
    <label for="name">{asks}</label>
    <input id="name" placeholder="{hint}" autocomplete="off">
    <button>Add</button>
  </form>
  <ul id="list"></ul>
</main>
<footer>
  <p>Made by pretend agents in a simulation. Real ones build what you asked for.</p>
</footer>
<script src="data.js"></script>
<script src="app.js"></script>
</body>
</html>
"""
SCRIPT = """// What is on the board comes from data.js. What people add or take is only kept until the page is loaded again.
const board = window.board || { take: "Take it", taken: "Taken", entries: [] }
const list = document.getElementById("list"), field = document.getElementById("name"), count = document.getElementById("count")
const entries = board.entries.map(e => ({ ...e }))

/** A picture for an entry without a photo: a few shapes, always the same ones for the same words. */
function picture(words) {
  let n = [...words].reduce((a, c) => Math.imul(a, 31) + c.charCodeAt(0) | 0, 7)
  const pick = k => { n = Math.imul(n, 1103515245) + 12345 | 0; return (n >>> 16) % k }
  const shapes = ["M0 0h40A40 40 0 0 1 0 40z", "M0 20a20 20 0 0 1 40 0z", "M20 5a15 15 0 1 1-.01 0z", "M0 0h40L0 40z", "M0 0h20v40h-20z", "M0 40a40 40 0 0 1 40-40v20a20 20 0 0 0-20 20z"]
  const part = (x, y) => {
    const back = pick(5), front = (back + 1 + pick(4)) % 5
    return `<g transform="translate(${x * 40} ${y * 40}) rotate(${pick(4) * 90} 20 20)"><path d="M-.3-.3h40.6v40.6h-40.6z" fill="var(--p${back})"/><path d="${shapes[pick(6)]}" fill="var(--p${front})"/></g>`
  }
  const box = document.createElement("div")
  box.className = "picture"
  box.innerHTML = `<svg viewBox="0 0 120 80" preserveAspectRatio="xMidYMid slice" aria-hidden="true">${[0, 1, 2].flatMap(x => [part(x, 0), part(x, 1)]).join("")}</svg>`
  return box
}

function card(e) {
  const item = document.createElement("li"), what = document.createElement("b"), who = document.createElement("span"), button = document.createElement("button")
  item.className = e.taken ? "entry taken" : "entry"
  what.textContent = e.what
  who.textContent = [e.who, e.when].filter(Boolean).join(", ")
  button.textContent = e.taken ? board.taken : board.take
  button.setAttribute("aria-label", `${button.textContent}: ${e.what}`)
  button.onclick = () => { e.taken = !e.taken; draw() }
  item.append(picture(e.what), what, who, button)
  return item
}

function draw() {
  list.replaceChildren(...entries.map(card))
  const open = entries.filter(e => !e.taken).length
  count.textContent = entries.length ? `${open} open, ${entries.length - open} ${board.taken.toLowerCase()}` : ""
}

document.getElementById("new").onsubmit = e => {
  e.preventDefault()
  const name = field.value.trim()
  if (!name) return
  entries.unshift({ what: name, who: "You", when: "just now" })
  field.value = ""
  draw()
}
draw()
"""
CARELESS = ("  const name = field.value.trim()\n  if (!name) return\n", "  const name = field.value\n")  # the first try of whoever writes it, so that a test has something to find
BASE = """*, *::before { box-sizing: border-box; }
body { margin: 0; min-height: 100vh; background: var(--back); color: var(--ink); font: 17px/1.5 system-ui, sans-serif; }
header, main, footer { max-width: var(--wide, 1120px); margin: 0 auto; padding: 0 28px; }
header { display: flex; align-items: baseline; gap: 16px; padding-top: 26px; }
h1, p, ul { margin: 0; padding: 0; }
ul { list-style: none; }
button, input { font: inherit; color: inherit; } input::placeholder { color: var(--soft); opacity: .85; }
button { cursor: pointer; }
.brand { color: inherit; text-decoration: none; font-weight: 800; }
#count { margin-left: auto; color: var(--soft); font-size: 15px; }
footer { padding-top: 36px; padding-bottom: 32px; color: var(--soft); font-size: 14px; }
svg { display: block; width: 100%; height: 100%; }
:focus-visible { outline: 3px solid var(--mark); outline-offset: 2px; }
"""
CLEAR = """:root {
  color-scheme: light dark; --back: light-dark(#f6f7f5, #12161a); --panel: light-dark(#fff, #1b2126); --ink: light-dark(#17232b, #e8edf0); --soft: light-dark(#5d6b74, #93a1aa); --line: light-dark(#dfe4e2, #2b343b); --mark: light-dark(#0b6e4f, #4cc79a);
  --p0: #cfe3da; --p1: #0b6e4f; --p2: #f0c75e; --p3: #24404f; --p4: #e9eee9;
}
""" + BASE + """main { display: grid; grid-template-columns: 320px 1fr; gap: 0 44px; padding-top: 40px; align-items: start; }
.top, form { grid-column: 1; }
h1 { font-size: 34px; line-height: 1.12; letter-spacing: -.02em; text-wrap: balance; }
.about { margin-top: 12px; color: var(--soft); }
form { display: grid; gap: 8px; margin-top: 26px; padding: 18px; border: 1px solid var(--line); border-radius: 12px; background: var(--panel); }
label { font-weight: 650; }
input { padding: 10px 12px; border: 1px solid var(--line); border-radius: 8px; background: var(--back); }
form button { padding: 10px; border: 0; border-radius: 8px; background: var(--mark); color: var(--panel); font-weight: 650; }
#list { grid-column: 2; grid-row: 1 / span 3; border: 1px solid var(--line); border-radius: 12px; background: var(--panel); overflow: hidden; }
.entry { display: grid; grid-template-columns: 60px 1fr auto; gap: 0 16px; align-items: center; padding: 13px 18px; } .entry + .entry { border-top: 1px solid var(--line); }
.picture { grid-row: span 2; width: 60px; height: 44px; border-radius: 7px; overflow: hidden; }
.entry b { align-self: end; font-weight: 650; } .entry span { grid-column: 2; align-self: start; color: var(--soft); font-size: 15px; }
.entry button { grid-column: 3; grid-row: 1 / span 2; padding: 7px 15px; border: 1px solid var(--line); border-radius: 99px; background: none; color: var(--mark); font-weight: 600; } .entry button:hover { border-color: var(--mark); }
.taken b, .taken .picture { opacity: .45; } .taken button { border-color: transparent; background: color-mix(in srgb, var(--mark) 14%, transparent); }
@media (max-width: 800px) { main { grid-template-columns: minmax(0, 1fr); } #list { grid-column: 1; grid-row: auto; margin-top: 22px; } }
"""
BOLD = """:root {
  color-scheme: light; --back: #ff5a36; --panel: #ffe9d6; --ink: #1c0d08; --soft: #5b1c0c; --mark: #1c0d08; --wide: 1240px;
  --p0: #1c0d08; --p1: #ffe9d6; --p2: #ff5a36; --p3: #ffc83d; --p4: #2f5cff;
}
""" + BASE + """.brand { font-size: 19px; } main { padding-top: 22px; }
h1 { max-width: 9.5em; font-size: clamp(54px, 10.5vw, 138px); font-weight: 900; line-height: .88; letter-spacing: -.055em; text-wrap: balance; }
.about { max-width: 36em; margin-top: 22px; font-size: 20px; font-weight: 500; }
form { display: flex; flex-wrap: wrap; gap: 0; margin-top: 30px; border: 4px solid var(--ink); background: var(--panel); }
label { flex: 1 0 100%; padding: 12px 18px 0; font-weight: 700; }
input { flex: 1; min-width: 0; padding: 6px 18px 14px; border: 0; background: none; font-size: 30px; font-weight: 700; letter-spacing: -.02em; outline: 0; } input::placeholder { color: #c99c83; }
form button { padding: 0 34px; border: 0; background: var(--ink); color: var(--panel); font-size: 22px; font-weight: 800; }
#list { margin-top: 42px; border-top: 4px solid var(--ink); }
.entry { display: grid; grid-template-columns: 150px 1fr auto; gap: 0 26px; align-items: center; border-bottom: 4px solid var(--ink); transition: background .15s; } .entry:hover { background: #ffc83d; color: #1c0d08; }
.picture { grid-row: span 2; height: 104px; } .entry b { align-self: end; font-size: clamp(22px, 3.1vw, 40px); font-weight: 850; line-height: 1.02; letter-spacing: -.035em; } .entry span { grid-column: 2; align-self: start; margin-top: 6px; font-weight: 500; }
.entry button { grid-column: 3; grid-row: 1 / span 2; margin-right: 18px; padding: 13px 22px; border: 4px solid var(--ink); background: none; font-weight: 800; } .entry button:hover { background: var(--ink); color: var(--panel); }
.taken { background: var(--ink); color: var(--panel); } .taken:hover { background: var(--ink); color: var(--panel); } .taken b { text-decoration: line-through; text-decoration-thickness: 4px; } .taken button { border-color: var(--panel); }
@media (max-width: 800px) { .entry { grid-template-columns: 72px 1fr; padding-bottom: 14px; } .picture { height: 100%; min-height: 92px; } .entry button { grid-column: 2; grid-row: 3; justify-self: start; margin-top: 10px; padding: 7px 14px; } input { font-size: 21px; } form button { padding: 0 20px; } }
"""
SIMPLE = """:root {
  color-scheme: light dark; --back: light-dark(#fbf8f1, #171512); --panel: light-dark(#fbf8f1, #171512); --ink: light-dark(#211d16, #efe8da); --soft: light-dark(#7c7362, #a39a88); --line: light-dark(#ddd4c1, #37322a); --mark: light-dark(#a33b20, #ee8c6b); --wide: 640px;
  --p0: #ddd4c1; --p1: #a33b20; --p2: #211d16; --p3: #d9a441; --p4: #f2ecdd;
}
""" + BASE + """body { font: 20px/1.5 "Iowan Old Style", "Palatino Linotype", Palatino, Georgia, serif; }
header { justify-content: center; padding-top: 34px; } .brand { font-style: italic; font-weight: 500; } #count { display: none; }
.top { margin-top: 9vh; text-align: center; } h1 { font-size: clamp(36px, 6.4vw, 52px); font-weight: 500; line-height: 1.1; letter-spacing: -.015em; text-wrap: balance; } .about { display: none; }
form { display: flex; align-items: baseline; gap: 14px; margin-top: 46px; border-bottom: 2px solid var(--ink); } label { position: absolute; clip-path: inset(50%); }
input { flex: 1; min-width: 0; padding: 10px 2px; border: 0; background: none; font-size: 25px; outline: 0; } input::placeholder { color: var(--soft); font-style: italic; } form button { border: 0; background: none; color: var(--mark); font-size: 21px; }
#list { margin-top: 30px; } .picture { display: none; }
.entry { display: grid; grid-template-columns: 1fr auto; align-items: baseline; gap: 0 18px; padding: 14px 2px; border-bottom: 1px solid var(--line); } .entry b { font-weight: 500; } .entry span { grid-column: 1; color: var(--soft); font-size: 16px; }
.entry button { grid-column: 2; grid-row: 1; border: 0; background: none; color: var(--mark); font-size: 17px; font-style: italic; } .entry button:hover { text-decoration: underline; } .taken b { color: var(--soft); text-decoration: line-through; text-decoration-thickness: 1px; }
footer { text-align: center; }
"""
LIVELY = """:root {
  color-scheme: light dark; --back: light-dark(#fff3dd, #211813); --panel: light-dark(#fffdf8, #2f241d); --ink: light-dark(#2b1810, #fbeedd); --soft: light-dark(#7d6153, #c2a795); --mark: light-dark(#c83a17, #ff9a6c);
  --p0: #f4b63f; --p1: #d9481f; --p2: #6f8240; --p3: #6d2b45; --p4: #fbe3bd;
}
""" + BASE + """.brand { font-size: 21px; letter-spacing: -.02em; } .brand::before { content: ""; display: inline-block; width: 15px; height: 15px; margin-right: 9px; border-radius: 50% 50% 50% 0; background: var(--mark); }
main { padding-top: 30px; } h1 { font-size: clamp(38px, 5.6vw, 66px); font-weight: 850; line-height: .98; letter-spacing: -.045em; text-wrap: balance; } .about { max-width: 40em; margin-top: 12px; color: var(--soft); font-size: 18px; }
form { display: flex; align-items: center; gap: 12px; margin-top: 24px; padding: 9px 9px 9px 22px; border-radius: 99px; background: var(--panel); box-shadow: 0 2px 0 rgb(80 30 0 / .12), 0 14px 34px rgb(120 60 10 / .13); } label { font-weight: 700; white-space: nowrap; }
input { flex: 1; min-width: 0; padding: 8px 4px; border: 0; background: none; outline: 0; } input::placeholder { color: var(--soft); opacity: .75; }
form button { padding: 11px 26px; border: 0; border-radius: 99px; background: var(--mark); color: var(--panel); font-weight: 750; transition: transform .15s; } form button:hover { transform: scale(1.05); }
#list { display: grid; grid-template-columns: repeat(auto-fill, minmax(232px, 1fr)); gap: 20px; margin-top: 30px; }
.entry { display: flex; flex-direction: column; border-radius: 20px; overflow: hidden; background: var(--panel); box-shadow: 0 2px 0 rgb(80 30 0 / .12), 0 12px 26px rgb(120 60 10 / .1); transition: transform .18s; } .entry:hover { transform: translateY(-4px) rotate(-.6deg); } .entry:nth-child(even):hover { transform: translateY(-4px) rotate(.6deg); }
.picture { height: 138px; } .entry b { padding: 14px 18px 0; font-size: 19px; font-weight: 750; line-height: 1.2; letter-spacing: -.015em; } .entry span { flex: 1; padding: 4px 18px 14px; color: var(--soft); font-size: 15px; }
.entry button { margin: 0 14px 14px; padding: 9px; border: 0; border-radius: 12px; background: color-mix(in srgb, var(--mark) 13%, var(--panel)); color: var(--mark); font-weight: 700; } .entry button:hover { background: var(--mark); color: var(--panel); }
.taken .picture { filter: grayscale(1) opacity(.45); } .taken b { opacity: .5; } .taken button { background: none; color: var(--soft); }
@media (max-width: 640px) { header, main, footer { padding-left: 18px; padding-right: 18px; } form { flex-wrap: wrap; padding: 14px 16px 12px; border-radius: 24px; } label { flex: 1 0 100%; } input { padding-left: 0; } #list { grid-template-columns: 1fr 1fr; gap: 12px; } .picture { height: 96px; } .entry b { padding: 11px 13px 0; font-size: 16px; } .entry span { padding: 3px 13px 10px; font-size: 13.5px; } .entry button { margin: 0 9px 9px; font-size: 15px; } }
"""
LOOKS = (CLEAR, BOLD, SIMPLE, LIVELY)  # in the order of the directions that the sketches go in


def name_of(goal: str) -> str:
    """What the product could be called, from the first words of what somebody wants."""
    said = next((x.strip("#*- \t") for x in goal.splitlines() if x.strip("#*- \t")), "")
    said = re.sub(r"(?i)^(?:please\s+|(?:i|we)(?:'d)?\s+(?:want|need|would like|like)\s+(?:to\s+)?|let'?s\s+|can you\s+)*(?:(?:build|make|create|design|develop|write|code)\s+)?(?:(?:me|us)\s+)?(?:an?\s+|the\s+|some\s+|my\s+|our\s+)?", "", said)
    head = re.split(r"(?i)[.,:;!?(]|\s+(?:that|which|who|where|when|for|with|so|to|in|on|from|by|using|and)\b", said)[0].split()
    words = head if len(head) > 1 or head and head[0].lower() not in ("app", "application", "website", "site", "page", "tool", "platform", "project", "something", "product") else said.split()
    name = " ".join(words[:4]).strip(" .,:;!?-")[:40]
    return name[:1].upper() + name[1:] or "Pretend product"


def parts(goal: str, look: int = 3) -> dict[str, str]:
    """The files of the product."""
    said = re.split(r"\n\n(?:Attached files|It should look and work like the attached sketch|Later request from the user)", goal)[0]
    says, asks, hint, take, taken, entries = next(b for about, b in BOARDS.items() if re.search(rf"(?i)\b(?:{about})" if about else "", said))
    lines = [x.strip("#*- \t") for x in said.splitlines() if x.strip("#*- \t")] or ["A small thing that people can use."]
    about = lines[1] if len(lines) > 1 and len(lines[0]) < 40 else lines[0]
    about = about if len(about) < 150 else about[:150].rsplit(" ", 1)[0] + " ..."
    words = {k: html.escape(v) for k, v in {"name": name_of(said), "says": says, "goal": about, "asks": asks, "hint": hint}.items()}
    shown = ",\n".join("    " + json.dumps(dict(zip(("what", "who", "when"), e)), ensure_ascii=False) for e in entries)
    return {"index.html": PAGE.format(**words), "style.css": LOOKS[look], "app.js": SCRIPT,
            "data.js": f"window.board = {{\n  take: {json.dumps(take)}, taken: {json.dumps(taken)},\n  entries: [\n{shown}\n  ]\n}}\n"}


def sketch(goal: str, look: int) -> str:
    """All of it in one page."""
    p = parts(goal, look)
    page = p["index.html"].replace('<link rel="stylesheet" href="style.css">\n', f"<style>\n{p['style.css']}</style>\n")
    return page.replace('<script src="data.js"></script>\n<script src="app.js"></script>\n', f"<script>\n{p['data.js']}</script>\n<script>\n{p['app.js']}</script>\n")


def apart(page: str) -> dict[str, str]:
    """The files that a sketch is taken apart into."""
    style, scripts = re.search(r"<style>\n(.*?)</style>\n", page, re.S), re.findall(r"<script>\n(.*?)</script>\n", page, re.S)
    if not style or len(scripts) != 2:
        return {}
    body = re.sub(r"<script>\n.*</script>\n", lambda _: '<script src="data.js"></script>\n<script src="app.js"></script>\n', page.replace(style[0], '<link rel="stylesheet" href="style.css">\n'), flags=re.S)
    return {"index.html": body, "style.css": style[1], "app.js": scripts[1], "data.js": scripts[0]}


# ---- wishes ---------------------------------------------------------------------------------------

COLOURS = {"red": "#cf3327", "orange": "#ea6f1a", "yellow": "#f4be2a", "gold": "#d9a11e", "green": "#1c8553", "teal": "#0e8584", "blue": "#245fd0", "navy": "#1d2f5f", "purple": "#7140b0", "violet": "#7140b0",
           "pink": "#dc4a86", "brown": "#7a4a29", "black": "#17130f", "white": "#ffffff", "grey": "#74797f", "gray": "#74797f"}
DARK = "--panel: #2b1a12; --ink: #fff5e6; --soft: #d8c2b0; --mark: #ffab66; --back: #2b1a12; --line: #5a4031; background: #2b1a12; color: #fff5e6"
LIGHT = "--panel: #fffdf8; --ink: #2b1810; --soft: #7d6153; --mark: #c83a17; --back: #fffdf8; --line: #eadcc8; background: #fffdf8; color: #2b1810"
PALE = ("white", "yellow", "gold")  # what one writes on these is dark
KNOWN = "a colour, larger, smaller, rounder, bold, darker, other words in quotes, or to remove it"  # what pretend agents understand


def understood(text: str) -> bool:
    """Is there anything in it that a pretend agent knows what to do with?"""
    return not wish(text, "page")[2].startswith("something I made up")


def _size(px: float, wide: int) -> str:
    """Large words get smaller with the screen, or they wouldn't fit on a phone."""
    return f"font-size: {round(px)}px" if px < 44 or wide < 600 else f"font-size: clamp(36px, {px / wide * 100:.1f}vw, {round(px)}px)"


def _manner(kind: str, way: int, px: float, wide: int) -> str:
    """Three ways to make something better: the natural one, a bolder one and the simplest."""
    size = lambda k: _size(px * k, wide)
    return {
        "button": ("border: 0; border-radius: 10px; padding: .6em 1.4em; background: var(--mark); color: var(--panel); font-weight: 700",
                   f"border: 0; border-radius: 0; padding: .8em 1.5em; background: var(--ink); color: var(--back); {size(1.18)}; font-weight: 850; letter-spacing: .05em; text-transform: uppercase",
                   "border: 0; padding-left: 0; padding-right: 0; background: none; box-shadow: none; color: var(--mark); font-weight: 600; text-decoration: underline; text-underline-offset: .25em"),
        "link": ("color: var(--mark); font-weight: 750", "padding: .35em .9em; border-radius: 99px; background: var(--mark); color: var(--panel); font-weight: 750", "font-weight: 500; text-decoration: underline; text-underline-offset: .25em"),
        "heading": (f"{size(1.15)}; letter-spacing: -.045em", f"{size(1.6)}; color: var(--mark); font-weight: 950; letter-spacing: -.06em; line-height: .86", f"{size(.62)}; font-weight: 500; letter-spacing: 0; line-height: 1.2"),
        "text": (f"{size(1.15)}; color: var(--ink)", f"{size(1.6)}; color: var(--mark); font-weight: 800; line-height: 1.15; letter-spacing: -.02em", f"{size(.9)}; color: var(--soft); font-weight: 400"),
        "field": ("padding: 12px 16px; border: 2px solid var(--mark); border-radius: 12px; background: var(--panel)", f"padding: 14px 18px; border: 4px solid var(--ink); border-radius: 0; {size(1.5)}; font-weight: 750",
                  "padding-left: 2px; border: 0; border-bottom: 2px solid var(--ink); border-radius: 0; background: none; box-shadow: none"),
        "picture": ("border-radius: 16px; margin: 10px 10px 0", "height: 220px", "height: 10px"),
    }.get({"label": "text", "icon": "picture", "drawing": "picture"}.get(kind, kind), ("padding: 14px; border-radius: 18px; background: var(--panel); box-shadow: 0 14px 40px rgb(60 30 10 / .18)", f"{DARK}; padding: 14px", "background: none; border-color: transparent; box-shadow: none"))[way]


def _all_in(code: str, pale: bool) -> str:
    """A whole page in one colour, in which everything can still be read."""
    mix = lambda share, other: f"color-mix(in srgb, {code} {share}%, {other})"
    vars_ = {"back": code, "panel": mix(45, "#fff") if pale else mix(80, "#000"), "ink": "#17130f" if pale else "#fff", "soft": mix(25, "#17130f") if pale else mix(10, "#fff"),
             "mark": "#17130f" if pale else mix(6, "#fff"), "line": mix(75, "#000") if pale else mix(65, "#fff")}
    return "; ".join(f"--{k}: {v}" for k, v in vars_.items()) + f"; background: {code}; color: {vars_['ink']}"


def wish(text: str, kind: str, looks: str = "", way: int | None = None, wide: int = 1280) -> tuple[list[str], str, str]:
    """What a pretend agent makes of what somebody says about a part of the page, in a window that is so wide: how it's going to look, other words for it, and what is different then."""
    said, css, now = text.lower(), [], []
    px = float(m[1]) if (m := re.search(r"text ([\d.]+)px", looks)) else 17
    tall = float(m[1]) if (m := re.search(r"×([\d.]+) px", looks)) else 100
    solid = kind not in ("heading", "text", "label", "link", "cell") or kind == "link" and way == 1
    has = lambda words: re.search(rf"\b(?:{words})\b", said)
    words = next((m[-1].strip() for p in (r'["“„«]([^"”“»]{1,80})["”“»]', r"(?:^|[\s(:])['‘]([^'’]{2,80})['’](?=$|[\s.,!?)])", r"(?i)\b(?:call it|rename (?:it |this )?to|(?:it |this )?should (?:say|read)|make (?:it|this) say|change (?:the text|the words|it|this) to) ([^.!?\n]{2,80})")
                  if (m := re.findall(p, text))), "")
    if way is not None:
        css.append(_manner(kind, way, px, wide))
        now.append(("the natural way", "much bolder", "as simple as it gets")[way])
    if has("remove|delete|hide|get rid of|away with|drop it|without this|don'?t need"):
        return ["display: none"], "", "gone"
    if colour := next((c for c in re.findall(r"[a-z]+", said) if c in COLOURS), ""):
        code = COLOURS[colour]
        css.append(_all_in(code, colour in (*PALE, "orange", "pink")) if kind == "page" else f"background: {code}; border-color: {code}; color: {'#17130f' if colour in PALE else '#fff'}" if solid and not has("text|words|letters|font") else f"color: {code}")
        now.append(colour)
    elif has("dark|darker"):
        css.append(DARK)
        now.append("dark")
    elif has("light|lighter|bright|brighter"):
        css.append(LIGHT)
        now.append("light")
    if has("big|bigger|large|larger|huge|taller|wider|smaller|small|tiny"):
        k = .75 if has("smaller|small|tiny") else 1.8 if has("much|huge|way|a lot|twice") else 1.35
        css.append(f"height: {round(tall * k)}px" if kind in ("picture", "drawing", "icon") else _size(px * k, wide) + ("; line-height: 1.05" if k > 1 and kind == "heading" else "; padding: .6em 1.2em" if k > 1 and solid else ""))
        now.append("smaller" if k < 1 else "larger")
    for about, style, is_ in (("round|rounded|rounder|pill", "border-radius: 99px" if kind in ("button", "field", "link") else "border-radius: 28px; overflow: hidden", "round"), ("square|sharp|angular", "border-radius: 0", "with sharp corners"),
                              ("bold|bolder|heavier|fat", "font-weight: 850", "bold"), ("thin|thinner", "font-weight: 400", "thin"), ("uppercase|capitals|caps", "text-transform: uppercase; letter-spacing: .05em", "in capitals"), ("italic", "font-style: italic", "in italics"),
                              ("centre|center|centred|centered|middle", "text-align: center; margin-left: auto; margin-right: auto", "in the middle"), ("shadow", "box-shadow: 0 16px 40px rgb(40 20 0 / .3)", "with a shadow"), ("space|room|air|airy|breathe|padding", "padding: 1.4em; margin-top: 1em; margin-bottom: 1em", "with more room")):
        if way is None and has(about):
            css.append(style)
            now.append(is_)
    if not css and not words:
        css, now = [_manner(kind, 0, px, wide)], ["something I made up, because pretend agents only understand simple wishes: " + KNOWN]
    return css, words, ", ".join(now)


def restyled(style: str, selector: str, css: list[str], said: str) -> str:
    """The style with this in it. What is asked for about one entry of a list counts for all of them."""
    if not css:
        return style
    selector = re.sub(r"(li|tr):nth-of-type\(\d+\)", r"\1", selector) or "body"
    rules = "; ".join(x.strip() if x.strip().startswith("--") else f"{x.strip()} !important" for c in css for x in c.split(";") if x.strip())
    note = " ".join(said.split())[:120].replace("*/", "")
    last = re.sub(r"[#.:\[].*", "", selector.split()[-1]) or "ul"
    here = [f"{'.entry' if 'li' in selector else 'form'} {last} {{", ".entry {"] if last in ("button", "b", "span") else [{"li": ".entry {", "div": ".picture {", "svg": ".picture {", "ul": "#list {", "p": ".about {", "a": ".brand {"}.get(last, f"{last} {{")]
    lines = style.rstrip().split("\n")
    after = next((i for h in here for i in range(len(lines) - 1, -1, -1) if h in lines[i] and not lines[i].startswith("@")), len(lines) - 1)  # next to what it changes, so that two such changes don't get in each other's way
    lines.insert(after + 1, f"/* Asked for in the running product{': ' + note if note else ''} */\n{selector} {{ {rules}; }}")
    return "\n".join(lines) + "\n"


def reworded(text: str, old: str, new: str) -> str:
    """The text with other words in this place, be it a page or a script."""
    as_script = lambda s: json.dumps(s, ensure_ascii=False)[1:-1]
    for write in (html.escape, as_script):
        if found := re.search(rf"(?<=[>\"]){re.escape(write(old))}(?=[<\"])", text):
            before = text[:found.start()]
            script = "<html" not in text or before.rfind("<script") > before.rfind("</script>")
            return before + (as_script if script else html.escape)(new) + text[found.end():]
    return text
