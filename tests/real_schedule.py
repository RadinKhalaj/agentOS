"""The system's own scheduler starts maintenance, in a project where nothing is wrong: python tests/real_schedule.py. AgentOS has to be installed."""
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from agentos import health, maintain, system

tmp = Path(tempfile.mkdtemp()).resolve()
root = tmp / "a project"
root.mkdir()
git = lambda *a: subprocess.run(["git", "-c", "user.name=T", "-c", "user.email=t@example.com", *a], cwd=root, check=True)
git("init", "-q")
(root / "README.md").write_text("hi")
git("add", ".")
git("commit", "-qm", "x")
print(maintain.schedule(root, "week", "03:17", "Sunday"))
key = maintain._key(root)
try:
    if system.WINDOWS:
        print(maintain._powershell("(Get-ScheduledTask -TaskPath '\\AgentOS\\' -TaskName $env:A_KEY | Get-ScheduledTaskInfo).NextRunTime; Start-ScheduledTask -TaskPath '\\AgentOS\\' -TaskName $env:A_KEY", A_KEY=key))
    elif sys.platform == "darwin":
        subprocess.run(["launchctl", "kickstart", f"gui/{os.getuid()}/{maintain._agent(key).stem}"], check=True)
    else:
        subprocess.run(["systemctl", "--user", "start", "--no-block", f"agentos-{key}.service"], check=True)
    for _ in range(90):
        if past := health.history(root):
            break
        time.sleep(1)
    else:
        sys.exit("it never ran")
    print("it ran by itself:", [(i["title"], i["says"]) for i in past[-1]["items"]])
finally:
    maintain.unschedule(root)
if system.WINDOWS:
    assert not maintain._powershell("Get-ScheduledTask -TaskPath '\\AgentOS\\' -TaskName $env:A_KEY -ErrorAction SilentlyContinue", A_KEY=key)
maintain.tell("AgentOS", "This is a test")
print("ok")
