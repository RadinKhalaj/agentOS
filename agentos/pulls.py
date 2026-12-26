"""Pull requests for finished runs, for projects where you switched that on with `agentos pull-requests on`.

What the orchestrator approved is pushed as a branch, with your git login, and a pull request is opened for it as you. While one of
ours is still open, the next run's work is added to it. Nothing is ever pushed to the branch you work on, and nothing is merged.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from . import gitops as g
from . import system


class PullError(Exception):
    pass


# ---- switches of one project ---------------------------------------------------------------------

def _file(root: Path) -> Path:
    return root / ".agentos" / "project.json"


def settings(root: Path) -> dict:
    """What you switched on for this project, on this computer. Never part of the repository, so nobody else can switch it on for you."""
    try:
        d = json.loads(system.read(_file(root)))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def change(root: Path, **new) -> dict:
    d = {**settings(root), **new}
    path = _file(root)
    path.parent.mkdir(exist_ok=True)
    tmp = path.with_suffix(".tmp")
    system.write(tmp, json.dumps(d, indent=1))
    system.swap_in(tmp, path)
    return d


# ---- talking to GitHub ---------------------------------------------------------------------------

def _env() -> dict:
    # Never ask: nobody may be there to answer.
    return {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never", "GIT_ASKPASS": "", "SSH_ASKPASS": "", "GIT_SSH_COMMAND": os.environ.get("GIT_SSH_COMMAND", "ssh -o BatchMode=yes")}


def token(host: str) -> str:
    """The login you already have for GitHub: from the environment, from `gh`, or from what git itself uses."""
    if host == "github.com" and (t := os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")):
        return t
    if shutil.which("gh"):
        p = subprocess.run(system.resolve(["gh", "auth", "token", "--hostname", host]), capture_output=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL)
        if p.returncode == 0 and p.stdout.strip():
            return p.stdout.strip()
    try:
        p = subprocess.run(["git", "credential", "fill"], input=f"protocol=https\nhost={host}\n\n", capture_output=True, encoding="utf-8", errors="replace", env=_env(), timeout=30)
    except subprocess.TimeoutExpired:
        return ""
    m = re.search(r"^password=(.+)$", p.stdout, re.M)
    return m[1] if p.returncode == 0 and m else ""


def _api(host: str) -> str:
    return os.environ.get("AGENTOS_GITHUB_API") or ("https://api.github.com" if host == "github.com" else f"https://{host}/api/v3")


def _ask(host: str, key: str, method: str, path: str, body: dict | None = None):
    req = urllib.request.Request(_api(host) + path, None if body is None else json.dumps(body).encode(), method=method,
                                 headers={"Authorization": f"Bearer {key}", "Accept": "application/vnd.github+json", "User-Agent": "agentos", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        with e:
            try:
                d = json.loads(e.read(20_000))
                why = "; ".join(filter(None, [d.get("message"), *(x.get("message", "") for x in d.get("errors") or [] if isinstance(x, dict))]))
            except (ValueError, AttributeError):
                why = ""
        raise PullError(f"GitHub said no ({e.code}): {why or 'no reason given'}") from None
    except (OSError, ValueError) as e:
        raise PullError(f"GitHub can't be reached: {getattr(e, 'reason', None) or e}") from None


def where(root: Path) -> str:
    """The project's repository on GitHub, or on a company's own GitHub, as "host/owner/name"."""
    repo = g.remote_repo(root)
    if not repo:
        raise PullError("this project isn't on GitHub yet. Add it as `origin` first")
    if re.search(r"(^|\.)(gitlab|bitbucket|codeberg|gitea|sr|dev\.azure|visualstudio)\.", repo.split("/")[0]):
        raise PullError(f"this only works with GitHub, and this project is on {repo.split('/')[0]}")
    return repo


def _push(root: Path, sha: str, branch: str) -> str:
    """Empty if it worked, else why not."""
    try:
        p = subprocess.run(["git", "push", "origin", f"{sha}:refs/heads/{branch}"], cwd=root, capture_output=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, env=_env(), timeout=900)
    except subprocess.TimeoutExpired:
        return "git push took too long"
    return "" if p.returncode == 0 else re.sub(r"://[^/@\s]+@", "://", (p.stderr or p.stdout).strip())[-600:]


def words(s: dict) -> tuple[str, str]:
    """(title, text) of the pull request."""
    first = s["goal"].strip().splitlines()[0].strip() or "Finished work"
    title = first if len(first) <= 72 else first[:71].rsplit(" ", 1)[0] + "…"
    done = [t for t in s["tasks"] if t["status"] == "done"]
    cases = [c["name"] for t in [*done, s.get("integration")] if t and t.get("tests") for c in t["tests"]["cases"]]
    text = f"{s['result'].strip()}\n\n## What changed\n" + "\n".join(f"- {t['title']}" for t in done)
    if cases or s.get("coverage"):
        text += "\n\n## Checked\n" + (f"- {len(cases)} test cases pass, for these changes and how they work together\n" if cases else "") + (f"- The tests run {s['coverage']['total']:g}% of the code\n" if s.get("coverage") else "")
    return title, text.strip()


def open_for(root: Path, s: dict) -> dict:
    """Push a finished run and open its pull request, or add it to the one that is still open.
    Returns {"url", "number", "branch", "added"}. Without a login for GitHub's own API, `url` is the page that opens it with one press."""
    repo = where(root)
    host, path = repo.split("/", 1)
    sha, base = s["approved_sha"], s["base_branch"]
    if not sha or sha not in g.approved(root):
        raise PullError("the orchestrator hasn't approved this as a whole")
    key = token(host)
    before = settings(root).get("pull") or {}
    title, text = words(s)
    if key and before.get("number") and s.get("kind") != "maintenance" and before.get("repo") == repo and before.get("base") == base:
        try:
            now = _ask(host, key, "GET", f"/repos/{path}/pulls/{int(before['number'])}")
        except PullError:
            now = {}
        if now.get("state") == "open" and not _push(root, sha, before["branch"]):  # not a fast-forward? Then it gets one of its own
            _ask(host, key, "PATCH", f"/repos/{path}/pulls/{int(before['number'])}", {"body": f"{now.get('body') or ''}\n\n---\n\n# {title}\n\n{text}".strip()[:60_000]})
            return {**before, "added": True}
    branch = f"agentos/{re.sub(r'[^a-z0-9]+', '-', title.lower()).strip('-')[:40].strip('-') or 'work'}-{s['id'][-6:]}"
    if why := _push(root, sha, branch):
        raise PullError(f"git couldn't push the branch: {why}")
    new = {"repo": repo, "base": base, "branch": branch, "number": 0, "added": False,
           "url": f"https://{host}/{path}/compare/{urllib.parse.quote(base)}...{urllib.parse.quote(branch)}?expand=1"}
    if key:
        try:
            made = _ask(host, key, "POST", f"/repos/{path}/pulls", {"title": title, "head": branch, "base": base, "body": text[:60_000]})
        except PullError as e:
            raise PullError(f"the branch {branch} is pushed, but there is no pull request. {e}. You can open it at {new['url']}") from None
        new.update(number=made["number"], url=made["html_url"])
    if s.get("kind") != "maintenance":
        change(root, pull=new)
    return new
