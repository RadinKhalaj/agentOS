"""Let teammates into the live session from their own browsers, all at the same time.

There is one link to take part and one to only watch. Whoever opens one gets a key of their own in exchange, so the
host can see who is in, decide what each of them may do, and put someone out without disturbing the rest. On Wi-Fi the
connection is encrypted with a certificate of our own; the links carry its fingerprint. Ending the share ends all keys, and
nothing of it is used again: the next one has other links, another certificate and another port or address on the internet.

Cloudflare gives out an address at once, but at busy times it takes minutes until the rest of the world knows it. Until then
nobody can open a link, and whoever tries is told for a while longer that it doesn't exist. So we look by ourselves, and only
then say that the links work.
"""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import shutil
import socket
import ssl
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from . import system

TUNNEL_WAIT = 40  # seconds for cloudflared to give us an address
LOOK_AGAIN = 3, 8, 1  # seconds until the next look at whether others can open it yet: in the first half minute, later, and once it works
SURE = 6  # looks in a row that have to find it if one came too early: Cloudflare's machines go on saying no for up to a minute to whoever asks the same one


def lan_address() -> str:
    """This computer's address on the network it reaches others through. Nothing is sent."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))
            return s.getsockname()[0]
        except OSError:
            return ""


def ours(address: str) -> bool:
    """Whether this computer still has that address."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.bind((address, 0))
            return True
        except OSError:
            return False


def certificate(home: Path) -> tuple[Path, Path, str]:
    """(certificate, key, SHA-256 of the certificate), newly made in this folder."""
    git = shutil.which("git")
    beside = [p / sub / "openssl.exe" for p in Path(git).resolve().parents for sub in ("usr/bin", "mingw64/bin")] if git and system.WINDOWS else []
    exe = shutil.which("openssl") or next((str(p) for p in beside if p.exists()), "")
    if not exe:
        raise OSError("sharing on Wi-Fi is encrypted, and that needs openssl, which isn't installed. Install it, or share over the internet")
    cert, key, conf = home / "cert.pem", home / "key.pem", home / "openssl.cnf"
    # Under a name of its own: browsers look by name for who signed a certificate, and would find earlier ones they remember.
    system.write(conf, f"[req]\nprompt = no\ndistinguished_name = dn\nx509_extensions = ext\n[dn]\nCN = AgentOS {secrets.token_hex(4)}\n[ext]\nsubjectAltName = DNS:agentos.local\n")
    p = subprocess.run([exe, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-sha256", "-days", "365",
                        "-config", str(conf), "-keyout", str(key), "-out", str(cert)], capture_output=True, encoding="utf-8", errors="replace")
    if p.returncode:
        raise OSError(f"openssl couldn't make a certificate: {p.stderr.strip()[-300:]}")
    return cert, key, hashlib.sha256(ssl.PEM_cert_to_DER_cert(system.read(cert))).hexdigest()


def opens(address: str) -> bool | None:
    """Whether an address that Cloudflare has given out leads here by now. None if that can't be found out from here.

    Its name isn't looked up for that, because the answer that there is no such name would be remembered. All these names, also
    the longer ones like a.z1.trycloudflare.com, lead to the same machines, so those are asked, and they know the way here or
    answer with an error 530."""
    host, free = urlsplit(address).hostname or "", ssl.create_default_context()
    free.check_hostname, free.verify_mode = False, ssl.CERT_NONE  # nothing secret is said, and some Macs' Python knows no certificates
    try:
        with socket.create_connection((".".join(host.split(".")[-2:]), 443), 8) as plain, free.wrap_socket(plain, server_hostname=host) as s:
            s.sendall(f"GET / HTTP/1.1\r\nHost: {host}\r\nUser-Agent: agentos\r\nConnection: close\r\n\r\n".encode())
            said = b""
            while len(said) < 12 and (more := s.recv(99)):
                said += more
        return int(said.split()[1]) != 530
    except (OSError, ValueError, IndexError):
        return None


CAN = {"chat": "talk to the orchestrator", "approve": "approve plans and merges", "team": "change the team", "lend": "use their own agents and accounts"}


@dataclass
class Person:
    id: str
    name: str
    role: str  # "team", "watch", or "machine": another computer of the host's own, which only takes work
    token: str
    can: list[str]
    looking: float = 0  # when their page was last on their screen
    push: str = ""  # where a notification reaches them. See push.py
    news: dict = field(default_factory=dict)
    kept: bool = False  # stays when sharing ends, because it came in another way


OFF = {"mode": "off", "team": "", "watch": "", "machine": "", "error": "", "fingerprint": "", "soon": 0}  # `soon`: since when we wait for the links to work


