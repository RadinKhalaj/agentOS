"""Git plumbing. Agents only edit files; every commit is made here, under the user's identity."""

from __future__ import annotations

import functools
import hashlib
import os
import posixpath
import re
import shlex
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path, PureWindowsPath

from . import system


class GitError(Exception):
    pass


# Matched on addresses and tool names rather than first names: people are called Claude too.
AI_ID = (r"noreply@anthropic\.com|@openai\.com|chatgpt-codex|gemini-cli|gemini-code-assist|"
         r"cursoragent@|copilot@|\+copilot@|opencode|devin-ai|noreply@aider|@x\.ai|\+grok@")
AI_LINE = (rf"^[[:space:]]*(co-authored-by|signed-off-by|assisted-by|generated-by):.*({AI_ID})"
           r"|^[[:space:]]*(🤖[[:space:]]*)?generated (with|by) \[?(claude|codex|gemini|opencode|cursor|copilot|aider|grok)"
           r"|^[[:space:]]*(claude|codex)-session:")
_AI_LINE = re.compile(AI_LINE.replace("[[:space:]]", r"\s"), re.I)

HOOK_MARK = "# installed by agentos"
MSG_HOOK = f"""#!/bin/sh
{HOOK_MARK}: drops AI co-author and "generated with" lines from commit messages
grep -viE '{AI_LINE}' "$1" > "$1.agentos"
[ -s "$1.agentos" ] && cat "$1.agentos" > "$1"
rm -f "$1.agentos"
exit 0
"""

# -P: without it, a folder called agentos in the user's repo would be run instead of us.
PUSH_HOOK = f"""#!/bin/sh
{HOOK_MARK}: only commits the orchestrator has approved may be pushed
py={shlex.quote(Path(sys.executable).as_posix())}
if [ ! -x "$py" ]; then
  echo "agentos is no longer installed, so this push can't be checked. Delete .git/hooks/pre-push to remove the check." >&2
  exit 1
fi
exec "$py" -P -m agentos pre-push
"""
HOOKS = {"commit-msg": MSG_HOOK, "pre-push": PUSH_HOOK}

# Kept out of `git add -A` through .git/info/exclude, which is local to this clone.
EXCLUDES = [".agentos/", "node_modules/", "__pycache__/", ".venv/", ".env", ".env.local", ".DS_Store"]


_BUSY = re.compile(r"unknown error occurred while reading the configuration files|couldn't read .*packed-refs.*: Permission denied")


def patiently(ask) -> subprocess.CompletedProcess:
    """`ask` runs git. On Windows nobody can read a file in the moment another program puts a new one in its place, and git gives up if that's its settings. It reads those before it
    does anything, so it can be asked again."""
    for wait in (0.05, 0.2, 0.5, 1, 0):
        p = ask()
        if not p.returncode or not wait or not _BUSY.search(p.stderr if isinstance(p.stderr, str) else p.stderr.decode("utf-8", "replace")):
            return p
        time.sleep(wait)


@functools.cache
def _windows_options(cwd: Path) -> tuple[str, ...]:
    """Agents' checkouts get plain newlines even if the user's own has CRLF, or shell scripts in them
    wouldn't run. Repos that don't convert line endings are left alone."""
    p = patiently(lambda: subprocess.run(["git", "config", "core.autocrlf"], cwd=cwd, capture_output=True, text=True))
    return ("-c", "core.longpaths=true", *(("-c", "core.autocrlf=input") if p.stdout.strip() == "true" else ()))


def git(cwd: Path, *args: str, check=True, own=False, env: dict | None = None, **kw) -> subprocess.CompletedProcess:
    """Run git. `own=True` when it writes files into the user's own checkout."""
    options = _windows_options(cwd) if system.WINDOWS and not own else ()
    p = patiently(lambda: subprocess.run(["git", *options, *args], cwd=cwd, capture_output=True, encoding="utf-8", errors="replace",
                                         env={**os.environ, "GIT_EDITOR": "true", **(env or {})}, **({} if "input" in kw else {"stdin": subprocess.DEVNULL}), **kw))
    if check and p.returncode:
        raise GitError(f"git {' '.join(args[:3])}: {(p.stderr or p.stdout).strip()}")
    return p


