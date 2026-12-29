# shelf

A reading list for the terminal. It needs Python 3.11 and nothing else.

    $ python3 -m shelf add "The Hobbit" --author "J. R. R. Tolkien" --year 1937 --pages 310 --tags classic,fantasy
    Added 1: The Hobbit
    $ python3 -m shelf start 1
    Started 1: The Hobbit
    $ python3 -m shelf finish 1 --rating 5
    Finished 1: The Hobbit
    $ python3 -m shelf list
      1  read     The Hobbit, J. R. R. Tolkien (1937) ***** #classic #fantasy

## Commands

| Command | What it does |
|---|---|
| `add TITLE` | Puts a book on the list. `--author`, `--year`, `--pages`, `--isbn` and `--tags a,b` are optional. |
| `list` | One line for every book: its number, `want`, `reading` or `read`, title, author, year, stars and tags. What isn't known is left out. `--status` and `--tag` show only some of them. `--sort` can be `id`, `title`, `author`, `year` or `rating`, and `--reverse` turns that around. |
| `show ID` | Everything about one book, one `name: value` in a line. What isn't known is left out. |
| `edit ID` | Changes a book. It takes `--title` and the same options as `add`. |
| `start ID` | You begin to read it today. |
| `progress ID PAGE` | You're on this page today. The last page finishes it. `show` then says when you'll be done at this speed. |
| `finish ID` | You've read it today. `--rating` gives it 1 to 5 stars. |
| `remove ID` | Takes it off the list. |
| `find WORDS` | Lists the books that have all of these words in the title, the author or a tag. `"lord of"` stays together, `title:`, `author:`, `tag:` and `status:` look in one place, `year:1965` and `year:1950-1960` are for years, and `-word` must not be there. |
| `lend ID NAME` | Someone has it since today. |
| `back ID` | It's back. |
| `lent` | Who has which book, and for how long. |
| `stats` | How many books and pages you've read, how you liked them, and how fast you read. |
| `export FILE` | Writes everything into a `.csv` or a `.md` file. |
| `import FILE` | Reads books from a `.csv` like the one that `export` writes. Those that are there already are skipped. |
| `undo` | Takes back the last change. Use it again for the one before. |

`list`, `show`, `find` and `stats` print JSON with `--json`. If something goes wrong, the message is on stderr and the exit code is 1.

## The file

Everything is in `~/.shelf.json`, or in the file that the environment variable `SHELF_FILE` names. For demos and tests, `SHELF_TODAY` can say which day it is,
like `2026-01-31`.

## Tests

    python3 -m unittest
