"""AgentOS as a desktop app: an icon, and a window of its own that starts with your projects.

The window is Edge or Chrome without the browser around it. Behind it, each project you open runs the same
`agentos` you would start in a terminal. Closing the window stops them; an unfinished run can be continued.
"""
from __future__ import annotations

import hmac
import json
import os
import plistlib
import re
import secrets
import shlex
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler
from pathlib import Path

from . import gitops as g
from . import health, maintain, system
from .mainline import there
from .orchestrator import Store, latest_run
from .server import Server

HERE = Path(__file__).parent
HOME_VAR = "AGENTOS_HOME"  # tells a project's window how to get back here
START_WAIT = 45


class AppError(Exception):
    pass


# ---- projects ------------------------------------------------------------------------------------

def remember(root: Path) -> None:
    """Put a project at the top of the list."""
    path = system.cache_dir() / "projects.json"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(f".{os.getpid()}")
        system.write(tmp, json.dumps([str(root), *(p for p in remembered() if p != str(root))][:30]))
        system.swap_in(tmp, path)
    except OSError:
        pass  # only a convenience


def remembered() -> list[str]:
    try:
        return [p for p in json.loads(system.read(system.cache_dir() / "projects.json")) if isinstance(p, str)]
    except (OSError, ValueError, TypeError):
        return []


SAYS = {"done": "finished", "partial": "finished with gaps", "failed": "failed", "stopped": "stopped", "running": "interrupted", "approval": "plan ready", "planning": "interrupted"}


def forget(path: str) -> bool:
    """Take a project off the list. Nothing in it changes."""
    had = remembered()
    left = [p for p in had if p != path and p != str(Path(path).expanduser().resolve())]
    if len(left) < len(had):
        system.write(system.cache_dir() / "projects.json", json.dumps(left))
    return len(left) < len(had)


def projects() -> list[dict]:
    """Every project, those that need you first, then those at work, then by when they were last used."""
    with ThreadPoolExecutor(8) as pool:
        found = [p for p in pool.map(_project, remembered()) if p]
    return sorted(found, key=lambda p: (not (p["needs"] or p["maintenance"]), not p["live"]))


def _project(path: str) -> dict | None:
    from .cli import live_info
    p = Path(path)
    if not (p / ".git").exists():
        return None
    last = {}
    try:
        if run := latest_run(p):
            last = Store.peek(run)
    except (OSError, ValueError):
        pass
    try:
        maintenance = bool(maintain.waiting(p))
    except (g.GitError, OSError, KeyError, TypeError):
        maintenance = False
    past = health.history(p)
    live = bool(live_info(p)) if (p / ".agentos" / "live.json").exists() else False
    tasks = last.get("tasks") or []
    return {"path": str(p), "name": p.name, "goal": (last.get("goal") or "").split("\n")[0][:140], "status": last.get("status", ""), "when": last.get("ended") or last.get("created") or 0,
            "unfinished": bool(tasks) and not last.get("landed") and last.get("status") != "done" and last.get("kind") != "maintenance",
            "live": live, "needs": live and (last.get("status") == "approval" or bool(last.get("asks"))), "tasks": len(tasks), "done": sum(map(there, tasks)),
            "cost": last.get("cost") or 0, "tokens": last.get("tokens") or 0, "health": health.overall(past[-1] if past else None), "maintenance": maintenance,
            "scheduled": maintain.says(p)}


def new_project(name: str) -> Path:
    name = re.sub(r"[^\w .-]", "", name).strip(" .")[:60]
    if not name:
        raise AppError("give the project a name")
    path = Path.home() / "AgentOS" / name
    if path.exists():
        raise AppError(f"{path} already exists. Open it instead, or pick another name")
    try:
        path.mkdir(parents=True)
        g.git(path, "init", "-q", "-b", "main")
    except OSError as e:
        raise AppError(f"couldn't create {path}: {e.strerror or e}") from None
    return path


def existing(text: str) -> Path:
    path = Path(text.strip().strip('"')).expanduser()
    if not path.is_absolute() or not path.is_dir():
        raise AppError("that folder doesn't exist. Paste its full path")
    root = g.find_root(path)
    if not root:
        raise AppError(f"{path} isn't a git project yet. Make a new project here, or run `git init` in that folder and commit your files")
    if Path.home().resolve().is_relative_to(Path(root).resolve()):
        raise AppError("that is your whole home folder. Pick a project inside it")
    return Path(root)


