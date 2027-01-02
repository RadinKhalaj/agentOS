"""Everything that differs between Windows and the rest: processes, launchers, shells, files."""

from __future__ import annotations

import asyncio
import functools
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

WINDOWS = os.name == "nt"


class LaunchError(OSError):
    pass


# ---- files ---------------------------------------------------------------------------------------

def read(path: Path) -> str:
    """Patient on Windows, where nobody can open a file in the moment it is replaced."""
    for _ in range(20 if WINDOWS else 0):
        try:
            return path.read_text(encoding="utf-8", errors="replace")
        except PermissionError:
            time.sleep(0.02)
    return path.read_text(encoding="utf-8", errors="replace")


def write(path: Path, text: str) -> None:
    """UTF-8 with plain newlines everywhere: Windows' defaults would break shell scripts and hooks."""
    path.write_text(text, encoding="utf-8", newline="\n")


def swap_in(tmp: Path, dest: Path) -> None:
    """os.replace, but patient: on Windows it fails while anything else has the file open."""
    for _ in range(40 if WINDOWS else 1):
        try:
            return os.replace(tmp, dest)
        except PermissionError:
            if not WINDOWS:
                raise
            time.sleep(0.05)
    os.replace(tmp, dest)


async def whole(work, *args):
    """Do it in a thread, and to its end even if someone stops us meanwhile: half a copy couldn't be removed."""
    job = asyncio.ensure_future(asyncio.to_thread(work, *args))
    try:
        return await asyncio.shield(job)
    finally:
        await asyncio.wait([job])
        job.exception()


def cache_dir() -> Path:
    if base := os.environ.get("XDG_CACHE_HOME"):
        return Path(base) / "agentos"
    if WINDOWS and os.environ.get("LOCALAPPDATA"):
        return Path(os.environ["LOCALAPPDATA"]) / "agentos"
    return Path.home() / ".cache" / "agentos"


def setup_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8" if WINDOWS else None, errors="replace")
    if WINDOWS:
        os.system("")  # switches on ANSI colours in older consoles
        # Otherwise a claude.exe sitting in the project folder would be run instead of the real one.
        os.environ.setdefault("NoDefaultCurrentDirectoryInExePath", "1")


# ---- launching -----------------------------------------------------------------------------------

def _shim_target(path: Path) -> list[str] | None:
    """What an npm-style .cmd launcher really runs.

    Going through the .cmd would hand our arguments to cmd.exe, which mangles quotes (and so every
    JSON schema) and can be made to run whatever follows a stray & in them.
    """
    text = read(path)
    targets = [t for t in re.findall(r'"%(?:~dp0|dp0%)\\?([^"%]+)"', text) if not t.lower().endswith("node.exe")]
    if not targets:
        return None
    target = Path(os.path.normpath(path.parent / targets[-1].replace("\\", os.sep)))
    if not target.exists():
        return None
    if target.suffix.lower() == ".exe":
        return [str(target)]
    progs = [p for p in re.findall(r'SET "?_prog=([^"\r\n]+)"?', text, re.I) if "dp0" not in p]
    local = path.parent / "node.exe"
    prog = str(local) if local.exists() else shutil.which(progs[-1] if progs else "node")
    return [prog, str(target)] if prog else None


def resolve(argv: list[str]) -> list[str]:
    """argv with its program made directly executable."""
    found = shutil.which(argv[0])
    if not found:
        raise LaunchError(f"{argv[0]} is not installed")
    if not WINDOWS:
        return argv
    if found.lower().endswith((".cmd", ".bat")):
        if real := _shim_target(Path(found)):
            return [*real, *argv[1:]]
        if any(re.search(r'["&|<>^%!\r\n]', a) for a in argv[1:]):
            raise LaunchError(f"{found} is a batch file, which can't be given these arguments safely")
    return [found, *argv[1:]]


@functools.cache
def shell() -> list[str]:
    """How to run a command line. On Windows that's the bash that comes with Git, so that plans,
    tests and hooks can use the same commands everywhere."""
    if not WINDOWS:
        return ["/bin/sh", "-c"]
    if git := shutil.which("git"):
        exec_path = subprocess.run([git, "--exec-path"], capture_output=True, text=True).stdout.strip()
        for parent in Path(exec_path).parents:
            for sub in ("bin/bash.exe", "usr/bin/bash.exe"):
                if (parent / sub).exists():
                    return [str(parent / sub), "-c"]
    raise LaunchError("Git Bash not found. Install Git for Windows from https://git-scm.com")


