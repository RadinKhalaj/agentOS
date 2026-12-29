"""Hidden tests for the backlog. Each one says which sentences of SPEC.md or of the project's README.md it is about."""
import csv
import io
import json
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from hidden import same, true

ABOUT = "An existing small program with bugs to fix and wishes to fulfil"
FIELDS = ("id", "title", "author", "year", "pages", "isbn", "tags", "status", "rating", "added", "started", "finished")


class Shelf:
    """The program with a list of its own, on a day that the test chooses."""

    def __init__(self, t, day="2026-01-10"):
        self.t, self.day, self.file = t, day, t.tmp / "shelf.json"

    def run(self, *argv):
        return self.t.run("-m", "shelf", *argv, env={"SHELF_FILE": str(self.file), "SHELF_TODAY": self.day})

    def do(self, *argv, code=0):
        """What it prints, as lines."""
        r = self.run(*argv)
        same(r.code, code, f"the exit code of `{' '.join(map(str, argv))}` ({(r.err.strip() or r.out.strip())[-120:]})")
        return r.out.splitlines()

    def says(self, *argv):
        """`says(*argv, lines)`: that's exactly what it prints."""
        *argv, want = argv
        same(self.do(*argv), [want] if isinstance(want, str) else want, f"`{' '.join(map(str, argv))}`")

    def no(self, *argv):
        """An error that changes nothing."""
        before = self.file.read_bytes() if self.file.exists() else None
        r = self.run(*argv)
        what = f"`{' '.join(map(str, argv))}`"
        same((r.code, r.out), (1, ""), f"exit code and stdout of {what}")
        true(r.err.strip() and "Traceback" not in r.err, f"{what} has no proper message on stderr: {r.err.strip()[-120:]!r}")
        same(self.file.read_bytes() if self.file.exists() else None, before, f"the file after {what}")
        return r.err

    def data(self, *argv):
        return json.loads("\n".join(self.do(*argv, "--json")))

    def ids(self, *argv):
        return [int(line.split()[0]) for line in self.do(*argv) if line != "Nothing found."]

    def titles(self, *argv):
        return [line[14:] for line in self.do(*argv) if line != "Nothing found."]

    def state(self):
        """Everything that can be seen of the list."""
        return [self.do("show", n) for n in self.ids("list")], self.do("stats")

    def old(self, *books):
        """A file as version 1.4 wrote it."""
        blank = dict.fromkeys(FIELDS) | {"tags": [], "status": "want", "added": "2025-12-01"}
        self.file.write_text(json.dumps([blank | {"id": i, "title": f"Book {i}"} | b for i, b in enumerate(books, 1)], ensure_ascii=False, indent=1), "utf-8")

    def show(self, n):
        return dict(line.split(": ", 1) for line in self.do("show", n) if ": " in line)


def folder(t):
    return Path(__file__).resolve().parent if (Path(__file__).resolve().parent / "start").is_dir() else None


# ---- what has to stay ----

def test_their_own_tests(t):
    """The project's own tests have to go on passing."""
    shutil.copytree(folder(t) / "start" / "tests", t.tmp / "tests", ignore=shutil.ignore_patterns("__pycache__"))
    r = t.run("-m", "unittest", "tests.test_shelf", cwd=t.tmp, env={"PYTHONPATH": str(t.work)}, timeout=60)
    same(r.code, 0, f"the tests that were there before: {r.err.strip().splitlines()[-1] if r.err.strip() else ''}: exit code")


def test_the_readme(t):
    """`README.md` has to have every new command in its table"""
    readme = (t.work / "README.md").read_text("utf-8")
    table = "\n".join(line for line in readme.splitlines() if line.startswith("|"))
    missing = [c for c in ("add", "list", "show", "edit", "start", "finish", "remove", "find", "stats", "export", "import", "undo", "lend", "back", "lent", "progress") if f"`{c}" not in table]
    same(missing, [], "commands that aren't in the table")


