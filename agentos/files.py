"""Files people attach to what they tell the orchestrator: a brief, a mockup, a logo, some data.

They are kept in the project's .agentos/files/, which git ignores, and every checkout an agent works in gets a copy at the
same place. So all agents can open them, and nothing gets into the project unless an agent puts it there on purpose.
"""
from __future__ import annotations

import os
import re
import secrets
import shutil
import unicodedata
from pathlib import Path

PLACE = ".agentos/files"
ONE, ALL = 25_000_000, 500_000_000  # bytes: one file, and everything that is kept
MANY = 20  # files with one message
LENT = 30_000_000  # bytes of them that travel to a teammate's computer
HEAD = "Attached files. Open them. Git ignores their folder, so copy what the project needs to where it belongs:"
_TAIL = re.compile(rf"\s*{re.escape(HEAD)}\n((?:- {re.escape(PLACE)}/[^\n/]+(?:\n|\Z))+)\s*\Z")


class Refused(Exception):
    """The message says why, for whoever sent the file."""


def clean(name: str) -> str:
    """A name that is safe on every system, and still says what it is."""
    name = unicodedata.normalize("NFC", name).replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join("_" if c in '<>:"|?*`' or unicodedata.category(c)[0] == "C" else c for c in name)
    name = " ".join(name.split()).strip(". ") or "file"
    stem, dot, ext = name.rpartition(".")
    if not dot or len(ext) > 12:
        stem, ext = name, ""
    stem = stem[:80].strip(". ") or "file"
    if re.fullmatch(r"(?i)con|prn|aux|nul|com\d|lpt\d", stem.split(".")[0]):  # Windows keeps these for itself
        stem = "_" + stem
    return stem + ("." + ext if ext else "")


def save(place: Path, name: str, stream, size: int) -> str:
    """Keep `size` bytes of `stream`. Never replaces another file. Returns the name it got."""
    if size <= 0:
        raise Refused("That file is empty.")
    if size > ONE:
        raise Refused(f"That file is too big. The limit is {ONE // 1_000_000} MB.")
    place.mkdir(parents=True, exist_ok=True)
    if size + sum(p.stat().st_size for p in place.iterdir() if p.is_file()) > ALL:
        raise Refused("There is no room for more files. On the computer running the session, `agentos clean` deletes old ones.")
    part = place / f".{secrets.token_hex(8)}.part"
    try:
        with part.open("xb") as f:
            left = size
            while left:
                data = stream.read(min(left, 1 << 20))
                if not data:
                    raise Refused("The file didn't arrive in full. Try again.")
                f.write(data)
                left -= len(data)
        path, n = place / clean(name), 1
        while True:
            try:
                os.close(os.open(path, os.O_CREAT | os.O_EXCL))  # the name is ours now, whoever else is sending one like it
                break
            except FileExistsError:
                n += 1
                first = place / clean(name)
                path = first.with_name(f"{first.stem}-{n}{first.suffix}")
        os.replace(part, path)
        return path.name
    finally:
        part.unlink(missing_ok=True)


def take(place: Path, source: Path) -> str:
    """Attach a file that is already on this computer."""
    with source.open("rb") as f:
        return save(place, source.name, f, source.stat().st_size)


def attach(text: str, names: list[str], alone: str = "Look at the attached files.") -> str:
    if not names:
        return text
    return f"{text or alone}\n\n{HEAD}\n" + "\n".join(f"- {PLACE}/{n}" for n in names)


def split(text: str) -> tuple[str, list[str]]:
    """What `attach` put together."""
    if not (m := _TAIL.search(text)):
        return text, []
    return text[:m.start()], [line.rsplit("/", 1)[1] for line in m[1].splitlines()]


def hand_out(root: Path, checkout: Path, names: list[str]) -> None:
    """Give a checkout its copies."""
    place = checkout / PLACE
    if not names or place.is_symlink() or place.parent.is_symlink():  # an agent could have pointed it elsewhere
        return
    place.mkdir(parents=True, exist_ok=True)
    for name in names:
        source, copy = root / PLACE / name, place / name
        if source.is_file() and not copy.exists() and not copy.is_symlink():
            part = place / f".{secrets.token_hex(8)}.part"
            shutil.copyfile(source, part)
            os.replace(part, copy)


def travelling(checkout: Path) -> list[str]:
    """Those of a checkout's files that fit in what is sent to a teammate's computer, as paths."""
    place, total, out = checkout / PLACE, 0, []
    if place.is_symlink() or place.parent.is_symlink() or not place.is_dir():
        return out
    for p in sorted(place.iterdir(), key=lambda p: p.lstat().st_size):
        if p.is_file() and not p.is_symlink() and not p.name.startswith(".") and (total := total + p.stat().st_size) <= LENT:
            out.append(f"{PLACE}/{p.name}")
    return out
