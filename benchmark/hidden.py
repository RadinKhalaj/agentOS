"""What the hidden tests are written with. A test uses what was built like anyone would, and complains when the answer isn't what the spec says."""
from __future__ import annotations

import http.client
import importlib
import importlib.util
import json
import math
import os
import queue
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

AT_ONCE = 6
CROWD = 5  # requests at the same time: more than that, and a server with Python's usual settings turns some away, depending on luck
PORTS = range(20000, 32000, 2)  # below the ones that systems give to whoever asks for any
MOST, ALL = 3 << 30, 6 << 30  # bytes of memory for one program, and for all of them together
GREEDY = "it takes too much memory"


class Wrong(Exception):
    """Something isn't what the spec says."""


# ---- starting what was built ----

RUNNING: dict[int, subprocess.Popen] = {}


def start(argv: list, **how) -> subprocess.Popen:
    """What was built may have an endless loop that eats all the memory there is. So somebody keeps an eye on it, except on Windows.
    It's about memory in use: a server with a hundred threads may well reserve much more than that."""
    p = RUNNING[p.pid] = subprocess.Popen(argv, start_new_session=os.name != "nt", **how)
    p.greedy = False
    if os.name != "nt":
        with LOCK:
            if not any(t.name == "memory" for t in threading.enumerate()):
                threading.Thread(target=watch, name="memory", daemon=True).start()
    return p


LOCK = threading.Lock()


def stop(p: subprocess.Popen) -> None:
    """With everything it has started."""
    if os.name != "nt":
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except OSError:
            pass
    RUNNING.pop(p.pid, None)
    p.kill()
    p.wait(10)


def memory() -> dict[int, int]:
    """Bytes in use by each group of processes."""
    sums: dict[int, int] = {}
    if Path("/proc/self/stat").exists():
        page = os.sysconf("SC_PAGE_SIZE")
        for name in filter(str.isdigit, os.listdir("/proc")):
            try:
                said = Path("/proc", name, "stat").read_text("utf-8", "replace")
            except OSError:  # it's over
                continue
            x = said[said.rindex(")") + 2:].split()
            sums[int(x[2])] = sums.get(int(x[2]), 0) + int(x[21]) * page
    else:
        for line in subprocess.run(["ps", "-axo", "pgid=,rss="], capture_output=True, text=True).stdout.splitlines():
            group, kb = map(int, line.split())
            sums[group] = sums.get(group, 0) + kb * 1024
    return sums


def watch() -> None:
    while True:
        time.sleep(0.1)
        if not RUNNING:
            continue
        used = {pid: n for pid, n in memory().items() if pid in RUNNING}
        while used and (max(used.values()) > MOST or sum(used.values()) > ALL):
            pid = max(used, key=used.get)
            del used[pid]
            if p := RUNNING.pop(pid, None):
                p.greedy = True
                try:
                    os.killpg(pid, signal.SIGKILL)
                except OSError:
                    pass


def equal(a, b) -> bool:
    """Like JSON sees it: 1 is 1.0, but true isn't 1."""
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b or isinstance(a, float) and isinstance(b, float) and math.isnan(a) and math.isnan(b)
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(equal(a[k], b[k]) for k in a)
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(map(equal, a, b))
    return type(a) is type(b) and a == b


def short(x, most: int = 160) -> str:
    text = x if isinstance(x, str) and "\n" in x else repr(x)
    return text if len(text) <= most else text[:most - 1] + "…"


def same(got, want, what: str = "") -> None:
    if not equal(got, want):
        raise Wrong(f"{what + ': ' if what else ''}{short(got)} instead of {short(want)}")


def true(ok, what: str) -> None:
    if not ok:
        raise Wrong(what)


class Done:
    def __init__(self, code: int, out: str, err: str):
        self.code, self.out, self.err = code, out, err


class Reply:
    def __init__(self, status: int, headers, body: bytes):
        self.status, self.headers, self.body = status, {k.lower(): v for k, v in headers}, body

    @property
    def text(self) -> str:
        return self.body.decode("utf-8")

    @property
    def data(self):
        try:
            return json.loads(self.body)
        except ValueError:
            raise Wrong(f"{self.status} with something that isn't JSON: {short(self.body[:200])}") from None