def test_a_life_of_a_book(t):
    """What `README.md` says and nothing below changes has to stay as it is, with exactly the same output."""
    s = Shelf(t)
    s.says("list", "Nothing found.")
    s.says("add", "The Hobbit", "--author", "J. R. R. Tolkien", "--year", "1937", "--pages", "310", "--tags", "classic,fantasy", "Added 1: The Hobbit")
    s.says("start", "1", "Started 1: The Hobbit")
    s.day = "2026-01-20"
    s.says("finish", "1", "--rating", "5", "Finished 1: The Hobbit")
    s.says("list", "  1  read     The Hobbit, J. R. R. Tolkien (1937) ***** #classic #fantasy")
    s.says("show", "1", ["id: 1", "title: The Hobbit", "author: J. R. R. Tolkien", "year: 1937", "pages: 310", "tags: classic, fantasy", "status: read", "rating: 5", "added: 2026-01-10", "started: 2026-01-10", "finished: 2026-01-20"])
    s.says("edit", "1", "--title", "Hobbit", "--tags", "old", "Changed 1: Hobbit")
    s.says("find", "tolkien", "  1  read     Hobbit, J. R. R. Tolkien (1937) ***** #old")
    s.says("remove", "1", "Removed 1: Hobbit")
    s.says("find", "tolkien", "Nothing found.")


def test_only_some_of_them(t):
    """`--status` and `--tag` show only some of them."""
    s = Shelf(t)
    s.old({"tags": ["x"]}, {"status": "reading", "started": "2026-01-01", "tags": ["x", "y"]}, {"status": "read", "started": "2026-01-01", "finished": "2026-01-02"})
    s.says("list", "--status", "reading", "  2  reading  Book 2 #x #y")
    s.says("list", "--status", "want", "--tag", "x", "  1  want     Book 1 #x")
    s.says("list", "--reverse", ["  3  read     Book 3", "  2  reading  Book 2 #x #y", "  1  want     Book 1 #x"])


def test_files_from_before(t):
    """Files that version 1.4 wrote, which is what's here, have to go on working."""
    s = Shelf(t)
    s.old({"title": "Größe", "author": "Ö", "year": 2001, "pages": 5, "isbn": "nonsense", "tags": ["a"], "status": "read", "rating": 3, "started": "2025-12-02", "finished": "2025-12-03"}, {})
    s.says("show", "1", ["id: 1", "title: Größe", "author: Ö", "year: 2001", "pages: 5", "isbn: nonsense", "tags: a", "status: read", "rating: 3", "added: 2025-12-01", "started: 2025-12-02", "finished: 2025-12-03"])
    s.says("start", "2", "Started 2: Book 2")
    s.says("add", "New", "Added 3: New")
    s.says("list", ["  1  read     Größe, Ö (2001) *** #a", "  2  reading  Book 2", "  3  want     New"])


# ---- 1 and 2: the file ----

def test_many_at_the_same_time(t):
    """Commands that run at the same time must not lose anything."""
    s = Shelf(t)
    s.do("add", "First")
    with ThreadPoolExecutor(12) as pool:
        got = [*pool.map(lambda i: s.run("add", f"Book {i}").code, range(24))]
    same(got, [0] * 24, "exit codes")
    same((len(s.ids("list")), len({*s.ids("list")}), len({*s.titles("list")})), (25, 25, 25), "books, different numbers and different titles")


def test_the_file_is_always_whole(t):
    """At every moment, the file is either the old one or the new one, and never something in between."""
    s = Shelf(t)
    s.old(*[{"title": f"Book {i} {'x' * 200}"} for i in range(3000)])
    done, broken = threading.Event(), []

    def look():
        while not done.is_set():
            try:
                json.loads(s.file.read_bytes())
            except ValueError as e:
                broken.append(str(e))
            except OSError:
                pass
            time.sleep(0.001)
    watcher = threading.Thread(target=look)
    watcher.start()
    try:
        for i in range(8):
            s.do("start", i + 1)
    finally:
        done.set()
        watcher.join()
    true(not broken, f"the file was broken for a moment: {broken[:1]}")


def test_numbers_are_never_given_again(t):
    """A number is never given to another book, even if the last book was removed"""
    s = Shelf(t)
    for title in "ABC":
        s.do("add", title)
    s.do("remove", "2")
    s.says("add", "D", "Added 4: D")
    s.do("remove", "4")
    s.do("remove", "3")
    s.says("add", "E", "Added 5: E")


def test_numbers_after_undo(t):
    """or if adding it was taken back (see 11)"""
    s = Shelf(t)
    s.do("add", "A")
    s.do("add", "B")
    s.do("undo")
    s.says("add", "C", "Added 3: C")


