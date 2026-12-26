"""The pre-push gate: commits the orchestrator hasn't approved are tested and reviewed first."""

from __future__ import annotations

import shutil
from pathlib import Path

from . import gitops as g
from .config import Config
from .orchestrator import Orchestrator, RunFailed, Store, latest_run, new_run_id, new_state, new_task

ZERO = "0" * 40


async def check_commit(root: Path, cfg: Config, sha: str, label: str, on_event) -> tuple[bool, str]:
    """Returns (approved, explanation). Approval is remembered, so the same commit passes instantly next time."""
    base = g.unchecked_base(root, sha)
    if base is None:
        return True, "already approved or already on the remote"
    span = sha if base == g.EMPTY_TREE else f"{base}..{sha}"
    subjects = g.out(root, "log", "--format=- %s", "-n", "50", span)
    state = new_state(root, f"Keep this project working. These commits are about to be pushed to {label}:\n{subjects}", None)
    state["id"] = f"check-{new_run_id()}-{sha[:7]}"
    plan = {"conventions": "", "setup": "", "verify": "", "lint": "", "coverage": ""}
    if (last := latest_run(root)) and (known := Store.peek(last)["plan"]):
        plan |= {k: known.get(k, "") for k in plan}
    plan |= {k: cfg.project[k] for k in ("setup", "verify", "lint", "coverage") if cfg.project[k]}
    if cfg.checks["lint"] == "off":
        plan["lint"] = ""
    state.update(plan=plan, integ=base)  # what these commits are measured against
    if base == g.EMPTY_TREE:
        state["clean"] = {"lint": False}  # there was nothing before them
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
            await orch.sh(plan["setup"], wt, "setup")
        verified = "No project check command is known."
        if plan["verify"]:
            ok, tail = await orch.sh(plan["verify"], wt, "check")
            orch.log("verify", f"{'passed' if ok else 'FAILED'}: {plan['verify']}")
            if not ok:
                return False, f"the project check fails: {plan['verify']}\n{tail[-3000:]}"
            verified = f"`{plan['verify']}` passed."
            g.scrub(wt)
        problem, notes = await orch.inspect(task, wt, base)
        if problem:
            return False, f"{problem[0]}\n{problem[1]}"
        problem = await orch.judge(task, wt, base, "\n\n".join(filter(None, [verified, notes])))
        if problem:
            return False, f"{problem[0]}\n{problem[1]}"
        g.approve(root, sha)
        return True, "approved"
    except RunFailed as e:
        return False, f"it could not be checked: {e}"
    finally:
        store.close()
        orch.clear(wt)
        shutil.rmtree(orch.home, ignore_errors=True)


def pushed(lines: list[str]) -> list[tuple[str, str]]:
    """(commit, remote ref) for each ref git is about to push, from pre-push's stdin. Deletions are skipped."""
    refs = [line.split() for line in lines if line.strip()]
    return [(sha, ref.removeprefix("refs/heads/")) for _, sha, ref, _ in refs if sha != ZERO]
