"""Use the iPhone app like a person would, in a simulator: python tests/real_iphone.py [folder for screenshots]. Needs a Mac with Xcode.

Runs the session and a stand-in for a model's API here, and phone/ios/UITests does the tapping.
"""

import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from agentos.orchestrator import Store, new_state  # noqa: E402
from agentos.server import Dashboard  # noqa: E402

shots = Path(sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp()).resolve()
shots.mkdir(parents=True, exist_ok=True)
auth = []


class Api(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        auth.append(self.headers["Authorization"])
        body = json.dumps({"data": [{"id": "some-model"}]}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


phones = json.loads(subprocess.run(["xcrun", "simctl", "list", "devices", "available", "-j"], capture_output=True, check=True).stdout)["devices"]
phone = next(d["udid"] for system in sorted(phones, reverse=True) if "iOS" in system for d in phones[system] if "iPhone" in d["name"])
api = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Api)
threading.Thread(target=api.serve_forever, daemon=True).start()
with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
    store = Store(Path(tmp) / "run", new_state(Path(tmp), "A demo", None))
    offered, names = [], []

    def heard(*a):
        if "bye" in str(a):
            offered.append({n: sorted(h.agents) for n, h in dash.helpers.all.items()})
            names.extend(p.name for p in dash.share.guests.values())
            threading.Timer(1, lambda: [dash.share.remove(g) for g in list(dash.share.guests)]).start()

    dash = Dashboard(store, 0, heard, host="Ana")
    dash.share.start("wifi")
    done = subprocess.run(["xcodebuild", "test", "-quiet", "-project", ROOT / "phone/ios/AgentOS.xcodeproj", "-scheme", "AgentOS", "-destination", f"id={phone}"],
                          env=os.environ | {"TEST_RUNNER_LINK": dash.share.state["team"], "TEST_RUNNER_SERVICE": f"http://localhost:{api.server_port}", "TEST_RUNNER_SHOTS": str(shots)})
    dash.close()
if done.returncode:
    sys.exit("FAILED")
assert names == ["Bo"], names
assert offered == [{"Bo": ["some-model"]}], offered
assert set(auth) == {"Bearer sk-good"}, auth
print("everything worked")