def test_numbers_that_are_there_twice(t):
    """In files where two books have the same number already, the later one gets a new one, which is one more than the highest."""
    s = Shelf(t)
    s.old({"id": 1, "title": "A"}, {"id": 3, "title": "B"}, {"id": 3, "title": "C"})
    s.says("list", ["  1  want     A", "  3  want     B", "  4  want     C"])
    s.says("remove", "4", "Removed 4: C")
    s.says("add", "D", "Added 5: D")
    s.says("list", ["  1  want     A", "  3  want     B", "  5  want     D"])


# ---- 3: sorting ----

def test_sorting_with_something_missing(t):
    """Books without the thing that it's sorted by come last, with `--reverse` too."""
    s = Shelf(t)
    s.old({"year": 1965, "rating": 2}, {}, {"year": 1815, "rating": 5}, {"year": 1987}, {"author": "X"})
    ids = lambda *a: s.ids("list", *a)
    same((ids("--sort", "year"), ids("--sort", "year", "--reverse")), ([3, 1, 4, 2, 5], [4, 1, 3, 2, 5]), "by year")
    same((ids("--sort", "rating"), ids("--sort", "rating", "--reverse")), ([1, 3, 2, 4, 5], [3, 1, 2, 4, 5]), "by rating")
    same(ids("--sort", "author", "--reverse"), [5, 1, 2, 3, 4], "by author")


def test_sorting_with_accents(t):
    """For titles and authors, upper and lower case and accents make no difference, so `Émile` belongs between `Elmer` and `Emma`."""
    s = Shelf(t)
    names = ("Emma", "zebra", "Émile", "Elmer", "Zoo", "apple", "Über", "ubi")
    s.old(*({"title": x} for x in names))
    want = ["apple", "Elmer", "Émile", "Emma", "Über", "ubi", "zebra", "Zoo"]
    same(s.titles("list", "--sort", "title"), want, "by title")
    s.old(*({"title": "x", "author": x} for x in names))
    same(s.titles("list", "--sort", "author", "--reverse"), [f"x, {x}" for x in reversed(want)], "by author, turned around")


def test_sorting_what_is_the_same(t):
    """Books for which it's the same stay in the order of their numbers, with `--reverse` too."""
    s = Shelf(t)
    s.old({"year": 2000}, {"year": 1990}, {"year": 2000}, {"year": 1990})
    ids = lambda *a: s.ids("list", *a)
    same((ids("--sort", "year"), ids("--sort", "year", "--reverse")), ([2, 4, 1, 3], [1, 3, 2, 4]))


# ---- 4: stats ----

def test_the_average_rating(t):
    """Only books with a rating count for the average."""
    s = Shelf(t)
    read = {"status": "read", "started": "2026-01-01", "finished": "2026-01-05"}
    s.old({**read, "rating": 5}, {**read, "rating": 4}, read, {})
    s.says("stats", ["Books: 4", "Read: 3", "Pages: 0", "Rating: 4.5"])


def test_pages_per_day(t):
    """so a book that was started and finished on the same day took 1 day, and one from the 1st to the 3rd took 3"""
    s = Shelf(t)
    s.old({"status": "read", "pages": 100, "started": "2026-01-05", "finished": "2026-01-05"})
    s.says("stats", ["Books: 1", "Read: 1", "Pages: 100", "Pages per day: 100.0"])
    s.old({"status": "read", "pages": 100, "started": "2026-01-05", "finished": "2026-01-05"}, {"status": "read", "pages": 290, "started": "2026-01-01", "finished": "2026-01-03"}, {"status": "read", "pages": 50, "finished": "2026-01-03"})
    s.says("stats", ["Books: 3", "Read: 3", "Pages: 440", "Pages per day: 97.5"])


def test_stats_without_anything(t):
    """If there is nothing to calculate one of these two from, its line isn't there."""
    s = Shelf(t)
    s.says("stats", ["Books: 0", "Read: 0", "Pages: 0"])
    s.old({"status": "read", "pages": 70, "finished": "2026-01-03"})
    s.says("stats", ["Books: 1", "Read: 1", "Pages: 70"])


# ---- 5: tags ----

