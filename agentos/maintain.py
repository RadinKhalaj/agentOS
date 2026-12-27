"""Maintenance: look at how a project is doing, and have a team put right what was found, on a branch of its own.

`agentos maintain` does it once, `agentos maintain --every week` by itself, at a time you choose. If nothing is wrong, no model is
used. What gets done is tested and reviewed like everything else, but it always waits for you: `agentos maintain --accept`, or the
button on the start screen and in the window, brings it into your branch.
"""
from __future__ import annotations

import hashlib
import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from . import gitops as g
from . import config, health, pulls, system
from .orchestrator import Store, runs_dir

DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


class ScheduleError(Exception):
    pass


def runs(root: Path) -> list[tuple[Path, dict]]:
    """Maintenance runs, newest first."""
    out = []
    for path in runs_dir(root).glob("*"):
        try:
            s = Store.peek(path)
        except (OSError, ValueError):
            continue
        if s.get("kind") == "maintenance":
            out.append((path, s))
    return sorted(out, key=lambda x: x[1].get("created") or 0, reverse=True)


def waiting(root: Path) -> tuple[Path, dict] | None:
    """Finished maintenance that you haven't accepted or turned down yet."""
    for path, s in runs(root):
        if s["status"] == "done" and not s["landed"] and not s.get("declined") and not s.get("ended") is None:
            if g.contains(root, s["base_branch"], s["approved_sha"]):  # it came in another way, like a pull request
                continue
            return path, s
    return None


def summary(root: Path) -> dict | None:
    """What is waiting, for the window and the start screen."""
    if not (found := waiting(root)):
        return None
    path, s = found
    changed = g.git(root, "diff", "--stat=100", f"{s.get('base_sha') or s['base_branch']}..{s['approved_sha']}", check=False).stdout
    return {"id": path.name, "when": s["ended"], "says": s["result"], "tasks": [t["title"] for t in s["tasks"] if t["status"] == "done"], "changed": changed.strip()[-4000:],
            "branch": s["base_branch"], "pull": (s.get("pull") or {}).get("url", "")}


def decline(root: Path) -> bool:
    found = waiting(root)
    if not found:
        return False
    store = Store.open(found[0])
    store.state["declined"] = time.time()
    store.save()
    store.close()
    return True


def why_not(root: Path, entry: dict) -> str:
    """A reason to leave it for now, or nothing."""
    if waiting(root):
        return "the last maintenance is still waiting for you"
    if not health.todo(entry):
        return "there is nothing to put right"
    last = next(iter(runs(root)), None)
    if last and last[1]["goal"].split("\n\nKeep every change")[0] == health.goal(entry).split("\n\nKeep every change")[0] and last[1].get("base_sha") == entry["sha"]:
        return "it is the same as last time, and nothing has changed since"
    return ""


# ---- doing it by itself --------------------------------------------------------------------------

def _key(root: Path) -> str:
    return hashlib.sha1(str(root).encode()).hexdigest()[:10]


def _book() -> Path:
    return system.cache_dir() / "scheduled.json"


def _scheduled() -> dict[str, str]:
    try:
        return dict(json.loads(system.read(_book())))
    except (OSError, ValueError, TypeError):
        return {}


def project(key: str) -> Path:
    """Which project a scheduled start is for."""
    path = Path(_scheduled().get(key, ""))
    if not path.is_absolute() or not (path / ".git").exists():
        raise ScheduleError("that project isn't there any more")
    return path


def _write_book(key: str, root: Path | None) -> None:
    d = _scheduled()
    d.pop(key, None)
    if root:
        d[key] = str(root)
    _book().parent.mkdir(parents=True, exist_ok=True)
    system.write(_book(), json.dumps(d))