class Project:
    """`agentos` running in one project, without a terminal."""

    def __init__(self, root: Path, resume: bool, home: str, command: str = ""):
        self.root, self.url, self.said = root, "", []
        flags = {**system.Group.SPAWN}
        if system.WINDOWS:  # a hidden console, which everything it starts shares. Without one, each would pop up its own
            flags["creationflags"] |= subprocess.CREATE_NO_WINDOW
        self.proc = subprocess.Popen(
            [sys.executable, "-P", "-u", "-m", "agentos", command or ("resume" if resume else "run"), "--no-open"], cwd=root,
            env={**os.environ, HOME_VAR: home, "NO_COLOR": "1"}, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, encoding="utf-8", errors="replace", **flags)
        self.group = system.Group(self.proc.pid)
        ready = threading.Event()

        def read():
            with self.proc.stdout as out:
                for line in out:
                    self.said = [*self.said[-20:], line.rstrip()]
                    if not self.url and (m := re.search(r"http://127\.0\.0\.1:\d+/#[\w-]+", line)):
                        self.url = m[0]
                        ready.set()
            ready.set()
        threading.Thread(target=read, daemon=True).start()
        ready.wait(START_WAIT)
        if not self.url:
            self.close()
            text = "\n".join(self.said)
            raise AppError(text.split("agentos: ", 1)[-1][-600:] or "AgentOS didn't start in that project")

    def alive(self) -> bool:
        return self.proc.poll() is None

    def close(self) -> None:
        """Stop its run properly, so it can be continued, and then the process itself."""
        from .cli import ask, live_info
        if self.alive() and (info := live_info(self.root)):
            try:
                ask(info, "/api/stop", {})
            except OSError:
                pass
            for _ in range(40):
                if not self.alive() or not live_info(self.root):
                    break
                time.sleep(0.25)
        if self.alive():
            self.group.ask()
            try:
                self.proc.wait(8)
            except subprocess.TimeoutExpired:
                pass
        self.group.end()


# ---- the start screen ----------------------------------------------------------------------------

class App:
    def __init__(self):
        self.token = secrets.token_urlsafe(16)
        self.open: dict[str, Project] = {}
        self.lock = threading.Lock()
        self.quit = threading.Event()
        self.visited = False
        self.own_window = True
        self.httpd = Server(("127.0.0.1", 0), self.handler())
        self.httpd.daemon_threads = True
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        self.url = f"{self.base}/#{self.token}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def start(self, root: Path, resume: bool = False) -> str:
        """The address of this project's window, starting it if needed."""
        from .cli import live_info
        with self.lock:
            now = self.open.get(str(root))
            if now and now.alive():
                return now.url
            if info := live_info(root):  # started from a terminal
                return f"{info['base']}/#{info['token']}"
            self.open[str(root)] = Project(root, resume, self.url)
            remember(root)
            return self.open[str(root)].url

    def act(self, kind: str, d: dict) -> dict:
        if kind == "open":
            return {"url": self.start(existing(str(d.get("path", ""))), bool(d.get("resume")))}
        if kind == "new":
            return {"url": self.start(new_project(str(d.get("name", ""))))}
        if kind == "simulate":
            with self.lock:
                now = self.open.get("simulation")
                if not now or not now.alive():
                    now = self.open["simulation"] = Project(Path.home(), False, self.url, "simulate")
                return {"url": now.url}
        if kind == "forget":
            return {"gone": forget(str(d.get("path", "")))}
        if kind == "browse":
            return {"path": pick_folder()}
        if kind == "quit":
            self.quit.set()
            return {}
        raise AppError("unknown request")

    def handler(app):
        class Handler(BaseHTTPRequestHandler):
            timeout = 90

            def log_message(self, *a):
                pass

            def reply(self, code, body: bytes, ctype="application/json"):
                self.send_response(code)
                for k, v in (("Content-Type", ctype), ("Content-Length", str(len(body))), ("Cache-Control", "no-store"),
                             ("X-Content-Type-Options", "nosniff"), ("X-Frame-Options", "DENY"), ("Referrer-Policy", "no-referrer")):
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(body)

            def known(self) -> bool:
                ok = hmac.compare_digest(self.headers.get("X-Token", "").encode(), app.token.encode())
                if not ok:
                    self.reply(403, b'{"error":"bad token"}')
                return ok

            def do_GET(self):
                if self.path == "/":
                    app.visited = True
                    return self.reply(200, (HERE / "home.html").read_bytes(), "text/html; charset=utf-8")
                if self.path != "/api/home":
                    return self.reply(404, b"{}")
                if self.known():
                    running = [p for p, x in app.open.copy().items() if x.alive()]
                    self.reply(200, json.dumps({"projects": projects(), "open": running, "quit": not app.own_window,
                                                "folder": str(Path.home() / "AgentOS")}).encode())

            def do_POST(self):
                size = self.headers.get("Content-Length") or "0"
                sent = self.rfile.read(min(int(size), 10_000)) if size.isascii() and size.isdigit() else b""  # before any answer, or Windows may show a broken connection in place of it
                if not self.known():
                    return
                try:
                    self.reply(200, json.dumps(app.act(self.path.removeprefix("/api/"), json.loads(sent or b"{}"))).encode())
                except (AppError, g.GitError, ValueError, AttributeError, OSError) as e:
                    self.reply(400, json.dumps({"error": str(e)}).encode())
        return Handler

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        with self.lock:
            jobs = [threading.Thread(target=p.close) for p in self.open.values()]
        for j in jobs:
            j.start()
        for j in jobs:
            j.join()


