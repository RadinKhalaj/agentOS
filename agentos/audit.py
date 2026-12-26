"""What can be found out about the code without asking a model: known holes in its dependencies, and which lines the tests ran."""

from __future__ import annotations

import json
import os
import re
import tomllib
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import gitops as g
from . import system

# ---- vulnerabilities: the exact versions in lock files, looked up at osv.dev ---------------------------

OSV = os.environ.get("AGENTOS_OSV", "https://api.osv.dev")
LEVELS = ["unknown", "low", "moderate", "high", "critical"]
Package = tuple[str, str, str]  # ecosystem as OSV calls it, name, version


class Unreachable(Exception):
    pass


def _npm(text: str) -> set[Package]:
    data, found = json.loads(text), set()
    for path, p in (data.get("packages") or {}).items():
        if "node_modules/" in path and p.get("version") and not p.get("link"):
            found.add(("npm", p.get("name") or path.rsplit("node_modules/", 1)[1], p["version"]))

    def old(deps):  # lockfileVersion 1
        for name, p in deps.items():
            found.add(("npm", name, p.get("version", "")))
            old(p.get("dependencies") or {})
    if "packages" not in data:
        old(data.get("dependencies") or {})
    return found


def _yarn(text: str) -> set[Package]:
    found, name = set(), ""
    for line in text.splitlines():
        if m := re.match(r'"?(@?[^@"\s,]+)@(?:npm:(@?[^@"\s,]+)@)?', line):  # the second is what's really there, if it goes by another name here
            name = m[2] or m[1]
        elif name and (m := re.match(r'  version:? "?([^"\s]+)', line)):
            found.add(("npm", name, m[1]))
            name = ""
    return found


def _pnpm(text: str) -> set[Package]:
    part = re.search(r"^packages:\n(.*?)(?=^\S|\Z)", text, re.M | re.S)
    return {("npm", m[1], m[2]) for m in re.finditer(r"^  ['\"]?/?(@?[^@'\"\s(]+)@([^'\"\s:(]+)", part[1] if part else "", re.M)}


def _requirements(text: str) -> set[Package]:
    return {("PyPI", m[1], m[2]) for m in re.finditer(r"^\s*([\w.-]+)(?:\[[^\]]*\])?\s*===?\s*([\w.!+-]+)(?!\S*\*)", text, re.M)}


def _toml(ecosystem: str):
    def read(text: str) -> set[Package]:
        # Without a source it's a package of the project itself.
        return {(ecosystem, p["name"], p["version"]) for p in tomllib.loads(text).get("package", []) if p.get("version")
                and (ecosystem != "crates.io" or p.get("source")) and not {"virtual", "editable", "directory"} & {*(p.get("source") if isinstance(p.get("source"), dict) else ())}}
    return read


def _go(text: str) -> set[Package]:
    text = re.sub(r"^(replace|exclude|retract)\s*\((.*?)^\)", "", text, flags=re.M | re.S)
    return {("Go", m[1], m[2]) for m in re.finditer(r"^\s*(?:require\s+)?([\w.-]+\.[\w-]+/\S+|[\w-]+\.[\w.-]+)\s+v(\S+)", text, re.M)}


def _gems(text: str) -> set[Package]:
    part = re.search(r"^GEM\n(.*?)(?=^\S|\Z)", text, re.M | re.S)
    return {("RubyGems", m[1], m[2]) for m in re.finditer(r"^    ([\w.-]+) \(([^)\s]+)\)", part[1] if part else "", re.M)}


def _composer(text: str) -> set[Package]:
    data = json.loads(text)
    return {("Packagist", p["name"], p["version"].removeprefix("v")) for p in [*data.get("packages", []), *(data.get("packages-dev") or [])]}


LOCKS = {"package-lock.json": _npm, "npm-shrinkwrap.json": _npm, "yarn.lock": _yarn, "pnpm-lock.yaml": _pnpm, "poetry.lock": _toml("PyPI"),
         "uv.lock": _toml("PyPI"), "Cargo.lock": _toml("crates.io"), "go.mod": _go, "Gemfile.lock": _gems, "composer.lock": _composer}