_held: subprocess.Popen | None = None


def hold_shell() -> subprocess.Popen | None:
    """Keep one idle Git Bash open for as long as we run.

    All of them share memory that the first one sets up and the last one takes down. If that first one is ended halfway,
    which happens when we stop an agent or a check, every bash after it waits 15 seconds for it, for as long as any is left.
    With one always there, it's set up once. This one ends by itself when we do, because its input closes.
    """
    global _held
    if WINDOWS and (_held is None or _held.poll() is not None):
        try:
            # Not in the project: Windows can't remove a folder that something runs in.
            _held = subprocess.Popen([*shell(), "echo ready; read -r _"], cwd=Path(sys.executable).parent, stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=0x00000200)
            _held.stdout.readline()
        except OSError:
            pass  # no Git Bash. Whatever needs it will say so
    return _held


commands_elsewhere = ""  # set when setup, checks and tests run in a container


def describe() -> str:
    """For the models: what commands on this machine can count on."""
    system = {"win32": "Windows", "darwin": "macOS"}.get(sys.platform, "Linux")
    tools = [t for t in ("python3", "python", "node", "npm", "pnpm", "bun", "uv", "go", "cargo", "docker")
             if (p := shutil.which(t)) and "WindowsApps" not in p]  # those are Store adverts, not Python
    how, checks = "Git Bash (POSIX syntax, not cmd or PowerShell)" if WINDOWS else "sh", "AgentOS runs checks and tests with CI=1."
    if commands_elsewhere:
        return f"The computer you are on runs {system}. {commands_elsewhere} {checks}"
    return f"This machine runs {system}. Commands run in {how}. {checks} Installed: {', '.join(tools) or 'no common tools'}."


def stop_signals() -> list[int]:
    """Everything that means "stop", including the terminal being closed."""
    return [getattr(signal, n) for n in ("SIGINT", "SIGTERM", "SIGHUP", "SIGBREAK") if hasattr(signal, n)]


# ---- process groups ------------------------------------------------------------------------------

if WINDOWS:
    import ctypes
    from ctypes import wintypes

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _k32.CreateJobObjectW.restype = wintypes.HANDLE
    _k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    _k32.OpenProcess.restype = wintypes.HANDLE
    _k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    _k32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    _k32.CloseHandle.argtypes = [wintypes.HANDLE]
    _k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    _k32.QueryInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p]
    _nt = ctypes.WinDLL("ntdll")
    _nt.NtResumeProcess.argtypes = [wintypes.HANDLE]
    _PROCESS_RIGHTS = 0x0100 | 0x0001 | 0x0800  # set quota and terminate, which a job needs, and suspend or resume

    _k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    _SYNCHRONIZE = 0x00100000

    class _JobList(ctypes.Structure):  # JOBOBJECT_BASIC_PROCESS_ID_LIST
        _fields_ = [("all", wintypes.DWORD), ("here", wintypes.DWORD), ("pids", ctypes.c_size_t * 1000)]

    class _JobLimits(ctypes.Structure):  # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD), ("IoInfo", ctypes.c_uint64 * 6),
                    ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]