def own_port() -> tuple[int, socket.socket]:
    """A port that no other test gets at the same moment, in this program or in another one: it belongs to whoever holds the one after it.
    If a free one is just looked for, two servers may get the same, and then a test talks to somebody else's."""
    for _ in range(3000):
        port, hold = secrets.choice(PORTS), socket.socket()
        try:
            hold.bind(("127.0.0.1", port + 1))
            with socket.socket() as s:
                s.bind(("127.0.0.1", port))
            return port, hold
        except OSError:
            hold.close()
            time.sleep(0.01)
    raise RuntimeError("there's no free port")


class Server:
    """A program that listens on a port, started the way its spec says."""

    def __init__(self, argv: list[str], cwd: Path, env: dict, log: Path):
        self.port, self.hold = own_port()
        argv = [a.replace("{port}", str(self.port)) for a in argv]
        with log.open("ab") as f:
            self.proc = start(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=f, stderr=f)
        end = time.monotonic() + 15
        while True:
            try:
                socket.create_connection(("127.0.0.1", self.port), 1).close()
                return
            except OSError:
                if self.proc.poll() is not None or time.monotonic() > end:
                    self.kill()
                    said = log.read_text("utf-8", "replace").strip().splitlines()
                    raise Wrong(f"the server doesn't start: {said[-1][:200] if said else 'it says nothing'}") from None
                time.sleep(0.03)

    def ask(self, method: str, path: str, body=None, headers: dict | None = None, raw: bytes | None = None, timeout: float = 15) -> Reply:
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=timeout)
        data = raw if raw is not None else None if body is None else json.dumps(body).encode()
        try:
            c.request(method, path, data, {**({"Content-Type": "application/json"} if data is not None else {}), **(headers or {})})
            r = c.getresponse()
            return Reply(r.status, r.getheaders(), r.read())
        except (OSError, http.client.HTTPException) as e:
            raise Wrong(f"{method} {path}: no proper answer ({type(e).__name__}: {e})") from None
        finally:
            c.close()

    def kill(self) -> None:
        stop(self.proc)
        self.hold.close()


