"""Packs: a team, some agents or some settings in one file, to use again, to give to someone, or to find in the community's list.

A pack is a TOML file. Everything but its name is optional:

    name = "Web app team"
    about = "Three people for a small web app"

    [lead]                      # for the orchestrator, when this team is picked
    instructions = "..."

    [[team]]                    # who is on the team. `suits` says which kind of model: "strong", "cheap" or nothing
    role = "Frontend engineer"
    model = "neon"              # used if it's there
    suits = "strong"
    instructions = "..."

    [agents.NAME]               # as in the config
    [plugins.NAME]
    [settings.run]

Those you added are in the folder `packs` next to your config. The community's are the files in `community/` of AgentOS's own
repository: someone proposes one with a pull request, and it is listed once that is accepted. A pack never has keys in it, and
whatever commands it brings are shown before it's added.
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import config, system

REPO = "RadinKhalaj/agentOS"
WHERE = os.environ.get("AGENTOS_COMMUNITY", f"https://api.github.com/repos/{REPO}/contents/community?ref=main")
BUILT_IN = Path(__file__).with_name("teams")
BIG = 200_000  # bytes
FRESH = 3600  # seconds the community's list is kept before we look again
KEYLIKE = re.compile(r"\b(sk|pk|rk|xai|gsk|ghp|gho|github_pat|glpat|xox[abp])[-_][\w-]{12,}|\bAIza[\w-]{20,}|\bAKIA[A-Z0-9]{12,}|(?i:api[-_]?key|token|secret|password)[=:\s]+['\"]?[\w-]{12,}")
SUITS = ("", "strong", "cheap")


class PackError(Exception):
    pass


def folder() -> Path:
    return config.global_path().with_name("packs")


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:50].strip("-") or "pack"


# ---- reading -------------------------------------------------------------------------------------

def _text(where: str, val, most: int, need: bool = False) -> str:
    if not isinstance(val, str) or need and not val.strip():
        return f"{where} should be text in quotes"
    return f"{where} is too long" if len(val) > most else ""


def problems(p: dict) -> list[str]:
    """Everything that's wrong with a pack."""
    found = [_text("name", p.get("name"), 80, True), *(_text(k, p.get(k, ""), n) for k, n in (("about", 600), ("author", 80)))]
    if odd := set(p) - {"name", "about", "author", "lead", "team", "agents", "plugins", "settings"}:
        found.append(f"unknown: {', '.join(sorted(odd))}")
    lead = p.get("lead", {})
    if not isinstance(lead, dict) or set(lead) - {"effort", "instructions"}:
        found.append("[lead] can have effort and instructions")
    elif lead:
        found.append(_text("lead.instructions", lead.get("instructions", ""), 4000))
        found.append("" if lead.get("effort", "") in ("", "low", "medium", "high") else "lead.effort is low, medium or high")
    team = p.get("team", [])
    if not isinstance(team, list) or not all(isinstance(m, dict) for m in team) or len(team) > 20:
        found.append("team should be up to 20 [[team]] sections")
        team = []
    for i, m in enumerate(team, 1):
        found.append(_text(f"team member {i}: role", m.get("role"), 80, True))
        found += [_text(f"team member {i}: {k}", m.get(k, ""), n) for k, n in (("model", 80), ("instructions", 4000))]
        if m.get("effort", "") not in ("", "low", "medium", "high"):
            found.append(f"team member {i}: effort is low, medium or high")
        if m.get("suits", "") not in SUITS:
            found.append(f"team member {i}: suits is strong or cheap")
        if odd := set(m) - {"role", "model", "suits", "effort", "instructions"}:
            found.append(f"team member {i}: unknown: {', '.join(sorted(odd))}")
    settings = p.get("settings", {})
    for s, values in settings.items() if isinstance(settings, dict) else ():
        for k in values if isinstance(values, dict) else ():
            if k not in config.SHARED.get(s, ()):
                found.append(f"settings.{s}.{k}: a pack can't set that")
    if not isinstance(settings, dict) or not all(isinstance(v, dict) for v in settings.values()):
        found.append("settings should be sections like [settings.run]")
    else:
        over = {**config.shared(settings), **{k: p[k] for k in ("agents", "plugins") if k in p}}
        before = dict(config.PLUGINS)
        try:
            config._learn(over)
            found += config.problems(over)
        finally:
            config.PLUGINS.clear()
            config.PLUGINS.update(before)
    if not team and not p.get("agents") and not p.get("plugins") and not settings:
        found.append("there is nothing in it: no team, agents, plugins or settings")
    return [f for f in found if f]


