"""Open a real Cloudflare tunnel over TCP and load the page through it, then share again and see that the address is another one.
Needs cloudflared and an open network."""
import json
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from agentos.server import Dashboard  # noqa: E402

dash = Dashboard(SimpleNamespace(events=[], snapshot='{"id": ""}'), 0)
real, ran = dash.share._try_tunnel, []


def no_udp(exe, port, *options):
    """As if the first attempt had met a network that blocks UDP."""
    ran.append(options)
    return real(exe, port, *options) if options else ("", "blocked", True)


def dig(*args):
    return subprocess.run(["dig", "+short", "+time=5", "+tries=1", *args], capture_output=True, text=True, timeout=20).stdout.split()


def ask_cloudflare(host):
    """The name's IPv4 address. Whoever is asked too early remembers for minutes that there is none, 1.1.1.1 too.
    Only the servers that are in charge of the name don't, so they are asked if this machine can."""
    if shutil.which("dig") and (servers := dig("NS", "trycloudflare.com")):
        return next((a for a in dig("A", host, "@" + servers[0]) if a[0].isdigit()), "")
    url = f"https://1.1.1.1/dns-query?name={host}&type=A"
    d = json.load(urllib.request.urlopen(urllib.request.Request(url, headers={"Accept": "application/dns-json", "User-Agent": "agentos"}), timeout=10))
    return next((a["data"] for a in d.get("Answer", []) if a["type"] == 1), "")


def facts(host):
    """What tells a name that isn't there from a tunnel that isn't."""
    for where in ([], ["@1.1.1.1"], ["@8.8.8.8"], *([f"@{s}"] for s in dig("NS", "trycloudflare.com")[:2])):
        print("$ dig", host, *where, "\n" + subprocess.run(["dig", "+noall", "+comments", "+answer", "+authority", "+time=5", "+tries=1", host, *where], capture_output=True, text=True).stdout.strip())
    usual = socket.getaddrinfo
    try:  # every name there leads to the same machines, so the page can be had without one
        with mock.patch("socket.getaddrinfo", lambda h, *a, **k: usual("trycloudflare.com" if h == host else h, *a, **k)):
            r = urllib.request.urlopen(urllib.request.Request(f"https://{host}/", headers={"User-Agent": "agentos"}), timeout=10)
        print("without asking for the name:", r.status, b"AgentOS" in r.read())
    except (urllib.error.URLError, OSError) as e:
        print("without asking for the name:", e)
    print("cloudflared", subprocess.run(["cloudflared", "--version"], capture_output=True, text=True).stdout.strip())
    print("AgentOS's cloudflared is", "running" if dash.share.tunnel and dash.share.tunnel.poll() is None else "NOT running", dash.share.state["mode"], dash.share.state["error"])


def alone(*options):
    """The same with nothing of AgentOS in it: cloudflared by itself, in front of Python's own web server."""
    site = subprocess.Popen([sys.executable, "-m", "http.server", "8123", "--bind", "127.0.0.1"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    with tempfile.TemporaryFile("w+") as log:
        p = subprocess.Popen(["cloudflared", "tunnel", "--no-autoupdate", *options, "--url", "http://127.0.0.1:8123"], stdin=subprocess.DEVNULL, stdout=log, stderr=log)
        try:
            for _ in range(30):
                time.sleep(2)
                log.seek(0)
                said = log.read()
                if (m := re.search(r"https://([a-z0-9-]+\.trycloudflare\.com)", said)) and "Registered tunnel connection" in said and ask_cloudflare(m[1]):
                    print("cloudflared without AgentOS", *options, "gets a name that works:", m[1])
                    return
            print("cloudflared without AgentOS", *options, "gets no name that works either. It says:\n" + said)
        finally:
            p.kill()
            site.kill()
            p.wait()
            site.wait()


def load(address):
    """The page behind a new address, or nothing if it can't be reached within a minute and a half."""
    host, usual, why, start = address.split("/")[2], socket.getaddrinfo, "its name has no address", time.time()
    while time.time() < start + 90:
        try:
            if ip := ask_cloudflare(host):
                with mock.patch("socket.getaddrinfo", lambda h, *a, **k: usual(ip if h == host else h, *a, **k)):
                    page = urllib.request.urlopen(urllib.request.Request(address, headers={"User-Agent": "agentos"}), timeout=10).read()
                print(f"reached after {time.time() - start:.0f} s")
                return page
        except (urllib.error.URLError, OSError, subprocess.TimeoutExpired) as e:
            why = e
        time.sleep(2)
    print(f"the tunnel is up but the page can't be reached: {why}")
    facts(host)


try:
    for _ in range(3):  # Cloudflare promises nothing for these free tunnels, so one that leads nowhere may happen
        ran.clear()
        with mock.patch.object(dash.share, "_try_tunnel", no_udp):
            got = dash.share.start("internet")
        assert got["mode"] == "internet" and ran == [(), ("--protocol", "http2")], (got, ran)
        address = got["team"].split("/#")[0]
        if page := load(address):
            break
        dash.share.stop()
    else:
        alone("--protocol", "http2")
        alone()
        raise SystemExit("none of three tunnels led to the page")
    assert b"AgentOS" in page
    print("a tunnel over TCP works")
    dash.share.stop()
    with mock.patch.object(dash.share, "_try_tunnel", no_udp):
        got = dash.share.start("internet")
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