def schedule(root: Path, every: str, at: str = "03:17", day: str = "Monday") -> str:
    """Have the system start it, every "day" or "week". Returns what was set up, in words."""
    m = re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)", at)
    if every not in ("day", "week") or not m or day not in DAYS:
        raise ScheduleError("say every day or week, a time like 03:30, and a weekday")
    hour, minute, key = int(m[1]), int(m[2]), _key(root)
    _write_book(key, root)
    argv = [sys.executable, "-P", "-m", "agentos", "maintain", "--scheduled", key]
    try:
        _install(key, argv, every, hour, minute, day, root.name)
    except (OSError, subprocess.SubprocessError) as e:
        _write_book(key, None)
        raise ScheduleError(f"your system wouldn't schedule it: {e}") from None
    except ScheduleError:
        _write_book(key, None)
        raise
    config.change(root, maintenance={"every": every, "at": f"{hour:02}:{minute:02}", "day": day})
    return says(root)


def says(root: Path) -> str:
    m = config.settings(root).get("maintenance")
    if not m:
        return ""
    return f"every {'day' if m['every'] == 'day' else m['day']} at {m['at']}, if this computer is on"


def unschedule(root: Path) -> bool:
    had = bool(config.settings(root).get("maintenance"))
    key = _key(root)
    try:
        _uninstall(key)
    except (OSError, subprocess.SubprocessError) as e:
        raise ScheduleError(f"your system wouldn't take it off: {e}") from None
    _write_book(key, None)
    if had:
        config.change(root, maintenance=None)
    return had


def _run(*argv: str, data: str | None = None) -> str:
    p = subprocess.run(argv, input=data, capture_output=True, encoding="utf-8", errors="replace", timeout=60, **({} if data is not None else {"stdin": subprocess.DEVNULL}))
    if p.returncode:
        raise ScheduleError(f"your system wouldn't schedule it: {(p.stderr or p.stdout).strip()[-400:]}")
    return p.stdout


def _agent(key: str) -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"io.github.radinkhalaj.agentos.{key}.plist"


def _units() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "systemd" / "user"


def log() -> Path:
    """What the last scheduled ones printed, on macOS. systemd keeps that itself."""
    return system.cache_dir() / "maintenance.log"


def _has_systemd() -> bool:
    return bool(shutil.which("systemctl")) and subprocess.run(["systemctl", "--user", "show-environment"], capture_output=True, timeout=20).returncode == 0