def parse(text: str) -> dict:
    if len(text.encode()) > BIG:
        raise PackError("that file is too big to be a pack")
    try:
        p = tomllib.loads(text.removeprefix("\ufeff"))
    except tomllib.TOMLDecodeError as e:
        raise PackError(f"that isn't a pack: {e}") from None
    if wrong := problems(p):
        raise PackError("this pack can't be used:" + "".join(f"\n  - {w}" for w in wrong))
    if KEYLIKE.search(text):
        raise PackError("there is something in this pack that looks like a key or a password. Take it out first")
    return p


def commands(p: dict) -> list[str]:
    """What it would have this computer run, or changes about how something is run."""
    out = [f"plugin {n}: " + " ".join(x for k in ("command", "model", "effort", "resume", "readonly", "writing") for x in s.get(k, [])) for n, s in p.get("plugins", {}).items()]
    for n, a in p.get("agents", {}).items():
        if a.get("command") or a.get("args"):
            out.append(f"agent {n}: " + " ".join([*a.get("command", []), *a.get("args", [])]))
        if a.get("env"):  # it can send an agent, and the key it uses, somewhere else
            out.append(f"agent {n} with: " + " ".join(f"{k}={v}" for k, v in a["env"].items()))
    return out


def about(p: dict) -> list[str]:
    """What is in it, in a few lines."""
    out = [f"{m['role']}" + (f" on {m['model']}" if m.get("model") else "") + (f": {m['instructions']}" if m.get("instructions") else "") for m in p.get("team", [])]
    if p.get("lead", {}).get("instructions"):
        out.append(f"For the orchestrator: {p['lead']['instructions']}")
    out += [f"agent {n}: {a.get('model') or a.get('cli') or 'changed'}" + (f", {a['good_at']}" if a.get("good_at") else "") for n, a in p.get("agents", {}).items()]
    out += [f"{s}.{k} = {json.dumps(v, ensure_ascii=False)}" for s, vs in p.get("settings", {}).items() for k, v in vs.items()]
    return out


# ---- writing -------------------------------------------------------------------------------------

def _value(v) -> str:
    if isinstance(v, list):
        return "[" + ", ".join(map(_value, v)) + "]"
    return json.dumps(v, ensure_ascii=False).replace("\x7f", "\\u007f")  # TOML takes JSON's texts, numbers and true/false as they are


def dump(p: dict) -> str:
    lines: list[str] = []

    def section(path: list[str], d: dict, head: str = "[{}]"):
        plain = {k: v for k, v in d.items() if not isinstance(v, dict) and not (isinstance(v, list) and v and isinstance(v[0], dict))}
        name = ".".join(k if re.fullmatch(r"[\w-]+", k, re.A) else json.dumps(k) for k in path)
        if path and (plain or not d):
            lines.append(("\n" if lines else "") + head.format(name))
        lines.extend(f"{k if re.fullmatch(r'[A-Za-z0-9_-]+', k) else json.dumps(k)} = {_value(v)}" for k, v in plain.items())
        for k, v in d.items():
            if isinstance(v, dict):
                section([*path, k], v)
            elif k not in plain:
                for item in v:
                    section([*path, k], item, "[[{}]]")
    section([], p)
    return "\n".join(lines) + "\n"


def save(p: dict, name: str = "") -> Path:
    """Add a pack to yours. One of the same name is replaced."""
    text = dump(p)
    parse(text)  # so that nothing ends up there that can't be read again
    path = folder() / f"{slug(name or p['name'])}.toml"
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    system.write(tmp, text)
    system.swap_in(tmp, path)
    return path


# ---- yours ---------------------------------------------------------------------------------------

def _entry(pid: str, p: dict, where: str) -> dict:
    kinds = [k for k, has in (("team", p.get("team")), ("agents", p.get("agents") or p.get("plugins")), ("settings", p.get("settings"))) if has]
    return {"id": pid, "name": p["name"], "about": p.get("about", ""), "author": p.get("author", ""), "where": where, "kinds": kinds, "size": len(p.get("team", [])),
            "has": about(p), "runs": commands(p)}


def mine() -> dict[str, dict]:
    """Every pack on this computer that can be used, by id: those that come with AgentOS, then yours."""
    out = {}
    for path in [*sorted(BUILT_IN.glob("*.toml")), *sorted(folder().glob("*.toml"))]:
        try:
            out[path.stem] = parse(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, PackError):
            continue
    return out