class Tunnel:
    """An address on the internet that leads to something on this computer, through Cloudflare. It needs no account."""

    tunnel = group = None
    over = False  # nobody wants it any more, so it isn't tried again either

    def _lost(self, tunnel) -> None:
        """cloudflared has ended, because we told it to or by itself. The address it had doesn't come back."""

    def _open_tunnel(self, to: int | str, *options: str) -> str:
        """`to` is a port here, or a whole address."""
        exe = shutil.which("cloudflared")
        if not exe:
            raise OSError("sharing over the internet needs cloudflared. Install it with: "
                          + ("winget install --id Cloudflare.cloudflared" if system.WINDOWS else "brew install cloudflared")
                          + ", then restart AgentOS from a new terminal")
        address, said, blocked = self._try_tunnel(exe, to, *options)
        if blocked and not self.over:  # cloudflared would go over to TCP by itself, but only after minutes
            self._end_tunnel()
            address, said, blocked = self._try_tunnel(exe, to, *options, "--protocol", "http2")
        if not address:
            why = " ".join(said)
            raise OSError("cloudflared couldn't open a tunnel. " + (
                "This network blocks both ways it can connect (port 7844, UDP and TCP), so use another one, like a phone hotspot, or share on the same Wi-Fi. " if blocked else
                "Too many have been asked for from this network. Wait a few minutes, or use another one, like a phone hotspot. " if re.search(r"\b429\b|error code: 1015", why) else
                "Cloudflare can't give one out right now. Try again in a few minutes. " if re.search(r"provisioning failed|status_code=", why) else
                "This network may block it: try a phone hotspot. ") + "".join(said[-1:])[:300])
        return address

    def _try_tunnel(self, exe: str, to: int | str, *options: str) -> tuple[str, list[str], bool]:
        """(address, what cloudflared said went wrong, whether that was the network not letting it through)"""
        p = self.tunnel = subprocess.Popen(
            [exe, "tunnel", "--no-autoupdate", *options, "--url", to if isinstance(to, str) else f"http://127.0.0.1:{to}"], stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, encoding="utf-8", errors="replace", **system.Group.SPAWN)
        self.group = system.Group(p.pid)
        if self.over:  # since just now
            self._end_tunnel()
        found, said, up, blocked, ready = [], [], [], [], threading.Event()

        def read():  # to the end, or the pipe fills up and it stalls
            for line in p.stderr:
                if line.strip() and not re.match(r"\S+ (INF|WRN|DBG) |\d{4}/", line):  # its errors, and at the end why it has given up
                    said.append(line.strip())
                    del said[:-3]
                if not found and (m := re.search(r"https://[a-z0-9.-]+\.trycloudflare\.com", line)) and "//api." not in m[0]:
                    found.append(m[0])
                if "Registered tunnel connection" in line:  # before that, the address leads nowhere
                    up.append(True)
                    ready.set()
                elif "Failed to dial a quic connection" in line and not up:
                    blocked.append(True)
                    ready.set()
                elif "Unable to establish connection with Cloudflare edge" in line:  # the same over TCP, but it goes on trying
                    blocked.append(True)
            ready.set()
            p.wait()
            self._lost(p)
        threading.Thread(target=read, daemon=True).start()
        ready.wait(TUNNEL_WAIT)
        if up and not found:
            raise OSError("cloudflared has opened a tunnel, but AgentOS can't make out its address. Install the newest AgentOS, or share on the same Wi-Fi")
        if up:
            return found[0], [], False
        return "", said, bool(blocked)

    def _until_it_opens(self, address: str, tunnel) -> bool:
        """Wait until others can open the address. No if it's gone before that. A new one would have to wait all over again, so this one is kept."""
        began, good, blind, enough, pause = time.time(), 0, 0, 1, LOOK_AGAIN[0]
        while self.tunnel is tunnel and not self.over:
            try:
                tunnel.wait(pause)
                return False
            except subprocess.TimeoutExpired:
                there = opens(address)
            good, blind, enough = good + 1 if there else 0, blind + 1 if there is None else 0, SURE if there is False else enough
            if good == enough or blind == SURE:  # if we can't look from here, it most likely works
                return True
            pause = LOOK_AGAIN[2 if good else time.time() > began + 30]
        return False

    def _end_tunnel(self) -> None:
        if self.group:
            self.group.ask()
            try:
                self.tunnel.wait(5)
            except subprocess.TimeoutExpired:
                pass
            self.group.end()
        self.tunnel = self.group = None


