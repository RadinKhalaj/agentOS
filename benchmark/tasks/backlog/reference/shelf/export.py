"""The list as a file for other programs, and back."""
import csv
import io
import re
from pathlib import Path

from . import books as b
from . import days

FIELDS = b.FIELDS


def text(book: dict, name: str) -> str:
    value = book[name]
    return " ".join(value) if name == "tags" else "" if value is None else str(value)


def to_csv(books: list[dict]) -> str:
    out = io.StringIO()
    csv.writer(out, lineterminator="\n").writerows([FIELDS, *([text(book, name) for name in FIELDS] for book in books)])
    return out.getvalue()


def to_markdown(books: list[dict]) -> str:
    rows = [("Title", "Author", "Year", "Rating"), ("---",) * 4]
    rows += [(cell(book["title"]), cell(text(book, "author")), text(book, "year"), "*" * (book["rating"] or 0)) for book in books]
    return "".join(f"| {' | '.join(row)} |\n" for row in rows)


def cell(value: str) -> str:
    return re.sub(r"\r\n|\r|\n", " ", value).replace("|", "\\|")


def write(books: list[dict], path: str) -> None:
    ways = {".csv": to_csv, ".md": to_markdown}
    if Path(path).suffix not in ways:
        raise ValueError("The file has to end with .csv or .md.")
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(ways[Path(path).suffix](books))


def read(path: str) -> list[tuple[int, dict]]:
    """The lines of a .csv with their numbers, each with what its columns say."""
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = [*csv.reader(f)]
    if not rows or "title" not in rows[0]:
        raise ValueError(f"{path} has no column with the name title.")
    return [(i, dict(zip(rows[0], row))) for i, row in enumerate(rows[1:], 2) if row]


def book_from(values: dict, today: str) -> dict:
    """A book without a number, or a ValueError that says what's wrong."""
    v = {name: (values.get(name) or "").strip() for name in FIELDS}
    if not v["title"]:
        raise ValueError("there is no title")
    book = b.new(0, v["title"], today, v["author"] or None)
    for name in ("year", "pages", "rating"):
        if v[name]:
            if not re.fullmatch(r"[0-9]{1,9}", v[name]) or not int(v[name]) or name == "rating" and int(v[name]) > 5:
                raise ValueError(f"{v[name]!r} can't be the {name}")
            book[name] = int(v[name])
    if v["status"]:
        if v["status"] not in b.STATUS:
            raise ValueError(f"{v['status']!r} isn't {', '.join(b.STATUS)}")
        book["status"] = v["status"]
    for name in ("added", "started", "finished"):
        if v[name]:
            book[name] = days.check(v[name])
    if v["isbn"]:
        book["isbn"] = b.check_isbn(v["isbn"])
    return book | {"tags": b.clean_tags(v["tags"].split())}