def out(cwd: Path, *args: str) -> str:
    return git(cwd, *args).stdout.strip()


def find_root(cwd: Path) -> Path | None:
    p = git(cwd, "rev-parse", "--show-toplevel", check=False)
    return Path(p.stdout.strip()) if p.returncode == 0 else None


def clean_message(msg: str) -> str:
    lines = [ln.rstrip() for ln in msg.strip().splitlines() if not _AI_LINE.search(ln)]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip() or "Update"


def identity(root: Path) -> str:
    """'Name <email>' that commits will carry. Raises if unset, or if it belongs to an AI tool."""
    idents = []
    for var in ("GIT_AUTHOR_IDENT", "GIT_COMMITTER_IDENT"):
        p = git(root, "-c", "user.useConfigOnly=true", "var", var, check=False)
        if p.returncode:
            raise GitError("git doesn't know who you are. Set your name and email first:\n"
                           '  git config --global user.name "Your Name"\n'
                           '  git config --global user.email "you@example.com"')
        idents.append(p.stdout.rsplit(">", 1)[0].strip() + ">")
    for ident in idents:
        if re.search(AI_ID, ident, re.I):
            raise GitError(f"git is set up to commit as {ident}, which would list an AI as a contributor.\n"
                           "Set user.name and user.email to your own.")
    return idents[0]


def add_excludes(root: Path, extra=()) -> None:
    path = Path(out(root, "rev-parse", "--path-format=absolute", "--git-common-dir")) / "info" / "exclude"
    path.parent.mkdir(exist_ok=True)
    current = system.read(path) if path.exists() else ""
    missing = [e for e in dict.fromkeys([*EXCLUDES, *extra]) if e not in current.splitlines()]
    if missing:
        system.write(path, current.rstrip("\n") + "\n" + "\n".join(missing) + "\n")


def install_hook(root: Path, name: str = "commit-msg") -> str:
    if git(root, "config", "core.hooksPath", check=False).stdout.strip():
        return "skipped: this repo uses core.hooksPath (husky or similar)"
    path = Path(out(root, "rev-parse", "--path-format=absolute", "--git-path", "hooks")) / name
    if path.exists() and HOOK_MARK not in system.read(path):
        return f"skipped: you already have a {name} hook"
    path.parent.mkdir(exist_ok=True)
    system.write(path, HOOKS[name])
    path.chmod(0o755)
    return "installed"


def ensure_commit(root: Path) -> bool:
    """Worktrees need a commit to start from. Returns True if one had to be created."""
    if git(root, "rev-parse", "--verify", "-q", "HEAD", check=False).returncode == 0:
        return False
    # Built from an empty tree, so files the user has staged are neither committed nor disturbed.
    tree = out(root, "hash-object", "-t", "tree", "-w", "--stdin")
    sha = out(root, "commit-tree", tree, "-m", "Initial commit")
    git(root, "update-ref", "HEAD", sha)
    return True


def branch_name(root: Path) -> str:
    """Current branch, or '' when HEAD is detached."""
    return git(root, "symbolic-ref", "--short", "-q", "HEAD", check=False).stdout.strip()


def worktree_home(root: Path, run_id: str) -> Path:
    """Outside the repo, so the project's own test runners and linters never see the copies."""
    return system.cache_dir() / f"{root.name}-{hashlib.sha1(str(root).encode()).hexdigest()[:8]}" / run_id


def add_worktree(root: Path, path: Path, branch: str, start: str) -> bool:
    """Create the worktree, or reuse it (and its branch) if already there. True if newly created."""
    if (path / ".git").exists():
        return False
    _add(root, path, lambda: [str(path), branch] if has_branch(root, branch) else ["-b", branch, str(path), start])
    return True