# Files that say what a project needs. When one changes, what's installed is out of date.
MANIFESTS = {*LOCKS, "package.json", "pyproject.toml", "Pipfile", "Pipfile.lock", "Cargo.toml", "go.sum", "Gemfile", "composer.json", "setup.py", "setup.cfg", "bun.lock"}


def _reader(name: str):
    base = name.rsplit("/", 1)[-1]
    return LOCKS.get(base) or (_requirements if re.fullmatch(r"(.*[-_.])?requirements([-_.].*)?\.txt", base) or re.search(r"(^|/)requirements/[^/]+\.txt$", name) else None)


def manifest(name: str) -> bool:
    return name.rsplit("/", 1)[-1] in MANIFESTS or _reader(name) is _requirements


def packages(root: Path, commit: str) -> tuple[dict[Package, str], list[str]]:
    """({package: the file it's in}, files that couldn't be read) at a commit."""
    found: dict[Package, str] = {}
    bad = []
    for name in g.git(root, "ls-tree", "-r", "--name-only", "-z", commit).stdout.split("\0"):
        if read := _reader(name):
            try:
                for p in read(g.git(root, "show", f"{commit}:{name}").stdout):
                    if p[2]:
                        found.setdefault(p, name)
            except (ValueError, KeyError, TypeError, AttributeError):
                bad.append(name)
    return found, bad