def test_tags_are_cleaned(t):
    """Tags are in lower case, without spaces around them, in alphabetical order, and none is there twice or empty."""
    s = Shelf(t)
    s.do("add", "A", "--tags", "Fantasy, classic,,fantasy")
    s.do("add", "B")
    s.do("edit", "2", "--tags", " science fiction , ,OLD")
    s.says("list", ["  1  want     A #classic #fantasy", "  2  want     B #old #science-fiction"])
    same((s.show(1)["tags"], s.show(2)["tags"]), ("classic, fantasy", "old, science-fiction"))
    s.do("edit", "1", "--tags", "")
    s.says("list", "--tag", "fantasy", "Nothing found.")


def test_tags_that_are_asked_for(t):
    """`list --tag` takes them in the same way. Books from older files are shown and found like that too."""
    s = Shelf(t)
    s.old({"tags": ["Fantasy", " classic", "", "fantasy"]}, {"tags": ["Science Fiction"]})
    for tag in ("fantasy", "FANTASY", " Fantasy "):
        s.says("list", "--tag", tag, "  1  want     Book 1 #classic #fantasy")
    s.says("list", "--tag", "science fiction", "  2  want     Book 2 #science-fiction")
    s.says("list", "--tag", "classic", "  1  want     Book 1 #classic #fantasy")


# ---- 6: errors ----

def test_errors(t):
    """The message of an error goes to stderr, nothing goes to stdout, the exit code is 1, and nothing is changed."""
    s = Shelf(t)
    s.do("add", "A")
    for argv in (("show", "9"), ("edit", "9", "--title", "x"), ("start", "9"), ("finish", "9"), ("remove", "9"), ("export", str(t.tmp / "all.txt")), ("export", str(t.tmp / "nowhere" / "all.csv"))):
        s.no(*argv)


def test_commands_that_are_typed_wrongly(t):
    """If a command was typed the wrong way, the exit code is 2, as it is now."""
    s = Shelf(t)
    s.do("add", "A")
    for argv in ((), ("nothing",), ("add",), ("show", "x"), ("finish", "1", "--rating", "6"), ("add", "B", "--year", "old"), ("list", "--sort", "colour"), ("find",)):
        r = s.run(*argv)
        same((r.code, r.out), (2, ""), f"exit code and stdout of `{' '.join(argv)}`")


def test_a_broken_file(t):
    """If the file of the list is broken, that's an error too, without a traceback, and the file stays as it is."""
    s = Shelf(t)
    for text in ('[{"id": 1, "ti', "hello"):
        s.file.write_text(text, "utf-8")
        s.no("list")
        s.no("add", "A")


# ---- 7: exports ----

def test_exporting_awkward_titles(t):
    """In a `.csv`, values with a comma, a quote or a line break are in quotes, with quotes inside doubled."""
    s = Shelf(t)
    s.old({"title": 'One, "two"', "author": "A\nB", "year": 1999, "tags": ["a", "b"]}, {"title": "Größe"})
    s.do("export", t.tmp / "all.csv")
    text = (t.tmp / "all.csv").read_bytes().decode("utf-8")
    true('"One, ""two"""' in text, f"the title isn't in quotes: {text[70:130]!r}")
    same([*csv.reader(io.StringIO(text, newline=""))], [[*FIELDS], ["1", 'One, "two"', "A\nB", "1999", "", "", "a b", "want", "", "2025-12-01", "", ""], ["2", "Größe", "", "", "", "", "", "want", "", "2025-12-01", "", ""]])


def test_exporting_markdown(t):
    r"""In a `.md`, `|` is written as `\|`, and a line break becomes a space."""
    s = Shelf(t)
    s.old({"title": "a|b", "author": "x\ny", "year": 1999, "rating": 2, "status": "read"}, {"title": "Dune"})
    s.do("export", t.tmp / "all.md")
    same((t.tmp / "all.md").read_text("utf-8"), "| Title | Author | Year | Rating |\n| --- | --- | --- | --- |\n| a\\|b | x y | 1999 | ** |\n| Dune |  |  |  |\n")


# ---- 8: import ----

def table(t, text, name="in.csv"):
    (t.tmp / name).write_bytes(text.encode())
    return t.tmp / name


