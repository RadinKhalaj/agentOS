"""Shuts a program off from the rest of the computer, so that nobody can look up the answers or get in someone else's way.

It sees one folder as /mnt, has processes, ports and a /tmp of its own, can't change the system, and reaches nobody but the service its model
runs at. The home folder is the real one, because the login to that service is in there, but the user's settings and earlier conversations are covered up.
This only works on Linux, as root.
"""
from __future__ import annotations

import asyncio
import base64
import contextlib
import os
import re
import socket
import struct
import subprocess
import sys
import threading
import urllib.parse
import urllib.request
from pathlib import Path

SEEN = Path("/mnt")
PORT = 47113  # inside, where the only way out begins
SERVICES = {"claude": ("anthropic.com", "claude.ai", "claude.com"), "codex": ("openai.com", "chatgpt.com"), "grok": ("x.ai", "grok.com"),
            "gemini": ("googleapis.com", "google.com"), "agy": ("googleapis.com", "google.com")}
LOGS = ("datadoghq.com", "sentry.io", "statsig.com", "statsigapi.net")  # where the CLIs report to about themselves, which says nothing about who works with them
OWN = ["setpriv", "--pdeathsig", "KILL", "unshare", "--mount", "--pid", "--net", "--fork", "--kill-child", "--mount-proc"]  # if we're gone, it's over in there too
COVER = """set -e
mount --bind "$1" /mnt; shift
for d in /etc /usr /opt; do mount --rbind $d $d; mount -o remount,ro,bind $d; done
mount --bind /mnt/records "$1"; shift
while [ "$1" != -- ]; do
    if [ -d "$1" ]; then mount -t tmpfs none "$1"
    elif [ -f "$1" ]; then case "$1" in *.json) mount --bind /mnt/nothing.json "$1";; *) mount --bind /mnt/nothing "$1";; esac; fi
    shift
done; shift
cd /mnt/project
exec "$@"
"""
PERSONAL = {".claude": ("settings.json", "settings.local.json", "CLAUDE.md", "history.jsonl", "skills", "plugins", "agents", "commands", "hooks", "rules", "output-styles", "file-history", "todos", "tasks", "plans", "memory"),
            ".codex": ("config.toml", "AGENTS.md", "skills", "sessions", "history.jsonl"), ".gemini": ("settings.json", "GEMINI.md", "tmp")}


def config(cli: str) -> Path:
    """Where a CLI keeps its things."""
    return Path(cli == ".claude" and os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / cli)


def records() -> Path:
    """Where Claude Code writes down every conversation."""
    return config(".claude") / "projects"


def possible() -> bool:
    if sys.platform != "linux" or not SEEN.is_dir():
        return False
    try:
        return subprocess.run([*OWN, "sh", "-c", "mount -t tmpfs none /mnt"], capture_output=True, timeout=20).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


async def pour(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    with contextlib.suppress(OSError):
        while data := await reader.read(1 << 16):
            writer.write(data)
            await writer.drain()
    with contextlib.suppress(OSError, RuntimeError):
        writer.write_eof()


async def join(a, b) -> None:
    """Connects two connections until both sides are done."""
    try:
        await asyncio.gather(pour(a[0], b[1]), pour(b[0], a[1]))
    finally:
        for _, writer in (a, b):
            writer.close()


class Cell:
    def __init__(self, base: Path, hide, cli: str):
        self.base, self.hosts = base, SERVICES.get(cli, ())
        self.hide = [str(p) for p in (*hide, *(config(folder) / x for folder, things in PERSONAL.items() for x in things))]
        records().mkdir(parents=True, exist_ok=True)
        (base / "records").mkdir()
        (base / "nothing").write_text("")
        (base / "nothing.json").write_text("{}")
        self.refused: set[str] = set()  # who else someone wanted to reach
        self.proxy = urllib.parse.urlsplit(os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy") or "")
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, daemon=True).start()
        self.server = asyncio.run_coroutine_threadsafe(asyncio.start_unix_server(self.door, str(base / "way-out")), self.loop).result(10)

    def argv(self, argv: list[str]) -> list[str]:
        python = SEEN / "tools" / "python" / "bin" / "python"
        return [*OWN, "sh", "-c", COVER, "sh", str(self.base), str(records()), *self.hide, "/tmp", "--", str(python), "-I", str(SEEN / "tools" / "cell.py"), *argv]

    @staticmethod
    def env() -> dict[str, str]:
        way = f"http://127.0.0.1:{PORT}"
        return {**{k: way for name in ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY") for k in (name, name.lower())}, **dict.fromkeys(("NO_PROXY", "no_proxy"), "localhost,127.0.0.1,::1")}

    async def door(self, reader, writer) -> None:
        """Someone inside wants to reach something."""
        try:
            head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 60)
            m = re.match(rb"CONNECT ([\w.-]+):(\d+) ", head)
            host = m[1].decode().lower() if m else (re.search(rb"(?i)\r\nhost: *([\w.-]+)", head) or [b"", b"?"])[1].decode()
            among = lambda hosts: any(host == h or host.endswith(f".{h}") for h in hosts)
            if not m or not among(self.hosts):
                if not among(LOGS):
                    self.refused.add(host)
                writer.write(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
                await writer.drain()
                writer.close()
                return
            if self.proxy.hostname and not urllib.request.proxy_bypass(host):  # like any program here would go there
                out = await asyncio.open_connection(self.proxy.hostname, self.proxy.port or 80)
                if self.proxy.username:
                    login = f"{urllib.parse.unquote(self.proxy.username)}:{urllib.parse.unquote(self.proxy.password or '')}"
                    head = head[:-2] + b"Proxy-Authorization: Basic " + base64.b64encode(login.encode()) + b"\r\n\r\n"
                out[1].write(head)
            else:
                out = await asyncio.open_connection(host, int(m[2]))
                writer.write(b"HTTP/1.1 200 OK\r\n\r\n")
        except (OSError, asyncio.TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            writer.close()
            return
        await join((reader, writer), out)

    def close(self) -> None:
        self.loop.call_soon_threadsafe(self.server.close)
        self.loop.call_soon_threadsafe(self.loop.stop)


def inside(argv: list[str]) -> None:
    """Opens the way out, starts the program, and ends with it. This is the first process there is, so it also has to look after what others leave behind."""
    import fcntl
    with socket.socket() as s:
        fcntl.ioctl(s, 0x8914, struct.pack("16sH22x", b"lo", 1))  # localhost is off in a new network

    async def out(reader, writer):
        try:
            way = await asyncio.open_unix_connection(str(SEEN / "way-out"))
        except OSError:
            writer.close()
            return
        await join((reader, writer), way)

    loop = asyncio.new_event_loop()
    threading.Thread(target=loop.run_forever, daemon=True).start()
    asyncio.run_coroutine_threadsafe(asyncio.start_server(out, "127.0.0.1", PORT), loop).result(10)
    child = subprocess.Popen(argv).pid
    while True:
        pid, status = os.wait()
        if pid == child:
            sys.stdout.flush()
            os._exit(os.waitstatus_to_exitcode(status) & 255)


if __name__ == "__main__":
    inside(sys.argv[1:])