def _quoted(argv: list[str]) -> str:
    return " ".join('"' + a.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%") + '"' for a in argv)


def _crontab() -> list[str]:
    p = subprocess.run(["crontab", "-l"], capture_output=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, timeout=20)
    return p.stdout.splitlines() if p.returncode == 0 else []


def _install(key: str, argv: list[str], every: str, hour: int, minute: int, day: str, name: str) -> None:
    if system.WINDOWS:
        # Through pythonw, which has no window. If the computer was off at that time, it is made up for later.
        script = ("$when = @{At = $env:A_AT}; if ($env:A_EVERY -eq 'day') { $when.Daily = $true } else { $when.Weekly = $true; $when.DaysOfWeek = $env:A_DAY }; "
                  "$a = New-ScheduledTaskAction -Execute $env:A_EXE -Argument $env:A_ARGS; "
                  "$s = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Hours 24); "
                  "Register-ScheduledTask -TaskPath '\\AgentOS\\' -TaskName $env:A_KEY -Action $a -Trigger (New-ScheduledTaskTrigger @when) -Settings $s -Description $env:A_NAME -Force | Out-Null")
        _powershell(script, A_AT=f"{hour:02}:{minute:02}", A_EVERY=every, A_DAY=day, A_EXE=str(Path(sys.executable).with_name("pythonw.exe")), A_ARGS=" ".join(argv[1:]), A_KEY=key,
                    A_NAME=f"AgentOS maintenance of {name}")
    elif sys.platform == "darwin":
        path = _agent(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        when = {"Hour": hour, "Minute": minute, **({} if every == "day" else {"Weekday": (DAYS.index(day) + 1) % 7})}
        with path.open("wb") as f:
            plistlib.dump({"Label": path.stem, "ProgramArguments": argv, "StartCalendarInterval": when, "ProcessType": "Background",
                            "StandardOutPath": str(log()), "StandardErrorPath": str(log())}, f)
        subprocess.run(["launchctl", "bootout", f"gui/{os.getuid()}/{path.stem}"], capture_output=True, timeout=30)
        _run("launchctl", "bootstrap", f"gui/{os.getuid()}", str(path))
    elif _has_systemd():
        home, unit = _units(), f"agentos-{key}"
        home.mkdir(parents=True, exist_ok=True)
        system.write(home / f"{unit}.service", f"[Unit]\nDescription=AgentOS maintenance\n\n[Service]\nType=oneshot\nExecStart={_quoted(argv)}\n")
        system.write(home / f"{unit}.timer", f"[Unit]\nDescription=AgentOS maintenance\n\n[Timer]\nOnCalendar={'' if every == 'day' else day[:3] + ' '}*-*-* {hour:02}:{minute:02}:00\nPersistent=true\n\n[Install]\nWantedBy=timers.target\n")
        _run("systemctl", "--user", "daemon-reload")
        _run("systemctl", "--user", "enable", "--now", f"{unit}.timer")
    elif shutil.which("crontab"):
        import shlex
        on = "*" if every == "day" else str((DAYS.index(day) + 1) % 7)
        line = f"{minute} {hour} * * {on} {shlex.join(argv)} >/dev/null 2>&1 # agentos {key}".replace("%", "\\%")
        _run("crontab", "-", data="\n".join([*(x for x in _crontab() if not x.endswith(f"# agentos {key}")), line]) + "\n")
    else:
        raise ScheduleError("this system has neither systemd nor cron, so nothing can start it. Run `agentos maintain` yourself instead")


def _uninstall(key: str) -> None:
    if system.WINDOWS:
        _powershell("Get-ScheduledTask -TaskPath '\\AgentOS\\' -TaskName $env:A_KEY -ErrorAction SilentlyContinue | Unregister-ScheduledTask -Confirm:$false", A_KEY=key)
    elif sys.platform == "darwin":
        path = _agent(key)
        subprocess.run(["launchctl", "bootout", f"gui/{os.getuid()}/{path.stem}"], capture_output=True, timeout=30)
        path.unlink(missing_ok=True)
    else:
        unit = f"agentos-{key}"
        if (_units() / f"{unit}.timer").exists():
            subprocess.run(["systemctl", "--user", "disable", "--now", f"{unit}.timer"], capture_output=True, timeout=30)
            for kind in ("timer", "service"):
                (_units() / f"{unit}.{kind}").unlink(missing_ok=True)
        if shutil.which("crontab") and any(x.endswith(f"# agentos {key}") for x in _crontab()):
            _run("crontab", "-", data="\n".join(x for x in _crontab() if not x.endswith(f"# agentos {key}")) + "\n")


def _powershell(script: str, **env: str) -> str:
    p = subprocess.run(["powershell", "-NoProfile", "-Command", "[Console]::OutputEncoding = [Text.Encoding]::UTF8; $ErrorActionPreference = 'Stop'; " + script + "; exit 0"],  # finding nothing isn't a failure
                       env={**os.environ, **env}, capture_output=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=120)
    if p.returncode:
        raise ScheduleError(f"Windows said no: {p.stderr.strip()[-400:]}")
    return p.stdout.strip()


def tell(title: str, text: str) -> None:
    """A notification from the system itself, because no window may be open. If it can't be shown, that's no reason to stop."""
    title, text = title[:80], " ".join(text.split())[:240]
    try:
        if system.WINDOWS:
            _powershell("[void][Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime]; "
                        "$x = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent(1); $t = $x.GetElementsByTagName('text'); "
                        "[void]$t.Item(0).AppendChild($x.CreateTextNode($env:A_TITLE)); [void]$t.Item(1).AppendChild($x.CreateTextNode($env:A_TEXT)); "
                        "$id = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe'; "
                        "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($id).Show([Windows.UI.Notifications.ToastNotification]::new($x))", A_TITLE=title, A_TEXT=text)
        elif sys.platform == "darwin":
            subprocess.run(["osascript", "-e", "on run a\ndisplay notification (item 2 of a) with title (item 1 of a)\nend run", title, text], capture_output=True, timeout=20)
        elif shutil.which("notify-send"):
            subprocess.run(["notify-send", "--app-name=AgentOS", title, text], capture_output=True, timeout=20)
    except (OSError, subprocess.SubprocessError, ScheduleError):
        pass
