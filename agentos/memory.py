"""What is remembered from one run to the next.

About a project, in .agentos/memory.json next to its runs: what was decided and why, who worked on it, and how earlier runs
ended. About the models, for all projects, next to the global config: how their work held up. Both are only read by the
orchestrator and shown to the user. Nothing is committed or sent anywhere else.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from . import config, system

DECISIONS, RUNS, WORK = 60, 5, 5  # how many are kept: decisions that hold, earlier runs, and tasks per person


def _load(path: Path) -> dict:
    try:
        data = json.loads(system.read(path))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):  # not there yet, or damaged: better to start over than not to start
        return {}


def _save(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    system.write(tmp, json.dumps(data, indent=1))
    system.swap_in(tmp, path)


def _key(text: str) -> str:
    return " ".join(str(text).lower().split())


def tidy(raw) -> list[dict]:
    """Decisions as the orchestrator gave them, without any that say nothing."""
    out = []
    for d in raw if isinstance(raw, list) else []:
        if isinstance(d, dict) and str(d.get("title", "")).strip() and str(d.get("decision", "")).strip():
            out.append({k: str(d.get(k, "")).strip()[:n] for k, n in (("title", 120), ("decision", 1500), ("why", 600))})
    return out


def merge(old: list[dict], new: list[dict]) -> list[dict]:
    """A new decision about the same thing takes the place of the old one."""
    fresh = {_key(d["title"]) for d in new}
    return [*(d for d in old if _key(d["title"]) not in fresh), *new]


class Memory:
    """What we know about one project."""

    def __init__(self, root: Path):
        self.path = root / ".agentos" / "memory.json"
        data = _load(self.path)
        self.decisions: list[dict] = [d for d in data.get("decisions") or [] if isinstance(d, dict) and d.get("title") and d.get("decision")]
        self.people: list[dict] = [p for p in data.get("people") or [] if isinstance(p, dict) and p.get("id") and p.get("role")]
        self.runs: list[dict] = [r for r in data.get("runs") or [] if isinstance(r, dict) and r.get("goal")]

    def save(self) -> None:
        _save(self.path, {"decisions": self.decisions[-DECISIONS:], "people": self.people, "runs": self.runs[-RUNS:]})

    def person(self, mid: str, role: str) -> dict | None:
        """Whoever had this name and did the same job before."""
        return next((p for p in self.people if p["id"] == mid and _key(p["role"]) == _key(role)), None)

    def keep(self, s: dict) -> None:
        """A run is over and some of it was merged. Remember it, once, also if it is continued later."""
        done = [t for t in s["tasks"] if t["status"] == "done"]
        settled = [{"title": t["topic"][:120], "decision": t["outcome"][:1500], "why": "settled in a conversation"} for t in s.get("talks", []) if t["outcome"]]
        self.decisions = merge(self.decisions, [{**d, "run": s["id"], "t": time.time()} for d in merge(settled, s.get("decisions", []))])[-DECISIONS:]
        self.runs = [*(r for r in self.runs if r.get("id") != s["id"]),
                     {"id": s["id"], "t": time.time(), "goal": s["goal"][:600], "result": s["result"][:1500], "status": s["status"]}][-RUNS:]
        for m in s["team"]:
            mine = [{"run": s["id"], "title": t["title"], "note": t["note"][:900]} for t in done if t["owner"] == m["id"]]
            if not mine:
                continue
            old = self.person(m["id"], m["role"]) or {"work": [], "tasks": 0}
            again = [w for w in old["work"] if w.get("run") == s["id"]]
            p = {**{k: m[k] for k in ("id", "role", "agent", "effort", "instructions")}, "tasks": old["tasks"] - len(again) + len(mine),
                 "work": [*(w for w in old["work"] if w.get("run") != s["id"]), *mine][-WORK:]}
            self.people = [*(x for x in self.people if x["id"] != m["id"]), p][-24:]
        self.save()

    def forget(self, what: str) -> bool:
        """`what` is a decision's title, someone's name, or "all"."""
        before = len(self.decisions) + len(self.people) + len(self.runs)
        if what == "all":
            self.decisions, self.people, self.runs = [], [], []
        else:
            self.decisions = [d for d in self.decisions if _key(d["title"]) != _key(what)]
            self.people = [p for p in self.people if p["id"] != what]
        self.save()
        return len(self.decisions) + len(self.people) + len(self.runs) < before


class Record:
    """How each model's work has held up, on this computer."""

    def __init__(self) -> None:
        self.path = config.global_path().with_name("record.json")

    def all(self) -> dict[str, dict]:
        return {k: v for k, v in _load(self.path).items() if isinstance(v, dict)}

    def add(self, model: str, t: dict, merged: bool, spent=(0, 0.0)) -> None:
        """A task was merged, or taken away from the model because it didn't get it to pass.
        `spent` is what the model itself used on it: (tokens, dollars), where 0 means that its CLI doesn't say."""
        if not model:
            return
        data = self.all()
        r = data.setdefault(model, {})
        first = merged and not t.get("sent") and not t.get("handovers")
        worked = sum((x["end"] or time.time()) - x["start"] for x in t["spans"] if x["agent"] == t["agent"])
        for k, n in {"merged": int(merged), "gave_up": int(not merged), "first_time": int(first), "sent_back": t.get("sent", 0),
                     "minutes": worked / 60, "tokens": spent[0], "counted": int(spent[0] > 0), "cost": spent[1], "priced": int(spent[1] > 0), f"{t.get('difficulty') or 'normal'}": 1, f"{t.get('difficulty') or 'normal'}_first": int(first)}.items():
            r[k] = round(r.get(k, 0) + n, 4)
        try:
            _save(self.path, data)
        except OSError:
            pass  # keeping score isn't worth stopping for

    def says(self, model: str) -> str:
        r = self.all().get(model) or {}
        n = r.get("merged", 0) + r.get("gave_up", 0)
        if not n:
            return ""
        hard = f", {r.get('hard_first', 0)} of {r['hard']} hard ones" if r.get("hard") else ""
        return (f"So far {n} task{'s' * (n != 1)} here: {r.get('first_time', 0)} approved at the first try{hard}, {r.get('gave_up', 0)} taken away, "
                f"about {max(1, round(r.get('minutes', 0) / n))} min each")
