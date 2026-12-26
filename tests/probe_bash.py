"""Temporary: does ending Git Bash while it starts make the next ones slow? python probe_bash.py none|kill|anchor|late"""
import random, subprocess, sys, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from agentos import system
mode, LIMIT = sys.argv[1], 75
sh, over, slow, kills, starts = system.shell(), threading.Event(), [], [0], []
print("shell", sh, "mode", mode, flush=True)
def start(cmd): return subprocess.Popen([*sh, cmd], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **system.Group.SPAWN)
def timed():
    t = time.monotonic(); subprocess.run([*sh, "true"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL); return time.monotonic() - t
anchor = None
if mode == "anchor":
    anchor = subprocess.Popen([*sh, "echo ready; read x"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, **system.Group.SPAWN)
    print(anchor.stdout.readline())
t0 = time.monotonic()
def killer():
    while not over.is_set():
        p = start("sleep 1 & ls >/dev/null; wait"); g = system.Group(p.pid)
        time.sleep(random.uniform(1, 2) if mode == "late" else 5 if mode == "none" else random.uniform(0, .12))
        g.end(); p.wait(); kills[0] += 1
        if random.random() < .3: time.sleep(random.uniform(0, .3))  # sometimes nobody is left
for _ in range(3): threading.Thread(target=killer, daemon=True).start()
while time.monotonic() - t0 < LIMIT:
    took = timed(); starts.append(took)
    if took > 4:
        slow.append(took); print(f"{time.monotonic()-t0:5.1f} s in, after {kills[0]} ended: a start took {took:.2f} s", flush=True)
        if len(slow) == 3: break
over.set(); time.sleep(6)
print("busy over; starts now take", [round(timed(), 2) for _ in range(3)])
ps = subprocess.run(["tasklist"], capture_output=True, text=True).stdout
print("left:", [l[:36] for l in ps.splitlines() if any(x in l.lower() for x in ("bash", "sleep.exe", "sh.exe", "ls.exe"))])
print(f"RESULT {mode}: {len(slow)} slow of {len(starts)} starts, {kills[0]} ended, usual {sorted(starts)[len(starts)//2]:.2f} s, worst {max(starts):.2f} s")
