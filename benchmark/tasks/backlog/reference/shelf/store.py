"""The file that all books are in, and the last changes."""
import copy
import json
import os
import time
from pathlib import Path

from .books import clean_tags

KEEP = 50


class Store:
    """`with Store() as store:` keeps everyone else from changing the list until it's done."""

    def __init__(self, path=None):
        self.path = Path(path or os.environ.get("SHELF_FILE") or Path.home() / ".shelf.json")
        self.held = None
        self.load()

    def load(self) -> None:
        text = read(self.path)
        try:
            data = json.loads(text) if text is not None else []
            data = data if isinstance(data, dict) else {"books": data}
            self.books, self.changes = data["books"], data.get("changes", [])
            used, self.next = set(), data.get("next") or max((b["id"] for b in self.books), default=0) + 1
            for b in self.books:
                b["tags"] = clean_tags(b["tags"])
                if b["id"] in used:  # version 1.4 gave some numbers twice
                    b["id"], self.next = self.next, self.next + 1
                used.add(b["id"])
        except (ValueError, KeyError, TypeError, AttributeError) as e:
            raise ValueError(f"{self.path} isn't a list of books: {e}") from None
        self.before = {b["id"]: copy.deepcopy(b) for b in self.books}

    def __enter__(self):
        self.held = (self.path.parent / f"{self.path.name}.lock").open("a+b")
        lock(self.held)
        self.load()
        return self

    def __exit__(self, *_):
        self.held.close()

    def get(self, number: int) -> dict:
        for book in self.books:
            if book["id"] == number:
                return book
        raise LookupError(f"No book with number {number}.")

    def number(self) -> int:
        self.next += 1
        return self.next - 1

    def save(self, command: str) -> None:
        now = {b["id"]: b for b in self.books}
        changed = [[i, self.before.get(i)] for i in sorted(now.keys() | self.before.keys()) if now.get(i) != self.before.get(i)]
        self.changes = [*self.changes, {"command": command, "before": changed}][-KEEP:]
        self.write()

    def undo(self) -> str:
        if not self.changes:
            raise LookupError("There is nothing to take back.")
        change, now = self.changes.pop(), {b["id"]: b for b in self.books}
        for i, book in change["before"]:
            now.pop(i, None)
            if book:
                now[i] = book
        self.books = [*now.values()]
        self.write()
        return change["command"]

    def write(self) -> None:
        self.books.sort(key=lambda b: b["id"])
        new = self.path.with_name(f"{self.path.name}.new")
        with new.open("w", encoding="utf-8") as f:
            json.dump({"version": 2, "next": self.next, "books": self.books, "changes": self.changes}, f, ensure_ascii=False, indent=1)
            f.flush()
            os.fsync(f.fileno())
        patiently(lambda: os.replace(new, self.path))


def patiently(do):
    """Windows says no while someone else has the file open."""
    for _ in range(200):
        try:
            return do()
        except PermissionError:
            time.sleep(0.01)
    return do()


def read(path: Path) -> str | None:
    return patiently(lambda: path.read_text("utf-8")) if path.exists() else None


def lock(f) -> None:
    """Waits until nobody else has it. It's free again when the file is closed, or its owner is gone."""
    if os.name == "nt":
        import msvcrt
        while True:
            try:
                f.seek(0)
                return msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                time.sleep(0.01)
    import fcntl
    fcntl.flock(f, fcntl.LOCK_EX)