_trees = threading.Lock()


def _add(root: Path, path: Path, how) -> None:
    """Git can't have a worktree added while it tidies up after another one, so only one thread at a time does either. If another program got in between, it
    works the next time. `how` is asked again then, because the branch may be there already."""
    path.parent.mkdir(parents=True, exist_ok=True)
    for wait in (0.1, 0.5, 0):
        with _trees:
            git(root, "worktree", "prune", check=False)
            try:
                git(root, "worktree", "add", *how())
                return
            except GitError:
                if not wait:
                    raise
        time.sleep(wait)


def remove_worktree(root: Path, path: Path) -> None:
    if path.exists():
        git(root, "worktree", "remove", "--force", str(path), check=False)
        shutil.rmtree(path, ignore_errors=True)
    with _trees:
        git(root, "worktree", "prune", check=False)


def delete_branch(root: Path, branch: str) -> None:
    git(root, "branch", "-D", branch, check=False)


def copy_files(root: Path, dest: Path, names: list[str]) -> None:
    for name in names:
        src = root / name
        if src.is_file() and not (dest / name).exists():
            (dest / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest / name)


def _staged(wt: Path) -> bool:
    return git(wt, "diff", "--cached", "--quiet", check=False).returncode != 0


def collapse(wt: Path, branch: str, onto: str) -> str:
    """Fold everything in the worktree (edits, and any commits the agent made against instructions)
    into at most one commit of ours on top of the common ancestor with `onto`. Returns that ancestor."""
    if branch_name(wt) != branch:
        git(wt, "symbolic-ref", "HEAD", f"refs/heads/{branch}")
    git(wt, "add", "-A")
    merging = git(wt, "rev-parse", "-q", "--verify", "MERGE_HEAD", check=False).returncode == 0
    if _staged(wt) or merging:
        git(wt, "commit", "--no-verify", "-m", f"wip: {branch}")
    base = out(wt, "merge-base", "HEAD", onto)
    tree, before = out(wt, "rev-parse", "HEAD^{tree}", f"{base}^{{tree}}").split()
    # In one step, so that a crash never leaves the branch without the work.
    git(wt, "reset", "--soft", base if tree == before else out(wt, "commit-tree", tree, "-p", base, "-m", f"wip: {branch}"))
    return base


def diff(wt: Path, base: str, skip=(), limit: int = 60_000, to: str = "HEAD") -> tuple[str, str]:
    """(stat, patch) of the worktree's commit against base, without the files in `skip`.
    Long patches are cut and say so."""
    paths = ["--", ".", *(f":(exclude,literal){p}" for p in skip)]
    stat = out(wt, "diff", "--stat=120", base, to, *paths)
    patch = git(wt, "diff", base, to, *paths).stdout
    if len(patch) > limit:
        patch = patch[:limit] + f"\n[... cut: {len(patch) - limit} more characters. Read the files directly for the rest.]"
    return stat, patch


def scrub(wt: Path) -> None:
    """Drop uncommitted leftovers in one of our worktrees. Ignored files (node_modules, .env) stay."""
    git(wt, "reset", "--hard")
    git(wt, "clean", "-ffdq")  # twice: also repositories that a command made inside this one


def conflict_markers(wt: Path, files: list[str]) -> list[str]:
    bad = []
    for name in files:
        path = wt / name
        if path.is_file() and re.search(r"^(<{7}|>{7}) ", system.read(path), re.M):
            bad.append(name)
    return bad


def catch_up(wt: Path, branch: str, integ: str) -> list[str]:
    """Merge what the others have finished into a task's worktree. Returns files left with conflict markers."""
    collapse(wt, branch, integ)
    p = git(wt, "merge", "--no-verify", "--no-edit", integ, check=False)
    files = out(wt, "diff", "--name-only", "--diff-filter=U").splitlines() if p.returncode else []
    if p.returncode and not files:
        raise GitError(f"merge failed: {(p.stderr or p.stdout).strip()}")
    return files