def pick_folder() -> str:
    """The system's own folder dialog. Empty if it was cancelled."""
    if system.WINDOWS:
        cmd = ["powershell", "-NoProfile", "-STA", "-Command",
               "[Console]::OutputEncoding = [Text.Encoding]::UTF8; Add-Type -AssemblyName System.Windows.Forms; "
               "$top = New-Object System.Windows.Forms.Form -Property @{TopMost = $true}; "
               "$d = New-Object System.Windows.Forms.FolderBrowserDialog; if ($d.ShowDialog($top) -eq 'OK') { $d.SelectedPath }"]
    elif sys.platform == "darwin":
        cmd = ["osascript", "-e", "POSIX path of (choose folder)"]
    elif shutil.which("zenity"):
        cmd = ["zenity", "--file-selection", "--directory"]
    else:
        raise AppError("paste the folder's path instead")
    return subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace").stdout.strip()


# ---- the window ----------------------------------------------------------------------------------

def browser() -> str:
    """A browser that can show a page as an app of its own."""
    if system.WINDOWS:
        bases = [os.environ.get(v) for v in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")]
        found = [Path(b, *p) for p in (("Microsoft", "Edge", "Application", "msedge.exe"), ("Google", "Chrome", "Application", "chrome.exe"))
                 for b in bases if b]
    elif sys.platform == "darwin":
        found = [Path(b, f"{n}.app/Contents/MacOS/{n}") for n in ("Google Chrome", "Microsoft Edge", "Brave Browser", "Chromium")
                 for b in ("/Applications", Path.home() / "Applications")]
    else:
        found = [Path(p) for n in ("google-chrome", "microsoft-edge", "brave-browser", "chromium", "chromium-browser") if (p := shutil.which(n))]
    return next((str(p) for p in found if p.exists()), "")


def show(url: str) -> subprocess.Popen | None:
    exe = browser()
    if not exe:
        return None
    # A profile of its own makes this a separate program, which ends when its last window is closed.
    return subprocess.Popen([exe, f"--app={url}", f"--user-data-dir={system.cache_dir() / 'window'}", "--window-size=1360,860",
                             "--no-first-run", "--no-default-browser-check", "--disable-background-mode",
                             "--disable-background-timer-throttling", *os.environ.get("AGENTOS_BROWSER_FLAGS", "").split()],
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def shell_environment() -> None:
    """Apps started from an icon on macOS and Linux don't get what your shell sets up, such as where `claude` is."""
    mark, code = "agentos-environment:", "import json, os; print('agentos-environment:' + json.dumps(dict(os.environ)))"
    try:
        out = subprocess.run([os.environ.get("SHELL") or "/bin/sh", "-ilc", shlex.join([sys.executable, "-c", code])], timeout=15,
                             capture_output=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, start_new_session=True).stdout
        theirs = json.loads(out.rsplit(mark, 1)[1].splitlines()[0])
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return
    path = [*theirs.pop("PATH", "").split(os.pathsep), *os.environ.get("PATH", "").split(os.pathsep)]
    os.environ["PATH"] = os.pathsep.join(dict.fromkeys(p for p in path if p))
    for k, v in theirs.items():
        os.environ.setdefault(k, v)


def run() -> int:
    if system.WINDOWS and sys.stdout is None:  # started from the icon, by pythonw. See Project about the console
        subprocess.Popen([str(Path(sys.executable).with_name("python.exe")), "-P", "-m", "agentos", "app"],
                         creationflags=subprocess.CREATE_NO_WINDOW)
        return 0
    if not system.WINDOWS and not sys.stdin.isatty():
        shell_environment()
    note = system.cache_dir() / "app.json"
    try:  # already open? Then just another window
        info = json.loads(system.read(note))
        req = urllib.request.Request(info["base"] + "/api/home", None, {"X-Token": info["token"]})
        urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=5).close()
        show(f"{info['base']}/#{info['token']}") or webbrowser.open(f"{info['base']}/#{info['token']}")
        return 0
    except (OSError, ValueError, KeyError, TypeError):
        pass
    app = App()
    note.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(note, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"base": app.base, "token": app.token}, f)
    for sig in system.stop_signals():
        signal.signal(sig, lambda *_: app.quit.set())
    window, opened = show(app.url), time.time()
    if window:
        print("AgentOS is open in its own window. Close that window to quit.")
    try:
        while not app.quit.wait(0.5):
            if window and window.poll() is not None:
                if time.time() - opened > 5:
                    break  # they closed it
                window = None  # it handed over to another process, or didn't work
            if not window and app.own_window:
                app.own_window = False
                if not app.visited:
                    webbrowser.open(app.url)
                print(f"AgentOS is open in your browser: {app.url}\nPress Quit there, or Ctrl-C here, when you're done.")
    finally:
        note.unlink(missing_ok=True)
        app.close()
        if window and window.poll() is None:
            window.terminate()
    return 0