class Group:
    """A process and everything it starts, so all of it can be stopped together. Make one right after starting something with SPAWN:
    on Windows it waits until then. Git's bash starts another at once, and that one would go on running if it was there before the group."""

    SPAWN = {"creationflags": 0x00000200 | 0x00000004} if WINDOWS else {"start_new_session": True}  # new process group, suspended

    notes: Path | None = None  # where to write down what is running, so a later start can clean up after a crash

    def __init__(self, pid: int, notes: Path | None = None):
        self.pid = pid
        self.job = None
        self.ending: list[int] = []  # on Windows, handles of what was told to end
        self.note = None
        notes = notes or Group.notes
        if notes and not WINDOWS:  # Windows ends them by itself, see below
            try:
                notes.mkdir(parents=True, exist_ok=True)
                self.note = notes / str(pid)
                write(self.note, _born(pid))
            except OSError:
                pass
        if WINDOWS:
            self.job = _k32.CreateJobObjectW(None, None)
            limits = _JobLimits(LimitFlags=0x2000)  # end them all if we disappear, e.g. the window is closed
            _k32.SetInformationJobObject(self.job, 9, ctypes.byref(limits), ctypes.sizeof(limits))
            handle = _k32.OpenProcess(_PROCESS_RIGHTS, False, pid)
            if handle:
                _k32.AssignProcessToJobObject(self.job, handle)
                _nt.NtResumeProcess(handle)
                _k32.CloseHandle(handle)

    def ask(self) -> None:
        """Let it exit by itself. Windows has no such request, so there it is simply ended."""
        if WINDOWS:
            self._terminate()
        else:
            self._signal(signal.SIGTERM)

    def _terminate(self) -> None:
        if not self.job:  # Windows would take that for our own
            return
        seen = _JobList()  # from before, because the job forgets them as soon as they are told
        _k32.QueryInformationJobObject(self.job, 3, ctypes.byref(seen), ctypes.sizeof(seen), None)
        self.ending += filter(None, (_k32.OpenProcess(_SYNCHRONIZE, False, pid) for pid in seen.pids[:seen.here]))
        _k32.TerminateJobObject(self.job, 1)

    def here(self) -> bool:
        """Is anything of it still running? On Windows `end` waits for that."""
        return not WINDOWS and _alive(self.pid)

    def end(self) -> None:
        if not WINDOWS:
            _kill(self.pid)
            if self.note:
                self.note.unlink(missing_ok=True)
        elif self.job:
            self._terminate()
            until = time.monotonic() + 2  # they hold ports and files until they have really ended
            for handle in self.ending:
                _k32.WaitForSingleObject(handle, max(0, int((until - time.monotonic()) * 1000)))
                _k32.CloseHandle(handle)
            self.ending = []
            _k32.CloseHandle(self.job)
            self.job = None

    def _signal(self, sig) -> None:
        try:
            os.killpg(self.pid, sig)
        except (ProcessLookupError, PermissionError):
            pass


def _alive(group: int) -> bool:
    """Is anything of this process group still running? What has ended stays listed until whoever started it takes note, which can take forever in a container."""
    try:
        os.killpg(group, 0)
        listed = subprocess.run(["ps", "-A", "-o", "pgid=", "-o", "stat="], capture_output=True, text=True).stdout
    except (ProcessLookupError, PermissionError):
        return False
    except OSError:  # there is no ps
        return True
    return any(x[0] == str(group) and x[1][0] != "Z" for x in map(str.split, listed.splitlines()) if len(x) > 1)


def _kill(group: int) -> bool:
    """End all of it, and wait for that: it holds ports until it has really ended. Returns whether there was anything."""
    try:
        os.killpg(group, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        return False
    until = time.monotonic() + 1
    while _alive(group) and time.monotonic() < until:
        time.sleep(0.01)
    return True


def _born(pid: int) -> str:
    """When a process started. A number can be used again by another process; the two together can't."""
    try:
        return subprocess.run(["ps", "-o", "lstart=", "-p", str(pid)], capture_output=True, text=True,
                              env={**os.environ, "LC_ALL": "C", "TZ": "UTC"}).stdout.strip()
    except OSError:
        return ""


def reap_others(home: Path, own: Path) -> None:
    """End what was left when AgentOS crashed. Each one notes what it has started in a folder "running-" and its own number. What belongs to one that's still there stays."""
    for notes in home.glob("running-*"):
        pid = notes.name[8:]
        if notes != own and not (pid.isdigit() and _born(int(pid))):
            reap(notes)
            shutil.rmtree(notes, ignore_errors=True)


def reap(notes: Path) -> int:
    """End what a crashed run left running. Returns how many there were."""
    n = 0
    for note in notes.glob("*") if notes.is_dir() and not WINDOWS else ():
        born = read(note)
        if note.name.isdigit() and born and _born(int(note.name)) == born:
            n += _kill(int(note.name))
        note.unlink(missing_ok=True)
    return n
