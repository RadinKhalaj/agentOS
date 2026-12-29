# The backlog of `shelf`

This folder has `shelf`, a small reading list for the terminal. `README.md` says how it's used. Below is everything that people have reported and wished
for. Do all of it.

- What `README.md` says and nothing below changes has to stay as it is, with exactly the same output. The project's own tests have to go on passing.
- Files that version 1.4 wrote, which is what's here, have to go on working.
- `README.md` has to have every new command in its table, and the project needs tests for what's new.
- The wording of errors is up to you.

## 1. Books get lost

"When I add books in two terminals at the same time, one of them is sometimes gone. And when my battery died, half of the file was missing."

Commands that run at the same time must not lose anything. At every moment, the file is either the old one or the new one, and never something in between.

## 2. Two books with the same number

"I had three books, removed the second one, added another, and now there are two with the number 3."

A number is never given to another book, even if the last book was removed, or if adding it was taken back (see 11). In files where two books have the same number already, the
later one gets a new one, which is one more than the highest.

## 3. Sorting

"`list --sort year` crashes as soon as one of the books has no year."

Books without the thing that it's sorted by come last, with `--reverse` too. For titles and authors, upper and lower case and accents make no difference, so `Émile` belongs
between `Elmer` and `Emma`. Books for which it's the same stay in the order of their numbers, with `--reverse` too.

## 4. Wrong numbers in `stats`

"My average rating is far too low, because books that I haven't rated count as 0. And it crashes when I finish a book on the day I began it."

Only books with a rating count for the average. For `Pages per day`, the first and the last day both count, so a book that was started and finished on the same day took
1 day, and one from the 1st to the 3rd took 3. If there is nothing to calculate one of these two from, its line isn't there.

## 5. Tags

"I typed `--tags "Fantasy, classic,,fantasy"` and now I have three strange tags."

Tags are in lower case, without spaces around them, in alphabetical order, and none is there twice or empty. Spaces inside a tag become `-`: `science fiction` is
`science-fiction`. `list --tag` takes them in the same way. Books from older files are shown and found like that too.

## 6. Errors

"In a script I can't tell if something went wrong."

The message of an error goes to stderr, nothing goes to stdout, the exit code is 1, and nothing is changed. If a command was typed the wrong way, the exit code
is 2, as it is now. If the file of the list is broken, that's an error too, without a traceback, and the file stays as it is.

## 7. Broken exports

"A title with a comma moves everything to the wrong column."

In a `.csv`, values with a comma, a quote or a line break are in quotes, with quotes inside doubled. In a `.md`, `|` is written as `\|`, and a line break becomes a space.

## 8. Import

`import FILE` reads a `.csv` like the one that `export` writes. The first line has the names of the columns, in any order. Only `title` has to be there, and columns that `export`
doesn't have are ignored. Books get new numbers, whatever is in `id`. Tags are separated by spaces. What's empty isn't known, except that `status` is then `want`, and
`added` is today.

- A book that is already on the list is skipped: one with the same ISBN, or, if one of the two has none, one with the same title and author, whatever the case.
- A line that has something wrong in it isn't imported: no title, a year or number of pages that isn't a whole number above 0, a rating that isn't 1 to 5, a status or a day that
  doesn't exist, or a wrong ISBN (see 13). For each of them there is a line on stderr that begins with `Line 4: `. The one with the names is line 1.
- All others are imported, and at the end it prints `Imported 3 books, skipped 1, 2 wrong`. The exit code is 1 if a line was wrong, and otherwise 0.

## 9. Better searching

"`find "tolkien hobbit"` finds nothing."

- `find` takes one or more arguments, and each can have several words. All of them have to be there, wherever: in the title, the author or a tag, as a part of a word too. Upper and lower
  case and accents make no difference, so `emile` finds `Émile`.
- Words in double quotes belong together: `find '"lord of" tolkien'`.
- With `title:`, `author:` or `tag:` in front, a word has to be there: `author:austen`, `author:"jane austen"`. A `tag:` has to be the whole tag. `status:read` is for the status.
- `year:1965` is that year, `year:1950-1960` is from the first to the last, and `year:1950-` and `year:-1960` are open at one end.
- What has a `-` in front must not be there: `find tolkien -hobbit`, `find -tag:fantasy`.

## 10. Output for other programs

With `--json`, `list`, `find`, `show` and `stats` print JSON and nothing else. `list` and `find` give a list of books, which can be empty, and `show` gives one book. A book has
`id`, `title`, `author`, `year`, `pages`, `isbn`, `tags`, `status`, `rating`, `added`, `started` and `finished`, with `null` for what isn't known and `tags` as a list. More fields are fine.
`stats` gives `books`, `read`, `pages`, `rating` and `pages_per_day`. The last two aren't rounded, and `null` if there is nothing to calculate them from.

## 11. Undo

`undo` takes back the last change, which is one `add`, `edit`, `start`, `finish`, `remove`, `import`, `lend`, `back` or `progress`, and prints `Took back: ` and the name of
that command. Using it again takes back the change before that, for at least 20 changes. A command that failed isn't a change. If there is nothing to take back, that's
an error.

## 12. Lending books

- `lend ID NAME` notes that someone has the book since today, and prints `Lent 3 to Ada`. If somebody has it already, that's an error. So is removing a book that's lent.
- `back ID` notes that it's back, and prints `Back from Ada: 3`. If nobody has it, that's an error.
- `lent` lists what's lent, with the longest first and otherwise in the order of the numbers, as `  3  Ada since 2026-01-05, 12 days: Dune`. The number is written like in `list`, and it's `1 day` if
  it's one. If nothing is lent, it prints `Nothing is lent.`

## 13. ISBNs

"`--isbn` takes any nonsense, and I have the same book three times."

It takes an ISBN with 10 or 13 digits, with or without hyphens and spaces, and checks the last digit, which can be an `X` in the short ones. It's saved with 13 digits and
nothing else: `0-261-10221-4` becomes `9780261102217`. A wrong one is an error, and so is one that another book already has, for `add` and for `edit`. Those in older files stay as
they are, but `0-261-10221-4` there is still the same as `9780261102217`.

## 14. Progress

- `progress ID PAGE` notes on which page you are today, and prints `Page 120 of 310 (38%)`, with the percentage rounded down, or `Page 120` if nobody knows how many pages there are.
- If you haven't begun to read the book, it begins today. The last page finishes it like `finish` does, and then it prints `Finished 3: The Hobbit`.
- A page below 1 or after the last one is an error, and so is a book that you've read.
- `show` has a line `page: 120` right after `pages`. If the number of pages is known, its last line is `done by: 2026-01-24`: when you'll be finished if you go on at the same speed. The speed is
  the page divided by the days from the one on which you began to that of the last `progress`, both included. How many days the rest takes is rounded up, and counted from the
  day of the last `progress`.
- `start` and `finish` forget the page.
