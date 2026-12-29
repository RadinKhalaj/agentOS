"""Turns the records of a comparison into an answer. The rule for that was written down before anything was measured, see README.md."""
from __future__ import annotations

import html
import itertools
import json
import random
from pathlib import Path
from statistics import mean

NAMES = {"one": "one agent, one go", "kept": "one agent, kept at it", "team": "AgentOS"}
COLOURS = {"team": "#257de0", "kept": "#f47230", "one": "#00b894"}
ORDER = ("commonmark", "toml", "jsonschema", "jmespath", "tickets", "quiz", "sheet", "backlog")
DRAWS = 10_000


def place(record: dict) -> tuple:
    return ORDER.index(record["task"]) if record["task"] in ORDER else 99, record["task"], record["n"]


def load(folder: Path) -> list[dict]:
    return sorted((json.loads(p.read_text("utf-8")) for p in folder.glob("*.json")), key=place)


def whole(rows: list[dict]) -> bool:
    """Whether these built several tasks at once, as one project."""
    return bool(rows) and "parts" in rows[0]


def parts(rows: list[dict]) -> list[dict]:
    """The parts of a project, as if each had been a task of its own."""
    return sorted(({**r, "task": p, "score": {s: x[p] for s, x in r["score"].items()}} for r in rows for p in r["parts"]), key=place) if whole(rows) else rows


def share(record: dict, side: str) -> float:
    """How many of the hidden tests passed, in percent. Every part of a project counts the same."""
    s = record["score"][side]
    return 100 * s["passed"] / s["of"] if "of" in s else mean(100 * x["passed"] / x["of"] for x in s.values())


def by_task(rows: list[dict], value) -> dict[str, list[float]]:
    found: dict[str, list[float]] = {}
    for r in rows:
        found.setdefault(r["task"], []).append(value(r))
    return found


def overall(rows: list[dict], side: str) -> float:
    """Every task counts the same, however many tests it has and however often it was built."""
    return mean(map(mean, by_task(rows, lambda r: share(r, side)).values()))


