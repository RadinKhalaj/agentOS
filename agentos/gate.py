"""The pre-push gate: commits the orchestrator hasn't approved are tested and reviewed first."""

from __future__ import annotations

import shutil
import time
from pathlib import Path

from . import gitops as g
from .config import Config
from .orchestrator import Orchestrator, RunFailed, Store, latest_run, new_state, new_task
from .adapters import run_shell

ZERO = "0" * 40


async def check_commit(root: Path, cfg: Config, sha: str, label: str, on_event) -> tuple[bool, str]:
    """Returns (approved, explanation). Approval is remembered, so the same commit passes instantly next time."""
    base = g.unchecked_base(root, sha)
    if base is None:
        return True, "already approved or already on the remote"
    span = sha if base == g.EMPTY_TREE else f"{base}..{sha}"
    subjects = g.out(root, "log", "--format=- %s", "-n", "50", span)
    state = new_state(root, f"Keep this project working. These commits are about to be pushed to {label}:\n{subjects}", None)
    state["id"] = f"check-{time.strftime('%m%d-%H%M%S')}-{sha[:7]}"
    plan = {"conventions": "", "setup": "", "verify": ""}
    if (last := latest_run(root)) and (known := Store.peek(last)["plan"]):
        plan |= {k: known[k] for k in plan}
    plan |= {k: cfg.project[k] for k in ("setup", "verify") if cfg.project[k]}
    state["plan"] = plan
    store = Store(root / ".agentos" / "checks" / state["id"], state)
    orch = Orchestrator(root, cfg, store, on_event)
    orch.patient = False  # someone is waiting at a prompt
    wt = orch.home / "main"
    task = new_task("push", f"Commits going to {label}",
                    "There is no written spec. Judge these commits by what their messages and the surrounding code say "
                    f"they should do, and make sure they break nothing that worked before.\n{subjects}")
    try:
        g.git(root, "worktree", "prune")
        wt.parent.mkdir(parents=True, exist_ok=True)
        g.git(root, "worktree", "add", "--detach", str(wt), sha)
        g.copy_files(root, wt, cfg.project["copy"])
        if plan["setup"]:
            await run_shell(plan["setup"], wt)
        verified = "No project check command is known."
        if plan["verify"]:
            ok, tail = await run_shell(plan["verify"], wt)
            orch.log("verify", f"{'passed' if ok else 'FAILED'}: {plan['verify']}")
            if not ok:
                return False, f"the project check fails: {plan['verify']}\n{tail[-3000:]}"
            verified = f"`{plan['verify']}` passed."
            g.scrub(wt)
        problem = await orch.judge(task, wt, base, verified)
        if problem:
            return False, f"{problem[0]}\n{problem[1]}"
        g.approve(root, sha)
        return True, "approved"
    except RunFailed as e:
        return False, f"it could not be checked: {e}"
    finally:
        store.close()
        g.remove_worktree(root, wt)
        shutil.rmtree(orch.home, ignore_errors=True)


def pushed(lines: list[str]) -> list[tuple[str, str]]:
    """(commit, remote ref) for each ref git is about to push, from pre-push's stdin. Deletions are skipped."""
    refs = [line.split() for line in lines if line.strip()]
    return [(sha, ref.removeprefix("refs/heads/")) for _, sha, ref, _ in refs if sha != ZERO]
