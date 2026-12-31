"""Share over a real Cloudflare tunnel, over TCP as on a network that blocks UDP, and load the page the way a teammate would once
AgentOS says that the links work. Then share again and see that the address is another one. Needs cloudflared and an open network."""
import re
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from agentos import share  # noqa: E402
from agentos.server import Dashboard  # noqa: E402

PATIENCE = 25 * 60  # Cloudflare takes seconds to make a new address known, and up to 20 minutes when it's busy

dash = Dashboard(SimpleNamespace(events=[], snapshot='{"id": ""}'), 0)
real, ran, looks, ready, start = dash.share._try_tunnel, [], [], threading.Event(), time.time()
look, dash.share.ready = share.opens, lambda state: ready.set()
said, popen = [], subprocess.Popen


class Heard:
    """What cloudflared says, kept for when something goes wrong."""

    def __init__(self, pipe):
        self.pipe = pipe

    def __iter__(self):
        for line in self.pipe:
            said.append(line)
            yield line


def run(*args, **options):
    p = popen(*args, **options)
    p.stderr = Heard(p.stderr)
    return p


def shared():
    with mock.patch.object(dash.share, "_try_tunnel", no_udp), mock.patch.object(share.subprocess, "Popen", run):
        got = dash.share.start("internet")
    if got["mode"] != "internet":
        print(got["error"], "\n\ncloudflared said:\n" + "".join(said))
    return got


def no_udp(exe, port, *options):
    """As if the first attempt had met a network that blocks UDP."""
    ran.append(options)
    return real(exe, port, *options) if options else ("", ["blocked"], True)


def watched(address):
    found = look(address)
    if not looks or looks[-1] != found:
        print(f"{time.time() - start:4.0f} s  {({True: 'it opens', False: 'not known yet', None: 'cannot look'})[found]}", flush=True)
    looks.append(found)
    return found


def facts(host):
    """What tells a name that isn't there from a tunnel that isn't."""
    for where in ([], ["@1.1.1.1"], ["@8.8.8.8"]):
        print("$ dig", host, *where, "\n" + subprocess.run(["dig", "+noall", "+comments", "+answer", "+authority", "+time=5", "+tries=1", host, *where], capture_output=True, text=True).stdout.strip())
    print("cloudflared", subprocess.run(["cloudflared", "--version"], capture_output=True, text=True).stdout.strip())
    print("AgentOS's cloudflared is", "running" if dash.share.tunnel and dash.share.tunnel.poll() is None else "NOT running", dash.share.state["mode"], dash.share.state["error"])
    site = subprocess.Popen([sys.executable, "-m", "http.server", "8123", "--bind", "127.0.0.1"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    with tempfile.TemporaryFile("w+") as log:  # the same with nothing of AgentOS in it: cloudflared by itself, in front of Python's own web server
        p = subprocess.Popen(["cloudflared", "tunnel", "--no-autoupdate", "--url", "http://127.0.0.1:8123"], stdin=subprocess.DEVNULL, stdout=log, stderr=log)
        try:
            time.sleep(60)
            log.seek(0)
            says = log.read()
            m = re.search(r"https://[a-z0-9.-]+\.trycloudflare\.com", says)
            print("cloudflared without AgentOS:", m and look(m[0]), "\n" + says)
        finally:
            for x in (p, site):
                x.kill()
                x.wait()


try:
    with mock.patch.object(share, "opens", watched):
        got = shared()
        assert got["mode"] == "internet" and got["soon"] and ran == [(), ("--protocol", "http2")], (got, ran)
        address = got["team"].split("/#")[0]
        if not ready.wait(PATIENCE):
            print(f"after {PATIENCE // 60} minutes nobody can open the address")
            facts(address.split("/")[2])
            raise SystemExit(1)
    assert looks[-1] and not dash.share.state["soon"], (looks[-9:], dash.share.state)
    for tries in range(5):  # the first time that anyone here asks for its name
        try:
            page = urllib.request.urlopen(urllib.request.Request(address, headers={"User-Agent": "agentos"}), timeout=10).read()
            break
        except (urllib.error.URLError, OSError) as e:
            print(f"{time.time() - start:4.0f} s  AgentOS says that it works, but: {e}", flush=True)
            time.sleep(5)
    else:
        facts(address.split("/")[2])
        raise SystemExit("the links don't work although AgentOS says so")
    assert b"AgentOS" in page
    print(f"{time.time() - start:4.0f} s  a teammate can open the page. A tunnel over TCP works", "" if not tries else f"after {tries} errors")
    dash.share.stop()
    got = shared()
    if "429" in got["error"]:
        print("Cloudflare doesn't give this address another tunnel right now, so there is nothing to compare")
        raise SystemExit
    assert got["mode"] == "internet", got["error"]
    assert (again := got["team"].split("/#")[0]) != address, again
    print("sharing again gives another address")
    dash.share.tunnel.kill()  # as if it had ended by itself
    for _ in range(100):
        if dash.share.state["error"]:
            break
        time.sleep(0.1)
    assert dash.share.state["mode"] == "off" and "ended by itself" in dash.share.state["error"], dash.share.state["error"]
    print("when it ends, the sharing ends too")
finally:
    dash.close()