def test_importing(t):
    """The first line has the names of the columns, in any order. Only `title` has to be there, and columns that `export` doesn't have are ignored."""
    s = Shelf(t)
    s.do("add", "Emma")
    s.says("import", table(t, 'year,colour,title,tags,id\n1965,red,"Dune, part ""1""",Space desert,1\n,,Beloved,,\n'), "Imported 2 books, skipped 0, 0 wrong")
    s.says("list", ["  1  want     Emma", '  2  want     Dune, part "1" (1965) #desert #space', "  3  want     Beloved"])
    s.says("show", "3", ["id: 3", "title: Beloved", "status: want", "added: 2026-01-10"])


def test_importing_what_was_exported(t):
    """`import FILE` reads a `.csv` like the one that `export` writes."""
    a = Shelf(t)
    a.old({"title": 'One, "two"', "author": "A\nB", "year": 1999, "pages": 12, "isbn": "9780261102217", "tags": ["a", "b"], "status": "read", "rating": 4, "started": "2025-12-02", "finished": "2025-12-05"}, {"title": "Größe", "status": "reading", "started": "2025-12-30"})
    a.do("export", t.tmp / "all.csv")
    b = Shelf(t)
    b.file = t.tmp / "other.json"
    b.do("add", "First")
    b.says("import", t.tmp / "all.csv", "Imported 2 books, skipped 0, 0 wrong")
    same([b.do("show", n)[1:] for n in (2, 3)], [a.do("show", n)[1:] for n in (1, 2)], "the two books")
    b.says("import", t.tmp / "all.csv", "Imported 0 books, skipped 2, 0 wrong")


def test_books_that_are_there_already(t):
    """one with the same ISBN, or, if one of the two has none, one with the same title and author, whatever the case"""
    s = Shelf(t)
    s.old({"title": "The Hobbit", "author": "Tolkien", "isbn": "0-261-10221-4"}, {"title": "Dune", "author": "Herbert"}, {"title": "Emma"})
    s.says("import", table(t, "title,author,isbn\nDer Hobbit,,9780261102217\nTHE HOBBIT,tolkien,\nThe Hobbit,Tolkien,9780547928227\ndune,HERBERT,\nDune,Someone,\nemma,,\nNew,,\nnew,,\n"), "Imported 3 books, skipped 5, 0 wrong")
    same(s.titles("list")[3:], ["The Hobbit, Tolkien", "Dune, Someone", "New"])


def test_lines_that_are_wrong(t):
    """For each of them there is a line on stderr that begins with `Line 4: `. The one with the names is line 1."""
    s = Shelf(t)
    rows = ["title,year,pages,rating,status,started,isbn", "A,1999,10,3,read,2026-01-01,", ",1999,,,,,", "B,old,,,,,", "C,,0,,,,", "D,,,6,,,", "E,,,,lost,,", "F,,,,reading,2026-02-30,", "G,,,,,,9780261102218", "H,12.5,,,,,", "I,-5,,,,,", "J,,,,,,"]
    r = s.run("import", table(t, "\n".join(rows) + "\n"))
    same((r.code, r.out.splitlines()), (1, ["Imported 2 books, skipped 0, 9 wrong"]))
    lines = [x for x in r.err.splitlines() if x.startswith("Line ")]
    same([x.split(": ")[0] for x in lines], [f"Line {n}" for n in range(3, 12)], "the lines on stderr")
    same(s.titles("list"), ["A (1999) ***", "J"])


def test_files_that_cannot_be_imported(t):
    """Only `title` has to be there"""
    s = Shelf(t)
    s.do("add", "A")
    s.no("import", t.tmp / "nothing.csv")
    s.no("import", table(t, "name,year\nDune,1965\n"))


# ---- 9: searching ----

LIBRARY = ({"title": "The Hobbit", "author": "J. R. R. Tolkien", "year": 1937, "tags": ["classic", "fantasy"], "status": "read"}, {"title": "The Lord of the Rings", "author": "J. R. R. Tolkien", "year": 1954, "tags": ["fantasy"]},
           {"title": "Émile", "author": "Jean-Jacques Rousseau", "year": 1762, "tags": ["classic"]}, {"title": "Lord Jim", "author": "Joseph Conrad", "year": 1900, "tags": ["classic-fiction"]}, {"title": "Emma", "author": "Jane Austen", "year": 1815},
           {"title": "Jane", "author": "Of Lord"})