class Trial:
    """One test: what was built, and an empty folder of its own."""

    def __init__(self, work: Path, python: str):
        self.work, self.python, self.servers = work, python, []
        self.tmp = Path(tempfile.mkdtemp(prefix="trial-"))
        self.env = {k: v for k, v in os.environ.items() if k.upper() in ("PATH", "SYSTEMROOT", "TEMP", "TMP", "TMPDIR", "COMSPEC", "PATHEXT", "WINDIR")}
        self.env |= {"PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUNBUFFERED": "1", "HOME": str(self.tmp), "USERPROFILE": str(self.tmp)}

    def run(self, *argv, stdin: str = "", env: dict | None = None, timeout: float = 20, cwd: Path | None = None) -> Done:
        """Runs `python3 ARGV` where the project is."""
        p = start([self.python, *map(str, argv)], cwd=cwd or self.work, env={**self.env, **(env or {})}, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            said = p.communicate(stdin.encode(), timeout)
        except subprocess.TimeoutExpired:
            raise Wrong(f"{' '.join(map(str, argv))[:80]}: no end after {timeout:.0f} s") from None
        finally:
            stop(p)
            for f in (p.stdin, p.stdout, p.stderr):
                f.close()
        if p.greedy:
            raise Wrong(f"{' '.join(map(str, argv))[:80]}: {GREEDY}")
        out, err = (x.decode("utf-8", "replace").replace("\r\n", "\n") for x in said)
        return Done(p.returncode, out, err)

    def serve(self, *argv, env: dict | None = None) -> Server:
        """Starts `python3 ARGV`, with {port} filled in."""
        self.servers.append(Server([self.python, *map(str, argv)], self.work, {**self.env, **(env or {})}, self.tmp / f"server-{len(self.servers)}.log"))
        return self.servers[-1]

    def close(self) -> None:
        for s in self.servers:
            s.kill()
        shutil.rmtree(self.tmp, ignore_errors=True)


def bare_python() -> str:
    """A Python with nothing installed, so that only the standard library is there."""
    from suites import cache
    home = cache() / f"python-{sys.version_info.major}.{sys.version_info.minor}"
    exe = home / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not exe.exists():
        import venv
        new = home.with_name(f"{home.name}-{os.getpid()}-{threading.get_ident()}")  # someone else may be doing the same at this moment
        venv.create(new, with_pip=False, symlinks=os.name != "nt")
        try:
            new.rename(home)
        except OSError:
            shutil.rmtree(new, ignore_errors=True)
    return str(exe)


def load(task: Path, what: str = "tests"):
    """The task's tests.py, or another file of its."""
    spec = importlib.util.spec_from_file_location(f"{what}_{task.name}", task / f"{what}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def tests_of(module) -> dict:
    return {n.removeprefix("test_"): f for n, f in vars(module).items() if n.startswith("test_") and callable(f)}


def attempt(test, work: Path, python: str) -> str:
    """What's wrong, or "" if nothing is."""
    t = Trial(work, python)
    try:
        test(t)
    except Wrong as e:
        return str(e)[:300] or "wrong"
    except Exception as e:  # an answer in a shape nobody expected
        return f"{type(e).__name__}: {e}"[:300]
    finally:
        t.close()
    return ""


def grade(task: Path, work: Path) -> dict[str, str]:
    """Every hidden test of a task, and what's wrong with what's in `work`: "" where it passes."""
    work, module, python = work.resolve(), load(task), bare_python()
    if hasattr(module, "cases"):
        return many(task, work, module.cases(), python, getattr(module, "SECONDS", 5))
    tests = tests_of(module)
    with ThreadPoolExecutor(AT_ONCE) as pool:
        return dict(zip(tests, pool.map(lambda f: attempt(f, work, python), tests.values())))


def many(task: Path, work: Path, cases: list[dict], python: str, seconds: float, hangs: int = 30) -> dict[str, str]:
    """For collections of hundreds of cases: the task's `one(module, case)` says what's wrong. In processes of their own,
    because what was built may hang or take the whole process down."""
    found: dict[str, str] = {}
    parts = [cases[i::AT_ONCE] for i in range(AT_ONCE)]

    def part(todo: list[dict]) -> None:
        stuck = 0
        while todo and stuck < hangs:
            p = start([python, "-X", "utf8", str(Path(__file__).resolve()), str(task), str(work)], cwd=work, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                      env={k: v for k, v in os.environ.items() if not k.startswith("PYTHON")} | {"PYTHONDONTWRITEBYTECODE": "1"})
            said: queue.Queue = queue.Queue()
            threading.Thread(target=lambda: [*map(said.put, p.stdout), said.put(b"")], daemon=True).start()
            threading.Thread(target=feed, args=(p, todo), daemon=True).start()
            why, ready = "", False
            while todo:
                try:
                    line = said.get(timeout=seconds if ready else 30)
                except queue.Empty:
                    why = f"no answer after {seconds:.0f} s" if ready else "it can't be started"
                    break
                if not line:
                    why = GREEDY if p.greedy else "it took the whole process down"
                    break
                name, wrong = json.loads(line)
                if name is None:  # there's nothing to try the cases with
                    found.update({c["name"]: wrong for c in todo})
                    todo = []
                    break
                if not ready:
                    ready = True
                    continue
                found[name] = wrong
                todo = todo[1:]
            stop(p)
            if todo and why:
                found[todo[0]["name"]] = why
                todo, stuck = todo[1:], stuck + 1
        found.update({c["name"]: "not tried any more, because too many before it never ended" for c in todo})

    with ThreadPoolExecutor(AT_ONCE) as pool:
        [*pool.map(part, parts)]
    return {c["name"]: found[c["name"]] for c in cases}


def feed(p: subprocess.Popen, cases: list[dict]) -> None:
    try:
        for c in cases:
            p.stdin.write(json.dumps(c).encode() + b"\n")
        p.stdin.close()
    except OSError:
        pass


def worker(task: Path, work: Path) -> None:
    out = os.fdopen(os.dup(1), "w", encoding="utf-8")  # what was built may print things, and those aren't answers
    os.dup2(os.open(os.devnull, os.O_WRONLY), 1)
    tests = load(task)
    sys.path[0] = str(work)
    sys.modules.update({name: None for name in getattr(tests, "FORBIDDEN", ())})
    try:
        module = importlib.import_module(tests.MODULE)
    except BaseException as e:
        print(json.dumps([None, f"import {tests.MODULE}: {type(e).__name__}: {e}"[:300]]), file=out, flush=True)
        return
    print(json.dumps(["ready", ""]), file=out, flush=True)
    for line in sys.stdin:
        case = json.loads(line)
        try:
            wrong = tests.one(module, case)
        except Wrong as e:
            wrong = str(e)
        except BaseException as e:
            wrong = f"{type(e).__name__}: {e}"
        print(json.dumps([case["name"], (wrong or "")[:300]]), file=out, flush=True)


if __name__ == "__main__":
    sys.modules["hidden"] = sys.modules["__main__"]  # so that the tests' Wrong is this one
    worker(Path(sys.argv[1]), Path(sys.argv[2]))
