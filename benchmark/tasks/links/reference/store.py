"""The links, in a small database that the service and the command line share."""
import random
import re
import sqlite3
import string
from contextlib import contextmanager
from pathlib import Path


class Bad(Exception):
    """Something can't be done. The text is the code for it."""


def check_url(url):
    if not isinstance(url, str) or not re.fullmatch(r"https?://[^\s]+", url):
        raise Bad("bad_url")
    return url


def check_name(name):
    if not isinstance(name, str) or not re.fullmatch(r"[a-zA-Z0-9-]{3,30}", name) or name.lower() == "api":
        raise Bad("bad_name")
    return name.lower()


def check_title(title):
    if not isinstance(title, str):
        raise Bad("bad_title")
    return title


def check_uses(uses):
    if uses is not None and (type(uses) is not int or uses < 1):
        raise Bad("bad_uses")
    return uses


class Store:
    def __init__(self, folder):
        Path(folder).mkdir(parents=True, exist_ok=True)
        self.path = Path(folder) / "links.db"
        with self.open() as db:
            db.execute("CREATE TABLE IF NOT EXISTS links (name TEXT PRIMARY KEY, url TEXT, title TEXT, uses INTEGER, clicks INTEGER DEFAULT 0)")
            db.execute("CREATE TABLE IF NOT EXISTS sources (name TEXT, host TEXT, clicks INTEGER, PRIMARY KEY (name, host))")

    @contextmanager
    def open(self):
        db = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.execute("COMMIT")
        finally:
            db.close()

    def add(self, body):
        url = check_url(body.get("url"))
        name = check_name(body["name"]) if "name" in body else None
        title, uses = check_title(body.get("title", "")), check_uses(body.get("uses"))
        with self.open() as db:
            taken = {r["name"] for r in db.execute("SELECT name FROM links")}
            if name in taken:
                raise Bad("taken")
            while name is None or name in taken:
                name = "".join(random.choices(string.ascii_lowercase + string.digits, k=6))
            db.execute("INSERT INTO links (name, url, title, uses) VALUES (?, ?, ?, ?)", (name, url, title, uses))
        return self.get(name)

    def get(self, name):
        with self.open() as db:
            row = db.execute("SELECT * FROM links WHERE name = ?", (name.lower(),)).fetchone()
        if not row:
            raise Bad("not_found")
        return dict(row)

    def change(self, name, body):
        link = self.get(name)
        if "url" in body:
            check_url(body["url"])
        if "name" in body:
            raise Bad("bad_name")
        if "title" in body:
            check_title(body["title"])
        if "uses" in body:
            check_uses(body["uses"])
        new = {k: body.get(k, link[k]) for k in ("url", "title", "uses")}
        with self.open() as db:
            db.execute("UPDATE links SET url = ?, title = ?, uses = ? WHERE name = ?", (*new.values(), link["name"]))
        return self.get(name)

    def delete(self, name):
        with self.open() as db:
            if not db.execute("DELETE FROM links WHERE name = ?", (name.lower(),)).rowcount:
                raise Bad("not_found")
            db.execute("DELETE FROM sources WHERE name = ?", (name.lower(),))

    def all(self, text="", by_clicks=False):
        with self.open() as db:
            links = [dict(r) for r in db.execute("SELECT * FROM links ORDER BY name")]
        links = [x for x in links if any(text.casefold() in x[k].casefold() for k in ("name", "url", "title"))]
        return sorted(links, key=lambda x: -x["clicks"]) if by_clicks else links

    def use(self, name, host="", counts=True):
        """Where it leads. Counting and looking at the limit are one step."""
        with self.open() as db:
            row = db.execute("SELECT * FROM links WHERE name = ?", (name.lower(),)).fetchone()
            if not row:
                raise Bad("not_found")
            if row["uses"] is not None and row["clicks"] >= row["uses"]:
                raise Bad("used_up")
            if counts:
                db.execute("UPDATE links SET clicks = clicks + 1 WHERE name = ?", (row["name"],))
                db.execute("INSERT INTO sources VALUES (?, ?, 1) ON CONFLICT DO UPDATE SET clicks = clicks + 1", (row["name"], host))
        return row["url"]

    def sources(self, name):
        name = self.get(name)["name"]
        with self.open() as db:
            return [dict(r) for r in db.execute("SELECT host, clicks FROM sources WHERE name = ? ORDER BY clicks DESC, host", (name,))]
