"""The commands. Each gives the lines that it prints, or raises an error."""
import argparse
import json
import sys

from . import VERSION, books, days, export, search, stats
from .store import Store


def shown(found, a) -> list[str]:
    if a.json:
        return [json.dumps(found, ensure_ascii=False, indent=1)]
    return [books.line(book) for book in found] or ["Nothing found."]


def isbn(store, text, book=None):
    """Checked, and not the one of another book."""
    number = books.check_isbn(text)
    for other in store.books:
        if other is not book and books.isbn_of(other) == number:
            raise ValueError(f"Book {other['id']} has this ISBN: {other['title']}.")
    return number


def add(store, a):
    book = books.new(0, a.title, days.today(), a.author, a.year, a.pages, a.isbn and isbn(store, a.isbn), a.tags)
    book["id"] = store.number()
    store.books.append(book)
    return [f"Added {book['id']}: {book['title']}"]


def list_(store, a):
    tag = books.split_tags(a.tag) if a.tag else []
    found = [book for book in store.books if (not a.status or book["status"] == a.status) and (not a.tag or tag and tag[0] in book["tags"])]
    return shown(books.ordered(found, a.sort, a.reverse), a)


def show(store, a):
    book = store.get(a.id)
    return [json.dumps(book, ensure_ascii=False, indent=1)] if a.json else books.details(book)


def edit(store, a):
    book = store.get(a.id)
    if a.isbn is not None:
        a.isbn = isbn(store, a.isbn, book)
    for name in ("title", "author", "year", "pages", "isbn"):
        if getattr(a, name) is not None:
            book[name] = getattr(a, name)
    if a.tags is not None:
        book["tags"] = books.split_tags(a.tags)
    return [f"Changed {book['id']}: {book['title']}"]


def start(store, a):
    book = store.get(a.id)
    book.update(status="reading", started=days.today(), finished=None, page=None, page_day=None)
    return [f"Started {book['id']}: {book['title']}"]


def finish(store, a, rating=None):
    book = store.get(a.id)
    book.update(status="read", finished=days.today(), page=None, page_day=None)
    if rating or getattr(a, "rating", None):
        book["rating"] = rating or a.rating
    return [f"Finished {book['id']}: {book['title']}"]


def progress(store, a):
    book = store.get(a.id)
    if book["status"] == "read":
        raise ValueError(f"You've read {a.id} already.")
    if a.page < 1 or book["pages"] and a.page > book["pages"]:
        raise ValueError(f"There is no page {a.page}.")
    if book["status"] == "want":
        start(store, a)
    if a.page == book["pages"]:
        return finish(store, a)
    book.update(page=a.page, page_day=days.today())
    return [f"Page {a.page} of {book['pages']} ({a.page * 100 // book['pages']}%)" if book["pages"] else f"Page {a.page}"]


def remove(store, a):
    book = store.get(a.id)
    if book.get("lent_to"):
        raise ValueError(f"{book['lent_to']} has it.")
    store.books.remove(book)
    return [f"Removed {book['id']}: {book['title']}"]


def lend(store, a):
    book = store.get(a.id)
    if book.get("lent_to"):
        raise ValueError(f"{book['lent_to']} has it already.")
    if not a.name.strip():
        raise ValueError("Who has it?")
    book.update(lent_to=a.name.strip(), lent=days.today())
    return [f"Lent {a.id} to {book['lent_to']}"]


def back(store, a):
    book = store.get(a.id)
    who = book.get("lent_to")
    if not who:
        raise ValueError(f"Nobody has {a.id}.")
    book.update(lent_to=None, lent=None)
    return [f"Back from {who}: {a.id}"]


def lent(store, a):
    out = []
    for book in sorted((b for b in store.books if b.get("lent_to")), key=lambda b: (b["lent"], b["id"])):
        n = days.between(book["lent"], days.today())
        out.append(f"{book['id']:>3}  {book['lent_to']} since {book['lent']}, {n} day{'s' * (n != 1)}: {book['title']}")
    return out or ["Nothing is lent."]


