"""Use the desktop app like a person would: icon, window, new project, close. Needs a desktop, Edge or Chrome, and any agent CLI."""

import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from agentos import app, system  # noqa: E402

NOTE = system.cache_dir() / "app.json"


def call(link: str, path: str, body=None):
    base, token = link.split("/#")
    req = urllib.request.Request(base + path, None if body is None else json.dumps(body).encode(), {"X-Token": token})
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=60) as r:
        return json.loads(r.read())


def wait(what: str, ready, seconds: int = 40):
    end = time.time() + seconds
    while time.time() < end:
        try:
            if got := ready():
                print("ok:", what, flush=True)
                return got
        except (OSError, ValueError, KeyError):
            pass
        time.sleep(0.5)
    processes()
    sys.exit(f"FAILED: {what}")


def processes() -> None:
    """What is still running, to explain a failure."""
    if system.WINDOWS:
        print(subprocess.run(["powershell", "-NoProfile", "-Command",
                              "Get-CimInstance Win32_Process | Where-Object { $_.Name -match 'edge|chrome|python' -and $_.CommandLine -notmatch '--type=' } | "
                              "ForEach-Object { \"$($_.ProcessId) <- $($_.ParentProcessId) window=$((Get-Process -Id $_.ProcessId).MainWindowTitle) $($_.CommandLine)\" }"],
                             capture_output=True, encoding="utf-8", errors="replace").stdout, flush=True)


def gone(link: str, path: str) -> bool:
    try:
        call(link, path)
        return False
    except OSError:
        return True


places = app.install()
print("icons:", *places)
assert len(places) == 2 or not system.WINDOWS, places
if system.WINDOWS:
    os.startfile(places[0])  # a double-click
else:
    subprocess.Popen([sys.executable, "-P", "-m", "agentos", "app"])


def home() -> str:
    d = json.loads(system.read(NOTE))
    call(link := f"{d['base']}/#{d['token']}", "/api/home")
    return link


start = wait("the icon starts the app", home)
time.sleep(6)
assert not call(start, "/api/home")["quit"], "it has no window of its own"
name = f"real app test {os.getpid()}"
project = call(start, "/api/new", {"name": name})["url"]
state = wait("a new project opens", lambda: call(project, "/api/state"))
assert state["home"] == start and state["state"]["status"] == "idle", state
assert [p["name"] for p in call(start, "/api/home")["projects"]][0] == name
subprocess.run([sys.executable, "-P", "-m", "agentos", "app"], timeout=30, check=True)
assert home() == start, "a second start must not make a second app"
print("ok: starting it again shows the same app")


def closed() -> bool:
    """Close one window, as the X does. There are two: starting it again opened another."""
    if system.WINDOWS:
        subprocess.run(["taskkill", "/IM", Path(app.browser()).name], capture_output=True)
    else:
        subprocess.run(["pkill", "-TERM", "-f", f"user-data-dir={system.cache_dir() / 'window'}"])
    time.sleep(1)
    return gone(start, "/api/home")


wait("closing its windows ends the app", closed)
wait("and the project in it", lambda: gone(project, "/api/state"))
for p in app.uninstall():
    print("removed", p)
assert not any(p.exists() for p in places)
