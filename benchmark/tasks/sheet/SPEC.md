# Spreadsheet engine

The part of a spreadsheet program that calculates, without a window. The file `sheet.py` has a class `Sheet`:

    from sheet import Sheet
    s = Sheet()
    s.set("A1", "12")
    s.set("A2", "=A1*2")
    s.value("A2")     # 24

A sheet goes from `A1` to `ZZ9999`. In addresses, upper and lower case make no difference. A method that gets an address outside of the sheet, or something that
isn't an address, raises a `ValueError` and changes nothing.

## What's in a cell

`set(cell, text)` puts in what someone typed, and `text(cell)` gives it back, `""` for an empty cell. What was typed is

- a formula if it begins with `=` and there is more after it,
- a number if it looks like `12`, `-3.5`, `.5` or `1e3`, or like one of these with a `%` at the end: `12%` is 0.12. Spaces around it don't matter,
- `TRUE` or `FALSE`, in upper or lower case,
- text without its first character if it begins with `'`. So `'12` is the text `12`,
- nothing if it's `""`: that empties the cell,
- and otherwise text.

`value(cell)` gives what the cell is worth now: a number, a `str`, `True` or `False`, or `None` for an empty cell. Errors are given as texts like `#DIV/0!`.

`shown(cell)` gives what a window would show, always as a `str`: `""` for an empty cell, `TRUE` and `FALSE`, texts and errors as they are, whole numbers with
all their digits, and other numbers rounded to 10 significant digits. Numbers have no exponent and no zeros that aren't needed: `1000`, `0.3`,
`0.3333333333`, `-0.00001`.

## Formulas

A formula has numbers (`2`, `.5`, `1.5e3`), texts in double quotes (`""` stands for one quote in it), `TRUE` and `FALSE`, addresses, ranges like `A1:B3` as
arguments of functions, functions, brackets, and these operators, from those that bind the tightest to the loosest:

1. `-` and `+` in front of something
2. `%` after something, which divides it by 100
3. `^`
4. `*` and `/`
5. `+` and `-`
6. `&`, which joins texts
7. `=`, `<>`, `<`, `<=`, `>` and `>=`

Those of the same level go from left to right, also `^`. So `=-2^2` is 4 and `=2^3^2` is 64. Spaces between the parts don't matter, and neither do upper and lower case
in the names of functions. The corners of a range can be given in any order.

- In a calculation, an empty cell counts as 0, `TRUE` as 1, `FALSE` as 0, and a text as the number it would be if it were typed. If it wouldn't be one, that's `#VALUE!`.
- `&` takes numbers and truth values as they're shown, and an empty cell as `""`.
- If the result of a formula is an empty cell, it's worth 0: `=B7`, when nothing is in `B7`.
- Texts are compared by the alphabet, without upper and lower case. `FALSE` is smaller than `TRUE`. Different kinds are never equal: numbers are smaller than texts, and
  texts are smaller than truth values. An empty cell counts as 0, `""` or `FALSE`, whatever fits the other side.
- Numbers that are shown the same are equal, so `=0.1+0.2=0.3` is `TRUE`.
- If a part of a calculation or an argument is an error, so is the result. If there are several, it's the first one from the left.