def stage(wt: Path, branch: str, integ: str, message: str, author: dict | None = None) -> tuple[str, list[str] | str]:
    """Make a task's work a single commit on top of the integration branch, without putting it there yet.

    Returns ("ok", commit), ("conflict", files) with markers left in the worktree, or ("hook", output).
    """
    if files := catch_up(wt, branch, integ):
        return "conflict", files
    git(wt, "reset", "--soft", integ)
    if _staged(wt):
        p = git(wt, "commit", *([f"--author={author['name']} <{author['email']}>"] if author else []), "-m", clean_message(message), check=False)
        if p.returncode:
            return "hook", (p.stdout + p.stderr).strip()[-4000:]
    return "ok", out(wt, "rev-parse", "HEAD")


def advance(integ_wt: Path, branch: str) -> str:
    """Move the integration branch up to a staged commit."""
    scrub(integ_wt)
    git(integ_wt, "merge", "--ff-only", branch)
    return out(integ_wt, "rev-parse", "HEAD")


def take_out(wt: Path, commits: list[str], message: str, author: dict | None = None) -> str:
    """In a copy of the project: one more commit, which undoes these. The newest of them comes first. Returns it, or nothing if what came later is in the way."""
    if git(wt, "revert", "--no-commit", *commits, check=False).returncode or not _staged(wt):
        return ""
    git(wt, "commit", "--no-verify", *([f"--author={author['name']} <{author['email']}>"] if author else []), "-m", clean_message(message))
    return out(wt, "rev-parse", "HEAD")


def keep_whole(wt: Path, branch: str) -> bool:
    """After that, in the same copy: the branch gets all of the work again, on top of the project without it, so that it can still be merged. False if what wasn't in the
    project yet doesn't fit any more. That is kept on a branch of its own then."""
    without, work = out(wt, "rev-parse", "HEAD"), git(wt, "rev-parse", "-q", "--verify", f"refs/heads/{branch}", check=False).stdout.strip()
    git(wt, "revert", "--no-commit", without)
    git(wt, "commit", "--no-verify", "-m", f"wip: {branch}")
    fits = not work or contains(wt, without, work) or not git(wt, "cherry-pick", "--no-commit", work, check=False).returncode
    if not fits:
        git(wt, "update-ref", f"refs/heads/{branch}-rest", work)
    elif _staged(wt):
        git(wt, "commit", "--no-verify", "--amend", "-m", f"wip: {branch}")
    git(wt, "update-ref", f"refs/heads/{branch}", "HEAD")
    return fits


def add_copy(root: Path, path: Path, commit: str) -> None:
    """A checkout of a commit that belongs to no branch."""
    _add(root, path, lambda: ["--detach", str(path), commit])


def put_at(wt: Path, commit: str) -> list[str]:
    """Move a copy on to another commit. What was made in it meanwhile stays, unless it's in the way. Returns the files that are different now."""
    was = out(wt, "rev-parse", "HEAD")
    git(wt, "checkout", "-q", "-f", "--detach", commit)
    return [f for f in git(wt, "diff", "--name-only", "-z", was, commit).stdout.split("\0") if f]


def snapshot(wt: Path) -> str:
    """A commit of everything in a worktree as it is right now. Nothing in there notices, and the same files always give the same commit."""
    index = Path(out(wt, "rev-parse", "--path-format=absolute", "--git-path", "index"))
    own = index.with_name("index.agentos")
    if index.exists():
        shutil.copy2(index, own)
    else:
        own.unlink(missing_ok=True)
    env = {"GIT_INDEX_FILE": str(own), "GIT_AUTHOR_DATE": "2000-01-01T00:00:00Z", "GIT_COMMITTER_DATE": "2000-01-01T00:00:00Z"}
    try:
        git(wt, "add", "-A", env=env)
        tree, head = git(wt, "write-tree", env=env).stdout.strip(), out(wt, "rev-parse", "HEAD")
        return head if tree == out(wt, "rev-parse", "HEAD^{tree}") else git(wt, "commit-tree", tree, "-p", head, "-m", "as it is", env=env).stdout.strip()
    finally:
        own.unlink(missing_ok=True)


