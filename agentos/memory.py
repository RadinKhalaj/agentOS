"""What is remembered from one run to the next.

About a project, in .agentos/memory.json next to its runs: what was decided and why, who worked on it, and what each run came to: what was asked
for, what was said, who built what, and how it ended. About the models, for all projects, next to the global config: how their work held up. The
first is told to everyone who works on the project, the second to the orchestrator. Nothing is committed or sent anywhere else.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from . import config, system

DECISIONS, RUNS, WORK, LESSONS = 60, 8, 5, 20  # how many are kept: decisions that hold, earlier runs, tasks per person, and what was learned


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


def learned(raw) -> list[dict]:
    """Lessons as the orchestrator gave them."""
    return [{"title": str(d["title"]).strip()[:120], "lesson": str(d["lesson"]).strip()[:600]} for d in (raw if isinstance(raw, list) else [])
            if isinstance(d, dict) and str(d.get("title", "")).strip() and str(d.get("lesson", "")).strip()][:5]


def merge(old: list[dict], new: list[dict]) -> list[dict]:
    """A new decision about the same thing takes the place of the old one."""
    fresh = {_key(d["title"]) for d in new}
    return [*(d for d in old if _key(d["title"]) not in fresh), *new]


def account(s: dict, said=(), files=None) -> dict:
    """What a run came to, for whoever works on the project after it. `said` is the conversation with the user, and `files` what each task changed."""
    role = {m["id"]: m["role"] for m in s["team"]}
    short = lambda text, most: " ".join(str(text).split())[:most]
    part = {i: x.get("area", "") for i, x in (("orchestrator", s.get("lead") or {}), *((x["id"], x) for x in s.get("leads") or ()))}
    return {"id": s["id"], "t": time.time(), "goal": s["goal"][:3000], "result": s["result"][:2500] or s.get("error", "")[:600], "status": s["status"], "landed": bool(s["landed"]),
            "said": [str(x)[:700] for x in said][-12:], "rules": ((s.get("plan") or {}).get("conventions") or "")[:3000],
            "built": [{"title": t["title"][:120], "by": role.get(t["owner"], ""), "files": [*(files or {}).get(t["id"], t["files"])][:12], "note": short(t["note"], 800)} for t in s["tasks"] if t["status"] == "done"],
            "left": [{"title": t["title"][:120], "why": ("It's in the project, but was never approved. " if t.get("sha") else "") + short(t["error"], 200)} for t in s["tasks"] if t["status"] != "done"][:12],
            "team": [{"role": m["role"], "agent": m["agent"], "leads": [n for i in m.get("leads") or () if (n := part.get(i))]} for m in s["team"] if not m.get("gone")]}


class Memory:
    """What we know about one project."""

    def __init__(self, root: Path):
        self.path = root / ".agentos" / "memory.json"
        data = _load(self.path)
        self.decisions: list[dict] = [d for d in data.get("decisions") or [] if isinstance(d, dict) and d.get("title") and d.get("decision")]
        self.people: list[dict] = [p for p in data.get("people") or [] if isinstance(p, dict) and p.get("id") and p.get("role")]
        self.runs: list[dict] = [r for r in data.get("runs") or [] if isinstance(r, dict) and r.get("goal")]
        self.lessons: list[dict] = [x for x in data.get("lessons") or [] if isinstance(x, dict) and x.get("title") and x.get("lesson")]

    def save(self) -> None:
        _save(self.path, {"decisions": self.decisions[-DECISIONS:], "people": self.people, "runs": self.runs[-RUNS:], "lessons": self.lessons[-LESSONS:]})

    def person(self, mid: str, role: str) -> dict | None:
        """Whoever had this name and did the same job before."""
        return next((p for p in self.people if p["id"] == mid and _key(p["role"]) == _key(role)), None)

    def tell(self, s: dict, said=(), files=None) -> None:
        """How a run stands, once, also if it is continued later. What it took over from earlier ones lands together with it."""
        here = {x["run"] for x in s.get("onto") or ()} if s["landed"] else ()
        self.runs = sorted([*({**r, "landed": True} if r.get("id") in here else r for r in self.runs if r.get("id") != s["id"]), account(s, said, files)], key=lambda r: str(r.get("id", "")))[-RUNS:]

    def keep(self, s: dict, said=(), files=None) -> None:
        """A run is over. What it decided and who did what counts from now on, if anything was merged."""
        done = [t for t in s["tasks"] if t["status"] == "done"]
        if not done:
            self.tell(s, said, files)
            return self.save()
        settled = [{"title": t["topic"][:120], "decision": t["outcome"][:1500], "why": "settled in a conversation"} for t in s.get("talks", []) if t["outcome"]]
        self.decisions = merge(self.decisions, [{**d, "run": s["id"], "t": time.time()} for d in merge(settled, s.get("decisions", []))])[-DECISIONS:]
        self.tell(s, said, files)
        self.lessons = merge(self.lessons, [{**x, "run": s["id"], "t": time.time()} for x in s.get("lessons", [])])[-LESSONS:]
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

    def more(self, run: str, said) -> None:
        """Something more was said about a run that is over."""
        for r in self.runs:
            if r.get("id") == run:
                r["said"] = [str(x)[:700] for x in said][-12:]
                self.save()

    def forget(self, what: str) -> bool:
        """`what` is a decision's or a lesson's title, someone's name, or "all"."""
        count = lambda: len(self.decisions) + len(self.people) + len(self.runs) + len(self.lessons)
        before = count()
        if what == "all":
            self.decisions, self.people, self.runs, self.lessons = [], [], [], []
        else:
            self.decisions = [d for d in self.decisions if _key(d["title"]) != _key(what)]
            self.lessons = [x for x in self.lessons if _key(x["title"]) != _key(what)]
            self.people = [p for p in self.people if p["id"] != what]
        self.save()
        return count() < before


class Record:
    """How each model's work has held up, on this computer."""

    def __init__(self, pretend: bool = False) -> None:
        self.path = config.global_path().with_name("record.json")
        self.pretend = pretend  # a simulation says nothing about real models

    def all(self) -> dict[str, dict]:
        return {} if self.pretend else {k: v for k, v in _load(self.path).items() if isinstance(v, dict)}

    def add(self, model: str, t: dict, merged: bool, spent=(0, 0.0)) -> None:
        """A task was merged, or taken away from the model because it didn't get it to pass.
        `spent` is what the model itself used on it: (tokens, dollars), where 0 means that its CLI doesn't say."""
        if not model or self.pretend:
            return
        data = self.all()
        r = data.setdefault(model, {})
        first = merged and not t.get("sent") and not t.get("handovers")
        worked = sum((x["end"] or time.time()) - x["start"] for x in t["spans"] if x["agent"] == t["agent"])
        guess = t.get("minutes") or 0
        for k, n in {"guessed": guess, "took": worked / 60 if guess else 0, "guesses": int(guess > 0), "merged": int(merged), "gave_up": int(not merged), "first_time": int(first), "sent_back": t.get("sent", 0),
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
        off = r["took"] / r["guessed"] if r.get("guesses", 0) >= 3 and r.get("guessed") else 1
        slip = f", which is {off:.1f} times what was estimated" if off > 1.3 or off < 0.7 else ""
        return (f"So far {n} task{'s' * (n != 1)} here: {r.get('first_time', 0)} approved at the first try{hard}, {r.get('gave_up', 0)} taken away, "
                f"about {max(1, round(r.get('minutes', 0) / n))} min each{slip}")