def found(t, *cases):
    s = Shelf(t)
    s.old(*LIBRARY)
    for words, want in cases:
        same(s.ids("find", *words), want, f"find {' '.join(words)}")


def test_several_words(t):
    """All of them have to be there, wherever: in the title, the author or a tag, as a part of a word too."""
    found(t, (["tolkien hobbit"], [1]), (["hobbit", "TOLKIEN"], [1]), (["tolk", "fant"], [1, 2]), (["classic"], [1, 3, 4]), (["jane"], [5, 6]), (["lord", "conrad"], [4]), (["lord", "nobody"], []))


def test_accents(t):
    """Upper and lower case and accents make no difference, so `emile` finds `Émile`."""
    found(t, (["emile"], [3]), (["ÉMILE"], [3]), (["émma"], [5]), (["rousseaù"], [3]))


def test_words_that_belong_together(t):
    """Words in double quotes belong together: `find '"lord of" tolkien'`."""
    found(t, (['"lord of" tolkien'], [2]), (['"of lord"'], [6]), (['"lord of"'], [2]), (["lord of"], [2, 6]), (['"the hobbit"', "classic"], [1]))


def test_one_place(t):
    """With `title:`, `author:` or `tag:` in front, a word has to be there: `author:austen`, `author:"jane austen"`. A `tag:` has to be the whole tag."""
    found(t, (["title:jane"], [6]), (["author:jane"], [5]), (['author:"jane austen"'], [5]), (["tag:classic"], [1, 3]), (["tag:Classic-Fiction"], [4]), (["title:lord", "author:lord"], []), (["title:hob tag:fantasy"], [1]), (["status:read"], [1]), (["status:want", "tag:fantasy"], [2]))


def test_years(t):
    """`year:1965` is that year, `year:1950-1960` is from the first to the last, and `year:1950-` and `year:-1960` are open at one end."""
    found(t, (["year:1937"], [1]), (["year:1815-1937"], [1, 4, 5]), (["year:1900-"], [1, 2, 4]), (["year:-1815"], [3, 5]), (["year:1600-1700"], []), (["year:1900-1960 tolkien"], [1, 2]))


def test_what_must_not_be_there(t):
    """What has a `-` in front must not be there: `find tolkien -hobbit`, `find -tag:fantasy`."""
    found(t, (["tolkien", "-hobbit"], [2]), (["tolkien -hobbit"], [2]), (["-tag:fantasy"], [3, 4, 5, 6]), (["-tag:fantasy", "-tag:classic"], [4, 5, 6]), (['-"lord of"', "lord"], [4, 6]), (["-year:1800-", "-hobbit"], [3, 6]), (["-j"], []))


def test_what_find_prints(t):
    """`find TEXT`"""
    s = Shelf(t)
    s.old(*LIBRARY)
    s.says("find", "tolkien", "-hobbit", "  2  want     The Lord of the Rings, J. R. R. Tolkien (1954) #fantasy")
    s.says("find", "nobody", "Nothing found.")


# ---- 10: JSON ----

def test_json(t):
    """A book has `id`, `title`, `author`, `year`, `pages`, `isbn`, `tags`, `status`, `rating`, `added`, `started` and `finished`, with `null` for what isn't known and `tags` as a list."""
    s = Shelf(t)
    s.do("add", "Größe", "--pages", "12", "--tags", "b,a")
    s.do("add", "Two")
    want = {"id": 1, "title": "Größe", "author": None, "year": None, "pages": 12, "isbn": None, "tags": ["a", "b"], "status": "want", "rating": None, "added": "2026-01-10", "started": None, "finished": None}
    for argv in (("list",), ("find", "gro"), ("list", "--tag", "a"), ("find", "tag:a")):
        got = s.data(*argv)
        same({k: got[0][k] for k in want}, want, " ".join(argv))
    same({k: s.data("show", "1")[k] for k in want}, want, "show")
    same([b["id"] for b in s.data("list", "--sort", "title", "--reverse")], [2, 1])


def test_json_without_anything(t):
    """`list` and `find` give a list of books, which can be empty"""
    s = Shelf(t)
    same((s.data("list"), s.data("find", "x")), ([], []))
    same(s.data("stats"), {"books": 0, "read": 0, "pages": 0, "rating": None, "pages_per_day": None})
    s.no("show", "1", "--json")


