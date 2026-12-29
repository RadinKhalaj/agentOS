"""What a book is, and how it looks in a list."""
import re
import unicodedata

from . import days

FIELDS = ("id", "title", "author", "year", "pages", "isbn", "tags", "status", "rating", "added", "started", "finished")
STATUS = ("want", "reading", "read")
SORTS = ("id", "title", "author", "year", "rating")


def new(number: int, title: str, today: str, author=None, year=None, pages=None, isbn=None, tags=None) -> dict:
    return {"id": number, "title": title, "author": author, "year": year, "pages": pages, "isbn": isbn, "tags": split_tags(tags),
            "status": "want", "rating": None, "added": today, "started": None, "finished": None}


def clean_tags(tags) -> list[str]:
    return sorted({"-".join(tag.lower().split()) for tag in tags} - {""})


def split_tags(text) -> list[str]:
    return clean_tags(text.split(",") if text else [])


def plain(text) -> str:
    """Without accents, and without a difference between upper and lower case."""
    return "".join(c for c in unicodedata.normalize("NFD", (text or "").casefold()) if not unicodedata.combining(c))


# ---- ISBNs ----

def check_isbn(text: str) -> str:
    """With 13 digits and nothing else."""
    raw = re.sub(r"[\s-]", "", text).upper()
    if re.fullmatch(r"\d{9}[\dX]", raw) and sum((10 - i) * (10 if c == "X" else int(c)) for i, c in enumerate(raw)) % 11 == 0:
        start = "978" + raw[:9]
        return start + str(-weigh(start) % 10)
    if re.fullmatch(r"\d{13}", raw) and weigh(raw) % 10 == 0:
        return raw
    raise ValueError(f"{text!r} isn't an ISBN")


def weigh(digits: str) -> int:
    return sum(int(c) * (3 if i % 2 else 1) for i, c in enumerate(digits))


def isbn_of(book: dict) -> str:
    """Older files have them in every form."""
    try:
        return check_isbn(book["isbn"] or "")
    except ValueError:
        return book["isbn"] or ""


# ---- in a list ----

def line(book: dict) -> str:
    text = f"{book['id']:>3}  {book['status']:<7}  {book['title']}"
    if book["author"]:
        text += f", {book['author']}"
    if book["year"]:
        text += f" ({book['year']})"
    if book["rating"]:
        text += " " + "*" * book["rating"]
    return text + "".join(f" #{tag}" for tag in book["tags"])


def details(book: dict) -> list[str]:
    lines = []
    for name in FIELDS:
        if book[name]:
            lines.append(f"{name}: {', '.join(book[name]) if name == 'tags' else book[name]}")
        if name == "pages" and book.get("page"):
            lines.append(f"page: {book['page']}")
    return lines + ([f"done by: {done_by(book)}"] if book.get("page") and book["pages"] else [])


def done_by(book: dict) -> str:
    took, left = days.between(book["started"], book["page_day"]) + 1, book["pages"] - book["page"]
    return days.later(book["page_day"], -(-left * took // book["page"]))


def ordered(books: list[dict], by: str, reverse: bool = False) -> list[dict]:
    value = (lambda book: plain(book[by])) if by in ("title", "author") else lambda book: book[by]
    books = sorted(books, key=lambda book: book["id"])
    if by == "id":
        return books[::-1] if reverse else books
    return sorted((b for b in books if b[by]), key=value, reverse=reverse) + [b for b in books if not b[by]]
