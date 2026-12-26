"""Open a real Cloudflare tunnel over TCP and load the page through it. Needs cloudflared and an open network."""
import json
import socket
import sys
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


def ask_cloudflare(host):
    """The name's IPv4 address from Cloudflare itself. Asked too early, this machine's own DNS would remember for minutes that there is none."""
    url = f"https://1.1.1.1/dns-query?name={host}&type=A"
    d = json.load(urllib.request.urlopen(urllib.request.Request(url, headers={"Accept": "application/dns-json", "User-Agent": "agentos"}), timeout=10))
    return next((a["data"] for a in d.get("Answer", []) if a["type"] == 1), "")


try:
    with mock.patch.object(dash.share, "_try_tunnel", no_udp):
        got = dash.share.start("internet")
    assert got["mode"] == "internet" and ran == [(), ("--protocol", "http2")], (got, ran)
    address = got["team"].split("/#")[0]
    host, usual, why = address.split("/")[2], socket.getaddrinfo, "its name has no address yet"
    for _ in range(30):  # a new name takes a moment to be known everywhere
        try:
            if ip := ask_cloudflare(host):
                with mock.patch("socket.getaddrinfo", lambda h, *a, **k: usual(ip if h == host else h, *a, **k)):
                    page = urllib.request.urlopen(urllib.request.Request(address, headers={"User-Agent": "agentos"}), timeout=10).read()
                break
        except (urllib.error.URLError, OSError) as e:
            why = e
        time.sleep(2)
    else:
        raise SystemExit(f"the tunnel is up but the page can't be reached: {why}")
    assert b"AgentOS" in page
    print("a tunnel over TCP works")
finally:
    dash.close()
