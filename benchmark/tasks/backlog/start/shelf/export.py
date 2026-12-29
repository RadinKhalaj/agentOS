"""The list as a file for other programs."""
from pathlib import Path

from .books import FIELDS


def text(book: dict, name: str) -> str:
    value = book[name]
    return " ".join(value) if name == "tags" else "" if value is None else str(value)


def to_csv(books: list[dict]) -> str:
    return "".join(",".join(row) + "\n" for row in [FIELDS, *([text(book, name) for name in FIELDS] for book in books)])


def to_markdown(books: list[dict]) -> str:
    rows = [("Title", "Author", "Year", "Rating"), ("---",) * 4]
    rows += [(book["title"], text(book, "author"), text(book, "year"), "*" * (book["rating"] or 0)) for book in books]
    return "".join(f"| {' | '.join(row)} |\n" for row in rows)


def write(books: list[dict], path: str) -> None:
    ways = {".csv": to_csv, ".md": to_markdown}
    if Path(path).suffix not in ways:
        raise ValueError("The file has to end with .csv or .md.")
    Path(path).write_text(ways[Path(path).suffix](books), "utf-8")
