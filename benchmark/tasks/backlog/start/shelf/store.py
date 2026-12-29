"""The file that all books are in."""
import json
import os
from pathlib import Path


class Store:
    def __init__(self, path=None):
        self.path = Path(path or os.environ.get("SHELF_FILE") or Path.home() / ".shelf.json")
        self.books = json.loads(self.path.read_text("utf-8")) if self.path.exists() else []

    def get(self, number: int) -> dict:
        for book in self.books:
            if book["id"] == number:
                return book
        raise LookupError(f"No book with number {number}.")

    def save(self) -> None:
        with self.path.open("w", encoding="utf-8") as f:
            json.dump(self.books, f, ensure_ascii=False, indent=1)
