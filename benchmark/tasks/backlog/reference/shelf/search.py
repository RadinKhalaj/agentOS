"""Finding books."""
import re

from .books import clean_tags, plain

WORD = re.compile(r'(-?)(?:(title|author|tag|status|year):)?(?:"([^"]*)"|(\S+))')


def find(books: list[dict], *texts: str) -> list[dict]:
    asked = [(m[1], m[2], m[3] if m[3] is not None else m[4]) for text in texts for m in WORD.finditer(text)]
    return [book for book in books if all(fits(book, where, what) != bool(minus) for minus, where, what in asked)]


def fits(book: dict, where: str | None, what: str) -> bool:
    if where == "year":
        m = re.fullmatch(r"(\d*)(-?)(\d*)", what)
        if not m or not m[1] + m[3]:
            raise ValueError(f"year:{what} isn't a year like 1965 or years like 1950-1960")
        first, last = int(m[1] or 0), int(m[3] or 9999) if m[2] else int(m[1])
        return bool(book["year"]) and first <= book["year"] <= last
    if where == "status":
        return book["status"] == what.lower()
    if where == "tag":
        return plain("".join(clean_tags([what]))) in [plain(tag) for tag in book["tags"]]
    places = {"title": [book["title"]], "author": [book["author"]], None: [book["title"], book["author"], *book["tags"]]}[where]
    return any(plain(what) in plain(p) for p in places)
