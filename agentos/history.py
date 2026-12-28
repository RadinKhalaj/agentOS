"""Earlier runs of a project: how they went, and finding what was said in them. Reads what each run left in .agentos/runs."""

from __future__ import annotations

import json
from pathlib import Path

from . import system
from .leads import called

# The groups you can choose from. What agents do step by step only turns up when you search for it.
GROUPS = {
    "talk": ("goal", "chat", "msg", "plan", "result", "talk", "decision"),
    "work": ("step", "team", "done", "rollback"),
    "checks": ("test", "verify", "review", "revise", "opinion", "qa", "audit", "ask"),
    "problems": ("warn", "error"),
}
NOTABLE = {k for kinds in GROUPS.values() for k in kinds}
MOST = 200


def _state(path: Path) -> dict | None:
    try:
        s = json.loads(system.read(path / "state.json"))
        return s if isinstance(s, dict) and s.get("goal") and isinstance(s.get("tasks"), list) else None
    except (OSError, ValueError):
        return None


def _all(folder: Path) -> list[tuple[Path, dict]]:
    """Newest first."""
    found = [(p, s) for p in (folder.iterdir() if folder.is_dir() else ()) if (s := _state(p))]
    return sorted(found, key=lambda x: x[1].get("created") or 0, reverse=True)


def title(goal: str) -> str:
    lines = goal.strip().splitlines()
    return lines[0][:160] if lines else ""


def runs(folder: Path) -> list[dict]:
    out = []
    for path, s in _all(folder):
        done = [t for t in s["tasks"] if t.get("status") == "done"]
        out.append({"id": path.name, "goal": title(s["goal"]), "status": s.get("status", ""), "created": s.get("created"), "ended": s.get("ended"),
                    "tasks": len(s["tasks"]), "merged": len(done), "first": sum(not t.get("sent") and not t.get("handovers") for t in done),
                    "tokens": s.get("tokens") or 0, "cost": s.get("cost") or 0, "landed": bool(s.get("landed"))})
    return out


def _events(path: Path, s: dict, must: str):
    """What happened in a run, oldest first. `must` is something each line has to contain, to skip the others quickly."""
    if s["goal"]:
        yield {"n": -1, "t": s.get("created") or 0, "kind": "goal", "task": "", "agent": "", "text": s["goal"], "by": s.get("by", "")}
    try:
        with open(path / "events.jsonl", encoding="utf-8", errors="replace") as f:
            for line in f:
                if must and must not in line.lower():
                    continue
                try:
                    e = json.loads(line)
                except ValueError:  # cut off by a crash
                    continue
                if isinstance(e, dict) and isinstance(e.get("text"), str):
                    yield e
    except OSError:
        pass


def search(folder: Path, words: str = "", run: str = "", group: str = "") -> dict:
    """Every event that has all of the words, newest first. Without words: what was notable."""
    want = words.lower().split()
    # Text is stored as JSON, so only plain words can be looked for before it is read.
    must = next((w for w in sorted(want, key=len, reverse=True) if w.isascii() and w.isalnum()), "")
    kinds, hits, more = GROUPS.get(group), [], False
    for path, s in _all(folder):
        if run and path.name != run:
            continue
        names = {t["id"]: t["title"] for t in s["tasks"]}
        roles = {m["id"]: m["role"] for m in s.get("team") or []}
        roles |= {i: (name := called(s, i))[:1].upper() + name[1:] for i in ("orchestrator", *(x["id"] for x in s.get("leads") or []))}
        found = []
        for e in _events(path, s, must):
            kind = e.get("kind")
            if kind == "out" or (kind not in kinds if kinds else not want and kind not in NOTABLE):
                continue
            task = names.get(e.get("task"), "")
            hay = f"{e['text']}\n{task}".lower()
            if all(w in hay for w in want):
                found.append((e, task))
        for e, task in reversed(found):
            if len(hits) >= MOST:
                more = True
                break
            who = lambda i: {"you": "You", "everyone": "everyone"}.get(i) or roles.get(i, i)
            hits.append({"run": path.name, "goal": title(s["goal"]), "n": e.get("n", 0), "t": e.get("t", 0), "kind": e["kind"], "task": e.get("task", ""), "title": task,
                         "text": _around(e["text"], want), "by": e.get("by", ""), "agent": e.get("agent", ""),
                         **({"from": who(e.get("sender", "")), "to": [who(i) for i in e.get("to", [])]} if e["kind"] == "msg" else {})})
        if more:
            break
    return {"hits": hits, "more": more}


def _around(text: str, words: list[str], size: int = 700) -> str:
    """The part of a long text where the first word is."""
    if len(text) <= size:
        return text
    at = min((i for w in words if (i := text.lower().find(w)) >= 0), default=0)
    start = max(0, min(at - size // 3, len(text) - size))
    return ("…" if start else "") + text[start:start + size] + ("…" if start + size < len(text) else "")