def import_(store, a):
    done = skipped = 0
    a.wrong = []
    for line, values in export.read(a.file):
        try:
            book = export.book_from(values, days.today())
        except ValueError as e:
            a.wrong.append(f"Line {line}: {e}")
            continue
        if any(same(book, other) for other in store.books):
            skipped += 1
            continue
        store.books.append(book | {"id": store.number()})
        done += 1
    return [f"Imported {done} books, skipped {skipped}, {len(a.wrong)} wrong"]


def same(a, b) -> bool:
    if a["isbn"] and b["isbn"]:
        return books.isbn_of(a) == books.isbn_of(b)
    return all((a[k] or "").casefold() == (b[k] or "").casefold() for k in ("title", "author"))


def find(store, a):
    return shown(search.find(books.ordered(store.books, "id"), *a.text), a)


def stats_(store, a):
    return [json.dumps(stats.numbers(store.books))] if a.json else stats.report(store.books)


def export_(store, a):
    export.write(store.books, a.file)
    return [f"Exported {len(store.books)} books to {a.file}"]


CHANGES = {"add": add, "edit": edit, "start": start, "finish": finish, "progress": progress, "remove": remove, "lend": lend, "back": back, "import": import_}


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="shelf", description="A reading list for the terminal.")
    p.add_argument("--version", action="version", version=f"shelf {VERSION}")
    commands = p.add_subparsers(dest="command", required=True)

    def command(name, do, help, numbered=False, json=False):
        c = commands.add_parser(name, help=help)
        c.set_defaults(do=do)
        if numbered:
            c.add_argument("id", type=int, help="the book's number")
        if json:
            c.add_argument("--json", action="store_true", help="for other programs")
        return c

    def about(c):
        c.add_argument("--author")
        c.add_argument("--year", type=int)
        c.add_argument("--pages", type=int)
        c.add_argument("--isbn", help="with 10 or 13 digits")
        c.add_argument("--tags", help="several with commas between them")

    c = command("add", add, "put a book on the list")
    c.add_argument("title")
    about(c)
    c = command("list", list_, "list the books", json=True)
    c.add_argument("--status", choices=books.STATUS)
    c.add_argument("--tag")
    c.add_argument("--sort", choices=books.SORTS, default="id")
    c.add_argument("--reverse", action="store_true")
    command("show", show, "everything about one book", True, True)
    c = command("edit", edit, "change a book", True)
    c.add_argument("--title")
    about(c)
    command("start", start, "begin to read a book", True)
    command("progress", progress, "which page you're on", True).add_argument("page", type=int)
    c = command("finish", finish, "you've read a book", True)
    c.add_argument("--rating", type=int, choices=range(1, 6))
    command("remove", remove, "take a book off the list", True)
    command("lend", lend, "someone else has a book", True).add_argument("name")
    command("back", back, "a book is back", True)
    command("lent", lent, "which books others have")
    c = command("find", find, "find books: words, author:austen, tag:classic, year:1950-1960, -without", json=True)
    c.add_argument("text", nargs="+")
    command("stats", stats_, "numbers about what you've read", json=True)
    command("export", export_, "write everything into a file").add_argument("file")
    command("import", import_, "read books from a .csv").add_argument("file")
    command("undo", None, "take back the last change")
    return p


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["find"] and not {"-h", "--help"} & {*argv}:  # words can begin with a -, which argparse takes for options
        words = [x for x in argv[1:] if x != "--json"]
        a = parser().parse_args(["find", *["--json"] * ("--json" in argv), *(["--", *words] if words else [])])
    else:
        a = parser().parse_args(argv)
    a.wrong = []
    try:
        if a.command == "undo":
            with Store() as store:
                lines = [f"Took back: {store.undo()}"]
        elif a.command in CHANGES:
            with Store() as store:
                lines = a.do(store, a)
                store.save(a.command)
        else:
            lines = a.do(Store(), a)
    except (LookupError, ValueError, OSError) as e:
        print(e, file=sys.stderr)
        return 1
    print("\n".join(lines))
    for line in a.wrong:
        print(line, file=sys.stderr)
    return 1 if a.wrong else 0
