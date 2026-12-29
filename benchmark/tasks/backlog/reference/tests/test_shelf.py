import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from shelf import books, cli, export


class ShelfTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.day("2026-01-10")

    def day(self, today):
        patch = mock.patch.dict(os.environ, SHELF_FILE=str(self.folder / "shelf.json"), SHELF_TODAY=today)
        patch.start()
        self.addCleanup(patch.stop)

    def run_(self, *argv):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            cli.main([*argv])
        return out.getvalue().splitlines()

    def test_add_and_list(self):
        self.assertEqual(self.run_("list"), ["Nothing found."])
        self.assertEqual(self.run_("add", "The Hobbit", "--author", "J. R. R. Tolkien", "--year", "1937", "--tags", "classic,fantasy"), ["Added 1: The Hobbit"])
        self.assertEqual(self.run_("add", "Dune"), ["Added 2: Dune"])
        self.assertEqual(self.run_("list"), ["  1  want     The Hobbit, J. R. R. Tolkien (1937) #classic #fantasy", "  2  want     Dune"])
        self.assertEqual(self.run_("list", "--tag", "fantasy"), ["  1  want     The Hobbit, J. R. R. Tolkien (1937) #classic #fantasy"])

    def test_reading(self):
        self.run_("add", "Dune", "--pages", "600")
        self.assertEqual(self.run_("start", "1"), ["Started 1: Dune"])
        self.assertEqual(self.run_("list", "--status", "reading"), ["  1  reading  Dune"])
        self.day("2026-01-19")
        self.assertEqual(self.run_("finish", "1", "--rating", "4"), ["Finished 1: Dune"])
        self.assertEqual(self.run_("show", "1"), ["id: 1", "title: Dune", "pages: 600", "status: read", "rating: 4", "added: 2026-01-10", "started: 2026-01-10", "finished: 2026-01-19"])
        self.assertEqual(self.run_("stats")[:4], ["Books: 1", "Read: 1", "Pages: 600", "Rating: 4.0"])

    def test_edit_and_remove(self):
        self.run_("add", "Dun", "--year", "1956")
        self.assertEqual(self.run_("edit", "1", "--title", "Dune", "--year", "1965", "--author", "Frank Herbert"), ["Changed 1: Dune"])
        self.assertEqual(self.run_("list"), ["  1  want     Dune, Frank Herbert (1965)"])
        self.assertEqual(self.run_("remove", "1"), ["Removed 1: Dune"])
        self.assertEqual(self.run_("list"), ["Nothing found."])

    def test_find(self):
        self.run_("add", "Dune", "--author", "Frank Herbert")
        self.run_("add", "Emma", "--author", "Jane Austen")
        self.assertEqual(self.run_("find", "AUSTEN"), ["  2  want     Emma, Jane Austen"])
        self.assertEqual(self.run_("find", "du"), ["  1  want     Dune, Frank Herbert"])
        self.assertEqual(self.run_("find", "tolkien"), ["Nothing found."])

    def test_sorting(self):
        for title, year in (("Dune", "1965"), ("Emma", "1815"), ("Beloved", "1987")):
            self.run_("add", title, "--year", year)
        self.assertEqual([line[14:18] for line in self.run_("list", "--sort", "title")], ["Belo", "Dune", "Emma"])
        self.assertEqual([line[14:18] for line in self.run_("list", "--sort", "year", "--reverse")], ["Belo", "Dune", "Emma"])

    def test_export(self):
        self.run_("add", "Dune", "--author", "Frank Herbert", "--year", "1965", "--tags", "desert,space")
        self.assertEqual(self.run_("export", str(self.folder / "all.md")), [f"Exported 1 books to {self.folder / 'all.md'}"])
        self.assertEqual((self.folder / "all.md").read_text("utf-8"), "| Title | Author | Year | Rating |\n| --- | --- | --- | --- |\n| Dune | Frank Herbert | 1965 |  |\n")
        self.run_("export", str(self.folder / "all.csv"))
        self.assertEqual((self.folder / "all.csv").read_text("utf-8").splitlines(), [",".join(books.FIELDS), "1,Dune,Frank Herbert,1965,,,desert space,want,,2026-01-10,,"])

    def test_export_somewhere_else(self):
        with self.assertRaises(ValueError):
            export.write([], str(self.folder / "all.txt"))


if __name__ == "__main__":
    unittest.main()
