"""Use the window like people would, on a computer and a phone at once: python tests/real_window.py chromium|webkit [folder for screenshots]

A pretended run gets shared, a teammate joins on a phone, an orchestrator asks for another agent, and nobody answers in time.
Needs Linux and Node.js with Playwright. What it does is in real_window.mjs; this is the other side.
"""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
TUNNEL = """
import asyncio, sys

async def pass_on(r, w):
    try:
        while data := await r.read(65536):
            w.write(data)
            await w.drain()
    except OSError:
        pass
    w.close()

async def came(r, w):
    there, back = await asyncio.open_connection("127.0.0.1", int(sys.argv[1]))
    await asyncio.gather(pass_on(r, back), pass_on(there, w))

async def main():
    s = await asyncio.start_server(came, "127.0.0.2", 0)
    print(s.sockets[0].getsockname()[1], flush=True)
    await s.serve_forever()

asyncio.run(main())
"""
RUN = f"TUNNEL = {TUNNEL!r}" + """
import subprocess, sys
from pathlib import Path
from agentos import cli, config, share, system

def tunnel(self, to, *options):  # not to Cloudflare, just to an address that isn't this computer's own, so that whoever uses it is a guest
    self.tunnel = subprocess.Popen([sys.executable, "-c", TUNNEL, str(to)], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, encoding="utf-8", **system.Group.SPAWN)
    self.group = system.Group(self.tunnel.pid)
    return f"http://127.0.0.2:{self.tunnel.stdout.readline().strip()}"

known = Path("known").absolute()  # the browser's side writes it once Cloudflare is to know the address
share.Tunnel._open_tunnel, share.opens, share.LOOK_AGAIN = tunnel, lambda address: known.exists(), (0.2, 0.2, 0.1)
config.DEFAULTS["orchestrator"]["answer_minutes"] = 0.75
sys.argv = ["agentos", "simulate", "--no-open"]
sys.exit(cli.main())
"""

engine, shots = sys.argv[1], Path(sys.argv[2] if len(sys.argv) > 2 else tempfile.mkdtemp()).absolute()
shots.mkdir(parents=True, exist_ok=True)
with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
    env = {**os.environ, "HOME": tmp, "USERPROFILE": tmp, "PYTHONPATH": str(HERE.parent), "PYTHONUNBUFFERED": "1", "AGENTOS_SIMULATE_PACE": "0.3"}
    run = subprocess.Popen([sys.executable, "-c", RUN], cwd=tmp, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8")
    said, url = [], ""
    for line in run.stdout:
        said.append(line)
        if found := [w for w in line.split() if w.startswith("http://127.0.0.1")]:
            url = found[0]
            break
    code = subprocess.run(["node", str(HERE / "real_window.mjs"), engine, url, str(Path(tmp) / "known"), str(shots)], timeout=300).returncode if url else 1
    run.terminate()
    if code:
        print("", "The run said:", *said, run.communicate(timeout=30)[0], sep="\n")
    sys.exit(code)
