"""What a book is, and how it looks in a list."""
FIELDS = ("id", "title", "author", "year", "pages", "isbn", "tags", "status", "rating", "added", "started", "finished")
STATUS = ("want", "reading", "read")
SORTS = ("id", "title", "author", "year", "rating")


def new(number: int, title: str, today: str, author=None, year=None, pages=None, isbn=None, tags=None) -> dict:
    return {"id": number, "title": title, "author": author, "year": year, "pages": pages, "isbn": isbn, "tags": split_tags(tags),
            "status": "want", "rating": None, "added": today, "started": None, "finished": None}


def split_tags(text) -> list[str]:
    return text.split(",") if text else []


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
    return [f"{name}: {', '.join(book[name]) if name == 'tags' else book[name]}" for name in FIELDS if book[name]]


def ordered(books: list[dict], by: str, reverse: bool = False) -> list[dict]:
    return sorted(books, key=lambda book: book[by], reverse=reverse)