def contains(root: Path, ref: str, commit: str) -> bool:
    return git(root, "merge-base", "--is-ancestor", commit, ref, check=False).returncode == 0


def has_branch(root: Path, name: str) -> bool:
    return git(root, "rev-parse", "--verify", "-q", f"refs/heads/{name}", check=False).returncode == 0


def bring_in(wt: Path, commit: str) -> bool:
    """Merge a commit into a worktree of ours. If they don't go together, the worktree goes to that commit instead."""
    if git(wt, "merge", "--no-verify", "--no-edit", "-m", "Bring in what was added meanwhile", commit, check=False).returncode == 0:
        return True
    git(wt, "merge", "--abort", check=False)
    git(wt, "reset", "--hard", commit)
    return False


def carry_over(wt: Path, branch: str, base: str, onto: str) -> list[str]:
    """Move a task's work (one commit on `base`) to an earlier version. Returns files left with conflict markers."""
    work = out(wt, "rev-parse", branch)
    git(wt, "reset", "--hard", onto)
    if work == base:
        return []
    p = git(wt, "cherry-pick", "--no-commit", work, check=False)
    files = out(wt, "diff", "--name-only", "--diff-filter=U").splitlines() if p.returncode else []
    if p.returncode and not files:
        git(wt, "reset", "--hard", onto)
        raise GitError((p.stderr or p.stdout).strip())
    return files


def with_markers(wt: Path, files: list[str], limit: int = 40_000) -> dict[str, str]:
    """Files as a conflict left them, to show later how it was resolved."""
    plain = lambda text: re.sub(r"^>{7} .*$", ">>>>>>> merged before it", re.sub(r"^<{7} .*$", "<<<<<<< this work", text, flags=re.M), flags=re.M)
    return {f: plain(system.read(wt / f)[:limit]) for f in files if (wt / f).is_file()}


def who_touched(root: Path, since: str, until: str, files: list[str]) -> list[str]:
    """Commits in a range that changed any of these files."""
    return out(root, "log", "--format=%H", f"{since}..{until}", "--", *(f":(literal){f}" for f in files)).splitlines()


def finished_branches(root: Path, over) -> list[str]:
    """Our branches that nothing is lost with: their run is `over(run id)`, and their work is in the user's branch."""
    names = out(root, "for-each-ref", "--format=%(refname:short)", "refs/heads/agentos/").splitlines()
    return [n for n in names if over(n.split("/")[1]) and contains(root, "HEAD", n)]


def where(wt: Path) -> tuple[str, str, bool]:
    """(commit, its tree, whether there are changes on top of it) of a worktree."""
    sha, tree = out(wt, "rev-parse", "HEAD", "HEAD^{tree}").split()
    return sha, tree, bool(out(wt, "status", "--porcelain"))


def already_merged(wt: Path, branch: str, integ: str) -> str:
    """The commit, if this task's work got into the integration branch just before we were cut off."""
    if _staged(wt) or git(wt, "merge-base", "--is-ancestor", branch, integ, check=False).returncode:
        return ""
    return out(wt, "rev-parse", branch)


def stale_locks(root: Path, worktrees: list[Path], prefix: str) -> list[Path]:
    """Lock files git left in our own worktrees and branches when it was killed. They'd block everything after."""
    common = Path(out(root, "rev-parse", "--path-format=absolute", "--git-common-dir"))
    dirs = [Path(p.stdout.strip()) for wt in worktrees
            if (p := git(wt, "rev-parse", "--path-format=absolute", "--git-dir", check=False)).returncode == 0]
    return [f for d in dirs if d != common for f in d.glob("*.lock")] + [*(common / "refs" / "heads" / prefix).glob("**/*.lock")]


EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"


def _approved_file(root: Path) -> Path:
    # Hooks can run from a linked worktree, so anchor on the main checkout's git directory.
    return Path(out(root, "rev-parse", "--path-format=absolute", "--git-common-dir")) / "agentos-approved"


def approve(root: Path, sha: str) -> None:
    with _approved_file(root).open("a") as f:
        f.write(sha + "\n")


def approved(root: Path) -> set[str]:
    path = _approved_file(root)
    return set(system.read(path).split()) if path.exists() else set()


def unchecked_base(root: Path, sha: str) -> str | None:
    """What to diff `sha` against to see everything in it that nobody has checked yet: its nearest
    ancestor that is approved or already on a remote. None when there is nothing left to check."""
    ok = approved(root)
    if sha in ok:
        return None
    new = set(out(root, "rev-list", sha, "--not", "--remotes").split())
    if sha not in new:
        return None
    for commit in out(root, "rev-list", "--first-parent", sha).splitlines():
        if commit in ok or commit not in new:
            return commit
    return EMPTY_TREE


def changed(wt: Path, base: str, to: str = "HEAD") -> list[str]:
    """Files the worktree's commit adds or changes against base."""
    return [f for f in git(wt, "diff", "--name-only", "--diff-filter=d", "-z", base, to).stdout.split("\0") if f]


def touched(wt: Path, base: str, to: str = "HEAD") -> list[str]:
    """Those that are gone too, and both names of one that was renamed."""
    return [f for f in git(wt, "diff", "--name-only", "--no-renames", "-z", base, to).stdout.split("\0") if f]


def only(wt: Path, base: str, files) -> str:
    """A tree with these files as they are in the worktree's commit, and everything else as it was at `base`. So a diff shows what was done to them, whatever others have done."""
    index, now = Path(out(wt, "rev-parse", "--path-format=absolute", "--git-path", "index")), {}
    own, none = index.with_name("index.only"), "0" * len(out(wt, "rev-parse", "HEAD"))
    for line in git(wt, "ls-tree", "-r", "-z", "HEAD").stdout.split("\0"):
        about, _, name = line.partition("\t")
        now[name] = about.split()
    env = {"GIT_INDEX_FILE": str(own)}
    try:
        git(wt, "read-tree", base, env=env)
        git(wt, "update-index", "-z", "--index-info", env=env, input="".join(f"{now[f][0]} {now[f][2]}\t{f}\0" if f in now else f"0 {none}\t{f}\0" for f in files))
        return git(wt, "write-tree", env=env).stdout.strip()
    finally:
        own.unlink(missing_ok=True)


def same(wt: Path, sha: str, skip=()) -> bool:
    """Whether the worktree's commit has the same files as `sha`, apart from those in `skip`."""
    return git(wt, "diff", "--quiet", sha, "HEAD", "--", ".", *(f":(exclude,literal){p}" for p in skip), check=False).returncode == 0


def tidy(name: str) -> str:
    """A path as git writes it, whatever slashes the model used."""
    return posixpath.normpath(name.strip().replace("\\", "/")) if name.strip() else ""


def within(wt: Path, name: str) -> str:
    """The same for someone who gives whole paths too."""
    if Path(name).is_absolute() and Path(name).resolve().is_relative_to(wt.resolve()):
        name = Path(name).resolve().relative_to(wt.resolve()).as_posix()
    return tidy(name)