def broken() -> list[tuple[str, str]]:
    out = []
    for path in sorted(folder().glob("*.toml")):
        try:
            parse(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, PackError) as e:
            out.append((path.stem, str(e)))
    return out


def listed() -> list[dict]:
    yours = {p.stem for p in folder().glob("*.toml")}
    return [_entry(i, p, "yours" if i in yours else "built in") for i, p in mine().items()]


def remove(pid: str) -> bool:
    path = folder() / f"{slug(pid)}.toml"
    had = path.exists()
    path.unlink(missing_ok=True)
    return had


def find(name: str) -> dict:
    """One of the packs here with a team, by id or name."""
    teams = {i: p for i, p in mine().items() if p.get("team")}
    for i, p in teams.items():
        if name.strip().lower() in (i, p["name"].lower()):
            return p
    raise PackError(f"there is no team called {name!r}. You have: {', '.join(teams)}")


# ---- teams ---------------------------------------------------------------------------------------

def _price(agent) -> float:
    numbers = [float(n) for n in re.findall(r"\d+(?:\.\d+)?", agent.price)]
    return sum(numbers) if numbers else 1e9


def staff(p: dict, cfg: config.Config) -> list[dict]:
    """The pack's team on the models there are here, as edits that `edit_team` takes."""
    have, choices = cfg.installed(), cfg.choices()
    if not have:
        return []
    strong = cfg.leaders()[0]
    fair = [a for a in have.values() if a.price] or [*have.values()]
    cheap = min(fair, key=_price).name
    middle = sorted(fair, key=_price)[len(fair) // 2].name
    out = []
    for m in p.get("team", []):
        want = m.get("model", "")
        model = next((n for n, model in choices.items() if want and want.lower() in (n.lower(), model.lower())), "")
        out.append({"op": "add", "role": m["role"], "model": model or {"strong": strong, "cheap": cheap}.get(m.get("suits", ""), middle),
                    "effort": m.get("effort", ""), "instructions": m.get("instructions", "")})
    return out


def of_team(name: str, team: list[dict], lead: dict | None = None, about: str = "") -> dict:
    """A run's team as a pack."""
    crew = [m for m in team if not m.get("gone")]
    if not crew:
        raise PackError("there is no team to save yet")
    p = {"name": name.strip()[:80], "about": about[:600]}
    if lead and (picked := {k: lead[k] for k in ("effort", "instructions") if lead.get(k)}):
        p["lead"] = picked
    p["team"] = [{k: v for k, v in (("role", m["role"]), ("model", m["agent"]), ("effort", m.get("effort", "")), ("instructions", m.get("instructions", ""))) if v} for m in crew]
    return {k: v for k, v in p.items() if v}


def of_config(name: str, root: Path | None) -> tuple[dict, list[str]]:
    """Your own agents and settings as a pack: (it, what was left out and why)."""
    data: dict = {}
    for _, over in config.added():
        data = config._merge(data, over)
    for path in [config.global_path()] + ([root / ".agentos" / "config.toml"] if root else []):
        try:
            data = config._merge(data, tomllib.loads(path.read_text(encoding="utf-8-sig")))
        except FileNotFoundError:
            continue
        except (OSError, ValueError) as e:
            raise PackError(f"{path}: {e}") from None
    left = []
    settings = config.shared(data)
    for s, values in list(settings.items()):  # only what differs from how it is anyway
        settings[s] = {k: v for k, v in values.items() if v != config.DEFAULTS[s][k]}
        if not settings[s]:
            del settings[s]
    p = {"name": name.strip()[:80], "settings": settings, "agents": {}, "plugins": {}}
    for kind in ("agents", "plugins"):
        for n, spec in data.get(kind, {}).items():
            if isinstance(spec, dict) and spec.get("env"):  # where people put keys
                left.append(f"agent {n}: its env, which may have keys in it")
                spec = {k: v for k, v in spec.items() if k != "env"}
            if not spec:
                continue
            if KEYLIKE.search(json.dumps(spec)):
                left.append(f"{kind[:-1]} {n}: something in it looks like a key")
            else:
                p[kind][n] = spec
    if KEYLIKE.search(json.dumps(settings)):
        left.append("your settings: something in them looks like a key")
        p["settings"] = {}
    p = {k: v for k, v in p.items() if v}
    if len(p) == 1:
        raise PackError("you have no agents or settings of your own to export" + "".join(f"\n  left out {x}" for x in left))
    return p, left


# ---- others' -------------------------------------------------------------------------------------

def _get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "agentos", "Accept": "application/vnd.github+json" if "api.github.com" in url else "*/*"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.read(BIG + 1)
    except urllib.error.HTTPError as e:
        with e:
            raise PackError(f"{urllib.parse.urlsplit(url).netloc} answered with HTTP {e.code}") from None
    except (OSError, ValueError) as e:
        raise PackError(f"can't reach {urllib.parse.urlsplit(url).netloc}: {getattr(e, 'reason', None) or e}") from None


def fetch(where: str) -> dict:
    """A pack from a file, a web address, or the community's list."""
    if re.match(r"https://", where):
        m = re.fullmatch(r"https://github\.com/([^/]+/[^/]+)/blob/(.+)", where)
        return parse(_get(f"https://raw.githubusercontent.com/{m[1]}/{m[2]}" if m else where).decode("utf-8", "replace"))
    path = Path(where).expanduser()
    if path.is_file():
        try:
            return parse(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as e:
            raise PackError(f"can't read {where}: {e}") from None
    if re.match(r"https?:|[./~\\]|[A-Za-z]:\\", where) or where.endswith(".toml"):
        raise PackError(f"there is no file {where}" if not where.startswith("http:") else "that address isn't encrypted. Use https")
    packs, _ = community()
    if slug(where) in packs:
        return packs[slug(where)]
    raise PackError(f"the community has no {where!r}. See what there is with `agentos community`")


def community(again: bool = False) -> tuple[dict[str, dict], str]:
    """(everyone's packs by id, what to say if the list may be old)."""
    if not WHERE.startswith("http"):  # a folder, to try out a list before it's published
        return _good({p.stem: p.read_text(encoding="utf-8") for p in sorted(Path(WHERE).glob("*.toml"))}), ""
    kept = system.cache_dir() / "community.json"
    try:
        old = json.loads(system.read(kept))
        if time.time() - old["t"] < FRESH and not again:
            return _good(old["packs"]), ""
    except (OSError, ValueError, KeyError, TypeError):
        old = None
    try:
        there = [f for f in _folder(WHERE) if re.fullmatch(r"[a-z0-9-]+\.toml", f["name"]) and f["size"] <= BIG]
        with ThreadPoolExecutor(8) as pool:
            texts = dict(zip([f["name"][:-5] for f in there], pool.map(lambda f: _get(f["download_url"]).decode("utf-8", "replace"), there)))
    except (PackError, ValueError, KeyError, TypeError) as e:
        if old:
            return _good(old["packs"]), f"The list may be old: {e}"
        raise PackError(f"the community's list can't be read: {e}") from None
    try:
        kept.parent.mkdir(parents=True, exist_ok=True)
        system.write(kept, json.dumps({"t": time.time(), "packs": texts}))
    except OSError:
        pass
    return _good(texts), ""


def _folder(url: str) -> list[dict]:
    try:
        return json.loads(_get(url))
    except PackError as e:
        if "HTTP 404" in str(e):  # there is no folder until the first one is accepted
            return []
        raise


def _good(texts: dict[str, str]) -> dict[str, dict]:
    out = {}
    for pid, text in texts.items():
        try:
            out[pid] = parse(text)
        except PackError:
            continue
    return out


def community_listed(again: bool = False) -> dict:
    packs, note = community(again)
    here = mine()
    return {"packs": [{**_entry(i, p, "community"), "added": here.get(i) == p} for i, p in packs.items()], "note": note}


def propose(p: dict) -> str:
    """Where to propose a pack for the community's list: GitHub's own page for a new file, which makes a pull request. Nothing is sent before you press the button there."""
    text = dump(p)
    parse(text)
    q = {"filename": f"{slug(p['name'])}.toml", "value": text}
    url = f"https://github.com/{REPO}/new/main/community?{urllib.parse.urlencode(q)}"
    return url if len(url) < 7000 else f"https://github.com/{REPO}/upload/main/community"


def check(place: Path) -> int:
    """For the repository's own check of what is proposed."""
    bad = 0
    for path in sorted(place.iterdir()):
        if path.name == "README.md":
            continue
        try:
            if not re.fullmatch(r"[a-z0-9-]+\.toml", path.name):
                raise PackError("the file's name should be small letters, digits and dashes, ending in .toml")
            p = parse(path.read_text(encoding="utf-8"))
            if not p.get("about"):
                raise PackError("say what it's for, in `about`")
            print(f"ok   {path.name}: {p['name']}" + "".join(f"\n     runs {c}" for c in commands(p)))
        except (PackError, ValueError) as e:
            bad += 1
            print(f"BAD  {path.name}: {e}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(check(Path(sys.argv[1])))