class Share(Tunnel):
    def __init__(self, serve, gone=lambda person: None, out=lambda person: None, lost=print, ready=lambda state: None):
        self.serve = serve  # (host, certificate) -> a running HTTP server that lets guests in
        self.gone = gone  # called with the name of someone who may no longer lend agents
        self.out = out  # called with someone who was put out
        self.lost = lost  # called with what to say when sharing has ended by itself
        self.ready = ready  # called once others can open the links, if that wasn't so from the start
        self.lock = threading.RLock()
        self.state = dict(OFF)
        self.invites: dict[str, str] = {}  # token -> role
        self.guests: dict[str, Person] = {}
        self.base = self.pin = ""
        self.server = None

    # ---- who may do what ----

    def _token(self) -> str:
        return secrets.token_urlsafe(16) + self.pin  # so whoever has the link can tell that it's really us

    def _invite(self) -> None:
        """New links. Whoever is in already has a key of their own, and stays."""
        links = {self._token(): role for role in ("team", "watch", "machine")}
        self.invites = links
        self.state = {**self.state, **{role: f"{self.base}/#{token}" for token, role in links.items()}}

    def find(self, token: str) -> Person | None:
        return next((p for p in list(self.guests.values()) if hmac.compare_digest(token.encode(), p.token.encode())), None)

    def join(self, token: str, name: str) -> Person | None:
        """Swap a link for a key of one's own. With such a key already, that's still who you are."""
        with self.lock:
            if p := self.find(token):
                return p
            role = next((r for t, r in self.invites.items() if hmac.compare_digest(token.encode(), t.encode())), "")
            if not role or len(self.guests) >= 200:
                return None
            return self._add(name, role)

    def machine(self, name: str) -> Person:
        """One of the host's own computers, which AgentOS connects to by itself."""
        with self.lock:
            p = self._add(name, "machine")
            p.kept = True
            return p

    def _add(self, name: str, role: str) -> Person:
        with self.lock:
            name = " ".join(name.split())[:40] or "A teammate"
            taken, n, unique = {p.name for p in self.guests.values()}, 1, name
            while unique in taken:
                n += 1
                unique = f"{name} {n}"
            p = Person(secrets.token_hex(6), unique, role, self._token(), list(CAN) if role == "team" else ["lend"] if role == "machine" else [])
            self.guests[p.id] = p
            return p

    def allow(self, who: str, can) -> None:
        with self.lock:
            if (p := self.guests.get(who)) and p.role != "machine":
                p.can = [c for c in CAN if c in can]
                p.role = "team" if p.can else "watch"
                if "lend" not in p.can:
                    self.gone(p.name)

    def remove(self, who: str) -> None:
        """Someone is out: their key stops working now, and so do the links they came in with."""
        with self.lock:
            if p := self.guests.pop(who, None):
                self.gone(p.name)
                if self.state["mode"] != "off":
                    self._invite()
                self.out(p)

    # ---- opening and closing ----

    def start(self, mode: str) -> dict:
        """Open the session to others: "wifi" for the same network, "internet" through a Cloudflare tunnel."""
        with self.lock:
            self._stop()
            fingerprint = ""
            try:
                if mode == "wifi":
                    address = lan_address()
                    if not address or address.startswith("127."):
                        raise OSError("this computer isn't on a network")
                    with tempfile.TemporaryDirectory(prefix="agentos-", ignore_cleanup_errors=True) as d:  # once it's in use, the files can go
                        cert, key, fingerprint = certificate(Path(d))
                        self.server = self.serve("0.0.0.0", (cert, key))
                    self.pin = "." + fingerprint[:32]
                    base = f"https://{address}:{self.server.server_address[1]}"
                elif mode == "internet":
                    self.server = self.serve("127.0.0.1", None)
                    base = self._open_tunnel(self.server.server_address[1])
                elif mode == "off":
                    return self.state
                else:
                    raise OSError("choose wifi or internet")
            except OSError as e:
                self._stop(str(e))
                return self.state
            self.base = base
            self.state = {**OFF, "mode": mode, "fingerprint": fingerprint, "soon": time.time() if self.tunnel else 0}
            self._invite()
            if self.tunnel:
                threading.Thread(target=self._wait, args=(base, self.tunnel), daemon=True).start()
            return self.state

    def _wait(self, base: str, tunnel) -> None:
        if not self._until_it_opens(base, tunnel):
            return
        with self.lock:
            if self.tunnel is not tunnel:
                return
            state = self.state = {**self.state, "soon": 0}
        self.ready(state)

    def _stop(self, why: str = "") -> None:
        for p in self.guests.values():
            if not p.kept:
                self.gone(p.name)
        self.invites, self.guests, self.pin = {}, {i: p for i, p in self.guests.items() if p.kept}, ""
        self.state = {**OFF, "error": why}
        self._end_tunnel()
        if self.server:
            self.server.shutdown()
            self.server.server_close()
        self.server = None

    def stop(self) -> None:
        with self.lock:
            self._stop()

    def _lost(self, tunnel) -> None:
        with self.lock:
            if self.tunnel is not tunnel:  # we ended it
                return
            self._stop(why := "Sharing has ended by itself: the connection to Cloudflare is gone, and so are its links. Share again for new ones.")
        self.lost(why)

    def moved(self) -> str:
        """The links for the same Wi-Fi have this computer's address in them. On another network it gets another one."""
        if self.state["mode"] != "wifi" or ours(self.base.split("/")[2].rsplit(":", 1)[0]) or lan_address()[:4] in ("", "127."):
            return ""
        return "This computer is on another network now, so these links lead nowhere. Stop sharing, then share again for new ones."


class People:
    """Who has the session open right now."""

    def __init__(self):
        self.seen: dict[tuple[str, str], float] = {}

    def saw(self, name: str, role: str) -> None:
        self.seen[name, role] = time.time()

    def here(self) -> list[dict]:
        now = time.time()
        return [{"name": n, "role": r} for (n, r), t in sorted(self.seen.copy().items()) if now - t < 6]