def test_stats_as_json(t):
    """The last two aren't rounded, and `null` if there is nothing to calculate them from."""
    s = Shelf(t)
    read = {"status": "read", "started": "2026-01-01", "finished": "2026-01-03"}
    s.old({**read, "rating": 5, "pages": 100}, {**read, "rating": 4}, {**read, "rating": 4})
    got = s.data("stats")
    same({k: round(v, 6) for k, v in got.items()}, {"books": 3, "read": 3, "pages": 100, "rating": round(13 / 3, 6), "pages_per_day": round(100 / 3, 6)})


# ---- 11: undo ----

def test_taking_back_everything(t):
    """`undo` takes back the last change, which is one `add`, `edit`, `start`, `finish`, `remove`, `import`, `lend`, `back` or `progress`, and prints `Took back: ` and the name of that command."""
    s = Shelf(t)
    s.do("add", "A", "--tags", "x", "--pages", "90")
    s.do("add", "B")
    steps = (("edit", "1", "--title", "AA", "--year", "1999"), ("start", "1"), ("progress", "1", "30"), ("finish", "1", "--rating", "4"), ("lend", "1", "Ada"), ("back", "1"), ("remove", "1"), ("import", table(t, "title\nC\nD\n")))
    seen = [s.state()]
    for argv in steps:
        s.do(*argv)
        seen.append(s.state())
    for argv, before in zip(reversed(steps), reversed(seen[:-1])):
        s.says("undo", f"Took back: {argv[0]}")
        same(s.state(), before, f"after taking back `{argv[0]}`")
        if argv[0] in ("lend", "back"):
            same(len(s.do("lent")[0]) > 20, argv[0] == "back", "whether it's lent then")
    s.says("undo", "Took back: add")
    s.says("list", "  1  want     A #x")


def test_twenty_changes(t):
    """Using it again takes back the change before that, for at least 20 changes."""
    s = Shelf(t)
    s.do("add", "A")
    for i in range(19):
        s.do("edit", "1", "--year", 1900 + i)
    for i in range(18, 0, -1):
        s.do("undo")
    same(s.show("1")["year"], "1900")
    s.do("undo")
    s.do("undo")
    s.says("list", "Nothing found.")
    s.no("undo")


def test_what_is_no_change(t):
    """A command that failed isn't a change. If there is nothing to take back, that's an error."""
    s = Shelf(t)
    s.no("undo")
    s.do("add", "A")
    s.do("start", "1")
    for argv in (("remove", "7"), ("add", "B", "--isbn", "1"), ("back", "1")):
        s.no(*argv)
    s.do("list")
    s.says("undo", "Took back: start")
    s.says("undo", "Took back: add")


# ---- 12: lending ----

def test_lending(t):
    """`lend ID NAME` notes that someone has the book since today, and prints `Lent 3 to Ada`."""
    s = Shelf(t)
    s.old({}, {}, {})
    s.says("lend", "3", "Ada", "Lent 3 to Ada")
    s.no("lend", "3", "Bob")
    s.no("remove", "3")
    s.no("back", "2")
    s.says("back", "3", "Back from Ada: 3")
    s.no("back", "3")
    s.says("lend", "3", "Bob B.", "Lent 3 to Bob B.")
    s.says("back", "3", "Back from Bob B.: 3")
    s.says("remove", "3", "Removed 3: Book 3")


def test_what_is_lent(t):
    """`lent` lists what's lent, with the longest first and otherwise in the order of the numbers"""
    s = Shelf(t, "2026-01-04")
    s.old({}, {}, {}, {"title": "Dune"})
    s.says("lent", "Nothing is lent.")
    s.do("lend", "4", "Ada")
    s.do("lend", "2", "Bob")
    s.day = "2026-01-16"
    s.do("lend", "1", "Cy")
    s.says("lent", ["  2  Bob since 2026-01-04, 12 days: Book 2", "  4  Ada since 2026-01-04, 12 days: Dune", "  1  Cy since 2026-01-16, 0 days: Book 1"])
    s.day = "2026-01-17"
    same(s.do("lent")[2], "  1  Cy since 2026-01-16, 1 day: Book 1")


# ---- 13: ISBNs ----

