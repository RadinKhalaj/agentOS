"""Let teammates into the live session from their own browsers, all at the same time.

They get their own address and their own keys, never the host's: one link to take part, one to only watch.
Everything still runs on the host's computer. Ending the share makes the links useless.
"""
from __future__ import annotations

import re
import secrets
import shutil
import socket
import subprocess
import threading
import time

from . import system

TUNNEL_WAIT = 40  # seconds for cloudflared to give us an address


def lan_address() -> str:
    """This computer's address on the network it reaches others through. Nothing is sent."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))
            return s.getsockname()[0]
        except OSError:
            return ""


class Share:
    def __init__(self, serve):
        self.serve = serve  # (host) -> a running HTTP server that lets guests in
        self.lock = threading.Lock()
        self.state = {"mode": "off", "team": "", "watch": "", "error": ""}
        self.tokens: dict[str, str] = {}  # token -> role
        self.server = self.tunnel = self.group = None

    def start(self, mode: str) -> dict:
        """Open the session to others: "wifi" for the same network, "internet" through a Cloudflare tunnel."""
        with self.lock:
            self._stop()
            try:
                if mode == "wifi":
                    address = lan_address()
                    if not address or address.startswith("127."):
                        raise OSError("this computer isn't on a network")
                    self.server = self.serve("0.0.0.0")
                    base = f"http://{address}:{self.server.server_address[1]}"
                elif mode == "internet":
                    self.server = self.serve("127.0.0.1")
                    base = self._open_tunnel(self.server.server_address[1])
                elif mode == "off":
                    return self.state
                else:
                    raise OSError("choose wifi or internet")
            except OSError as e:
                self._stop()
                self.state = {**self.state, "error": str(e)}
                return self.state
            team, watch = secrets.token_urlsafe(16), secrets.token_urlsafe(16)
            self.tokens = {team: "team", watch: "watch"}
            self.state = {"mode": mode, "team": f"{base}/#{team}", "watch": f"{base}/#{watch}", "error": ""}
            return self.state

    def _open_tunnel(self, port: int) -> str:
        exe = shutil.which("cloudflared")
        if not exe:
            raise OSError("sharing over the internet needs cloudflared. Install it with: "
                          + ("winget install --id Cloudflare.cloudflared" if system.WINDOWS else "brew install cloudflared")
                          + ", then restart AgentOS from a new terminal")
        p = self.tunnel = subprocess.Popen(
            [exe, "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{port}"], stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, encoding="utf-8", errors="replace", **system.Group.SPAWN)
        self.group = system.Group(p.pid)
        found, said, up, ready = [], [], [], threading.Event()

        def read():  # to the end, or the pipe fills up and it stalls
            for line in p.stderr:
                said.append(line.strip())
                del said[:-20]
                if not found and (m := re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", line)) and "//api." not in m[0]:
                    found.append(m[0])
                if "Registered tunnel connection" in line:  # before that, the address leads nowhere
                    up.append(True)
                    ready.set()
            ready.set()
        threading.Thread(target=read, daemon=True).start()
        ready.wait(TUNNEL_WAIT)
        if not (found and up):
            why = next((x for x in reversed(said) if " ERR " in x or "failed" in x), "")
            raise OSError("cloudflared couldn't open a tunnel. This network may block it: try a phone hotspot. " + why[-300:])
        return found[0]

    def _stop(self) -> None:
        self.tokens = {}
        self.state = {"mode": "off", "team": "", "watch": "", "error": ""}
        if self.group:
            self.group.ask()
            try:
                self.tunnel.wait(5)
            except subprocess.TimeoutExpired:
                pass
            self.group.end()
        if self.server:
            self.server.shutdown()
            self.server.server_close()
        self.server = self.tunnel = self.group = None

    def stop(self) -> None:
        with self.lock:
            self._stop()


class People:
    """Who has the session open right now."""

    def __init__(self):
        self.seen: dict[tuple[str, str], float] = {}

    def saw(self, name: str, role: str) -> None:
        self.seen[name, role] = time.time()

    def here(self) -> list[dict]:
        now = time.time()
        return [{"name": n, "role": r} for (n, r), t in sorted(self.seen.copy().items()) if now - t < 6]