# ---- the icon ------------------------------------------------------------------------------------

def _powershell(script: str, **env: str) -> str:
    p = subprocess.run(["powershell", "-NoProfile", "-Command", "[Console]::OutputEncoding = [Text.Encoding]::UTF8; $ErrorActionPreference = 'Stop'; " + script],
                       env={**os.environ, **env}, capture_output=True, encoding="utf-8", errors="replace")
    if p.returncode:
        raise AppError(f"Windows wouldn't make the shortcut: {p.stderr.strip()[:300]}")
    return p.stdout.strip()


def _places() -> list[Path]:
    """Where the icon goes: the desktop, and wherever the system lists its apps."""
    if system.WINDOWS:  # asked for, because OneDrive often moves the desktop
        desktop, menu = _powershell("[Environment]::GetFolderPath('Desktop'); [Environment]::GetFolderPath('Programs')").splitlines()
        return [Path(desktop, "AgentOS.lnk"), Path(menu, "AgentOS.lnk")]
    if sys.platform == "darwin":
        return [Path.home() / "Desktop" / "AgentOS.app", Path.home() / "Applications" / "AgentOS.app"]
    desktop = ""
    if shutil.which("xdg-user-dir"):
        desktop = subprocess.run(["xdg-user-dir", "DESKTOP"], capture_output=True, text=True).stdout.strip()
    data = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return [Path(desktop or Path.home() / "Desktop") / "agentos.desktop", data / "applications" / "agentos.desktop"]


def install() -> list[Path]:
    places, start = _places(), [sys.executable, "-P", "-m", "agentos", "app"]
    for place in places:
        if not system.WINDOWS and place.parent.name == "Desktop" and not place.parent.exists():
            continue  # no desktop to put it on
        place.parent.mkdir(parents=True, exist_ok=True)
        if system.WINDOWS:
            _powershell("$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:A_LINK); $s.TargetPath = $env:A_EXE; "
                        "$s.Arguments = '-P -m agentos app'; $s.WorkingDirectory = $env:USERPROFILE; $s.IconLocation = $env:A_ICON; "
                        "$s.Description = 'A team of AI coding agents'; $s.Save()",
                        A_LINK=str(place), A_EXE=str(Path(sys.executable).with_name("pythonw.exe")), A_ICON=str(HERE / "icon.ico"))
        elif sys.platform == "darwin":
            mac_app(place, start)
        else:
            quoted = " ".join('"' + re.sub(r'(["`$\\])', r"\\\1", a) + '"' for a in start).replace("%", "%%")
            system.write(place, f"[Desktop Entry]\nType=Application\nName=AgentOS\nComment=A team of AI coding agents\n"
                                f"Exec={quoted}\nIcon={HERE / 'icon.png'}\nCategories=Development;\n")
            place.chmod(0o755)
            if shutil.which("gio"):  # GNOME asks for this before it starts anything from the desktop
                subprocess.run(["gio", "set", str(place), "metadata::trusted", "true"], capture_output=True)
    return [p for p in places if p.exists()]


def mac_app(place: Path, start: list[str]) -> None:
    for d in ("MacOS", "Resources"):
        (place / "Contents" / d).mkdir(parents=True, exist_ok=True)
    with open(place / "Contents" / "Info.plist", "wb") as f:
        plistlib.dump({"CFBundleName": "AgentOS", "CFBundleIdentifier": "io.github.radinkhalaj.agentos", "CFBundleExecutable": "AgentOS",
                       "CFBundleIconFile": "icon", "CFBundlePackageType": "APPL", "CFBundleVersion": "1", "LSUIElement": True}, f)
    script = place / "Contents" / "MacOS" / "AgentOS"
    system.write(script, f"#!/bin/sh\nexec {shlex.join(start)}\n")
    script.chmod(0o755)
    shutil.copyfile(HERE / "icon.icns", place / "Contents" / "Resources" / "icon.icns")


def uninstall() -> list[Path]:
    gone = [p for p in _places() if p.exists()]
    for p in gone:
        shutil.rmtree(p) if p.is_dir() else p.unlink()
    return gone