The errors are `#DIV/0!` (divided by zero), `#VALUE!` (the wrong kind of value), `#REF!` (an address outside of the sheet like `A0`, `A10000` or `AAA1`, or of something
that was deleted), `#NAME?` (a name that doesn't exist), `#N/A` (not found), `#NUM!` (a number that doesn't exist, like the root of -1, or that's beyond ±1e308),
`#CYCLE!` (below) and `#ERROR!` (it isn't a proper formula, or a function has too few or too many arguments).

## Functions

These take any number of values and ranges. In ranges and single cells, only numbers count, and everything else but errors is skipped. Values that are given
directly count as in a calculation.

- `SUM`, `MIN` and `MAX` give 0 if there are no numbers, `AVERAGE` gives `#DIV/0!`.
- `COUNT` counts the numbers, and `COUNTA` all cells that aren't empty. Errors in cells don't stop them: `COUNT` skips them and `COUNTA` counts them.

These take conditions. A number is true unless it's 0, an empty cell is false, the texts `TRUE` and `FALSE` are what they say, and any other text is `#VALUE!`.

- `IF(condition, then, otherwise)`. Without the third one it's `FALSE`. An error in the one that isn't used doesn't matter.
- `AND(…)`, `OR(…)` and `NOT(condition)`

Then there are

- `IFERROR(value, instead)`: the value, unless it's an error,
- `ROUND(number, digits)`: halves go away from zero, as they do on paper: `ROUND(2.5, 0)` is 3, `ROUND(-2.5, 0)` is -3, and `ROUND(1.005, 2)` is 1.01. With negative
  digits it rounds before the point: `ROUND(1250, -2)` is 1300. Without digits it's 0 of them,
- `INT(number)`: the next whole number downwards, so `INT(-1.5)` is -2,
- `ABS(number)`, `SQRT(number)`, and `MOD(number, divisor)`, which has the sign of the divisor,
- `LEN(text)`, `UPPER(text)`, `LOWER(text)`, and `TRIM(text)`, which removes spaces around it and leaves one where several are in a row,
- `LEFT(text, count)` and `RIGHT(text, count)`, where the count is 1 if it isn't there, and `MID(text, start, count)`, where the first character is number 1. If there are fewer
  characters, it's those. A negative count or a start below 1 is `#VALUE!`,
- `FIND(part, text)`: where the part begins for the first time, with upper and lower case being different, or `#VALUE!` if it isn't in there,
- `SUBSTITUTE(text, old, new)`: every `old` becomes `new`,
- `CONCAT(…)`: joins values and all cells of ranges, row by row,
- `COUNTIF(range, condition)`: how many cells fit. The condition is a value that they equal, or a text with an operator in front, like `">5"`, `"<>x"` or `"<="&B1`. What's after
  the operator counts as if it were typed. For `<`, `<=`, `>` and `>=`, only cells of the same kind can fit, so a text never fits `">5"`. Empty cells only fit `<>`, and cells
  with errors fit nothing. In a text after `=`, `<>` or nothing, `*` stands for any characters, also none, and `?` for one,
- `SUMIF(range, condition, sums)`: the sum of the numbers in `sums` whose cell at the same place in `range` fits, or of `range` itself without the third one,
- `VLOOKUP(value, range, column)`: finds the first row of the range whose first cell equals the value, and gives the cell in that column of the range, the first being 1. It's
  `#N/A` if there is none, and `#REF!` if the range has no such column,
- `MATCH(value, range)`: at which place of a range with one row or one column the value is for the first time, the first being 1, or `#N/A`,
- `INDEX(range, row, column)`: the cell at this place of the range, the first being 1. Without the column it's 1. Outside of the range it's `#REF!`.

Where a function wants a text or a number, it takes other values as `&` and calculations do.

## Going in circles, and big sheets

A formula that leads back to its own cell, directly or through others, gives `#CYCLE!`. What counts is which cells a formula names, not whether it uses
them: `=IF(TRUE, 1, A1)` in `A1` is a circle. Whoever builds on such a cell from outside of the circle gets this error like any other, so `IFERROR` can catch it there.

A sheet with 20,000 formulas in which each builds on the one before has to work, and calculating it takes less than 5 seconds. The same goes for formulas
that name the same cells again and again: `=A1+A2`, `=A2+A3` and so on for hundreds of rows.

## Changing more at once

`copy(source, target)` copies a cell or a range, so that its top left cell comes to `target`. Addresses in formulas move by the same distance, except for the
parts with a `$` in front: `$A1`, `A$1`, `$A$1`. What would leave the sheet that way becomes `#REF!`: `=A1+1` in `B2`, copied to `B1`, is `=#REF!+1`. Empty cells are copied too. If source
and target overlap, what was there before counts. If the source is a single cell, the target can also be a range, and every cell of it gets a copy.

`insert_rows(row, count)` puts empty rows before this one, and `delete_rows(row, count)` removes this one and those after it. `insert_columns(column, count)` and
`delete_columns(column, count)` do the same with columns, which are given as letters. The count is 1 if it isn't there. What's below or to the right moves.

- Formulas go on naming the same cells after that, wherever these are then, with `$` or without. Nothing else in their text changes.
- A range grows when something is inserted between its first and last row or column, and shrinks when a part of it is deleted.
- An address whose cell was deleted becomes `#REF!`, and so does a range of which nothing is left.
- If a cell that isn't empty would be pushed out of the sheet, it's a `ValueError`, and nothing changes. The same goes for `copy`.

`undo()` takes back the last change, which is one call of `set`, `copy`, `insert_…` or `delete_…`, and `redo()` does it again. Both can be called several times in a row, and give
`True`, or `False` if there is nothing to take back or to do again. After a new change there is nothing to do again.

## In and out

`cells()` gives a list of the addresses of all cells that aren't empty, row by row.

`to_csv()` gives what's shown, from `A1` to the last row and the last column with something in it, as CSV with commas and `\r\n` after every line. Values with a comma, a quote or a
line break are in quotes, with quotes inside doubled. An empty sheet gives `""`.

`Sheet.from_csv(text)` makes a sheet of such a text. Every value goes in as if it were typed, with one exception: nothing becomes a formula. What begins with `=` gets a `'` in front, and so it's text.

`save()` gives everything that's in the cells as one text, and `Sheet.load(text)` makes the same sheet of it again, without the changes that could be undone.
