"""The commands."""
import argparse

from . import VERSION, books, days, export, search, stats
from .store import Store


def show_all(found) -> None:
    for book in found:
        print(books.line(book))
    if not found:
        print("Nothing found.")


def add(store, a):
    book = books.new(len(store.books) + 1, a.title, days.today(), a.author, a.year, a.pages, a.isbn, a.tags)
    store.books.append(book)
    store.save()
    print(f"Added {book['id']}: {book['title']}")


def list_(store, a):
    found = [book for book in store.books if (not a.status or book["status"] == a.status) and (not a.tag or a.tag in book["tags"])]
    show_all(books.ordered(found, a.sort, a.reverse))


def show(store, a):
    print("\n".join(books.details(store.get(a.id))))


def edit(store, a):
    book = store.get(a.id)
    for name in ("title", "author", "year", "pages", "isbn"):
        if getattr(a, name) is not None:
            book[name] = getattr(a, name)
    if a.tags is not None:
        book["tags"] = books.split_tags(a.tags)
    store.save()
    print(f"Changed {book['id']}: {book['title']}")


def start(store, a):
    book = store.get(a.id)
    book.update(status="reading", started=days.today(), finished=None)
    store.save()
    print(f"Started {book['id']}: {book['title']}")


def finish(store, a):
    book = store.get(a.id)
    book.update(status="read", finished=days.today())
    if a.rating:
        book["rating"] = a.rating
    store.save()
    print(f"Finished {book['id']}: {book['title']}")


def remove(store, a):
    book = store.get(a.id)
    store.books.remove(book)
    store.save()
    print(f"Removed {book['id']}: {book['title']}")


def find(store, a):
    show_all(search.find(store.books, a.text))


def stats_(store, a):
    print("\n".join(stats.report(store.books)))


def export_(store, a):
    export.write(store.books, a.file)
    print(f"Exported {len(store.books)} books to {a.file}")


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="shelf", description="A reading list for the terminal.")
    p.add_argument("--version", action="version", version=f"shelf {VERSION}")
    commands = p.add_subparsers(dest="command", required=True)

    def command(name, do, help, *numbered):
        c = commands.add_parser(name, help=help)
        c.set_defaults(do=do)
        if numbered:
            c.add_argument("id", type=int, help="the book's number")
        return c

    def about(c):
        c.add_argument("--author")
        c.add_argument("--year", type=int)
        c.add_argument("--pages", type=int)
        c.add_argument("--isbn")
        c.add_argument("--tags", help="several with commas between them")

    c = command("add", add, "put a book on the list")
    c.add_argument("title")
    about(c)
    c = command("list", list_, "list the books")
    c.add_argument("--status", choices=books.STATUS)
    c.add_argument("--tag")
    c.add_argument("--sort", choices=books.SORTS, default="id")
    c.add_argument("--reverse", action="store_true")
    command("show", show, "everything about one book", True)
    c = command("edit", edit, "change a book", True)
    c.add_argument("--title")
    about(c)
    command("start", start, "begin to read a book", True)
    c = command("finish", finish, "you've read a book", True)
    c.add_argument("--rating", type=int, choices=range(1, 6))
    command("remove", remove, "take a book off the list", True)
    c = command("find", find, "find books")
    c.add_argument("text")
    command("stats", stats_, "numbers about what you've read")
    c = command("export", export_, "write everything into a file")
    c.add_argument("file")
    return p


def main(argv=None) -> int:
    a = parser().parse_args(argv)
    try:
        a.do(Store(), a)
    except (LookupError, ValueError) as e:
        print(e)
    return 0
