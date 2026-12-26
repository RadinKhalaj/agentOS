"""Use the Android app like a person would, on a connected phone or emulator: python tests/real_phone.py agentos.apk [folder for screenshots]

Joins a session running here, over the encrypted connection with its own certificate. From an emulator this computer is 10.0.2.2.
"""

import re
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from agentos.orchestrator import Store, new_state  # noqa: E402
from agentos.server import Dashboard  # noqa: E402

APP = "io.github.radinkhalaj.agentos"
apk, shots = sys.argv[1], Path(sys.argv[2] if len(sys.argv) > 2 else tempfile.mkdtemp())
shots.mkdir(parents=True, exist_ok=True)


def adb(*a, check=True) -> str:
    p = subprocess.run(["adb", *a], capture_output=True, encoding="utf-8", errors="replace")
    if check and p.returncode:
        sys.exit(f"adb {a}: {p.stderr}")
    return p.stdout


def shot(name: str) -> None:
    (shots / f"{name}.png").write_bytes(subprocess.run(["adb", "exec-out", "screencap", "-p"], capture_output=True, check=True).stdout)


def screen() -> list:
    """(text, x, y) of everything on the screen."""
    adb("shell", "uiautomator", "dump", "/sdcard/screen.xml", check=False)
    out = []
    try:
        for n in ET.fromstring(adb("exec-out", "cat", "/sdcard/screen.xml", check=False)).iter("node"):
            l, t, r, b = map(int, re.findall(r"\d+", n.get("bounds")))
            out.append((" ".join(x for x in (n.get("text"), n.get("content-desc"), n.get("hint")) if x), (l + r) // 2, (t + b) // 2, n.get("class")))
    except ET.ParseError:
        pass
    return out


def wait(what: str, ready, seconds: int = 60):
    end = time.time() + seconds
    while time.time() < end:
        if got := ready():
            print("ok:", what, flush=True)
            return got
        if APP in adb("logcat", "-d", "-b", "crash"):
            break
        time.sleep(1)
    shot("failed")
    print("\n".join(str(s) for s in screen()))
    print(adb("logcat", "-d", "-b", "crash")[-8000:])
    log = [x for x in adb("logcat", "-d", "-b", "main,system,events", check=False).splitlines() if re.search(r"agentos|chromium|webview|lowmemory|am_(kill|proc_died|crash|anr)|sandboxed", x, re.I)]
    print("\n".join(log[-150:]))
    sys.exit(f"FAILED: {what}")


def see(text: str, seconds: int = 60):
    return wait(f"it says {text!r}", lambda: next((s for s in screen() if re.search(rf"\b{re.escape(text)}", s[0], re.I)), None), seconds)


def tap(text: str) -> None:
    _, x, y, _ = see(text)
    adb("shell", "input", "tap", str(x), str(y))


def write(text: str) -> None:
    """Into the only field on the screen, once it takes text: an emulator can be slow to get there."""
    def ready():
        x, y = next((s[1:3] for s in screen() if s[3] == "android.widget.EditText"), (0, 0))
        if x:
            adb("shell", "input", "tap", str(x), str(y))
            time.sleep(1)
        return "mInputShown=true" in adb("shell", "dumpsys", "input_method")
    wait("the keyboard is up", ready)
    adb("shell", "input", "text", text)


def noted(text: str):
    wait(f"a notification says {text!r}", lambda: text in adb("shell", "dumpsys", "notification", "--noredact"))


with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
    store = Store(Path(tmp) / "run", new_state(Path(tmp), "A demo", None))
    heard = []
    dash = Dashboard(store, 0, lambda *a: heard.append(a), host="Ana")
    dash.share.start("wifi")
    link = re.sub(r"//[^:/]+", "//10.0.2.2", dash.share.state["team"])

    adb("install", "-r", "-g", apk)
    adb("shell", "am", "start", "-W", "-n", f"{APP}/.Main")
    see("Open session")
    shot("1-start")

    adb("shell", "am", "start", "-W", "-a", "android.intent.action.SEND", "-t", "text/plain", "-n", f"{APP}/.Main", "--es", "android.intent.extra.TEXT", f"'Join us: {link}'")
    see("Join the session")
    write("Bo")
    see("Bo")
    shot("2-join")
    adb("shell", "input", "keyevent", "ENTER")
    wait("Bo is in", lambda: any(p.name == "Bo" for p in dash.share.guests.values()))
    noted("Connected to Ana")
    time.sleep(3)
    shot("3-session")

    # Low on memory, Android ends the page's process. The app starts it again, as the same person.
    adb("root", check=False)
    adb("wait-for-device")
    page = lambda: adb("shell", "pgrep", "-f", "'webview.*sandboxed_proces[s]'", check=False).split()
    if "uid=0" in adb("shell", "id") and (before := wait("the page has a process", page)):
        app = adb("shell", "pidof", APP).split()
        adb("shell", "kill", "-9", *before, check=False)
        wait("the page is started again", lambda: (p := page()) and not set(p) & set(before))
        see("Use my API keys")
        assert adb("shell", "pidof", APP).split() == app, "the app was ended too"
        # It also ends the whole app when a service that the app uses is restarted. That leads back into the session.
        adb("shell", "kill", "-9", *app)
        wait("the app is started again", lambda: (p := adb("shell", "pidof", APP, check=False).split()) and p != app)
        see("Use my API keys")
        noted("Connected to Ana")
        assert [p.name for p in dash.share.guests.values()] == ["Bo"], dash.share.guests

    # Keys are entered in the app, not on the host's page. A wrong one is turned down by the real services.
    tap("Use my API keys")
    see("OpenRouter")
    adb("emu", "screenrecord", "screenshot", str(shots.resolve() / "4-services.png"), check=False)  # the app keeps it out of normal screenshots
    for service in ("OpenAI", "Google", "Anthropic"):
        tap(service)
        see("You can make a key at")
        write("sk-wrong")
        adb("shell", "input", "keyevent", "BACK")  # the keyboard
        tap("Continue")
        see("That key doesn't work")
        if service == "OpenAI":
            adb("emu", "screenrecord", "screenshot", str(shots.resolve() / "4b-key.png"), check=False)
        adb("shell", "input", "keyevent", "BACK")
        adb("shell", "input", "keyevent", "BACK")
        see("OpenRouter")
    adb("shell", "input", "keyevent", "BACK")

    # With the phone doing something else, it says when it's needed.
    adb("shell", "input", "keyevent", "HOME")
    time.sleep(7)
    store.state["status"] = "approval"
    store.save()
    noted("The plan is ready")
    store.state["chat"].append({"t": time.time(), "who": "orchestrator", "text": "Which colour?", "by": ""})
    store.save()
    noted("Which colour?")
    adb("shell", "cmd", "statusbar", "expand-notifications")
    time.sleep(2)
    shot("5-notifications")
    adb("shell", "cmd", "statusbar", "collapse")

    # Back in as the same person, from the list.
    adb("shell", "am", "force-stop", APP)
    adb("shell", "am", "start", "-W", "-n", f"{APP}/.Main")
    tap("Ana's session")
    noted("Connected to Ana")
    time.sleep(4)
    assert [p.name for p in dash.share.guests.values()] == ["Bo"], dash.share.guests
    shot("6-again")

    adb("shell", "input", "keyevent", "HOME")
    dash.share.remove(next(iter(dash.share.guests)))
    noted("You are out of the session")
    assert APP not in adb("shell", "dumpsys", "activity", "services", APP).split("ServiceRecord", 1)[-1] or "isForeground=true" not in adb("shell", "dumpsys", "activity", "services", APP)
    dash.close()
print("everything worked")