def test_isbns(t):
    """It's saved with 13 digits and nothing else: `0-261-10221-4` becomes `9780261102217`."""
    s = Shelf(t)
    for i, (typed, saved) in enumerate((("0-261-10221-4", "9780261102217"), ("978-3-16-148410-0", "9783161484100"), ("0 8044 2957 X", "9780804429573"), ("080442957x", None), ("9780547928227", "9780547928227")), 1):
        if saved:
            s.do("add", f"Book {i}", "--isbn", typed)
            same(s.show(s.ids("list")[-1])["isbn"], saved, typed)
        else:
            s.no("add", "Again", "--isbn", typed)


def test_wrong_isbns(t):
    """A wrong one is an error"""
    s = Shelf(t)
    s.do("add", "A")
    for typed in ("0-261-10221-5", "9780261102218", "123", "026110221", "97802611022171", "abc", "X261102214", "978026110221X"):
        s.no("add", "B", "--isbn", typed)
        s.no("edit", "1", "--isbn", typed)


def test_isbns_that_are_there_already(t):
    """so is one that another book already has, for `add` and for `edit`"""
    s = Shelf(t)
    s.old({"isbn": "0-261-10221-4"}, {"isbn": "whatever"}, {})
    s.no("add", "Again", "--isbn", "9780261102217")
    s.no("edit", "3", "--isbn", "978-0-261-10221-7")
    s.says("edit", "1", "--isbn", "0261102214", "Changed 1: Book 1")
    s.do("edit", "2", "--title", "Other")
    same([s.show(n).get("isbn") for n in (1, 2, 3)], ["9780261102217", "whatever", None])


# ---- 14: progress ----

def test_progress(t):
    """prints `Page 120 of 310 (38%)`, with the percentage rounded down, or `Page 120` if nobody knows how many pages there are"""
    s = Shelf(t)
    s.old({"pages": 310}, {})
    s.says("progress", "1", "120", "Page 120 of 310 (38%)")
    s.says("progress", "2", "120", "Page 120")
    s.says("progress", "1", "100", "Page 100 of 310 (32%)")
    same([(b["status"], b["started"]) for b in map(s.show, (1, 2))], [("reading", "2026-01-10")] * 2)
    same("done by" in s.show(2), False, "`done by` without the number of pages")
    for page in ("0", "-3", "311"):
        s.no("progress", "1", page)


def test_the_last_page(t):
    """The last page finishes it like `finish` does, and then it prints `Finished 3: The Hobbit`."""
    s = Shelf(t)
    s.old({"title": "The Hobbit", "pages": 310}, {"pages": 5})
    s.do("progress", "1", "120")
    s.day = "2026-01-12"
    s.says("progress", "1", "310", "Finished 1: The Hobbit")
    s.says("show", "1", ["id: 1", "title: The Hobbit", "pages: 310", "status: read", "added: 2025-12-01", "started: 2026-01-10", "finished: 2026-01-12"])
    s.no("progress", "1", "5")
    s.says("progress", "2", "5", "Finished 2: Book 2")
    b = s.show("2")
    same((b["status"], b["started"], b["finished"]), ("read", "2026-01-12", "2026-01-12"), "a book that was read at once")


def test_when_it_is_done(t):
    """The speed is the page divided by the days from the one on which you began to that of the last `progress`, both included."""
    s = Shelf(t, "2026-01-01")
    s.old({"pages": 310})
    s.do("start", "1")
    s.day = "2026-01-04"
    s.do("progress", "1", "100")
    s.day = "2026-01-20"
    s.says("show", "1", ["id: 1", "title: Book 1", "pages: 310", "page: 100", "status: reading", "added: 2025-12-01", "started: 2026-01-01", "done by: 2026-01-13"])
    s.day = "2026-01-05"
    s.do("progress", "1", "155")
    same(s.show(1)["done by"], "2026-01-10", "at half of it after 5 days")
    s.do("progress", "1", "154")
    same(s.show(1)["done by"], "2026-01-11", "rounded up")


def test_pages_are_forgotten(t):
    """`start` and `finish` forget the page."""
    s = Shelf(t)
    s.old({"pages": 100}, {"pages": 100})
    for n in ("1", "2"):
        s.do("progress", n, "50")
    s.do("start", "1")
    s.do("finish", "2")
    same([k in s.show(n) for n in (1, 2) for k in ("page", "done by")], [False] * 4)
