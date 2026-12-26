"""Run every test class in a process of its own, a few at a time: python tests/parallel.py [how many at a time] [class ...]"""
import os
import re
import subprocess
import sys
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
LIMIT = 600  # seconds for one class


def run(name: str) -> bool:
    env = {**os.environ, "PYTHONPATH": str(HERE.parent), "PYTHONIOENCODING": "utf-8"}
    start = time.monotonic()
    try:
        p = subprocess.run([sys.executable, "-m", "unittest", "-v", f"test_agentos.{name}"], cwd=HERE, env=env, timeout=LIMIT,
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8", errors="replace")
        ok, out = p.returncode == 0, p.stdout
    except subprocess.TimeoutExpired as e:
        so_far = e.stdout or ""
        ok, out = False, (so_far if isinstance(so_far, str) else so_far.decode("utf-8", "replace")) + f"\nstill running after {LIMIT} s"
    n = re.search(r"^Ran (\d+) test", out, re.M)
    if not ok:
        out = f"\n{'=' * 20} {name}\n{out}"
    print(f"{'' if ok else out}\n{'ok    ' if ok else 'FAILED'} {name}: {n[1] if n else '?'} tests in {time.monotonic() - start:.0f} s".lstrip("\n"), flush=True)
    return ok


def watch(over: threading.Event) -> None:
    """Say so when starting a program gets slow, and which kind. Otherwise a stall of the whole machine looks like a bug of ours."""
    from agentos.system import shell
    kinds = {"python": [sys.executable, "-c", ""], "git": ["git", "--version"], "shell": [*shell(), "true"]}
    while not over.wait(15):
        took = {}
        for kind, argv in kinds.items():
            start = time.monotonic()
            try:
                subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
            except subprocess.TimeoutExpired:
                pass
            took[kind] = time.monotonic() - start
        if max(took.values()) > 5:
            print(f"{time.strftime('%H:%M:%S')} slow to start: {', '.join(f'{k} {t:.1f} s' for k, t in took.items())}", flush=True)


def main() -> None:
    args = sys.argv[1:]
    at_once = int(args.pop(0)) if args and args[0].isdigit() else os.cpu_count() or 2
    import test_agentos
    names = args or [n for n, c in vars(test_agentos).items() if isinstance(c, type) and issubclass(c, unittest.TestCase)
                     and unittest.defaultTestLoader.getTestCaseNames(c)]
    over = threading.Event()
    threading.Thread(target=watch, args=(over,), daemon=True).start()
    with ThreadPoolExecutor(at_once) as pool:
        failed = [n for n, ok in zip(names, pool.map(run, names)) if not ok]
    over.set()
    sys.exit(f"failed: {', '.join(failed)}" if failed else 0)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    main()
