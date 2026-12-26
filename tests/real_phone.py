"""Use the phone app like a person would, in the browsers of Android and iPhone: python tests/real_phone.py chromium|webkit [folder for screenshots]

The app comes from its own address, like the real one, and joins a session running here with a stand-in for a model's API.
Needs Node.js with Playwright. What it does is in real_phone.mjs; this is the other side.
"""

import functools
import http.server
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
with socket.socket() as s:
    s.bind(("127.0.0.1", 0))
    PORT = s.getsockname()[1]
os.environ["AGENTOS_APP"] = f"http://localhost:{PORT}/"
sys.path.insert(0, str(HERE.parent))
from agentos import notices, push  # noqa: E402
from agentos.orchestrator import Store, new_state  # noqa: E402
from agentos.server import Dashboard  # noqa: E402

engine, shots = sys.argv[1], Path(sys.argv[2] if len(sys.argv) > 2 else tempfile.mkdtemp())
shots.mkdir(parents=True, exist_ok=True)


class Files(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


Files.extensions_map |= {".webmanifest": "application/manifest+json", ".js": "text/javascript"}
threading.Thread(target=http.server.ThreadingHTTPServer(("127.0.0.1", PORT), functools.partial(Files, directory=HERE.parent / "docs")).serve_forever, daemon=True).start()

with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
    state = new_state(Path(tmp), "A demo", None)
    store, heard = Store(Path(tmp) / "run", state), []
    dash = Dashboard(store, 0, lambda *a: heard.append(a), host="Ana", again=Path(tmp) / "live.json")
    dash.share._open_tunnel = lambda port: f"http://127.0.0.1:{port}"  # no tunnel from here
    dash.share.start("internet")
    push.EVERY = 0.3
    push.Push.wake = lambda self, person: heard.append(("woken", person.name, person.news.get("title", "")))
    p = subprocess.Popen(["node", str(HERE / "real_phone.mjs"), engine, os.environ["AGENTOS_APP"], dash.share.state["team"], str(shots)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, encoding="utf-8")

    def until(ready):
        end = time.time() + 20
        while not (got := ready()) and time.time() < end:
            time.sleep(0.05)
        return got

    guest = lambda: next(iter(dash.share.guests.values()), None)
    asks = {  # what the browser's side wants to know or have done
        "joined": lambda: until(lambda: guest() and guest().name),
        "lends": lambda: until(lambda: dash.helpers.summary().get("Bo")),
        "lends nothing": lambda: until(lambda: not dash.helpers.summary()),
        "heard": lambda: until(lambda: heard.pop() if heard else None),
        "file": lambda: [[p.name, p.read_text()] for p in (Path(tmp) / "files").iterdir()],
        "guests": lambda: len(dash.share.guests),
        "address": lambda: until(lambda: guest().push),
        "no address": lambda: until(lambda: not guest().push),
        "plan": lambda: (heard.clear(), state.update(status="approval"), store.save(), store.event("plan", "A plan", tell=notices.about("plan", "", state)), until(lambda: heard.pop() if heard else None))[-1],
        "remove": lambda: dash.share.remove(guest().id),
    }
    for line in p.stdout:
        if line.startswith("ASK "):
            print(json.dumps(asks[line[4:].strip()]()), file=p.stdin, flush=True)
        else:
            print(line, end="", flush=True)
    dash.close()
    sys.exit(p.wait())