def safe_new_file(wt: Path, name: str, mine=()) -> Path:
    """Resolve a path the model chose for a test file. Refuses anything but a new, committable file."""
    path = wt / name
    parts = [p.lower() for p in name.split("/")]
    if name in ("", ".") or name.startswith("/") or PureWindowsPath(name).drive or "\\" in name or \
            ".." in parts or ".git" in parts or not path.resolve().is_relative_to(wt.resolve()):
        raise ValueError(f"{name!r} is not a path inside the project")
    if name not in mine and (path.exists() or path.is_symlink()):
        raise ValueError(f"{name} already exists. Use a new file name")
    if git(wt, "check-ignore", "-q", name, check=False).returncode == 0:
        raise ValueError(f"{name} is ignored by git")
    return path


def unsaved(wt: Path, which: str = "-o") -> list[str]:
    """Files that aren't committed: new ones, or with "-m" those that were changed."""
    return [n for n in git(wt, "ls-files", which, "--exclude-standard", "-z").stdout.split("\0") if n]


def seen_from(wt: Path, names: list[str]) -> str:
    """Whoever has changed into a folder names the files they have written there as seen from it. That folder, if it's plain that this is what happened."""
    names = [within(wt, n) for n in names]
    if not names or any((wt / n).exists() for n in names):
        return ""
    there = {*unsaved(wt), *unsaved(wt, "-m")}
    folders = set.intersection(*({p.removesuffix(f"/{n}") for p in there if p.endswith(f"/{n}")} for n in names))
    return folders.pop() if len(folders) == 1 else ""


def written(wt: Path, listed: list[tuple[str, str]], mine=()) -> list[dict]:
    """The new files someone says they have written in this worktree, and what's in them. They can also hand one in as text. `mine` are those
    they had written before."""
    new, found = {*unsaved(wt)}, []
    changed = new | {*unsaved(wt, "-m")}
    for name, text in listed:
        name = within(wt, name)
        path = safe_new_file(wt, name, {*mine, *new})
        if name in changed or not text:
            if path.is_symlink() or not path.is_file():
                raise ValueError(f"{name} isn't there. Paths start at the root of the checkout, whatever folder you have changed into")
            try:
                text = path.read_bytes().decode("utf-8")
            except UnicodeDecodeError:
                raise ValueError(f"{name} isn't a text file. Have your tests make what isn't text") from None
        text.encode("utf-8")  # half a character can't be written to a file
        found.append({"path": name, "content": text})
    return found


def put(wt: Path, name: str, text: str) -> None:
    path = wt / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))


def land(root: Path, base_branch: str, integ: str, title: str) -> str:
    """Bring the finished work into the user's branch. Never touches uncommitted changes:
    git itself refuses if they overlap."""
    here = branch_name(root)
    if here != base_branch:
        raise GitError(f"you're on {here or 'a detached HEAD'}, but this run started from {base_branch}. "
                       f"Switch to {base_branch} and run `agentos land`.")
    n = out(root, "rev-list", "--count", f"HEAD..{integ}")
    if n == "0":
        return "nothing new to land"
    p = git(root, "merge", "--ff", "--no-edit", "-m", clean_message(title), integ, check=False, own=True)
    if p.returncode:
        reason = (p.stderr + p.stdout).strip()
        git(root, "merge", "--abort", check=False, own=True)
        raise GitError(f"could not merge {integ} into {base_branch}:\n{reason}")
    return f"{n} commit{'s' if n != '1' else ''} landed on {base_branch}"


def remote_repo(root: Path) -> str:
    """Where `origin` is, as "host/owner/name", without any login that's written into the address. "" if it isn't on a server."""
    url = git(root, "config", "remote.origin.url", check=False).stdout.strip()
    m = re.fullmatch(r"(?:https?://|ssh://)(?:[^@/]*@)?([\w.-]+)/([\w.~-]+(?:/[\w.~-]+)+?)(?:\.git)?/?", url) or \
        re.fullmatch(r"(?:[\w.-]+@)?([\w.-]+):([\w.~-]+(?:/[\w.~-]+)+?)(?:\.git)?/?", url)
    repo = f"{m[1]}/{m[2]}".removesuffix(".git") if m else ""
    return "" if re.search(r"(^|/)[.-]", repo) else repo
