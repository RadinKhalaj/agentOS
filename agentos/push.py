"""Notifications on teammates' phones, while the app there is closed.

The phone's browser gives us an address at its maker's push service. A message to it wakes the app, which then asks us what
there is to say, so the service in between learns nothing about the project. We sign with a key made for this session
(VAPID, RFC 8292). That is one ECDSA signature on P-256, which Python's standard library doesn't have, so it is here.
"""
from __future__ import annotations

import base64
import hashlib
import json
import secrets
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import urlparse

# The push services of Chrome, Safari, Firefox and Edge. A teammate names the address, so it can't be just any.
SERVICES = ("fcm.googleapis.com", "web.push.apple.com", "push.services.mozilla.com", "notify.windows.com")
EVERY = 3  # seconds between looks at the session

P = 2**256 - 2**224 + 2**192 + 2**96 - 1
N = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551
G = (0x6B17D1F2E12C4247F8BCE6E563A440F277037D812DEB33A0F4A13945D898C296, 0x4FE342E2FE1A7F9B8EE7EB4A7C0F9E162BCE33576B315ECECBB6406837BF51F5)


def _add(a, b):
    if a is None or b is None:
        return a or b
    (x1, y1), (x2, y2) = a, b
    if x1 == x2 and (y1 + y2) % P == 0:
        return None
    s = (3 * x1 * x1 - 3) * pow(2 * y1, -1, P) if a == b else (y2 - y1) * pow(x2 - x1, -1, P)
    x = (s * s - x1 - x2) % P
    return x, (s * (x1 - x) - y1) % P


def _times(k: int):
    out, p = None, G
    while k:
        if k & 1:
            out = _add(out, p)
        p, k = _add(p, p), k >> 1
    return out


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


class Key:
    def __init__(self):
        self.secret = secrets.randbelow(N - 1) + 1
        x, y = _times(self.secret)
        self.public = b64(b"\4" + x.to_bytes(32, "big") + y.to_bytes(32, "big"))

    def sign(self, message: bytes) -> bytes:
        z = int.from_bytes(hashlib.sha256(message).digest(), "big")
        while True:
            k = secrets.randbelow(N - 1) + 1
            r = _times(k)[0] % N
            s = pow(k, -1, N) * (z + r * self.secret) % N
            if r and s:
                return r.to_bytes(32, "big") + s.to_bytes(32, "big")

    def token(self, service: str, us: str) -> str:
        part = lambda d: b64(json.dumps(d, separators=(",", ":")).encode())
        said = part({"typ": "JWT", "alg": "ES256"}) + "." + part({"aud": service, "exp": int(time.time()) + 6 * 3600, "sub": us})
        return said + "." + b64(self.sign(said.encode()))


def allowed(address: str) -> bool:
    u = urlparse(address)
    try:
        return u.scheme == "https" and u.port in (None, 443) and not u.username and any(u.hostname == s or (u.hostname or "").endswith("." + s) for s in SERVICES)
    except ValueError:
        return False


def news(was: dict, now: dict) -> tuple[str, str] | None:
    """What someone who isn't looking wants to know, from two looks at a run."""
    if was["id"] != now["id"]:
        return None
    if new := [a for a in now.get("asks", []) if a not in was.get("asks", [])]:
        return "A merge needs your OK", f"Two agents changed the same lines of {', '.join(new[0]['files'])}. See how it was resolved."
    if now["status"] != was["status"]:
        if now["status"] == "approval":
            return "The plan is ready", "Look at it and approve it, or ask for changes."
        if now["status"] == "done":
            return "The project is finished", now["result"]
        if now["status"] == "partial":
            return "The run is over, but not everything worked", now["result"]
    said = now["chat"]
    if len(said) > was["said"] and said and said[-1].get("who") == "orchestrator":
        return "Orchestrator", said[-1].get("text", "")
    return None


class Push:
    """`look()` gives the run as it is, `people()` those who are in."""

    def __init__(self, look, people, us: str):
        self.look, self.people, self.us = look, people, us
        self.key: Key | None = None
        self.lock = threading.Lock()
        self.over = threading.Event()
        self.watching = False

    def public(self) -> str:
        with self.lock:
            if not self.key:
                self.key = Key()
            return self.key.public

    def join(self, person, address: str) -> None:
        if address and not allowed(address):
            raise ValueError("that isn't a push service")
        self.public()
        person.push = address
        with self.lock:
            if address and not self.watching:
                self.watching = True
                threading.Thread(target=self._watch, daemon=True).start()

    def _now(self) -> dict:
        s = self.look()
        return {"id": s.get("id"), "status": s.get("status"), "result": s.get("result") or "", "chat": s.get("chat") or [], "said": len(s.get("chat") or []), "asks": s.get("asks") or []}

    def _watch(self) -> None:
        was = self._now()
        while not self.over.wait(EVERY):
            now = self._now()
            if found := news(was, now):
                for p in self.people():
                    if p.push and time.time() - p.looking > 5:
                        p.news = {"title": found[0], "text": found[1][:600]}
                        self.wake(p)
            was = now

    def wake(self, person) -> None:
        threading.Thread(target=self._send, args=(person, person.push), daemon=True).start()

    def _send(self, person, address: str) -> None:
        u = urlparse(address)
        head = {"TTL": "3600", "Urgency": "high", "User-Agent": "agentos", "Authorization": f"vapid t={self.key.token(f'{u.scheme}://{u.netloc}', self.us)}, k={self.key.public}"}
        for pause in (2, 10, 0):
            try:
                with urllib.request.urlopen(urllib.request.Request(address, data=b"", headers=head, method="POST"), timeout=20):
                    return
            except urllib.error.HTTPError as e:
                if e.code in (404, 410):  # they turned it off
                    if person.push == address:
                        person.push = ""
                    return
                if e.code < 500 and e.code != 429:
                    return
            except OSError:
                pass
            if self.over.wait(pause):
                return

    def close(self) -> None:
        self.over.set()