def _ask(path: str, body: dict | None = None) -> dict:
    req = urllib.request.Request(OSV + path, data=json.dumps(body).encode() if body else None,
                                 headers={"Content-Type": "application/json", "User-Agent": "agentos"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.load(r)
    except (OSError, ValueError) as e:
        raise Unreachable(f"osv.dev can't be reached: {getattr(e, 'reason', None) or e}") from None


def _order(version: str) -> tuple:
    """Good enough to pick the nearest fix: numbers by size, and a pre-release before its release."""
    main, _, pre = version.lstrip("v").partition("-")
    return tuple(int(n) for n in re.findall(r"\d+", main)), not pre, pre


def _fix(vuln: dict, p: Package) -> str:
    """The lowest version above this one that has it fixed, or nothing."""
    name = lambda n: re.sub(r"[-_.]+", "-", n).lower() if p[0] == "PyPI" else n
    fixed = {e["fixed"] for a in vuln.get("affected", []) if a.get("package", {}).get("ecosystem") == p[0] and name(a["package"].get("name", "")) == name(p[1])
             for r in a.get("ranges", []) if r.get("type") != "GIT" for e in r.get("events", []) if "fixed" in e}
    return min((f for f in fixed if _order(f) > _order(p[2])), key=_order, default="")


_known: dict[Package, list[dict]] = {}  # looked up already, by this process


def lookup(wanted: list[Package]) -> dict[Package, list[dict]]:
    """Known vulnerabilities for each package that has any. Raises Unreachable."""
    ask = [p for p in dict.fromkeys(wanted) if p not in _known]
    hits: dict[Package, list[str]] = {}
    for i in range(0, len(ask), 500):
        part = ask[i:i + 500]
        answer = _ask("/v1/querybatch", {"queries": [{"package": {"ecosystem": e, "name": n}, "version": v} for e, n, v in part]})
        if len(answer.get("results") or []) != len(part):
            raise Unreachable("osv.dev gave an answer that makes no sense")
        for p, r in zip(part, answer["results"]):
            hits[p] = [v["id"] for v in (r or {}).get("vulns") or []]
    ids = sorted({i for p in hits.values() for i in p})
    with ThreadPoolExecutor(8) as pool:
        details = dict(zip(ids, pool.map(lambda i: _ask(f"/v1/vulns/{i}"), ids)))
    for p, found in hits.items():
        seen: list[tuple[set, dict]] = []
        for i in found:
            v = details[i]
            if v.get("withdrawn"):
                continue
            level = "critical" if i.startswith("MAL-") else str((v.get("database_specific") or {}).get("severity") or "").lower()
            entry = {"id": i, "level": {"medium": "moderate"}.get(level, level) if level in (*LEVELS, "medium") else "unknown",
                     "what": (v.get("summary") or v.get("details") or "").strip().split("\n")[0][:200], "fix": _fix(v, p), "malware": i.startswith("MAL-")}
            names = {i, *v.get("aliases", [])}
            # The same hole is often listed by several databases. Keep the one that says how bad it is.
            if same := next((s for s in seen if s[0] & names), None):
                same[0].update(names)
                best, other = sorted((same[1], entry), key=lambda x: -LEVELS.index(x["level"]))
                same[1].update({**best, "fix": best["fix"] or other["fix"], "what": best["what"] or other["what"], "malware": best["malware"] or other["malware"]})
            else:
                seen.append((names, entry))
        _known[p] = [e for _, e in seen]
    return {p: _known[p] for p in wanted if _known[p]}


def scan(root: Path, commit: str, base: str = "") -> dict:
    """Vulnerable dependencies at a commit. `new` ones weren't there at `base`; `stop` marks those worth stopping for:
    new, serious, and there is something to be done about it."""
    now, bad = packages(root, commit)
    was = packages(root, base)[0] if base else {}
    found = [{"package": p[1], "version": p[2], "in": now[p], "new": p not in was, **v} for p, vulns in lookup([*now]).items() for v in vulns]
    for v in found:
        v["stop"] = v["new"] and (v["malware"] or v["level"] in ("high", "critical") and bool(v["fix"]))
    return {"checked": len(now), "unread": bad, "found": sorted(found, key=lambda v: (not v["stop"], not v["new"], -LEVELS.index(v["level"]), v["package"]))}


def about(v: dict) -> str:
    level = "malware" if v["malware"] else f"{v['level']} severity" if v["level"] != "unknown" else "severity unknown"
    return f"{v['package']} {v['version']} ({v['in']}): {level}, {v['id']}: {v['what']}. " + \
        ("Remove it." if v["malware"] else f"Fixed in {v['fix']}." if v["fix"] else "There is no fixed version yet.")


# ---- coverage: which lines the tests ran, from whatever report the project's own tool writes --------------

Lines = dict[str, dict[int, bool]]  # file -> line -> did a test run it
REPORTS = re.compile(r"(^|/)(lcov\.info|coverage\.lcov|[\w.-]*coverage[\w.-]*\.(xml|json)|cobertura[\w.-]*\.xml|(cover|coverage|c)\.(out|txt))$")


def _lcov(text: str) -> Lines:
    found: Lines = {}
    here: dict[int, bool] = {}
    for line in text.splitlines():
        if line.startswith("SF:"):
            here = found.setdefault(line[3:].strip(), {})
        elif m := re.match(r"DA:(\d+),(\d+)", line):
            here[int(m[1])] = here.get(int(m[1]), False) or m[2] != "0"
    return found


def _cobertura(text: str) -> Lines:
    if re.search(r"<!(ENTITY|\w+\s[^>]*\[)", text):  # nothing we want has those, and they can be made to blow up
        raise ValueError("unexpected XML")
    found: Lines = {}
    tree = ET.fromstring(text)
    source = next((s.text.strip() for s in tree.iter("source") if s.text and s.text.strip() not in ("", ".")), "")
    for c in tree.iter("class"):
        name = c.get("filename", "")
        here = found.setdefault(name if not source or re.match(r"/|\w:", name) else f"{source.rstrip('/')}/{name}", {})
        for line in c.iter("line"):
            n = int(line.get("number", 0))
            here[n] = here.get(n, False) or line.get("hits", "0") != "0"
    return found


def _json_report(text: str) -> Lines:
    data = json.loads(text)
    if isinstance(data.get("files"), dict):  # coverage.py
        return {name: {**{n: True for n in f["executed_lines"]}, **{n: False for n in f["missing_lines"]}} for name, f in data["files"].items()}
    found: Lines = {}
    for name, f in data.items():  # istanbul
        here = found[f.get("path", name)] = {}
        for i, where in f["statementMap"].items():
            n = where["start"]["line"]
            here[n] = here.get(n, False) or bool(f["s"][i])
    return found


def _go_cover(text: str) -> Lines:
    if not text.startswith("mode:"):
        raise ValueError("not a Go report")
    found: Lines = {}
    for m in re.finditer(r"^(.+):(\d+)\.\d+,(\d+)\.\d+ \d+ (\d+)$", text, re.M):
        here = found.setdefault(m[1], {})
        for n in range(int(m[2]), int(m[3]) + 1):
            here[n] = here.get(n, False) or m[4] != "0"
    return found


def reports(wt: Path) -> dict[Path, int]:
    """Coverage reports lying in a checkout, and when they were written."""
    found = {}
    for at, dirs, files in os.walk(wt):
        dirs[:] = [d for d in dirs if d not in ("node_modules", ".git", ".venv", "venv", "target")]
        for f in files:
            if REPORTS.search("/" + f):
                path = Path(at) / f
                try:
                    found[path] = path.stat().st_mtime_ns
                except OSError:
                    pass
    return found


def read_coverage(wt: Path, files: list[Path]) -> Lines:
    """What the reports say, by the project's own file names. A line counts as run if any of them says so."""
    ours = [f for f in g.git(wt, "ls-files", "-z").stdout.split("\0") if f]
    tails: dict[str, list[str]] = {}
    for f in ours:
        tails.setdefault(f.rsplit("/", 1)[-1], []).append(f)

    def known(name: str) -> str:
        """Reports name files from the root, from the container, or by Go module."""
        name = name.replace("\\", "/").removeprefix("./")
        return max((f for f in tails.get(name.rsplit("/", 1)[-1], []) if name == f or name.endswith("/" + f)), key=len, default="")
    found: Lines = {}
    for path in files:
        try:
            text = system.read(path)
            got = (_cobertura if path.suffix == ".xml" else _json_report if path.suffix == ".json" else _go_cover if text.startswith("mode:") else _lcov)(text)
        except (OSError, ValueError, KeyError, TypeError, AttributeError, ET.ParseError):
            continue
        for name, lines in got.items():
            if f := known(name):
                here = found.setdefault(f, {})
                for n, ran in lines.items():
                    here[n] = here.get(n, False) or ran
    return found


def added(wt: Path, base: str) -> dict[str, set[int]]:
    """The lines in each file that weren't there at `base`."""
    found: dict[str, set[int]] = {}
    here: set[int] = set()
    for line in g.git(wt, "-c", "core.quotepath=off", "diff", "--no-color", "--no-ext-diff", "--src-prefix=a/", "--dst-prefix=b/", "-U0", base, "HEAD").stdout.splitlines():
        if line.startswith("+++ "):
            here = found.setdefault(line[6:].rstrip("\t"), set()) if line.startswith("+++ b/") else set()
        elif m := re.match(r"@@ -\S+ \+(\d+)(?:,(\d+))? @@", line):
            here.update(range(int(m[1]), int(m[1]) + int(m[2] or 1)))
    return found


def share(lines: Lines, only: dict[str, set[int]] | None = None) -> float | None:
    """Percentage that ran, of everything or only of some lines. None if none of them is code."""
    ran = [r for f, here in lines.items() for n, r in here.items() if only is None or n in only.get(f, ())]
    return round(100 * sum(ran) / len(ran), 1) if ran else None


def gaps(lines: Lines, only: dict[str, set[int]], most: int = 12) -> list[str]:
    """Where the most new lines are that no test ran, like "app.py: 12-19, 30"."""
    out = []
    missed = {f: sorted(n for n, ran in here.items() if not ran and n in only.get(f, ())) for f, here in lines.items()}
    for f, ns in sorted(missed.items(), key=lambda x: -len(x[1]))[:most]:
        spans: list[list[int]] = []
        for n in ns:
            if spans and n <= spans[-1][1] + 1:
                spans[-1][1] = n
            else:
                spans.append([n, n])
        if spans:
            out.append(f"{f}: " + ", ".join(f"{a}-{b}" if b > a else str(a) for a, b in spans[:8]) + ("..." if len(spans) > 8 else ""))
    return out
