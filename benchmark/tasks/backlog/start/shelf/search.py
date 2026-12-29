"""Finding books."""


def find(books: list[dict], text: str) -> list[dict]:
    text = text.lower()
    return [book for book in books if text in book["title"].lower() or text in (book["author"] or "").lower()]
