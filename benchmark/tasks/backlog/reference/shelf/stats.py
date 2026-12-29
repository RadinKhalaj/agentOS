"""Numbers about what was read."""
from .days import between


def numbers(books: list[dict]) -> dict:
    read = [book for book in books if book["status"] == "read"]
    rated = [book["rating"] for book in read if book["rating"]]
    timed = [book for book in read if book["pages"] and book["started"] and book["finished"]]
    days = sum(between(book["started"], book["finished"]) + 1 for book in timed)
    return {
        "books": len(books),
        "read": len(read),
        "pages": sum(book["pages"] or 0 for book in read),
        "rating": sum(rated) / len(rated) if rated else None,
        "pages_per_day": sum(book["pages"] for book in timed) / days if timed else None,
    }


def report(books: list[dict]) -> list[str]:
    n = numbers(books)
    lines = [f"Books: {n['books']}", f"Read: {n['read']}", f"Pages: {n['pages']}"]
    if n["rating"] is not None:
        lines.append(f"Rating: {n['rating']:.1f}")
    if n["pages_per_day"] is not None:
        lines.append(f"Pages per day: {n['pages_per_day']:.1f}")
    return lines