def compare(rows: list[dict], other: str) -> dict:
    """AgentOS against one of the others: the difference, how sure it is, and what the rule makes of it."""
    rng = random.Random(1)
    if whole(rows):  # what differs is how a build went, so it's the builds that are drawn, and dealt out to the sides in all ways
        mine, theirs = [share(r, "team") for r in rows], [share(r, other) for r in rows]
        k, apart = len(rows), mean(mine) - mean(theirs)
        draws = sorted(mean(rng.choices(mine, k=k)) - mean(rng.choices(theirs, k=k)) for _ in range(DRAWS))
        p = mean(abs(2 * sum(some) - sum(mine + theirs)) >= k * abs(apart) - 1e-9 for some in itertools.combinations(mine + theirs, k))
    else:
        found = by_task(rows, lambda r: share(r, "team") - share(r, other))
        tasks, means = [*found.values()], [mean(v) for v in found.values()]
        apart = mean(means)
        draws = sorted(mean(mean(rng.choices(v, k=len(v))) for v in rng.choices(tasks, k=len(tasks))) for _ in range(DRAWS))
        p = mean(abs(sum(s * m for s, m in zip(signs, means))) >= abs(sum(means)) - 1e-9 for signs in itertools.product((1, -1), repeat=len(means)))
    low, high = draws[DRAWS // 40], draws[-DRAWS // 40 - 1]
    return {"team": overall(rows, "team"), "other": overall(rows, other), "apart": apart, "low": low, "high": high, "p": p,
            "says": "better" if low > 0 and p < 0.05 else "worse" if high < 0 and p < 0.05 else "open"}


def answer(rows: list[dict], other: str) -> str:
    c = compare(rows, other)
    than = {"one": "one agent that had one go", "kept": "one agent that was kept at it"}[other]
    start = {"better": f"**AgentOS did better than {than}.**", "worse": f"**AgentOS did worse than {than}.**", "open": f"**This can't tell whether AgentOS does better than {than}.**"}[c["says"]]
    apart = "the same" if abs(c["apart"]) < 0.05 else f"{abs(c['apart']):.1f} points {'less' if c['apart'] < 0 else 'more'}"
    sure = f" (95% interval {c['low']:+.1f} to {c['high']:+.1f}, p = {c['p']:.3f})." if len(rows) > 1 else ". With one build on each side, nobody can say how much of that is chance."
    return f"{start} It passed {c['team']:.1f}% of the hidden tests, and the other one {c['other']:.1f}%. That's {apart}{sure}"


def table(head: list[str], rows: list[list[str]]) -> str:
    line = lambda cells: f"| {' | '.join(cells)} |"
    return "\n".join([line(head), line(["---"] + ["---:"] * (len(head) - 1)), *map(line, rows)])


def scores(rows: list[dict]) -> str:
    sides, what, rows = ("one", "kept", "team"), "part" if whole(rows) else "task", parts(rows)
    out = []
    for task in dict.fromkeys(r["task"] for r in rows):
        mine = [r for r in rows if r["task"] == task]
        out.append([task, f"{mine[0]['score']['team']['of']:,}", *(f"{mean(share(r, s) for r in mine):.1f}%" for s in sides)])
    out.append([f"**All {what}s**", "", *(f"**{overall(rows, s):.1f}%**" for s in sides)])
    out.append(["Passed every test", "", *(f"{sum(r['score'][s]['passed'] == r['score'][s]['of'] for r in rows)} of {len(rows)}" for s in sides)])
    return table([what.capitalize(), "Hidden tests", *(NAMES[s][0].upper() + NAMES[s][1:] for s in sides)], out)


def effort(rows: list[dict]) -> str:
    """What it took, for one build of one task, or of the whole project."""
    sides = ("one", "kept", "team")
    each = lambda key: [mean(map(mean, by_task(rows, lambda r, s=s: r[s][key]).values())) for s in sides]
    out = [["Minutes", *(f"{x / 60:.0f}" for x in each("seconds"))]]
    if any(each("cost")):
        out.append(["Dollars, as the CLI counts them", *(f"{x:.2f}" for x in each("cost"))])
    used = lambda r, s: sum((r[s].get("used") or {}).values())
    if all(used(r, s) for r in rows for s in sides):
        out.append(["Tokens, including what was read again", *(f"{mean(map(mean, by_task(rows, lambda r, s=s: used(r, s)).values())):,.0f}" for s in sides)])
    return table(["For one build", *(NAMES[s][0].upper() + NAMES[s][1:] for s in sides)], out)


def chart(rows: list[dict]) -> str:
    """For each task a lane per side: a small dot for each build, a big one for the average."""
    builds, rows = rows if whole(rows) else [], parts(rows)
    tasks = [*dict.fromkeys(r["task"] for r in rows)]
    sides, wide, left, right, lane, high = ("one", "kept", "team"), 760, 118, 58, 13, 52
    points = [share(r, s) for r in rows for s in sides]
    first = max(0, int((min(points) - 1) // 10 * 10))
    step = 10 if first >= 40 else 20
    x = lambda v: left + (v - first) / (100 - first) * (wide - left - right)
    top, y = 62, lambda i, k: 62 + i * high + high / 2 + (k - 1) * lane + (10 if i == len(tasks) else 0)
    tall = top + (len(tasks) + 1) * high + 10 + 44
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {wide} {tall}" width="{wide}" height="{tall}" font-family="system-ui, -apple-system, Segoe UI, sans-serif" font-size="13" role="img" '
           'aria-label="How many of the hidden tests passed, for each task and side">',
           f'<rect width="{wide}" height="{tall}" fill="#ffffff"/>']
    at = left
    for s in sides:
        out.append(f'<circle cx="{at + 6}" cy="22" r="6" fill="{COLOURS[s]}"/><text x="{at + 18}" y="26.5" fill="#191919">{NAMES[s][0].upper() + NAMES[s][1:]}</text>')
        at += 40 + 7.1 * len(NAMES[s])
    for v in range(first, 101, step):
        out.append(f'<line x1="{x(v):.1f}" x2="{x(v):.1f}" y1="{top - 8}" y2="{tall - 40}" stroke="#e6e6e6"/><text x="{x(v):.1f}" y="{tall - 22}" text-anchor="middle" fill="#666666" font-size="12">{v}%</text>')
    out.append(f'<text x="{left}" y="{tall - 5}" fill="#666666" font-size="12">Hidden tests passed. Small dots are single builds, big ones the average.</text>')
    out.append(f'<line x1="14" x2="{wide - 14}" y1="{top + len(tasks) * high + 5}" y2="{top + len(tasks) * high + 5}" stroke="#c9c9c9"/>')
    for i, task in enumerate([*tasks, "All parts" if builds else "All tasks"]):
        last = i == len(tasks)
        out.append(f'<text x="14" y="{y(i, 1) + 4.5:.1f}" fill="#191919"{" font-weight=" + chr(34) + "600" + chr(34) if last else ""}>{html.escape(task)}</text>')
        for k, s in enumerate(sides):
            mine = [share(r, s) for r in (builds if last else rows) if last or r["task"] == task]
            big = overall(rows, s) if last else mean(mine)
            if len(mine) > 1:
                out.append(f'<line x1="{x(min(mine)):.1f}" x2="{x(max(mine)):.1f}" y1="{y(i, k):.1f}" y2="{y(i, k):.1f}" stroke="{COLOURS[s]}" stroke-width="2" stroke-opacity="0.35"/>')
                out += [f'<circle cx="{x(v):.1f}" cy="{y(i, k):.1f}" r="2.5" fill="{COLOURS[s]}" fill-opacity="0.55"/>' for v in mine]
            out.append(f'<circle cx="{x(big):.1f}" cy="{y(i, k):.1f}" r="6" fill="{COLOURS[s]}" stroke="#ffffff" stroke-width="2"><title>{html.escape(task)}, {NAMES[s]}: {big:.1f}%</title></circle>')
            if last:
                out.append(f'<text x="{x(max([big, *mine])) + 11:.1f}" y="{y(i, k) + 4:.1f}" fill="#191919" font-size="12">{big:.1f}%</text>')
    return "\n".join([*out, "</svg>"]) + "\n"


def span(values, what: str) -> str:
    """How many there were: "3 tasks", or "1 to 4 tasks" if it differs."""
    low, high = min(values), max(values)
    return f"{low}{f' to {high}' if high != low else ''} {what}{'' if low == high == 1 else 's'}"


def notes(rows: list[dict], folder: Path) -> list[str]:
    """What else someone should know who wants to believe the numbers."""
    teams, v, a = [r["team"] for r in rows], rows[0]["versions"], rows[0]["agent"]
    count = lambda n, what: f"{n} {what}{'' if n == 1 else 's'}"
    landed = sum(t["landed"] == "by itself" for t in teams)
    days = sorted({r["begun"][:10] for r in rows})
    early = sum(r["kept"]["cost" if r["team"]["cost"] and r["one"]["cost"] else "tokens"] < r["team"]["cost" if r["team"]["cost"] and r["one"]["cost"] else "tokens"] for r in rows)
    out = [f"{count(len(rows), 'match')[:-1] + 'es' if len(rows) != 1 else '1 match'}, each with both sides, begun {f'from {days[0]} to {days[-1]}' if days[1:] else f'on {days[0]}'}." +
           (f" In each of them, both built the whole project with its {len(rows[0]['parts'])} parts." if whole(rows) else ""),
           f"Everyone was `{a['model']}`" + (f" at {a['effort']} effort" if a["effort"] else "") + (f". AgentOS could use {', '.join(rows[0]['may_use'])}" if rows[0]["may_use"] != [a["name"]] else "") +
           f". AgentOS {v['agentos']} (commit `{v['commit'][:7]}`{', with changes that were not committed' if any(r['versions']['changed'] for r in rows) else ''}), {a['cli']} {v['cli']}, Python {v['python']}.",
           f"AgentOS used {span([t['agents'] for t in teams], 'agent')} and {span([len(t['tasks']) for t in teams], 'task')}. "
           f"{mean(t['leading'] / t['cost'] if t['cost'] else 0 for t in teams):.0%} of what it cost was the orchestrator's: planning, writing tests and reviewing.",
           f"In {landed} of {len(rows)} matches AgentOS brought its work into the branch by itself, in {sum(t['landed'] == 'when told to' for t in teams)} after `agentos land`, "
           f"and in {sum(t['landed'] == 'no' for t in teams)} there was nothing to bring in.",
           f"The agent that was kept at it checked its work {span([len(r['kept']['goes']) - 1 for r in rows], 'more time')}. In {early} of {len(rows)} matches it found nothing more to change before it had cost as much as AgentOS."]
    out.append("Both sides were shut off: they could see only their own folder, and reach only the service of their model." if all(r["shut_off"] for r in rows) else
               "The sides were not shut off from the rest of the computer in every match, so it was up to the models not to look at the tests or to download anything.")
    if odd := [f"{r['task']}-{r['n']}, {NAMES[s]}: {x}" for r in rows for s in ("kept", "team") for x in r[s].get("odd", ())]:
        out.append(f"Things that look like someone wanted help from outside: {len(odd)}. They are in the records under `odd`.")
    cut = folder / "cut-off.jsonl"
    n = len(cut.read_text("utf-8").splitlines()) if cut.exists() else 0
    out.append(f"{count(n, 'attempt')} {'was' if n == 1 else 'were'} cut off by an outage or a used-up limit and done again. They are in `cut-off.jsonl`." if n else "No match was cut off.")
    return out


def practice(results: Path) -> str:
    """The table in ../README.md with all the rounds of practice."""
    cell = lambda r, s: f"{share(r, s):.1f}%, {max(1, r[s]['seconds'] / 60):.0f} min, ${r[s]['cost']:.2f}"
    return table(["Round", "What was built", *(NAMES[s][0].upper() + NAMES[s][1:] for s in ("one", "kept", "team"))],
                 [[f"[{f.name[9:]}](results/{f.name}/README.md)", " + ".join(r.get("parts", [r["task"]])), *(cell(r, s) for s in ("one", "kept", "team"))] for f in sorted(results.glob("practice-*")) for r in load(f)])


def save(folder: Path) -> None:
    rows = load(folder)
    if not rows:
        raise SystemExit(f"There are no records in {folder}.")
    (folder / "chart.svg").write_text(chart(rows), "utf-8", newline="\n")
    practice = "This was practice: these tasks were used to try out the measurement and to improve AgentOS, so they prove nothing.\n\n" if not {r["task"] for r in parts(rows)} <= {*ORDER} else ""
    text = [f"# {folder.name}", practice + answer(rows, "one"), answer(rows, "kept"), "![How many of the hidden tests passed, for each task and side](chart.svg)", scores(rows), "What it took, on average:", effort(rows),
            "## What was measured", "\n".join(f"- {x}" for x in notes(rows, folder)),
            "[How this works, and the rule for the answers](../../README.md). Each `.json` here is the record of a match, and the `.tar.xz` next to it has what both sides built. "
            f"`python3 benchmark/bench.py grade {folder.name}` runs the hidden tests on that again, and `report` writes this page."]
    (folder / "README.md").write_text("\n\n".join(text) + "\n", "utf-8", newline="\n")
